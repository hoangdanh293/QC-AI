# -*- coding: utf-8 -*-
"""
Offline Regression & Acceptance Suite for Cost Optimization & Pipeline Hardening (3.14 - 3.18).

Rules:
- 100% offline: zero network calls, zero real LLM/Drive API calls.
- Deterministic & isolated: uses TemporaryDirectory / in-memory mocks / PyMuPDF in-memory PDFs.
- Non-destructive: never modifies repo-root config/library files (reagent_library.json,
  api_key.json, model_routing_config.json, token_usage.json).
"""

import ast
import base64
import glob
import io
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fitz
from google.genai import types
from streamlit.testing.v1 import AppTest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core import ai_handler, doc_processor, key_manager, model_routing, token_tracker
from core.processing import file_ingestion, hsnl_extractor, prompt_builders, style_cache, tcnl_reconciler


def _make_text_pdf_b64(pages_text: list[str]) -> str:
    """Create an in-memory multi-page PDF with text and return base64 string."""
    doc = fitz.open()
    try:
        for txt in pages_text:
            page = doc.new_page()
            if txt:
                page.insert_text((72, 72), txt)
        return base64.b64encode(doc.tobytes()).decode("utf-8")
    finally:
        doc.close()


def _make_blank_pdf_b64(num_pages: int) -> str:
    """Create an in-memory multi-page scanned/image-only PDF (zero text layer)."""
    doc = fitz.open()
    try:
        for _ in range(num_pages):
            doc.new_page()
        return base64.b64encode(doc.tobytes()).decode("utf-8")
    finally:
        doc.close()


# =====================================================================
# 1. _build_thinking_config Normalization (3.14)
# =====================================================================
class TestThinkingConfigNormalization(unittest.TestCase):
    def test_minimal_upgraded_to_low_on_unsupported_models(self):
        for model_name in (
            "gemini-3.8-flash",
            "gemini-4-hydrogen",
            "gemini-4-neon",
            "gemini-4-carbon",
            "gemini-3.1-pro-preview",
            "models/gemini-4-hydrogen",
        ):
            cfg = ai_handler._build_thinking_config(model_name, "minimal")
            self.assertIsNotNone(cfg, f"Expected ThinkingConfig for {model_name}")
            self.assertEqual(
                cfg.thinking_level,
                types.ThinkingLevel.LOW,
                f"minimal must upgrade to LOW on {model_name}",
            )

    def test_minimal_preserved_on_supported_models(self):
        for model_name in (
            "gemini-3.5-flash-lite",
            "gemini-3.6-flash",
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
        ):
            cfg = ai_handler._build_thinking_config(model_name, "minimal")
            self.assertIsNotNone(cfg, f"Expected ThinkingConfig for {model_name}")
            self.assertEqual(
                cfg.thinking_level,
                types.ThinkingLevel.MINIMAL,
                f"minimal must stay MINIMAL on {model_name}",
            )

    def test_xhigh_downgraded_to_high_on_unsupported_models(self):
        for model_name in (
            "gemini-3.8-flash",
            "gemini-4-carbon",
            "gemini-3.1-pro-preview",
            "gemini-3.5-flash-lite",
        ):
            cfg = ai_handler._build_thinking_config(model_name, "xhigh")
            self.assertIsNotNone(cfg, f"Expected ThinkingConfig for {model_name}")
            self.assertEqual(
                cfg.thinking_level,
                types.ThinkingLevel.HIGH,
                f"xhigh must downgrade to HIGH on {model_name}",
            )

    def test_enum_unwrapping_and_edge_cases(self):
        cfg_up = ai_handler._build_thinking_config("gemini-4-hydrogen", types.ThinkingLevel.MINIMAL)
        self.assertEqual(cfg_up.thinking_level, types.ThinkingLevel.LOW)

        cfg_keep = ai_handler._build_thinking_config("gemini-3.5-flash-lite", types.ThinkingLevel.MINIMAL)
        self.assertEqual(cfg_keep.thinking_level, types.ThinkingLevel.MINIMAL)

        cfg_hi = ai_handler._build_thinking_config("gemini-4-neon", types.ThinkingLevel.HIGH)
        self.assertEqual(cfg_hi.thinking_level, types.ThinkingLevel.HIGH)

        self.assertIsNone(ai_handler._build_thinking_config("gemini-4-hydrogen", None))
        self.assertIsNone(ai_handler._build_thinking_config("gemma-4-31b-it", "low"))
        self.assertIsNone(ai_handler._build_thinking_config("gemini-4-hydrogen", True))
        self.assertIsNone(ai_handler._build_thinking_config("gemini-4-hydrogen", "   "))


# =====================================================================
# 2. Sticky Key Affinity & 429 Cooldown (3.14)
# =====================================================================
class TestStickyKeyAndCooldown(unittest.TestCase):
    def setUp(self):
        ai_handler.clear_ai_caches()
        self.tmp = tempfile.TemporaryDirectory()
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        self.tok_path = os.path.join(self.tmp.name, "token_usage.json")
        self.p_rt = patch.object(model_routing, "ROUTING_CONFIG_FILE", self.rt_path)
        self.p_tok = patch.object(token_tracker, "TOKEN_USAGE_FILE", self.tok_path)
        self.p_rt.start()
        self.p_tok.start()

    def tearDown(self):
        ai_handler.clear_ai_caches()
        self.p_tok.stop()
        self.p_rt.stop()
        self.tmp.cleanup()

    def test_google_sticky_key_429_cooldown_all_cooled_fallback_and_clear(self):
        keys_used = []

        def fake_build_client(key):
            class FakeModels:
                def generate_content(self, model, contents, config):
                    keys_used.append(key)
                    if key == "KEY_1" and len(keys_used) == 2:
                        raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")
                    return SimpleNamespace(text='{"ok": true}', candidates=[])

            return SimpleNamespace(models=FakeModels(), files=MagicMock(), caches=MagicMock())

        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1", "KEY_2", "KEY_3"]), \
             patch("core.ai_handler._build_google_client", side_effect=fake_build_client):
            # 1. Consecutive calls keep healthy KEY_1 deterministically (no random shuffle)
            for _ in range(3):
                # First call succeeds with KEY_1; second hits 429 on KEY_1 -> rotates to KEY_2;
                # third must stick to KEY_2!
                out = ai_handler.call_ai_engine(
                    "sys", "usr", "Google API", "gemini-4-hydrogen",
                    is_json=True, fallback_models=[],
                )
                self.assertEqual(out, '{"ok": true}')

        # Call 1: KEY_1; Call 2: KEY_1 (429) -> KEY_2; Call 3: KEY_2 (sticky)
        self.assertEqual(keys_used, ["KEY_1", "KEY_1", "KEY_2", "KEY_2"])

        # KEY_1 is hashed in _KEY_COOLDOWN_UNTIL (~300s), plaintext key never stored
        k1_hash = ai_handler._hash_api_key("KEY_1")
        self.assertIn(("Google API", k1_hash), ai_handler._KEY_COOLDOWN_UNTIL)
        for _prov, key_id in ai_handler._KEY_COOLDOWN_UNTIL.keys():
            self.assertNotEqual(key_id, "KEY_1")
        remaining = ai_handler._KEY_COOLDOWN_UNTIL[("Google API", k1_hash)] - time.time()
        self.assertGreater(remaining, 250.0)
        self.assertLessEqual(remaining, 305.0)

        # Verify _get_keys_to_try keeps sticky KEY_2 first and cooled KEY_1 last
        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1", "KEY_2", "KEY_3"]):
            ordered = ai_handler._get_keys_to_try("Google API", "gemini-4-hydrogen")
        self.assertEqual(ordered, ["KEY_2", "KEY_3", "KEY_1"])

        # Daily / limit: 0 error sets 1800s cooldown
        ai_handler._mark_key_cooldown(
            "Google API",
            "KEY_3",
            RuntimeError("429 RESOURCE_EXHAUSTED: GenerateRequestsPerDayPerProjectPerModel limit: 0"),
        )
        k3_hash = ai_handler._hash_api_key("KEY_3")
        rem_daily = ai_handler._KEY_COOLDOWN_UNTIL[("Google API", k3_hash)] - time.time()
        self.assertGreater(rem_daily, 1750.0)
        self.assertLessEqual(rem_daily, 1805.0)

        # All keys in cooldown -> ALL keys are still returned (sorted by earliest expiry), never blocked
        ai_handler._mark_key_cooldown("Google API", "KEY_2", RuntimeError("429 rate_limit"))
        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1", "KEY_2", "KEY_3"]):
            all_cooled = ai_handler._get_keys_to_try("Google API", "gemini-4-hydrogen")
        self.assertEqual(set(all_cooled), {"KEY_1", "KEY_2", "KEY_3"})
        self.assertEqual(all_cooled[-1], "KEY_3")  # 1800s expiry comes last

        # clear_ai_caches() resets cooldown and sticky state
        ai_handler.clear_ai_caches()
        self.assertEqual(len(ai_handler._KEY_COOLDOWN_UNTIL), 0)
        self.assertEqual(len(ai_handler._LAST_SUCCESS_KEY), 0)
        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1", "KEY_2", "KEY_3"]):
            reset_order = ai_handler._get_keys_to_try("Google API", "gemini-4-hydrogen")
        self.assertEqual(reset_order, ["KEY_1", "KEY_2", "KEY_3"])

    def test_openai_and_deepseek_sticky_key_and_429_cooldown(self):
        for prov, mod in (("OpenAI", "gpt-4o-mini"), ("DeepSeek", "deepseek-flash")):
            ai_handler.clear_ai_caches()
            seen_keys = []

            def make_client(_prov, key):
                class FakeCompletions:
                    def create(self, **kwargs):
                        seen_keys.append(key)
                        if key == "K1" and len(seen_keys) >= 2:
                            raise RuntimeError("429 rate_limit exceeded")
                        return SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": 1}'))],
                            usage=None,
                        )

                return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

            with patch("core.ai_handler.get_active_keys", return_value=["K1", "K2"]), \
                 patch("core.ai_handler._build_openai_or_deepseek_client", side_effect=make_client), \
                 patch("core.ai_handler.time.sleep"):
                r1 = ai_handler.call_ai_engine("sys", "u1", prov, mod, is_json=True, fallback_models=[])
                r2 = ai_handler.call_ai_engine("sys", "u2", prov, mod, is_json=True, fallback_models=[])
                r3 = ai_handler.call_ai_engine("sys", "u3", prov, mod, is_json=True, fallback_models=[])

            self.assertEqual((r1, r2, r3), ('{"ok": 1}', '{"ok": 1}', '{"ok": 1}'))
            # Call 1 -> K1; Call 2 -> K1 fails twice (attempt 0, 1) -> rotates to K2; Call 3 -> sticky K2
            self.assertEqual(seen_keys, ["K1", "K1", "K1", "K2", "K2"])
            self.assertIn((prov, ai_handler._hash_api_key("K1")), ai_handler._KEY_COOLDOWN_UNTIL)
            self.assertEqual(ai_handler._LAST_SUCCESS_KEY.get((prov, mod)), "K2")


# =====================================================================
# 3 & 4. Golden Prefix Ordering, Gemini 4 Skip & Implicit Cache Default (3.15)
# =====================================================================
class TestGoldenPrefixAndCacheSkipping(unittest.TestCase):
    def setUp(self):
        ai_handler.clear_ai_caches()
        self.tmp = tempfile.TemporaryDirectory()
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        self.tok_path = os.path.join(self.tmp.name, "token_usage.json")
        self.p_rt = patch.object(model_routing, "ROUTING_CONFIG_FILE", self.rt_path)
        self.p_tok = patch.object(token_tracker, "TOKEN_USAGE_FILE", self.tok_path)
        self.p_rt.start()
        self.p_tok.start()

    def tearDown(self):
        ai_handler.clear_ai_caches()
        self.p_tok.stop()
        self.p_rt.stop()
        self.tmp.cleanup()

    def test_google_golden_prefix_ordering_identical_across_batches(self):
        captured = []

        class FakeFiles:
            def upload(self, file, config):
                return SimpleNamespace(
                    uri="https://generativelanguage.googleapis.com/v1beta/files/doc_1",
                    name="files/doc_1",
                    state="ACTIVE",
                )

        class FakeModels:
            def generate_content(self, model, contents, config):
                captured.append((contents, config))
                return SimpleNamespace(text='{"ok": true}', candidates=[])

        fake_client = SimpleNamespace(files=FakeFiles(), models=FakeModels(), caches=MagicMock())
        static_prefix = "STATIC_SOP_GUIDELINES " * 250  # > MIN_CACHE_CHARS
        files = [{
            "file_name": "monograph.pdf",
            "mime_type": "application/pdf",
            "data": base64.b64encode(b"%PDF-1.4\nsame_pdf_bytes").decode("utf-8"),
        }]
        sys_b1 = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}BATCH_1_CRITERIA_ALPHA"
        sys_b2 = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}BATCH_2_CRITERIA_BETA"

        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_GP"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            ai_handler.call_ai_engine(
                sys_b1, "USER_1", "Google API", "gemini-4-hydrogen",
                is_json=True, files=files, fallback_models=[],
            )
            ai_handler.call_ai_engine(
                sys_b2, "USER_2", "Google API", "gemini-4-hydrogen",
                is_json=True, files=files, fallback_models=[],
            )

        self.assertEqual(len(captured), 2)
        c1, cfg1 = captured[0]
        c2, cfg2 = captured[1]

        # static_prefix in system_instruction, files first, dynamic_tail + user_content last
        self.assertEqual(cfg1.system_instruction, static_prefix.strip())
        self.assertEqual(cfg2.system_instruction, static_prefix.strip())
        self.assertEqual(cfg1.system_instruction, cfg2.system_instruction)

        self.assertIsInstance(c1, list)
        self.assertEqual(len(c1), 2)
        self.assertEqual(c1[0].file_data.file_uri, c2[0].file_data.file_uri)
        self.assertEqual(c1[-1], "BATCH_1_CRITERIA_ALPHA\n\nUSER_1")
        self.assertEqual(c2[-1], "BATCH_2_CRITERIA_BETA\n\nUSER_2")
        self.assertIsNone(cfg1.cached_content)
        fake_client.caches.create.assert_not_called()

    def test_openai_and_deepseek_golden_prefix_ordering_sync_and_stream(self):
        static_prefix = "STATIC_PREFIX_BLOCK " * 30
        files = [{
            "file_name": "coa.png",
            "mime_type": "image/png",
            "data": base64.b64encode(b"PNG_BYTES").decode("utf-8"),
        }]
        sys_b1 = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}BATCH_1_TAIL"
        sys_b2 = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}BATCH_2_TAIL"

        for prov, mod in (("OpenAI", "gpt-4o"), ("DeepSeek", "deepseek-flash")):
            calls = []

            def make_client(_prov, _key):
                class FakeCompletions:
                    def create(self, **kwargs):
                        calls.append(kwargs)
                        if kwargs.get("stream"):
                            return iter([
                                SimpleNamespace(
                                    choices=[SimpleNamespace(delta=SimpleNamespace(content='{"ok": 1}'))],
                                    usage=None,
                                )
                            ])
                        return SimpleNamespace(
                            choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": 1}'))],
                            usage=None,
                        )

                return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

            with patch("core.ai_handler._get_keys_to_try", return_value=["K_OAI"]), \
                 patch("core.ai_handler._build_openai_or_deepseek_client", side_effect=make_client):
                ai_handler.call_ai_engine(
                    sys_b1, "USER_1", prov, mod, is_json=True, files=files, fallback_models=[],
                )
                ai_handler.call_ai_engine(
                    sys_b2, "USER_2", prov, mod, is_json=True, files=files, fallback_models=[],
                )
                "".join(
                    ai_handler.call_ai_engine_stream(
                        sys_b1, "USER_1_STREAM", prov, mod, is_json=True, files=files, fallback_models=[],
                    )
                )

            self.assertEqual(len(calls), 3)
            m0 = calls[0]["messages"]
            m1 = calls[1]["messages"]
            m2 = calls[2]["messages"]

            # System message contains static_prefix only and matches 100% across batches
            self.assertEqual(m0[0], {"role": "system", "content": static_prefix.strip()})
            self.assertEqual(m0[0], m1[0])
            self.assertEqual(m0[0], m2[0])

            # User message puts file parts FIRST and dynamic_tail + user_content LAST
            self.assertEqual(m0[1]["content"][0]["type"], "image_url")
            self.assertEqual(m0[1]["content"][:-1], m1[1]["content"][:-1])
            self.assertEqual(m0[1]["content"][:-1], m2[1]["content"][:-1])
            self.assertEqual(m0[1]["content"][-1], {"type": "text", "text": "BATCH_1_TAIL\n\nUSER_1"})
            self.assertEqual(m1[1]["content"][-1], {"type": "text", "text": "BATCH_2_TAIL\n\nUSER_2"})
            self.assertEqual(m2[1]["content"][-1], {"type": "text", "text": "BATCH_1_TAIL\n\nUSER_1_STREAM"})

    def test_gemini4_never_creates_explicit_cache_and_gemini38_skips_by_default(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(text='{"ok": 1}', candidates=[])
        mock_client.models.generate_content_stream.return_value = iter(
            [SimpleNamespace(text='{"ok": 1}', candidates=[])]
        )
        static_prefix = "RULE " * 1200  # > MIN_CACHE_CHARS
        sys_prompt = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}DYN"

        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_NC"]), \
             patch("core.ai_handler._build_google_client", return_value=mock_client):
            # Gemini 4 models NEVER call caches.create even with use_explicit_cache=True
            for g4_model in ("gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"):
                ai_handler.call_ai_engine(
                    sys_prompt, "U", "Google API", g4_model,
                    is_json=True, use_explicit_cache=True, fallback_models=[],
                )
                "".join(
                    ai_handler.call_ai_engine_stream(
                        sys_prompt, "U", "Google API", g4_model,
                        is_json=True, use_explicit_cache=True, fallback_models=[],
                    )
                )

            # Gemini 3.8-flash skips caches.create when use_explicit_cache=False (default)
            ai_handler.call_ai_engine(
                sys_prompt, "U", "Google API", "gemini-3.8-flash",
                is_json=True, fallback_models=[],
            )
            "".join(
                ai_handler.call_ai_engine_stream(
                    sys_prompt, "U", "Google API", "gemini-3.8-flash",
                    is_json=True, fallback_models=[],
                )
            )
            # Parallel forwarding with default use_explicit_cache=False also skips
            ai_handler.call_ai_engine_parallel([
                {
                    "index": 0,
                    "system_instruction": sys_prompt,
                    "user_content": "U_P",
                    "provider": "Google API",
                    "model": "gemini-3.8-flash",
                    "fallback_models": [],
                }
            ])

        mock_client.caches.create.assert_not_called()


# =====================================================================
# 5. Cache Warm-up Gate (3.15)
# =====================================================================
class TestCacheWarmupGate(unittest.TestCase):
    def test_tcnl_generate_methods_runs_batch1_before_batch2_and_batch3(self):
        criteria = [
            {"ten": f"Chỉ tiêu {i}", "gioi_han": f"Limit {i}"}
            for i in range(18)
        ]  # 3 batches with chunk_size=6
        events = []
        lock = threading.Lock()

        def fake_ai(system_prompt, user_content, provider, model, g_keys, o_keys, **kwargs):
            # Determine batch index by matching criteria names in system_prompt
            batch_idx = None
            for b in range(3):
                if f"Chỉ tiêu {b * 6}" in system_prompt:
                    batch_idx = b
                    break
            with lock:
                events.append(("start", batch_idx))
            if batch_idx == 0:
                time.sleep(0.05)
            else:
                time.sleep(0.01)
            with lock:
                events.append(("end", batch_idx))
            start_i = batch_idx * 6
            return json.dumps({
                f"Chỉ tiêu {j}": f"Cách tiến hành: Theo tiêu chuẩn của nhà sản xuất. (CT {j})"
                for j in range(start_i, start_i + 6)
            }, ensure_ascii=False)

        with patch("core.processing.tcnl_reconciler.call_ai_engine_compat", side_effect=fake_ai):
            res = tcnl_reconciler.tcnl_generate_methods(
                uploaded_files_all=None,
                criteria_list=criteria,
                provider="Google API",
                model="gemini-4-hydrogen",
                google_keys=["K1"],
                openai_keys=None,
                chunk_size=6,
                max_workers=3,
                bilingual=True,
                files_data=[{"file_name": "p.pdf", "mime_type": "text/plain", "data": "AA=="}],
            )

        self.assertEqual(len(res), 18)
        end0_idx = events.index(("end", 0))
        start1_idx = events.index(("start", 1))
        start2_idx = events.index(("start", 2))
        self.assertLess(end0_idx, start1_idx, f"Batch 1 must finish before Batch 2 starts: {events}")
        self.assertLess(end0_idx, start2_idx, f"Batch 1 must finish before Batch 3 starts: {events}")

    def test_hsnl_deep_extract_v1_and_v2_run_batch1_before_parallel_batches(self):
        criteria_cfg = {f"crit_{i}": f"Extract crit {i}" for i in range(18)}  # 3 batches with chunk_size=6

        # v1: node_phase_2_deep_extract
        events_v1 = []
        lock_v1 = threading.Lock()

        def fake_worker_v1(files_main, files_extra, subset, *args, **kwargs):
            first_key = next(iter(subset.keys()))
            batch_idx = int(first_key.split("_")[1]) // 6
            with lock_v1:
                events_v1.append(("start", batch_idx))
            time.sleep(0.05 if batch_idx == 0 else 0.01)
            with lock_v1:
                events_v1.append(("end", batch_idx))
            return {k: {"chot": f"SOP {k}"} for k in subset}

        with patch("core.processing.hsnl_extractor.prepare_file_for_ai", return_value=[]), \
             patch("core.processing.hsnl_extractor.worker_task_deep_extract", side_effect=fake_worker_v1):
            out_v1 = hsnl_extractor.node_phase_2_deep_extract(
                [], [], criteria_cfg, "", "Google API", "gemini-4-hydrogen", ["K1"], None,
                chunk_size=6, max_workers=3,
            )

        self.assertEqual(len(out_v1), 18)
        end0_v1 = events_v1.index(("end", 0))
        self.assertLess(end0_v1, events_v1.index(("start", 1)))
        self.assertLess(end0_v1, events_v1.index(("start", 2)))

        # v2: node_phase_2_deep_extract_v2
        events_v2 = []
        lock_v2 = threading.Lock()

        def fake_worker_v2(label, files_data, subset, *args, **kwargs):
            first_key = next(iter(subset.keys()))
            batch_idx = int(first_key.split("_")[1]) // 6
            with lock_v2:
                events_v2.append(("start", label, batch_idx))
            time.sleep(0.05 if batch_idx == 0 else 0.01)
            with lock_v2:
                events_v2.append(("end", label, batch_idx))
            return {k: {"ten": k, "yeu_cau": "Đạt", "gioi_han": "Đạt", "sop_text": f"SOP {k}"} for k in subset}

        dummy_files = [{"file_name": "dd.pdf", "mime_type": "text/plain", "data": "AA=="}]
        with patch("core.processing.hsnl_extractor.worker_task_extract_from_source", side_effect=fake_worker_v2):
            out_v2 = hsnl_extractor.node_phase_2_deep_extract_v2(
                source_files_dict={"Dược điển": dummy_files},
                extra_files_data=[],
                criteria_config=criteria_cfg,
                dictionary_rules="",
                provider="Google API",
                model="gemini-4-hydrogen",
                google_keys=["K1"],
                openai_keys=None,
                chunk_size=6,
                max_workers=3,
            )

        self.assertEqual(len(out_v2), 18)
        end0_v2 = events_v2.index(("end", "Dược điển", 0))
        self.assertLess(end0_v2, events_v2.index(("start", "Dược điển", 1)))
        self.assertLess(end0_v2, events_v2.index(("start", "Dược điển", 2)))


# =====================================================================
# 6. Targeted Knowledge Filter, DOCUMENT_SCAN_TRAINING & COA Fast-Path (3.16)
# =====================================================================
class TestPromptShrinkageAndCoaFastPath(unittest.TestCase):
    def setUp(self):
        style_cache.invalidate_instruction_cache()

    def tearDown(self):
        style_cache.invalidate_instruction_cache()

    def test_get_relevant_method_instructions_shrinks_65pct_and_preserves_globals_and_fallbacks(self):
        full_txt, cm, ml = style_cache.get_dynamic_method_instructions()
        self.assertGreater(len(full_txt), 30000)

        # Global Level 1 & Level 3 concepts (cap_do_phan_muc != 2)
        global_ids = [
            cid for cid, info in cm.items()
            if style_cache._safe_cap_do_phan_muc(info) != 2
        ]
        self.assertGreaterEqual(len(global_ids), 6)

        # Small 2-criteria batch and 6-criteria batch
        for batch_label, ids, names in [
            ("2_criteria_id", ["tinh_chat", "dinh_luong"], None),
            ("6_criteria_id", ["tinh_chat", "do_tan", "dinh_tinh", "mat_khoi_luong_do_lam_kho", "kim_loai_nang", "dinh_luong"], None),
            ("6_criteria_names", None, ["Tính chất", "Độ tan", "Định tính", "pH", "Hàm lượng nước", "Định lượng"]),
        ]:
            rel_txt, _, _ = style_cache.get_relevant_method_instructions(
                target_criteria_ids=ids,
                target_criteria_names=names,
            )
            reduction = 1.0 - (len(rel_txt) / len(full_txt))
            self.assertGreaterEqual(
                reduction,
                0.65,
                f"{batch_label}: expected >= 65% shrinkage, got {reduction*100:.2f}% ({len(rel_txt)}/{len(full_txt)})",
            )
            for gid in global_ids:
                self.assertIn(f"(Mã ID/Tag: {gid})", rel_txt, f"Missing global concept {gid}")

        # Matched Level 2 criteria & phuong_phap_ap_dung methods included; unrelated omitted
        rel_dl, _, _ = style_cache.get_relevant_method_instructions(target_criteria_ids=["dinh_luong"])
        self.assertIn("(Mã ID/Tag: dinh_luong)", rel_dl)
        for m_id in cm["dinh_luong"].get("phuong_phap_ap_dung", []):
            if m_id in ml:
                self.assertIn(f"(Mã ID: {m_id})", rel_dl)
        self.assertNotIn("(Mã ID/Tag: kim_loai_nang)", rel_dl)

        # Identification prefix includes dinh_tinh, dinh_tinh_nhom_1, dinh_tinh_nhom_2
        rel_dt, _, _ = style_cache.get_relevant_method_instructions(target_criteria_ids=["dinh_tinh"])
        for dt_m in ({"dinh_tinh", "dinh_tinh_nhom_1", "dinh_tinh_nhom_2"} & set(ml.keys())):
            self.assertIn(f"(Mã ID: {dt_m})", rel_dt)

        # cac_tinh_chat has {} for phuong_phap_ap_dung -> handled cleanly with compact summary fallback
        rel_ctc, _, _ = style_cache.get_relevant_method_instructions(target_criteria_ids=["cac_tinh_chat"])
        self.assertIn("TÓM TẮT CÁC PHƯƠNG PHÁP KHÁC", rel_ctc)

        # __unmapped_ criterion triggers compact summary fallback
        rel_unm, _, _ = style_cache.get_relevant_method_instructions(
            target_criteria_ids=["__unmapped_endotoxin"]
        )
        self.assertIn("TÓM TẮT CÁC PHƯƠNG PHÁP KHÁC", rel_unm)
        self.assertGreaterEqual(1.0 - (len(rel_unm) / len(full_txt)), 0.65)

        # Cache hit & invalidation
        cached_again = style_cache.get_relevant_method_instructions(target_criteria_ids=["dinh_luong"])
        self.assertEqual(cached_again[0], rel_dl)
        self.assertGreater(len(style_cache._RELEVANT_METHOD_CACHE), 0)
        style_cache.invalidate_instruction_cache()
        self.assertEqual(len(style_cache._RELEVANT_METHOD_CACHE), 0)

    def test_document_scan_training_omits_sop_examples_keeps_critical_rules(self):
        scan_tr = prompt_builders.DOCUMENT_SCAN_TRAINING
        comp_tr = prompt_builders.DOCUMENT_COMPONENT_TRAINING

        self.assertLess(len(scan_tr), len(comp_tr))
        # SOP few-shots and LOAI 3-6 omitted
        for omitted_tok in ("[LOẠI 3]", "[LOẠI 4]", "[LOẠI 5]", "[LOẠI 6]", "[VÍ DỤ 1]", "[VÍ DỤ 2]"):
            self.assertNotIn(omitted_tok, scan_tr)

        # Critical Step 1 rules preserved 100%
        required_tokens = [
            "[LOẠI 1]",
            "[LOẠI 2]",
            "[QUY TẮC PHÂN TÁCH NHÓM CHỈ TIÊU LỚN]",
            "CHARACTERS",
            "IDENTIFICATION",
            "NEO HÀNG (ROW-ANCHORING)",
            "TIÊU CHUẨN CHẤP NHẬN vs KẾT QUẢ KIỂM NGHIỆM",
            "LỖI NGHIÊM TRỌNG 1",
            "LỖI NGHIÊM TRỌNG 2",
            "[C4]",
            "CẶP 1",
            "CẶP 2",
            "CẶP 3",
            "CẶP 4",
            "CẶP 5",
            "Delete the following:",
            "Add the following:",
            "Change to read:",
        ]
        for tok in required_tokens:
            self.assertIn(tok, scan_tr, f"Missing critical rule token in DOCUMENT_SCAN_TRAINING: {tok}")

        self.assertIn(scan_tr, prompt_builders._STATIC_TCNL_SCAN_PREFIX)
        self.assertNotIn("[LOẠI 3]", prompt_builders._STATIC_TCNL_SCAN_PREFIX)

        # Public re-exports in core.processing and core.doc_processor
        self.assertIs(doc_processor.DOCUMENT_SCAN_TRAINING, prompt_builders.DOCUMENT_SCAN_TRAINING)
        self.assertIs(doc_processor.get_relevant_method_instructions, style_cache.get_relevant_method_instructions)
        self.assertIs(doc_processor.extract_first_page_payload, file_ingestion.extract_first_page_payload)

    def test_coa_fast_path_passes_max_examples_zero(self):
        calls = []
        style_examples_spy = MagicMock(return_value="")

        def fake_ai(sys_p, usr_p, prov, mod, g_k, o_k, **kwargs):
            calls.append(sys_p)
            return '{"dinh_luong": {"ten": "Định lượng", "yeu_cau": "98-102%", "gioi_han": "98-102%", "sop_text": "Theo TCNSX"}}'

        dummy_files = [{"file_name": "coa.pdf", "mime_type": "text/plain", "data": "AA=="}]
        with patch("core.processing.hsnl_extractor.get_relevant_style_examples", style_examples_spy), \
             patch("core.processing.hsnl_extractor.call_ai_engine_compat", side_effect=fake_ai):
            hsnl_extractor.worker_task_extract_from_source(
                "COA", dummy_files, {"dinh_luong": "Extract"}, "",
                "Google API", "gemini-4-hydrogen", ["K1"], None,
            )
            hsnl_extractor.worker_task_extract_from_source(
                "Dược điển", dummy_files, {"dinh_luong": "Extract"}, "",
                "Google API", "gemini-4-hydrogen", ["K1"], None,
            )

        self.assertEqual(len(style_examples_spy.call_args_list), 2)
        self.assertEqual(style_examples_spy.call_args_list[0].kwargs.get("max_examples"), 0)
        self.assertEqual(style_examples_spy.call_args_list[1].kwargs.get("max_examples"), 2)

        # Direct check: get_relevant_style_examples(..., max_examples=0) returns "" immediately
        self.assertEqual(style_cache.get_relevant_style_examples(["dinh_luong"], max_examples=0), "")

    def test_relevant_method_instructions_toctou_invalidation_does_not_poison_new_gen(self):
        orig_get_dynamic = style_cache.get_dynamic_method_instructions

        def race_get_dynamic():
            res = orig_get_dynamic()
            style_cache.invalidate_instruction_cache()
            return res

        with patch("core.processing.style_cache.get_dynamic_method_instructions", side_effect=race_get_dynamic):
            txt, cm, ml = style_cache.get_relevant_method_instructions(target_criteria_names=["Định lượng"])

        self.assertIn("(Mã ID/Tag: dinh_luong)", txt)
        self.assertGreater(len(cm), 0)
        self.assertGreater(len(ml), 0)
        self.assertEqual(
            len(style_cache._RELEVANT_METHOD_CACHE),
            0,
            "Pre-invalidation result must NOT be cached under the post-invalidation generation",
        )

        # Subsequent clean call under new generation caches normally
        txt2, _, _ = style_cache.get_relevant_method_instructions(target_criteria_names=["Định lượng"])
        self.assertEqual(txt2, txt)
        self.assertEqual(len(style_cache._RELEVANT_METHOD_CACHE), 1)


# =====================================================================
# 7. extract_first_page_payload & tcnl_extract_monograph_name (3.16)
# =====================================================================
class TestPdfPage1Slicing(unittest.TestCase):
    def test_multipage_text_pdf_sliced_to_page1_text_plain_under_2500_chars(self):
        p1_long = "POTASSIUM SORBATE MONOGRAPH PAGE ONE HEADER " + ("A" * 3000)
        p2_txt = "PAGE_TWO_MARKER_SHOULD_NOT_BE_SENT " + ("B" * 500)
        p3_txt = "PAGE_THREE_MARKER_SHOULD_NOT_BE_SENT"
        pdf_b64 = _make_text_pdf_b64([p1_long, p2_txt, p3_txt])

        payload = file_ingestion.extract_first_page_payload({
            "file_name": "monograph.pdf",
            "mime_type": "application/pdf",
            "data": pdf_b64,
        })
        self.assertEqual(payload["mime_type"], "text/plain")
        decoded = base64.b64decode(payload["data"]).decode("utf-8")
        self.assertLessEqual(len(decoded), 2500)
        self.assertIn("POTASSIUM SORBATE MONOGRAPH PAGE ONE HEADER", decoded)
        self.assertNotIn("PAGE_TWO_MARKER", decoded)
        self.assertNotIn("PAGE_THREE_MARKER", decoded)

    def test_multipage_scanned_pdf_sliced_to_1_page_pdf(self):
        scanned_b64 = _make_blank_pdf_b64(4)
        payload = file_ingestion.extract_first_page_payload({
            "file_name": "scanned_monograph.pdf",
            "mime_type": "application/pdf",
            "data": scanned_b64,
        })
        self.assertEqual(payload["mime_type"], "application/pdf")
        out_bytes = base64.b64decode(payload["data"])
        doc = fitz.open(stream=out_bytes, filetype="pdf")
        try:
            self.assertEqual(len(doc), 1)
        finally:
            doc.close()

    def test_malformed_payload_safe_and_monograph_extractor_slices_files(self):
        bad_item = {"file_name": "bad.pdf", "mime_type": "application/pdf", "data": "AA=="}
        self.assertEqual(file_ingestion.extract_first_page_payload(bad_item), bad_item)

        pdf_b64 = _make_text_pdf_b64([
            "ACETAMINOPHEN USP MONOGRAPH PAGE 1 TEXT SUFFICIENTLY LONG FOR THRESHOLD",
            "SECOND PAGE BODY TEXT",
        ])
        sent_files = []

        def fake_ai(sys_p, usr_p, prov, mod, g_k, o_k, files=None, **kwargs):
            sent_files.append(files)
            return "Acetaminophen"

        with patch("core.processing.tcnl_reconciler.call_ai_engine_compat", side_effect=fake_ai):
            name = tcnl_reconciler.tcnl_extract_monograph_name(
                uploaded_files=None,
                provider="Google API",
                model="gemini-3.5-flash-lite",
                google_keys=["K1"],
                openai_keys=None,
                files_data=[{"file_name": "usp.pdf", "mime_type": "application/pdf", "data": pdf_b64}],
            )

        self.assertEqual(name, "Acetaminophen")
        self.assertEqual(len(sent_files), 1)
        self.assertEqual(sent_files[0][0]["mime_type"], "text/plain")
        decoded = base64.b64decode(sent_files[0][0]["data"]).decode("utf-8")
        self.assertIn("ACETAMINOPHEN USP MONOGRAPH", decoded)
        self.assertNotIn("SECOND PAGE BODY TEXT", decoded)


# =====================================================================
# 8. Smart Retry Guard (_is_valid_short_sop + tcnl_generate_methods) (3.16)
# =====================================================================
class TestSmartRetryGuard(unittest.TestCase):
    def test_is_valid_short_sop_accepts_valid_and_rejects_lazy_or_truncated(self):
        # Valid short boilerplate & qualitative SOPs -> True
        self.assertTrue(tcnl_reconciler._is_valid_short_sop("Cách tiến hành: Theo tiêu chuẩn của nhà sản xuất."))
        self.assertTrue(tcnl_reconciler._is_valid_short_sop("Procedure: According to the manufacturer's specifications."))
        self.assertTrue(tcnl_reconciler._is_valid_short_sop("Thực hiện theo chuyên luận của Dược điển hiện hành."))
        self.assertTrue(
            tcnl_reconciler._is_valid_short_sop(
                "Phương pháp: Quan sát bằng mắt thường. Yêu cầu: Bột kết tinh màu trắng."
            )
        )
        self.assertTrue(
            tcnl_reconciler._is_valid_short_sop(
                "Method: Visual inspection. Requirement: White crystalline powder."
            )
        )

        # Lazy placeholder, empty, sentinels, errors, truncated -> False
        for invalid_sop in (
            "",
            "   ",
            None,
            "Theo yêu cầu chuyên luận.",
            "Theo yêu cầu chuyên luận",
            "[CẢNH BÁO: Không trích xuất được SOP]",
            "LOI: timeout",
            "LỖI: 429",
            "XOA_HANG",
            "XOA_DONG",
            "N/A",
            "NULL",
            "{}",
            "Phương pháp: Hòa tan mẫu trong nước:",
            "Phương pháp: Hòa tan mẫu,",
            "Phương pháp: Hòa tan mẫu...",
            "Phương pháp: Sắc ký lỏng (C18",
        ):
            self.assertFalse(
                tcnl_reconciler._is_valid_short_sop(invalid_sop),
                f"Expected False for invalid/lazy/truncated SOP: {invalid_sop!r}",
            )

    def test_tcnl_generate_methods_skips_retry_for_valid_short_and_retries_invalid(self):
        # 1. Valid short SOPs -> zero retry calls (1 total AI call)
        calls_valid = []

        def fake_ai_valid(*args, **kwargs):
            calls_valid.append(kwargs.get("task_label"))
            return json.dumps({
                "Tạp chất A": "Cách tiến hành: Theo tiêu chuẩn của nhà sản xuất.",
                "Cảm quan": "Phương pháp: Quan sát bằng mắt thường. Yêu cầu: Bột kết tinh màu trắng.",
            }, ensure_ascii=False)

        with patch("core.processing.tcnl_reconciler.call_ai_engine_compat", side_effect=fake_ai_valid):
            res_ok = tcnl_reconciler.tcnl_generate_methods(
                uploaded_files_all=None,
                criteria_list=[
                    {"ten": "Tạp chất A", "gioi_han": "Không quá 0,1%"},
                    {"ten": "Cảm quan", "gioi_han": "Bột trắng"},
                ],
                provider="Google API",
                model="gemini-4-hydrogen",
                google_keys=["K1"],
                openai_keys=None,
                chunk_size=6,
                max_workers=1,
                bilingual=False,
                files_data=[{"file_name": "x.pdf", "mime_type": "text/plain", "data": "AA=="}],
            )
        self.assertEqual(len(calls_valid), 1, "Valid short SOPs must NOT trigger retry")
        self.assertEqual(res_ok["Tạp chất A"], "Cách tiến hành: Theo tiêu chuẩn của nhà sản xuất.")

        # 2. Lazy / empty / truncated SOP -> triggers retry (2 total AI calls)
        calls_bad = []

        def fake_ai_bad(*args, **kwargs):
            calls_bad.append(args[0])
            if len(calls_bad) == 1:
                return json.dumps({
                    "Tạp chất A": "Theo yêu cầu chuyên luận",
                    "Cảm quan": "",
                    "Độ tan": "Phương pháp: Thử độ tan trong nước (",
                }, ensure_ascii=False)
            return json.dumps({
                "Tạp chất A": "Cách tiến hành: Theo tiêu chuẩn của nhà sản xuất.",
                "Cảm quan": "Phương pháp: Quan sát bằng mắt thường. Yêu cầu: Bột kết tinh màu trắng.",
                "Độ tan": "Phương pháp: Thử độ tan trong nước. Yêu cầu: Dễ tan trong nước, khó tan trong ethanol.",
            }, ensure_ascii=False)

        with patch("core.processing.tcnl_reconciler.call_ai_engine_compat", side_effect=fake_ai_bad):
            res_retried = tcnl_reconciler.tcnl_generate_methods(
                uploaded_files_all=None,
                criteria_list=[
                    {"ten": "Tạp chất A", "gioi_han": "Không quá 0,1%"},
                    {"ten": "Cảm quan", "gioi_han": "Bột trắng"},
                    {"ten": "Độ tan", "gioi_han": "Dễ tan"},
                ],
                provider="Google API",
                model="gemini-4-hydrogen",
                google_keys=["K1"],
                openai_keys=None,
                chunk_size=6,
                max_workers=1,
                bilingual=False,
                files_data=[{"file_name": "x.pdf", "mime_type": "text/plain", "data": "AA=="}],
            )
        self.assertEqual(len(calls_bad), 2, "Lazy/empty/truncated SOPs must trigger retry")
        self.assertIn("nhà sản xuất", res_retried["Tạp chất A"])
        self.assertIn("màu trắng", res_retried["Cảm quan"])
        self.assertIn("Dễ tan trong nước", res_retried["Độ tan"])


# =====================================================================
# 9. Live 2026-12-09 Pricing, Updated PRESETS & UI Defaults/Tip (3.16-3.17)
# =====================================================================
class TestPricingPresetsAndUiDefaults(unittest.TestCase):
    def test_live_2026_12_09_pricing_and_presets(self):
        expected_rates = {
            "gemini-4-neon": {"input": 3.00, "cached_input": 0.15, "output": 15.00},
            "gemini-4-carbon": {"input": 4.00, "cached_input": 0.20, "output": 20.00},
            "gemini-4-hydrogen": {"input": 1.50, "cached_input": 0.075, "output": 7.50},
            "gemini-3.8-flash": {"input": 0.75, "cached_input": 0.075, "output": 3.75},
            "gemini-3.6-flash": {"input": 0.75, "cached_input": 0.075, "output": 3.75},
            "gemini-3.5-flash-lite": {"input": 0.30, "cached_input": 0.0375, "output": 2.50},
            "gemini-3.1-pro-preview": {"input": 2.00, "cached_input": 0.50, "output": 12.00},
            "gemini-3.1-flash-lite": {"input": 0.10, "cached_input": 0.025, "output": 0.40},
            "gemma-4-31b-it": {"input": 0.00, "cached_input": 0.00, "output": 0.00},
            "gemma-4-26b-a4b-it": {"input": 0.00, "cached_input": 0.00, "output": 0.00},
            "deepseek-flash": {"input": 0.15, "cached_input": 0.003, "output": 0.60},
            "deepseek-v4-pro": {"input": 0.66, "cached_input": 0.022, "output": 1.98},
            "gpt-4o": {"input": 2.50, "cached_input": 1.25, "output": 10.00},
            "gpt-4o-mini": {"input": 0.15, "cached_input": 0.075, "output": 0.60},
        }
        for model_id, rates in expected_rates.items():
            self.assertEqual(token_tracker.MODEL_PRICING_PER_1M_USD.get(model_id), rates)

        # Verify 95% cache cost estimation on gemini-4-hydrogen
        cost = token_tracker.estimate_cost_usd(
            "gemini-4-hydrogen",
            input_tokens=1_000_000,
            cached_input_tokens=900_000,
            output_tokens=100_000,
            thinking_tokens=0,
        )
        # (100K * 1.50 + 900K * 0.075 + 100K * 7.50) / 1M = 0.15 + 0.0675 + 0.75 = 0.9675
        self.assertAlmostEqual(cost, 0.9675, places=6)

        # Presets A2 (balanced), B2 (economy), max_accuracy
        bal = model_routing.PRESETS["balanced"]["tiers"]
        self.assertEqual(bal["reasoning"]["primary"]["model"], "gemini-4-neon")
        self.assertEqual(bal["reasoning"]["thinking_level"], "low")
        self.assertEqual(bal["extraction"]["primary"]["model"], "gemini-4-hydrogen")
        self.assertEqual(bal["extraction"]["thinking_level"], "low")
        self.assertEqual(bal["fast"]["primary"]["model"], "gemini-3.5-flash-lite")
        self.assertEqual(bal["fast"]["thinking_level"], "minimal")
        self.assertEqual(bal["fallback_open_weight"]["primary"]["model"], "gemma-4-31b-it")

        eco = model_routing.PRESETS["economy"]["tiers"]
        self.assertEqual(eco["reasoning"]["primary"]["model"], "gemini-4-hydrogen")
        self.assertEqual(eco["reasoning"]["thinking_level"], "low")
        self.assertEqual(eco["extraction"]["primary"]["model"], "gemini-3.5-flash-lite")
        self.assertEqual(eco["extraction"]["thinking_level"], "low")
        self.assertEqual(eco["fast"]["primary"]["model"], "gemini-3.5-flash-lite")
        self.assertEqual(eco["fast"]["thinking_level"], "minimal")
        self.assertEqual(eco["fallback_open_weight"]["primary"]["model"], "gemma-4-26b-a4b-it")

        acc = model_routing.PRESETS["max_accuracy"]["tiers"]
        self.assertEqual(acc["reasoning"]["primary"]["model"], "gemini-4-carbon")
        self.assertEqual(acc["reasoning"]["thinking_level"], "high")
        self.assertEqual(acc["extraction"]["primary"]["model"], "gemini-4-hydrogen")
        self.assertEqual(acc["extraction"]["thinking_level"], "medium")
        self.assertEqual(acc["fast"]["primary"]["model"], "gemini-3.8-flash")
        self.assertEqual(acc["fast"]["thinking_level"], "low")

    def test_ui_defaults_zero_bilingual_warning_and_tab3_routing_tip(self):
        class _WarningCapture(logging.Handler):
            def __init__(self):
                super().__init__()
                self.records = []

            def emit(self, record):
                self.records.append(self.format(record))

        def run_tcnl():
            from ui_modules import ui_tcnl
            ui_tcnl.render_tcnl()

        def run_ho_so():
            from ui_modules import ui_ho_so
            ui_ho_so.render_ho_so()

        def run_mgr():
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager as km, model_routing as mr, token_tracker as tt
            from ui_modules import ui_api_key

            td = st.session_state["_cost_opt_td"]
            with patch.object(km, "API_KEY_FILE", os.path.join(td, "api_key.json")), \
                 patch.object(km, "MODEL_CONFIG_FILE", os.path.join(td, "model_config.json")), \
                 patch.object(mr, "ROUTING_CONFIG_FILE", os.path.join(td, "model_routing_config.json")), \
                 patch.object(tt, "TOKEN_USAGE_FILE", os.path.join(td, "token_usage.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        with tempfile.TemporaryDirectory() as tmpdir:
            ak_path = os.path.join(tmpdir, "api_key.json")
            rt_path = os.path.join(tmpdir, "model_routing_config.json")
            with open(ak_path, "w", encoding="utf-8") as f:
                json.dump({"last_cleared_month": "2026-12", "keys": []}, f)
            model_routing.save_routing_config(model_routing.default_routing_config(), rt_path)

            capture = _WarningCapture()
            st_logger = logging.getLogger("streamlit")
            st_logger.addHandler(capture)
            try:
                with patch.object(key_manager, "API_KEY_FILE", ak_path), \
                     patch.object(model_routing, "ROUTING_CONFIG_FILE", rt_path):
                    at_tcnl = AppTest.from_function(run_tcnl)
                    at_tcnl.run()
                    self.assertFalse(at_tcnl.exception, f"ui_tcnl failed: {at_tcnl.exception}")

                    num_map_tcnl = {getattr(w, "key", None): w.value for w in at_tcnl.number_input}
                    self.assertEqual(num_map_tcnl.get("tcnl_chunk_size_input"), 6)
                    self.assertEqual(num_map_tcnl.get("tcnl_max_workers_input"), 3)

                    at_hs = AppTest.from_function(run_ho_so)
                    at_hs.run()
                    self.assertFalse(at_hs.exception, f"ui_ho_so failed: {at_hs.exception}")

                    num_map_hs = {getattr(w, "key", None): w.value for w in at_hs.number_input}
                    self.assertEqual(num_map_hs.get("ho_so_chunk_size_input"), 6)
                    self.assertEqual(num_map_hs.get("ho_so_max_workers_input"), 3)
            finally:
                st_logger.removeHandler(capture)

            bilingual_warnings = [
                msg for msg in capture.records
                if "tcnl_bilingual_toggle" in msg and "Session State API" in msg
            ]
            self.assertEqual(bilingual_warnings, [], f"Unexpected bilingual toggle warning: {bilingual_warnings}")

            # Tab 3 renders get_routing_pricing_tip_markdown() in st.info
            at_mgr = AppTest.from_function(run_mgr)
            at_mgr.session_state["_cost_opt_td"] = tmpdir
            at_mgr.run()
            self.assertFalse(at_mgr.exception, f"ui_api_key failed: {at_mgr.exception}")
            tip_expected = model_routing.get_routing_pricing_tip_markdown()
            info_texts = [getattr(inf, "value", "") for inf in at_mgr.info]
            self.assertIn(tip_expected, info_texts)

        # Verify zero hardcoded model IDs in ui_modules/*.py
        forbidden_re = re.compile(r"gemini-|gemma-|deepseek-|api_dek|ui_cache\.dat")
        for ui_path in sorted(glob.glob(os.path.join(ROOT_DIR, "ui_modules", "*.py"))):
            with open(ui_path, "r", encoding="utf-8") as f:
                content = f.read()
            matches = forbidden_re.findall(content)
            self.assertEqual(matches, [], f"Hardcoded model/secret token in {ui_path}: {matches}")

        # Verify node_phase_2_deep_extract_v2 signature default chunk_size == 6
        import inspect
        sig = inspect.signature(hsnl_extractor.node_phase_2_deep_extract_v2)
        self.assertEqual(sig.parameters["chunk_size"].default, 6)


if __name__ == "__main__":
    unittest.main()

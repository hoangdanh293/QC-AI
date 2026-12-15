# -*- coding: utf-8 -*-
"""
Offline Tests for Phase 3.5 & 3.6:
- core/model_routing.py (presets, custom auto-detect, atomic save/load, fallback chains)
- core/key_manager.py (task-tier resolver with routing config + DeepSeek/OpenAI/Google)
- core/ai_handler.py (tier routing, auto/cross-provider fallback, DeepSeek + Vision guard)
- core/token_tracker.py (Google/OpenAI/DeepSeek sync & stream usage, concurrency, 90d pruning, ring buffer, CSV, budget alerts)

100% offline: uses TemporaryDirectory & mocks; zero live network calls; zero repo-root file writes.
"""

import base64
import concurrent.futures
import datetime
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fitz

from core import ai_handler, key_manager, model_routing, token_tracker


def _make_text_pdf_b64(text: str = "Potassium Sorbate Assay 98.0 to 102.0 percent USP monograph") -> str:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    raw = doc.tobytes()
    doc.close()
    return base64.b64encode(raw).decode("ascii")


def _make_scanned_pdf_b64(pages: int = 2) -> str:
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page()
    raw = doc.tobytes()
    doc.close()
    return base64.b64encode(raw).decode("ascii")


class TestModelRoutingConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = os.path.join(self.tmp.name, "model_routing_config.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_missing_does_not_create_file_and_returns_balanced_defaults(self):
        self.assertFalse(os.path.exists(self.cfg_path))
        cfg = model_routing.load_routing_config(self.cfg_path)
        self.assertFalse(os.path.exists(self.cfg_path), "load_routing_config must use create_if_missing=False")
        self.assertEqual(cfg["preset"], "balanced")
        self.assertTrue(cfg["enable_auto_fallback"])
        self.assertFalse(cfg["allow_cross_provider_fallback"])
        self.assertEqual(cfg["global_fallback_order"], ["Google API", "DeepSeek", "OpenAI"])
        self.assertEqual(cfg["tiers"]["reasoning"]["primary"], {"provider": "Google API", "model": "gemini-4-neon"})
        self.assertEqual(cfg["tiers"]["extraction"]["primary"], {"provider": "Google API", "model": "gemini-4-hydrogen"})
        self.assertEqual(cfg["tiers"]["fast"]["primary"], {"provider": "Google API", "model": "gemini-3.5-flash-lite"})
        self.assertEqual(cfg["tiers"]["fallback_open_weight"]["primary"], {"provider": "Google API", "model": "gemma-4-31b-it"})

    def test_presets_preserve_flags_auto_custom_and_reset(self):
        # Set custom limits and flags first
        base = model_routing.load_routing_config(self.cfg_path)
        base["allow_cross_provider_fallback"] = True
        base["enable_auto_fallback"] = False
        base["monthly_token_limits"] = {"gemini-4-neon": 500000}
        saved = model_routing.save_routing_config(base, self.cfg_path)
        self.assertEqual(saved["preset"], "balanced")
        self.assertTrue(os.path.isfile(self.cfg_path))

        # Apply economy preset while preserving flags & limits
        econ = model_routing.apply_preset("economy", preserve_limits_and_flags=True, config_path=self.cfg_path)
        self.assertEqual(econ["preset"], "economy")
        self.assertEqual(econ["tiers"]["reasoning"]["primary"]["model"], "gemini-4-hydrogen")
        self.assertTrue(econ["allow_cross_provider_fallback"])
        self.assertFalse(econ["enable_auto_fallback"])
        self.assertEqual(econ["monthly_token_limits"], {"gemini-4-neon": 500000})

        # Apply max_accuracy preset
        max_acc = model_routing.apply_preset("max_accuracy", preserve_limits_and_flags=True, config_path=self.cfg_path)
        self.assertEqual(max_acc["preset"], "max_accuracy")
        self.assertEqual(max_acc["tiers"]["reasoning"]["primary"]["model"], "gemini-4-carbon")
        self.assertEqual(max_acc["tiers"]["reasoning"]["thinking_level"], "high")
        self.assertEqual(max_acc["tiers"]["extraction"]["max_output_tokens"], 32768)

        # Manual edit with preset still tagged "max_accuracy" -> auto-switches to "custom"
        max_acc["tiers"]["fast"]["primary"] = {"provider": "DeepSeek", "model": "deepseek-flash"}
        custom_saved = model_routing.save_routing_config(max_acc, self.cfg_path)
        self.assertEqual(custom_saved["preset"], "custom")
        reloaded = model_routing.load_routing_config(self.cfg_path)
        self.assertEqual(reloaded["preset"], "custom")
        self.assertEqual(reloaded["tiers"]["fast"]["primary"], {"provider": "DeepSeek", "model": "deepseek-flash"})

        # reset_routing_config restores full factory balanced defaults
        reset = model_routing.reset_routing_config(self.cfg_path)
        self.assertEqual(reset["preset"], "balanced")
        self.assertTrue(reset["enable_auto_fallback"])
        self.assertFalse(reset["allow_cross_provider_fallback"])
        self.assertEqual(reset["monthly_token_limits"], {})
        self.assertEqual(reset["tiers"]["reasoning"]["primary"]["model"], "gemini-4-neon")

    def test_corrupt_config_not_overwritten_and_backed_up(self):
        corrupt_text = "{invalid routing json!!!"
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            f.write(corrupt_text)

        loaded = model_routing.load_routing_config(self.cfg_path)
        self.assertEqual(loaded["preset"], "balanced")
        with open(self.cfg_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_text)
        baks = [n for n in os.listdir(self.tmp.name) if n.startswith("model_routing_config.json.corrupt.") and n.endswith(".bak")]
        self.assertEqual(len(baks), 1)

    def test_get_tier_config_and_fallback_chain_controls(self):
        with patch.object(model_routing, "ROUTING_CONFIG_FILE", self.cfg_path):
            # Unknown tier maps safely to extraction and returns a deep copy
            unknown = model_routing.get_tier_config("unknown_tier")
            unknown["primary"]["model"] = "mutated"
            again = model_routing.get_tier_config("extraction")
            self.assertEqual(again["primary"]["model"], "gemini-4-hydrogen")

            # enable_auto_fallback=False -> []
            cfg = model_routing.default_routing_config()
            cfg["enable_auto_fallback"] = False
            self.assertEqual(
                model_routing.get_fallback_chain_for_task("reasoning", "Google API", "gemini-4-neon", config=cfg),
                [],
            )

            # allow_cross_provider_fallback=False -> excludes cross-provider entries
            cfg["enable_auto_fallback"] = True
            cfg["allow_cross_provider_fallback"] = False
            cfg["tiers"]["reasoning"]["fallbacks"] = [
                {"provider": "DeepSeek", "model": "deepseek-v4-pro"},
                {"provider": "Google API", "model": "gemini-3.8-flash"},
            ]
            chain_same = model_routing.get_fallback_chain_for_task("reasoning", "Google API", "gemini-4-neon", config=cfg)
            self.assertEqual(chain_same, [{"provider": "Google API", "model": "gemini-3.8-flash"}])

            # allow_cross_provider_fallback=True -> includes DeepSeek and OpenAI in global_fallback_order
            cfg["allow_cross_provider_fallback"] = True
            chain_cross = model_routing.get_fallback_chain_for_task("reasoning", "Google API", "gemini-4-neon", config=cfg)
            provs = [c["provider"] for c in chain_cross]
            self.assertIn("DeepSeek", provs)
            self.assertIn("OpenAI", provs)
            self.assertNotIn({"provider": "Google API", "model": "gemini-4-neon"}, chain_cross)


class TestTaskTierResolverWithRouting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.api_path = os.path.join(self.tmp.name, "api_key.json")
        self.mc_path = os.path.join(self.tmp.name, "model_config.json")
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        with open(self.mc_path, "w", encoding="utf-8") as f:
            json.dump(key_manager.DEFAULT_MODELS, f)

    def tearDown(self):
        self.tmp.cleanup()

    def test_custom_routing_priority_and_deepseek_openai_google(self):
        keys = [
            {"id": "1", "provider": "Google API", "model": "gemini-4-hydrogen", "key_string": "GK1", "is_active": True},
            {"id": "2", "provider": "DeepSeek", "model": "deepseek-v4-pro", "key_string": "DS1", "is_active": True},
            {"id": "3", "provider": "DeepSeek", "model": "deepseek-flash", "key_string": "DS2", "is_active": True},
            {"id": "4", "provider": "OpenAI", "model": "gpt-4o", "key_string": "OA1", "is_active": True},
        ]
        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            key_manager.save_api_keys({"last_cleared_month": "2026-12", "keys": keys})

            # Missing model_routing_config.json -> balanced defaults pick canonical primary for active Google API provider
            self.assertFalse(os.path.exists(self.rt_path))
            self.assertEqual(key_manager.get_default_model_for_task("reasoning"), ("Google API", "gemini-4-neon"))
            self.assertEqual(key_manager.get_default_model_for_task("reasoning", provider_preference="DeepSeek"), ("DeepSeek", "deepseek-v4-pro"))
            self.assertEqual(key_manager.get_default_model_for_task("extraction", provider_preference="DeepSeek"), ("DeepSeek", "deepseek-flash"))
            self.assertEqual(key_manager.get_default_model_for_task("reasoning", provider_preference="OpenAI"), ("OpenAI", "gpt-4o"))
            self.assertFalse(os.path.exists(self.rt_path))

            # Custom routing config in temp dir prioritizes DeepSeek for reasoning & OpenAI for fast
            cfg = model_routing.default_routing_config()
            cfg["tiers"]["reasoning"]["primary"] = {"provider": "DeepSeek", "model": "deepseek-v4-pro"}
            cfg["tiers"]["fast"]["primary"] = {"provider": "OpenAI", "model": "gpt-4o"}
            model_routing.save_routing_config(cfg, self.rt_path)

            self.assertEqual(key_manager.get_default_model_for_task("reasoning"), ("DeepSeek", "deepseek-v4-pro"))
            self.assertEqual(key_manager.get_default_model_for_task("fast"), ("OpenAI", "gpt-4o"))


class TestAIHandlerRoutingAndDeepSeek(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        self.usage_path = os.path.join(self.tmp.name, "token_usage.json")
        self.p_rt = patch.object(model_routing, "ROUTING_CONFIG_FILE", self.rt_path)
        self.p_tok = patch.object(token_tracker, "TOKEN_USAGE_FILE", self.usage_path)
        self.p_rt.start()
        self.p_tok.start()
        ai_handler.clear_ai_caches()

    def tearDown(self):
        ai_handler.clear_ai_caches()
        self.p_tok.stop()
        self.p_rt.stop()
        self.tmp.cleanup()

    def test_task_tier_fallback_and_tier_defaults_and_parallel(self):
        seen_calls = []
        seen_configs = []

        class FakeModels:
            def generate_content(self, model, contents, config):
                seen_calls.append(model)
                seen_configs.append(config)
                if model == "gemini-4-neon":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                return SimpleNamespace(
                    text='{"ok": true}',
                    candidates=[],
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=100,
                        cached_content_token_count=20,
                        candidates_token_count=40,
                        thoughts_token_count=10,
                        total_token_count=150,
                    ),
                )

            def generate_content_stream(self, model, contents, config):
                seen_calls.append(f"stream:{model}")
                if model == "gemini-4-neon":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                return iter([
                    SimpleNamespace(text="hello ", candidates=[], usage_metadata=None),
                    SimpleNamespace(
                        text="",
                        candidates=[],
                        usage_metadata=SimpleNamespace(
                            prompt_token_count=50,
                            cached_content_token_count=0,
                            candidates_token_count=12,
                            thoughts_token_count=3,
                            total_token_count=65,
                        ),
                    ),
                ])

        fake_client = SimpleNamespace(models=FakeModels(), files=MagicMock(), caches=MagicMock())
        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            out = ai_handler.call_ai_engine(
                "sys", "usr", "Google API", "gemini-4-neon", is_json=True, task_tier="reasoning"
            )
            streamed = "".join(
                ai_handler.call_ai_engine_stream(
                    "sys", "usr", "Google API", "gemini-4-neon", is_json=True, task_tier="reasoning"
                )
            )

        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(streamed, "hello ")
        self.assertEqual(seen_calls, ["gemini-4-neon", "gemini-3.1-pro-preview", "stream:gemini-4-neon", "stream:gemini-3.1-pro-preview"])
        # Tier 1 defaults applied: temperature=0.0, thinking_level="low", max_output_tokens=16384
        self.assertEqual(seen_configs[0].temperature, 0.0)
        self.assertEqual(seen_configs[0].max_output_tokens, 16384)
        self.assertIn("low", str(seen_configs[0].thinking_config.thinking_level).lower())

        # Parallel forwards task_tier & fallback_models
        tasks = [
            {
                "index": 0,
                "system_instruction": "sys",
                "user_content": "usr",
                "provider": "Google API",
                "model": "gemini-4-neon",
                "task_tier": "reasoning",
                "fallback_models": ["gemini-3.8-flash"],
            }
        ]
        seen_calls.clear()
        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            results, errs = ai_handler.call_ai_engine_parallel(tasks, max_workers=1)
        self.assertEqual(errs, {})
        self.assertEqual(results, ['{"ok": true}'])
        self.assertEqual(seen_calls, ["gemini-4-neon", "gemini-3.8-flash"])

        # enable_auto_fallback=False stops on primary failure without trying fallbacks
        cfg = model_routing.default_routing_config()
        cfg["enable_auto_fallback"] = False
        model_routing.save_routing_config(cfg, self.rt_path)
        seen_calls.clear()
        with patch("core.ai_handler.get_active_keys", return_value=["KEY_1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            with self.assertRaises(Exception):
                ai_handler.call_ai_engine("sys", "usr", "Google API", "gemini-4-neon", task_tier="reasoning")
        self.assertEqual(seen_calls, ["gemini-4-neon"])

    def test_cross_provider_fallback_google_to_deepseek_to_openai_sync_and_stream(self):
        cfg = model_routing.default_routing_config()
        cfg["enable_auto_fallback"] = True
        cfg["allow_cross_provider_fallback"] = True
        cfg["global_fallback_order"] = ["Google API", "DeepSeek", "OpenAI"]
        cfg["tiers"]["reasoning"]["fallbacks"] = [
            {"provider": "DeepSeek", "model": "deepseek-v4-pro"},
            {"provider": "OpenAI", "model": "gpt-4o"},
        ]
        model_routing.save_routing_config(cfg, self.rt_path)

        attempts = []

        class FailingGoogleModels:
            def generate_content(self, model, contents, config):
                attempts.append(("Google API", model))
                raise RuntimeError("429 Google exhausted")

            def generate_content_stream(self, model, contents, config):
                attempts.append(("Google API:stream", model))
                raise RuntimeError("429 Google exhausted")

        class FakeCompletions:
            def __init__(self, prov):
                self.prov = prov

            def create(self, **kwargs):
                attempts.append((self.prov, kwargs["model"], kwargs.get("stream", False)))
                if self.prov == "DeepSeek":
                    raise RuntimeError("DeepSeek busy")
                if kwargs.get("stream"):
                    return iter([
                        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="oa_stream"))], usage=None),
                        SimpleNamespace(
                            choices=[],
                            usage=SimpleNamespace(prompt_tokens=20, completion_tokens=5, total_tokens=25),
                        ),
                    ])
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="oa_sync"))],
                    usage=SimpleNamespace(prompt_tokens=30, completion_tokens=10, total_tokens=40),
                )

        def fake_openai_ctor(api_key, base_url=None):
            prov = "DeepSeek" if base_url == ai_handler.DEEPSEEK_BASE_URL else "OpenAI"
            return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions(prov)))

        def fake_keys(prov, model):
            return [f"key-{prov}-{model}"]

        with patch("core.ai_handler._get_keys_to_try", side_effect=fake_keys), \
             patch("core.ai_handler._build_google_client", return_value=SimpleNamespace(models=FailingGoogleModels(), files=MagicMock(), caches=MagicMock())), \
             patch("core.ai_handler.openai.OpenAI", side_effect=fake_openai_ctor):
            res_sync = ai_handler.call_ai_engine("sys", "usr", "Google API", "gemini-4-neon", task_tier="reasoning")
            res_stream = "".join(ai_handler.call_ai_engine_stream("sys", "usr", "Google API", "gemini-4-neon", task_tier="reasoning"))

        self.assertEqual(res_sync, "oa_sync")
        self.assertEqual(res_stream, "oa_stream")
        self.assertIn(("DeepSeek", "deepseek-v4-pro", False), attempts)
        self.assertIn(("OpenAI", "gpt-4o", False), attempts)
        self.assertIn(("DeepSeek", "deepseek-v4-pro", True), attempts)
        self.assertIn(("OpenAI", "gpt-4o", True), attempts)

        summary = token_tracker.get_usage_summary(usage_file=self.usage_path)
        self.assertEqual(summary["by_model"]["gpt-4o"]["requests"], 2)
        self.assertEqual(summary["by_model"]["gpt-4o"]["fallback_hits"], 2)

    def test_deepseek_base_url_pdf_extraction_and_vision_guard_sync_and_stream(self):
        captured = []

        class FakeCompletions:
            def create(self, **kwargs):
                captured.append(kwargs)
                if kwargs.get("stream"):
                    return iter([
                        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="ds_ok"))], usage=None),
                        SimpleNamespace(
                            choices=[],
                            usage=SimpleNamespace(
                                prompt_tokens=100,
                                completion_tokens=20,
                                total_tokens=120,
                                prompt_cache_hit_tokens=60,
                            ),
                        ),
                    ])
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"ds": 1}'))],
                    usage=SimpleNamespace(
                        prompt_tokens=80,
                        completion_tokens=15,
                        total_tokens=95,
                        prompt_tokens_details=SimpleNamespace(cached_tokens=40),
                    ),
                )

        ctor_calls = []

        def fake_openai_ctor(**kwargs):
            ctor_calls.append(kwargs)
            return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

        text_pdf_files = [{"file_name": "mono.pdf", "mime_type": "application/pdf", "data": _make_text_pdf_b64()}]
        scan_pdf_files = [{"file_name": "scan.pdf", "mime_type": "application/pdf", "data": _make_scanned_pdf_b64(pages=2)}]
        img_files = [{"file_name": "img.png", "mime_type": "image/png", "data": "AA=="}]

        with patch("core.ai_handler._get_keys_to_try", return_value=["ds-key-1"]), \
             patch("core.ai_handler.openai.OpenAI", side_effect=fake_openai_ctor):
            # 1. Pure text + text PDF keeps deepseek-v4-pro
            out_txt = ai_handler.call_ai_engine("sys", "pure text", "DeepSeek", "deepseek-v4-pro", is_json=True)
            out_pdf = ai_handler.call_ai_engine("sys", "extract", "DeepSeek", "deepseek-v4-pro", files=text_pdf_files, is_json=True)

            # 2. Image or scanned PDF switches deepseek-v4-pro -> deepseek-flash (sync & stream)
            with self.assertLogs("core.ai_handler", level="INFO") as cm_sync:
                out_img = ai_handler.call_ai_engine("sys", "ocr", "DeepSeek", "deepseek-v4-pro", files=img_files)
            with self.assertLogs("core.ai_handler", level="INFO") as cm_stream:
                out_scan_stream = "".join(
                    ai_handler.call_ai_engine_stream("sys", "ocr", "DeepSeek", "deepseek-v4-pro", files=scan_pdf_files)
                )

        self.assertEqual(out_txt, '{"ds": 1}')
        self.assertEqual(out_pdf, '{"ds": 1}')
        self.assertEqual(out_img, '{"ds": 1}')
        self.assertEqual(out_scan_stream, "ds_ok")
        self.assertTrue(all(c.get("base_url") == "https://api.deepseek.com" for c in ctor_calls))
        self.assertEqual(captured[0]["model"], "deepseek-v4-pro")
        self.assertEqual(captured[1]["model"], "deepseek-v4-pro")
        self.assertTrue(any("Potassium Sorbate" in p.get("text", "") for p in captured[1]["messages"][1]["content"]))
        self.assertEqual(captured[2]["model"], "deepseek-flash")
        self.assertEqual(captured[3]["model"], "deepseek-flash")
        self.assertTrue(any("Vision guard" in line for line in cm_sync.output))
        self.assertTrue(any("Vision guard" in line for line in cm_stream.output))


class TestTokenTrackerAndBudgetAlerts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.usage_path = os.path.join(self.tmp.name, "token_usage.json")
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        self.p_tok = patch.object(token_tracker, "TOKEN_USAGE_FILE", self.usage_path)
        self.p_rt = patch.object(model_routing, "ROUTING_CONFIG_FILE", self.rt_path)
        self.p_tok.start()
        self.p_rt.start()
        token_tracker.reset_usage_stats(usage_file=self.usage_path)
        os.remove(self.usage_path)

    def tearDown(self):
        self.p_rt.stop()
        self.p_tok.stop()
        self.tmp.cleanup()

    def test_extractors_handle_none_and_magicmock_and_readonly_queries(self):
        self.assertEqual(
            token_tracker.extract_google_usage(None),
            {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "total_tokens": 0},
        )
        self.assertEqual(
            token_tracker.extract_google_usage(SimpleNamespace(usage_metadata=None)),
            {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "total_tokens": 0},
        )
        self.assertEqual(
            token_tracker.extract_google_usage(MagicMock()),
            {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "total_tokens": 0},
        )
        self.assertEqual(
            token_tracker.extract_openai_usage(MagicMock()),
            {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "total_tokens": 0},
        )

        # Read-only queries when token_usage.json is absent must NOT create file
        s = token_tracker.get_usage_summary(usage_file=self.usage_path)
        self.assertEqual(s["totals"]["requests"], 0)
        self.assertFalse(os.path.exists(self.usage_path))
        _ = token_tracker.evaluate_monthly_token_alerts({"gemini-4-neon": 1000}, usage_file=self.usage_path)
        self.assertFalse(os.path.exists(self.usage_path))
        csv_empty = token_tracker.export_usage_csv(usage_file=self.usage_path)
        self.assertIn("model,provider,requests", csv_empty)
        self.assertFalse(os.path.exists(self.usage_path))

    def test_openai_stream_options_fallback_and_early_close_not_recorded(self):
        calls = []

        class LegacyOpenAICompletions:
            def create(self, **kwargs):
                calls.append(dict(kwargs))
                if "stream_options" in kwargs:
                    raise TypeError("unexpected keyword argument 'stream_options'")
                return iter([
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="c1 "))], usage=None),
                    SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="c2"))], usage=None),
                    SimpleNamespace(
                        choices=[],
                        usage=SimpleNamespace(prompt_tokens=40, completion_tokens=10, total_tokens=50),
                    ),
                ])

        fake_oa = SimpleNamespace(chat=SimpleNamespace(completions=LegacyOpenAICompletions()))
        with patch("core.ai_handler._get_keys_to_try", return_value=["sk-1"]), \
             patch("core.ai_handler.openai.OpenAI", return_value=fake_oa):
            # 1. Early close after 1 chunk must NOT record completed run
            gen = ai_handler.call_ai_engine_stream("sys", "usr", "OpenAI", "gpt-4o")
            self.assertEqual(next(gen), "c1 ")
            gen.close()
            self.assertEqual(token_tracker.get_usage_summary(usage_file=self.usage_path)["totals"]["requests"], 0)

            # 2. Full consumption retries without stream_options and records final usage
            out = "".join(ai_handler.call_ai_engine_stream("sys", "usr", "OpenAI", "gpt-4o"))

        self.assertEqual(out, "c1 c2")
        self.assertTrue(any("stream_options" in c for c in calls))
        self.assertTrue(any("stream_options" not in c for c in calls))
        summ = token_tracker.get_usage_summary(usage_file=self.usage_path)
        self.assertEqual(summ["totals"]["requests"], 1)
        self.assertEqual(summ["totals"]["total_tokens"], 50)

    def test_16_thread_concurrency_90d_pruning_ring_buffer_csv_and_reset(self):
        # 16-thread concurrent writes
        def worker(i: int):
            return token_tracker.record_token_usage(
                provider="Google API",
                actual_model="gemini-3.8-flash",
                requested_model="gemini-3.8-flash",
                task_tier="extraction",
                input_tokens=100,
                cached_input_tokens=20,
                output_tokens=50,
                total_tokens=150,
                usage_file=self.usage_path,
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            futs = [pool.submit(worker, i) for i in range(120)]
            for f in futs:
                self.assertIsNotNone(f.result())

        with open(self.usage_path, "r", encoding="utf-8") as f:
            raw_json = json.load(f)
        self.assertEqual(raw_json["summary_by_model"]["gemini-3.8-flash"]["requests"], 120)
        self.assertEqual(raw_json["summary_by_model"]["gemini-3.8-flash"]["total_tokens"], 120 * 150)
        # 100-item recent_events ring buffer
        self.assertEqual(len(raw_json["recent_events"]), token_tracker.RECENT_EVENTS_MAX)

        # 90-day daily pruning
        base_day = datetime.date.today()
        for offset in (100, 95, 90, 89, 1, 0):
            d = (base_day - datetime.timedelta(days=offset)).strftime("%Y-%m-%d")
            token_tracker.record_token_usage(
                provider="DeepSeek",
                actual_model="deepseek-flash",
                input_tokens=10,
                output_tokens=5,
                total_tokens=15,
                timestamp=f"{d}T10:00:00",
                usage_file=self.usage_path,
            )
        with open(self.usage_path, "r", encoding="utf-8") as f:
            after_prune = json.load(f)
        self.assertNotIn((base_day - datetime.timedelta(days=100)).strftime("%Y-%m-%d"), after_prune["daily"])
        self.assertNotIn((base_day - datetime.timedelta(days=90)).strftime("%Y-%m-%d"), after_prune["daily"])
        self.assertIn((base_day - datetime.timedelta(days=89)).strftime("%Y-%m-%d"), after_prune["daily"])
        self.assertIn(base_day.strftime("%Y-%m-%d"), after_prune["daily"])

        # CSV export
        csv_txt = token_tracker.export_usage_csv(usage_file=self.usage_path)
        self.assertIn("gemini-3.8-flash", csv_txt)
        self.assertIn("deepseek-flash", csv_txt)

        # Reset clears file and session totals
        token_tracker.reset_usage_stats(usage_file=self.usage_path)
        self.assertEqual(token_tracker.get_session_token_total(), 0)
        self.assertEqual(token_tracker.get_usage_summary(usage_file=self.usage_path)["totals"]["requests"], 0)

    def test_monthly_budget_alerts_visual_only_never_blocks_ai_calls(self):
        now_dt = datetime.datetime.now().replace(microsecond=0)
        token_tracker.record_token_usage(
            provider="Google API",
            actual_model="gemini-4-neon",
            input_tokens=500,
            output_tokens=200,
            total_tokens=700,
            timestamp=now_dt,
            usage_file=self.usage_path,
        )
        token_tracker.record_token_usage(
            provider="Google API",
            actual_model="gemini-3.8-flash",
            input_tokens=600,
            output_tokens=250,
            total_tokens=850,
            timestamp=now_dt,
            usage_file=self.usage_path,
        )
        token_tracker.record_token_usage(
            provider="DeepSeek",
            actual_model="deepseek-flash",
            input_tokens=800,
            output_tokens=300,
            total_tokens=1100,
            timestamp=now_dt,
            usage_file=self.usage_path,
        )

        alerts = token_tracker.evaluate_monthly_token_alerts(
            {
                "gemini-4-neon": 1000,    # 70% -> ok
                "gemini-3.8-flash": 1000, # 85% -> warning
                "deepseek-flash": 1000,   # 110% -> exceeded
            },
            usage_file=self.usage_path,
            now=now_dt.date(),
        )
        self.assertEqual(alerts["gemini-4-neon"]["status"], "ok")
        self.assertEqual(alerts["gemini-3.8-flash"]["status"], "warning")
        self.assertEqual(alerts["deepseek-flash"]["status"], "exceeded")

        # Save exceeded monthly limit into routing config and verify call_ai_engine NEVER blocks
        cfg = model_routing.default_routing_config()
        cfg["monthly_token_limits"] = {"deepseek-flash": 1000}
        model_routing.save_routing_config(cfg, self.rt_path)

        fake_ds = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kw: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content="still_runs"))],
                        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                    )
                )
            )
        )
        with patch("core.ai_handler._get_keys_to_try", return_value=["ds-key"]), \
             patch("core.ai_handler.openai.OpenAI", return_value=fake_ds):
            res = ai_handler.call_ai_engine("sys", "usr", "DeepSeek", "deepseek-flash")
        self.assertEqual(res, "still_runs")

    def test_regression_malformed_cost_or_bucket_fields_do_not_crash_queries(self):
        with open(self.usage_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "version": 1,
                    "summary_by_model": {
                        "gemini-4-neon": {
                            "provider": "Google API",
                            "requests": "invalid",
                            "total_tokens": None,
                            "estimated_cost_usd": "NaN_or_bad",
                        }
                    },
                    "daily": {"2026-12-09": "not_a_dict"},
                    "by_tier": "not_a_dict",
                    "recent_events": ["not_a_dict"],
                },
                f,
            )
        summary = token_tracker.get_usage_summary(usage_file=self.usage_path)
        self.assertEqual(summary["totals"]["estimated_cost_usd"], 0.0)
        csv_txt = token_tracker.export_usage_csv(usage_file=self.usage_path)
        self.assertIn("gemini-4-neon", csv_txt)


if __name__ == "__main__":
    unittest.main()

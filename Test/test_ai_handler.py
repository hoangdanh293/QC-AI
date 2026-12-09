# -*- coding: utf-8 -*-
"""
Offline Tests for core/ai_handler.py (Milestone 1.12: AI-003, AI-005, AI-006, AI-007, AI-012).
100% offline using mocks & in-memory PyMuPDF PDFs; zero live network calls.
"""

import base64
import inspect
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fitz
from google.genai import types

from core import ai_handler, model_routing, token_tracker
from core.processing import prompt_builders


class TestAIHandlerContracts(unittest.TestCase):
    def setUp(self):
        self._iso_tmp = tempfile.TemporaryDirectory()
        self._p_tok = patch.object(
            token_tracker,
            "TOKEN_USAGE_FILE",
            os.path.join(self._iso_tmp.name, "token_usage.json"),
        )
        self._p_rt = patch.object(
            model_routing,
            "ROUTING_CONFIG_FILE",
            os.path.join(self._iso_tmp.name, "model_routing_config.json"),
        )
        self._p_tok.start()
        self._p_rt.start()

    def tearDown(self):
        self._p_rt.stop()
        self._p_tok.stop()
        self._iso_tmp.cleanup()

    def test_signatures_and_parallel_forwarding(self):
        expected_params = {"files", "is_json", "response_schema", "thinking_level", "max_output_tokens", "use_explicit_cache"}
        sig_sync = inspect.signature(ai_handler.call_ai_engine)
        sig_stream = inspect.signature(ai_handler.call_ai_engine_stream)
        self.assertTrue(expected_params.issubset(sig_sync.parameters.keys()))
        self.assertTrue(expected_params.issubset(sig_stream.parameters.keys()))

        captured = []

        def fake_call(**kwargs):
            captured.append(kwargs)
            return '{"ok": true}'

        tasks = [
            {
                "index": 0,
                "system_instruction": "sys",
                "user_content": "usr",
                "provider": "Google API",
                "model": "gemini-3.8-flash",
                "is_json": True,
                "temperature": 0.2,
                "files": [{"file_name": "a.txt", "mime_type": "text/plain", "data": "QQ=="}],
                "response_schema": {"type": "object"},
                "thinking_level": "low",
                "max_output_tokens": 2048,
            },
            {
                "index": 1,
                "system_instruction": "sys2",
                "user_content": "usr2",
                "provider": "Google API",
                "model": "gemini-3.8-flash",
                "use_explicit_cache": True,
            },
        ]
        with patch("core.ai_handler.call_ai_engine", side_effect=fake_call):
            results, errs = ai_handler.call_ai_engine_parallel(tasks, max_workers=1)

        self.assertEqual(errs, {})
        self.assertEqual(results, ['{"ok": true}', '{"ok": true}'])
        self.assertEqual(len(captured), 2)
        by_sys = {item["system_instruction"]: item for item in captured}
        self.assertEqual(by_sys["sys"]["files"], tasks[0]["files"])
        self.assertTrue(by_sys["sys"]["is_json"])
        self.assertEqual(by_sys["sys"]["response_schema"], {"type": "object"})
        self.assertEqual(by_sys["sys"]["thinking_level"], "low")
        self.assertEqual(by_sys["sys"]["max_output_tokens"], 2048)
        self.assertFalse(by_sys["sys"]["use_explicit_cache"])
        self.assertTrue(by_sys["sys2"]["use_explicit_cache"])

    def test_thinking_config_generation_gating(self):
        # Gemini 3 / 4 -> thinking_level (never thinking_budget)
        cfg_3 = ai_handler._build_thinking_config("gemini-3.8-flash", "LOW")
        self.assertIsNotNone(cfg_3)
        self.assertIsNone(cfg_3.thinking_budget)
        self.assertIn("low", str(cfg_3.thinking_level).lower())

        cfg_4 = ai_handler._build_thinking_config("gemini-4-neon", "HIGH")
        self.assertIsNotNone(cfg_4)
        self.assertIsNone(cfg_4.thinking_budget)
        self.assertIn("high", str(cfg_4.thinking_level).lower())

        # Gemini 2.5 -> thinking_budget (never thinking_level)
        cfg_25 = ai_handler._build_thinking_config("gemini-2.5-flash", "low")
        self.assertIsNotNone(cfg_25)
        self.assertEqual(cfg_25.thinking_budget, 1024)
        self.assertIsNone(cfg_25.thinking_level)

        # Gemma -> omitted (None)
        self.assertIsNone(ai_handler._build_thinking_config("gemma-4-31b-it", "low"))
        self.assertIsNone(ai_handler._build_thinking_config("gemma-3-27b-it", "high"))

    def test_alias_resolution_before_get_keys_to_try_and_key_hygiene(self):
        seen_lookup = []

        def fake_get_active_keys(provider, model):
            seen_lookup.append((provider, model))
            return ["", "[GIẢI MÃ THẤT BẠI]", "enc:gAAAAAB...", "AIzaValidKey1"]

        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(text='{"ok": 1}', candidates=[])

        with patch("core.ai_handler.get_active_keys", side_effect=fake_get_active_keys), \
             patch("core.ai_handler._build_google_client", return_value=mock_client):
            out = ai_handler.call_ai_engine(
                "sys", "usr", "Google API", "gemini-3.7-flash", is_json=True
            )

        self.assertEqual(out, '{"ok": 1}')
        # Alias resolved BEFORE _get_keys_to_try
        self.assertEqual(seen_lookup[0], ("Google API", "gemini-3.8-flash"))

        # _get_keys_to_try rejects placeholder & enc: keys if load_api_keys has only junk
        with patch("core.ai_handler.get_active_keys", return_value=["", "[GIẢI MÃ THẤT BẠI]", "enc:abc"]), \
             patch("core.key_manager.load_api_keys", return_value={"keys": [
                 {"provider": "Google API", "is_active": True, "key_string": "[GIẢI MÃ THẤT BẠI]"},
                 {"provider": "Google API", "is_active": True, "key_string": "enc:still_encrypted"},
             ]}):
            with self.assertRaises(Exception):
                ai_handler._get_keys_to_try("Google API", "gemini-3.8-flash")

    def test_gemma_4_native_system_instruction_json_and_array_framing(self):
        schema = {"type": "object", "properties": {"x": {"type": "string"}}}
        contents, cfg, is_gemma = ai_handler._build_google_contents_and_config(
            target_model="gemma-4-31b-it",
            system_instruction="SYSTEM RULES",
            user_content="USER PROMPT",
            is_json=True,
            temperature=0.0,
            safety_settings=[],
            response_schema=schema,
            thinking_level="high",
            max_output_tokens=1024,
        )
        self.assertTrue(is_gemma)
        self.assertEqual(contents, "USER PROMPT")
        self.assertEqual(cfg.system_instruction, "SYSTEM RULES")
        self.assertEqual(cfg.response_mime_type, "application/json")
        self.assertEqual(cfg.response_schema, schema)
        self.assertEqual(cfg.max_output_tokens, 1024)
        self.assertIsNone(cfg.thinking_config)

        # Legacy Gemma array framing must NOT force '{'
        prefix_arr = ai_handler._build_gemma_json_prefix("Trả về duy nhất một JSON Array", "", is_json=True)
        self.assertIn("'['", prefix_arr)
        self.assertNotIn("'{'", prefix_arr)

        prefix_obj = ai_handler._build_gemma_json_prefix("Trả về JSON object", "", is_json=True)
        self.assertIn("'{'", prefix_obj)

    def test_max_tokens_finish_reason_logs_warning(self):
        resp = SimpleNamespace(
            text="truncated",
            candidates=[SimpleNamespace(finish_reason=types.FinishReason.MAX_TOKENS)],
        )
        with self.assertLogs("core.ai_handler", level="WARNING") as cm:
            ai_handler._check_finish_reason_max_tokens(resp, "gemini-3.8-flash")
        self.assertTrue(any("MAX_TOKENS" in line for line in cm.output))

    def test_openai_pdf_text_and_scanned_pdf_fallback_and_file_name_and_array_omits_json_object(self):
        # 1. Text PDF (>= 40 chars)
        doc_text = fitz.open()
        page = doc_text.new_page()
        page.insert_text((72, 72), "Pharmaceutical Specification Potassium Sorbate Assay 98.0-102.0%")
        text_pdf_b64 = base64.b64encode(doc_text.tobytes()).decode("ascii")
        doc_text.close()

        # 2. Scanned PDF (< 40 chars text, 8 pages -> capped at 6 PNG image_url parts)
        doc_scan = fitz.open()
        for _ in range(8):
            doc_scan.new_page()
        scan_pdf_b64 = base64.b64encode(doc_scan.tobytes()).decode("ascii")
        doc_scan.close()

        files = [
            {"file_name": "text.pdf", "mime_type": "application/pdf", "data": text_pdf_b64},
            {"name": "scanned.pdf", "mime_type": "application/pdf", "data": scan_pdf_b64},
            {"name": "pasted.png", "mime_type": "image/png", "data": "AA=="},
        ]
        parts = ai_handler._build_openai_user_content("Extract", files=files)
        text_parts = [p for p in parts if p["type"] == "text"]
        img_parts = [p for p in parts if p["type"] == "image_url"]
        self.assertTrue(any("Potassium Sorbate" in p["text"] for p in text_parts))
        # 6 rendered scanned PDF pages + 1 pasted.png = 7 image_url parts
        self.assertEqual(len(img_parts), 7)
        self.assertTrue(img_parts[0]["image_url"]["url"].startswith("data:image/png;base64,"))

        # 3. Array prompt omits response_format={"type": "json_object"}; key rotation works on failure
        captured_kwargs = []

        class FakeCompletions:
            def create(self, **kwargs):
                captured_kwargs.append(kwargs)
                if len(captured_kwargs) == 1:
                    raise RuntimeError("invalid api key 1")
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="[]"))])

        class FakeOpenAI:
            def __init__(self, api_key):
                self.api_key = api_key
                self.chat = SimpleNamespace(completions=FakeCompletions())

        with patch("core.ai_handler._get_keys_to_try", return_value=["sk-1", "sk-2"]), \
             patch("core.ai_handler.openai.OpenAI", side_effect=FakeOpenAI):
            res = ai_handler.call_ai_engine(
                "Trả về duy nhất một JSON Array",
                "Scan",
                "OpenAI",
                "gpt-4o",
                is_json=True,
                max_output_tokens=512,
            )

        self.assertEqual(res, "[]")
        self.assertEqual(len(captured_kwargs), 2)
        self.assertNotIn("response_format", captured_kwargs[0])
        self.assertEqual(captured_kwargs[0]["max_tokens"], 512)

    def test_google_key_rotation_on_429_and_402(self):
        calls = []

        class FakeModels:
            def generate_content(self, model, contents, config):
                calls.append((model, len(calls)))
                if len(calls) == 1:
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                if len(calls) == 2:
                    raise RuntimeError("402 billing quota exceeded")
                return SimpleNamespace(text='{"done": true}', candidates=[])

        def fake_client(key):
            return SimpleNamespace(models=FakeModels())

        with patch("core.ai_handler._get_keys_to_try", return_value=["k1", "k2", "k3"]), \
             patch("core.ai_handler._build_google_client", side_effect=fake_client):
            out = ai_handler.call_ai_engine("sys", "usr", "Google API", "gemini-3.8-flash", is_json=True)

        self.assertEqual(out, '{"done": true}')
        self.assertEqual(len(calls), 3)


class TestPhase2FilesApiAndContextCaching(unittest.TestCase):
    def setUp(self):
        self._iso_tmp = tempfile.TemporaryDirectory()
        self._p_tok = patch.object(
            token_tracker,
            "TOKEN_USAGE_FILE",
            os.path.join(self._iso_tmp.name, "token_usage.json"),
        )
        self._p_rt = patch.object(
            model_routing,
            "ROUTING_CONFIG_FILE",
            os.path.join(self._iso_tmp.name, "model_routing_config.json"),
        )
        self._p_tok.start()
        self._p_rt.start()
        ai_handler.clear_ai_caches()

    def tearDown(self):
        ai_handler.clear_ai_caches()
        self._p_rt.stop()
        self._p_tok.stop()
        self._iso_tmp.cleanup()

    def _dummy_pdf_files(self, content: bytes = b"%PDF-1.4\ndummy_content"):
        return [
            {
                "file_name": "monograph.pdf",
                "mime_type": "application/pdf",
                "data": base64.b64encode(content).decode("ascii"),
            }
        ]

    def test_files_api_cache_hit_and_key_rotation_reupload_and_404_fallback(self):
        upload_calls = []
        gen_calls = []

        class FakeFiles:
            def upload(self, file, config):
                idx = len(upload_calls) + 1
                upload_calls.append((file.read(), config.mime_type))
                return SimpleNamespace(
                    uri=f"https://generativelanguage.googleapis.com/v1beta/files/f_{idx}",
                    name=f"files/f_{idx}",
                    state="ACTIVE",
                )

        class FakeModels:
            def generate_content(self, model, contents, config):
                gen_calls.append(contents)
                return SimpleNamespace(text='{"ok": true}', candidates=[])

        fake_client = SimpleNamespace(files=FakeFiles(), models=FakeModels(), caches=MagicMock())
        files = self._dummy_pdf_files(b"%PDF-1.4\nsample_bytes_for_files_cache")

        # 1. First call uploads via Files API -> Part.from_uri; second call with same key hits cache
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_A"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            r1 = ai_handler.call_ai_engine("sys", "usr1", "Google API", "gemini-3.8-flash", is_json=True, files=files)
            r2 = ai_handler.call_ai_engine("sys", "usr2", "Google API", "gemini-3.8-flash", is_json=True, files=files)

        self.assertEqual(r1, '{"ok": true}')
        self.assertEqual(r2, '{"ok": true}')
        self.assertEqual(len(upload_calls), 1, "Second call with same file+key must hit Files API cache")
        self.assertEqual(gen_calls[0][0].file_data.file_uri, "https://generativelanguage.googleapis.com/v1beta/files/f_1")
        self.assertEqual(gen_calls[1][0].file_data.file_uri, "https://generativelanguage.googleapis.com/v1beta/files/f_1")

        # 2. Key rotation (KEY_B) must re-upload for the new api_key_hash
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_B"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            r3 = ai_handler.call_ai_engine("sys", "usr3", "Google API", "gemini-3.8-flash", is_json=True, files=files)
        self.assertEqual(r3, '{"ok": true}')
        self.assertEqual(len(upload_calls), 2, "Key rotation must re-upload to Files API for new key")
        self.assertEqual(gen_calls[2][0].file_data.file_uri, "https://generativelanguage.googleapis.com/v1beta/files/f_2")

        # 3. 404 stale file URI error -> evicts, re-uploads, and if still failing falls back to Part.from_bytes
        class Stale404Models:
            def __init__(self):
                self.attempts = []

            def generate_content(self, model, contents, config):
                first_part = contents[0]
                self.attempts.append(first_part)
                if getattr(first_part, "file_data", None) is not None:
                    raise RuntimeError("404 NOT_FOUND: File files/f_2 not found")
                return SimpleNamespace(text='{"recovered": "inline_bytes"}', candidates=[])

        stale_models = Stale404Models()
        stale_client = SimpleNamespace(files=FakeFiles(), models=stale_models, caches=MagicMock())
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_B"]), \
             patch("core.ai_handler._build_google_client", return_value=stale_client):
            r4 = ai_handler.call_ai_engine("sys", "usr4", "Google API", "gemini-3.8-flash", is_json=True, files=files)

        self.assertEqual(r4, '{"recovered": "inline_bytes"}')
        # Attempt 1 used cached URI, attempt 2 re-uploaded URI (404), attempt 3 fell back to inline Part.from_bytes
        self.assertIsNotNone(stale_models.attempts[-1].inline_data)
        self.assertEqual(stale_models.attempts[-1].inline_data.data, b"%PDF-1.4\nsample_bytes_for_files_cache")

    def test_gemma_bypasses_files_api_and_context_caching(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(text='{"ok": 1}', candidates=[])
        long_static = "S" * (ai_handler.MIN_CACHE_CHARS + 500)
        sys_prompt = f"{long_static}{prompt_builders.STATIC_PROMPT_BOUNDARY}DYNAMIC_TAIL"
        files = self._dummy_pdf_files()

        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_GEMMA"]), \
             patch("core.ai_handler._build_google_client", return_value=mock_client):
            out = ai_handler.call_ai_engine(
                sys_prompt, "USER_MSG", "Google API", "gemma-4-31b-it", is_json=True, files=files
            )

        self.assertEqual(out, '{"ok": 1}')
        mock_client.files.upload.assert_not_called()
        mock_client.caches.create.assert_not_called()
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        self.assertIsNotNone(call_kwargs["contents"][0].inline_data)
        self.assertEqual(call_kwargs["config"].system_instruction, long_static)
        self.assertEqual(call_kwargs["contents"][-1], "DYNAMIC_TAIL\n\nUSER_MSG")
        self.assertIsNone(call_kwargs["config"].cached_content)

    def test_explicit_context_caching_omits_system_instruction_and_prepends_dynamic_tail(self):
        create_calls = []
        gen_configs = []
        gen_contents = []

        class FakeCaches:
            def create(self, model, config):
                create_calls.append((model, config))
                return SimpleNamespace(name="cachedContents/cache_abc123")

        class FakeModels:
            def generate_content(self, model, contents, config):
                gen_contents.append(contents)
                gen_configs.append(config)
                return SimpleNamespace(text='{"cached": true}', candidates=[])

        fake_client = SimpleNamespace(caches=FakeCaches(), models=FakeModels(), files=MagicMock())
        static_prefix = ("STATIC_RULE_BLOCK " * 300).strip()  # > MIN_CACHE_CHARS (4096)
        self.assertGreaterEqual(len(static_prefix), ai_handler.MIN_CACHE_CHARS)
        sys_prompt = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}DYNAMIC_RULES_HERE"

        # 0. Default use_explicit_cache=False skips caches.create on gemini-3.8-flash and uses Golden Prefix Ordering;
        #    gemini-4-* NEVER calls caches.create even when use_explicit_cache=True.
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_DEF"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            out_def = ai_handler.call_ai_engine(sys_prompt, "USER_DEFAULT", "Google API", "gemini-3.8-flash", is_json=True)
            out_g4 = ai_handler.call_ai_engine(
                sys_prompt, "USER_G4", "Google API", "gemini-4-hydrogen", is_json=True, use_explicit_cache=True
            )

        self.assertEqual(out_def, '{"cached": true}')
        self.assertEqual(out_g4, '{"cached": true}')
        self.assertEqual(len(create_calls), 0, "Default implicit cache & gemini-4-* must NOT call caches.create")
        self.assertIsNone(gen_configs[0].cached_content)
        self.assertEqual(gen_configs[0].system_instruction, static_prefix)
        self.assertEqual(gen_contents[0], "DYNAMIC_RULES_HERE\n\nUSER_DEFAULT")
        self.assertIsNone(gen_configs[1].cached_content)
        self.assertEqual(gen_configs[1].system_instruction, static_prefix)
        self.assertEqual(gen_contents[1], "DYNAMIC_RULES_HERE\n\nUSER_G4")

        gen_configs.clear()
        gen_contents.clear()

        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_C"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            out1 = ai_handler.call_ai_engine(
                sys_prompt, "USER_PROMPT_1", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
            )
            out2 = ai_handler.call_ai_engine(
                sys_prompt, "USER_PROMPT_2", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
            )

        self.assertEqual(out1, '{"cached": true}')
        self.assertEqual(out2, '{"cached": true}')
        self.assertEqual(len(create_calls), 1, "Second call with same static prefix + model + key must reuse cache")
        self.assertEqual(create_calls[0][1].ttl, "600s")
        self.assertEqual(create_calls[0][1].system_instruction, static_prefix)

        # google-genai==2.7.0 rule: cached_content set AND system_instruction omitted; dynamic_tail prepended
        self.assertEqual(gen_configs[0].cached_content, "cachedContents/cache_abc123")
        self.assertIsNone(gen_configs[0].system_instruction)
        self.assertIn("DYNAMIC_RULES_HERE", gen_contents[0])
        self.assertIn("USER_PROMPT_1", gen_contents[0])
        self.assertLess(gen_contents[0].index("DYNAMIC_RULES_HERE"), gen_contents[0].index("USER_PROMPT_1"))

    def test_explicit_context_cache_invalid_argument_and_short_prompt_and_mock_guards(self):
        # 1. INVALID_ARGUMENT / min-token error falls back safely to Golden Prefix Ordering system_instruction
        gen_configs = []
        gen_contents = []

        class FailingCaches:
            def __init__(self):
                self.calls = 0

            def create(self, model, config):
                self.calls += 1
                raise RuntimeError("400 INVALID_ARGUMENT: Cached content is too small (minimum 1024 tokens)")

        class FakeModels:
            def generate_content(self, model, contents, config):
                gen_contents.append(contents)
                gen_configs.append(config)
                return SimpleNamespace(text='{"fallback": true}', candidates=[])

        caches_obj = FailingCaches()
        fake_client = SimpleNamespace(caches=caches_obj, models=FakeModels(), files=MagicMock())
        static_prefix = "X" * (ai_handler.MIN_CACHE_CHARS + 100)
        sys_prompt = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}DYN"

        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_D"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            out1 = ai_handler.call_ai_engine(
                sys_prompt, "U1", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
            )
            out2 = ai_handler.call_ai_engine(
                sys_prompt, "U2", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
            )

        self.assertEqual(out1, '{"fallback": true}')
        self.assertEqual(out2, '{"fallback": true}')
        # Deterministic ineligibility cached after first INVALID_ARGUMENT
        self.assertEqual(caches_obj.calls, 1)
        self.assertIsNone(gen_configs[0].cached_content)
        self.assertEqual(gen_configs[0].system_instruction, static_prefix)
        self.assertEqual(gen_contents[0], "DYN\n\nU1")

        # 2. Short prompt (< MIN_CACHE_CHARS) + MagicMock client never triggers caches.create or non-str cached_content
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(text='{"short": 1}', candidates=[])
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_E"]), \
             patch("core.ai_handler._build_google_client", return_value=mock_client):
            ai_handler.call_ai_engine(
                "short sys", "usr", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
            )
        mock_client.caches.create.assert_not_called()

        # Even if _get_or_create_context_cache receives a MagicMock caches.create returning MagicMock.name, non-str is ignored
        name_val, _ = ai_handler._get_or_create_context_cache(
            mock_client, "gemini-3.8-flash", "gemini-3.8-flash", "A" * 5000, "hash_mock"
        )
        self.assertIsNone(name_val)

    def test_prompt_builders_folic_acid_removed_duplicate_5_fixed_and_static_boundary(self):
        guidelines = prompt_builders.SOP_FORMATTING_GUIDELINES
        self.assertNotIn("folic acid", guidelines.lower())
        self.assertNotIn("folic acid", prompt_builders._STATIC_SOP_SYSTEM_PREFIX.lower())

        five_headings = [
            ln.strip() for ln in guidelines.splitlines() if re.match(r"^\s*5\.\s+", ln)
        ]
        self.assertEqual(len(five_headings), 1, f"Duplicate '5.' headings found: {five_headings}")

        # Verify static prefix ordering + STATIC_PROMPT_BOUNDARY in prompt builders
        deep_p = prompt_builders.build_deep_extract_prompt("crit", "", "", "", "", bilingual=True)
        self.assertIn(prompt_builders.STATIC_PROMPT_BOUNDARY, deep_p)
        self.assertTrue(deep_p.startswith(prompt_builders._STATIC_SOP_SYSTEM_PREFIX))

        scan_p = prompt_builders.build_tcnl_scan_prompt("COA", False, "gemini-3.8-flash")
        self.assertIn(prompt_builders.STATIC_PROMPT_BOUNDARY, scan_p)
        self.assertTrue(scan_p.startswith(prompt_builders._STATIC_TCNL_SCAN_PREFIX))

        rec_p = prompt_builders.build_reconciliation_prompt(True)
        self.assertIn(prompt_builders.STATIC_PROMPT_BOUNDARY, rec_p)
        self.assertTrue(rec_p.startswith(prompt_builders._STATIC_RECONCILIATION_PREFIX))

    def test_stream_context_caching_stale_404_403_recovery_and_gemma_bypass(self):
        static_prefix = "STATIC_STREAM_RULE " * 300
        dynamic_tail = "STREAM_DYNAMIC_TAIL"
        sys_prompt = f"{static_prefix}{prompt_builders.STATIC_PROMPT_BOUNDARY}{dynamic_tail}"

        # 1. Stream uses cached_content, omits system_instruction, prepends dynamic_tail
        create_calls = []
        stream_calls = []

        class FakeCaches:
            def __init__(self):
                self.n = 0

            def create(self, model, config):
                self.n += 1
                create_calls.append((model, config))
                return SimpleNamespace(name=f"cachedContents/stream_{self.n}")

        class FakeModels:
            def generate_content_stream(self, model, contents, config):
                stream_calls.append((contents, config))
                return iter([SimpleNamespace(text="part1 ", candidates=[]), SimpleNamespace(text="part2", candidates=[])])

        fake_client = SimpleNamespace(caches=FakeCaches(), models=FakeModels(), files=MagicMock())
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_S1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            out = "".join(
                ai_handler.call_ai_engine_stream(
                    sys_prompt, "USER_STREAM", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
                )
            )
        self.assertEqual(out, "part1 part2")
        self.assertEqual(len(create_calls), 1)
        self.assertEqual(create_calls[0][1].system_instruction, static_prefix)
        self.assertEqual(stream_calls[0][1].cached_content, "cachedContents/stream_1")
        self.assertIsNone(stream_calls[0][1].system_instruction)
        self.assertIn(dynamic_tail, stream_calls[0][0])
        self.assertIn("USER_STREAM", stream_calls[0][0])

        # 2. Stale 404 / 403 mid-call evicts cache & recovers cleanly without failing request
        for err_msg in ("404 NOT_FOUND: cachedContents/stale", "403 PERMISSION_DENIED: cache expired"):
            ai_handler.clear_ai_caches()

            class StaleStreamModels:
                def __init__(self):
                    self.attempts = []

                def generate_content_stream(self, model, contents, config):
                    self.attempts.append(config.cached_content)
                    if config.cached_content is not None:
                        raise RuntimeError(err_msg)
                    return iter([SimpleNamespace(text="recovered", candidates=[])])

            stale_models = StaleStreamModels()
            stale_client = SimpleNamespace(caches=FakeCaches(), models=stale_models, files=MagicMock())
            with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_S2"]), \
                 patch("core.ai_handler._build_google_client", return_value=stale_client):
                rec = "".join(
                    ai_handler.call_ai_engine_stream(
                        sys_prompt, "U_REC", "Google API", "gemini-3.8-flash", is_json=True, use_explicit_cache=True
                    )
                )
            self.assertEqual(rec, "recovered")
            self.assertEqual(stale_models.attempts, ["cachedContents/stream_1", None])
            self.assertEqual(len(ai_handler._CONTEXT_CACHE), 0)

        # 3. Gemma stream bypasses files.upload and caches.create
        mock_gemma = MagicMock()
        mock_gemma.models.generate_content_stream.return_value = iter([SimpleNamespace(text="gemma_ok", candidates=[])])
        with patch("core.ai_handler._get_keys_to_try", return_value=["KEY_SG"]), \
             patch("core.ai_handler._build_google_client", return_value=mock_gemma):
            g_out = "".join(
                ai_handler.call_ai_engine_stream(
                    sys_prompt, "U_GEM", "Google API", "gemma-4-31b-it", files=self._dummy_pdf_files()
                )
            )
        self.assertEqual(g_out, "gemma_ok")
        mock_gemma.files.upload.assert_not_called()
        mock_gemma.caches.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()

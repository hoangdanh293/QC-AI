# -*- coding: utf-8 -*-
"""
Offline Tests for core/ai_handler.py (Milestone 1.12: AI-003, AI-005, AI-006, AI-007, AI-012).
100% offline using mocks & in-memory PyMuPDF PDFs; zero live network calls.
"""

import base64
import inspect
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import fitz
from google.genai import types

from core import ai_handler


class TestAIHandlerContracts(unittest.TestCase):
    def test_signatures_and_parallel_forwarding(self):
        expected_params = {"files", "is_json", "response_schema", "thinking_level", "max_output_tokens"}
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
            }
        ]
        with patch("core.ai_handler.call_ai_engine", side_effect=fake_call):
            results, errs = ai_handler.call_ai_engine_parallel(tasks, max_workers=1)

        self.assertEqual(errs, {})
        self.assertEqual(results, ['{"ok": true}'])
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["files"], tasks[0]["files"])
        self.assertTrue(captured[0]["is_json"])
        self.assertEqual(captured[0]["response_schema"], {"type": "object"})
        self.assertEqual(captured[0]["thinking_level"], "low")
        self.assertEqual(captured[0]["max_output_tokens"], 2048)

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


if __name__ == "__main__":
    unittest.main()

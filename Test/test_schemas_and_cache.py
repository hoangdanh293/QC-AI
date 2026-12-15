# -*- coding: utf-8 -*-
"""
Offline Tests for Phase 4.6 & 4.7:
- core/processing/schemas.py (object wrappers, provenance fields, to_gemini_schema, to_openai_response_format)
- core/processing/extraction_cache.py (SQLite WAL roundtrip, TTL, key sensitivity, <64B/unittest guards, error rejection, read-only stats, thread safety)
- core/processing/json_repair.py (LaTeX preservation without breaking \\n/\\t or truncated dict None)
- core/ai_handler.py (OpenAI/DeepSeek response_schema, MaxTokensTruncatedError)
- core/model_routing.py (Complexity Scorer, smart routing, flags preserved across presets)
- core/token_tracker.py (2027-01-01 gemini-3.8-flash 2x, DeepSeek peak-hour 2x)

100% offline: uses TemporaryDirectory(), zero repo-root extraction_cache.db, zero edits to model_routing_config.json.
"""

import concurrent.futures
import datetime
import json
import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from google.genai import types

from core import ai_handler, model_routing, token_tracker
from core.processing import extraction_cache, schemas
from core.processing.json_repair import safe_json_loads

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestSchemasModule(unittest.TestCase):
    def test_all_schemas_use_object_root_and_provenance_fields(self):
        schema_list = [
            schemas.TCNL_SCAN_SCHEMA,
            schemas.TCNL_RECONCILIATION_SCHEMA,
            schemas.TCNL_METHODS_SCHEMA,
            schemas.build_tcnl_methods_schema(["Độ pH", "Định lượng"]),
            schemas.HSNL_SCAN_METADATA_SCHEMA,
            schemas.build_hsnl_extract_from_source_schema(["do_pH", "dinh_luong"]),
            schemas.build_hsnl_extract_from_source_schema(None),
            schemas.build_hsnl_deep_extract_schema(["do_pH"]),
            schemas.HSNL_OTHER_CRITERIA_SCHEMA,
            schemas.CRITERIA_RULES_SUGGEST_SCHEMA,
            schemas.CRITERIA_EXAMPLES_SUGGEST_SCHEMA,
            schemas.STYLE_ANALYSIS_SCHEMA,
            schemas.STYLE_EXTRACT_SCHEMA,
            schemas.STYLE_QA_SCHEMA,
            schemas.REAGENT_SCAN_SCHEMA,
            schemas.METHOD_TAGS_SUGGEST_SCHEMA,
        ]
        for sch in schema_list:
            self.assertEqual(sch.get("type"), "object")
            self.assertIsInstance(sch.get("properties"), dict)

        for item_schema in (
            schemas.TCNL_SCAN_ITEM_SCHEMA,
            schemas.TCNL_RECONCILIATION_ITEM_SCHEMA,
            schemas.TCNL_METHOD_ITEM_SCHEMA,
            schemas.HSNL_OTHER_CRITERIA_SCHEMA["properties"]["items"]["items"],
        ):
            props = item_schema["properties"]
            for prov_key in ("source_file", "source_page", "source_section", "source_quote"):
                self.assertIn(prov_key, props)

    def test_to_gemini_schema_and_to_openai_response_format(self):
        raw = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": "urn:test",
            "title": "Test",
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"ten": {"type": "string", "default": ""}},
                    },
                }
            },
        }
        gem = schemas.to_gemini_schema(raw)
        serialized = json.dumps(gem)
        for forbidden in ("$schema", "$id", "additionalProperties", "title", "default"):
            self.assertNotIn(forbidden, serialized)

        oa = schemas.to_openai_response_format(schemas.TCNL_SCAN_SCHEMA, name="tcnl scan/v4", strict=True)
        self.assertEqual(oa["type"], "json_schema")
        self.assertEqual(oa["json_schema"]["name"], "tcnl_scan_v4")
        self.assertTrue(oa["json_schema"]["strict"])
        self.assertEqual(oa["json_schema"]["schema"], schemas.TCNL_SCAN_SCHEMA)

        hint = schemas.compact_schema_hint(schemas.TCNL_SCAN_SCHEMA, max_chars=120)
        self.assertIn("items", hint)


class TestExtractionCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "test_cache.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_wal_roundtrip_and_clear_cache(self):
        payload = [{"ten_chi_tieu": "Assay", "gioi_han": "98.0% - 102.0%"}]
        key = extraction_cache.make_scan_cache_key(
            [b"A" * 128],
            source_label="Dược điển",
            monograph_name="Potassium Sorbate",
            bilingual=True,
            pdf_mode="auto_layout",
            enable_second_pass_audit=True,
        )
        extraction_cache.set_cached_extraction(key, payload, kind="tcnl_scan", db_path=self.db_path, total_input_bytes=128)
        hit = extraction_cache.get_cached_extraction(key, db_path=self.db_path, total_input_bytes=128)
        self.assertEqual(hit, payload)

        conn = sqlite3.connect(self.db_path)
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(str(mode).lower(), "wal")

        stats = extraction_cache.get_extraction_cache_stats(db_path=self.db_path)
        self.assertTrue(stats["exists"])
        self.assertEqual(stats["entries"], 1)
        self.assertEqual(stats["by_kind"], {"tcnl_scan": 1})

        removed = extraction_cache.clear_extraction_cache(db_path=self.db_path)
        self.assertEqual(removed, 1)
        self.assertIsNone(extraction_cache.get_cached_extraction(key, db_path=self.db_path, total_input_bytes=128))

    def test_guards_unittest_64b_and_read_only_missing_stats(self):
        missing_db = os.path.join(self.tmp.name, "missing.db")
        stats_missing = extraction_cache.get_extraction_cache_stats(db_path=missing_db)
        self.assertFalse(stats_missing["exists"])
        self.assertEqual(stats_missing["entries"], 0)
        self.assertFalse(os.path.exists(missing_db), "Stats check must never create DB on disk")

        self.assertFalse(extraction_cache.should_use_extraction_cache(total_input_bytes=512))
        self.assertFalse(os.path.exists(os.path.join(ROOT_DIR, "extraction_cache.db")))
        self.assertFalse(extraction_cache.should_use_extraction_cache(total_input_bytes=32, db_path=self.db_path))

    def test_key_sensitivity_and_error_output_rejection(self):
        base_args = dict(
            files_bytes_list=[b"X" * 128],
            source_label="Dược điển",
            monograph_name="Potassium Sorbate",
            bilingual=True,
            pdf_mode="auto_layout",
            enable_second_pass_audit=False,
            schema_v="v4.1",
        )
        k_base = extraction_cache.make_scan_cache_key(**base_args)
        mutations = [
            {"files_bytes_list": [b"Y" * 128]},
            {"source_label": "COA"},
            {"monograph_name": "Sodium Benzoate"},
            {"bilingual": False},
            {"pdf_mode": "raw"},
            {"enable_second_pass_audit": True},
            {"schema_v": "v4.2"},
        ]
        for mut in mutations:
            mod = {**base_args, **mut}
            self.assertNotEqual(extraction_cache.make_scan_cache_key(**mod), k_base, f"Key collision for {mut}")

        sop_k1 = extraction_cache.make_sop_cache_key([b"X" * 128], "Assay", "98.0-102.0%", bilingual=True)
        sop_k2 = extraction_cache.make_sop_cache_key([b"X" * 128], "Assay", "99.0-101.0%", bilingual=True)
        self.assertNotEqual(sop_k1, sop_k2)

        for bad_val in ([], {}, "", "LOI: network timeout", "LỖI_HỆ_THỐNG: fail", "[CẢNH BÁO] incomplete", {"a": "LOI: bad"}):
            extraction_cache.set_cached_extraction(sop_k1, bad_val, db_path=self.db_path, total_input_bytes=128)
            self.assertIsNone(extraction_cache.get_cached_extraction(sop_k1, db_path=self.db_path, total_input_bytes=128))

    def test_ttl_expiry_and_thread_safety(self):
        key = extraction_cache.make_scan_cache_key([b"T" * 128], source_label="COA", pdf_mode="auto_layout")
        extraction_cache.set_cached_extraction(key, [{"ten_chi_tieu": "pH", "gioi_han": "5-7"}], db_path=self.db_path)

        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("UPDATE extraction_cache SET created_at = ? WHERE cache_key = ?;", (1_000_000.0, key))
            conn.commit()
        finally:
            conn.close()
        self.assertIsNone(extraction_cache.get_cached_extraction(key, db_path=self.db_path, ttl_days=90))

        def _worker(idx: int):
            wk = extraction_cache.make_scan_cache_key([f"doc_{idx}".encode() * 20], source_label="Dược điển")
            val = [{"ten_chi_tieu": f"Test {idx}", "gioi_han": "Complies"}]
            extraction_cache.set_cached_extraction(wk, val, db_path=self.db_path)
            return extraction_cache.get_cached_extraction(wk, db_path=self.db_path) == val

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(_worker, range(18)))
        self.assertTrue(all(results))


class TestJsonRepairLatexAndAiHandler(unittest.TestCase):
    def test_json_repair_preserves_latex_without_breaking_escapes_or_truncated_none(self):
        raw = (
            '{"single_bs": "Hàm lượng = \\frac{r_U}{r_S} \\times 100\\nDòng 2\\tCột 2"}'
        )
        parsed = safe_json_loads(raw, expected_type="dict")
        self.assertIsInstance(parsed, dict)
        self.assertIn(r"\frac", parsed["single_bs"])
        self.assertIn(r"\times", parsed["single_bs"])
        self.assertIn("\n", parsed["single_bs"])
        self.assertIn("\t", parsed["single_bs"])

        raw_more = r'{"expr": "\beta \rightarrow \text{mg} \neq \bar{x}"}'
        parsed2 = safe_json_loads(raw_more, expected_type="dict")
        self.assertIn(r"\beta", parsed2["expr"])
        self.assertIn(r"\rightarrow", parsed2["expr"])
        self.assertIn(r"\text", parsed2["expr"])
        self.assertIn(r"\neq", parsed2["expr"])
        self.assertIn(r"\bar", parsed2["expr"])

        self.assertIsNone(safe_json_loads('{"a": {"b": 1'))

    def test_ai_handler_openai_and_deepseek_response_schema(self):
        captured_kwargs = []

        class FakeCompletions:
            def create(self, **kwargs):
                captured_kwargs.append(kwargs)
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content='{"items": [{"ten_chi_tieu": "pH", "gioi_han": "5-7"}]}'),
                            finish_reason="stop",
                        )
                    ],
                    usage=None,
                )

        class FakeClient:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=FakeCompletions())

        with patch("core.ai_handler._get_keys_to_try", return_value=["sk-test"]), \
             patch("core.ai_handler.openai.OpenAI", side_effect=FakeClient), \
             patch("core.ai_handler.record_token_usage"):
            ai_handler.call_ai_engine(
                "sys", "usr", "OpenAI", "gpt-4o",
                is_json=True, response_schema=schemas.TCNL_SCAN_SCHEMA,
            )
            self.assertEqual(captured_kwargs[-1]["response_format"]["type"], "json_schema")

            ai_handler.call_ai_engine(
                "sys", "usr", "DeepSeek", "deepseek-flash",
                is_json=True, response_schema=schemas.TCNL_SCAN_SCHEMA,
            )
            self.assertEqual(captured_kwargs[-1]["response_format"], {"type": "json_object"})
            user_parts = captured_kwargs[-1]["messages"][1]["content"]
            self.assertTrue(any("JSON Schema" in str(p.get("text", "")) for p in user_parts))

    def test_ai_handler_max_tokens_truncated_error_gemini_and_openai(self):
        class FakeGemModels:
            def generate_content(self, model, contents, config):
                return SimpleNamespace(
                    text='{"items": [{"ten": "partial"',
                    candidates=[SimpleNamespace(finish_reason=types.FinishReason.MAX_TOKENS)],
                    usage_metadata=None,
                )

        with patch("core.ai_handler._get_keys_to_try", return_value=["gk-test"]), \
             patch("core.ai_handler._build_google_client", return_value=SimpleNamespace(models=FakeGemModels())), \
             patch("core.ai_handler.record_token_usage"):
            with self.assertRaises(ai_handler.MaxTokensTruncatedError) as ctx:
                ai_handler.call_ai_engine(
                    "sys", "usr", "Google API", "gemini-4-hydrogen",
                    is_json=True, raise_on_max_tokens=True,
                )
            self.assertEqual(ctx.exception.partial_text, '{"items": [{"ten": "partial"')
            self.assertEqual(ctx.exception.model, "gemini-4-hydrogen")

        class FakeTruncCompletions:
            def create(self, **kwargs):
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content='{"partial": 1'), finish_reason="length")],
                    usage=None,
                )

        with patch("core.ai_handler._get_keys_to_try", return_value=["sk-test"]), \
             patch("core.ai_handler.openai.OpenAI", return_value=SimpleNamespace(chat=SimpleNamespace(completions=FakeTruncCompletions()))), \
             patch("core.ai_handler.record_token_usage"):
            with self.assertRaises(ai_handler.MaxTokensTruncatedError) as ctx_oa:
                ai_handler.call_ai_engine(
                    "sys", "usr", "OpenAI", "gpt-4o",
                    is_json=True, raise_on_max_tokens=True,
                )
            self.assertEqual(ctx_oa.exception.partial_text, '{"partial": 1')


class TestModelRoutingAndTokenTrackerPhase4(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = os.path.join(self.tmp.name, "model_routing_config.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_complexity_scorer_rules(self):
        simple = model_routing.compute_complexity_score(criteria_count=6)
        self.assertEqual(simple["score"], 0)
        self.assertEqual(simple["tier_recommendation"], "fast")

        usp_rev = model_routing.compute_complexity_score(has_usp_revision=True, criteria_count=5)
        self.assertGreaterEqual(usp_rev["score"], 3)
        self.assertEqual(usp_rev["tier_recommendation"], "standard")

        complex_hplc = model_routing.compute_complexity_score(
            has_hplc_or_multiproc=True, criteria_count=15, has_scanned_or_noisy_ocr=True, ambiguous_ratio=0.35
        )
        self.assertEqual(complex_hplc["score"], 8)
        self.assertEqual(complex_hplc["tier_recommendation"], "standard")

    def test_smart_routing_and_new_flags_preserved_across_presets(self):
        cfg = model_routing.default_routing_config()
        self.assertTrue(cfg["enable_auto_smart_routing"])
        self.assertTrue(cfg["optimize_bilingual_via_tier3"])
        model_routing.save_routing_config(cfg, self.cfg_path)

        routed_simple = model_routing.resolve_smart_routing("extraction", 0, config_path=self.cfg_path)
        self.assertTrue(routed_simple["smart_routed"])
        self.assertEqual(routed_simple["effective_tier"], "fast")
        self.assertEqual(routed_simple["model"], "gemini-3.5-flash-lite")

        routed_complex = model_routing.resolve_smart_routing("reasoning", 3, config_path=self.cfg_path)
        self.assertFalse(routed_complex["smart_routed"])
        self.assertEqual(routed_complex["effective_tier"], "reasoning")
        self.assertEqual(routed_complex["model"], "gemini-4-neon")

        model_routing.apply_preset("max_accuracy", preserve_limits_and_flags=True, config_path=self.cfg_path)
        routed_max = model_routing.resolve_smart_routing("extraction", 0, config_path=self.cfg_path)
        self.assertFalse(routed_max["smart_routed"])
        self.assertEqual(routed_max["effective_tier"], "extraction")

        cur = model_routing.load_routing_config(self.cfg_path)
        cur["enable_auto_smart_routing"] = False
        cur["optimize_bilingual_via_tier3"] = False
        model_routing.save_routing_config(cur, self.cfg_path)
        econ = model_routing.apply_preset("economy", preserve_limits_and_flags=True, config_path=self.cfg_path)
        self.assertFalse(econ["enable_auto_smart_routing"])
        self.assertFalse(econ["optimize_bilingual_via_tier3"])

    def test_token_tracker_2027_gemini38_and_deepseek_peak_hour_pricing(self):
        p_2026 = token_tracker.get_model_pricing("gemini-3.8-flash", timestamp="2026-12-31")
        p_2027 = token_tracker.get_model_pricing("gemini-3.8-flash", timestamp="2027-01-01")
        self.assertEqual(p_2026, {"input": 0.75, "cached_input": 0.075, "output": 3.75})
        self.assertEqual(p_2027, {"input": 1.50, "cached_input": 0.15, "output": 7.50})

        cost_2026 = token_tracker.estimate_cost_usd("gemini-3.8-flash", 1_000_000, 0, 1_000_000, timestamp="2026-12-15")
        cost_2027 = token_tracker.estimate_cost_usd("gemini-3.8-flash", 1_000_000, 0, 1_000_000, timestamp="2027-01-01")
        self.assertAlmostEqual(cost_2026, 4.50)
        self.assertAlmostEqual(cost_2027, 9.00)

        peak_dt = datetime.datetime(2026, 12, 15, 4, 0, tzinfo=datetime.timezone.utc)
        off_dt = datetime.datetime(2026, 12, 15, 12, 0, tzinfo=datetime.timezone.utc)
        self.assertTrue(token_tracker.is_deepseek_peak_hour_utc(peak_dt))
        self.assertFalse(token_tracker.is_deepseek_peak_hour_utc(off_dt))

        c_off = token_tracker.estimate_cost_usd("deepseek-flash", 1_000_000, 0, 1_000_000, timestamp=off_dt, apply_peak_multiplier=True)
        c_peak = token_tracker.estimate_cost_usd("deepseek-flash", 1_000_000, 0, 1_000_000, timestamp=peak_dt, apply_peak_multiplier=True)
        self.assertAlmostEqual(c_peak, c_off * 2.0)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""
Offline Regression Tests — Phase 4 Gate 2 Challenger Shard 2:
- tcnl_generate_methods VN-First Tier 3 fallback -> Tier 2 single-pass bilingual=True + cache-poisoning guard
- ui_tro_ly._search_sop word-boundary matching ('đo pH' vs 'kim loại nặng BP 2.4.8') + <ACTIVE_DOSSIER_CONTEXT>
- extraction_cache.make_scan_cache_key 3/4/5-arg positional vs keyword consistency, concurrency & TTL
- json_repair LaTeX + JSON escape preservation
- model_routing Complexity Scorer boundaries & token_tracker 2027 / DeepSeek peak pricing
"""

import base64
import concurrent.futures
import datetime
import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import pandas as pd

from core import model_routing as mr
from core import token_tracker as tt
from core.processing import extraction_cache as ec
from core.processing import tcnl_reconciler as tr
from core.processing.json_repair import safe_json_loads
from ui_modules import ui_tro_ly


class TestVNFirstTier3FallbackAndCacheGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_path = os.path.join(self.tmp.name, "routing.json")
        mr.apply_preset("balanced", config_path=self.cfg_path)
        self.real_cfg = mr.load_routing_config(self.cfg_path)
        self.real_t3 = mr.resolve_task_execution("fast", config_path=self.cfg_path)
        self.payload_bytes = b"Pharmacopoeia monograph payload " * 10
        self.files_data = [
            {
                "file_name": "monograph.txt",
                "mime_type": "text/plain",
                "data": base64.b64encode(self.payload_bytes).decode("ascii"),
            }
        ]
        self.criteria = [{"ten": "Định lượng / Assay", "gioi_han": "98.0% - 102.0%"}]
        self.vn_sop = (
            "Cách tiến hành: Cân chính xác khoảng 0,5 g chế phẩm, hòa tan trong 50 ml dung môi "
            "và chuẩn độ bằng NaOH 0,1 N. Yêu cầu: 98,0% - 102,0%."
        )
        self.bi_sop = (
            "Cách tiến hành: Cân chính xác khoảng 0,5 g chế phẩm, hòa tan trong 50 ml dung môi "
            "và chuẩn độ bằng NaOH 0,1 N. / Procedure: Weigh accurately about 0.5 g of the substance, "
            "dissolve in 50 ml of solvent and titrate with 0.1 N NaOH.\n"
            "Yêu cầu: 98,0% - 102,0%. / Requirement: 98.0% - 102.0%."
        )
        self.ck_bi = ec.make_sop_cache_key(
            [self.payload_bytes],
            criterion_name="Định lượng / Assay",
            gioi_han_chot="98.0% - 102.0%",
            bilingual=True,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _run_with_mock(self, cache_db: str, ai_side_effect):
        with patch.dict(os.environ, {"QC_AI_EXTRACTION_CACHE_DB": cache_db}), \
             patch("core.processing.tcnl_reconciler.call_ai_engine_compat", side_effect=ai_side_effect), \
             patch("core.processing.tcnl_reconciler.model_routing.load_routing_config", side_effect=lambda *a, **kw: self.real_cfg), \
             patch("core.processing.tcnl_reconciler.model_routing.resolve_task_execution", side_effect=lambda *a, **kw: self.real_t3):
            return tr.tcnl_generate_methods(
                None,
                self.criteria,
                "Google API",
                "gemini-4-hydrogen",
                ["k1"],
                [],
                bilingual=True,
                files_data=self.files_data,
            )

    def test_tier3_exception_falls_back_to_tier2_bilingual_and_caches_bilingual(self):
        cache_db = os.path.join(self.tmp.name, "cache_exc.db")
        calls = []

        def fake_ai(sys_p, user_p, prov, mdl, *a, **kw):
            calls.append((mdl, kw.get("task_tier")))
            if kw.get("task_tier") == "fast":
                raise RuntimeError("Tier 3 timeout")
            t2_idx = sum(1 for _, tier in calls if tier != "fast")
            sop = self.vn_sop if t2_idx == 1 else self.bi_sop
            return json.dumps({"items": [{"ten": "Định lượng / Assay", "sop": sop}]}, ensure_ascii=False)

        res = self._run_with_mock(cache_db, fake_ai)
        self.assertEqual([t for _, t in calls], ["extraction", "fast", "extraction"])
        self.assertTrue(tr._looks_already_bilingual(res["Định lượng / Assay"]))

        cached = ec.get_cached_extraction(self.ck_bi, db_path=cache_db, total_input_bytes=len(self.payload_bytes))
        self.assertIsNotNone(cached)
        self.assertTrue(tr._looks_already_bilingual(cached))

    def test_tier3_malformed_and_monolingual_fallback_never_poisons_bilingual_cache(self):
        cache_db = os.path.join(self.tmp.name, "cache_mal.db")
        calls = []

        def fake_ai(sys_p, user_p, prov, mdl, *a, **kw):
            calls.append((mdl, kw.get("task_tier")))
            if kw.get("task_tier") == "fast":
                return "{malformed json without closing"
            return json.dumps({"items": [{"ten": "Định lượng / Assay", "sop": self.vn_sop}]}, ensure_ascii=False)

        res = self._run_with_mock(cache_db, fake_ai)
        self.assertEqual([t for _, t in calls], ["extraction", "fast", "extraction"])
        self.assertEqual(res["Định lượng / Assay"], self.vn_sop)

        cached = ec.get_cached_extraction(self.ck_bi, db_path=cache_db, total_input_bytes=len(self.payload_bytes))
        self.assertIsNone(cached, "Monolingual SOP must NEVER be cached under bilingual=True key")

    def test_tier3_parity_failure_falls_back_to_tier2_bilingual(self):
        cache_db = os.path.join(self.tmp.name, "cache_parity.db")
        calls = []

        def fake_ai(sys_p, user_p, prov, mdl, *a, **kw):
            calls.append((mdl, kw.get("task_tier")))
            if kw.get("task_tier") == "fast":
                return json.dumps({"items": [{"ten": "Định lượng / Assay", "sop": "Too short"}]}, ensure_ascii=False)
            t2_idx = sum(1 for _, tier in calls if tier != "fast")
            sop = self.vn_sop if t2_idx == 1 else self.bi_sop
            return json.dumps({"items": [{"ten": "Định lượng / Assay", "sop": sop}]}, ensure_ascii=False)

        res = self._run_with_mock(cache_db, fake_ai)
        self.assertEqual([t for _, t in calls], ["extraction", "fast", "extraction"])
        self.assertTrue(tr._looks_already_bilingual(res["Định lượng / Assay"]))


class TestUiTroLySearchAndDossierContext(unittest.TestCase):
    def test_search_sop_no_false_positive_for_do_ph(self):
        self.assertEqual(ui_tro_ly._search_sop("đo pH"), [])

    def test_search_sop_matches_bp_2_4_8_heavy_metals(self):
        hits = ui_tro_ly._search_sop("kim loại nặng BP 2.4.8")
        self.assertGreaterEqual(len(hits), 1)
        ids = [h.get("id", "") for h in hits]
        self.assertTrue(any("kim_loai_nang_BP" in sid for sid in ids), f"Unexpected SOP ids: {ids}")

    def test_active_dossier_context_bounded_and_structured(self):
        df = pd.DataFrame([
            {
                "Tên Chỉ Tiêu": "Định lượng / Assay",
                "Dược điển": "98.0% - 101.0%",
                "COA": "97.0% - 102.0%",
                "Giới hạn chốt": "98.0% - 101.0%",
                "_status_code": "coa_looser",
                "Đánh giá & Khuyến nghị": "⚠️ COA rộng hơn",
            }
        ])
        fake_state = {
            "tcnl_comparison_df": df,
            "tcnl_monograph_name": "Potassium Sorbate",
            "tcnl_tieu_chuan": "USP-NF 2025",
            "tcnl_qc_results": {"Định lượng / Assay": {"status": "warn", "badge": "🟡 Cần xem", "issues": ["Thiếu RSD"]}},
        }
        with patch.object(ui_tro_ly.st, "session_state", fake_state):
            ctx = ui_tro_ly._build_active_dossier_context(max_chars=4000)
        self.assertTrue(ctx.startswith("<ACTIVE_DOSSIER_CONTEXT>"))
        self.assertTrue(ctx.endswith("</ACTIVE_DOSSIER_CONTEXT>"))
        self.assertLessEqual(len(ctx), 4000)
        self.assertIn("Potassium Sorbate", ctx)
        self.assertIn("coa_looser", ctx)


class TestExtractionCacheKeyAndConcurrency(unittest.TestCase):
    def test_make_scan_cache_key_positional_vs_keyword_consistency(self):
        b = [b"A" * 100]
        self.assertEqual(
            ec.make_scan_cache_key(b, "Potassium Sorbate", True),
            ec.make_scan_cache_key(b, monograph_name="Potassium Sorbate", bilingual=True),
        )
        self.assertEqual(
            ec.make_scan_cache_key(b, "Potassium Sorbate", False, "auto_layout"),
            ec.make_scan_cache_key(b, monograph_name="Potassium Sorbate", bilingual=False, pdf_mode="auto_layout"),
        )
        self.assertEqual(
            ec.make_scan_cache_key(b, "Potassium Sorbate", True, "auto_layout", True),
            ec.make_scan_cache_key(
                b,
                monograph_name="Potassium Sorbate",
                bilingual=True,
                pdf_mode="auto_layout",
                enable_second_pass_audit=True,
            ),
        )

    def test_multithread_wal_cache_ttl_and_no_root_db(self):
        root_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "extraction_cache.db")
        self.assertFalse(os.path.exists(root_db))

        with tempfile.TemporaryDirectory() as tmpd:
            dbp = os.path.join(tmpd, "cache.db")
            errors = []

            def worker(tid):
                try:
                    for i in range(15):
                        k = f"t{tid}_{i}"
                        val = {"tid": tid, "i": i}
                        ec.set_cached_extraction(k, val, db_path=dbp, total_input_bytes=128)
                        if ec.get_cached_extraction(k, db_path=dbp, total_input_bytes=128) != val:
                            errors.append(f"mismatch:{k}")
                except Exception as exc:
                    errors.append(str(exc))

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                for f in [pool.submit(worker, t) for t in range(8)]:
                    f.result()

            self.assertEqual(errors, [])
            self.assertEqual(ec.get_extraction_cache_stats(db_path=dbp)["entries"], 120)

            conn = sqlite3.connect(dbp)
            conn.execute("UPDATE extraction_cache SET created_at = ? WHERE cache_key = 't0_0';", (time.time() - 91 * 86400,))
            conn.commit()
            conn.close()
            self.assertIsNone(ec.get_cached_extraction("t0_0", db_path=dbp, ttl_days=90))
            self.assertIsNotNone(ec.get_cached_extraction("t0_1", db_path=dbp, ttl_days=90))

        self.assertFalse(os.path.exists(root_db))


class TestJsonRepairRoutingAndPricing(unittest.TestCase):
    def test_json_repair_preserves_latex_and_real_escapes(self):
        raw = (
            '{"sop": "Line1\\n\\tC = '
            + r"\frac{a}{b} \times \beta \rightarrow 5\text{mg} \neq 2\mu\text{g}"
            + '\\nLine3\\tEnd",}'
        )
        res = safe_json_loads(raw, expected_type="dict")
        self.assertIsInstance(res, dict)
        self.assertEqual(
            res["sop"],
            "Line1\n\tC = \\frac{a}{b} \\times \\beta \\rightarrow 5\\text{mg} \\neq 2\\mu\\text{g}\nLine3\tEnd",
        )

    def test_complexity_scorer_and_pricing_2027_and_deepseek_peak(self):
        self.assertEqual(mr.compute_complexity_score(has_hplc_or_multiproc=True)["score"], 2)
        self.assertEqual(mr.compute_complexity_score(has_hplc_or_multiproc=True)["tier_recommendation"], "fast")
        self.assertEqual(mr.compute_complexity_score(has_usp_revision=True)["score"], 3)
        self.assertEqual(mr.compute_complexity_score(has_usp_revision=True)["tier_recommendation"], "standard")

        p26 = tt.get_model_pricing("gemini-3.8-flash", timestamp="2026-12-31")
        p27 = tt.get_model_pricing("gemini-3.8-flash", timestamp="2027-01-01")
        self.assertEqual(p26, {"input": 0.75, "cached_input": 0.075, "output": 3.75})
        self.assertEqual(p27, {"input": 1.50, "cached_input": 0.15, "output": 7.50})

        self.assertTrue(tt.is_deepseek_peak_hour_utc(datetime.datetime(2026, 12, 15, 0, 30, tzinfo=datetime.timezone.utc)))
        self.assertFalse(tt.is_deepseek_peak_hour_utc(datetime.datetime(2026, 12, 15, 8, 31, tzinfo=datetime.timezone.utc)))


if __name__ == "__main__":
    unittest.main()

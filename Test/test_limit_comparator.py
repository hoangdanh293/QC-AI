# -*- coding: utf-8 -*-
"""
Offline Tests for Phase 4.3 & 4.4:
- core/processing/limit_comparator.py (parse_limit, compare_limits, reconcile_multi_source_limits)
- core/processing/criteria_matcher.py (whole-phrase guards, whole-word synonyms, Sulfated ash vs Residue on ignition, dinh_tinh_a..f, do kiem, Content of Potassium)
- core/processing/tcnl_scanner.py (_validate_scanned_criteria fixes)
- core/processing/tcnl_reconciler.py (_entries_match, Deterministic Pre-Pass, Neuro-Symbolic Post-Override)

100% offline: zero network calls, zero repo JSON writes.
"""

import json
import os
import unittest
from unittest.mock import patch

from core.processing import tcnl_reconciler, tcnl_scanner
from core.processing.criteria_matcher import CriteriaMatcher, normalize_search_name
from core.processing.limit_comparator import (
    compare_limits,
    parse_limit,
    reconcile_multi_source_limits,
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestLimitComparatorAlgebra(unittest.TestCase):
    def test_mass_fraction_unit_equivalences(self):
        equivalents = [
            "NMT 0.001%",
            "Không quá 10 ppm",
            "<= 10 mg/kg",
            "Not more than 10 µg/g",
            "NMT 10000 ppb",
            "Không quá 10,000 ppb",
        ]
        base = equivalents[0]
        for cand in equivalents[1:]:
            res = compare_limits(base, cand, criterion_name="Kim loại nặng")
            self.assertEqual(res.status_code, "equivalent", f"Failed equivalence for {base!r} vs {cand!r}: {res}")
            self.assertEqual(res.confidence, 1.0)

    def test_interval_stricter_and_looser_algebra(self):
        res_strict = compare_limits("98.0% – 102.0%", "99.0% – 101.0%", criterion_name="Định lượng")
        self.assertEqual(res_strict.status_code, "coa_stricter")
        self.assertEqual(res_strict.gioi_han_chot, "99.0% – 101.0%")
        self.assertEqual(res_strict.confidence, 1.0)

        res_loose = compare_limits("98.0% – 102.0%", "97.0% – 102.0%", criterion_name="Định lượng")
        self.assertEqual(res_loose.status_code, "coa_looser")
        self.assertEqual(res_loose.gioi_han_chot, "98.0% – 102.0%")
        self.assertEqual(res_loose.confidence, 1.0)

        self.assertEqual(compare_limits("NMT 1.0%", "NMT 0.5%", "Loss on drying").status_code, "coa_stricter")
        self.assertEqual(compare_limits("NMT 1.0%", "NMT 1.5%", "Loss on drying").status_code, "coa_looser")

    def test_basis_compatibility_guard_dried_vs_anhydrous(self):
        res = compare_limits(
            "98.0% – 102.0% (calculated on the dried basis)",
            "98.5% – 101.5% (anhydrous basis)",
            criterion_name="Định lượng",
        )
        self.assertEqual(res.status_code, "diff_text")
        self.assertEqual(res.gioi_han_chot, "98.0% – 102.0% (calculated on the dried basis)")
        self.assertIn("NỀN TÍNH", res.khuyen_nghi.upper())
        self.assertEqual(res.parsed_dd.basis, "dried")
        self.assertEqual(res.parsed_coa.basis, "anhydrous")

    def test_unit_mismatch_guard_and_ph_inferred_dimension(self):
        res_miss = compare_limits("<= 10", "<= 0.01%", criterion_name="Tạp chất")
        self.assertEqual(res_miss.status_code, "diff_text")
        self.assertLess(res_miss.confidence, 0.7)
        self.assertIn("đơn vị", res_miss.khuyen_nghi.lower())

        res_dim = compare_limits("pH 5.0 - 7.0", "5.0% - 7.0%", criterion_name="Tạp chất")
        self.assertEqual(res_dim.status_code, "diff_text")
        self.assertLess(res_dim.confidence, 0.7)

        res_ph = compare_limits("pH 5.0 - 7.0", "5.0 - 7.0", criterion_name="Độ pH / pH")
        self.assertEqual(res_ph.status_code, "equivalent")

    def test_signed_limits_and_noise_stripping(self):
        p_rot = parse_limit("-0.10° to +0.10°", criterion_name="Góc quay cực")
        self.assertEqual(p_rot.kind, "interval")
        self.assertAlmostEqual(p_rot.low, -0.10)
        self.assertAlmostEqual(p_rot.high, 0.10)
        self.assertEqual(p_rot.unit, "°")

        p_temp = parse_limit("-20°C to -15°C", criterion_name="Điểm đông đặc")
        self.assertEqual(p_temp.kind, "interval")
        self.assertAlmostEqual(p_temp.low, -20.0)
        self.assertAlmostEqual(p_temp.high, -15.0)

        p_ph = parse_limit("USP <791>: 5.0 – 7.0 (5% solution at 25°C, 1 in 20, 30 phút)", criterion_name="Độ pH")
        self.assertEqual(p_ph.kind, "interval")
        self.assertAlmostEqual(p_ph.low, 5.0)
        self.assertAlmostEqual(p_ph.high, 7.0)

    def test_bilingual_slash_split_preserves_unit_ratios_and_reconcile_multi_source(self):
        p_bi = parse_limit("Không quá 10 mg/kg / NMT 10 ppm", criterion_name="Chì")
        self.assertEqual(p_bi.kind, "upper")
        self.assertAlmostEqual(p_bi.canonical_high, 10.0)
        self.assertEqual(p_bi.warnings, [])

        rec1 = reconcile_multi_source_limits({
            "Dược điển": "98.0% - 102.0%",
            "Tiêu chuẩn nguyên liệu": "98.5% - 101.5%",
            "COA": "98.0% - 101.8%",
        }, criterion_name="Định lượng")
        self.assertEqual(rec1.status_code, "coa_looser")
        self.assertEqual(rec1.gioi_han_chot, "98.5% - 101.5%")

        rec2 = reconcile_multi_source_limits({
            "Dược điển": "98.0% - 102.0%",
            "Tiêu chuẩn nguyên liệu": "98.5% - 101.5%",
            "COA": "99.0% - 101.0%",
        }, criterion_name="Định lượng")
        self.assertEqual(rec2.status_code, "coa_stricter")
        self.assertEqual(rec2.gioi_han_chot, "99.0% - 101.0%")

    def test_qualitative_empty_dd_only_and_coa_only_modes(self):
        self.assertEqual(compare_limits("", "").status_code, "none")
        self.assertEqual(compare_limits("NMT 1.0%", "").status_code, "dd_only")
        self.assertEqual(compare_limits("", "NMT 0.5%").status_code, "coa_only")

        q_same = compare_limits("White crystalline powder", "white crystalline powder")
        self.assertEqual(q_same.status_code, "equivalent")
        self.assertEqual(q_same.confidence, 1.0)

        q_diff = compare_limits("Bột kết tinh trắng", "White granular powder")
        self.assertEqual(q_diff.status_code, "diff_text")
        self.assertLess(q_diff.confidence, 0.7)


class TestCriteriaMatcherFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT_DIR, "criteria_master.json"), "r", encoding="utf-8") as f:
            cls.master = json.load(f)
        cls.matcher = CriteriaMatcher(cls.master)

    def test_water_insoluble_matter_never_maps_to_water_content(self):
        for label in ("Water insoluble matter", "Chất không tan trong nước", "Water-insoluble matter"):
            cid = self.matcher.match_id(label)
            self.assertNotEqual(cid, "ham_luong_nuoc", f"{label!r} falsely mapped to ham_luong_nuoc")
            self.assertEqual(cid, "chat_khong_tan_trong_nuoc")
            mid, _ = self.matcher.match_to_master_id(label)
            self.assertNotEqual(mid, "ham_luong_nuoc")
            tcnl_disp = self.matcher.match_to_master_tcnl(label)
            self.assertNotEqual(tcnl_disp, "Hàm lượng nước / Water")

        mid_vi, _ = self.matcher.match_to_master_id("Chất không tan trong nước")
        self.assertEqual(mid_vi, "chat_khong_tan_trong_nuoc")

    def test_normalize_search_name_whole_word_synonyms_no_corruption(self):
        norm_env = normalize_search_name("Storage environment")
        self.assertIn("environment", norm_env)
        self.assertNotIn("envsat", norm_env)

        norm_iodine = normalize_search_name("Chỉ số iodine")
        self.assertIn("iodine", norm_iodine)
        self.assertNotIn("iodideine", norm_iodine)

    def test_sulfated_ash_vs_residue_on_ignition_dinh_tinh_subtests_alkalinity_and_potassium(self):
        self.assertEqual(self.matcher.match_id("Sulfated ash"), "tro_sulfat")
        self.assertEqual(self.matcher.match_id("Residue on ignition"), "can_sau_nung")
        self.assertEqual(self.matcher.match_to_master_tcnl("Sulfated ash"), "Tro sulfat / Sulfated ash")
        self.assertEqual(self.matcher.match_to_master_tcnl("Residue on ignition"), "Cắn sau nung / Residue on ignition")

        for letter in ("a", "b", "c", "d", "e", "f"):
            mid, _ = self.matcher.match_to_master_id(f"Identification {letter.upper()}")
            self.assertEqual(mid, f"dinh_tinh_{letter}")
        mid_gen, _ = self.matcher.match_to_master_id("Định tính / Identification")
        self.assertEqual(mid_gen, "dinh_tinh")

        self.assertEqual(self.matcher.match_id("Độ kiềm"), "acid_kiem")
        self.assertEqual(self.matcher.match_to_master_tcnl("Độ kiềm"), "Giới hạn acid - kiềm / Acidity or alkalinity")

        self.assertNotIn(self.matcher.match_id("Content of Potassium"), ("dinh_luong", "dinh_luong_hplc"))
        self.assertEqual(self.matcher.match_to_master_tcnl("Content of Potassium"), "Content of Potassium")
        self.assertEqual(self.matcher.match_id("Content of Potassium Sorbate"), "dinh_luong")

    def test_criteria_master_phase4_ich_q3d_and_physical_keys_present(self):
        expected_keys = (
            "kim_loai_chi", "kim_loai_cadmi", "kim_loai_thuy_ngan",
            "kim_loai_cobalt", "kim_loai_nickel", "kim_loai_vanadi", "kim_loai_dong",
            "dung_moi_ton_du", "noi_doc_to_vi_khuan", "do_vo_khuan",
            "do_dan_dien", "nhiet_do_nong_chay", "chi_so_khuc_xa",
            "do_tinh_khiet_quang_hoc", "tap_chat_nitrosamine", "kich_thuoc_tieu_phan",
        )
        for k in expected_keys:
            self.assertIn(k, self.master, f"Missing Phase 4 criteria_master key: {k}")
        self.assertEqual(self.matcher.match_id("Residual solvents"), "dung_moi_ton_du")
        self.assertEqual(self.matcher.match_id("Bacterial endotoxins"), "noi_doc_to_vi_khuan")


class TestScannerValidationAndReconcilerNeuroSymbolic(unittest.TestCase):
    def test_validate_scanned_criteria_phase4_fixes(self):
        items = [
            {"ten_chi_tieu": "Content of Potassium", "gioi_han": "24.5% – 27.6%"},
            {"ten_chi_tieu": "Acid value", "gioi_han": "Lead (Pb): NMT 1 ppm"},
            {"ten_chi_tieu": "Water insoluble matter", "gioi_han": "NMT 50 ppm"},
            {"ten_chi_tieu": "Độ pH / pH", "gioi_han": "USP <791>: 5.5 - 7.5 (1 in 20, 25°C)"},
        ]
        out = tcnl_scanner._validate_scanned_criteria(items)
        self.assertEqual(out[0]["gioi_han"], "24.5% – 27.6%")
        self.assertNotIn("_validation_warning", out[0])
        self.assertEqual(out[1]["ten_chi_tieu"], "Chì / Lead")
        self.assertEqual(out[2]["gioi_han"], "NMT 50 ppm")
        self.assertNotIn("_validation_warning", out[2])
        self.assertNotIn("_validation_warning", out[3])

    def test_reconciler_entries_match_guards(self):
        sig_tc = tcnl_reconciler._build_entry_sig("Tạp chất liên quan / Related substances")
        self.assertNotIn("chat", sig_tc["subs"])

        sig_a = tcnl_reconciler._build_entry_sig("Định tính A / Identification A")
        sig_b = tcnl_reconciler._build_entry_sig("Định tính B / Identification B")
        self.assertFalse(tcnl_reconciler._entries_match(sig_a, sig_b))

        sig_tamc = tcnl_reconciler._build_entry_sig("Giới hạn nhiễm khuẩn - TAMC")
        sig_tymc = tcnl_reconciler._build_entry_sig("Giới hạn nhiễm khuẩn - TYMC")
        self.assertFalse(tcnl_reconciler._entries_match(sig_tamc, sig_tymc))

        sig_pb = tcnl_reconciler._build_entry_sig("Lead (Pb)")
        sig_hm = tcnl_reconciler._build_entry_sig("Heavy metals / Kim loại nặng")
        self.assertFalse(tcnl_reconciler._entries_match(sig_pb, sig_hm))

        sig_ps = tcnl_reconciler._build_entry_sig("Assay of Potassium Sorbate")
        sig_k = tcnl_reconciler._build_entry_sig("Content of Potassium")
        self.assertEqual(sig_ps["ions"], set())
        self.assertEqual(sig_k["ions"], {"K"})
        self.assertFalse(tcnl_reconciler._entries_match(sig_ps, sig_k))

    def test_reconciler_deterministic_prepass_and_neuro_symbolic_post_override(self):
        unambiguous = {
            "Dược điển": [
                {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "98.0% – 102.0%"},
                {"ten_chi_tieu": "Mất khối lượng do làm khô / Loss on drying", "gioi_han": "NMT 1.0%"},
            ],
            "COA": [
                {"ten_chi_tieu": "Assay", "gioi_han": "99.0% – 101.0%"},
                {"ten_chi_tieu": "Loss on drying", "gioi_han": "NMT 1.0%"},
            ],
        }
        with patch("core.doc_processor.call_ai_engine", side_effect=AssertionError("Should not call LLM")) as mock_ai:
            res = tcnl_reconciler.tcnl_ai_semantic_reconciliation(
                unambiguous, "Google API", "gemini-4-neon", ["k"], []
            )
        self.assertEqual(mock_ai.call_count, 0)
        by_name = {r["ten_chi_tieu"]: r for r in res}
        self.assertEqual(by_name["Định lượng / Assay"]["status_code"], "coa_stricter")
        self.assertEqual(by_name["Định lượng / Assay"]["gioi_han_chot"], "99.0% – 101.0%")
        self.assertEqual(by_name["Mất khối lượng do làm khô / Loss on drying"]["status_code"], "equivalent")

        mixed = {
            "Dược điển": [
                {"ten_chi_tieu": "Tính chất / Appearance", "gioi_han": "Bột kết tinh trắng"},
            ],
            "COA": [
                {"ten_chi_tieu": "Appearance", "gioi_han": "White granular powder"},
            ],
        }
        wrong_llm_output = json.dumps({
            "items": [
                {
                    "ten_chi_tieu": "Tính chất / Appearance",
                    "gia_tri_theo_nguon": {"Dược điển": "Bột kết tinh trắng", "COA": "White granular powder"},
                    "danh_gia": "🟢 Tương đương",
                    "khuyen_nghi": "OK",
                    "gioi_han_chot": "Bột kết tinh trắng",
                    "status_code": "equivalent",
                },
                {
                    "ten_chi_tieu": "Kim loại nặng / Heavy metals",
                    "gia_tri_theo_nguon": {"Dược điển": "NMT 10 ppm", "COA": "NMT 20 ppm"},
                    "danh_gia": "🟢 Tương đương",
                    "khuyen_nghi": "LLM wrongly marked equivalent",
                    "gioi_han_chot": "NMT 20 ppm",
                    "status_code": "equivalent",
                },
            ]
        })
        with patch("core.doc_processor.call_ai_engine", return_value=wrong_llm_output) as mock_ai2:
            res2 = tcnl_reconciler.tcnl_ai_semantic_reconciliation(
                mixed, "Google API", "gemini-4-neon", ["k"], []
            )
        self.assertEqual(mock_ai2.call_count, 1)
        hm_row = next(r for r in res2 if "Heavy metals" in r["ten_chi_tieu"])
        self.assertEqual(hm_row["status_code"], "coa_looser")
        self.assertEqual(hm_row["gioi_han_chot"], "NMT 10 ppm")


if __name__ == "__main__":
    unittest.main()

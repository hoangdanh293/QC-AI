# -*- coding: utf-8 -*-
"""
Offline Tests for Phase 4.4, 4.5 & 4.8:
- sop_reference_library.json (29/29 tu_khoa_khoi_tao non-empty) & _find_matched_sop() disambiguation
- core/processing/style_cache.py (full-profile filtering before slice, Level-3 HPLC tag gating, 8/8 ma_chi_tieu populated)
- core/processing/reagent_linker.py (568 reagents read-only, RS/CRS standards, missing reagents, in-memory $...$ cleaning)
- core/processing/sop_qc_checker.py (all 5 axes: limit_parity, hplc_params, formula_consistency, deleted_leakage, bilingual_and_tags)
- ui_modules/ui_tro_ly.py (_search_sop dict schema fix, _detect_intent, <ACTIVE_DOSSIER_CONTEXT>)

100% offline: zero network calls, zero writes to reagent_library.json or any repo JSON.
"""

import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
import streamlit as st

from core import doc_processor
from core.processing import reagent_linker, sop_qc_checker, style_cache, tcnl_ui_logic
from ui_modules import ui_tro_ly

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestSopLibraryAndMatcher(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT_DIR, "sop_reference_library.json"), "r", encoding="utf-8") as f:
            cls.sop_lib = json.load(f)

    def test_sop_reference_library_all_29_entries_have_nonempty_keywords(self):
        self.assertEqual(len(self.sop_lib), 29)
        for sop_id, entry in self.sop_lib.items():
            kws = entry.get("tu_khoa_khoi_tao")
            self.assertIsInstance(kws, list, f"{sop_id} tu_khoa_khoi_tao must be list")
            self.assertGreater(len(kws), 0, f"{sop_id} has empty tu_khoa_khoi_tao")
            self.assertTrue(all(isinstance(k, str) and k.strip() for k in kws), f"{sop_id} has blank keyword")

    def test_find_matched_sop_disambiguates_pharmacopoeia_and_methods(self):
        hit_2arg = tcnl_ui_logic._find_matched_sop("Kim loại nặng", self.sop_lib)
        self.assertIsNotNone(hit_2arg)
        self.assertIn("kim_loai_nang", hit_2arg)

        self.assertEqual(
            tcnl_ui_logic._find_matched_sop(
                "Heavy metals", self.sop_lib, limit_text="NMT 10 ppm (BP 2.4.8 Method A)", standard_hint="BP"
            ),
            "gioi_han_kim_loai_nang_BP_A",
        )
        self.assertEqual(
            tcnl_ui_logic._find_matched_sop(
                "Heavy metals", self.sop_lib, limit_text="NMT 10 ppm (USP <231> Method II)", standard_hint="USP"
            ),
            "gioi_han_kim_loai_nang_USP_II",
        )
        self.assertEqual(
            tcnl_ui_logic._find_matched_sop(
                "Kim loại nặng", self.sop_lib, limit_text="Phương pháp 3 (DĐVN)", standard_hint="DĐVN"
            ),
            "gioi_han_kim_loai_nang_VN_3",
        )

        self.assertEqual(
            tcnl_ui_logic._find_matched_sop(
                "Giới hạn nhiễm khuẩn", self.sop_lib, limit_text="Phương pháp màng lọc (DĐVN 13.6)"
            ),
            "gioi_han_vi_sinh_mang_loc",
        )
        self.assertEqual(
            tcnl_ui_logic._find_matched_sop(
                "Giới hạn nhiễm khuẩn", self.sop_lib, limit_text="Phương pháp đĩa thạch trực tiếp (DĐVN 13.6)"
            ),
            "gioi_han_vi_sinh_truc_tiep",
        )


class TestStyleCacheAndLibraryCompleteness(unittest.TestCase):
    def setUp(self):
        style_cache.invalidate_instruction_cache()

    def tearDown(self):
        style_cache.invalidate_instruction_cache()

    def test_style_examples_library_all_profiles_have_ma_chi_tieu_populated(self):
        with open(os.path.join(ROOT_DIR, "style_examples_library.json"), "r", encoding="utf-8") as f:
            lib = json.load(f)
        profiles = [k for k in lib if k != "_meta"]
        self.assertGreaterEqual(len(profiles), 13)
        null_items = [
            (pid, vd.get("ten_chi_tieu"))
            for pid in profiles
            for vd in (lib[pid].get("vi_du_chi_tiet") or [])
            if vd.get("ma_chi_tieu") is None
        ]
        self.assertEqual(null_items, [], f"Found null ma_chi_tieu entries: {null_items}")

    def test_get_relevant_style_examples_filters_all_profiles_before_slicing(self):
        lib = {}
        for i in range(1, 13):
            lib[f"p_{i}"] = {
                "ten_nguyen_lieu": f"Material {i}",
                "la_mau_vang": True,
                "ngay_tao": f"{20 - i:02d}/10/2026 10:00",
                "vi_du_chi_tiet": [
                    {"ten_chi_tieu": "Độ pH", "ma_chi_tieu": "do_pH", "noi_dung_mau": "pH 5.0-7.0"}
                ],
            }
        lib["p_13"] = {
            "ten_nguyen_lieu": "Rare Iron Profile",
            "la_mau_vang": False,
            "ngay_tao": "01/01/2024 08:00",
            "vi_du_chi_tiet": [
                {"ten_chi_tieu": "Giới hạn Sắt", "ma_chi_tieu": "gioi_han_sat", "noi_dung_mau": "Không quá 10 ppm"}
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, "style_examples_library.json"), "w", encoding="utf-8") as f:
                json.dump(lib, f, ensure_ascii=False)
            with open(os.path.join(tmpdir, "criteria_master.json"), "w", encoding="utf-8") as f:
                json.dump({}, f)

            fake_mod_file = os.path.join(tmpdir, "core", "doc_processor.py")
            with patch.object(doc_processor, "__file__", fake_mod_file):
                out = style_cache.get_relevant_style_examples(target_criteria_ids=["gioi_han_sat"], max_examples=2)

        self.assertIn("Rare Iron Profile", out)
        self.assertIn("Giới hạn Sắt", out)

    def test_level3_hplc_tag_gating_in_relevant_method_instructions(self):
        phys_instr, _, _ = style_cache.get_relevant_method_instructions(
            target_criteria_ids=["do_pH", "ham_luong_nuoc", "tro_sulfat"],
            target_criteria_names=["Độ pH", "Hàm lượng nước", "Tro sulfat"],
        )
        for tag in ("cot_hplc", "toc_do_dong", "the_tich_tiem", "tinh_thich_hop_he_thong"):
            self.assertNotIn(f"(Mã ID/Tag: {tag})", phys_instr)

        hplc_instr, _, _ = style_cache.get_relevant_method_instructions(
            target_criteria_ids=["dinh_luong_hplc"],
            target_criteria_names=["Định lượng HPLC"],
        )
        self.assertIn("(Mã ID/Tag: cot_hplc)", hplc_instr)
        self.assertIn("(Mã ID/Tag: toc_do_dong)", hplc_instr)


class TestReagentLinkerReadOnly(unittest.TestCase):
    def test_reagent_linker_indexes_568_cleans_latex_and_never_touches_disk(self):
        reagent_path = os.path.join(ROOT_DIR, "reagent_library.json")
        with open(reagent_path, "rb") as f:
            before_sha = hashlib.sha256(f.read()).hexdigest()

        idx = reagent_linker.build_reagent_index()
        self.assertEqual(len(idx["entries"]), 568)

        cleaned_str = reagent_linker.clean_reagent_latex(r"Mix $\ce{H2SO4}$ ($10\times 10^{-3}$ $\alpha$)")
        self.assertNotIn("$", cleaned_str)
        self.assertIn("H2SO4", cleaned_str)
        self.assertIn("10⁻³", cleaned_str)
        self.assertIn("×", cleaned_str)
        self.assertIn("α", cleaned_str)

        for ent in idx["entries"].values():
            self.assertNotIn("$", ent["ten_tieng_anh"])
            self.assertNotIn("$", ent["ten_tieng_viet"])
            self.assertNotIn("$", ent["cach_pha"])

        sop_map = {
            "Định lượng": (
                "Pha chuẩn với USP Potassium Sorbate RS và dùng dung dịch Acetic acid (TT). "
                "Chuẩn bị thêm dung dịch XYZ Imaginary Reagent (TT) và Potassium Sorbate EPCRS."
            ),
            "Kim loại nặng": "Dùng dung dịch Thioacetamide R và chuẩn chì (Lead).",
        }
        bom = reagent_linker.extract_reagents_and_standards(sop_map)
        std_names = [s["name"] for s in bom["reference_standards"]]
        self.assertTrue(any("Potassium Sorbate" in n for n in std_names))
        self.assertTrue(any(s["pharmacopoeia"] == "USP" for s in bom["reference_standards"]))
        self.assertTrue(any(s["pharmacopoeia"] == "EP" for s in bom["reference_standards"]))

        matched_in_lib = [r for r in bom["reagents"] if r["in_library"]]
        self.assertGreaterEqual(len(matched_in_lib), 1)
        self.assertTrue(any("XYZ Imaginary Reagent" in m for m in bom["missing_reagents"]))
        self.assertGreaterEqual(len(bom["warnings"]), 1)

        with open(reagent_path, "rb") as f:
            after_sha = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(before_sha, after_sha, "reagent_library.json on disk must NEVER be modified!")


class TestSopQcChecker(unittest.TestCase):
    def test_sop_qc_pass_complete_bilingual_hplc(self):
        sop = (
            "<b>Cách tiến hành / Procedure:</b>\n"
            "Pha động / Mobile phase: Hỗn hợp đệm và methanol.\n"
            "Cột / Column: C18 (250 mm × 4,6 mm; 5 µm).\n"
            "Detector: UV tại bước sóng 254 nm.\n"
            "Tốc độ dòng / Flow rate: 1,0 mL/phút.\n"
            "Thể tích tiêm / Injection volume: 20 µL.\n"
            "Tính thích hợp hệ thống / System suitability: RSD <= 2,0%.\n"
            "Hàm lượng (%) = (r_U / r_S) * (C_S / C_U) * 100\n"
            "Trong đó / Where: r_U là diện tích pic thử; r_S là diện tích pic chuẩn; "
            "C_S là nồng độ chuẩn; C_U là nồng độ thử.\n"
            "Yêu cầu: 98,0% - 102,0% / Requirement: 98.0% - 102.0%"
        )
        res = sop_qc_checker.check_sop_qc(
            "Định lượng / Assay (HPLC)", "98.0% - 102.0%", sop, bilingual=True
        )
        self.assertEqual(res["status"], "pass")
        self.assertEqual(res["badge"], "🟢 Đạt")
        self.assertEqual(res["issues"], [])

    def test_sop_qc_fail_limit_mismatch_basis_conflict_and_deleted_leakage(self):
        sop_mismatch = (
            "Cách tiến hành / Procedure: Đo pH theo USP <791>.\n"
            "Yêu cầu: 4,0 - 5,0 / Requirement: 4.0 - 5.0"
        )
        res_lim = sop_qc_checker.check_sop_qc("Độ pH", "5.0 - 7.0", sop_mismatch, bilingual=True)
        self.assertEqual(res_lim["status"], "fail")
        self.assertFalse(res_lim["checks"]["limit_parity"]["ok"])

        sop_basis = (
            "Cách tiến hành / Procedure: Tiến hành sắc ký.\n"
            "Yêu cầu: 98,0% - 102,0% (chế phẩm khan) / Requirement: 98.0% - 102.0% (anhydrous basis)"
        )
        res_basis = sop_qc_checker.check_sop_qc(
            "Định lượng", "98.0% - 102.0% (dried basis)", sop_basis, bilingual=True
        )
        self.assertEqual(res_basis["status"], "fail")
        self.assertFalse(res_basis["checks"]["limit_parity"]["ok"])

        sop_leak = (
            "Cách tiến hành / Procedure: Chuẩn độ bằng 0.1 N perchloric acid VS (Titration).\n"
            "Yêu cầu: 98,0% - 102,0% / Requirement: 98.0% - 102.0%"
        )
        res_leak = sop_qc_checker.check_sop_qc(
            "Định lượng", "98.0% - 102.0%", sop_leak,
            bilingual=True, deleted_keywords=["perchloric acid", "titration"],
        )
        self.assertEqual(res_leak["status"], "fail")
        self.assertFalse(res_leak["checks"]["deleted_leakage"]["ok"])

    def test_sop_qc_warn_formula_hplc_and_bilingual_tags(self):
        sop_incomplete = (
            "<b>Cách tiến hành / Procedure:</b>\n"
            "Sắc ký lỏng HPLC với pha động methanol.\n"
            "Hàm lượng (%) = (r_U / r_S) * (C_X / C_U) * 100\n"
            "Trong đó: r_U, r_S, C_U.\n"
            "Yêu cầu: 98,0% - 102,0% / Requirement: 98.0% - 102.0%"
        )
        res_warn = sop_qc_checker.check_sop_qc("Định lượng HPLC", "98.0% - 102.0%", sop_incomplete, bilingual=True)
        self.assertEqual(res_warn["status"], "warn")
        self.assertFalse(res_warn["checks"]["hplc_params"]["ok"])
        self.assertFalse(res_warn["checks"]["formula_consistency"]["ok"])
        self.assertIn("C_X", res_warn["checks"]["formula_consistency"]["detail"])

        sop_bad_lang = (
            "<b>Cách tiến hành: Dissolve 10 mg in water.\n"
            "Dịch: Yêu cầu: NMT 1,0%"
        )
        res_lang = sop_qc_checker.check_sop_qc("Độ ẩm", "NMT 1.0%", sop_bad_lang, bilingual=False)
        self.assertEqual(res_lang["status"], "warn")
        self.assertFalse(res_lang["checks"]["bilingual_and_tags"]["ok"])

    def test_sop_qc_empty_sop_fails_cleanly(self):
        res = sop_qc_checker.check_sop_qc("Độ pH", "5.0 - 7.0", "   ")
        self.assertEqual(res["status"], "fail")
        self.assertFalse(res["checks"]["limit_parity"]["ok"])


class TestUiTroLyFixes(unittest.TestCase):
    def test_search_sop_dict_schema_and_detect_intent(self):
        hits_hm = ui_tro_ly._search_sop("kim loại nặng BP 2.4.8", top_k=2)
        self.assertGreaterEqual(len(hits_hm), 1)
        self.assertTrue(any("BP" in h.get("ten_hien_thi", "") for h in hits_hm))
        self.assertTrue(all(h.get("noi_dung_sop") for h in hits_hm))

        self.assertEqual(ui_tro_ly._detect_intent("Cho mình hỏi SOP kim loại nặng BP 2.4.8 là gì?"), "sop")
        self.assertEqual(ui_tro_ly._detect_intent("Cách pha dung dịch thioacetamide thế nào?"), "reagent")

    def test_build_active_dossier_context_injection(self):
        df = pd.DataFrame([
            {
                "Tên Chỉ Tiêu": "Định lượng / Assay",
                "Dược điển": "98.0% - 102.0%",
                "COA": "97.5% - 102.0%",
                "Giới hạn chốt": "98.0% - 102.0%",
                "_status_code": "coa_looser",
                "Đánh giá & Khuyến nghị": "🔴 COA nới lỏng hơn",
            }
        ])
        fake_state = {
            "tcnl_comparison_df": df,
            "tcnl_monograph_name": "Potassium Sorbate",
            "tcnl_tieu_chuan": "USP-NF 2025",
            "tcnl_qc_results": {
                "Định lượng / Assay": {"status": "warn", "badge": "🟡 Cần xem", "issues": ["Thiếu RSD"]}
            },
        }
        with patch.object(st, "session_state", fake_state):
            ctx = ui_tro_ly._build_active_dossier_context(max_chars=4000)

        self.assertTrue(ctx.startswith("<ACTIVE_DOSSIER_CONTEXT>"))
        self.assertTrue(ctx.endswith("</ACTIVE_DOSSIER_CONTEXT>"))
        self.assertLessEqual(len(ctx), 4000)
        self.assertIn("Potassium Sorbate", ctx)
        self.assertIn("coa_looser", ctx)
        self.assertIn("Thiếu RSD", ctx)


if __name__ == "__main__":
    unittest.main()

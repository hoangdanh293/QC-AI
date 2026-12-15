# -*- coding: utf-8 -*-
"""
Gate 2 Empirical Challenger (Shard 1) — Minimal Reproducible Regression Tests
Covers reproducible bugs in pharmacopoeia_parser, limit_comparator,
criteria_matcher, tcnl_reconciler, and sop_qc_checker.
"""

import json
import os
import unittest

from core.processing.criteria_matcher import CriteriaMatcher
from core.processing.file_ingestion import PageAnalysis
from core.processing.limit_comparator import compare_limits, parse_limit
from core.processing.pharmacopoeia_parser import (
    extract_digital_coa_table,
    parse_pharmacopoeia_text,
)
from core.processing.sop_qc_checker import check_sop_qc
from core.processing.tcnl_reconciler import _build_entry_sig, _entries_match


class TestChallengerShard1Regressions(unittest.TestCase):
    def test_limit_nlt_and_nmt_preserves_lower_bound(self):
        """Combined 'NLT X and NMT Y' must parse as interval [X, Y], not upper-only (-inf, Y]."""
        p = parse_limit("Not less than 98.0% and not more than 102.0%", criterion_name="Assay")
        self.assertEqual(p.kind, "interval")
        self.assertAlmostEqual(p.low, 98.0, places=4)
        self.assertAlmostEqual(p.high, 102.0, places=4)

        cmp_res = compare_limits("NLT 98.0% and NMT 102.0%", "90.0% - 102.0%", criterion_name="Assay")
        self.assertEqual(cmp_res.status_code, "coa_looser")

    def test_limit_scientific_multiplier_10_pow(self):
        """Scientific notation like '<= 1.0 x 10^3 CFU/g' must evaluate to 1000.0, not 1.0."""
        p = parse_limit("<= 1.0 x 10^3 CFU/g", criterion_name="TAMC")
        self.assertEqual(p.kind, "upper")
        self.assertAlmostEqual(p.high, 1000.0, places=4)

        cmp_res = compare_limits("<= 1.0 x 10^3 CFU/g", "<= 1000 CFU/g", criterion_name="TAMC")
        self.assertEqual(cmp_res.status_code, "equivalent")

    def test_limit_multi_clause_does_not_mark_looser_second_clause_equivalent(self):
        """Multi-clause impurity limits must not ignore a looser second clause."""
        cmp_res = compare_limits(
            "NMT 0.1% any individual impurity; NMT 0.5% total impurities",
            "NMT 0.1% any individual impurity; NMT 1.0% total impurities",
            criterion_name="Related substances",
        )
        self.assertNotEqual(cmp_res.status_code, "equivalent")

    def test_pharmacopoeia_delete_single_line_and_bare_triangle_terminator(self):
        """Single-line ▲...▲ (NF ...) or bare trailing ▲ under Delete must exit DELETE state."""
        txt_single = (
            "Monograph X\nASSAY\nDelete the following:\n"
            "▲Titration <541>▲ (NF 1-May-2020)\nProcedure B <621>: 98.0%"
        )
        sl_single = parse_pharmacopoeia_text(txt_single)
        self.assertNotIn("<541>", sl_single.clean_text)
        self.assertIn("Procedure B <621>: 98.0%", sl_single.clean_text)

        txt_bare = (
            "Monograph X\nASSAY\nDelete the following:\n"
            "▲Titration <541>\nSample: 200 mg▲\nProcedure B <621>: 98.0%"
        )
        sl_bare = parse_pharmacopoeia_text(txt_bare)
        self.assertNotIn("<541>", sl_bare.clean_text)
        self.assertIn("Procedure B <621>: 98.0%", sl_bare.clean_text)

    def test_extract_digital_coa_table_does_not_promote_result_when_spec_col_empty(self):
        """When Specification column exists, an empty Spec cell must NOT pull batch Result into gioi_han."""
        page = PageAnalysis(
            page_num=1,
            classification="digital",
            raw_char_count=300,
            clean_char_count=300,
            image_coverage=0.0,
            noisy_token_ratio=0.0,
            garbage_char_ratio=0.0,
            drawings_count=4,
            tables_strict_count=1,
            markdown_text="COA",
            tables=[
                {
                    "page": 1,
                    "rows": [
                        ["Test Item", "Specification", "Result"],
                        ["Appearance", "White powder", "White powder"],
                        ["Assay", "", "99.4%"],
                    ],
                }
            ],
            needs_vision=False,
        )
        extracted = extract_digital_coa_table(pages=[page], file_name="coa.pdf") or []
        assay_rows = [r for r in extracted if r.get("ten_chi_tieu") == "Assay"]
        self.assertEqual(assay_rows, [])

    def test_criteria_matcher_consistency_and_short_element_names(self):
        """CriteriaMatcher must align salt assay, Identification A-F, and 4-char elements like Lead (Pb)."""
        master_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "criteria_master.json")
        with open(master_path, "r", encoding="utf-8") as f:
            cmaster = json.load(f)
        matcher = CriteriaMatcher(cmaster)

        ma_id, _ = matcher.match_to_master_id("Content of Potassium Sorbate")
        self.assertEqual(ma_id, "dinh_luong")
        self.assertEqual(matcher.match_id("Identification B"), "dinh_tinh_b")
        self.assertEqual(matcher.match_id("Lead (Pb)"), "kim_loai_chi")

    def test_reconciler_entries_match_tamc_and_lead_bilingual(self):
        """_entries_match must match bilingual TAMC and Lead (Pb) vs Giới hạn chì."""
        master_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "criteria_master.json")
        with open(master_path, "r", encoding="utf-8") as f:
            cmaster = json.load(f)

        self.assertTrue(
            _entries_match(
                _build_entry_sig("Total aerobic microbial count (TAMC)", cmaster),
                _build_entry_sig("Tổng số vi khuẩn hiếu khí", cmaster),
            )
        )
        self.assertTrue(
            _entries_match(
                _build_entry_sig("Lead (Pb)", cmaster),
                _build_entry_sig("Giới hạn chì", cmaster),
            )
        )

    def test_sop_qc_checker_bilingual_requirement_header(self):
        """check_sop_qc must detect limit discrepancy on 'Yêu cầu / Requirement:' lines."""
        sop = (
            "<b>Yêu cầu / Requirement:</b> Không quá 2,0% / NMT 2.0%\n"
            "Cách tiến hành: Sấy ở 105°C. / Procedure: Dry at 105°C."
        )
        res = check_sop_qc("Loss on drying", "NMT 1.0%", sop, bilingual=True)
        self.assertFalse(res["checks"]["limit_parity"]["ok"])
        self.assertEqual(res["status"], "fail")


if __name__ == "__main__":
    unittest.main()

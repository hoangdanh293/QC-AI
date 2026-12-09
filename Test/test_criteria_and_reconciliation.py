# -*- coding: utf-8 -*-
"""
Offline Tests for Criteria Scanning, Semantic Reconciliation, Validation & Style Caches
(Milestones 1.3, 1.5, 1.6, 1.13: CORE-004, CORE-009, CORE-010, CORE-017, CORE-018, AI-010).
100% offline: zero network calls, zero edits to repo JSON files.
"""

import ast
import glob
import io
import json
import os
import tempfile
import threading
import unittest
from collections import Counter
from unittest.mock import patch

from core import doc_processor
from core.processing import hsnl_extractor, tcnl_reconciler, tcnl_scanner
from core.processing.criteria_matcher import CriteriaMatcher

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestDocProcessorASTAndHygiene(unittest.TestCase):
    def test_zero_duplicate_top_level_defs_in_doc_processor(self):
        path = os.path.join(ROOT_DIR, "core", "doc_processor.py")
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
        func_names = [
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        dups = [name for name, cnt in Counter(func_names).items() if cnt > 1]
        self.assertEqual(dups, [], f"Duplicate top-level defs in core/doc_processor.py: {dups}")


class TestValidateScannedCriteria(unittest.TestCase):
    def test_ph_unit_exclusion_does_not_flag_25c_or_5_percent(self):
        items = [
            {"ten_chi_tieu": "Độ pH / pH", "gioi_han": "pH 5,0 - 7,0 (dung dịch 5% ở 25°C)"},
            {"ten_chi_tieu": "pH dung dịch", "gioi_han": "pH 18,5"},
        ]
        out = doc_processor._validate_scanned_criteria(items)
        self.assertNotIn("_validation_warning", out[0])
        self.assertIn("_validation_warning", out[1])

    def test_assay_potency_units_preserved_while_sub50_percent_cleared(self):
        items = [
            {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "Tối thiểu 950 IU/mg (ẩm <= 2,0%)"},
            {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "Tối thiểu 100 UI/mg (ẩm <= 1,5%)"},
            {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "Không quá 2,0%"},
        ]
        out = doc_processor._validate_scanned_criteria(items)
        self.assertEqual(out[0]["gioi_han"], "Tối thiểu 950 IU/mg (ẩm <= 2,0%)")
        self.assertNotIn("_validation_warning", out[0])
        self.assertEqual(out[1]["gioi_han"], "Tối thiểu 100 UI/mg (ẩm <= 1,5%)")
        self.assertNotIn("_validation_warning", out[1])
        self.assertEqual(out[2]["gioi_han"], "")
        self.assertIn("_validation_warning", out[2])


class TestScanAndSecondPassAudit(unittest.TestCase):
    def _dummy_files_data(self):
        return [{"file_name": "test.pdf", "mime_type": "application/pdf", "data": "AA=="}]

    def test_second_pass_audit_gating_and_post_audit_validation(self):
        # 1. >= 3 items and enable_second_pass_audit=False -> 1 AI call only
        three_items = json.dumps([
            {"ten_chi_tieu": "Tính chất / Appearance", "gioi_han": "Bột trắng / White powder"},
            {"ten_chi_tieu": "Độ tan / Solubility", "gioi_han": "Tan trong nước / Soluble in water"},
            {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "98,0% - 102,0%"},
        ])
        with patch("core.doc_processor.call_ai_engine", return_value=three_items) as mock_ai:
            res = doc_processor.tcnl_scan_criteria_and_limits(
                uploaded_files=None,
                source_label="Dược điển",
                provider="Google API",
                model="gemini-3.8-flash",
                google_keys=["k"],
                openai_keys=[],
                files_data=self._dummy_files_data(),
                enable_second_pass_audit=False,
            )
        self.assertEqual(mock_ai.call_count, 1)
        self.assertEqual(len(res), 3)

        # 2. >= 3 items and enable_second_pass_audit=True -> triggers 2nd pass AND validates merged result
        recovered_bad = json.dumps([
            {"ten_chi_tieu": "Chỉ số acid / Acid value", "gioi_han": "Lead <= 1 mg/kg"},
        ])
        with patch("core.doc_processor.call_ai_engine", side_effect=[three_items, recovered_bad]) as mock_ai2:
            res2 = doc_processor.tcnl_scan_criteria_and_limits(
                uploaded_files=None,
                source_label="Dược điển",
                provider="Google API",
                model="gemini-3.8-flash",
                google_keys=["k"],
                openai_keys=[],
                files_data=self._dummy_files_data(),
                enable_second_pass_audit=True,
            )
        self.assertEqual(mock_ai2.call_count, 2)
        self.assertEqual(len(res2), 4)
        # _validate_scanned_criteria must have run AFTER 2nd pass merge to fix Heavy Metal name
        self.assertEqual(res2[3]["ten_chi_tieu"], "Chì / Lead")

        # 3. 0 < len < 3 triggers 2nd pass even when enable_second_pass_audit=False
        two_items = json.dumps([
            {"ten_chi_tieu": "Tính chất / Appearance", "gioi_han": "Bột trắng"},
            {"ten_chi_tieu": "Định lượng / Assay", "gioi_han": "99,0% - 101,0%"},
        ])
        with patch("core.doc_processor.call_ai_engine", side_effect=[two_items, "[]"]) as mock_ai3:
            res3 = doc_processor.tcnl_scan_criteria_and_limits(
                uploaded_files=None,
                source_label="COA",
                provider="Google API",
                model="gemini-3.8-flash",
                google_keys=["k"],
                openai_keys=[],
                files_data=self._dummy_files_data(),
                enable_second_pass_audit=False,
            )
        self.assertEqual(mock_ai3.call_count, 2)
        self.assertEqual(len(res3), 2)


class TestReconciliationAndMatching(unittest.TestCase):
    def test_match_criteria_id_by_name_ph_maps_to_do_ph(self):
        with open(os.path.join(ROOT_DIR, "criteria_master.json"), "r", encoding="utf-8") as f:
            cm = json.load(f)
        self.assertEqual(doc_processor.match_criteria_id_by_name("pH", cm), "do_pH")
        self.assertEqual(doc_processor.match_criteria_id_by_name("pH dung dịch", cm), "do_pH")

    def test_reconciliation_recovers_potassium_when_only_water_returned(self):
        source_dict = {
            "Dược điển": [
                {"ten_chi_tieu": "Hàm lượng nước / Water", "gioi_han": "Không quá 1,0%"},
                {"ten_chi_tieu": "Hàm lượng Kali / Content of Potassium", "gioi_han": "24,5% - 27,6%"},
            ]
        }
        ai_partial = json.dumps([
            {
                "ten_chi_tieu": "Hàm lượng nước / Water",
                "gia_tri_theo_nguon": {"Dược điển": "Không quá 1,0%", "COA": ""},
                "danh_gia": "🔵 Chỉ có Dược điển",
                "khuyen_nghi": "Bổ sung",
                "gioi_han_chot": "Không quá 1,0%",
                "status_code": "dd_only",
            }
        ])
        with patch("core.doc_processor.call_ai_engine", return_value=ai_partial):
            reconciled = doc_processor.tcnl_ai_semantic_reconciliation(
                source_dict, "Google API", "gemini-3.8-flash", ["k"], [], bilingual=True
            )
        names = [it.get("ten_chi_tieu", "") for it in reconciled]
        self.assertIn("Hàm lượng nước / Water", names)
        self.assertIn("Hàm lượng Kali / Content of Potassium", names)


class TestStyleExamplesSortAndCacheSafety(unittest.TestCase):
    def setUp(self):
        doc_processor.invalidate_instruction_cache()

    def tearDown(self):
        doc_processor.invalidate_instruction_cache()

    def test_style_examples_sort_gold_standard_and_newest_dd_mm_yyyy(self):
        sample_lib = {
            "non_gold_new": {
                "ten_nguyen_lieu": "NonGold New",
                "la_mau_vang": False,
                "ngay_tao": "31/12/2026 10:00",
                "vi_du_chi_tiet": [{"ten_chi_tieu": "Tính chất", "noi_dung_mau": "Bột trắng"}],
            },
            "gold_old": {
                "ten_nguyen_lieu": "Gold Old",
                "la_mau_vang": True,
                "ngay_tao": "01/02/2025 09:00",
                "vi_du_chi_tiet": [{"ten_chi_tieu": "Tính chất", "noi_dung_mau": "Bột trắng"}],
            },
            "gold_new": {
                "ten_nguyen_lieu": "Gold New",
                "la_mau_vang": True,
                "ngay_tao": "15/11/2026 14:30",
                "vi_du_chi_tiet": [{"ten_chi_tieu": "Tính chất", "noi_dung_mau": "Bột trắng"}],
            },
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            lib_path = os.path.join(tmpdir, "style_examples_library.json")
            cm_path = os.path.join(tmpdir, "criteria_master.json")
            with open(lib_path, "w", encoding="utf-8") as f:
                json.dump(sample_lib, f, ensure_ascii=False)
            with open(cm_path, "w", encoding="utf-8") as f:
                json.dump({}, f)

            # Point doc_processor.__file__ base_dir resolution to tmpdir via os.path.dirname
            fake_mod_file = os.path.join(tmpdir, "core", "doc_processor.py")
            with patch.object(doc_processor, "__file__", fake_mod_file):
                out = doc_processor.get_relevant_style_examples(max_examples=3)

        pos_gold_new = out.find("Gold New")
        pos_gold_old = out.find("Gold Old")
        pos_non_gold = out.find("NonGold New")
        self.assertNotEqual(pos_gold_new, -1)
        self.assertLess(pos_gold_new, pos_gold_old)
        self.assertLess(pos_gold_old, pos_non_gold)

    def test_style_examples_cache_lru_maxsize_64_and_no_error_caching(self):
        self.assertIsInstance(doc_processor._CACHE_LOCK, type(threading.RLock()))
        self.assertEqual(doc_processor._STYLE_EXAMPLES_MAXSIZE, 64)

        sample_lib = {
            "e1": {
                "ten_nguyen_lieu": "Sample One",
                "la_mau_vang": True,
                "ngay_tao": "01/07/2026 13:05",
                "vi_du_chi_tiet": [{"ten_chi_tieu": "Tính chất", "noi_dung_mau": "Bột trắng"}],
            }
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            lib_path = os.path.join(tmpdir, "style_examples_library.json")
            cm_path = os.path.join(tmpdir, "criteria_master.json")
            with open(cm_path, "w", encoding="utf-8") as f:
                json.dump({}, f)

            fake_mod_file = os.path.join(tmpdir, "core", "doc_processor.py")
            with patch.object(doc_processor, "__file__", fake_mod_file):
                # 1. Corrupt JSON must NOT be cached!
                with open(lib_path, "w", encoding="utf-8") as f:
                    f.write("{corrupt json")
                res_err = doc_processor.get_relevant_style_examples(target_criteria_ids=["cam_quan"])
                self.assertEqual(res_err, "")
                self.assertEqual(len(doc_processor._STYLE_EXAMPLES_CACHE), 0)

                # Once repaired, subsequent call must read valid data immediately
                with open(lib_path, "w", encoding="utf-8") as f:
                    json.dump(sample_lib, f, ensure_ascii=False)
                res_ok = doc_processor.get_relevant_style_examples(target_criteria_ids=["cam_quan"])
                self.assertIn("Sample One", res_ok)

                # 2. LRU bound maxsize=64
                for i in range(70):
                    doc_processor.get_relevant_style_examples(target_criteria_ids=[f"crit_{i}"])
                self.assertEqual(len(doc_processor._STYLE_EXAMPLES_CACHE), 64)

                # 3. invalidate_instruction_cache increments _CACHE_GEN and clears caches
                prev_gen = doc_processor._CACHE_GEN
                doc_processor.invalidate_instruction_cache()
                self.assertGreater(doc_processor._CACHE_GEN, prev_gen)
                self.assertEqual(len(doc_processor._STYLE_EXAMPLES_CACHE), 0)


class TestPhase2ArchitectureAndCriteriaMatcher(unittest.TestCase):
    def test_ast_zero_circular_imports_and_zero_cross_ui_imports(self):
        # Collect all modules in core/ and ui_modules/
        modules: dict[str, str] = {}
        for pkg in ("core", "ui_modules"):
            pkg_root = os.path.join(ROOT_DIR, pkg)
            for dirpath, _, files in os.walk(pkg_root):
                for fn in files:
                    if not fn.endswith(".py"):
                        continue
                    fpath = os.path.join(dirpath, fn)
                    rel = os.path.relpath(fpath, ROOT_DIR).replace(os.sep, "/")
                    if fn == "__init__.py":
                        mod_name = rel[:-len("/__init__.py")].replace("/", ".")
                    else:
                        mod_name = rel[:-3].replace("/", ".")
                    modules[mod_name] = fpath

        graph: dict[str, set[str]] = {m: set() for m in modules}
        cross_ui_imports: list[tuple[str, str]] = []

        for mod_name, fpath in modules.items():
            with open(fpath, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=fpath)
            for node in ast.walk(tree):
                imported: list[str] = []
                if isinstance(node, ast.Import):
                    imported = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    if node.level > 0:
                        parts = mod_name.split(".")
                        base = parts[:-node.level] if node.level <= len(parts) else []
                        imported = [".".join(base + [node.module])]
                    else:
                        imported = [node.module]
                    for alias in node.names:
                        cand = f"{imported[0]}.{alias.name}"
                        if cand in modules:
                            imported.append(cand)

                for target in imported:
                    if mod_name.startswith("ui_modules.") and target.startswith("ui_modules.") and target != mod_name:
                        cross_ui_imports.append((mod_name, target))
                    if target in graph and target != mod_name:
                        graph[mod_name].add(target)

        self.assertEqual(cross_ui_imports, [], f"Cross-UI imports found: {cross_ui_imports}")

        # DFS cycle detection
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {m: WHITE for m in graph}
        cycles: list[list[str]] = []

        def dfs(u: str, stack: list[str]):
            color[u] = GRAY
            stack.append(u)
            for v in sorted(graph[u]):
                if color[v] == GRAY:
                    idx = stack.index(v)
                    cycles.append(stack[idx:] + [v])
                elif color[v] == WHITE:
                    dfs(v, stack)
            stack.pop()
            color[u] = BLACK

        for m in sorted(graph):
            if color[m] == WHITE:
                dfs(m, [])

        self.assertEqual(cycles, [], f"Circular imports detected: {cycles}")

    def test_doc_processor_shim_under_150_lines_and_decision_module_deleted(self):
        shim_path = os.path.join(ROOT_DIR, "core", "doc_processor.py")
        with open(shim_path, "r", encoding="utf-8") as f:
            line_count = len(f.readlines())
        self.assertLess(line_count, 150, f"core/doc_processor.py has {line_count} lines (must be < 150)")

        self.assertFalse(
            os.path.exists(os.path.join(ROOT_DIR, "core", "decision_module.py")),
            "Dead core/decision_module.py must be deleted",
        )

        # Dead debug path and dead key removed from core/
        for dirpath, _, files in os.walk(os.path.join(ROOT_DIR, "core")):
            for fn in files:
                if fn.endswith(".py"):
                    fp = os.path.join(dirpath, fn)
                    with open(fp, "r", encoding="utf-8") as f:
                        src = f.read()
                    self.assertNotIn("Phieu_KNNL_AI", src, f"Dead debug path in {fp}")
                    self.assertNotIn("tong_chi_tieu_hoc", src, f"Dead key in {fp}")

    def test_criteria_matcher_level_1_2_filter_ph_mapping_and_ion_preservation(self):
        master = {
            "do_pH": {"ten_hien_thi": "Độ pH / pH", "cap_do_phan_muc": 2},
            "cot_sac_ky": {"ten_hien_thi": "Cột", "cap_do_phan_muc": 3},
            "dinh_luong": {"ten_hien_thi": "Định lượng / Assay", "cap_do_phan_muc": 1},
            "gioi_han_phosphate": {"ten_hien_thi": "Giới hạn Phosphate / Phosphates", "cap_do_phan_muc": 2},
        }
        matcher = CriteriaMatcher(master)

        # 1. "ph" -> "do_pH" across match_id, match_to_master_id, match_to_master_tcnl
        self.assertEqual(matcher.match_id("ph"), "do_pH")
        self.assertEqual(matcher.match_id("pH"), "do_pH")
        self.assertEqual(matcher.match_to_master_id("ph"), ("do_pH", "Độ pH / pH"))
        self.assertEqual(matcher.match_to_master_tcnl("ph"), "Độ pH / pH")

        # 2. Level-3 ("Cột", cap_do_phan_muc=3) excluded from matching
        self.assertIsNone(matcher.match_id("Cột"))
        self.assertEqual(matcher.match_to_master_id("Cột"), (None, None))
        self.assertIsNone(matcher.match_to_master_tcnl("Cột"))

        # 3. "Hàm lượng Kali" preserved (not collapsed into dinh_luong)
        self.assertNotEqual(matcher.match_id("Hàm lượng Kali"), "dinh_luong")
        self.assertNotEqual(matcher.match_to_master_id("Hàm lượng Kali")[0], "dinh_luong")
        self.assertEqual(matcher.match_to_master_tcnl("Hàm lượng Kali"), "Hàm lượng Kali")

        # 4. Whole-word guard: Phosphate doesn't match pH
        self.assertEqual(matcher.match_id("Phosphate"), "gioi_han_phosphate")

    def test_patch_doc_processor_call_ai_engine_intercepts_all_processing_submodules(self):
        dummy_upload = type("U", (), {"name": "doc.txt", "seek": lambda s, p: None, "read": lambda s: b"Assay: 99%"})()

        # 1. hsnl_extractor (via node_phase_1_scan_metadata)
        with patch("core.doc_processor.call_ai_engine", return_value='{"Danh_sach_TEN_cac_chi_tieu": ["Định lượng"]}') as m1:
            meta = hsnl_extractor.node_phase_1_scan_metadata([dummy_upload], "Google API", "gemini-3.8-flash", ["k"], [])
        self.assertEqual(m1.call_count, 1)
        self.assertEqual(meta["Danh_sach_TEN_cac_chi_tieu"], ["Định lượng"])

        # 2. tcnl_scanner
        with patch(
            "core.doc_processor.call_ai_engine",
            return_value='[{"ten_chi_tieu": "Tính chất", "gioi_han": "Bột trắng"}, {"ten_chi_tieu": "Định lượng", "gioi_han": "99,0% - 101,0%"}, {"ten_chi_tieu": "Độ pH", "gioi_han": "5,0 - 7,0"}]',
        ) as m2:
            scanned = tcnl_scanner.tcnl_scan_criteria_and_limits(
                None, "COA", "Google API", "gemini-3.8-flash", ["k"], [],
                files_data=[{"file_name": "a.txt", "mime_type": "text/plain", "data": "QQ=="}],
                enable_second_pass_audit=False,
            )
        self.assertEqual(m2.call_count, 1)
        self.assertEqual(len(scanned), 3)

        # 3. tcnl_reconciler
        with patch(
            "core.doc_processor.call_ai_engine",
            return_value='[{"ten_chi_tieu": "Độ pH", "gia_tri_theo_nguon": {"COA": "5.5"}, "danh_gia": "🟣 Chỉ có COA", "khuyen_nghi": "Giữ", "gioi_han_chot": "5.5", "status_code": "coa_only"}]',
        ) as m3:
            rec = tcnl_reconciler.tcnl_ai_semantic_reconciliation(
                {"COA": [{"ten_chi_tieu": "Độ pH", "gioi_han": "5.5"}]},
                "Google API", "gemini-3.8-flash", ["k"], [],
            )
        self.assertEqual(m3.call_count, 1)
        self.assertEqual(len(rec), 1)


if __name__ == "__main__":
    unittest.main()

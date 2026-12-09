# -*- coding: utf-8 -*-
"""
Offline Schema & Integrity Tests for all 6 Knowledge JSONs + model_config.json (Milestone 1.5).
Read-only: never modifies any JSON or template file in the repository.
"""

import json
import os
import re
import unittest

from docxtpl import DocxTemplate

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

KNOWLEDGE_JSONS = [
    "criteria_master.json",
    "method_library.json",
    "personal_style.json",
    "sop_reference_library.json",
    "style_examples_library.json",
    "reagent_library.json",
]
ALL_VALIDATED_JSONS = KNOWLEDGE_JSONS + ["model_config.json"]


def _load_no_duplicate_keys(path: str):
    def _reject_dups(pairs):
        seen = {}
        for k, v in pairs:
            if k in seen:
                raise AssertionError(f"Duplicate JSON key '{k}' in {os.path.basename(path)}")
            seen[k] = v
        return seen

    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    return raw, json.loads(raw, object_pairs_hook=_reject_dups)


def _iter_strings(obj, prefix=""):
    if isinstance(obj, str):
        yield prefix, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield prefix + f".{k}" if prefix else str(k), str(k)
            yield from _iter_strings(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            yield from _iter_strings(item, f"{prefix}[{idx}]")


class TestJsonSchemas(unittest.TestCase):
    def test_all_json_files_valid_no_duplicate_keys_and_zero_cr(self):
        for rel in ALL_VALIDATED_JSONS:
            path = os.path.join(ROOT_DIR, rel)
            self.assertTrue(os.path.isfile(path), f"Missing JSON file: {rel}")
            raw, data = _load_no_duplicate_keys(path)
            self.assertIsInstance(data, dict, f"{rel} root must be a JSON object")
            self.assertNotIn("\r", raw.replace("\r\n", "\n"), f"Unexpected CR control char in {rel}")
            for loc, s in _iter_strings(data):
                self.assertNotIn("\r", s, f"Literal '\\r' found in {rel} at {loc}: {s!r}")

    def test_criteria_master_cross_refs_template_vars_and_metadata(self):
        _, criteria_master = _load_no_duplicate_keys(os.path.join(ROOT_DIR, "criteria_master.json"))
        _, method_library = _load_no_duplicate_keys(os.path.join(ROOT_DIR, "method_library.json"))
        tpl = DocxTemplate(os.path.join(ROOT_DIR, "Template_Form_KNNL.docx"))
        undeclared_vars = tpl.get_undeclared_template_variables()

        self.assertIn("dinh_luong", criteria_master)
        self.assertIn("dien_di_mao_quan", method_library)

        for cid, entry in criteria_master.items():
            self.assertIsInstance(entry, dict, f"{cid} must be dict")
            # cap_do_phan_muc & loai_khai_bao populated
            self.assertIn("cap_do_phan_muc", entry, f"{cid} missing cap_do_phan_muc")
            self.assertIsInstance(entry["cap_do_phan_muc"], int, f"{cid}.cap_do_phan_muc must be int")
            self.assertIn(entry["cap_do_phan_muc"], (1, 2, 3, 4), f"{cid}.cap_do_phan_muc out of range 1..4")
            self.assertIsInstance(entry.get("loai_khai_bao"), str, f"{cid}.loai_khai_bao must be str")
            self.assertTrue(entry["loai_khai_bao"].strip(), f"{cid}.loai_khai_bao must be non-empty")

            # phuong_phap_ap_dung valid cross-refs and 0 duplicates (empty {} allowed when no methods)
            methods = entry.get("phuong_phap_ap_dung", [])
            self.assertIsInstance(methods, (list, dict), f"{cid}.phuong_phap_ap_dung must be list or dict")
            if isinstance(methods, dict):
                self.assertEqual(methods, {}, f"{cid}.phuong_phap_ap_dung non-empty dict unexpected: {methods}")
            else:
                self.assertEqual(len(methods), len(set(methods)), f"Duplicate method IDs in {cid}: {methods}")
                for mid in methods:
                    self.assertIn(mid, method_library, f"{cid} references unknown method '{mid}'")

            # bang_di_kem either "" or present in Template_Form_KNNL.docx undeclared vars
            bang = entry.get("bang_di_kem", "")
            self.assertIsInstance(bang, str, f"{cid}.bang_di_kem must be str")
            if bang:
                self.assertIn(bang, undeclared_vars, f"{cid}.bang_di_kem '{bang}' not in Template_Form_KNNL.docx")

            # No "None": "None" few-shot junk
            for ex in entry.get("vi_du_mau", []):
                if isinstance(ex, dict):
                    self.assertFalse(
                        ex.get("van_ban_goc") == "None" and ex.get("ket_qua_mong_muon") == "None",
                        f"Junk 'None' example found in {cid}",
                    )

    def test_method_library_integrity_and_nung4_schema(self):
        _, method_library = _load_no_duplicate_keys(os.path.join(ROOT_DIR, "method_library.json"))
        self.assertIn("nung_4", method_library)
        nhiet_do = method_library["nung_4"].get("cau_truc_dau_ra", {}).get("nhiet_do_nung")
        self.assertIsInstance(nhiet_do, str, "nung_4.cau_truc_dau_ra.nhiet_do_nung must be str")

        for mid, info in method_library.items():
            cau_truc = info.get("cau_truc_dau_ra", {})
            self.assertIsInstance(cau_truc, dict, f"{mid}.cau_truc_dau_ra must be dict")
            for k, v in cau_truc.items():
                self.assertFalse(k == "None" and v == "None", f"Junk 'None':'None' in {mid}.cau_truc_dau_ra")

    def test_sop_reference_library_ascii_keys_and_distinct_displays(self):
        _, sop_lib = _load_no_duplicate_keys(os.path.join(ROOT_DIR, "sop_reference_library.json"))
        for key, info in sop_lib.items():
            self.assertTrue(key.isascii(), f"Non-ASCII key in sop_reference_library.json: {key!r}")
            self.assertIsInstance(info, dict)

        self.assertIn("gioi_han_kim_loai_nang_BP_A", sop_lib)
        if "gioi_han_vi_sinh_truc_tiep" in sop_lib and "gioi_han_vi_sinh_mang_loc" in sop_lib:
            self.assertNotEqual(
                sop_lib["gioi_han_vi_sinh_truc_tiep"].get("ten_hien_thi"),
                sop_lib["gioi_han_vi_sinh_mang_loc"].get("ten_hien_thi"),
            )

    def test_reagent_library_preserved_at_least_568_items(self):
        _, reagent_lib = _load_no_duplicate_keys(os.path.join(ROOT_DIR, "reagent_library.json"))
        self.assertGreaterEqual(
            len(reagent_lib),
            568,
            f"reagent_library.json must preserve >= 568 items, found {len(reagent_lib)}",
        )

    def test_model_config_schema(self):
        _, model_cfg = _load_no_duplicate_keys(os.path.join(ROOT_DIR, "model_config.json"))
        self.assertIn("Google API", model_cfg)
        self.assertIn("OpenAI", model_cfg)
        for prov in ("Google API", "OpenAI"):
            self.assertIsInstance(model_cfg[prov], list)
            self.assertTrue(model_cfg[prov], f"{prov} model list must not be empty")
            for m in model_cfg[prov]:
                self.assertIsInstance(m, str)
                self.assertTrue(m.strip())


if __name__ == "__main__":
    unittest.main()

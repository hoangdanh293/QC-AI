# -*- coding: utf-8 -*-
"""
Offline Tests for core.doc_processor.safe_json_loads() and core.storage (Milestone 1.1).
100% isolated in TemporaryDirectory(); never touches workstation JSON files.
"""

import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from core import storage
from core.doc_processor import safe_json_loads


class TestSafeJsonLoads(unittest.TestCase):
    def test_empty_inputs_and_expected_type(self):
        self.assertEqual(safe_json_loads(None), {})
        self.assertEqual(safe_json_loads("   "), {})
        self.assertEqual(safe_json_loads("", expected_type="list"), [])
        self.assertEqual(safe_json_loads("   ", expected_type="array"), [])
        self.assertEqual(safe_json_loads("", expected_type="dict"), {})

    def test_markdown_fences_and_repair_trailing_and_missing_commas(self):
        raw = '```JSON\n[{"ten": "Assay", "gioi_han": "98.0-102.0%"}\n{"ten": "Water", "gioi_han": "<= 1.0%",}]\n```'
        res = safe_json_loads(raw, expected_type="list")
        self.assertIsInstance(res, list)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["ten"], "Assay")
        self.assertEqual(res[1]["ten"], "Water")

    def test_preserves_true_and_null_literals_inside_sop_strings(self):
        raw = (
            '{"chot": "Ghi true khi đạt, không ghi null trong SOP; '
            'true value = 100%, null check passed."}'
        )
        res = safe_json_loads(raw, expected_type="dict")
        self.assertIsInstance(res, dict)
        self.assertIn("true", res["chot"])
        self.assertIn("null", res["chot"])
        self.assertNotIn("True", res["chot"])
        self.assertNotIn("None", res["chot"])

    def test_strict_type_rejects_mismatched_root_container(self):
        wrapped_list_in_dict = '{"items": [{"a": 1}]}'
        self.assertIsNone(safe_json_loads(wrapped_list_in_dict, expected_type="list", strict_type=True))
        self.assertIsInstance(safe_json_loads(wrapped_list_in_dict, expected_type="list", strict_type=False), dict)

        wrapped_dict_in_list = '[{"a": 1}]'
        self.assertIsNone(safe_json_loads(wrapped_dict_in_list, expected_type="dict", strict_type=True))

    def test_truncated_nested_dict_returns_none(self):
        self.assertIsNone(safe_json_loads('{"a": {"b": 1'))

    def test_python_single_quote_literal_fallback(self):
        raw = "{'ten': 'Độ pH', 'gioi_han': '5,0 - 7,0'}"
        res = safe_json_loads(raw, expected_type="dict")
        self.assertEqual(res, {"ten": "Độ pH", "gioi_han": "5,0 - 7,0"})


class TestCoreStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolve_repo_path(self):
        rel = storage.resolve_repo_path("criteria_master.json", base_dir=self.root)
        self.assertEqual(rel, os.path.abspath(os.path.join(self.root, "criteria_master.json")))
        abs_p = os.path.abspath(os.path.join(self.root, "sub", "a.json"))
        self.assertEqual(storage.resolve_repo_path(abs_p, base_dir=self.root), abs_p)

    def test_atomic_write_json_pre_serialization_failure_preserves_target_and_bak(self):
        target = os.path.join(self.root, "data.json")
        storage.atomic_write_json(target, {"v": 1}, backup=True)
        storage.atomic_write_json(target, {"v": 2}, backup=True)
        self.assertTrue(os.path.isfile(f"{target}.bak"))
        with open(f"{target}.bak", "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"v": 1})

        # Non-serializable payload must fail BEFORE touching target or .bak
        with self.assertRaises(TypeError):
            storage.atomic_write_json(target, {"bad": {1, 2, 3}}, backup=True)

        with open(target, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"v": 2})
        with open(f"{target}.bak", "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"v": 1})

    def test_atomic_write_json_cleans_temp_file_on_replace_failure(self):
        target = os.path.join(self.root, "fail_replace.json")
        with patch("core.storage.os.replace", side_effect=OSError("disk locked")):
            with self.assertRaises(OSError):
                storage.atomic_write_json(target, {"x": 1}, backup=False)

        leftover = [n for n in os.listdir(self.root) if n.startswith(".fail_replace.json.tmp_")]
        self.assertEqual(leftover, [])
        self.assertFalse(os.path.exists(target))

    def test_safe_read_json_corrupt_never_overwrites_and_dedups_backup(self):
        target = os.path.join(self.root, "lib.json")
        corrupt_raw = "{broken json content!!!"
        with open(target, "w", encoding="utf-8") as f:
            f.write(corrupt_raw)

        data1, meta1 = storage.safe_read_json(target, default_factory=dict, expected_type=dict)
        self.assertEqual(data1, {})
        self.assertFalse(meta1["ok"])
        self.assertEqual(meta1["status"], "corrupt")
        self.assertIsNotNone(meta1["backup_path"])
        self.assertTrue(os.path.isfile(meta1["backup_path"]))

        # File on disk MUST remain untouched
        with open(target, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_raw)

        # Second read with identical corrupt bytes reuses existing backup (no duplicate .corrupt.*.bak)
        data2, meta2 = storage.safe_read_json(target, default_factory=dict, expected_type=dict)
        self.assertEqual(data2, {})
        self.assertEqual(meta2["backup_path"], meta1["backup_path"])
        baks = [n for n in os.listdir(self.root) if n.startswith("lib.json.corrupt.") and n.endswith(".bak")]
        self.assertEqual(len(baks), 1)

    def test_safe_read_json_expected_type_mismatch_preserves_file_and_creates_backup(self):
        target = os.path.join(self.root, "wrong_type.json")
        with open(target, "w", encoding="utf-8") as f:
            f.write("[1, 2, 3]")

        data, meta = storage.safe_read_json(target, default_factory=dict, expected_type=dict)
        self.assertEqual(data, {})
        self.assertFalse(meta["ok"])
        self.assertEqual(meta["status"], "corrupt")
        self.assertIsNotNone(meta["backup_path"])
        with open(target, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "[1, 2, 3]")

    def test_safe_read_json_create_if_missing_and_read_json_or_default(self):
        target = os.path.join(self.root, "missing_created.json")
        data, meta = storage.safe_read_json(
            target,
            default_factory=lambda: {"items": []},
            create_if_missing=True,
            expected_type=dict,
        )
        self.assertEqual(data, {"items": []})
        self.assertTrue(meta["ok"])
        self.assertEqual(meta["status"], "missing")
        self.assertTrue(os.path.isfile(target))

        missing_ro = os.path.join(self.root, "missing_ro.json")
        self.assertEqual(storage.read_json_or_default(missing_ro, default_factory=list), [])
        self.assertFalse(os.path.exists(missing_ro))

    def test_multithread_rlock_concurrent_write_and_read_safety(self):
        target = os.path.join(self.root, "concurrent.json")
        storage.atomic_write_json(target, {"thread": -1, "seq": 0}, backup=False)

        lock1 = storage.get_path_lock(target)
        lock2 = storage.get_path_lock(os.path.join(self.root, ".", "concurrent.json"))
        self.assertIs(lock1, lock2)
        with lock1:
            with lock1:
                pass  # Reentrant RLock check

        errors = []

        def writer(tid: int):
            try:
                for i in range(15):
                    storage.atomic_write_json(target, {"thread": tid, "seq": i}, backup=True)
            except Exception as exc:
                errors.append(exc)

        def reader():
            try:
                for _ in range(25):
                    data, meta = storage.safe_read_json(target, default_factory=dict, expected_type=dict)
                    if not meta["ok"] or "thread" not in data:
                        errors.append(AssertionError(f"Corrupt concurrent read: data={data}, meta={meta}"))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(t,)) for t in range(4)]
        threads.extend(threading.Thread(target=reader) for _ in range(3))
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        self.assertEqual(errors, [], f"Concurrent storage errors: {errors}")


if __name__ == "__main__":
    unittest.main()

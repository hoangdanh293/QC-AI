# -*- coding: utf-8 -*-
"""
Offline Regression & Acceptance Suite for Phase 0 Hotfixes (Items 0.1 - 0.11).

Rules:
- 100% offline: zero network calls, zero real LLM/Drive API calls.
- Non-destructive: never modifies workstation api_key.json or reagent_library.json.
- Import-safe: does NOT wrap sys.stdout or call os.chdir at import time.
"""

import ast
import glob
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
import zipfile
from unittest.mock import MagicMock, patch

import pandas as pd

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


class _AttrSessionState(dict):
    """Minimal Streamlit session_state stand-in supporting both attr and item access."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name, value):
        self[name] = value

    def __delattr__(self, name):
        try:
            del self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


# =====================================================================
# 0.1 (OPS-001, OPS-020): Git Index Hygiene, .gitignore & Junk Removal
# =====================================================================
class Test01GitHygieneAndJunkCleanup(unittest.TestCase):
    FORBIDDEN_TRACKED_RE = re.compile(
        r"client_secret|drive_token|drive_config|api_key\.json|"
        r"\.dat$|\.log$|cache_print|auth_manager|\.pyc$|\.lnk$|~\$|scratch|desktop\.ini"
    )

    def test_git_ls_files_has_zero_secrets_or_junk(self):
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        tracked = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        offending = [p for p in tracked if self.FORBIDDEN_TRACKED_RE.search(p)]
        self.assertEqual(offending, [], f"Forbidden files still tracked in Git: {offending}")

    def test_gitignore_ignores_secret_and_draft_paths(self):
        for rel_path in (
            "drive/client_secret_x.json",
            "api_key.json",
            "implementation_plan.md",
            "model_routing_config.json",
            "token_usage.json",
        ):
            proc = subprocess.run(
                ["git", "check-ignore", "-v", rel_path],
                cwd=ROOT_DIR,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"Expected .gitignore to ignore {rel_path}, stdout={proc.stdout!r}, stderr={proc.stderr!r}",
            )

    def test_deleted_oauth_and_junk_files_absent_while_api_key_preserved(self):
        # Transient junk artifacts must remain absent from disk.
        # Local Per-Device OAuth files (client_secret_*.json, drive/client_secret_*.json, drive_token.json)
        # are permitted on workstation disk per 0.13 as long as git ls-files tracks 0 of them.
        junk_paths = [
            os.path.join("core", "__pycache__", "auth_manager.cpython-314.pyc"),
            "~$mplate_Form_KNNL.docx",
            "cache_print - Shortcut.lnk",
        ]
        for rel in junk_paths:
            self.assertFalse(
                os.path.exists(os.path.join(ROOT_DIR, rel)),
                f"Deleted junk file still exists on disk: {rel}",
            )

        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        tracked = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        oauth_tracked = [
            p for p in tracked
            if re.search(r"client_secret|drive_token", p, re.IGNORECASE)
        ]
        self.assertEqual(
            oauth_tracked,
            [],
            f"Per-Device OAuth files must never be tracked by Git: {oauth_tracked}",
        )

        self.assertTrue(
            os.path.exists(os.path.join(ROOT_DIR, "api_key.json")),
            "Workstation api_key.json must remain preserved on local disk",
        )


# =====================================================================
# 0.2 (OPS-003): Bind Streamlit Exclusively to 127.0.0.1 by Default
# =====================================================================
class Test02RunAppBindAddress(unittest.TestCase):
    def test_build_streamlit_cmd_defaults_to_loopback(self):
        import run_app

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QC_AI_BIND_ADDRESS", None)
            cmd = run_app.build_streamlit_cmd("main.py", 2903)

        self.assertIn("--server.port", cmd)
        self.assertEqual(cmd[cmd.index("--server.port") + 1], "2903")
        self.assertIn("--server.address", cmd)
        self.assertEqual(cmd[cmd.index("--server.address") + 1], "127.0.0.1")

    def test_build_streamlit_cmd_honors_env_override(self):
        import run_app

        with patch.dict(os.environ, {"QC_AI_BIND_ADDRESS": "0.0.0.0"}):
            cmd = run_app.build_streamlit_cmd("main.py", 2903)
        self.assertEqual(cmd[cmd.index("--server.address") + 1], "0.0.0.0")

        with patch.dict(os.environ, {"QC_AI_BIND_ADDRESS": "   "}):
            cmd_blank = run_app.build_streamlit_cmd("main.py", 2903)
        self.assertEqual(cmd_blank[cmd_blank.index("--server.address") + 1], "127.0.0.1")


# =====================================================================
# 0.3 (OPS-004, OPS-009): Drive Safe Trash & Absolute Key Manager Paths
# =====================================================================
class Test03DriveTrashAndKeyManagerPaths(unittest.TestCase):
    def test_drive_delete_file_trashes_by_default_and_deletes_only_when_permanent(self):
        from core import drive_manager

        mock_service = MagicMock()
        mock_update_req = MagicMock()
        mock_update_req.execute.return_value = {"id": "id1", "trashed": True}
        mock_service.files.return_value.update.return_value = mock_update_req

        mock_delete_req = MagicMock()
        mock_delete_req.execute.return_value = None
        mock_service.files.return_value.delete.return_value = mock_delete_req

        res_trash = drive_manager.delete_file(mock_service, "id1", permanent=False)
        self.assertEqual(res_trash, {"id": "id1", "trashed": True})
        mock_service.files.return_value.update.assert_called_once_with(
            fileId="id1", body={"trashed": True}
        )
        mock_service.files.return_value.delete.assert_not_called()

        mock_service.reset_mock()
        drive_manager.delete_file(mock_service, "id1", permanent=True)
        mock_service.files.return_value.delete.assert_called_once_with(fileId="id1")
        mock_service.files.return_value.update.assert_not_called()

    def test_key_manager_paths_anchored_when_cwd_changes(self):
        from core import key_manager

        orig_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                os.chdir(tmpdir)
                self.assertTrue(os.path.isabs(key_manager.API_KEY_FILE))
                self.assertTrue(os.path.isabs(key_manager.MODEL_CONFIG_FILE))
                self.assertEqual(
                    os.path.normcase(key_manager.API_KEY_FILE),
                    os.path.normcase(os.path.join(ROOT_DIR, "api_key.json")),
                )
                self.assertEqual(
                    os.path.normcase(key_manager.MODEL_CONFIG_FILE),
                    os.path.normcase(os.path.join(ROOT_DIR, "model_config.json")),
                )
            finally:
                os.chdir(orig_cwd)


# =====================================================================
# 0.4 (CORE-001): DT_XOA Preserves Active Next Identification Rows
# =====================================================================
class Test04WordExporterDtXoa(unittest.TestCase):
    def test_dt_xoa_preserves_active_dinh_tinh_b_and_d_with_checkboxes(self):
        from core.word_exporter import node_4_generate_word

        tpl_path = os.path.join(ROOT_DIR, "Template_Form_KNNL.docx")
        with open(tpl_path, "rb") as fp:
            tpl_bytes = fp.read()

        json_data = {
            "dinh_tinh_a": "DT_XOA",
            "dinh_tinh_b": "Định tính B (Phổ IR)",
            "dinh_tinh_c": "DT_XOA",
            "dinh_tinh_d": "Định tính D (TLC)",
            "dinh_tinh_e": "DT_XOA",
            "dinh_tinh_f": "DT_XOA",
        }
        out_io = node_4_generate_word(json_data, io.BytesIO(tpl_bytes), admin_data={}, bilingual=False)
        out_io.seek(0)
        with zipfile.ZipFile(out_io, "r") as zf:
            xml_text = zf.read("word/document.xml").decode("utf-8", errors="ignore")

        plain_text = re.sub(r"<[^>]+>", "", xml_text)
        self.assertIn("Định tính B (Phổ IR)", plain_text)
        self.assertIn("Định tính D (TLC)", plain_text)
        self.assertNotIn("DT_XOA", plain_text)
        self.assertGreaterEqual(plain_text.count("Đúng"), 2)
        self.assertGreaterEqual(plain_text.count("Không đúng"), 2)


# =====================================================================
# 0.5 (CORE-002): Harden safe_json_loads Against Garbage & Literal Mutating
# =====================================================================
class Test05SafeJsonLoads(unittest.TestCase):
    def test_truncated_nested_dict_returns_none_never_colon_brace(self):
        from core.doc_processor import safe_json_loads

        truncated = '{"dinh_luong": {"ten": "Định lượng", "sop_text": "abc'
        res = safe_json_loads(truncated, expected_type="dict")
        self.assertIsNone(res)

    def test_string_literal_true_and_null_preserved_verbatim(self):
        from core.doc_processor import safe_json_loads

        payload = '{"sop": "Verify value is true and not null",}'
        res = safe_json_loads(payload, expected_type="dict")
        self.assertIsInstance(res, dict)
        self.assertEqual(res["sop"], "Verify value is true and not null")

        py_style = "{'sop': 'Verify value is true and not null', 'flag': true, 'empty': null,}"
        res_py = safe_json_loads(py_style, expected_type="dict")
        self.assertIsInstance(res_py, dict)
        self.assertEqual(res_py["sop"], "Verify value is true and not null")
        self.assertIs(res_py["flag"], True)
        self.assertIsNone(res_py["empty"])

    def test_malformed_array_missing_and_trailing_commas(self):
        from core.doc_processor import safe_json_loads

        malformed = '[\n  {"ten": "Chi tieu 1"}\n  {"ten": "Chi tieu 2",},\n]'
        res = safe_json_loads(malformed, expected_type="list")
        self.assertIsInstance(res, list)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["ten"], "Chi tieu 1")
        self.assertEqual(res[1]["ten"], "Chi tieu 2")

    def test_dual_shape_vs_strict_type(self):
        from core.doc_processor import safe_json_loads

        list_json = '[{"ten": "Assay", "sop": "HPLC"}]'
        res_flex = safe_json_loads(list_json, expected_type="dict", strict_type=False)
        self.assertEqual(res_flex, [{"ten": "Assay", "sop": "HPLC"}])

        res_strict = safe_json_loads(list_json, expected_type="dict", strict_type=True)
        self.assertIsNone(res_strict)

        dict_json = '{"a": 1}'
        self.assertIsNone(safe_json_loads(dict_json, expected_type="list", strict_type=True))

    def test_empty_input_defaults(self):
        from core.doc_processor import safe_json_loads

        self.assertEqual(safe_json_loads("", expected_type="dict"), {})
        self.assertEqual(safe_json_loads("   ", expected_type="list"), [])


# =====================================================================
# 0.6 (CORE-003): Non-Destructive load_reagent_lib & Atomic Save
# =====================================================================
class Test06ReagentLibrarySafety(unittest.TestCase):
    def test_corrupt_reagent_file_not_overwritten_and_backed_up(self):
        from ui_modules import ui_reagent

        with tempfile.TemporaryDirectory() as tmpdir:
            corrupt_path = os.path.join(tmpdir, "reagent_library.json")
            corrupt_payload = "{broken json"
            with open(corrupt_path, "w", encoding="utf-8") as fp:
                fp.write(corrupt_payload)

            with patch.object(ui_reagent, "REAGENT_FILE", corrupt_path):
                loaded = ui_reagent.load_reagent_lib()

            self.assertEqual(loaded, {})
            with open(corrupt_path, "r", encoding="utf-8") as fp:
                self.assertEqual(fp.read(), corrupt_payload)

            baks = [
                fn
                for fn in os.listdir(tmpdir)
                if fn.startswith("reagent_library.json.corrupt.") and fn.endswith(".bak")
            ]
            self.assertEqual(len(baks), 1)
            with open(os.path.join(tmpdir, baks[0]), "r", encoding="utf-8") as fp:
                self.assertEqual(fp.read(), corrupt_payload)

    def test_save_reagent_lib_atomic_via_os_replace(self):
        from ui_modules import ui_reagent

        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = os.path.join(tmpdir, "reagent_library.json")
            sample = {"r1": {"ten_tieng_anh": "Water", "ten_tieng_viet": "Nước", "loai": "Thuốc thử", "duoc_dien": "BP", "cach_pha": "H2O", "nguon_goc": "BP"}}
            replace_calls = []
            real_replace = os.replace

            def spy_replace(src, dst):
                replace_calls.append((src, dst))
                return real_replace(src, dst)

            with patch.object(ui_reagent, "REAGENT_FILE", target_path), patch("ui_modules.ui_reagent.os.replace", side_effect=spy_replace):
                ui_reagent.save_reagent_lib(sample)
                loaded = ui_reagent.load_reagent_lib()

            self.assertEqual(len(replace_calls), 1)
            self.assertEqual(os.path.abspath(replace_calls[0][1]), os.path.abspath(target_path))
            tmp_base = os.path.basename(replace_calls[0][0])
            self.assertTrue(
                tmp_base.startswith(".reagent_library.json.tmp_") or tmp_base.startswith(".reagent_tmp_"),
                f"Unexpected atomic temp filename: {tmp_base}",
            )
            self.assertIn("r1", loaded)
            leftover_tmp = [
                f for f in os.listdir(tmpdir)
                if f.startswith(".reagent_library.json.tmp_") or f.startswith(".reagent_tmp_")
            ]
            self.assertEqual(leftover_tmp, [])


# =====================================================================
# 0.7 (UI-001, UI-002): ✅ Chốt Alignment, _row_id & Editor Delta Sync
# =====================================================================
class Test07CardViewAndEditorSync(unittest.TestCase):
    def test_ui_tcnl_uses_chot_and_zero_chon_checkbox_column(self):
        tcnl_path = os.path.join(ROOT_DIR, "ui_modules", "ui_tcnl.py")
        with open(tcnl_path, "r", encoding="utf-8") as fp:
            src = fp.read()
        self.assertIn("✅ Chốt", src)
        self.assertNotIn("✅ Chọn", src)
        self.assertNotIn('if "edited_df" in locals()', src)

        ho_so_path = os.path.join(ROOT_DIR, "ui_modules", "ui_ho_so.py")
        with open(ho_so_path, "r", encoding="utf-8") as fp:
            ho_so_src = fp.read()
        self.assertNotIn('if "edited_df" in locals()', ho_so_src)

    def test_tcnl_row_ids_callbacks_delete_and_single_apply_delta(self):
        from ui_modules import ui_tcnl

        df_raw = pd.DataFrame(
            [
                {
                    "STT": 1,
                    "Tên Chỉ Tiêu": "Tính chất",
                    "Dược điển": "Bột trắng (DĐ)",
                    "COA": "Bột trắng (COA)",
                    "Đánh giá & Khuyến nghị": "🟢 Tương đương",
                    "✅ Chốt": True,
                    "Giới hạn chốt": "Bột trắng (DĐ)",
                    "_recommendation": "rec1",
                    "_tightest_limit": "Bột trắng (COA)",
                    "_status_code": "equivalent",
                },
                {
                    "_row_id": "",
                    "STT": 2,
                    "Tên Chỉ Tiêu": "Định lượng",
                    "Dược điển": "98.0-102.0%",
                    "COA": "99.0-101.0%",
                    "Đánh giá & Khuyến nghị": "🟡 COA nghiêm ngặt hơn",
                    "✅ Chốt": True,
                    "Giới hạn chốt": "98.0-102.0%",
                    "_recommendation": "rec2",
                    "_tightest_limit": "99.0-101.0%",
                    "_status_code": "coa_stricter",
                },
            ]
        )
        df = ui_tcnl._ensure_row_ids(df_raw)
        self.assertIn("_row_id", df.columns)
        r0 = df.at[0, "_row_id"]
        r1 = df.at[1, "_row_id"]
        self.assertTrue(r0 and r1 and r0 != r1)

        fake_state = _AttrSessionState(
            {
                "tcnl_comparison_df": df,
                "tcnl_source_labels": ["Dược điển", "COA"],
                "_tcnl_editor_ver": 0,
                f"txt_crit_final_{r0}": "Bột trắng (DĐ)",
                f"chk_crit_card_{r0}": True,
                f"txt_crit_final_{r1}": "98.0-102.0%",
                f"chk_crit_card_{r1}": True,
            }
        )

        with patch.object(ui_tcnl.st, "session_state", fake_state):
            # 1. Card on_change updates DataFrame immediately
            fake_state[f"txt_crit_final_{r1}"] = "Custom edit R1"
            fake_state[f"chk_crit_card_{r1}"] = False
            ui_tcnl._on_tcnl_card_txt_change(r1)
            ui_tcnl._on_tcnl_card_chk_change(r1)
            self.assertEqual(fake_state.tcnl_comparison_df.at[1, "Giới hạn chốt"], "Custom edit R1")
            self.assertEqual(bool(fake_state.tcnl_comparison_df.at[1, "✅ Chốt"]), False)

            # 2. Quick-apply updates BOTH DataFrame and widget key
            ui_tcnl._on_tcnl_apply_single_limit(r1, "99.0-101.0%")
            self.assertEqual(fake_state.tcnl_comparison_df.at[1, "Giới hạn chốt"], "99.0-101.0%")
            self.assertEqual(fake_state[f"txt_crit_final_{r1}"], "99.0-101.0%")

            # 3. Bulk quick-apply updates all rows + widget keys
            ui_tcnl._on_tcnl_apply_bulk_mode("dd")
            self.assertEqual(fake_state.tcnl_comparison_df.at[1, "Giới hạn chốt"], "98.0-102.0%")
            self.assertEqual(fake_state[f"txt_crit_final_{r1}"], "98.0-102.0%")

            # Edit R1 again before deleting row 0
            fake_state[f"txt_crit_final_{r1}"] = "Preserved R1 edit"
            ui_tcnl._on_tcnl_card_txt_change(r1)

            # 4. Deleting row 0 preserves remaining row R1's edits & _* columns
            ui_tcnl._on_tcnl_delete_card(r0)
            df_after_del = fake_state.tcnl_comparison_df
            self.assertEqual(len(df_after_del), 1)
            self.assertEqual(df_after_del.at[0, "_row_id"], r1)
            self.assertEqual(df_after_del.at[0, "STT"], 1)
            self.assertEqual(df_after_del.at[0, "Giới hạn chốt"], "Preserved R1 edit")
            self.assertEqual(fake_state[f"txt_crit_final_{r1}"], "Preserved R1 edit")
            self.assertNotIn(f"txt_crit_final_{r0}", fake_state)
            self.assertEqual(df_after_del.at[0, "_tightest_limit"], "99.0-101.0%")
            self.assertEqual(df_after_del.at[0, "_status_code"], "coa_stricter")

            # 5. Versioned data_editor delta consumption: never double-apply
            ver_before = fake_state["_tcnl_editor_ver"]
            fake_state[f"tcnl_comparison_editor_{ver_before}"] = {
                "edited_rows": {"0": {"Giới hạn chốt": "Grid edit"}},
                "deleted_rows": [],
                "added_rows": [{"Tên Chỉ Tiêu": "Độ tan", "Giới hạn chốt": "Tan tốt"}],
            }
            ui_tcnl.sync_comparison_editor_callback()
            self.assertEqual(len(fake_state.tcnl_comparison_df), 2)
            self.assertEqual(fake_state.tcnl_comparison_df.at[0, "Giới hạn chốt"], "Grid edit")
            self.assertEqual(fake_state[f"txt_crit_final_{r1}"], "Grid edit")
            self.assertEqual(fake_state["_tcnl_editor_ver"], ver_before + 1)
            self.assertNotIn(f"tcnl_comparison_editor_{ver_before}", fake_state)

            # Second sync call is a no-op (does not duplicate added_rows)
            ui_tcnl.sync_comparison_editor_callback()
            self.assertEqual(len(fake_state.tcnl_comparison_df), 2)

    def test_ho_so_callbacks_delete_and_single_apply_delta(self):
        from ui_modules import ui_ho_so

        r0 = str(uuid.uuid4())
        r1 = str(uuid.uuid4())
        df = pd.DataFrame(
            [
                {
                    "_row_id": r0,
                    "STT": 1,
                    "Tên Chỉ Tiêu": "Tính chất",
                    "Dược điển": "Bột trắng",
                    "COA": "Bột trắng",
                    "✅ Chọn": True,
                    "Giới hạn chốt": "Bột trắng",
                    "_recommendation": "r0",
                    "_tightest_limit": "Bột trắng",
                    "_status_code": "equivalent",
                },
                {
                    "_row_id": r1,
                    "STT": 2,
                    "Tên Chỉ Tiêu": "Nước",
                    "Dược điển": "< 1.0%",
                    "COA": "< 0.5%",
                    "✅ Chọn": True,
                    "Giới hạn chốt": "< 1.0%",
                    "_recommendation": "r1",
                    "_tightest_limit": "< 0.5%",
                    "_status_code": "coa_stricter",
                },
            ]
        )
        fake_state = _AttrSessionState(
            {
                "ho_so_scan_df": df,
                "ho_so_source_labels": ["Dược điển", "COA"],
                "_ho_so_editor_ver": 0,
                f"txt_ho_so_final_{r0}": "Bột trắng",
                f"chk_ho_so_card_{r0}": True,
                f"txt_ho_so_final_{r1}": "< 1.0%",
                f"chk_ho_so_card_{r1}": True,
            }
        )
        with patch.object(ui_ho_so.st, "session_state", fake_state):
            ui_ho_so._on_ho_so_apply_single_limit(r1, "< 0.5%")
            self.assertEqual(fake_state.ho_so_scan_df.at[1, "Giới hạn chốt"], "< 0.5%")
            self.assertEqual(fake_state[f"txt_ho_so_final_{r1}"], "< 0.5%")

            ui_ho_so._on_ho_so_delete_card(r0)
            self.assertEqual(len(fake_state.ho_so_scan_df), 1)
            self.assertEqual(fake_state.ho_so_scan_df.at[0, "_row_id"], r1)
            self.assertEqual(fake_state.ho_so_scan_df.at[0, "Giới hạn chốt"], "< 0.5%")
            self.assertEqual(fake_state.ho_so_scan_df.at[0, "_status_code"], "coa_stricter")

            ver_before = fake_state["_ho_so_editor_ver"]
            fake_state[f"ho_so_comparison_editor_{ver_before}"] = {
                "edited_rows": {},
                "deleted_rows": [],
                "added_rows": [{"Tên Chỉ Tiêu": "Tro sulfat", "Giới hạn chốt": "<= 0.1%"}],
            }
            ui_ho_so.sync_ho_so_comparison_editor_callback()
            self.assertEqual(len(fake_state.ho_so_scan_df), 2)
            ui_ho_so.sync_ho_so_comparison_editor_callback()
            self.assertEqual(len(fake_state.ho_so_scan_df), 2)


# =====================================================================
# 0.8 (UI-003): HTML Escaping & HTTPS URL Scheme Validation
# =====================================================================
class Test08HtmlEscapingAndUrlValidation(unittest.TestCase):
    PAYLOADS = ["<LOD", "<NMT 0.1%", "<script>alert(1)</script>"]

    def _assert_escaped(self, html_str: str):
        self.assertIn("&lt;LOD", html_str)
        self.assertIn("&lt;NMT 0.1%", html_str)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_str)
        self.assertNotIn("<script>", html_str)

    def test_ui_tcnl_and_ui_ho_so_escape_dynamic_html(self):
        from ui_modules import ui_ho_so, ui_tcnl

        combined = " | ".join(self.PAYLOADS)
        for mod in (ui_tcnl, ui_ho_so):
            ph = MagicMock()
            mod.draw_progress(ph, 50, combined)
            markup_prog = ph.markdown.call_args[0][0]
            self._assert_escaped(markup_prog)

            ph_node = MagicMock()
            mod.draw_node(ph_node, "running", combined, combined)
            markup_node = ph_node.markdown.call_args[0][0]
            self._assert_escaped(markup_node)

        hl = ui_tcnl._highlight_keywords_in_text(combined, ["LOD"])
        self.assertIn("<mark", hl)
        self.assertIn("&lt;NMT 0.1%", hl)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", hl)
        self.assertNotIn("<script>", hl)

    def test_ui_reagent_escapes_badges_and_cards(self):
        from ui_modules import ui_reagent

        combined = " | ".join(self.PAYLOADS)
        self._assert_escaped(ui_reagent._loai_badge(combined))
        self._assert_escaped(ui_reagent._stat_card(combined, combined))

        # _dd_badges splits on '/' and ',', so test each delimiter-free payload + '/' split safety
        dd_html = ui_reagent._dd_badges("<LOD / <NMT 0.1% / <img src=x onerror=alert(1)>")
        self.assertIn("&lt;LOD", dd_html)
        self.assertIn("&lt;NMT 0.1%", dd_html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", dd_html)
        self.assertNotIn("<img", dd_html)
        dd_script = ui_reagent._dd_badges("<script>alert(1)</script>")
        self.assertNotIn("<script", dd_script)
        self.assertIn("&lt;script&gt;alert(1)&lt;", dd_script)

    def test_ui_quan_ly_ho_so_url_validation_and_highlight_escape(self):
        from ui_modules import ui_quan_ly_ho_so

        self.assertEqual(ui_quan_ly_ho_so._safe_https_url("javascript:alert(1)"), "")
        self.assertEqual(ui_quan_ly_ho_so._safe_https_url("http://drive.google.com/a"), "")
        self.assertEqual(ui_quan_ly_ho_so._safe_https_url("data:text/html,<script>"), "")
        self.assertEqual(ui_quan_ly_ho_so._safe_https_url(None), "")
        self.assertEqual(
            ui_quan_ly_ho_so._safe_https_url("  https://drive.google.com/file/d/123/view  "),
            "https://drive.google.com/file/d/123/view",
        )

        hl = ui_quan_ly_ho_so._highlight_escaped_match(
            "<LOD <NMT 0.1% <script>alert(1)</script>",
            "LOD",
        )
        self.assertIn("<mark", hl)
        self.assertIn("&lt;NMT 0.1%", hl)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", hl)
        self.assertNotIn("<script>", hl)

    def test_ui_tro_ly_and_all_five_modules_escape_dynamic_sources(self):
        tro_ly_path = os.path.join(ROOT_DIR, "ui_modules", "ui_tro_ly.py")
        with open(tro_ly_path, "r", encoding="utf-8") as fp:
            tro_ly_src = fp.read()
        self.assertIn('html.escape(str(msg["source"]), quote=True)', tro_ly_src)
        self.assertIn("html.escape(str(source_label), quote=True)", tro_ly_src)

        for mod_name in ("ui_tcnl.py", "ui_ho_so.py", "ui_quan_ly_ho_so.py", "ui_reagent.py", "ui_tro_ly.py"):
            path = os.path.join(ROOT_DIR, "ui_modules", mod_name)
            with open(path, "r", encoding="utf-8") as fp:
                src = fp.read()
            self.assertIn("html.escape(", src, f"{mod_name} missing html.escape")


# =====================================================================
# 0.9 (AI-001, AI-004): Live Model Roster, Aliases & Key Rotation
# =====================================================================
class Test09GoogleModelsAndKeyRotation(unittest.TestCase):
    APPROVED_GOOGLE_MODELS = {
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-pro-preview",
        "gemini-3.1-flash-lite",
        "gemma-4-31b-it",
        "gemma-4-26b-a4b-it",
    }
    APPROVED_DEEPSEEK_MODELS = {"deepseek-flash", "deepseek-v4-pro"}
    APPROVED_OPENAI_MODELS = {"gpt-4o", "gpt-4o-mini"}
    RETIRED_MODELS = {
        "gemini-1.5-pro",
        "gemini-1.5-flash",
        "gemini-2.0-flash",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-3.5-pro",
        "gemini-3.5-flash",
        "gemini-3.7-flash",
        "gemini-3.1-pro",
        "gpt-4-turbo",
        "gpt-3.5-turbo",
    }

    def setUp(self):
        from core import model_routing, token_tracker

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

    def test_model_roster_100_percent_approved_zero_retired(self):
        from core import ai_handler, key_manager

        with open(os.path.join(ROOT_DIR, "model_config.json"), "r", encoding="utf-8") as fp:
            mc = json.load(fp)

        self.assertEqual(set(mc["Google API"]), self.APPROVED_GOOGLE_MODELS)
        self.assertEqual(set(mc["DeepSeek"]), self.APPROVED_DEEPSEEK_MODELS)
        self.assertEqual(set(mc["OpenAI"]), self.APPROVED_OPENAI_MODELS)
        self.assertEqual(set(key_manager.DEFAULT_MODELS["Google API"]), self.APPROVED_GOOGLE_MODELS)
        self.assertEqual(set(key_manager.DEFAULT_MODELS["DeepSeek"]), self.APPROVED_DEEPSEEK_MODELS)
        self.assertEqual(set(key_manager.DEFAULT_MODELS["OpenAI"]), self.APPROVED_OPENAI_MODELS)
        self.assertTrue(set(ai_handler.GOOGLE_FALLBACK_MODELS).issubset(self.APPROVED_GOOGLE_MODELS))

        all_listed = (
            set(mc.get("Google API", []))
            | set(mc.get("DeepSeek", []))
            | set(mc.get("OpenAI", []))
            | set(key_manager.DEFAULT_MODELS.get("Google API", []))
            | set(key_manager.DEFAULT_MODELS.get("DeepSeek", []))
            | set(key_manager.DEFAULT_MODELS.get("OpenAI", []))
            | set(ai_handler.GOOGLE_FALLBACK_MODELS)
        )
        self.assertEqual(all_listed & self.RETIRED_MODELS, set())

    def test_alias_matching_in_get_active_keys(self):
        from core import key_manager

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_key_file = os.path.join(tmpdir, "api_key.json")
            seed = {
                "last_cleared_month": "2026-12",
                "keys": [
                    {
                        "id": "k_flash",
                        "provider": "Google API",
                        "model": "gemini-3.7-flash",
                        "key_string": "KEY_LEGACY_FLASH",
                        "is_active": True,
                    },
                    {
                        "id": "k_pro",
                        "provider": "Google API",
                        "model": "gemini-3.1-pro",
                        "key_string": "KEY_LEGACY_PRO",
                        "is_active": True,
                    },
                ],
            }
            with patch.object(key_manager, "API_KEY_FILE", tmp_key_file):
                key_manager.save_api_keys(seed)
                flash_keys = key_manager.get_active_keys("Google API", "gemini-3.8-flash")
                pro_keys = key_manager.get_active_keys("Google API", "gemini-3.1-pro-preview")
                neon_keys = key_manager.get_active_keys("Google API", "gemini-4-neon")

            self.assertEqual(flash_keys[0], "KEY_LEGACY_FLASH")
            self.assertIn("KEY_LEGACY_PRO", flash_keys)
            self.assertEqual(pro_keys[0], "KEY_LEGACY_PRO")
            self.assertIn("KEY_LEGACY_FLASH", pro_keys)
            self.assertEqual(set(neon_keys), {"KEY_LEGACY_FLASH", "KEY_LEGACY_PRO"})

    def test_call_ai_engine_and_stream_rotate_keys_on_429_and_402(self):
        from core import ai_handler, key_manager

        for status_err in (
            "429 RESOURCE_EXHAUSTED: Quota exceeded",
            "402 Payment Required / billing quota",
        ):
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp_key_file = os.path.join(tmpdir, "api_key.json")
                seed = {
                    "last_cleared_month": "2026-12",
                    "keys": [
                        {
                            "id": "k1",
                            "provider": "Google API",
                            "model": "gemini-3.8-flash",
                            "key_string": "KEY_1_BAD",
                            "is_active": True,
                        },
                        {
                            "id": "k2",
                            "provider": "Google API",
                            "model": "gemini-3.8-flash",
                            "key_string": "KEY_2_GOOD",
                            "is_active": True,
                        },
                    ],
                }
                with patch.object(key_manager, "API_KEY_FILE", tmp_key_file):
                    key_manager.save_api_keys(seed)

                    def fake_client_factory(api_key, http_options=None):
                        client = MagicMock()
                        if api_key == "KEY_1_BAD":
                            client.models.generate_content.side_effect = RuntimeError(status_err)
                            client.models.generate_content_stream.side_effect = RuntimeError(status_err)
                        else:
                            resp = MagicMock()
                            resp.text = "OK"
                            client.models.generate_content.return_value = resp
                            chunk = MagicMock()
                            chunk.text = "OK"
                            client.models.generate_content_stream.return_value = iter([chunk])
                        return client

                    with patch("core.ai_handler.genai.Client", side_effect=fake_client_factory), \
                         patch("core.ai_handler.random.shuffle", side_effect=lambda x: None):
                        out = ai_handler.call_ai_engine(
                            "sys", "usr", "Google API", "gemini-3.8-flash"
                        )
                        self.assertEqual(out, "OK")

                        streamed = "".join(
                            ai_handler.call_ai_engine_stream(
                                "sys", "usr", "Google API", "gemini-3.8-flash"
                            )
                        )
                        self.assertEqual(streamed, "OK")


# =====================================================================
# 0.10 (AI-002): Central Task-Tier Model Resolver & Zero UI Hardcodes
# =====================================================================
class Test10TaskTierModelResolver(unittest.TestCase):
    def _run_resolver_with_keys(self, keys_list):
        from core import key_manager, model_routing, token_tracker

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_key_file = os.path.join(tmpdir, "api_key.json")
            tmp_mc_file = os.path.join(tmpdir, "model_config.json")
            tmp_rt_file = os.path.join(tmpdir, "model_routing_config.json")
            tmp_tok_file = os.path.join(tmpdir, "token_usage.json")
            with open(tmp_mc_file, "w", encoding="utf-8") as fp:
                json.dump(key_manager.DEFAULT_MODELS, fp)

            with patch.object(key_manager, "API_KEY_FILE", tmp_key_file), \
                 patch.object(key_manager, "MODEL_CONFIG_FILE", tmp_mc_file), \
                 patch.object(model_routing, "ROUTING_CONFIG_FILE", tmp_rt_file), \
                 patch.object(token_tracker, "TOKEN_USAGE_FILE", tmp_tok_file):
                key_manager.save_api_keys({"last_cleared_month": "2026-12", "keys": keys_list})
                return {
                    "reasoning": key_manager.get_default_model_for_task("reasoning"),
                    "extraction": key_manager.get_default_model_for_task("extraction"),
                    "fast": key_manager.get_default_model_for_task("fast"),
                    "unknown": key_manager.get_default_model_for_task("nonexistent_tier"),
                }

    def test_resolver_with_legacy_google_keys(self):
        res = self._run_resolver_with_keys(
            [
                {"id": "1", "provider": "Google API", "model": "gemini-3.7-flash", "key_string": "G1", "is_active": True},
                {"id": "2", "provider": "Google API", "model": "gemini-3.1-pro", "key_string": "G2", "is_active": True},
            ]
        )
        self.assertEqual(res["reasoning"], ("Google API", "gemini-4-neon"))
        self.assertEqual(res["extraction"], ("Google API", "gemini-4-hydrogen"))
        self.assertEqual(res["fast"], ("Google API", "gemini-3.5-flash-lite"))
        self.assertEqual(res["unknown"], ("Google API", "gemini-4-hydrogen"))

        # With only a legacy pro key active, provider-level availability still resolves canonical Tier primaries
        res_pro_only = self._run_resolver_with_keys(
            [
                {"id": "2", "provider": "Google API", "model": "gemini-3.1-pro", "key_string": "G2", "is_active": True},
            ]
        )
        self.assertEqual(res_pro_only["reasoning"], ("Google API", "gemini-4-neon"))
        self.assertEqual(res_pro_only["fast"], ("Google API", "gemini-3.5-flash-lite"))

    def test_resolver_with_openai_only_keys(self):
        res = self._run_resolver_with_keys(
            [
                {"id": "1", "provider": "OpenAI", "model": "gpt-4o", "key_string": "O1", "is_active": True},
                {"id": "2", "provider": "OpenAI", "model": "gpt-4o-mini", "key_string": "O2", "is_active": True},
            ]
        )
        self.assertEqual(res["reasoning"], ("OpenAI", "gpt-4o"))
        self.assertEqual(res["extraction"], ("OpenAI", "gpt-4o"))
        self.assertEqual(res["fast"], ("OpenAI", "gpt-4o-mini"))

    def test_resolver_with_empty_keys(self):
        res = self._run_resolver_with_keys([])
        self.assertEqual(res["reasoning"], ("Google API", "gemini-4-neon"))
        self.assertEqual(res["extraction"], ("Google API", "gemini-4-hydrogen"))
        self.assertEqual(res["fast"], ("Google API", "gemini-3.5-flash-lite"))

    def test_zero_hardcoded_gemini_or_gemma_in_ui_modules(self):
        matches = []
        pattern = re.compile(r"gemini-|gemma-")
        for path in sorted(glob.glob(os.path.join(ROOT_DIR, "ui_modules", "*.py"))):
            with open(path, "r", encoding="utf-8") as fp:
                for lineno, line in enumerate(fp, 1):
                    if pattern.search(line):
                        matches.append(f"{os.path.basename(path)}:{lineno}: {line.strip()}")
        self.assertEqual(matches, [], f"Hardcoded model strings found in ui_modules: {matches}")


# =====================================================================
# 0.11 (AI-008, AI-009): Batch Retry & USP-NF Revision Rules
# =====================================================================
class Test11BatchRetryAndUspRevisionRules(unittest.TestCase):
    def test_tcnl_generate_methods_retries_empty_or_list_on_gemini(self):
        from core import doc_processor

        criteria = [
            {"ten": "Định lượng / Assay", "gioi_han": "98.0-102.0%"},
            {"ten": "Độ tan / Solubility", "gioi_han": "Tan trong nước"},
        ]
        long_sop_1 = "Phương pháp: Định lượng bằng HPLC. " + ("Chi tiết cân mẫu và pha dung dịch chuẩn. " * 4)
        long_sop_2 = "Phương pháp: Độ tan. " + ("Thử độ tan trong nước và ethanol theo quy định dược điển. " * 4)

        responses = [
            "[]",
            json.dumps(
                {
                    "Định lượng / Assay": long_sop_1,
                    "Độ tan / Solubility": long_sop_2,
                },
                ensure_ascii=False,
            ),
        ]

        with patch("core.doc_processor.call_ai_engine", side_effect=responses) as mock_call:
            res = doc_processor.tcnl_generate_methods(
                uploaded_files_all=None,
                criteria_list=criteria,
                provider="Google API",
                model="gemini-3.8-flash",
                google_keys=["K1"],
                openai_keys=None,
                chunk_size=2,
                max_workers=1,
                bilingual=False,
                files_data=[],
            )

        self.assertEqual(mock_call.call_count, 2)
        self.assertEqual(res["Định lượng / Assay"], long_sop_1.strip())
        self.assertEqual(res["Độ tan / Solubility"], long_sop_2.strip())

    def test_tcnl_generate_methods_persistent_failure_produces_explicit_warning(self):
        from core import doc_processor

        criteria = [{"ten": "Định lượng / Assay", "gioi_han": "98.0-102.0%"}]
        with patch("core.doc_processor.call_ai_engine", side_effect=["", ""]):
            res = doc_processor.tcnl_generate_methods(
                uploaded_files_all=None,
                criteria_list=criteria,
                provider="Google API",
                model="gemini-3.8-flash",
                google_keys=["K1"],
                openai_keys=None,
                chunk_size=1,
                max_workers=1,
                bilingual=False,
                files_data=[],
            )

        self.assertIn("Định lượng / Assay", res)
        self.assertIn("CẢNH BÁO", res["Định lượng / Assay"])

    def test_usp_revision_rules_injected_into_all_required_prompts(self):
        from core import doc_processor

        required_phrases = ("Delete the following", "Add the following", "Change to read")
        for phrase in required_phrases:
            self.assertIn(phrase, doc_processor._USP_REVISION_RULES)
            self.assertIn(phrase, doc_processor.DOCUMENT_COMPONENT_TRAINING)

        captured_prompts = []

        def fake_call(system_prompt, *args, **kwargs):
            captured_prompts.append(system_prompt)
            return "[]"

        dummy_file = [{"file_name": "usp.txt", "mime_type": "text/plain", "data": "dGVzdA=="}]
        with patch("core.doc_processor.call_ai_engine", side_effect=fake_call):
            doc_processor.tcnl_scan_criteria_and_limits(
                None,
                "Dược điển",
                "Google API",
                "gemini-3.8-flash",
                ["K1"],
                None,
                bilingual=True,
                files_data=dummy_file,
            )
            doc_processor.worker_task_extract_from_source(
                "Dược điển",
                dummy_file,
                {"dinh_luong": "Assay"},
                "",
                "Google API",
                "gemini-3.8-flash",
                ["K1"],
                None,
                bilingual=True,
            )
            doc_processor.tcnl_generate_methods(
                None,
                [{"ten": "Định lượng", "gioi_han": "98-102%"}],
                "Google API",
                "gemini-3.8-flash",
                ["K1"],
                None,
                chunk_size=1,
                max_workers=1,
                bilingual=False,
                files_data=dummy_file,
            )

        self.assertGreaterEqual(len(captured_prompts), 3)
        for prompt_idx, p_txt in enumerate(captured_prompts):
            for phrase in required_phrases:
                self.assertIn(
                    phrase,
                    p_txt,
                    f"Missing USP revision directive {phrase!r} in captured prompt #{prompt_idx}",
                )


if __name__ == "__main__":
    unittest.main()

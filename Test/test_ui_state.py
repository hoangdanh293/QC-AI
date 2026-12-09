# -*- coding: utf-8 -*-
"""
Offline Tests for UI State, Editor Callbacks, AppTest Interactions & Static Hygiene
(Milestones 1.8, 1.9, 1.10, 1.11: UI-005, UI-007, UI-008, UI-009, UI-010).
100% offline: zero network calls, zero edits to workstation JSONs.
"""

import ast
import base64
import glob
import importlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

import fitz
import pandas as pd
from streamlit.testing.v1 import AppTest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _AttrSessionState(dict):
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


class TestGridEditorMetadataSync(unittest.TestCase):
    def test_ui_ho_so_and_ui_tcnl_bind_on_change_callbacks(self):
        with open(os.path.join(ROOT_DIR, "ui_modules", "ui_ho_so.py"), "r", encoding="utf-8") as f:
            src_hs = f.read()
        self.assertIn("on_change=sync_ho_so_comparison_editor_callback", src_hs)

        with open(os.path.join(ROOT_DIR, "ui_modules", "ui_tcnl.py"), "r", encoding="utf-8") as f:
            src_tc = f.read()
        self.assertIn("on_change=sync_comparison_editor_callback", src_tc)

    def test_ho_so_sync_callback_preserves_metadata_across_edits_adds_deletes(self):
        from ui_modules import ui_ho_so

        state = _AttrSessionState()
        state.ho_so_source_labels = ["Dược điển", "COA"]
        state["_ho_so_editor_ver"] = 0
        state.ho_so_scan_df = pd.DataFrame([
            {
                "_row_id": "rid-1",
                "STT": 1,
                "Tên Chỉ Tiêu": "Định lượng",
                "✅ Chọn": True,
                "Dược điển": "98-102%",
                "COA": "99-101%",
                "Giới hạn chốt": "99-101%",
                "Đánh giá & Khuyến nghị": "COA nghiêm ngặt hơn",
                "_recommendation": "Keep COA",
                "_tightest_limit": "99-101%",
                "_status_code": "coa_stricter",
            },
            {
                "_row_id": "rid-2",
                "STT": 2,
                "Tên Chỉ Tiêu": "Tính chất",
                "✅ Chọn": True,
                "Dược điển": "Bột trắng",
                "COA": "Bột trắng",
                "Giới hạn chốt": "Bột trắng",
                "Đánh giá & Khuyến nghị": "Tương đương",
                "_recommendation": "OK",
                "_tightest_limit": "Bột trắng",
                "_status_code": "equivalent",
            },
        ])
        state["ho_so_comparison_editor_0"] = {
            "edited_rows": {"0": {"Giới hạn chốt": "99.5-100.5%", "✅ Chọn": False}},
            "deleted_rows": [1],
            "added_rows": [{"Tên Chỉ Tiêu": "Độ ẩm", "Giới hạn chốt": "<= 1.0%"}],
        }

        with patch.object(ui_ho_so.st, "session_state", state):
            ui_ho_so.sync_ho_so_comparison_editor_callback()

        df_out = state.ho_so_scan_df
        self.assertEqual(len(df_out), 2)
        self.assertEqual(df_out.at[0, "_row_id"], "rid-1")
        self.assertEqual(df_out.at[0, "_recommendation"], "Keep COA")
        self.assertEqual(df_out.at[0, "_tightest_limit"], "99-101%")
        self.assertEqual(df_out.at[0, "_status_code"], "coa_stricter")
        self.assertEqual(df_out.at[0, "Giới hạn chốt"], "99.5-100.5%")
        self.assertFalse(bool(df_out.at[0, "✅ Chọn"]))
        self.assertEqual(state["txt_ho_so_final_rid-1"], "99.5-100.5%")
        self.assertFalse(state["chk_ho_so_card_rid-1"])

        # Added row gets full metadata + UUID
        self.assertTrue(bool(df_out.at[1, "_row_id"]))
        self.assertEqual(df_out.at[1, "_status_code"], "manual")
        self.assertEqual(df_out.at[1, "STT"], 2)
        self.assertEqual(state["_ho_so_editor_ver"], 1)

    def test_tcnl_sync_callback_preserves_metadata_across_edits(self):
        from ui_modules import ui_tcnl

        state = _AttrSessionState()
        state.tcnl_source_labels = ["Dược điển", "COA"]
        state["_tcnl_editor_ver"] = 2
        state.tcnl_comparison_df = pd.DataFrame([
            {
                "_row_id": "tcnl-1",
                "STT": 1,
                "Tên Chỉ Tiêu": "pH",
                "✅ Chốt": True,
                "Dược điển": "5.0-7.0",
                "COA": "5.5-6.5",
                "Giới hạn chốt": "5.5-6.5",
                "Đánh giá & Khuyến nghị": "COA nghiêm ngặt hơn",
                "_recommendation": "Strict",
                "_tightest_limit": "5.5-6.5",
                "_status_code": "coa_stricter",
            }
        ])
        state["tcnl_comparison_editor_2"] = {
            "edited_rows": {"0": {"Giới hạn chốt": "5.2-6.8"}},
            "deleted_rows": [],
            "added_rows": [],
        }

        with patch.object(ui_tcnl.st, "session_state", state):
            ui_tcnl.sync_comparison_editor_callback()

        df_out = state.tcnl_comparison_df
        self.assertEqual(df_out.at[0, "_row_id"], "tcnl-1")
        self.assertEqual(df_out.at[0, "_recommendation"], "Strict")
        self.assertEqual(df_out.at[0, "_tightest_limit"], "5.5-6.5")
        self.assertEqual(df_out.at[0, "_status_code"], "coa_stricter")
        self.assertEqual(state["txt_crit_final_tcnl-1"], "5.2-6.8")
        self.assertEqual(state["_tcnl_editor_ver"], 3)


class TestUiHoSoDetails(unittest.TestCase):
    def test_match_name_to_master_id_whole_word_guard(self):
        from ui_modules import ui_ho_so

        master = {
            "gioi_han_phosphate": {"ten_hien_thi": "Giới hạn Phosphate / Phosphates"},
            "do_pH": {"ten_hien_thi": "Độ pH / pH"},
            "tro_sulfat": {"ten_hien_thi": "Tro sulfat / Sulfated ash"},
        }
        ma_ph, _ = ui_ho_so._match_name_to_master_id("pH", master)
        self.assertEqual(ma_ph, "do_pH")

        ma_phos, _ = ui_ho_so._match_name_to_master_id("Phosphate", master)
        self.assertEqual(ma_phos, "gioi_han_phosphate")

    def test_save_as_sample_uses_ten_thuong_mai_json_data_and_invalidates_cache(self):
        def app_fn():
            import streamlit as st
            from unittest.mock import patch
            import tempfile
            import os
            import json
            from ui_modules import ui_ho_so

            tmp_lib = st.session_state["_test_tmp_lib_path"]
            with patch("ui_modules.ui_ho_so.resolve_repo_path", return_value=tmp_lib), \
                 patch("ui_modules.ui_ho_so.invalidate_instruction_cache") as mock_inv:
                st.session_state["_inv_calls"] = st.session_state.get("_inv_calls", 0)
                def _inc():
                    st.session_state["_inv_calls"] += 1
                mock_inv.side_effect = _inc
                ui_ho_so.render_ho_so_phase_3()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_lib = os.path.join(tmpdir, "style_examples_library.json")
            with open(tmp_lib, "w", encoding="utf-8") as f:
                json.dump({"_meta": {}}, f)

            at = AppTest.from_function(app_fn)
            at.session_state["_test_tmp_lib_path"] = tmp_lib
            at.session_state["ho_so_final_io"] = io.BytesIO(b"PK\x03\x04dummy")
            at.session_state["ho_so_file_name"] = "HSKN_Test.docx"
            at.session_state["ho_so_json_data"] = {
                "ten_thuong_mai": "Potassium Sorbate Test",
                "dinh_luong": "Hòa tan 0,25 g mẫu trong acid acetic khan và chuẩn độ bằng HClO4 0,1N.",
            }
            at.session_state["ho_so_run_ai_criteria"] = {"dinh_luong": "Assay"}
            at.session_state["ho_so_master_data"] = {"dinh_luong": {"ten_hien_thi": "Định lượng / Assay"}}
            at.session_state["ho_so_hsnl_raw_data"] = {}
            at.run()

            at.button(key="btn_luu_ho_so_mau").click().run()

            with open(tmp_lib, "r", encoding="utf-8") as f:
                saved = json.load(f)
            entries = [v for k, v in saved.items() if k != "_meta"]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["ten_nguyen_lieu"], "Potassium Sorbate Test")
            self.assertEqual(len(entries[0]["vi_du_chi_tiet"]), 1)
            self.assertGreater(at.session_state["_inv_calls"], 0)

    def test_ui_ho_so_collects_edit_hsnl_yc_edit_crit_name_and_uuid_sop_keys(self):
        with open(os.path.join(ROOT_DIR, "ui_modules", "ui_ho_so.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('st.session_state.get(f"edit_crit_name_{k}"', src)
        self.assertIn('st.session_state.get(f"edit_hsnl_yc_{hk}"', src)
        self.assertIn('ukey = f"__unmapped_{row_id}"', src)
        self.assertIn("st.session_state.ho_so_key_to_row_id = key_to_row_id", src)
        self.assertIn('st.session_state.get("ho_so_key_to_row_id", {}).get(k', src)
        self.assertIn('h_data.get("_row_id")', src)


class TestUiChiTieuReagentAndApiKey(unittest.TestCase):
    def test_ui_chi_tieu_scoped_edit_clear_preserves_other_modules_keys(self):
        def _run_clear():
            from unittest.mock import patch
            from ui_modules import ui_chi_tieu
            with patch("ui_modules.ui_chi_tieu.load_json", return_value={}):
                ui_chi_tieu.render_chi_tieu()

        at = AppTest.from_function(_run_clear)
        at.session_state["just_saved_criteria"] = True
        at.session_state["editing_criteria_id"] = "cam_quan"
        at.session_state["edit_ten_cam_quan"] = "ShouldClear"
        at.session_state["edit_dich_val_cam_quan"] = "ShouldClear"
        at.session_state["edit_chi_tieu_foo"] = "ShouldClear"
        at.session_state["edit_crit_name_chi_tieu_khac_1"] = "MUST_SURVIVE"
        at.session_state["edit_hsnl_yc_1"] = "MUST_SURVIVE"
        at.run()

        self.assertNotIn("edit_ten_cam_quan", at.session_state)
        self.assertNotIn("edit_dich_val_cam_quan", at.session_state)
        self.assertNotIn("edit_chi_tieu_foo", at.session_state)
        self.assertEqual(at.session_state["edit_crit_name_chi_tieu_khac_1"], "MUST_SURVIVE")
        self.assertEqual(at.session_state["edit_hsnl_yc_1"], "MUST_SURVIVE")

    def test_ui_reagent_cleanup_and_corrupt_non_overwrite_and_file_name(self):
        from ui_modules import ui_reagent

        state = _AttrSessionState({
            "reagent_scan_key": 2,
            "reagents_scanned": [{"ten": "x"}],
            "reagent_scanned_selected": {"0": True},
            "reagent_pasted_image_data": {"a": 1},
            "reagent_uploader_2": "up",
            "reagent_paste_image_2": "pi",
            "reagent_pasted_text_2": "pt",
            "scanned_chk_2_0": True,
            "unrelated_state": "keep",
        })
        with patch.object(ui_reagent.st, "session_state", state):
            ui_reagent._cleanup_reagent_scan_state(increment_key=True)
        self.assertEqual(state["reagent_scan_key"], 3)
        self.assertEqual(state["unrelated_state"], "keep")
        for removed_k in ("reagents_scanned", "reagent_uploader_2", "reagent_paste_image_2", "reagent_pasted_text_2", "scanned_chk_2_0"):
            self.assertNotIn(removed_k, state)

        # Corrupt reagent_library.json in temp dir must NOT be overwritten
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_reagent = os.path.join(tmpdir, "reagent_library.json")
            corrupt_txt = "{bad_reagent_json!!!"
            with open(tmp_reagent, "w", encoding="utf-8") as f:
                f.write(corrupt_txt)
            with patch("ui_modules.ui_reagent.resolve_repo_path", return_value=tmp_reagent):
                loaded = ui_reagent.load_reagent_lib()
            self.assertEqual(loaded, {})
            with open(tmp_reagent, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), corrupt_txt)
            baks = [n for n in os.listdir(tmpdir) if n.startswith("reagent_library.json.corrupt.") and n.endswith(".bak")]
            self.assertEqual(len(baks), 1)

        with open(os.path.join(ROOT_DIR, "ui_modules", "ui_reagent.py"), "r", encoding="utf-8") as f:
            src_r = f.read()
        self.assertIn('"file_name": img_name', src_r)

    def test_ui_api_key_provider_selectbox_outside_form_updates_models_immediately(self):
        def run_api_key_page():
            import tempfile
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager
            from ui_modules import ui_api_key

            tmpdir = st.session_state["_ak_tmpdir"]
            with patch.object(key_manager, "API_KEY_FILE", os.path.join(tmpdir, "api_key.json")), \
                 patch.object(key_manager, "MODEL_CONFIG_FILE", os.path.join(tmpdir, "model_config.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        with tempfile.TemporaryDirectory() as tmpdir:
            api_path = os.path.join(tmpdir, "api_key.json")
            at = AppTest.from_function(run_api_key_page)
            at.session_state["_ak_tmpdir"] = tmpdir
            at.run()

            self.assertFalse(at.exception, f"Unexpected AppTest exception: {at.exception}")
            sb_keys = [getattr(sb, "key", None) for sb in at.selectbox]
            self.assertNotIn("add_key_model", sb_keys)

            prov_sb = at.selectbox(key="add_key_provider")
            self.assertEqual(prov_sb.options, ["Google API", "DeepSeek", "OpenAI"])

            # Switch provider outside form cleanly without model dropdown
            prov_sb.select("OpenAI").run()
            self.assertFalse(at.exception)
            self.assertNotIn("add_key_model", [getattr(sb, "key", None) for sb in at.selectbox])

            # Submit add_key_form -> stores "model": "*" and renders "Dùng cho mọi mô hình" without legacy model names
            at.text_input[0].set_value("QA_OpenAI")
            at.text_input[1].set_value("sk-openai-test-123")
            at.button(key="FormSubmitter:add_key_form-💾 Lưu API Key").click().run()
            self.assertFalse(at.exception, f"Form submit failed: {at.exception}")

            with open(api_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            self.assertEqual(len(saved["keys"]), 1)
            self.assertEqual(saved["keys"][0]["provider"], "OpenAI")
            self.assertEqual(saved["keys"][0]["model"], "*")

            expander_labels = [getattr(ex, "label", "") for ex in at.expander]
            self.assertTrue(any("Dùng cho mọi mô hình" in lbl for lbl in expander_labels))
            self.assertFalse(any("gemini-3.7-flash" in lbl for lbl in expander_labels))

    def test_ui_api_key_render_manager_auto_migrates_legacy_enc_without_decrypt_failure(self):
        from core import crypto_utils, key_manager

        legacy_cipher = crypto_utils.encrypt_value(
            crypto_utils._get_legacy_fernet(), "AIzaLegacyUiKey777", prefix="enc:"
        )

        def run_api_key_migration_page():
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager as km
            from ui_modules import ui_api_key

            tmpdir = st.session_state["_ak_mig_tmpdir"]
            with patch.object(km, "API_KEY_FILE", os.path.join(tmpdir, "api_key.json")), \
                 patch.object(km, "MODEL_CONFIG_FILE", os.path.join(tmpdir, "model_config.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        with tempfile.TemporaryDirectory() as tmpdir:
            api_path = os.path.join(tmpdir, "api_key.json")
            with open(api_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "last_cleared_month": "2026-12",
                        "keys": [
                            {
                                "id": "legacy-ui-1",
                                "provider": "Google API",
                                "model": "gemini-3.8-flash",
                                "owner": "LegacyUser",
                                "key_string": legacy_cipher,
                                "is_active": True,
                            }
                        ],
                    },
                    f,
                )

            at = AppTest.from_function(run_api_key_migration_page)
            at.session_state["_ak_mig_tmpdir"] = tmpdir
            at.run()

            self.assertFalse(at.exception, f"Unexpected AppTest exception: {at.exception}")
            rendered_texts = " ".join(
                [getattr(m, "value", "") for m in at.markdown]
                + [getattr(e, "value", "") for e in at.error]
            )
            self.assertNotIn("[GIẢI MÃ THẤT BẠI]", rendered_texts)

            with open(api_path, "r", encoding="utf-8") as f:
                migrated = json.load(f)
            stored_ks = migrated["keys"][0]["key_string"]
            self.assertTrue(stored_ks.startswith("dpapi:"), f"Expected dpapi: after migration, got {stored_ks!r}")
            self.assertTrue(os.path.isfile(os.path.join(tmpdir, "api_key.dpapi")))

            with patch.object(key_manager, "API_KEY_FILE", api_path):
                self.assertEqual(
                    key_manager.get_active_keys("Google API", "gemini-3.8-flash"),
                    ["AIzaLegacyUiKey777"],
                )


class TestStaticUiHygiene(unittest.TestCase):
    def test_paste_image_component_html_fixes(self):
        html_path = os.path.join(ROOT_DIR, "core", "paste_image_component", "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            src = f.read()

        self.assertIn("Math.abs(targetH - lastSentHeight) >= 2", src)
        self.assertNotIn('window.addEventListener("load"', src)

        m_reset = re.search(r"function\s+reset\s*\(\)\s*\{([^}]*)\}", src)
        self.assertIsNotNone(m_reset)
        self.assertNotIn("sendValue(null)", m_reset.group(1))

    def test_zero_hardcoded_models_or_api_dek_in_ui_modules(self):
        pattern = re.compile(r"gemini-|gemma-|deepseek-|api_dek|ui_cache\.dat")
        for path in sorted(glob.glob(os.path.join(ROOT_DIR, "ui_modules", "*.py"))):
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            matches = pattern.findall(content)
            self.assertEqual(matches, [], f"Forbidden pattern in {os.path.basename(path)}: {matches}")

    def test_zero_time_sleep_and_zero_split_divs_in_ui_modules(self):
        for path in sorted(glob.glob(os.path.join(ROOT_DIR, "ui_modules", "*.py"))):
            bn = os.path.basename(path)
            with open(path, "r", encoding="utf-8") as f:
                src = f.read()
            tree = ast.parse(src, filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    if (
                        isinstance(fn, ast.Attribute)
                        and fn.attr == "sleep"
                        and isinstance(fn.value, ast.Name)
                        and fn.value.id == "time"
                    ):
                        self.fail(f"Blocking time.sleep call found in {bn}:{node.lineno}")
                    if isinstance(fn, ast.Attribute) and fn.attr == "markdown" and node.args:
                        arg = node.args[0]
                        if isinstance(arg, (ast.Constant, ast.JoinedStr)):
                            txt = ast.unparse(arg)
                            opens = len(re.findall(r"<div\b", txt, re.IGNORECASE))
                            closes = len(re.findall(r"</div\s*>", txt, re.IGNORECASE))
                            self.assertEqual(
                                opens,
                                closes,
                                f"Split/unbalanced <div> in st.markdown at {bn}:{node.lineno}: opens={opens}, closes={closes}",
                            )

    def test_phase2_ui_deprecations_component_consolidation_and_cross_imports(self):
        ui_paths = sorted(glob.glob(os.path.join(ROOT_DIR, "ui_modules", "*.py")))
        main_path = os.path.join(ROOT_DIR, "main.py")

        # 0 st.components.v1.html / components.html and 0 use_container_width in ui_modules/*.py & main.py
        for path in [main_path] + ui_paths:
            with open(path, "r", encoding="utf-8") as f:
                src = f.read()
            rel = os.path.relpath(path, ROOT_DIR)
            self.assertNotIn("use_container_width", src, f"Deprecated use_container_width in {rel}")
            if path != main_path:
                self.assertNotIn("components.v1.html", src, f"Deprecated components.v1.html in {rel}")
                self.assertNotIn("components.html", src, f"Deprecated components.html in {rel}")

        # 0 cross-UI imports in ui_modules/*.py (AST check)
        for path in ui_paths:
            with open(path, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(
                            alias.name.startswith("ui_modules"),
                            f"Cross-UI import {alias.name!r} in {os.path.basename(path)}",
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(
                        node.module.startswith("ui_modules"),
                        f"Cross-UI import {node.module!r} in {os.path.basename(path)}",
                    )

        # Exactly 1 declare_component("drag_drop_reorder") across core/ and ui_modules/
        decls = []
        for folder in ("core", "ui_modules"):
            for path in sorted(glob.glob(os.path.join(ROOT_DIR, folder, "*.py"))):
                with open(path, "r", encoding="utf-8") as f:
                    src = f.read()
                for m in re.finditer(r'declare_component\s*\(\s*["\']([^"\']+)["\']', src):
                    if m.group(1) == "drag_drop_reorder":
                        decls.append(os.path.relpath(path, ROOT_DIR).replace(os.sep, "/"))
        self.assertEqual(decls, ["core/custom_components.py"])

        # 0 inline <style> in the 5 consolidated UI modules
        for fname in (
            "ui_chi_tieu.py",
            "ui_quan_ly_ho_so.py",
            "ui_reagent.py",
            "ui_sop_library.py",
            "ui_thu_vien.py",
        ):
            fpath = os.path.join(ROOT_DIR, "ui_modules", fname)
            with open(fpath, "r", encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn("<style", src.lower(), f"Inline <style> remaining in ui_modules/{fname}")

    def test_phase2_ui_theme_drag_drop_html_and_cleanup(self):
        from core.ui_theme import _THEME_CSS, render_kpi_card

        # Zero Google Fonts @import and accessible muted color #525866
        self.assertNotIn("fonts.googleapis.com", _THEME_CSS)
        self.assertNotIn("@import", _THEME_CSS)
        self.assertIn("#525866", _THEME_CSS)
        self.assertIn("stColumn", _THEME_CSS)
        self.assertIn(".qc-card", _THEME_CSS)

        # render_kpi_card escapes HTML
        card_html = render_kpi_card("<script>alert(1)</script>", '100" & <b>ok</b>', "sub's")
        self.assertNotIn("<script>", card_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", card_html)
        self.assertIn("&quot;", card_html)
        self.assertIn("&#x27;", card_html)

        # drag_drop_component/index.html fixes
        dd_dir = os.path.join(ROOT_DIR, "core", "drag_drop_component")
        dd_html_path = os.path.join(dd_dir, "index.html")
        with open(dd_html_path, "r", encoding="utf-8") as f:
            dd_src = f.read()
        self.assertIn("e.currentTarget.dataset", dd_src)
        self.assertNotIn("e.target.dataset", dd_src)
        self.assertIn("&#39;", dd_src)
        self.assertIn("expandedIds", dd_src)

        # 0 stray dev files in core/drag_drop_component/
        for stray in ("inspect_template.py", "inspection.txt", "inspection_both.txt", "test_scaled.docx"):
            self.assertFalse(os.path.exists(os.path.join(dd_dir, stray)), f"Stray dev file remains: {stray}")

    def test_ui_ho_so_initializes_6_defaults_and_main_uses_app_version_and_hides_assistant(self):
        from core.version import APP_VERSION
        from ui_modules import ui_ho_so

        state = _AttrSessionState()
        with patch.object(ui_ho_so.st, "session_state", state):
            ui_ho_so._ensure_ho_so_state()

        for key in ("is_done", "translated_text", "extra_text_display", "json_data", "final_io", "file_name"):
            self.assertIn(key, state, f"ui_ho_so._ensure_ho_so_state must initialize {key!r}")

        main_path = os.path.join(ROOT_DIR, "main.py")
        with open(main_path, "r", encoding="utf-8") as f:
            main_src = f.read()

        self.assertIn("from core.version import APP_VERSION", main_src)
        self.assertNotIn('"v3.7"', main_src)
        for legacy_default in ('st.session_state.is_done', 'st.session_state.translated_text', 'st.session_state.extra_text_display'):
            self.assertNotIn(legacy_default, main_src)
        self.assertIn('app_mode != "🔑 Quản Lý API Keys & Cấu hình"', main_src)
        self.assertIn("render_floating_assistant(", main_src)

        # Verify assistant fragment skips rendering when visible=False
        from ui_modules import ui_tro_ly
        with patch.object(ui_tro_ly, "_render_assistant_fragment") as mock_frag:
            ui_tro_ly.render_floating_assistant(visible=False)
        mock_frag.assert_not_called()

        # Verify APP_VERSION matches expected non-empty string
        self.assertTrue(isinstance(APP_VERSION, str) and bool(APP_VERSION.strip()))


class TestPhase3UiEnhancements(unittest.TestCase):
    def test_review_by_exception_classifier_stepper_badge_and_pdf_image_inspector(self):
        from core.processing.file_ingestion import render_pdf_pages_to_images
        from core.ui_theme import (
            classify_exception_bucket,
            render_routing_session_badge,
            render_stepper_html,
        )

        # 3-color Review-by-Exception classification
        self.assertEqual(classify_exception_bucket("coa_looser"), "red")
        self.assertEqual(classify_exception_bucket("dd_only"), "red")
        self.assertEqual(classify_exception_bucket("coa_only"), "red")
        self.assertEqual(classify_exception_bucket("", "🔴 COA nới lỏng"), "red")
        self.assertEqual(classify_exception_bucket("coa_stricter"), "yellow")
        self.assertEqual(classify_exception_bucket("diff_text"), "yellow")
        self.assertEqual(classify_exception_bucket("manual"), "yellow")
        self.assertEqual(classify_exception_bucket("", "🟡 Cần rà soát"), "yellow")
        self.assertEqual(classify_exception_bucket("equivalent"), "green")
        self.assertEqual(classify_exception_bucket("", "🟢 Tương đương"), "green")

        # HTML escaping on routing badge & stepper
        badge = render_routing_session_badge('<script>alert(1)</script>"x', 12345)
        self.assertNotIn("<script>", badge)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;&quot;x", badge)
        self.assertIn("12,345", badge)

        stepper = render_stepper_html(
            [("1", "<script>S1</script>"), ("2", "S2'"), ("3", "S3"), ("4", "S4")],
            current_idx=1,
        )
        self.assertNotIn("<script>", stepper)
        self.assertIn("&lt;script&gt;S1&lt;/script&gt;", stepper)
        self.assertIn("S2&#x27;", stepper)
        self.assertIn("is-done", stepper)
        self.assertIn("is-active", stepper)

        # Dual PDF image renderer via PyMuPDF
        doc = fitz.open()
        for idx in range(2):
            p = doc.new_page()
            p.insert_text((72, 72), f"Page {idx + 1}")
        pdf_bytes = doc.tobytes()
        doc.close()

        pages = render_pdf_pages_to_images(pdf_bytes, max_pages=4, dpi=100, file_name="test.pdf")
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0]["mime_type"], "image/png")
        raw_png = base64.b64decode(pages[0]["data"])
        self.assertTrue(raw_png.startswith(b"\x89PNG"))

    def test_ui_api_key_five_tabs_deepseek_routing_and_token_dashboard_isolated(self):
        from core import token_tracker

        def run_manager_fn():
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager as km, model_routing as mr, token_tracker as tt
            from ui_modules import ui_api_key

            tmpdir = st.session_state["_p3_tmpdir"]
            with patch.object(km, "API_KEY_FILE", os.path.join(tmpdir, "api_key.json")), \
                 patch.object(km, "MODEL_CONFIG_FILE", os.path.join(tmpdir, "model_config.json")), \
                 patch.object(mr, "ROUTING_CONFIG_FILE", os.path.join(tmpdir, "model_routing_config.json")), \
                 patch.object(tt, "TOKEN_USAGE_FILE", os.path.join(tmpdir, "token_usage.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        with tempfile.TemporaryDirectory() as tmpdir:
            rt_path = os.path.join(tmpdir, "model_routing_config.json")
            tok_path = os.path.join(tmpdir, "token_usage.json")

            # 1. Empty state: renders all 5 tabs cleanly without creating routing/token files on disk
            at = AppTest.from_function(run_manager_fn)
            at.session_state["_p3_tmpdir"] = tmpdir
            at.run()
            self.assertFalse(at.exception, f"Unexpected AppTest exception (empty): {at.exception}")
            self.assertFalse(os.path.exists(rt_path))
            self.assertFalse(os.path.exists(tok_path))

            tab_labels = [t.label for t in at.tabs]
            self.assertEqual(len(tab_labels), 5)
            self.assertIn("🧭 Ưu tiên & Dự phòng", tab_labels)
            self.assertIn("📊 Thống kê Token", tab_labels)

            # 2. DeepSeek provider selection works cleanly without add_key_model and saves "model": "*"
            self.assertNotIn("add_key_model", [getattr(sb, "key", None) for sb in at.selectbox])
            at.selectbox(key="add_key_provider").select("DeepSeek").run()
            self.assertFalse(at.exception)
            self.assertNotIn("add_key_model", [getattr(sb, "key", None) for sb in at.selectbox])
            info_txt = " ".join(getattr(i, "value", "") for i in at.info)
            self.assertIn("DeepSeek", info_txt)

            at.text_input[0].set_value("QA_DeepSeek")
            at.text_input[1].set_value("sk-ds-test-999")
            at.button(key="FormSubmitter:add_key_form-💾 Lưu API Key").click().run()
            self.assertFalse(at.exception)
            with open(os.path.join(tmpdir, "api_key.json"), "r", encoding="utf-8") as f:
                saved_ak = json.load(f)
            self.assertEqual(saved_ak["keys"][0]["provider"], "DeepSeek")
            self.assertEqual(saved_ak["keys"][0]["model"], "*")
            exp_labels = [getattr(ex, "label", "") for ex in at.expander]
            self.assertTrue(any("Dùng cho mọi mô hình" in lbl for lbl in exp_labels))
            self.assertFalse(any("gemini-3.7-flash" in lbl for lbl in exp_labels))

            # 3. 1-click preset switch saves routing config in isolated tmpdir
            at.button(key="btn_preset_economy").click().run()
            self.assertFalse(at.exception)
            self.assertTrue(os.path.isfile(rt_path))
            with open(rt_path, "r", encoding="utf-8") as f:
                saved_rt = json.load(f)
            self.assertEqual(saved_rt["preset"], "economy")

            # 4. Seed token_usage.json and verify Token Dashboard + CSV export render cleanly
            token_tracker.record_token_usage(
                provider="DeepSeek",
                actual_model="deepseek-flash",
                requested_model="deepseek-v4-pro",
                is_fallback=True,
                task_tier="extraction",
                input_tokens=1200,
                cached_input_tokens=400,
                output_tokens=300,
                total_tokens=1500,
                latency_ms=420,
                usage_file=tok_path,
            )
            at2 = AppTest.from_function(run_manager_fn)
            at2.session_state["_p3_tmpdir"] = tmpdir
            at2.run()
            self.assertFalse(at2.exception, f"Unexpected AppTest exception (seeded): {at2.exception}")
            rendered_md = "\n".join(getattr(m, "value", "") for m in at2.markdown)
            self.assertIn("1,500", rendered_md)

    def test_benchmark_scripts_import_cleanly_zero_network_zero_side_effects(self):
        orig_cwd = os.getcwd()
        orig_stdout = sys.stdout
        if ROOT_DIR not in sys.path:
            sys.path.insert(0, ROOT_DIR)

        with patch("google.genai.Client", side_effect=AssertionError("Network call on import")), \
             patch("openai.OpenAI", side_effect=AssertionError("Network call on import")), \
             patch("requests.get", side_effect=AssertionError("Network call on import")), \
             patch("requests.post", side_effect=AssertionError("Network call on import")):
            for mod_name in (
                "Test.test_hsnl_benchmark",
                "Test.test_tcnl_benchmark",
                "Test.benchmark_api_speed",
                "Test.test_tcnl_potassium_sorbate_benchmark",
                "Test.evaluate_translation_quality",
            ):
                if mod_name in sys.modules:
                    importlib.reload(sys.modules[mod_name])
                else:
                    importlib.import_module(mod_name)

        self.assertEqual(os.getcwd(), orig_cwd)
        self.assertIs(sys.stdout, orig_stdout)

    def test_regression_tab3_save_preserves_tab4_monthly_token_limits(self):
        from core import model_routing

        def run_manager_fn():
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager as km, model_routing as mr, token_tracker as tt
            from ui_modules import ui_api_key

            tmpdir = st.session_state["_reg_tmpdir"]
            with patch.object(km, "API_KEY_FILE", os.path.join(tmpdir, "api_key.json")), \
                 patch.object(km, "MODEL_CONFIG_FILE", os.path.join(tmpdir, "model_config.json")), \
                 patch.object(mr, "ROUTING_CONFIG_FILE", os.path.join(tmpdir, "model_routing_config.json")), \
                 patch.object(tt, "TOKEN_USAGE_FILE", os.path.join(tmpdir, "token_usage.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        with tempfile.TemporaryDirectory() as tmpdir:
            rt_path = os.path.join(tmpdir, "model_routing_config.json")
            seed_cfg = model_routing.default_routing_config()
            seed_cfg["monthly_token_limits"] = {"gemini-4-neon": 250000}
            model_routing.save_routing_config(seed_cfg, rt_path)

            at = AppTest.from_function(run_manager_fn)
            at.session_state["_reg_tmpdir"] = tmpdir
            at.run()
            self.assertFalse(at.exception)

            # Monthly token limit widgets are removed from Tab 4 (3.8)
            self.assertNotIn("tok_limit_model_sel", [getattr(w, "key", None) for w in at.selectbox])
            self.assertNotIn("tok_limit_val_inp", [getattr(w, "key", None) for w in at.number_input])
            self.assertNotIn("btn_save_tok_limit", [getattr(w, "key", None) for w in at.button])

            # Saving Tab 3 routing still preserves monthly_token_limits on disk
            at.button(key="btn_save_routing_cfg").click().run()
            self.assertFalse(at.exception)
            with open(rt_path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            self.assertEqual(saved.get("monthly_token_limits", {}).get("gemini-4-neon"), 250000)

    def test_regression_standalone_download_phases_without_final_io(self):
        def run_hs_p3():
            from ui_modules import ui_ho_so
            ui_ho_so.render_ho_so_phase_3()

        def run_tc_p4():
            from ui_modules import ui_tcnl
            ui_tcnl.render_tcnl_phase_download()

        at_hs = AppTest.from_function(run_hs_p3)
        at_hs.run()
        self.assertFalse(at_hs.exception, f"render_ho_so_phase_3 standalone crashed: {at_hs.exception}")

        at_tc = AppTest.from_function(run_tc_p4)
        at_tc.run()
        self.assertFalse(at_tc.exception, f"render_tcnl_phase_download standalone crashed: {at_tc.exception}")


if __name__ == "__main__":
    unittest.main()

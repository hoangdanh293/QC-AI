# -*- coding: utf-8 -*-
"""
Offline Tests for UI State, Editor Callbacks, AppTest Interactions & Static Hygiene
(Milestones 1.8, 1.9, 1.10, 1.11: UI-005, UI-007, UI-008, UI-009, UI-010).
100% offline: zero network calls, zero edits to workstation JSONs.
"""

import ast
import glob
import io
import json
import os
import re
import tempfile
import unittest
from unittest.mock import patch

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
            at = AppTest.from_function(run_api_key_page)
            at.session_state["_ak_tmpdir"] = tmpdir
            at.run()

            prov_sb = at.selectbox(key="add_key_provider")
            model_sb = at.selectbox(key="add_key_model")
            self.assertIn("gemini-4-neon", model_sb.options)

            # Switch provider outside form -> model selectbox immediately updates to OpenAI models
            prov_sb.select("OpenAI").run()
            model_sb_after = at.selectbox(key="add_key_model")
            self.assertEqual(model_sb_after.options, ["gpt-4o", "gpt-4o-mini"])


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
        pattern = re.compile(r"gemini-|gemma-|api_dek|ui_cache\.dat")
        for path in sorted(glob.glob(os.path.join(ROOT_DIR, "ui_modules", "*.py"))):
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            matches = pattern.findall(content)
            self.assertEqual(matches, [], f"Forbidden pattern in {os.path.basename(path)}: {matches}")


if __name__ == "__main__":
    unittest.main()

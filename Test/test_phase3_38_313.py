# -*- coding: utf-8 -*-
"""
Comprehensive Offline Tests for Phase 3 Extensions (3.8 - 3.13):
- 3.8: Removal of Monthly Token Limit UI; focus on Per-Model Token Telemetry + GitHub PAT label
- 3.9: Realtime AI Execution Monitor (core/ai_runtime_status.py + ai_handler + processing/* + UI)
- 3.10: Provider-level API key management (model="*") & exact configured routing compliance
- 3.11: Removal of Step 1 / Step 3 / form model dropdowns & runtime resolve_task_execution
- 3.12: Auto-deploy & auto-reload on GitHub update (run_app.py + updater.trigger_restart + reload HTML)
- 3.13: Non-blocking proactive update checks & global banner/toast/dismissed_update_sha

100% offline: uses TemporaryDirectory, mocks, and AppTest; zero live network calls;
zero repo-root writes; never kills the test runner process.
"""

import ast
import concurrent.futures
import datetime
import glob
import json
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

import run_app
from core import ai_handler, ai_runtime_status, key_manager, model_routing, token_tracker, ui_theme, updater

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


# =====================================================================
# 3.8: Remove Monthly Token Limit UI; Focus on Per-Model Token Telemetry
# =====================================================================
class TestPhase38TokenTelemetryNoLimits(unittest.TestCase):
    def test_tab4_removes_limits_ui_highlights_per_model_and_tab5_renames_pat(self):
        def run_manager_fn():
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager as km, model_routing as mr, token_tracker as tt
            from ui_modules import ui_api_key

            tmpdir = st.session_state["_p38_tmpdir"]
            with patch.object(km, "API_KEY_FILE", os.path.join(tmpdir, "api_key.json")), \
                 patch.object(km, "MODEL_CONFIG_FILE", os.path.join(tmpdir, "model_config.json")), \
                 patch.object(mr, "ROUTING_CONFIG_FILE", os.path.join(tmpdir, "model_routing_config.json")), \
                 patch.object(tt, "TOKEN_USAGE_FILE", os.path.join(tmpdir, "token_usage.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        with tempfile.TemporaryDirectory() as tmpdir:
            tok_path = os.path.join(tmpdir, "token_usage.json")
            token_tracker.record_token_usage(
                provider="Google API",
                actual_model="gemini-4-neon",
                requested_model="gemini-4-neon",
                is_fallback=False,
                task_tier="reasoning",
                input_tokens=1000,
                cached_input_tokens=250,
                output_tokens=200,
                thinking_tokens=50,
                total_tokens=1250,
                latency_ms=800,
                usage_file=tok_path,
            )

            at = AppTest.from_function(run_manager_fn)
            at.session_state["_p38_tmpdir"] = tmpdir
            at.run()
            self.assertFalse(at.exception, f"Unexpected AppTest exception: {at.exception}")

            all_md = "\n".join(getattr(m, "value", "") for m in at.markdown)
            all_exp = [getattr(e, "label", "") for e in at.expander]

            # Monthly token limit UI blocks & widgets must be removed
            self.assertNotIn("Ngưỡng Cảnh Báo Token Tháng", all_md)
            self.assertFalse(any("Thiết lập hạn mức cảnh báo tháng theo mô hình" in lbl for lbl in all_exp))
            self.assertNotIn("tok_limit_model_sel", [getattr(w, "key", None) for w in at.selectbox])
            self.assertNotIn("tok_limit_val_inp", [getattr(w, "key", None) for w in at.number_input])
            self.assertNotIn("btn_save_tok_limit", [getattr(w, "key", None) for w in at.button])

            # Tab 5 PAT expander label renamed
            self.assertTrue(
                any("Khóa truy cập GitHub (PAT — Tùy chọn cho kho riêng tư)" in lbl for lbl in all_exp),
                f"Expected renamed PAT expander label in {all_exp}",
            )
            self.assertFalse(any("Cấu hình GitHub Token" in lbl for lbl in all_exp))

            # Per-model summary table columns & % Cache Hit calculation
            self.assertGreaterEqual(len(at.dataframe), 1)
            df_models = at.dataframe[0].value
            expected_cols = [
                "Mô hình",
                "Nhà cung cấp",
                "Số lượt gọi",
                "Số lần fallback",
                "Input",
                "Cached Input",
                "% Cache Hit",
                "Output",
                "Thinking",
                "Tổng Token",
                "Chi phí ~USD",
            ]
            for col in expected_cols:
                self.assertIn(col, list(df_models.columns))
            row0 = df_models.iloc[0]
            self.assertEqual(row0["Mô hình"], "gemini-4-neon")
            self.assertEqual(float(row0["% Cache Hit"]), 25.0)

    def test_backend_evaluate_monthly_token_alerts_preserved_and_rate_limit_msg_updated(self):
        # Backend helper remains intact
        with tempfile.TemporaryDirectory() as tmpdir:
            tok_path = os.path.join(tmpdir, "token_usage.json")
            now_dt = datetime.datetime.now().replace(microsecond=0)
            token_tracker.record_token_usage(
                provider="Google API",
                actual_model="gemini-4-neon",
                input_tokens=900,
                output_tokens=100,
                total_tokens=1000,
                timestamp=now_dt,
                usage_file=tok_path,
            )
            res = token_tracker.evaluate_monthly_token_alerts(
                {"gemini-4-neon": 1000},
                usage_file=tok_path,
                now=now_dt.date(),
            )
            self.assertEqual(res["gemini-4-neon"]["status"], "exceeded")

        # Updater error message references new PAT section and retains "token"
        msg_no_tok = updater._format_rate_limit_error(45, status_code=429, has_token=False)
        msg_with_tok = updater._format_rate_limit_error(45, status_code=429, has_token=True)
        self.assertIn("Khóa truy cập GitHub (PAT)", msg_no_tok)
        self.assertIn("token", msg_no_tok.lower())
        self.assertIn("Khóa truy cập GitHub (PAT)", msg_with_tok)
        self.assertIn("token", msg_with_tok.lower())


# =====================================================================
# 3.9: Realtime AI Execution Monitor
# =====================================================================
class TestPhase39RealtimeAiMonitor(unittest.TestCase):
    def setUp(self):
        ai_runtime_status.clear_runtime_status()
        self.tmp = tempfile.TemporaryDirectory()
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        self.tok_path = os.path.join(self.tmp.name, "token_usage.json")
        self.p_rt = patch.object(model_routing, "ROUTING_CONFIG_FILE", self.rt_path)
        self.p_tok = patch.object(token_tracker, "TOKEN_USAGE_FILE", self.tok_path)
        self.p_rt.start()
        self.p_tok.start()
        ai_handler.clear_ai_caches()

    def tearDown(self):
        ai_handler.clear_ai_caches()
        ai_runtime_status.clear_runtime_status()
        self.p_tok.stop()
        self.p_rt.stop()
        self.tmp.cleanup()

    def test_runtime_status_lifecycle_fallback_concurrency_and_cap_15(self):
        # 1. Single lifecycle: begin -> fallback -> finish
        cid = ai_runtime_status.begin_ai_call(
            task_tier="reasoning",
            task_label="Đối chiếu pháp quy TCNL",
            provider="Google API",
            requested_model="gemini-4-neon",
            current_model="gemini-4-neon",
            mode="sync",
        )
        snap1 = ai_runtime_status.get_runtime_snapshot()
        self.assertEqual(snap1["active_count"], 1)
        self.assertEqual(snap1["active_calls"][0]["task_label"], "Đối chiếu pháp quy TCNL")
        self.assertGreaterEqual(snap1["active_calls"][0]["elapsed_ms"], 0)
        self.assertFalse(snap1["active_calls"][0]["is_fallback"])

        ai_runtime_status.mark_ai_call_fallback(
            cid,
            provider="DeepSeek",
            new_model="deepseek-v4-pro",
            reason="429 quota",
        )
        snap2 = ai_runtime_status.get_runtime_snapshot()
        self.assertTrue(snap2["active_calls"][0]["is_fallback"])
        self.assertEqual(snap2["active_calls"][0]["current_provider"], "DeepSeek")
        self.assertEqual(snap2["active_calls"][0]["current_model"], "deepseek-v4-pro")
        self.assertEqual(len(snap2["active_calls"][0]["fallback_history"]), 1)

        rec = ai_runtime_status.finish_ai_call(
            cid,
            provider="DeepSeek",
            actual_model="deepseek-v4-pro",
            status="success",
            input_tokens=100,
            cached_tokens=40,
            output_tokens=50,
            thinking_tokens=10,
            total_tokens=160,
            latency_ms=250,
        )
        self.assertIsNotNone(rec)
        snap3 = ai_runtime_status.get_runtime_snapshot()
        self.assertEqual(snap3["active_count"], 0)
        self.assertEqual(snap3["last_completed"]["actual_model"], "deepseek-v4-pro")
        self.assertEqual(snap3["last_completed"]["total_tokens"], 160)
        self.assertTrue(snap3["last_completed"]["is_fallback"])

        # No-op on unknown call_id
        ai_runtime_status.mark_ai_call_fallback("unknown-id", "OpenAI", "gpt-4o", "x")
        self.assertIsNone(ai_runtime_status.finish_ai_call("unknown-id"))

        # 2. Concurrent ThreadPoolExecutor calls + 15-item cap
        ai_runtime_status.clear_runtime_status()

        def _worker(idx: int):
            w_cid = ai_runtime_status.begin_ai_call(
                task_tier="extraction",
                task_label=f"Task-{idx}",
                provider="Google API",
                requested_model="gemini-3.8-flash",
                current_model="gemini-3.8-flash",
            )
            time.sleep(0.01)
            ai_runtime_status.finish_ai_call(
                w_cid,
                provider="Google API",
                actual_model="gemini-3.8-flash",
                status="success",
                total_tokens=10 + idx,
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_worker, i) for i in range(25)]
            for f in futs:
                f.result()

        snap_after = ai_runtime_status.get_runtime_snapshot()
        self.assertEqual(snap_after["active_count"], 0)
        self.assertEqual(len(snap_after["recent_session_calls"]), ai_runtime_status.RECENT_SESSION_CALLS_MAX)
        self.assertEqual(len(snap_after["recent_session_calls"]), 15)

    def test_call_ai_engine_sync_stream_parallel_and_error_cleanup(self):
        observed_active_during_call = []

        class FakeGoogleModels:
            def generate_content(self, model, contents, config):
                snap = ai_runtime_status.get_runtime_snapshot()
                observed_active_during_call.append((model, snap["active_count"], snap["active_calls"][0]["task_label"]))
                if model == "gemini-4-neon":
                    raise RuntimeError("429 RESOURCE_EXHAUSTED")
                return SimpleNamespace(
                    text='{"ok": true}',
                    candidates=[],
                    usage_metadata=SimpleNamespace(
                        prompt_token_count=120,
                        cached_content_token_count=20,
                        candidates_token_count=30,
                        thoughts_token_count=5,
                        total_token_count=155,
                    ),
                )

            def generate_content_stream(self, model, contents, config):
                return iter([
                    SimpleNamespace(text="chunk1 ", candidates=[], usage_metadata=None),
                    SimpleNamespace(
                        text="chunk2",
                        candidates=[],
                        usage_metadata=SimpleNamespace(
                            prompt_token_count=40,
                            cached_content_token_count=0,
                            candidates_token_count=10,
                            thoughts_token_count=0,
                            total_token_count=50,
                        ),
                    ),
                ])

        fake_client = SimpleNamespace(models=FakeGoogleModels(), files=MagicMock(), caches=MagicMock())

        # 1. Sync fallback updates realtime status & finishes clean
        with patch("core.ai_handler.get_active_keys", return_value=["GK-1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            out = ai_handler.call_ai_engine(
                "sys", "usr", "Google API", "gemini-4-neon",
                task_tier="reasoning",
                task_label="Đối chiếu pháp quy TCNL",
            )
        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(len(observed_active_during_call), 2)
        self.assertEqual(observed_active_during_call[0][2], "Đối chiếu pháp quy TCNL")

        snap = ai_runtime_status.get_runtime_snapshot()
        self.assertEqual(snap["active_count"], 0)
        self.assertEqual(snap["last_completed"]["actual_model"], "gemini-3.1-pro-preview")
        self.assertTrue(snap["last_completed"]["is_fallback"])
        self.assertEqual(snap["last_completed"]["total_tokens"], 155)

        # 2. Upfront missing-key error in sync & stream calls must NOT orphan active_calls
        empty_ak = os.path.join(self.tmp.name, "empty_api_key.json")
        with open(empty_ak, "w", encoding="utf-8") as f:
            json.dump({"last_cleared_month": "2026-12", "keys": []}, f)
        with patch.object(key_manager, "API_KEY_FILE", empty_ak):
            with self.assertRaises(Exception):
                ai_handler.call_ai_engine(
                    "sys", "usr", "Google API", "gemini-4-neon",
                    task_tier="reasoning",
                    task_label="Lỗi thiếu key",
                )
            snap_err = ai_runtime_status.get_runtime_snapshot()
            self.assertEqual(snap_err["active_count"], 0)
            self.assertEqual(snap_err["last_completed"]["status"], "error")
            self.assertEqual(snap_err["last_completed"]["task_label"], "Lỗi thiếu key")

            # Stream missing-key error inside generator must also finish cleanly
            err_stream = ai_handler.call_ai_engine_stream(
                "sys", "usr", "Google API", "gemini-3.8-flash",
                task_tier="fast",
                task_label="Lỗi thiếu key stream",
            )
            self.assertEqual(ai_runtime_status.get_runtime_snapshot()["active_count"], 0)
            with self.assertRaises(Exception):
                next(err_stream)
            snap_stream_err = ai_runtime_status.get_runtime_snapshot()
            self.assertEqual(snap_stream_err["active_count"], 0)
            self.assertEqual(snap_stream_err["last_completed"]["status"], "error")
            self.assertEqual(snap_stream_err["last_completed"]["task_label"], "Lỗi thiếu key stream")

        # 3. Unconsumed stream generator must NOT leak into active_calls
        ai_runtime_status.clear_runtime_status()
        with patch("core.ai_handler.get_active_keys", return_value=["GK-1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            unconsumed_gen = ai_handler.call_ai_engine_stream(
                "sys", "usr", "Google API", "gemini-3.8-flash",
                task_tier="fast",
                task_label="Trợ lý AI",
            )
            self.assertEqual(ai_runtime_status.get_runtime_snapshot()["active_count"], 0)

            # Early close after 1 chunk records "cancelled" and leaves active_count == 0
            first_chunk = next(unconsumed_gen)
            self.assertEqual(first_chunk, "chunk1 ")
            self.assertEqual(ai_runtime_status.get_runtime_snapshot()["active_count"], 1)
            unconsumed_gen.close()

        snap_cancel = ai_runtime_status.get_runtime_snapshot()
        self.assertEqual(snap_cancel["active_count"], 0)
        self.assertEqual(snap_cancel["recent_session_calls"][0]["status"], "cancelled")
        self.assertEqual(snap_cancel["recent_session_calls"][0]["task_label"], "Trợ lý AI")

        # 4. Normal full stream consumption records success & tokens
        with patch("core.ai_handler.get_active_keys", return_value=["GK-1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            streamed = "".join(
                ai_handler.call_ai_engine_stream(
                    "sys", "usr", "Google API", "gemini-3.8-flash",
                    task_tier="fast",
                    task_label="Trợ lý AI",
                )
            )
        self.assertEqual(streamed, "chunk1 chunk2")
        snap_ok = ai_runtime_status.get_runtime_snapshot()
        self.assertEqual(snap_ok["active_count"], 0)
        self.assertEqual(snap_ok["last_completed"]["status"], "success")
        self.assertEqual(snap_ok["last_completed"]["total_tokens"], 50)

        # 5. Parallel forwards task_label
        with patch("core.ai_handler.get_active_keys", return_value=["GK-1"]), \
             patch("core.ai_handler._build_google_client", return_value=fake_client):
            res_list, errs = ai_handler.call_ai_engine_parallel(
                [
                    {
                        "index": 0,
                        "system_instruction": "sys",
                        "user_content": "usr",
                        "provider": "Google API",
                        "model": "gemini-3.8-flash",
                        "task_tier": "extraction",
                        "task_label": "Bóc tách chỉ tiêu HSNL",
                    }
                ],
                max_workers=1,
            )
        self.assertEqual(errs, {})
        self.assertEqual(res_list, ['{"ok": true}'])
        self.assertEqual(ai_runtime_status.get_runtime_snapshot()["last_completed"]["task_label"], "Bóc tách chỉ tiêu HSNL")

    def test_processing_modules_forward_vietnamese_task_labels(self):
        from core.processing import hsnl_extractor, tcnl_reconciler, tcnl_scanner

        captured_labels = []

        def fake_compat(*args, **kwargs):
            captured_labels.append(kwargs.get("task_label"))
            return "[]"

        with patch("core.processing.tcnl_scanner.call_ai_engine_compat", side_effect=fake_compat), \
             patch("core.processing.tcnl_scanner.prepare_file_for_ai", return_value=[]):
            tcnl_scanner.tcnl_scan_criteria_and_limits(None, "Dược điển", "Google API", "gemini-3.8-flash", ["k"], None, files_data=[{"data": "AA=="}])

        with patch("core.processing.tcnl_reconciler.call_ai_engine_compat", side_effect=fake_compat):
            tcnl_reconciler.tcnl_ai_semantic_reconciliation({"COA": [{"ten_chi_tieu": "pH", "gioi_han": "6"}]}, "Google API", "gemini-4-neon", ["k"], None)
            tcnl_reconciler.tcnl_generate_methods([], [{"ten": "pH", "gioi_han": "6"}], "Google API", "gemini-3.8-flash", ["k"], None)
            tcnl_reconciler.tcnl_extract_monograph_name(None, "Google API", "gemini-3.5-flash-lite", ["k"], None, files_data=[{"data": "AA=="}])

        with patch("core.processing.hsnl_extractor.call_ai_engine_compat", side_effect=fake_compat), \
             patch("core.processing.hsnl_extractor.prepare_file_for_ai", return_value=[{"data": "AA=="}]):
            hsnl_extractor.node_phase_1_scan_metadata([object()], "Google API", "gemini-3.8-flash", ["k"], None)
            hsnl_extractor.worker_task_deep_extract([], [], {"do_ph": "pH"}, "", "Google API", "gemini-3.8-flash", ["k"], None)

        self.assertIn("Quét chỉ tiêu TCNL", captured_labels)
        self.assertIn("Đối chiếu pháp quy TCNL", captured_labels)
        self.assertIn("Sinh phương pháp TCNL", captured_labels)
        self.assertIn("Nhận diện chuyên luận TCNL", captured_labels)
        self.assertIn("Quét thông tin HSNL", captured_labels)
        self.assertIn("Bóc tách chỉ tiêu HSNL", captured_labels)

    def test_render_realtime_ai_monitor_html_escapes_xss_and_all_states(self):
        # Idle
        idle_html = ui_theme.render_realtime_ai_monitor_html({"active_calls": [], "last_completed": None})
        self.assertIn("Chưa có lượt gọi AI trong phiên", idle_html)

        # Running with fallback & XSS payload
        running_html = ui_theme.render_realtime_ai_monitor_html({
            "active_calls": [
                {
                    "task_label": "<script>alert(1)</script>",
                    "provider": 'DeepSeek"x',
                    "current_provider": 'DeepSeek"x',
                    "current_model": "deepseek-v4-pro",
                    "requested_model": "gemini-4-neon",
                    "elapsed_s": 1.25,
                    "is_fallback": True,
                    "fallback_history": [
                        {
                            "from_provider": "Google API",
                            "from_model": "gemini-4-neon",
                            "to_provider": "DeepSeek",
                            "to_model": "deepseek-v4-pro",
                            "reason": "<img src=x onerror=alert(1)>",
                        }
                    ],
                }
            ],
            "last_completed": None,
        })
        self.assertNotIn("<script>", running_html)
        self.assertNotIn("<img", running_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", running_html)
        self.assertIn("Đã chuyển dự phòng", running_html)
        self.assertIn("Đang chạy:", running_html)

        # Done state
        done_html = ui_theme.render_realtime_ai_monitor_html({
            "active_calls": [],
            "last_completed": {
                "status": "success",
                "provider": "Google API",
                "actual_model": "gemini-4-neon",
                "total_tokens": 1234,
                "latency_ms": 1500,
                "task_label": "<b>Test</b>",
                "is_fallback": False,
            },
        })
        self.assertIn("Vừa chạy: Google API / gemini-4-neon", done_html)
        self.assertIn("1,234 tokens", done_html)
        self.assertIn("&lt;b&gt;Test&lt;/b&gt;", done_html)


# =====================================================================
# 3.10: Provider-Level API Key Management & Exact Routing Compliance
# =====================================================================
class TestPhase310ProviderKeysAndRouting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.api_path = os.path.join(self.tmp.name, "api_key.json")
        self.mc_path = os.path.join(self.tmp.name, "model_config.json")
        self.rt_path = os.path.join(self.tmp.name, "model_routing_config.json")
        with open(self.mc_path, "w", encoding="utf-8") as f:
            json.dump(key_manager.DEFAULT_MODELS, f)
        self.p_api = patch.object(key_manager, "API_KEY_FILE", self.api_path)
        self.p_mc = patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path)
        self.p_rt = patch.object(model_routing, "ROUTING_CONFIG_FILE", self.rt_path)
        self.p_api.start()
        self.p_mc.start()
        self.p_rt.start()

    def tearDown(self):
        self.p_rt.stop()
        self.p_mc.stop()
        self.p_api.stop()
        self.tmp.cleanup()

    def test_wildcard_and_legacy_keys_work_for_all_provider_models_and_priority(self):
        key_manager.save_api_keys({
            "last_cleared_month": "2026-12",
            "keys": [
                {"id": "1", "provider": "Google API", "model": "gemini-3.7-flash", "owner": "Chi Hue", "key_string": "KEY_LEGACY_37", "is_active": True},
                {"id": "2", "provider": "Google API", "model": "*", "owner": "Shared", "key_string": "KEY_WILD", "is_active": True},
                {"id": "3", "provider": "Google API", "model": "*", "owner": "Off", "key_string": "KEY_OFF", "is_active": False},
                {"id": "4", "provider": "DeepSeek", "model": "*", "owner": "DS", "key_string": "KEY_DS", "is_active": True},
            ],
        })

        self.assertTrue(key_manager.has_active_keys_for_provider("Google API"))
        self.assertTrue(key_manager.has_active_keys_for_provider("DeepSeek"))
        self.assertFalse(key_manager.has_active_keys_for_provider("OpenAI"))
        self.assertEqual(key_manager.get_active_providers(), {"Google API", "DeepSeek"})

        # For gemini-3.8-flash (alias of 3.7-flash), both wildcard and legacy match are in tier 1 and returned
        k_38 = key_manager.get_active_keys("Google API", "gemini-3.8-flash")
        self.assertEqual(set(k_38), {"KEY_LEGACY_37", "KEY_WILD"})
        self.assertNotIn("KEY_OFF", k_38)

        # For gemini-4-neon, wildcard key is prioritized first, followed by legacy key!
        k_neon = key_manager.get_active_keys("Google API", "gemini-4-neon")
        self.assertEqual(k_neon, ["KEY_WILD", "KEY_LEGACY_37"])

        # For gemma-4-31b-it, same provider keys also work seamlessly
        k_gemma = key_manager.get_active_keys("Google API", "gemma-4-31b-it")
        self.assertEqual(k_gemma, ["KEY_WILD", "KEY_LEGACY_37"])

    def test_legacy_single_google_key_resolves_exact_configured_primary(self):
        # Only a legacy gemini-3.7-flash key exists
        key_manager.save_api_keys({
            "last_cleared_month": "2026-12",
            "keys": [
                {"id": "1", "provider": "Google API", "model": "gemini-3.7-flash", "owner": "Chi Hue", "key_string": "KEY_LEGACY", "is_active": True},
            ],
        })
        self.assertEqual(key_manager.get_default_model_for_task("reasoning"), ("Google API", "gemini-4-neon"))
        self.assertEqual(
            key_manager.get_default_model_for_task("reasoning", provider_preference="Google API"),
            ("Google API", "gemini-4-neon"),
        )
        self.assertEqual(key_manager.get_default_model_for_task("extraction"), ("Google API", "gemini-4-hydrogen"))
        self.assertEqual(key_manager.get_default_model_for_task("fast"), ("Google API", "gemini-3.5-flash-lite"))

    def test_tab1_and_tab3_ui_provider_level_keys(self):
        key_manager.save_api_keys({
            "last_cleared_month": "2026-12",
            "keys": [
                {"id": "k1", "provider": "Google API", "model": "gemini-3.7-flash", "owner": "Chị Huệ", "key_string": "AIzaKeyHue", "is_active": True},
            ],
        })

        def run_mgr():
            import os
            import streamlit as st
            from unittest.mock import patch
            from core import key_manager as km, model_routing as mr, token_tracker as tt
            from ui_modules import ui_api_key

            td = st.session_state["_p310_td"]
            with patch.object(km, "API_KEY_FILE", os.path.join(td, "api_key.json")), \
                 patch.object(km, "MODEL_CONFIG_FILE", os.path.join(td, "model_config.json")), \
                 patch.object(mr, "ROUTING_CONFIG_FILE", os.path.join(td, "model_routing_config.json")), \
                 patch.object(tt, "TOKEN_USAGE_FILE", os.path.join(td, "token_usage.json")), \
                 patch("ui_modules.ui_api_key.updater.get_local_version", return_value={"commit_sha": "abc1234"}):
                ui_api_key._render_manager()

        at = AppTest.from_function(run_mgr)
        at.session_state["_p310_td"] = self.tmp.name
        at.run()
        self.assertFalse(at.exception, f"Unexpected AppTest exception: {at.exception}")

        # Tab 1: add_key_model removed, legacy key displayed as "Dùng cho mọi mô hình" without "gemini-3.7-flash"
        self.assertNotIn("add_key_model", [getattr(s, "key", None) for s in at.selectbox])
        exp_labels = [getattr(e, "label", "") for e in at.expander]
        self.assertTrue(any("Google API | Chị Huệ (Đang bật · Dùng cho mọi mô hình)" in lbl for lbl in exp_labels))
        self.assertFalse(any("gemini-3.7-flash" in lbl for lbl in exp_labels))

        # Tab 3: Google API tiers show 🟢 Có key even though stored key had legacy model name
        all_md = "\n".join(getattr(m, "value", "") for m in at.markdown)
        self.assertIn("🟢 Có key", all_md)


# =====================================================================
# 3.11: Remove Step 1 Model Dropdowns & Guarantee Configured Routing
# =====================================================================
class TestPhase311NoStep1ModelDropdownsAndLiveResolution(unittest.TestCase):
    def test_model_routing_never_imports_key_manager(self):
        mr_path = os.path.join(ROOT_DIR, "core", "model_routing.py")
        with open(mr_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=mr_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn("key_manager", alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn("key_manager", node.module)

    def test_resolve_task_execution_respects_active_providers_and_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            rt_path = os.path.join(tmpdir, "model_routing_config.json")
            cfg = model_routing.apply_preset("max_accuracy", config_path=rt_path)
            self.assertEqual(cfg["preset"], "max_accuracy")

            # With Google active -> picks Google primary
            ex_reason = model_routing.resolve_task_execution(
                "reasoning",
                active_providers={"Google API"},
                config_path=rt_path,
            )
            self.assertEqual(ex_reason["provider"], "Google API")
            self.assertEqual(ex_reason["model"], "gemini-4-carbon")
            self.assertEqual(ex_reason["thinking_level"], "high")
            self.assertEqual(ex_reason["preset"], "max_accuracy")

            # With only DeepSeek active -> cross-provider fallback default for reasoning
            ex_ds = model_routing.resolve_task_execution(
                "reasoning",
                active_providers={"DeepSeek"},
                config_path=rt_path,
            )
            self.assertEqual(ex_ds["provider"], "DeepSeek")
            self.assertEqual(ex_ds["model"], "deepseek-v4-pro")

            # Empty active_providers -> still resolves configured primary cleanly (max_accuracy fast = gemini-3.8-flash; balanced fast = gemini-3.5-flash-lite)
            ex_empty = model_routing.resolve_task_execution(
                "fast",
                active_providers=set(),
                config_path=rt_path,
            )
            self.assertEqual(ex_empty["provider"], "Google API")
            self.assertEqual(ex_empty["model"], "gemini-3.8-flash")

            rt_bal_path = os.path.join(tmpdir, "balanced_routing.json")
            ex_bal_fast = model_routing.resolve_task_execution(
                "fast",
                active_providers=set(),
                config_path=rt_bal_path,
            )
            self.assertEqual(ex_bal_fast["provider"], "Google API")
            self.assertEqual(ex_bal_fast["model"], "gemini-3.5-flash-lite")

    def test_step1_and_forms_have_zero_model_dropdowns_and_render_overview_card(self):
        def run_ho_so():
            from ui_modules import ui_ho_so
            ui_ho_so.render_ho_so()

        def run_tcnl():
            from ui_modules import ui_tcnl
            ui_tcnl.render_tcnl()

        def run_reagent():
            from unittest.mock import patch
            from ui_modules import ui_reagent
            with patch("ui_modules.ui_reagent.load_reagent_lib", return_value={}):
                ui_reagent.render_reagent_library()

        def run_sop():
            from unittest.mock import patch
            from ui_modules import ui_sop_library
            with patch("ui_modules.ui_sop_library.load_sop_lib", return_value={}):
                ui_sop_library.render_sop_library()

        with tempfile.TemporaryDirectory() as tmpdir:
            ak_path = os.path.join(tmpdir, "api_key.json")
            rt_path = os.path.join(tmpdir, "model_routing_config.json")
            with open(ak_path, "w", encoding="utf-8") as f:
                json.dump({"last_cleared_month": "2026-12", "keys": []}, f)
            model_routing.save_routing_config(model_routing.default_routing_config(), rt_path)

            with patch.object(key_manager, "API_KEY_FILE", ak_path), \
                 patch.object(model_routing, "ROUTING_CONFIG_FILE", rt_path):
                for label, fn in [
                    ("ui_ho_so", run_ho_so),
                    ("ui_tcnl", run_tcnl),
                    ("ui_reagent", run_reagent),
                    ("ui_sop_library", run_sop),
                ]:
                    at = AppTest.from_function(fn)
                    at.run()
                    self.assertFalse(at.exception, f"{label} crashed: {at.exception}")
                    sb_keys = [getattr(sb, "key", None) for sb in at.selectbox]
                    for forbidden in (
                        "ho_so_p2", "ho_so_m2", "ho_so_p3", "ho_so_m3",
                        "ho_so_draft_p3", "ho_so_draft_m3",
                        "tcnl_p2", "tcnl_m2", "tcnl_p3", "tcnl_m3",
                        "tcnl_draft_p3", "tcnl_draft_m3",
                        "rg_ai_p", "rg_ai_m",
                    ):
                        self.assertNotIn(forbidden, sb_keys, f"Manual dropdown {forbidden} found in {label}")
                    all_md = "\n".join(getattr(m, "value", "") for m in at.markdown)
                    self.assertIn("Preset hiện hành", all_md, f"Routing overview card missing in {label}")
                    self.assertNotIn("AI Scanner", all_md)
                    self.assertNotIn("AI Method", all_md)

    def test_sop_callbacks_and_ui_source_resolve_tiers_dynamically(self):
        from ui_modules import ui_sop_library

        state = _AttrSessionState({
            "edit_sop_name_s1": "Độ pH",
            "edit_sop_content_s1": "Đo pH dung dịch",
            "add_sop_name": "Độ ẩm",
            "add_sop_content": "Sấy ở 105°C",
        })
        seen_calls = []

        def fake_trans(text, provider, model, ctx, **kwargs):
            seen_calls.append((provider, model, kwargs.get("task_label"), kwargs.get("thinking_level")))
            return f"BI:{text}"

        with tempfile.TemporaryDirectory() as tmpdir:
            rt_path = os.path.join(tmpdir, "model_routing_config.json")
            cfg = model_routing.default_routing_config()
            cfg["tiers"]["fast"]["primary"] = {"provider": "DeepSeek", "model": "deepseek-flash"}
            model_routing.save_routing_config(cfg, rt_path)

            with patch.object(ui_sop_library.st, "session_state", state), \
                 patch("ui_modules.ui_sop_library.get_active_providers", return_value={"DeepSeek"}), \
                 patch.object(model_routing, "ROUTING_CONFIG_FILE", rt_path), \
                 patch("ui_modules.ui_sop_library.translate_text_to_bilingual", side_effect=fake_trans):
                ui_sop_library.translate_edit_sop_callback("s1")
                ui_sop_library.translate_add_sop_callback()

        self.assertEqual(len(seen_calls), 4)
        for prov, mod, lbl, _tl in seen_calls:
            self.assertEqual((prov, mod, lbl), ("DeepSeek", "deepseek-flash", "Dịch thuật"))

        # Verify ui_ho_so & ui_tcnl resolve tiers dynamically via resolve_task_execution
        for rel in ("ui_ho_so.py", "ui_tcnl.py"):
            with open(os.path.join(ROOT_DIR, "ui_modules", rel), "r", encoding="utf-8") as f:
                src = f.read()
            self.assertIn('resolve_task_execution("extraction"', src)
            self.assertIn('resolve_task_execution("fast"', src)
            self.assertNotIn("ho_so_draft_p3", src)
            self.assertNotIn("tcnl_draft_p3", src)
        with open(os.path.join(ROOT_DIR, "ui_modules", "ui_ho_so.py"), "r", encoding="utf-8") as f:
            self.assertIn('resolve_task_execution("reasoning"', f.read())


# =====================================================================
# 3.12: Auto-Deploy & Auto-Reload on GitHub Update
# =====================================================================
class TestPhase312AutoDeployAndReload(unittest.TestCase):
    def test_run_app_sets_supervised_env_polls_both_flags_05s_and_opens_browser_once(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_run_app_py = os.path.join(tmpdir, "run_app.py")
            alt_restart = os.path.join(tmpdir, ".restart_flag")
            shutdown_file = os.path.join(tmpdir, "shutdown.txt")

            popen_envs = []
            sleep_calls = []
            cycle = {"n": 0}

            def fake_popen(*args, **kwargs):
                cycle["n"] += 1
                popen_envs.append(dict(kwargs.get("env") or {}))
                p = MagicMock()
                p.poll.return_value = None
                if cycle["n"] == 1:
                    with open(alt_restart, "w", encoding="utf-8") as f:
                        f.write("restart")
                else:
                    with open(shutdown_file, "w", encoding="utf-8") as f:
                        f.write("shutdown")
                return p

            with patch.object(run_app, "__file__", fake_run_app_py), \
                 patch("run_app.is_port_in_use", side_effect=[False, True]), \
                 patch("run_app.wait_for_port_open", return_value=True), \
                 patch("run_app.wait_for_port_close", return_value=True) as mock_wait_close, \
                 patch("run_app.subprocess.Popen", side_effect=fake_popen), \
                 patch("run_app.webbrowser.open") as mock_browser, \
                 patch("run_app.time.sleep", side_effect=lambda s: sleep_calls.append(s)):
                with self.assertRaises(SystemExit) as ctx:
                    run_app.main(no_dialog=True)

            self.assertEqual(ctx.exception.code, 0)
            self.assertEqual(cycle["n"], 2)
            self.assertEqual(popen_envs[0].get("QC_AI_SUPERVISED"), "1")
            self.assertEqual(popen_envs[1].get("QC_AI_SUPERVISED"), "1")
            mock_browser.assert_called_once()
            mock_wait_close.assert_called_once()

        # Verify source loop interval is 0.5s
        with open(os.path.join(ROOT_DIR, "run_app.py"), "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn("time.sleep(0.5)", src)

    def test_trigger_restart_supervised_and_unsupervised_respawn_mocked(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # 1. Supervised mode -> writes restart.txt, never calls Popen or _schedule_process_exit
            with patch.dict(os.environ, {"QC_AI_SUPERVISED": "1"}, clear=False), \
                 patch("core.updater.subprocess.Popen") as mock_popen, \
                 patch("core.updater._schedule_process_exit") as mock_exit:
                res_sup = updater.trigger_restart(base_dir=tmpdir, target_sha="sha1234")

            self.assertTrue(res_sup["ok"])
            self.assertEqual(res_sup["mode"], "supervised")
            self.assertEqual(res_sup["target_sha"], "sha1234")
            mock_popen.assert_not_called()
            mock_exit.assert_not_called()
            with open(os.path.join(tmpdir, "restart.txt"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "restart")

            # 2. Unsupervised Streamlit mode -> detached Popen + mocked _schedule_process_exit (never kills test runner!)
            env_clean = {k: v for k, v in os.environ.items() if k not in ("QC_AI_SUPERVISED", "QC_AI_FORCE_UNSUPERVISED_RESPAWN")}
            env_clean["QC_AI_PORT"] = "2909"
            env_clean["QC_AI_BIND_ADDRESS"] = "127.0.0.1"
            with patch.dict(os.environ, env_clean, clear=True), \
                 patch("core.updater._is_running_under_streamlit", return_value=True), \
                 patch("core.updater.subprocess.Popen") as mock_popen_unsup, \
                 patch("core.updater._schedule_process_exit") as mock_exit_unsup:
                res_unsup = updater.trigger_restart(base_dir=tmpdir, target_sha="sha5678", auto_respawn_if_unsupervised=True)

            self.assertTrue(res_unsup["ok"])
            self.assertEqual(res_unsup["mode"], "unsupervised_respawn")
            self.assertEqual(res_unsup["target_sha"], "sha5678")
            mock_popen_unsup.assert_called_once()
            cmd = mock_popen_unsup.call_args[0][0]
            self.assertEqual(cmd[1], "-c")
            self.assertEqual(cmd[3], os.path.abspath(tmpdir))
            self.assertEqual(cmd[4], "2909")
            self.assertEqual(cmd[5], "127.0.0.1")
            mock_exit_unsup.assert_called_once_with(delay=1.0)

    def test_render_update_reload_html_polling_and_escaping(self):
        html_out = ui_theme.render_update_reload_html("<script>x</script>", target_sha="abcdef012345")
        self.assertNotIn("<script>x</script>", html_out)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", html_out)
        self.assertIn("abcdef0", html_out)
        self.assertIn("/_stcore/health", html_out)
        self.assertIn("sawDown", html_out)
        self.assertIn("FALLBACK_MS = 6000", html_out)
        self.assertIn("if (sawDown || nowElapsed >= FALLBACK_MS)", html_out)
        self.assertIn(".location.reload()", html_out)


# =====================================================================
# 3.13: Proactive New-Version Notification Across All Running Machines
# =====================================================================
class TestPhase313ProactiveUpdateNotification(unittest.TestCase):
    def setUp(self):
        self.tmp1 = tempfile.TemporaryDirectory()
        self.tmp2 = tempfile.TemporaryDirectory()
        self.dir1 = self.tmp1.name
        self.dir2 = self.tmp2.name

    def tearDown(self):
        with updater._BG_CHECK_LOCK:
            updater._BG_CHECK_RESULTS.pop(os.path.abspath(self.dir1), None)
            updater._BG_CHECK_RESULTS.pop(os.path.abspath(self.dir2), None)
            updater._BG_CHECK_IN_FLIGHT.discard(os.path.abspath(self.dir1))
            updater._BG_CHECK_IN_FLIGHT.discard(os.path.abspath(self.dir2))
        self.tmp1.cleanup()
        self.tmp2.cleanup()

    def _seed_ver(self, d: str, sha: str):
        with open(os.path.join(d, updater.VERSION_FILE), "w", encoding="utf-8") as f:
            json.dump({"commit_sha": sha, "commit_message": "local", "commit_date": ""}, f)

    def test_nonblocking_status_never_blocks_cache_and_flips_after_update(self):
        local_sha = "1111111111111111111111111111111111111111"
        remote_sha = "2222222222222222222222222222222222222222"
        self._seed_ver(self.dir1, local_sha)

        # 1. Missing cache: calling thread must NOT execute requests.get or subprocess.run
        with patch("core.updater.requests.get", side_effect=AssertionError("sync network forbidden")), \
             patch("core.updater.subprocess.run", side_effect=AssertionError("sync git forbidden")), \
             patch("core.updater.start_background_update_check", return_value=True) as mock_bg:
            st0 = updater.get_update_status_nonblocking(check_interval_seconds=1800, base_dir=self.dir1)

        self.assertTrue(st0["ok"])
        self.assertFalse(st0["has_update"])
        mock_bg.assert_called_once()

        # 2. Fresh cache with newer remote_sha returns has_update=True immediately without spawning bg check
        with open(os.path.join(self.dir1, updater.UPDATER_CACHE_FILE), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "last_checked_at": time.time(),
                    "remote_sha": remote_sha,
                    "remote_short_sha": remote_sha[:7],
                    "commit_message": "Release 2",
                    "commit_date": "2026-12-09T10:00:00Z",
                    "author": "Dev",
                    "source": "github_api",
                },
                f,
            )

        with patch("core.updater.requests.get", side_effect=AssertionError("sync network forbidden")), \
             patch("core.updater.start_background_update_check") as mock_bg2:
            st1 = updater.get_update_status_nonblocking(check_interval_seconds=1800, base_dir=self.dir1)
        self.assertTrue(st1["ok"])
        self.assertTrue(st1["has_update"])
        self.assertEqual(st1["remote_sha"], remote_sha)
        mock_bg2.assert_not_called()

        # 3. Same local_sha == remote_sha flips has_update -> False immediately
        self._seed_ver(self.dir1, remote_sha)
        st2 = updater.get_update_status_nonblocking(check_interval_seconds=1800, base_dir=self.dir1)
        self.assertFalse(st2["has_update"])

        # 4. apply_update_from_archive_bytes purges _BG_CHECK_RESULTS and flips has_update -> False
        import io
        import zipfile
        with updater._BG_CHECK_LOCK:
            updater._BG_CHECK_RESULTS[os.path.abspath(self.dir2)] = {
                "ok": True,
                "has_update": True,
                "remote_sha": "sha_new_zip",
                "_checked_at": time.time(),
            }
        self._seed_ver(self.dir2, "sha_old_zip")
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("repo-main/hello.py", "X = 1\n")
        res_apply = updater.apply_update_from_archive_bytes(
            zip_bytes=zbuf.getvalue(),
            remote_info={"remote_sha": "sha_new_zip", "commit_message": "zip", "commit_date": "2026-12-09"},
            base_dir=self.dir2,
            install_deps=False,
        )
        self.assertTrue(res_apply["ok"])
        with updater._BG_CHECK_LOCK:
            self.assertNotIn(os.path.abspath(self.dir2), updater._BG_CHECK_RESULTS)
        with patch("core.updater.start_background_update_check", return_value=False):
            st_after_zip = updater.get_update_status_nonblocking(check_interval_seconds=1800, base_dir=self.dir2)
        self.assertFalse(st_after_zip["has_update"])

    def test_background_check_isolation_per_base_dir_and_exception_cleanup(self):
        self._seed_ver(self.dir1, "aaaa")
        self._seed_ver(self.dir2, "bbbb")

        done_evt = threading.Event()

        def fake_check(base_dir=updater.BASE_DIR, timeout=8, force=False, cache_ttl=1800):
            if os.path.abspath(base_dir) == os.path.abspath(self.dir1):
                done_evt.set()
                return {
                    "ok": True,
                    "has_update": True,
                    "remote_sha": "remote_dir1_sha",
                    "remote_short_sha": "remote_",
                    "commit_message": "Dir1 Update",
                    "commit_date": "2026-12-09",
                    "author": "QA",
                    "source": "github_api",
                }
            raise RuntimeError("boom dir2")

        with patch("core.updater.check_for_updates", side_effect=fake_check):
            started1 = updater.start_background_update_check(base_dir=self.dir1, cache_ttl=1800)
            started2 = updater.start_background_update_check(base_dir=self.dir2, cache_ttl=1800)
            self.assertTrue(started1)
            self.assertTrue(started2)
            self.assertTrue(done_evt.wait(timeout=3.0))
            # Give worker threads brief moment to finish finally blocks
            deadline = time.time() + 3.0
            while time.time() < deadline:
                with updater._BG_CHECK_LOCK:
                    if not (
                        os.path.abspath(self.dir1) in updater._BG_CHECK_IN_FLIGHT
                        or os.path.abspath(self.dir2) in updater._BG_CHECK_IN_FLIGHT
                    ):
                        break
                time.sleep(0.02)

        with updater._BG_CHECK_LOCK:
            self.assertNotIn(os.path.abspath(self.dir1), updater._BG_CHECK_IN_FLIGHT)
            self.assertNotIn(os.path.abspath(self.dir2), updater._BG_CHECK_IN_FLIGHT)

        st1 = updater.get_update_status_nonblocking(check_interval_seconds=1800, base_dir=self.dir1)
        st2 = updater.get_update_status_nonblocking(check_interval_seconds=1800, base_dir=self.dir2)
        self.assertTrue(st1["has_update"])
        self.assertEqual(st1["remote_sha"], "remote_dir1_sha")
        self.assertFalse(st2["has_update"])

    def test_main_banner_toast_dismiss_and_reappear_on_newer_sha(self):
        def run_banner_app():
            import streamlit as st
            from unittest.mock import patch

            upd_payload = st.session_state["_test_upd_payload"]
            with patch(
                "core.updater.get_update_status_nonblocking",
                return_value={"ok": True, "has_update": False},
            ):
                import main
            with patch("main.updater.get_update_status_nonblocking", return_value=upd_payload):
                main._render_global_update_banner()

        upd_v1 = {
            "ok": True,
            "has_update": True,
            "local_sha": "1111111111",
            "remote_sha": "2222222222",
            "remote_short_sha": "2222222",
            "commit_message": "Feature v1",
            "commit_date": "2026-12-09",
            "author": "Dev",
        }
        upd_v2 = {
            "ok": True,
            "has_update": True,
            "local_sha": "1111111111",
            "remote_sha": "3333333333",
            "remote_short_sha": "3333333",
            "commit_message": "Feature v2",
            "commit_date": "2026-12-09",
            "author": "Dev",
        }

        at = AppTest.from_function(run_banner_app)
        at.session_state["_test_upd_payload"] = upd_v1
        at.run()
        self.assertFalse(at.exception, f"Banner crashed: {at.exception}")
        self.assertEqual(len(at.toast), 1)
        self.assertIn("2222222", at.toast[0].value)
        md_v1 = "\n".join(getattr(m, "value", "") for m in at.markdown)
        self.assertIn("Feature v1", md_v1)

        # Clicking "Để sau" hides banner for sha_v1
        at.button(key="global_dismiss_upd_btn").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["dismissed_update_sha"], "2222222222")
        md_dismissed = "\n".join(getattr(m, "value", "") for m in at.markdown)
        self.assertNotIn("Feature v1", md_dismissed)

        # Re-running with same v1 stays hidden; switching to newer v2 reappears + fires 1 toast
        at.session_state["_test_upd_payload"] = upd_v2
        at.run()
        self.assertFalse(at.exception)
        md_v2 = "\n".join(getattr(m, "value", "") for m in at.markdown)
        self.assertIn("Feature v2", md_v2)
        self.assertEqual(len(at.toast), 1)
        self.assertIn("3333333", at.toast[0].value)

    def test_main_sidebar_reconcile_update_info_and_apply_button_contract(self):
        with open(os.path.join(ROOT_DIR, "main.py"), "r", encoding="utf-8") as f:
            main_src = f.read()
        self.assertIn('@st.fragment(run_every="2s")', main_src)
        self.assertIn('@st.fragment(run_every="30m")', main_src)
        self.assertIn("global_apply_upd_btn", main_src)
        self.assertIn("global_dismiss_upd_btn", main_src)
        self.assertIn("updater.trigger_restart(", main_src)
        self.assertIn("render_update_reload_html(", main_src)


if __name__ == "__main__":
    unittest.main()

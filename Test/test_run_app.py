# -*- coding: utf-8 -*-
"""
Offline Tests for run_app.py (Phase 2 - 2.3: OPS-010, OPS-013, OPS-016, OPS-018, OPS-023).
100% offline using TemporaryDirectory(), mocked subprocess/socket/MessageBoxW;
never mutates live streamlit_run.log or spawns a real Streamlit server.
"""

import ast
import os
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import run_app

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestRunAppResilience(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_log_rotation_above_2mb_creates_backups_1_to_3(self):
        log_path = os.path.join(self.root, "streamlit_run.log")

        # 1. Below or equal to max_bytes -> no rotation
        with open(log_path, "wb") as f:
            f.write(b"a" * 1024)
        self.assertFalse(run_app.rotate_log_if_needed(log_path, max_bytes=2048, backup_count=3))
        self.assertTrue(os.path.isfile(log_path))
        self.assertFalse(os.path.exists(f"{log_path}.1"))

        # 2. Above max_bytes across 4 cycles -> keeps .log.1 .. .log.3 and drops oldest
        for cycle in range(1, 5):
            with open(log_path, "wb") as f:
                f.write(f"CYCLE-{cycle}-".encode("ascii") + b"X" * 2100)
            rotated = run_app.rotate_log_if_needed(log_path, max_bytes=2048, backup_count=3)
            self.assertTrue(rotated)
            self.assertFalse(os.path.exists(log_path))

        for idx in (1, 2, 3):
            self.assertTrue(os.path.isfile(f"{log_path}.{idx}"))
        self.assertFalse(os.path.exists(f"{log_path}.4"))

        with open(f"{log_path}.1", "rb") as f1:
            self.assertTrue(f1.read(16).startswith(b"CYCLE-4-"))
        with open(f"{log_path}.2", "rb") as f2:
            self.assertTrue(f2.read(16).startswith(b"CYCLE-3-"))
        with open(f"{log_path}.3", "rb") as f3:
            self.assertTrue(f3.read(16).startswith(b"CYCLE-2-"))

    def test_default_rotation_threshold_is_2mb_and_3_backups(self):
        self.assertEqual(run_app.MAX_LOG_BYTES, 2 * 1024 * 1024)
        self.assertEqual(run_app.LOG_BACKUP_COUNT, 3)

    def test_pending_pip_install_flag_executes_and_removes_on_zero_retains_on_failure(self):
        flag_path = os.path.join(self.root, "pending_pip_install.flag")
        req_path = os.path.join(self.root, "requirements.txt")
        log_path = os.path.join(self.root, "streamlit_run.log")
        with open(req_path, "w", encoding="utf-8") as f:
            f.write("requests~=2.34.2\n")

        # 1. Non-zero returncode -> flag retained
        with open(flag_path, "w", encoding="utf-8") as f:
            f.write('{"returncode": 1}')

        fail_proc = MagicMock(returncode=1, stdout="", stderr="lock error")
        with patch("run_app.subprocess.run", return_value=fail_proc) as mock_run:
            ok_fail = run_app.process_pending_pip_install(self.root, log_path=log_path)

        self.assertFalse(ok_fail)
        self.assertTrue(os.path.isfile(flag_path), "Flag must remain when deferred pip install fails")
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd[-3:], ["install", "-r", req_path])

        # 2. Returncode 0 -> flag removed and output logged
        ok_proc = MagicMock(returncode=0, stdout="Successfully installed", stderr="")
        with patch("run_app.subprocess.run", return_value=ok_proc):
            ok_pass = run_app.process_pending_pip_install(self.root, log_path=log_path)

        self.assertTrue(ok_pass)
        self.assertFalse(os.path.exists(flag_path), "Flag must be deleted on rc == 0")
        with open(log_path, "r", encoding="utf-8") as lf:
            self.assertIn("Successfully installed", lf.read())

    def test_wait_for_port_open_and_close_polling(self):
        import inspect
        sig_open = inspect.signature(run_app.wait_for_port_open)
        self.assertLessEqual(sig_open.parameters["timeout"].default, 20.0)

        # Port opens on 3rd poll
        with patch("run_app.is_port_in_use", side_effect=[False, False, True]), \
             patch("run_app.time.sleep"):
            self.assertTrue(run_app.wait_for_port_open(2903, timeout=20.0, poll_interval=0.01))

        # Early process exit aborts port wait immediately
        exited_proc = MagicMock()
        exited_proc.poll.return_value = 1
        with patch("run_app.is_port_in_use", return_value=False), \
             patch("run_app.time.sleep"):
            self.assertFalse(run_app.wait_for_port_open(2903, timeout=20.0, poll_interval=0.01, proc=exited_proc))

        # Port closes on 2nd poll
        with patch("run_app.is_port_in_use", side_effect=[True, False]), \
             patch("run_app.time.sleep"):
            self.assertTrue(run_app.wait_for_port_close(2903, timeout=15.0, poll_interval=0.01))

        # Port close timeout returns False
        with patch("run_app.is_port_in_use", return_value=True), \
             patch("run_app.time.monotonic", side_effect=[0.0, 0.5, 20.0]), \
             patch("run_app.time.sleep"):
            self.assertFalse(run_app.wait_for_port_close(2903, timeout=15.0, poll_interval=0.01))

    def test_show_error_dialog_suppressed_under_env_and_invoked_on_early_exit(self):
        fake_msgbox = MagicMock()
        fake_user32 = MagicMock(MessageBoxW=fake_msgbox)

        # 1. Suppressed when QC_AI_NO_DIALOG=1
        with patch.dict(os.environ, {"QC_AI_NO_DIALOG": "1"}), \
             patch.object(run_app.ctypes, "windll", MagicMock(user32=fake_user32), create=True):
            run_app.show_error_dialog("Title", "Body")
        fake_msgbox.assert_not_called()

        # 2. Invoked when QC_AI_NO_DIALOG != 1 and force_no_dialog=False
        with patch.dict(os.environ, {"QC_AI_NO_DIALOG": "0"}), \
             patch.object(run_app.ctypes, "windll", MagicMock(user32=fake_user32), create=True):
            run_app.show_error_dialog("Title", "Body", force_no_dialog=False)
        if os.name == "nt":
            fake_msgbox.assert_called_once()

    def test_main_closes_log_file_in_finally_and_shows_dialog_on_early_nonzero_exit(self):
        fake_run_app_py = os.path.join(self.root, "run_app.py")
        log_path = os.path.join(self.root, "streamlit_run.log")

        proc_mock = MagicMock()
        proc_mock.poll.return_value = 2

        with patch.object(run_app, "__file__", fake_run_app_py), \
             patch("run_app.is_port_in_use", return_value=False), \
             patch("run_app.wait_for_port_open", return_value=False), \
             patch("run_app.subprocess.Popen", return_value=proc_mock), \
             patch("run_app.show_error_dialog") as mock_dlg, \
             patch("run_app.webbrowser.open"):
            with self.assertRaises(SystemExit) as ctx:
                run_app.main(no_dialog=False)

        self.assertEqual(ctx.exception.code, 2)
        mock_dlg.assert_called_once()
        self.assertTrue(os.path.isfile(log_path))
        # Verify log_file handle was closed in finally (file can be reopened/deleted on Windows)
        os.remove(log_path)
        self.assertFalse(os.path.exists(log_path))

    def test_main_runs_pending_pip_and_rotates_log_across_restart_cycle(self):
        fake_run_app_py = os.path.join(self.root, "run_app.py")
        log_path = os.path.join(self.root, "streamlit_run.log")
        restart_file = os.path.join(self.root, "restart.txt")
        shutdown_file = os.path.join(self.root, "shutdown.txt")
        flag_path = os.path.join(self.root, "pending_pip_install.flag")
        req_path = os.path.join(self.root, "requirements.txt")

        with open(req_path, "w", encoding="utf-8") as f:
            f.write("requests~=2.34.2\n")
        with open(flag_path, "w", encoding="utf-8") as f:
            f.write("{}")
        with open(log_path, "wb") as f:
            f.write(b"Z" * (run_app.MAX_LOG_BYTES + 100))

        # Cycle 1: restart.txt triggers break & closes log_file; Cycle 2: shutdown.txt exits 0
        with open(restart_file, "w", encoding="utf-8") as f:
            f.write("restart")

        # Note: main() cleans stale restart_file/shutdown_file before loop, so inject them via Popen side_effect
        cycle = {"n": 0}

        def fake_popen(*args, **kwargs):
            cycle["n"] += 1
            p = MagicMock()
            p.poll.return_value = None
            if cycle["n"] == 1:
                with open(restart_file, "w", encoding="utf-8") as f:
                    f.write("restart")
            else:
                with open(shutdown_file, "w", encoding="utf-8") as f:
                    f.write("shutdown")
            return p

        with patch.object(run_app, "__file__", fake_run_app_py), \
             patch("run_app.is_port_in_use", side_effect=[False, True, False, True]), \
             patch("run_app.wait_for_port_open", return_value=True), \
             patch("run_app.wait_for_port_close", return_value=True), \
             patch("run_app.subprocess.run", return_value=MagicMock(returncode=0, stdout="ok", stderr="")) as mock_pip, \
             patch("run_app.subprocess.Popen", side_effect=fake_popen), \
             patch("run_app.webbrowser.open"), \
             patch("run_app.time.sleep"):
            with self.assertRaises(SystemExit) as ctx:
                run_app.main(no_dialog=True)

        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(cycle["n"], 2)
        mock_pip.assert_called_once()
        self.assertFalse(os.path.exists(flag_path))
        self.assertTrue(os.path.isfile(f"{log_path}.1"))
        # log_file handle must be closed after SystemExit
        os.remove(log_path)
        self.assertFalse(os.path.exists(log_path))

    def test_zero_bare_except_or_silent_pass_in_run_app(self):
        path = os.path.join(ROOT_DIR, "run_app.py")
        with open(path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
        bare = []
        silent = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    bare.append(node.lineno)
                elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    silent.append(node.lineno)
        self.assertEqual(bare, [], f"Bare except in run_app.py: {bare}")
        self.assertEqual(silent, [], f"Silent except:pass in run_app.py: {silent}")


if __name__ == "__main__":
    unittest.main()

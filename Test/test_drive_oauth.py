import ast
import json
import os
import socket
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from google.auth.exceptions import RefreshError

from core import drive_manager


class TestDriveConfigAndPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolve_drive_path_relative_and_stale_foreign_paths(self):
        self.assertEqual(drive_manager.resolve_drive_path("", base_dir=self.root), "")

        # Relative path resolves against arbitrary base_dir
        rel = drive_manager.resolve_drive_path("drive/client_secret_a.json", base_dir=self.root)
        self.assertEqual(rel, os.path.abspath(os.path.join(self.root, "drive", "client_secret_a.json")))

        # Stale foreign path recovers to <base_dir>/drive/<basename> when present
        drive_dir = os.path.join(self.root, "drive")
        os.makedirs(drive_dir, exist_ok=True)
        local_creds = os.path.join(drive_dir, "client_secret_dev1.json")
        with open(local_creds, "w", encoding="utf-8") as f:
            f.write("{}")

        resolved = drive_manager.resolve_drive_path(
            r"Z:\ForeignPC\OldFolder\client_secret_dev1.json",
            base_dir=self.root,
        )
        self.assertEqual(resolved, os.path.abspath(local_creds))

        # Stale foreign path also recovers to <base_dir>/<basename> if present at root
        root_tok = os.path.join(self.root, "legacy_token.json")
        with open(root_tok, "w", encoding="utf-8") as f:
            f.write("{}")
        resolved_root = drive_manager.resolve_drive_path(
            r"Z:\ForeignPC\legacy_token.json",
            base_dir=self.root,
        )
        self.assertEqual(resolved_root, os.path.abspath(root_tok))

    def test_load_and_save_drive_config_relative_legacy_hash_and_corrupt_backup(self):
        # Fresh config creation defaults token_file to drive/drive_token.json
        cfg = drive_manager.load_drive_config(base_dir=self.root)
        self.assertEqual(cfg["token_file"], "drive/drive_token.json")
        self.assertTrue(os.path.isfile(os.path.join(self.root, "drive_config.json")))

        # Save normalizes paths inside base_dir to forward-slash relative paths
        abs_creds = os.path.join(self.root, "drive", "client_secret_x.json")
        abs_tok = os.path.join(self.root, "drive", "drive_token.json")
        cfg["credentials_file"] = abs_creds
        cfg["token_file"] = abs_tok
        cfg["drive_password_hash"] = "legacy-hash-value"
        drive_manager.save_drive_config(cfg, base_dir=self.root)

        with open(os.path.join(self.root, "drive_config.json"), "r", encoding="utf-8") as f:
            saved_raw = json.load(f)
        self.assertEqual(saved_raw["credentials_file"], "drive/client_secret_x.json")
        self.assertEqual(saved_raw["token_file"], "drive/drive_token.json")

        # Tolerates legacy drive_password_hash on reload
        reloaded = drive_manager.load_drive_config(base_dir=self.root)
        self.assertEqual(reloaded["drive_password_hash"], "legacy-hash-value")

        # Corrupt JSON creates .corrupt.<ts>.bak without wiping original corrupt file
        cfg_path = os.path.join(self.root, "drive_config.json")
        corrupt_payload = "{corrupt-json!!!"
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write(corrupt_payload)

        fallback_cfg = drive_manager.load_drive_config(base_dir=self.root)
        self.assertEqual(fallback_cfg["auth_type"], "oauth")
        with open(cfg_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_payload)
        baks = [
            fn for fn in os.listdir(self.root)
            if fn.startswith("drive_config.json.corrupt.") and fn.endswith(".bak")
        ]
        self.assertEqual(len(baks), 1)
        with open(os.path.join(self.root, baks[0]), "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_payload)


class TestDriveCredentialUpload(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_validate_drive_credentials_bytes_accepts_valid_and_rejects_invalid_or_mismatched(self):
        installed_oauth = json.dumps({"installed": {"client_id": "cid-1", "client_secret": "sec"}}).encode("utf-8")
        web_oauth = json.dumps({"web": {"client_id": "cid-2"}}).encode("utf-8")
        sa_json = json.dumps(
            {
                "type": "service_account",
                "client_email": "bot@proj.iam.gserviceaccount.com",
                "private_key": "-----BEGIN PRIVATE KEY-----\nABC\n-----END PRIVATE KEY-----\n",
            }
        ).encode("utf-8")

        ok1, _, _ = drive_manager.validate_drive_credentials_bytes(installed_oauth, auth_type="oauth")
        ok2, _, _ = drive_manager.validate_drive_credentials_bytes(web_oauth, auth_type="oauth")
        ok3, _, _ = drive_manager.validate_drive_credentials_bytes(sa_json, auth_type="service_account")
        self.assertTrue(ok1)
        self.assertTrue(ok2)
        self.assertTrue(ok3)

        # Mismatched types rejected
        bad_mismatch_1, _, _ = drive_manager.validate_drive_credentials_bytes(sa_json, auth_type="oauth")
        bad_mismatch_2, _, _ = drive_manager.validate_drive_credentials_bytes(installed_oauth, auth_type="service_account")
        self.assertFalse(bad_mismatch_1)
        self.assertFalse(bad_mismatch_2)

        # Invalid JSON / empty / non-dict / missing fields rejected
        for bad_bytes, atype in [
            (b"", "oauth"),
            (b"not-json", "oauth"),
            (b"[1, 2, 3]", "oauth"),
            (json.dumps({"installed": {"client_id": ""}}).encode("utf-8"), "oauth"),
            (json.dumps({"type": "service_account", "client_email": "x"}).encode("utf-8"), "service_account"),
        ]:
            ok, _, _ = drive_manager.validate_drive_credentials_bytes(bad_bytes, auth_type=atype)
            self.assertFalse(ok)

    def test_save_uploaded_credentials_sanitizes_traversal_and_writes_under_drive(self):
        oauth_bytes = json.dumps({"installed": {"client_id": "cid-ok"}}).encode("utf-8")

        ok, _, rel_path = drive_manager.save_uploaded_credentials(
            r"../../evil\sub/client_secret_custom.json",
            oauth_bytes,
            auth_type="oauth",
            base_dir=self.root,
        )
        self.assertTrue(ok)
        self.assertEqual(rel_path, "drive/client_secret_custom.json")
        expected_abs = os.path.join(self.root, "drive", "client_secret_custom.json")
        self.assertTrue(os.path.isfile(expected_abs))
        with open(expected_abs, "rb") as f:
            self.assertEqual(f.read(), oauth_bytes)

        # Invalid names rejected
        for bad_name in ("", ".json", "..", "creds.txt", "a..b.json"):
            ok_bad, _, rel_bad = drive_manager.save_uploaded_credentials(
                bad_name,
                oauth_bytes,
                auth_type="oauth",
                base_dir=self.root,
            )
            self.assertFalse(ok_bad, f"Expected rejection for filename={bad_name!r}")
            self.assertEqual(rel_bad, "")


class TestDriveAuthenticateAndLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        drive_dir = os.path.join(self.root, "drive")
        os.makedirs(drive_dir, exist_ok=True)
        self.creds_rel = "drive/client_secret_test.json"
        self.token_rel = "drive/drive_token.json"
        with open(os.path.join(self.root, self.creds_rel), "w", encoding="utf-8") as f:
            json.dump({"installed": {"client_id": "cid-123"}}, f)
        self.cfg = {
            "auth_type": "oauth",
            "credentials_file": self.creds_rel,
            "token_file": self.token_rel,
            "root_folder_id": "root123",
            "root_folder_name": "QC Root",
        }
        drive_manager.clear_folder_parents_cache()

    def tearDown(self):
        drive_manager.clear_folder_parents_cache()
        self.tmp.cleanup()

    def _token_abs(self) -> str:
        return os.path.join(self.root, "drive", "drive_token.json")

    def test_authenticate_drive_runs_local_server_with_timeout_and_persists_token(self):
        new_creds = MagicMock()
        new_creds.valid = True
        new_creds.to_json.return_value = json.dumps({"token": "new-tok", "refresh_token": "ref-1"})

        fake_flow = MagicMock()
        fake_flow.run_local_server.return_value = new_creds

        fake_service = MagicMock()
        with patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file", return_value=fake_flow), \
             patch("googleapiclient.discovery.build", return_value=fake_service):
            svc = drive_manager.authenticate_drive(
                cfg=self.cfg,
                allow_interactive=True,
                oauth_timeout=45,
                base_dir=self.root,
            )

        self.assertIs(svc, fake_service)
        fake_flow.run_local_server.assert_called_once_with(
            port=0,
            timeout_seconds=45,
            open_browser=True,
        )
        self.assertTrue(os.path.isfile(self._token_abs()))
        with open(self._token_abs(), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["token"], "new-tok")

    def test_authenticate_drive_handles_oauth_timeout_cleanly(self):
        fake_flow = MagicMock()
        fake_flow.run_local_server.side_effect = TimeoutError("timed out")

        with patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file", return_value=fake_flow):
            with self.assertRaises(TimeoutError) as ctx:
                drive_manager.authenticate_drive(
                    cfg=self.cfg,
                    allow_interactive=True,
                    oauth_timeout=30,
                    base_dir=self.root,
                )
        self.assertIn("30 giây", str(ctx.exception))

    def test_authenticate_drive_refresh_error_deletes_token_and_reauths_or_raises(self):
        # Seed stale token file on disk
        with open(self._token_abs(), "w", encoding="utf-8") as f:
            json.dump({"token": "expired", "refresh_token": "revoked"}, f)

        expired_creds = MagicMock()
        expired_creds.valid = False
        expired_creds.expired = True
        expired_creds.refresh_token = "revoked"
        expired_creds.refresh.side_effect = RefreshError("invalid_grant")

        # 1. allow_interactive=False -> deletes token and raises clear Vietnamese RuntimeError
        with patch("google.oauth2.credentials.Credentials.from_authorized_user_file", return_value=expired_creds):
            with self.assertRaises(RuntimeError) as ctx:
                drive_manager.authenticate_drive(
                    cfg=self.cfg,
                    allow_interactive=False,
                    base_dir=self.root,
                )
        self.assertFalse(os.path.exists(self._token_abs()))
        self.assertIn("hết hạn", str(ctx.exception).lower())

        # 2. allow_interactive=True -> deletes stale token, runs local server, saves new token
        with open(self._token_abs(), "w", encoding="utf-8") as f:
            json.dump({"token": "expired", "refresh_token": "revoked"}, f)

        fresh_creds = MagicMock()
        fresh_creds.valid = True
        fresh_creds.to_json.return_value = json.dumps({"token": "fresh-tok", "refresh_token": "ref-2"})
        fake_flow = MagicMock()
        fake_flow.run_local_server.return_value = fresh_creds
        fake_service = MagicMock()

        with patch("google.oauth2.credentials.Credentials.from_authorized_user_file", return_value=expired_creds), \
             patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file", return_value=fake_flow), \
             patch("googleapiclient.discovery.build", return_value=fake_service):
            svc = drive_manager.authenticate_drive(
                cfg=self.cfg,
                allow_interactive=True,
                oauth_timeout=60,
                base_dir=self.root,
            )
        self.assertIs(svc, fake_service)
        with open(self._token_abs(), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["token"], "fresh-tok")

    def test_authenticate_drive_invalid_creds_without_refresh_token_deletes_and_raises_or_reauths(self):
        with open(self._token_abs(), "w", encoding="utf-8") as f:
            json.dump({"token": "broken"}, f)

        bad_creds = MagicMock()
        bad_creds.valid = False
        bad_creds.expired = False
        bad_creds.refresh_token = None

        with patch("google.oauth2.credentials.Credentials.from_authorized_user_file", return_value=bad_creds):
            with self.assertRaises(RuntimeError):
                drive_manager.authenticate_drive(
                    cfg=self.cfg,
                    allow_interactive=False,
                    base_dir=self.root,
                )
        self.assertFalse(os.path.exists(self._token_abs()))

        # Re-seed broken token and verify allow_interactive=True re-auths & persists new token
        with open(self._token_abs(), "w", encoding="utf-8") as f:
            json.dump({"token": "broken"}, f)
        new_creds = MagicMock()
        new_creds.valid = True
        new_creds.to_json.return_value = json.dumps({"token": "reauth-tok", "refresh_token": "ref-3"})
        fake_flow = MagicMock()
        fake_flow.run_local_server.return_value = new_creds
        fake_service = MagicMock()
        with patch("google.oauth2.credentials.Credentials.from_authorized_user_file", return_value=bad_creds), \
             patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file", return_value=fake_flow), \
             patch("googleapiclient.discovery.build", return_value=fake_service):
            svc = drive_manager.authenticate_drive(
                cfg=self.cfg,
                allow_interactive=True,
                oauth_timeout=50,
                base_dir=self.root,
            )
        self.assertIs(svc, fake_service)
        with open(self._token_abs(), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["token"], "reauth-tok")

    def test_authenticate_drive_transient_network_error_preserves_token_file(self):
        with open(self._token_abs(), "w", encoding="utf-8") as f:
            json.dump({"token": "keep-me", "refresh_token": "ref-keep"}, f)

        expired_creds = MagicMock()
        expired_creds.valid = False
        expired_creds.expired = True
        expired_creds.refresh_token = "ref-keep"
        expired_creds.refresh.side_effect = ConnectionResetError(10054, "forcibly closed")

        with patch("google.oauth2.credentials.Credentials.from_authorized_user_file", return_value=expired_creds):
            with self.assertRaises(ConnectionError):
                drive_manager.authenticate_drive(
                    cfg=self.cfg,
                    allow_interactive=True,
                    base_dir=self.root,
                )
        # Token file MUST still exist after transient network failure
        self.assertTrue(os.path.isfile(self._token_abs()))

    def test_disconnect_drive_deletes_token_and_clears_folder_parents_cache(self):
        with open(self._token_abs(), "w", encoding="utf-8") as f:
            json.dump({"token": "tok"}, f)
        drive_manager._FOLDER_PARENTS_CACHE["folder_a"] = ["root123"]
        self.assertTrue(drive_manager._FOLDER_PARENTS_CACHE)

        ok = drive_manager.disconnect_drive(self.cfg, clear_token=True, base_dir=self.root)
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(self._token_abs()))
        self.assertEqual(drive_manager._FOLDER_PARENTS_CACHE, {})

    def test_get_connected_account_info_success_and_graceful_fallback(self):
        # Success case
        mock_svc = MagicMock()
        req = MagicMock()
        req.execute.return_value = {
            "user": {"displayName": "QC Tester", "emailAddress": "qc@example.com"}
        }
        mock_svc.about.return_value.get.return_value = req

        info = drive_manager.get_connected_account_info(mock_svc, self.cfg, base_dir=self.root)
        self.assertEqual(info["device_name"], socket.gethostname() or "unknown-device")
        self.assertEqual(info["auth_type"], "oauth")
        self.assertEqual(info["email"], "qc@example.com")
        self.assertEqual(info["display_name"], "QC Tester")

        # Failure fallback for Service Account reads client_email from credentials JSON
        sa_rel = "drive/service_account_test.json"
        with open(os.path.join(self.root, sa_rel), "w", encoding="utf-8") as f:
            json.dump({"type": "service_account", "client_email": "sa@proj.iam.gserviceaccount.com"}, f)
        sa_cfg = {"auth_type": "service_account", "credentials_file": sa_rel}

        err_svc = MagicMock()
        err_req = MagicMock()
        err_req.execute.side_effect = RuntimeError("about API forbidden")
        err_svc.about.return_value.get.return_value = err_req

        sa_info = drive_manager.get_connected_account_info(err_svc, sa_cfg, base_dir=self.root)
        self.assertEqual(sa_info["device_name"], socket.gethostname() or "unknown-device")
        self.assertEqual(sa_info["auth_type"], "service_account")
        self.assertEqual(sa_info["email"], "sa@proj.iam.gserviceaccount.com")
        self.assertEqual(sa_info["display_name"], "")


class TestDriveAndUiStaticHygiene(unittest.TestCase):
    def test_no_dead_api_dek_or_drive_password_lock_and_creds_path_synced(self):
        base_dir = drive_manager._BASE_DIR
        forbidden_tokens = (
            "api_dek",
            "ui_cache.dat",
            "_verify_drive_password",
            "drive_unlock_form",
            "set_drive_password_form",
        )
        for rel in (
            os.path.join("ui_modules", "ui_quan_ly_ho_so.py"),
            os.path.join("ui_modules", "ui_ho_so.py"),
            os.path.join("ui_modules", "ui_tcnl.py"),
        ):
            full_path = os.path.join(base_dir, rel)
            with open(full_path, "r", encoding="utf-8") as f:
                src = f.read()
            for tok in forbidden_tokens:
                self.assertNotIn(tok, src, f"Forbidden token {tok!r} found in {rel}")

        # Zero '🔐 Quản Lý API Keys' in ui_modules/
        ui_dir = os.path.join(base_dir, "ui_modules")
        for fname in os.listdir(ui_dir):
            if fname.endswith(".py"):
                with open(os.path.join(ui_dir, fname), "r", encoding="utf-8") as f:
                    src = f.read()
                self.assertNotIn(
                    "🔐 Quản Lý API Keys",
                    src,
                    f"Legacy locked API key label found in ui_modules/{fname}",
                )

        # _drive_creds_upload_sha256 + drive_creds_path sync present in ui_quan_ly_ho_so.py
        qlhs_path = os.path.join(ui_dir, "ui_quan_ly_ho_so.py")
        with open(qlhs_path, "r", encoding="utf-8") as f:
            qlhs_src = f.read()
        self.assertIn("_drive_creds_upload_sha256", qlhs_src)
        self.assertIn('st.session_state["drive_creds_path"]', qlhs_src)

    def test_folder_parents_cache_ttl_maxsize_thread_safety_and_dict_compat(self):
        cache = drive_manager._BoundedTTLCache(maxsize=3, ttl=0.05)
        # dict-compatibility when empty
        self.assertFalse(bool(cache))
        self.assertEqual(cache, {})
        self.assertEqual(len(cache), 0)

        # LRU eviction at maxsize=3
        cache["a"] = ["1"]
        cache["b"] = ["2"]
        cache["c"] = ["3"]
        _ = cache["a"]  # refresh 'a'
        cache["d"] = ["4"]  # evicts 'b'
        self.assertNotIn("b", cache)
        self.assertIn("a", cache)
        self.assertEqual(len(cache), 3)

        # TTL expiration
        import time
        time.sleep(0.08)
        self.assertNotIn("a", cache)
        self.assertEqual(len(cache), 0)

        # Thread-safety on shared cache
        concurrent_cache = drive_manager._BoundedTTLCache(maxsize=64, ttl=30.0)
        errors = []

        def worker(tid):
            try:
                for i in range(50):
                    k = f"k_{tid}_{i}"
                    concurrent_cache[k] = [str(i)]
                    _ = concurrent_cache.get(k)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertLessEqual(len(concurrent_cache), 64)

        # Live _FOLDER_PARENTS_CACHE uses bounded TTL cache
        self.assertIsInstance(drive_manager._FOLDER_PARENTS_CACHE, drive_manager._BoundedTTLCache)
        self.assertEqual(drive_manager._FOLDER_PARENTS_CACHE.maxsize, 1024)
        self.assertEqual(drive_manager._FOLDER_PARENTS_CACHE.ttl, 300.0)

    def test_zero_bare_except_or_silent_pass_in_ops_and_drive_modules(self):
        base_dir = drive_manager._BASE_DIR
        for rel in ("run_app.py", os.path.join("core", "updater.py"), os.path.join("core", "drive_manager.py")):
            fpath = os.path.join(base_dir, rel)
            with open(fpath, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=fpath)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    self.assertIsNotNone(node.type, f"Bare except at {rel}:{node.lineno}")
                    is_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                    self.assertFalse(is_pass, f"Silent except:pass at {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()

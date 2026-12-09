import ast
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from core import updater
from core.version import APP_VERSION


class TestNo2FA(unittest.TestCase):
    def test_auth_manager_removed(self):
        auth_path = os.path.join(updater.BASE_DIR, "core", "auth_manager.py")
        self.assertFalse(os.path.exists(auth_path), "core/auth_manager.py should be deleted")

    def test_ui_api_key_no_auth_import(self):
        ui_path = os.path.join(updater.BASE_DIR, "ui_modules", "ui_api_key.py")
        with open(ui_path, "r", encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("auth_manager", src)
        self.assertNotIn("_render_login", src)
        self.assertNotIn("_render_first_run", src)


class TestUpdater(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_roundtrip(self):
        self.assertEqual(updater.load_github_token(base_dir=self.root), "")
        updater.save_github_token("ghp_test123", base_dir=self.root)
        self.assertEqual(updater.load_github_token(base_dir=self.root), "ghp_test123")
        updater.clear_github_token(base_dir=self.root)
        self.assertEqual(updater.load_github_token(base_dir=self.root), "")

    def test_smart_merge_dict_json_preserves_old_adds_new(self):
        local_p = os.path.join(self.root, "criteria_master.json")
        inc_p = os.path.join(self.root, "incoming_criteria.json")
        with open(local_p, "w", encoding="utf-8") as f:
            json.dump({"existing": {"val": "local_custom"}, "only_local": {"val": 1}}, f)
        with open(inc_p, "w", encoding="utf-8") as f:
            json.dump({"existing": {"val": "github_default"}, "new_item": {"val": 2}}, f)

        changed, added = updater.smart_merge_dict_json(local_p, inc_p)
        self.assertTrue(changed)
        self.assertEqual(added, 1)

        with open(local_p, "r", encoding="utf-8") as f:
            merged = json.load(f)
        self.assertEqual(merged["existing"]["val"], "local_custom")
        self.assertEqual(merged["only_local"]["val"], 1)
        self.assertEqual(merged["new_item"]["val"], 2)

    def test_smart_merge_model_config(self):
        local_p = os.path.join(self.root, "model_config.json")
        inc_p = os.path.join(self.root, "incoming_models.json")
        with open(local_p, "w", encoding="utf-8") as f:
            json.dump({"Google API": ["gemini-2.5-flash", "custom-model"]}, f)
        with open(inc_p, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "Google API": ["gemini-2.5-flash", "gemini-3.7-flash"],
                    "DeepSeek": ["deepseek-flash", "deepseek-v4-pro"],
                    "OpenAI": ["gpt-4o"],
                },
                f,
            )

        changed, added = updater.smart_merge_model_config(local_p, inc_p)
        self.assertTrue(changed)
        self.assertEqual(added, 4)

        with open(local_p, "r", encoding="utf-8") as f:
            merged = json.load(f)
        self.assertEqual(merged["Google API"], ["gemini-2.5-flash", "custom-model", "gemini-3.7-flash"])
        self.assertEqual(merged["DeepSeek"], ["deepseek-flash", "deepseek-v4-pro"])
        self.assertEqual(merged["OpenAI"], ["gpt-4o"])

    def test_apply_update_from_archive_protects_secrets_and_merges_libs(self):
        # Seed local machine files
        with open(os.path.join(self.root, "api_key.json"), "w", encoding="utf-8") as f:
            json.dump({"keys": [{"id": "local-secret"}]}, f)
        with open(os.path.join(self.root, "drive_token.json"), "w", encoding="utf-8") as f:
            json.dump({"token": "local-drive-token"}, f)
        with open(os.path.join(self.root, "criteria_master.json"), "w", encoding="utf-8") as f:
            json.dump({"old_key": {"name": "Local"}}, f)
        with open(os.path.join(self.root, "main.py"), "w", encoding="utf-8") as f:
            f.write("# old main")

        # Build mock GitHub zipball
        buf = io.BytesIO()
        prefix = "hoangdanh293-QC-AI-abc1234"
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(f"{prefix}/main.py", "# new main v2")
            zf.writestr(f"{prefix}/core/new_mod.py", "X = 1\n")
            zf.writestr(f"{prefix}/api_key.json", '{"keys": []}')
            zf.writestr(f"{prefix}/drive_token.json", '{"token": "should-not-overwrite"}')
            zf.writestr(f"{prefix}/criteria_master.json", '{"old_key": {"name": "GH"}, "new_key": {"name": "New"}}')
            zf.writestr(f"{prefix}/.git/HEAD", "ref: refs/heads/main")

        res = updater.apply_update_from_archive_bytes(
            zip_bytes=buf.getvalue(),
            remote_info={
                "remote_sha": "abc1234567890",
                "commit_message": "Test release",
                "commit_date": "2026-11-16T09:00:00Z",
            },
            base_dir=self.root,
            install_deps=False,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["updated_files"], 2)  # main.py + core/new_mod.py
        self.assertEqual(res["merged_new_keys"], 1)
        self.assertEqual(res["skipped_protected"], 2)  # api_key.json + drive_token.json

        # Verify protected files untouched
        with open(os.path.join(self.root, "api_key.json"), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["keys"][0]["id"], "local-secret")
        with open(os.path.join(self.root, "drive_token.json"), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["token"], "local-drive-token")

        # Verify source updated & .git ignored
        with open(os.path.join(self.root, "main.py"), "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "# new main v2")
        self.assertTrue(os.path.exists(os.path.join(self.root, "core", "new_mod.py")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git", "HEAD")))

        # Verify version file saved
        ver = updater.get_local_version(base_dir=self.root)
        self.assertEqual(ver["commit_sha"], "abc1234567890")

    def test_check_for_updates_private_repo_without_token(self):
        class MockResp:
            status_code = 404

        with patch("core.updater.requests.get", return_value=MockResp()):
            info = updater.check_for_updates(base_dir=self.root)
        self.assertFalse(info["ok"])
        self.assertTrue(info["needs_token"])

    def test_get_local_version_reads_git_head_without_subprocess(self):
        git_refs = os.path.join(self.root, ".git", "refs", "heads")
        os.makedirs(git_refs, exist_ok=True)
        with open(os.path.join(self.root, ".git", "HEAD"), "w", encoding="utf-8") as f:
            f.write("ref: refs/heads/main\n")
        with open(os.path.join(git_refs, "main"), "w", encoding="utf-8") as f:
            f.write("deadbeef1234567890\n")

        with patch("core.updater.subprocess.check_output", side_effect=AssertionError("subprocess should not be called")), \
             patch("core.updater.subprocess.run", side_effect=AssertionError("subprocess should not be called")):
            ver = updater.get_local_version(base_dir=self.root)
        self.assertEqual(ver["commit_sha"], "deadbeef1234567890")


class TestUpdaterRateLimitAndSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _seed_local_version(self, sha: str = "1111111111111111111111111111111111111111"):
        with open(os.path.join(self.root, updater.VERSION_FILE), "w", encoding="utf-8") as f:
            json.dump({"commit_sha": sha, "commit_message": "old", "commit_date": ""}, f)

    def _atom_xml(
        self,
        sha: str = "abcdef0123456789abcdef0123456789abcdef01",
        title: str = "Fix updater 429 fallback",
        updated: str = "2026-12-09T04:00:00Z",
        author: str = "Hoang Danh",
    ) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<feed xmlns="http://www.w3.org/2005/Atom">\n'
            "  <entry>\n"
            f"    <id>tag:github.com,2008:Grit::Commit/{sha}</id>\n"
            f'    <link type="text/html" rel="alternate" href="https://github.com/hoangdanh293/QC-AI/commit/{sha}"/>\n'
            f"    <title>{title}\nSecondary line</title>\n"
            f"    <updated>{updated}</updated>\n"
            f"    <author><name>{author}</name></author>\n"
            "  </entry>\n"
            "</feed>\n"
        )

    def _build_zip_bytes(self, entries: dict[str, str | bytes]) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, content in entries.items():
                zf.writestr(name, content)
        return buf.getvalue()

    def test_429_and_rate_limit_403_and_minimal_mock_fall_back_to_atom(self):
        self._seed_local_version()
        remote_sha = "aaaaaaaabbbbbbbbccccccccddddddddeeeeeeee"
        atom_xml = self._atom_xml(
            sha=remote_sha,
            title="Atom fallback commit",
            updated="2026-12-09T05:10:00Z",
            author="QA Author",
        )

        class Minimal429Resp:
            status_code = 429

        class Header403Resp:
            status_code = 403
            headers = {"X-RateLimit-Remaining": "0", "Retry-After": "90"}
            text = ""

        class Body403Resp:
            status_code = 403
            headers = {}
            text = "API rate limit exceeded for 1.2.3.4"

        class AtomOkResp:
            status_code = 200
            text = atom_xml

        for idx, api_resp in enumerate([Minimal429Resp(), Header403Resp(), Body403Resp()]):
            # Clear cache before each scenario
            cache_path = os.path.join(self.root, updater.UPDATER_CACHE_FILE)
            if os.path.exists(cache_path):
                os.remove(cache_path)

            called_urls = []

            def fake_get(url, headers=None, timeout=8):
                called_urls.append(url)
                if "api.github.com" in url:
                    return api_resp
                if url.endswith(".atom"):
                    return AtomOkResp()
                raise AssertionError(f"Unexpected URL: {url}")

            with patch("core.updater.requests.get", side_effect=fake_get):
                info = updater.check_for_updates(base_dir=self.root, cache_ttl=0)

            self.assertTrue(info["ok"], f"scenario {idx} failed: {info}")
            self.assertTrue(info["has_update"])
            self.assertEqual(info["source"], "github_atom")
            self.assertEqual(info["remote_sha"], remote_sha)
            self.assertEqual(info["remote_short_sha"], remote_sha[:7])
            self.assertEqual(info["commit_message"], "Atom fallback commit")
            self.assertEqual(info["commit_date"], "2026-12-09T05:10:00Z")
            self.assertEqual(info["author"], "QA Author")
            self.assertEqual(len(called_urls), 2)
            self.assertTrue(called_urls[0].startswith("https://api.github.com/"))
            self.assertTrue(called_urls[1].endswith("/commits/main.atom"))

    def test_atom_failure_falls_back_to_git_ls_remote_with_no_window(self):
        self._seed_local_version()
        remote_sha = "1234567890abcdef1234567890abcdef12345678"

        class Resp429:
            status_code = 429
            headers = {"Retry-After": "120"}
            text = "rate limit"

        class AtomFailResp:
            status_code = 503
            text = "Service Unavailable"

        def fake_get(url, headers=None, timeout=8):
            if "api.github.com" in url:
                return Resp429()
            if url.endswith(".atom"):
                return AtomFailResp()
            raise AssertionError(f"Unexpected URL: {url}")

        class FakeProc:
            returncode = 0
            stdout = f"{remote_sha}\trefs/heads/main\n"
            stderr = ""

        with patch("core.updater.requests.get", side_effect=fake_get), \
             patch("core.updater.subprocess.run", return_value=FakeProc()) as mock_run:
            info = updater.check_for_updates(base_dir=self.root, cache_ttl=0)

        self.assertTrue(info["ok"])
        self.assertTrue(info["has_update"])
        self.assertEqual(info["source"], "git_ls_remote")
        self.assertEqual(info["remote_sha"], remote_sha)
        self.assertEqual(info["remote_short_sha"], remote_sha[:7])

        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        kwargs = mock_run.call_args[1]
        self.assertEqual(cmd[:2], ["git", "ls-remote"])
        self.assertEqual(kwargs.get("creationflags"), updater._no_window_flags())
        if os.name == "nt":
            self.assertEqual(kwargs.get("creationflags"), getattr(updater.subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(kwargs.get("env", {}).get("GIT_TERMINAL_PROMPT"), "0")

    def test_all_channels_fail_under_rate_limit_returns_vietnamese_guidance(self):
        self._seed_local_version()

        class Resp429:
            status_code = 429
            headers = {"Retry-After": "95"}
            text = "rate limit"

        class AtomFail:
            status_code = 500
            text = ""

        class GitFail:
            returncode = 128
            stdout = ""
            stderr = "fatal"

        def fake_get(url, headers=None, timeout=8):
            return Resp429() if "api.github.com" in url else AtomFail()

        with patch("core.updater.requests.get", side_effect=fake_get), \
             patch("core.updater.subprocess.run", return_value=GitFail()):
            info = updater.check_for_updates(base_dir=self.root, cache_ttl=0)

        self.assertFalse(info["ok"])
        self.assertTrue(info["needs_token"])
        self.assertTrue(info["rate_limited"])
        self.assertGreater(info["retry_after_seconds"], 0)
        self.assertEqual(info["retry_after_seconds"], 95)
        self.assertIn("giới hạn", info["error"].lower())
        self.assertIn("token", info["error"].lower())

    def test_cooldown_skips_api_and_token_save_clear_invalidate_cache(self):
        self._seed_local_version()
        remote_sha = "9999999999999999999999999999999999999999"
        cache_path = os.path.join(self.root, updater.UPDATER_CACHE_FILE)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "etag": '"old-etag"',
                    "last_checked_at": 0.0,
                    "remote_sha": "2222222222222222222222222222222222222222",
                    "rate_limited_until": updater.time.time() + 600,
                },
                f,
            )

        class AtomOkResp:
            status_code = 200
            text = self._atom_xml(sha=remote_sha, title="Cooldown Atom")

        called_urls = []

        def fake_get(url, headers=None, timeout=8):
            called_urls.append(url)
            if "api.github.com" in url:
                raise AssertionError("api.github.com must be skipped during active rate_limited_until cooldown")
            return AtomOkResp()

        with patch("core.updater.requests.get", side_effect=fake_get):
            info = updater.check_for_updates(base_dir=self.root, force=False, cache_ttl=0)

        self.assertTrue(info["ok"])
        self.assertEqual(info["source"], "github_atom")
        self.assertEqual(len(called_urls), 1)
        self.assertTrue(called_urls[0].endswith(".atom"))

        # save_github_token & clear_github_token must invalidate updater_cache.json
        self.assertTrue(os.path.exists(cache_path))
        updater.save_github_token("ghp_newtoken", base_dir=self.root)
        self.assertFalse(os.path.exists(cache_path))

        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"rate_limited_until": updater.time.time() + 600}, f)
        self.assertTrue(os.path.exists(cache_path))
        updater.clear_github_token(base_dir=self.root)
        self.assertFalse(os.path.exists(cache_path))

    def test_etag_304_not_modified_and_cache_ttl(self):
        local_sha = "0000000000000000000000000000000000000001"
        remote_sha = "0000000000000000000000000000000000000002"
        self._seed_local_version(local_sha)

        class Resp200:
            status_code = 200
            headers = {"ETag": 'W/"abc-123"'}
            text = "{}"

            def json(self):
                return {
                    "sha": remote_sha,
                    "commit": {
                        "message": "Release v2\nDetails",
                        "committer": {"date": "2026-12-09T03:00:00Z"},
                        "author": {"name": "Tester"},
                    },
                }

        class Resp304:
            status_code = 304
            headers = {}
            text = ""

        seen_headers = []

        def fake_get_200(url, headers=None, timeout=8):
            seen_headers.append(dict(headers or {}))
            return Resp200()

        with patch("core.updater.requests.get", side_effect=fake_get_200):
            first = updater.check_for_updates(base_dir=self.root, cache_ttl=120)

        self.assertTrue(first["ok"])
        self.assertTrue(first["has_update"])
        self.assertEqual(first["source"], "github_api")
        self.assertFalse(first["cached"])

        # Short-term cache hit avoids duplicate API call
        with patch("core.updater.requests.get", side_effect=AssertionError("should use local cache")):
            second = updater.check_for_updates(base_dir=self.root, cache_ttl=120)

        self.assertTrue(second["ok"])
        self.assertTrue(second["cached"])
        self.assertEqual(second["source"], "cache")
        self.assertEqual(second["remote_sha"], remote_sha)

        # After TTL expires (cache_ttl=0), If-None-Match is sent and 304 is handled cleanly
        def fake_get_304(url, headers=None, timeout=8):
            seen_headers.append(dict(headers or {}))
            return Resp304()

        with patch("core.updater.requests.get", side_effect=fake_get_304):
            third = updater.check_for_updates(base_dir=self.root, cache_ttl=0)

        self.assertTrue(third["ok"])
        self.assertTrue(third["has_update"])
        self.assertEqual(third["source"], "github_api_304")
        self.assertEqual(third["remote_sha"], remote_sha)
        self.assertEqual(seen_headers[-1].get("If-None-Match"), 'W/"abc-123"')

    def test_401_and_404_private_repo_do_not_bypass_via_atom(self):
        self._seed_local_version()
        for code in (401, 404):
            class AuthErrResp:
                status_code = code
                headers = {}
                text = "Not Found"

            calls = []

            def fake_get(url, headers=None, timeout=8):
                calls.append(url)
                return AuthErrResp()

            with patch("core.updater.requests.get", side_effect=fake_get):
                info = updater.check_for_updates(base_dir=self.root, force=True, cache_ttl=0)

            self.assertFalse(info["ok"])
            self.assertTrue(info["needs_token"])
            self.assertFalse(info["rate_limited"])
            self.assertEqual(len(calls), 1)
            self.assertIn("api.github.com", calls[0])

    def test_apply_update_public_uses_codeload_and_token_falls_back_from_429(self):
        remote_info = {
            "ok": True,
            "remote_sha": "fedcba9876543210fedcba9876543210fedcba98",
            "commit_message": "Update",
            "commit_date": "2026-12-09T04:00:00Z",
        }
        zip_bytes = self._build_zip_bytes(
            {"hoangdanh293-QC-AI-main/app_file.py": "VALUE = 42\n"}
        )

        class ZipOkResp:
            status_code = 200
            content = zip_bytes

        # Case 1: no token -> directly fetches archive/refs/heads/main.zip
        public_urls = []

        def fake_public_get(url, headers=None, timeout=30):
            public_urls.append(url)
            return ZipOkResp()

        with patch("core.updater.requests.get", side_effect=fake_public_get):
            res_pub = updater.apply_update(base_dir=self.root, remote_info=remote_info, install_deps=False)

        self.assertTrue(res_pub["ok"])
        self.assertEqual(public_urls, ["https://github.com/hoangdanh293/QC-AI/archive/refs/heads/main.zip"])

        # Case 2: token set -> tries zipball API, falls back to archive/refs/heads/main.zip on 429 and rate-limit 403
        updater.save_github_token("ghp_sampletoken", base_dir=self.root)

        class Api429Resp:
            status_code = 429
            headers = {"Retry-After": "60"}
            text = "rate limit"

        class Api403RateLimitResp:
            status_code = 403
            headers = {"X-RateLimit-Remaining": "0"}
            text = "API rate limit exceeded"

        for api_err_resp in (Api429Resp(), Api403RateLimitResp()):
            token_urls = []

            def fake_token_get(url, headers=None, timeout=30):
                token_urls.append(url)
                if "api.github.com" in url:
                    return api_err_resp
                return ZipOkResp()

            with patch("core.updater.requests.get", side_effect=fake_token_get):
                res_tok = updater.apply_update(base_dir=self.root, remote_info=remote_info, install_deps=False)

            self.assertTrue(res_tok["ok"])
            self.assertEqual(
                token_urls,
                [
                    "https://api.github.com/repos/hoangdanh293/QC-AI/zipball/main",
                    "https://github.com/hoangdanh293/QC-AI/archive/refs/heads/main.zip",
                ],
            )

    def test_get_local_version_prefers_newer_git_ref_mtime_over_stale_app_version(self):
        stale_sha = "1111111111111111111111111111111111111111"
        newer_sha = "2222222222222222222222222222222222222222"

        app_ver_path = os.path.join(self.root, updater.VERSION_FILE)
        with open(app_ver_path, "w", encoding="utf-8") as f:
            json.dump({"commit_sha": stale_sha, "commit_message": "stale"}, f)

        git_refs = os.path.join(self.root, ".git", "refs", "heads")
        os.makedirs(git_refs, exist_ok=True)
        head_path = os.path.join(self.root, ".git", "HEAD")
        ref_path = os.path.join(git_refs, "main")
        with open(head_path, "w", encoding="utf-8") as f:
            f.write("ref: refs/heads/main\n")
        with open(ref_path, "w", encoding="utf-8") as f:
            f.write(f"{newer_sha}\n")

        # Explicitly set deterministic timestamps: git ref newer than app_version.json
        os.utime(app_ver_path, (1_700_000_000, 1_700_000_000))
        os.utime(head_path, (1_700_000_100, 1_700_000_100))
        os.utime(ref_path, (1_700_000_200, 1_700_000_200))

        with patch("core.updater.subprocess.check_output", side_effect=AssertionError("subprocess forbidden")), \
             patch("core.updater.subprocess.run", side_effect=AssertionError("subprocess forbidden")):
            ver = updater.get_local_version(base_dir=self.root)

        self.assertEqual(ver["commit_sha"], newer_sha)

    def test_zip_slip_rejected_and_secrets_never_seeded_and_pip_failure_warning(self):
        # 1. Reject zip-slip traversal
        bad_zip = self._build_zip_bytes({"../outside.txt": "pwned"})
        res_bad = updater.apply_update_from_archive_bytes(
            zip_bytes=bad_zip,
            remote_info={"remote_sha": "abc"},
            base_dir=self.root,
            install_deps=False,
        )
        self.assertFalse(res_bad["ok"])
        self.assertIn("zip-slip", res_bad["message"].lower())
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.root), "outside.txt")))

        # 2. Preserve existing secrets & NEVER seed missing secrets from archive + handle pip non-zero
        with open(os.path.join(self.root, "api_key.json"), "w", encoding="utf-8") as f:
            json.dump({"keys": ["local-keep"]}, f)
        with open(os.path.join(self.root, "requirements.txt"), "w", encoding="utf-8") as f:
            f.write("requests==2.31.0\n")

        prefix = "hoangdanh293-QC-AI-abc1234"
        good_zip = self._build_zip_bytes(
            {
                f"{prefix}/requirements.txt": "requests==2.32.0\n",
                f"{prefix}/api_key.json": '{"keys": ["overwritten"]}',
                f"{prefix}/drive_token.json": '{"token": "seeded"}',
                f"{prefix}/drive_config.json": '{"root_folder_id": "seeded"}',
                f"{prefix}/github_token.json": '{"token": "seeded"}',
                f"{prefix}/updater_cache.json": '{"etag": "seeded"}',
                f"{prefix}/drive/client_secret_x.json": '{"installed": {}}',
                f"{prefix}/client_secret_root.json": '{"installed": {}}',
                f"{prefix}/service_account_x.json": '{"type": "service_account"}',
                f"{prefix}/credentials_oauth.json": '{"web": {}}',
            }
        )

        class FailedPip:
            returncode = 1
            stderr = "ERROR: Could not find a version"

        with patch("core.updater.subprocess.run", return_value=FailedPip()) as mock_pip:
            res_ok = updater.apply_update_from_archive_bytes(
                zip_bytes=good_zip,
                remote_info={"remote_sha": "abc12345"},
                base_dir=self.root,
                install_deps=True,
            )

        self.assertTrue(res_ok["ok"])
        self.assertFalse(res_ok["deps_installed"])
        self.assertTrue(bool(res_ok["deps_warning"]))
        mock_pip.assert_called_once()

        # Existing api_key.json preserved
        with open(os.path.join(self.root, "api_key.json"), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"keys": ["local-keep"]})

        # Missing secret/OAuth/cache files MUST NOT be seeded
        for secret_rel in (
            "drive_token.json",
            "drive_config.json",
            "github_token.json",
            "updater_cache.json",
            os.path.join("drive", "client_secret_x.json"),
            "client_secret_root.json",
            "service_account_x.json",
            "credentials_oauth.json",
        ):
            self.assertFalse(
                os.path.exists(os.path.join(self.root, secret_rel)),
                f"Secret file should never be seeded from archive: {secret_rel}",
            )

    def test_smart_merge_corrupt_local_not_overwritten_and_backed_up(self):
        local_dict = os.path.join(self.root, "criteria_master.json")
        inc_dict = os.path.join(self.root, "incoming_criteria.json")
        corrupt_payload = "{corrupt_dict_json!!!"
        with open(local_dict, "w", encoding="utf-8") as f:
            f.write(corrupt_payload)
        with open(inc_dict, "w", encoding="utf-8") as f:
            json.dump({"new_item": {"val": 1}}, f)

        changed, added = updater.smart_merge_dict_json(local_dict, inc_dict)
        self.assertFalse(changed)
        self.assertEqual(added, 0)
        with open(local_dict, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_payload)
        baks = [n for n in os.listdir(self.root) if n.startswith("criteria_master.json.corrupt.") and n.endswith(".bak")]
        self.assertEqual(len(baks), 1)

        local_mc = os.path.join(self.root, "model_config.json")
        inc_mc = os.path.join(self.root, "incoming_mc.json")
        corrupt_mc = "[not_a_dict_and_invalid"
        with open(local_mc, "w", encoding="utf-8") as f:
            f.write(corrupt_mc)
        with open(inc_mc, "w", encoding="utf-8") as f:
            json.dump({"Google API": ["gemini-4-neon"]}, f)

        changed2, added2 = updater.smart_merge_model_config(local_mc, inc_mc)
        self.assertFalse(changed2)
        self.assertEqual(added2, 0)
        with open(local_mc, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_mc)
        mc_baks = [n for n in os.listdir(self.root) if n.startswith("model_config.json.corrupt.") and n.endswith(".bak")]
        self.assertEqual(len(mc_baks), 1)

    def test_trigger_restart_writes_atomically(self):
        updater.trigger_restart(base_dir=self.root)
        restart_path = os.path.join(self.root, "restart.txt")
        self.assertTrue(os.path.isfile(restart_path))
        with open(restart_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "restart")
        leftover_tmps = [n for n in os.listdir(self.root) if n.startswith(".restart.txt.tmp_")]
        self.assertEqual(leftover_tmps, [])

    def test_apply_update_staging_backup_and_full_rollback_on_permission_error(self):
        # Pre-existing files in base_dir
        main_py = os.path.join(self.root, "main.py")
        locked_pyd = os.path.join(self.root, "core", "locked_ext.pyd")
        os.makedirs(os.path.dirname(locked_pyd), exist_ok=True)
        with open(main_py, "w", encoding="utf-8") as f:
            f.write("# ORIGINAL MAIN")
        with open(locked_pyd, "wb") as f:
            f.write(b"ORIGINAL_PYD")

        prefix = "hoangdanh293-QC-AI-rollback"
        zip_bytes = self._build_zip_bytes(
            {
                f"{prefix}/aaa_new_file.py": "NEW_FILE = True\n",
                f"{prefix}/main.py": "# CORRUPT HALF-UPDATED MAIN",
                f"{prefix}/core/locked_ext.pyd": b"NEW_PYD",
            }
        )

        real_copy2 = shutil.copy2

        def fail_on_locked_pyd(src, dst, *args, **kwargs):
            if os.path.basename(dst) == "locked_ext.pyd":
                raise PermissionError("WinError 32: file locked by running process")
            return real_copy2(src, dst, *args, **kwargs)

        with patch("core.updater.shutil.copy2", side_effect=fail_on_locked_pyd):
            res = updater.apply_update_from_archive_bytes(
                zip_bytes=zip_bytes,
                remote_info={"remote_sha": "deadbeef"},
                base_dir=self.root,
                install_deps=False,
            )

        self.assertFalse(res["ok"])
        self.assertTrue(res.get("rolled_back"))
        # Overwritten file restored
        with open(main_py, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "# ORIGINAL MAIN")
        # Locked target untouched
        with open(locked_pyd, "rb") as f:
            self.assertEqual(f.read(), b"ORIGINAL_PYD")
        # Newly created file deleted by rollback
        self.assertFalse(os.path.exists(os.path.join(self.root, "aaa_new_file.py")))
        # app_version.json must NOT be written on failed rollback
        self.assertFalse(os.path.exists(os.path.join(self.root, updater.VERSION_FILE)))

    def test_managed_files_manifest_pending_pip_flag_and_dpapi_protection(self):
        with open(os.path.join(self.root, "api_key.dpapi"), "wb") as f:
            f.write(b"LOCAL_DPAPI_BLOB")
        with open(os.path.join(self.root, "requirements.txt"), "w", encoding="utf-8") as f:
            f.write("requests~=2.33.0\n")

        prefix = "hoangdanh293-QC-AI-v2"
        zip_v1 = self._build_zip_bytes(
            {
                f"{prefix}/requirements.txt": "requests~=2.34.2\n",
                f"{prefix}/core/mod_a.py": "A = 1\n",
                f"{prefix}/core/mod_stale.py": "STALE = 1\n",
                f"{prefix}/api_key.dpapi": b"SHOULD_NOT_OVERWRITE",
                f"{prefix}/other_secret.dpapi": b"SHOULD_NOT_SEED",
                f"{prefix}/pending_pip_install.flag": "{}",
            }
        )

        class FailedPip:
            returncode = 1
            stderr = "ERROR: WinError 5 Access is denied"

        with patch("core.updater.subprocess.run", return_value=FailedPip()):
            res1 = updater.apply_update_from_archive_bytes(
                zip_bytes=zip_v1,
                remote_info={"remote_sha": "sha_v1"},
                base_dir=self.root,
                install_deps=True,
            )

        self.assertTrue(res1["ok"])
        self.assertFalse(res1["deps_installed"])
        flag_path = os.path.join(self.root, "pending_pip_install.flag")
        self.assertTrue(os.path.isfile(flag_path), "pending_pip_install.flag must be created in base_dir")
        # Never touch repo root pending_pip_install.flag if it didn't exist
        repo_flag = os.path.join(updater.BASE_DIR, "pending_pip_install.flag")
        self.assertFalse(os.path.exists(repo_flag))

        # Verify api_key.dpapi preserved and .dpapi never seeded
        with open(os.path.join(self.root, "api_key.dpapi"), "rb") as f:
            self.assertEqual(f.read(), b"LOCAL_DPAPI_BLOB")
        self.assertFalse(os.path.exists(os.path.join(self.root, "other_secret.dpapi")))

        # Verify app_version.json contains managed_files manifest & APP_VERSION
        with open(os.path.join(self.root, updater.VERSION_FILE), "r", encoding="utf-8") as f:
            ver_json = json.load(f)
        self.assertEqual(ver_json["app_version"], APP_VERSION)
        self.assertIn("core/mod_a.py", ver_json["managed_files"])
        self.assertIn("core/mod_stale.py", ver_json["managed_files"])

        # Subsequent update removes stale managed file while leaving protected files intact
        zip_v2 = self._build_zip_bytes(
            {
                f"{prefix}/requirements.txt": "requests~=2.34.3\n",
                f"{prefix}/core/mod_a.py": "A = 2\n",
            }
        )
        with patch("core.updater.subprocess.run", return_value=type("OkPip", (), {"returncode": 0, "stderr": ""})()):
            res2 = updater.apply_update_from_archive_bytes(
                zip_bytes=zip_v2,
                remote_info={"remote_sha": "sha_v2"},
                base_dir=self.root,
                install_deps=True,
            )
        self.assertTrue(res2["ok"])
        self.assertTrue(res2["deps_installed"])
        self.assertFalse(os.path.exists(flag_path))
        self.assertFalse(os.path.exists(os.path.join(self.root, "core", "mod_stale.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "api_key.dpapi")))

    def test_protected_constants_gitignore_version_and_exception_hygiene(self):
        self.assertIn("api_key.dpapi", updater.PROTECTED_EXACT)
        self.assertIn("api_key.dpapi", updater.SECRET_NEVER_COPY_EXACT)
        self.assertIn("pending_pip_install.flag", updater.PROTECTED_EXACT)
        self.assertIn("pending_pip_install.flag", updater.SECRET_NEVER_COPY_EXACT)
        self.assertIn("model_routing_config.json", updater.PROTECTED_EXACT)
        self.assertIn("token_usage.json", updater.PROTECTED_EXACT)
        self.assertIn("model_routing_config.json", updater.SECRET_NEVER_COPY_EXACT)
        self.assertIn("token_usage.json", updater.SECRET_NEVER_COPY_EXACT)
        self.assertTrue(updater._is_protected_file("anything.dpapi"))
        self.assertTrue(updater._is_never_copy_secret("anything.dpapi"))

        gi_path = os.path.join(updater.BASE_DIR, ".gitignore")
        with open(gi_path, "r", encoding="utf-8") as f:
            gi_lines = {ln.strip() for ln in f.read().splitlines() if ln.strip() and not ln.strip().startswith("#")}
        self.assertIn("api_key.dpapi", gi_lines)
        self.assertIn("*.dpapi", gi_lines)
        self.assertIn("pending_pip_install.flag", gi_lines)
        self.assertIn("model_routing_config.json", gi_lines)
        self.assertIn("token_usage.json", gi_lines)

        # core/version.py single source of truth
        ver = updater.get_local_version(base_dir=self.root)
        self.assertEqual(ver["app_version"], APP_VERSION)

        # Zero bare except or silent except: pass in core/updater.py
        up_path = os.path.join(updater.BASE_DIR, "core", "updater.py")
        with open(up_path, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=up_path)
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                self.assertIsNotNone(node.type, f"Bare except at core/updater.py:{node.lineno}")
                is_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                self.assertFalse(is_pass, f"Silent except:pass at core/updater.py:{node.lineno}")


if __name__ == "__main__":
    unittest.main()

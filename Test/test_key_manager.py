# -*- coding: utf-8 -*-
"""
Offline Tests for core/key_manager.py (Milestones 1.1, 1.12).
100% isolated in TemporaryDirectory(); never modifies workstation api_key.json or model_config.json.
"""

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

from core import crypto_utils, key_manager
from core.crypto_utils import is_encrypted


class TestKeyManager(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.api_path = os.path.join(self.root, "api_key.json")
        self.mc_path = os.path.join(self.root, "model_config.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_paths_anchored_from_different_cwd(self):
        expected_api = os.path.abspath(os.path.join(key_manager._BASE_DIR, "api_key.json"))
        expected_mc = os.path.abspath(os.path.join(key_manager._BASE_DIR, "model_config.json"))
        old_cwd = os.getcwd()
        try:
            os.chdir(self.root)
            self.assertEqual(os.path.abspath(key_manager.API_KEY_FILE), expected_api)
            self.assertEqual(os.path.abspath(key_manager.MODEL_CONFIG_FILE), expected_mc)
        finally:
            os.chdir(old_cwd)

    def test_save_and_load_api_keys_encryption_roundtrip_and_bak(self):
        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            payload = {
                "last_cleared_month": "2026-12",
                "keys": [
                    {
                        "id": "k1",
                        "provider": "Google API",
                        "model": "gemini-3.8-flash",
                        "owner": "QA",
                        "key_string": "AIzaSyTestSecretKey12345",
                        "is_active": True,
                    }
                ],
            }
            key_manager.save_api_keys(payload)
            # In-memory dict must NOT be mutated to encrypted form
            self.assertEqual(payload["keys"][0]["key_string"], "AIzaSyTestSecretKey12345")

            # On disk must be encrypted
            with open(self.api_path, "r", encoding="utf-8") as f:
                on_disk = json.load(f)
            self.assertTrue(is_encrypted(on_disk["keys"][0]["key_string"]))

            # load_api_keys decrypts transparently
            loaded = key_manager.load_api_keys()
            self.assertEqual(loaded["keys"][0]["key_string"], "AIzaSyTestSecretKey12345")

            # Second save creates .bak
            payload["keys"][0]["owner"] = "QA2"
            key_manager.save_api_keys(payload)
            self.assertTrue(os.path.isfile(f"{self.api_path}.bak"))

    def test_corrupt_api_key_and_model_config_not_overwritten_and_backed_up(self):
        corrupt_api = "{corrupt api_key!!!"
        corrupt_mc = "{corrupt model_config!!!"
        with open(self.api_path, "w", encoding="utf-8") as f:
            f.write(corrupt_api)
        with open(self.mc_path, "w", encoding="utf-8") as f:
            f.write(corrupt_mc)

        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            api_loaded = key_manager.load_api_keys()
            mc_loaded = key_manager.load_model_config()

        self.assertEqual(api_loaded.get("keys"), [])
        self.assertIn("Google API", mc_loaded)

        # Corrupt files on disk MUST remain untouched
        with open(self.api_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_api)
        with open(self.mc_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), corrupt_mc)

        files = os.listdir(self.root)
        self.assertTrue(any(n.startswith("api_key.json.corrupt.") and n.endswith(".bak") for n in files))
        self.assertTrue(any(n.startswith("model_config.json.corrupt.") and n.endswith(".bak") for n in files))

    def test_get_default_model_for_task_three_tiers_and_aliases(self):
        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            key_manager.save_model_config({
                "Google API": [
                    "gemini-4-neon",
                    "gemini-3.7-flash",  # alias -> gemini-3.8-flash
                    "gemini-3.5-flash-lite",
                ],
                "OpenAI": ["gpt-4o", "gpt-4o-mini"],
            })
            key_manager.save_api_keys({
                "last_cleared_month": "2026-12",
                "keys": [
                    {
                        "id": "1",
                        "provider": "Google API",
                        "model": "gemini-3.7-flash",  # alias -> gemini-3.8-flash
                        "key_string": "k-ext",
                        "is_active": True,
                    },
                    {
                        "id": "2",
                        "provider": "Google API",
                        "model": "gemini-4-neon",
                        "key_string": "k-reas",
                        "is_active": True,
                    },
                    {
                        "id": "3",
                        "provider": "OpenAI",
                        "model": "gpt-4o-mini",
                        "key_string": "sk-fast",
                        "is_active": True,
                    },
                ],
            })

            self.assertEqual(key_manager.get_default_model_for_task("reasoning"), ("Google API", "gemini-4-neon"))
            self.assertEqual(key_manager.get_default_model_for_task("extraction"), ("Google API", "gemini-4-hydrogen"))
            self.assertEqual(key_manager.get_default_model_for_task("fast", provider_preference="OpenAI"), ("OpenAI", "gpt-4o-mini"))
            # Unknown tier safely defaults to extraction
            self.assertEqual(key_manager.get_default_model_for_task("unknown_tier"), ("Google API", "gemini-4-hydrogen"))

    def test_dpapi_roundtrip_sidecar_isolation_and_not_hardcoded_decryptable(self):
        dpapi_path = os.path.join(self.root, "api_key.dpapi")
        repo_dpapi = os.path.join(key_manager._BASE_DIR, "api_key.dpapi")
        repo_dpapi_existed_before = os.path.exists(repo_dpapi)

        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            payload = {
                "last_cleared_month": "2026-12",
                "keys": [
                    {
                        "id": "dpapi-1",
                        "provider": "Google API",
                        "model": "gemini-3.8-flash",
                        "key_string": "AIzaDpapiSecret98765",
                        "is_active": True,
                    }
                ],
            }
            key_manager.save_api_keys(payload)

            self.assertTrue(os.path.isfile(dpapi_path), "api_key.dpapi must be created adjacent to API_KEY_FILE")
            if not repo_dpapi_existed_before:
                self.assertFalse(os.path.exists(repo_dpapi), "Repo root api_key.dpapi must never be touched")

            with open(self.api_path, "r", encoding="utf-8") as f:
                on_disk = json.load(f)
            stored_val = on_disk["keys"][0]["key_string"]
            self.assertTrue(stored_val.startswith("dpapi:"), f"Expected dpapi: prefix, got {stored_val!r}")
            self.assertTrue(is_encrypted(stored_val))

            # Ciphertext cannot be decrypted from hardcoded legacy constants or unrelated Fernet keys
            self.assertIsNone(crypto_utils.decrypt_legacy_enc_value(stored_val))
            self.assertIsNone(crypto_utils.decrypt_value(crypto_utils._get_legacy_fernet(), stored_val))
            self.assertIsNone(crypto_utils.decrypt_value(Fernet(Fernet.generate_key()), stored_val))

            # Round-trip decrypt via DPAPI-protected DEK
            loaded = key_manager.load_api_keys()
            self.assertEqual(loaded["keys"][0]["key_string"], "AIzaDpapiSecret98765")

    def test_is_encrypted_accepts_enc_and_dpapi_prefixes(self):
        self.assertTrue(is_encrypted("enc:abc"))
        self.assertTrue(is_encrypted("dpapi:xyz"))
        self.assertFalse(is_encrypted("AIzaPlaintext"))
        self.assertFalse(is_encrypted(""))

    def test_transparent_one_way_migration_from_legacy_enc_without_data_loss(self):
        # Synthetic legacy "enc:" payload (never touching live api_key.json)
        legacy_fernet = crypto_utils._get_legacy_fernet()
        legacy_cipher = crypto_utils.encrypt_value(legacy_fernet, "AIzaLegacyKey001", prefix="enc:")
        self.assertTrue(legacy_cipher.startswith("enc:"))

        legacy_doc = {
            "last_cleared_month": "2026-12",
            "keys": [
                {
                    "id": "leg-1",
                    "provider": "Google API",
                    "model": "gemini-3.8-flash",
                    "key_string": legacy_cipher,
                    "is_active": True,
                }
            ],
        }
        with open(self.api_path, "w", encoding="utf-8") as f:
            json.dump(legacy_doc, f)

        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            loaded = key_manager.load_api_keys()
            self.assertEqual(loaded["keys"][0]["key_string"], "AIzaLegacyKey001")

            # Disk file must now be migrated 1-way to dpapi:
            with open(self.api_path, "r", encoding="utf-8") as f:
                migrated_disk = json.load(f)
            new_stored = migrated_disk["keys"][0]["key_string"]
            self.assertTrue(new_stored.startswith("dpapi:"))
            self.assertTrue(os.path.isfile(os.path.join(self.root, "api_key.dpapi")))

            # Subsequent load continues reading cleanly from dpapi:
            loaded_again = key_manager.load_api_keys()
            self.assertEqual(loaded_again["keys"][0]["key_string"], "AIzaLegacyKey001")

    def test_corrupt_api_key_not_overwritten_during_migration_and_dead_code_removed(self):
        raw_corrupt = '{"keys": [{"key_string": "enc:broken'
        with open(self.api_path, "w", encoding="utf-8") as f:
            f.write(raw_corrupt)

        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            loaded = key_manager.load_api_keys()
        self.assertEqual(loaded["keys"], [])
        with open(self.api_path, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), raw_corrupt)

        # Dead files and legacy static-DEK helpers removed
        for rel in ("core/_cache_config.py", "core/_fmt_helpers.py", "core/_ui_defaults.py"):
            self.assertFalse(os.path.exists(os.path.join(key_manager._BASE_DIR, rel)), f"Dead file still exists: {rel}")

        for dead_sym in ("_session_dek", "set_session_dek", "clear_session_dek", "migrate_keys_to_static_dek"):
            self.assertFalse(hasattr(key_manager, dead_sym), f"Dead symbol still on key_manager: {dead_sym}")

    def test_mixed_enc_and_corrupt_ciphertext_never_persists_failure_marker(self):
        legacy_cipher = crypto_utils.encrypt_value(
            crypto_utils._get_legacy_fernet(), "AIzaValidMixed001", prefix="enc:"
        )
        mixed_doc = {
            "last_cleared_month": "2026-12",
            "keys": [
                {
                    "id": "valid-enc",
                    "provider": "Google API",
                    "model": "gemini-3.8-flash",
                    "key_string": legacy_cipher,
                    "is_active": True,
                },
                {
                    "id": "bad-enc",
                    "provider": "Google API",
                    "model": "gemini-3.8-flash",
                    "key_string": "enc:corrupt_ciphertext_xyz",
                    "is_active": True,
                },
                {
                    "id": "bad-dpapi",
                    "provider": "Google API",
                    "model": "gemini-3.8-flash",
                    "key_string": "dpapi:corrupt_ciphertext_abc",
                    "is_active": True,
                },
            ],
        }
        with open(self.api_path, "w", encoding="utf-8") as f:
            json.dump(mixed_doc, f)

        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            loaded = key_manager.load_api_keys()
            with open(self.api_path, "r", encoding="utf-8") as f:
                raw_after = f.read()
            disk_after = json.loads(raw_after)
            reloaded = key_manager.load_api_keys()

        self.assertEqual(loaded["keys"][0]["key_string"], "AIzaValidMixed001")
        self.assertEqual(loaded["keys"][1]["key_string"], "[GIẢI MÃ THẤT BẠI]")
        self.assertEqual(loaded["keys"][2]["key_string"], "[GIẢI MÃ THẤT BẠI]")
        self.assertNotIn("[GIẢI MÃ THẤT BẠI]", raw_after)
        self.assertTrue(disk_after["keys"][0]["key_string"].startswith("dpapi:"))
        self.assertEqual(disk_after["keys"][1]["key_string"], "enc:corrupt_ciphertext_xyz")
        self.assertEqual(disk_after["keys"][2]["key_string"], "dpapi:corrupt_ciphertext_abc")
        self.assertEqual(reloaded["keys"][0]["key_string"], "AIzaValidMixed001")
        self.assertTrue(os.path.isfile(os.path.join(self.root, "api_key.dpapi")))

    def test_get_active_keys_migrates_and_returns_legacy_enc_key(self):
        legacy_cipher = crypto_utils.encrypt_value(
            crypto_utils._get_legacy_fernet(), "AIzaLegacyDirect001", prefix="enc:"
        )
        legacy_doc = {
            "last_cleared_month": "2026-12",
            "keys": [
                {
                    "id": "leg-direct",
                    "provider": "Google API",
                    "model": "gemini-3.8-flash",
                    "key_string": legacy_cipher,
                    "is_active": True,
                }
            ],
        }
        with open(self.api_path, "w", encoding="utf-8") as f:
            json.dump(legacy_doc, f)

        with patch.object(key_manager, "API_KEY_FILE", self.api_path), \
             patch.object(key_manager, "MODEL_CONFIG_FILE", self.mc_path):
            active = key_manager.get_active_keys("Google API", "gemini-3.8-flash")
            with open(self.api_path, "r", encoding="utf-8") as f:
                disk_after = json.load(f)

        self.assertEqual(active, ["AIzaLegacyDirect001"])
        self.assertTrue(disk_after["keys"][0]["key_string"].startswith("dpapi:"))


if __name__ == "__main__":
    unittest.main()

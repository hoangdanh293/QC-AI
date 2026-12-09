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

from core import key_manager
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
            self.assertEqual(key_manager.get_default_model_for_task("extraction"), ("Google API", "gemini-3.8-flash"))
            self.assertEqual(key_manager.get_default_model_for_task("fast", provider_preference="OpenAI"), ("OpenAI", "gpt-4o-mini"))
            # Unknown tier safely defaults to extraction
            self.assertEqual(key_manager.get_default_model_for_task("unknown_tier"), ("Google API", "gemini-3.8-flash"))


if __name__ == "__main__":
    unittest.main()

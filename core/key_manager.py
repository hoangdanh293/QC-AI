"""
API Key & Model Configuration Manager.
Protects API keys at rest using a randomly generated Fernet DEK wrapped by Windows DPAPI.
"""
from __future__ import annotations

import copy
import datetime
import logging
import os
from pathlib import Path
import tempfile

from cryptography.fernet import Fernet

from core.crypto_utils import (
    _ENC_PREFIX,
    decrypt_legacy_enc_value,
    decrypt_value,
    dpapi_protect,
    dpapi_unprotect,
    encrypt_value,
    is_encrypted,
)
from core.storage import BASE_DIR, atomic_write_json, get_path_lock, resolve_repo_path, safe_read_json

logger = logging.getLogger(__name__)

_BASE_DIR = BASE_DIR
API_KEY_FILE = resolve_repo_path("api_key.json", _BASE_DIR)
MODEL_CONFIG_FILE = resolve_repo_path("model_config.json", _BASE_DIR)

DEFAULT_MODELS = {
    "Google API": [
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
    ],
    "OpenAI": ["gpt-4o", "gpt-4o-mini"],
}

GOOGLE_MODEL_ALIASES = {
    "gemini-3.1-pro": "gemini-3.1-pro-preview",
    "gemini-3.5-pro": "gemini-4-neon",
    "gemini-3.7-flash": "gemini-3.8-flash",
    "gemini-3.5-flash": "gemini-3.8-flash",
    "gemini-1.5-pro": "gemini-4-neon",
    "gemini-1.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash": "gemini-3.8-flash",
    "gemini-2.5-pro": "gemini-4-neon",
    "gemini-2.5-flash": "gemini-3.8-flash",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
}

_TASK_TIER_PREFERENCES = {
    "reasoning": {
        "Google API": [
            "gemini-4-neon",
            "gemini-3.1-pro-preview",
            "gemini-4-carbon",
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
        ],
        "OpenAI": ["gpt-4o", "gpt-4o-mini"],
    },
    "extraction": {
        "Google API": [
            "gemini-3.8-flash",
            "gemini-4-hydrogen",
            "gemini-3.6-flash",
            "gemma-4-31b-it",
        ],
        "OpenAI": ["gpt-4o", "gpt-4o-mini"],
    },
    "fast": {
        "Google API": [
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
            "gemini-3.8-flash",
            "gemma-4-26b-a4b-it",
            "gemma-4-31b-it",
        ],
        "OpenAI": ["gpt-4o-mini", "gpt-4o"],
    },
}


def resolve_model_alias(model: str | None) -> str:
    """Resolve legacy/short Google model names to canonical live API model IDs."""
    cleaned = (model or "").strip()
    return GOOGLE_MODEL_ALIASES.get(cleaned, cleaned)


def _get_dpapi_dek_path() -> Path:
    """Return `.dpapi` sidecar path resolved adjacent to `API_KEY_FILE`."""
    return Path(os.path.abspath(os.fspath(API_KEY_FILE))).with_suffix(".dpapi")


def _atomic_write_bytes(target_path: Path, payload: bytes) -> None:
    target = Path(os.path.abspath(os.fspath(target_path)))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=str(target.parent),
            prefix=f".{target.name}.tmp_",
            suffix=".dpapi",
            delete=False,
        ) as f:
            tmp_path = f.name
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, str(target))
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError as rm_exc:
                logger.debug("Failed removing temp DPAPI file %s: %s", tmp_path, rm_exc)
        raise


def _get_fernet() -> Fernet:
    """
    Load or initialize the DPAPI-protected random 32-byte Fernet DEK stored in
    `Path(API_KEY_FILE).with_suffix(".dpapi")`.
    """
    dpapi_path = _get_dpapi_dek_path()
    with get_path_lock(dpapi_path):
        if dpapi_path.is_file() and dpapi_path.stat().st_size > 0:
            blob = dpapi_path.read_bytes()
            dek_bytes = dpapi_unprotect(blob)
            return Fernet(dek_bytes)

        dek_bytes = Fernet.generate_key()
        protected_blob = dpapi_protect(dek_bytes)
        _atomic_write_bytes(dpapi_path, protected_blob)
        return Fernet(dek_bytes)


# ══════════════════════════════════════════════
#  Model Config
# ══════════════════════════════════════════════

def load_model_config() -> dict:
    data, _meta = safe_read_json(
        MODEL_CONFIG_FILE,
        default_factory=lambda: copy.deepcopy(DEFAULT_MODELS),
        create_if_missing=True,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
        indent=4,
    )
    return data


def save_model_config(data: dict):
    atomic_write_json(MODEL_CONFIG_FILE, data, indent=4)


# ══════════════════════════════════════════════
#  API Key I/O  (with transparent DPAPI encryption & 1-way migration)
# ══════════════════════════════════════════════

def _init_api_key_data() -> dict:
    return {
        "last_cleared_month": datetime.date.today().strftime("%Y-%m"),
        "keys": [],
    }


def load_api_keys(fernet: Fernet | None = None) -> dict:
    """
    Load API keys from disk.
    Decrypts `dpapi:` (and legacy `enc:`) key_string values in memory.
    When `fernet is None`, seamlessly auto-migrates cleanly decrypted legacy `enc:`
    entries to `dpapi:` via `atomic_write_json` without touching corrupt files or
    persisting failed decryptions.
    """
    f = fernet or _get_fernet()

    data, meta = safe_read_json(
        API_KEY_FILE,
        default_factory=_init_api_key_data,
        create_if_missing=True,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
        indent=4,
    )

    can_migrate_disk = (
        fernet is None
        and meta.get("ok") is True
        and meta.get("status") == "ok"
        and os.path.isfile(API_KEY_FILE)
    )
    disk_copy = copy.deepcopy(data) if can_migrate_disk else None
    migrated_count = 0

    current_month = datetime.date.today().strftime("%Y-%m")
    if data.get("last_cleared_month") != current_month:
        data["last_cleared_month"] = current_month

    if not isinstance(data.get("keys"), list):
        data["keys"] = []

    if f is not None:
        for idx, item in enumerate(data.get("keys", [])):
            if not isinstance(item, dict):
                continue
            ks = item.get("key_string", "")
            if not is_encrypted(ks):
                continue

            if fernet is None and ks.startswith(_ENC_PREFIX):
                decrypted = decrypt_legacy_enc_value(ks)
                if decrypted:
                    item["key_string"] = decrypted
                    if (
                        disk_copy is not None
                        and isinstance(disk_copy.get("keys"), list)
                        and idx < len(disk_copy["keys"])
                        and isinstance(disk_copy["keys"][idx], dict)
                    ):
                        disk_copy["keys"][idx]["key_string"] = encrypt_value(f, decrypted)
                        migrated_count += 1
                else:
                    logger.warning("Failed migrating legacy enc: API key at index %d", idx)
                    item["key_string"] = "[GIẢI MÃ THẤT BẠI]"
            else:
                decrypted = decrypt_value(f, ks)
                item["key_string"] = decrypted if decrypted else "[GIẢI MÃ THẤT BẠI]"

    if can_migrate_disk and disk_copy is not None and migrated_count > 0:
        atomic_write_json(API_KEY_FILE, disk_copy, indent=4)

    return data


def save_api_keys(data: dict, fernet: Fernet | None = None):
    """
    Save API keys to disk.
    Encrypts plaintext `key_string` values with the DPAPI-protected DEK (`dpapi:`)
    before writing atomically.
    """
    f = fernet or _get_fernet()

    # Work on a deep copy so we don't mutate in-memory data
    data_to_write = copy.deepcopy(data)

    if f is not None:
        for item in data_to_write.get("keys", []):
            if isinstance(item, dict):
                ks = item.get("key_string", "")
                if ks and not is_encrypted(ks) and ks != "[GIẢI MÃ THẤT BẠI]":
                    item["key_string"] = encrypt_value(f, ks)

    atomic_write_json(API_KEY_FILE, data_to_write, indent=4)


def get_active_keys(provider: str, model: str, fernet: Fernet | None = None) -> list[str]:
    """
    Return a list of decrypted, active key strings matching provider + model.
    Resolves both requested model and stored key model through resolve_model_alias()
    so legacy model IDs (e.g. gemini-3.7-flash, gemini-3.1-pro) remain compatible.
    """
    data = load_api_keys(fernet=fernet)
    target_model = resolve_model_alias(model)

    active = []
    for item in data.get("keys", []):
        item_model = resolve_model_alias(item.get("model"))
        if (
            item.get("provider") == provider
            and item_model == target_model
            and item.get("is_active") is True
        ):
            ks = item.get("key_string", "")
            if ks and ks != "[GIẢI MÃ THẤT BẠI]" and not is_encrypted(ks):
                active.append(ks)
    return active


def get_default_model_for_task(
    task_tier: str,
    provider_preference: str | None = None,
) -> tuple[str, str]:
    """
    Resolve (provider, canonical_model) for a task tier ('reasoning', 'extraction', 'fast')
    using configured model_config.json and active api_key.json entries.
    Unknown task_tier values safely default to 'extraction'.
    """
    tier_key = (task_tier or "").strip().lower()
    if tier_key not in _TASK_TIER_PREFERENCES:
        tier_key = "extraction"
    tier_prefs = _TASK_TIER_PREFERENCES[tier_key]

    try:
        raw_config = load_model_config()
        if not isinstance(raw_config, dict):
            raw_config = {}
    except Exception as exc:
        logger.warning("Failed loading model_config.json: %s", exc)
        raw_config = {}

    normalized_config: dict[str, list[str]] = {}
    for prov in ("Google API", "OpenAI"):
        raw_list = raw_config.get(prov)
        if not isinstance(raw_list, list) or not raw_list:
            raw_list = DEFAULT_MODELS.get(prov, [])
        seen: set[str] = set()
        deduped: list[str] = []
        for m in raw_list:
            canon = resolve_model_alias(m)
            if canon and canon not in seen:
                seen.add(canon)
                deduped.append(canon)
        normalized_config[prov] = deduped or list(DEFAULT_MODELS.get(prov, []))

    try:
        key_data = load_api_keys()
        if not isinstance(key_data, dict):
            key_data = {}
    except Exception as exc:
        logger.warning("Failed loading api_key.json: %s", exc)
        key_data = {}

    active_model_keys: set[tuple[str, str]] = set()
    active_providers: set[str] = set()
    for item in key_data.get("keys", []):
        if item.get("is_active") is not True:
            continue
        ks = item.get("key_string", "")
        if not ks or ks == "[GIẢI MÃ THẤT BẠI]" or is_encrypted(ks):
            continue
        prov = item.get("provider")
        canon_model = resolve_model_alias(item.get("model"))
        if prov:
            active_providers.add(prov)
            if canon_model:
                active_model_keys.add((prov, canon_model))

    pref = (provider_preference or "").strip() or None
    if pref in ("Google API", "OpenAI"):
        chosen_provider = pref
    elif "Google API" in active_providers or not active_providers:
        chosen_provider = "Google API"
    else:
        chosen_provider = "OpenAI"

    def _pick_for_provider(prov: str) -> tuple[str, str]:
        config_models = normalized_config.get(prov, [])
        config_set = set(config_models)
        candidates = tier_prefs.get(prov, [])
        for candidate in candidates:
            if candidate in config_set and (prov, candidate) in active_model_keys:
                return (prov, candidate)
        first_in_config = next((c for c in candidates if c in config_set), None)
        if not first_in_config:
            first_in_config = config_models[0] if config_models else candidates[0]
        return (prov, first_in_config)

    if chosen_provider in active_providers or pref is not None:
        return _pick_for_provider(chosen_provider)

    other_provider = "OpenAI" if chosen_provider == "Google API" else "Google API"
    if other_provider in active_providers:
        return _pick_for_provider(other_provider)

    return _pick_for_provider(chosen_provider)

"""
API Key & Model Configuration Manager.
Supports transparent encryption/decryption via an active session DEK.
"""
import copy
import json
import os
import datetime
import uuid
from cryptography.fernet import Fernet
from core.crypto_utils import encrypt_value, decrypt_value, is_encrypted
from core.storage import BASE_DIR, atomic_write_json, resolve_repo_path, safe_read_json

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

# ── Session DEK singleton (set once when user logs in) ──
_session_dek: bytes | None = None


def set_session_dek(dek_raw: bytes):
    """Called by UI after successful login to activate encryption."""
    global _session_dek
    _session_dek = dek_raw


def clear_session_dek():
    """Clear the session DEK on logout."""
    global _session_dek
    _session_dek = None


def _get_static_fernet() -> Fernet:
    from core.crypto_utils import derive_fernet_key
    return derive_fernet_key("QC_AI_CPC1HN_STATIC_DEK_SECRET_KEY")


def _get_fernet() -> Fernet | None:
    # Luôn sử dụng static key để mã hóa/giải mã API keys trên đĩa.
    # Nhờ vậy hệ thống có thể tự động giải mã khóa để gọi AI mà không cần đăng nhập trước.
    return _get_static_fernet()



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
#  API Key I/O  (with transparent encryption)
# ══════════════════════════════════════════════

def _init_api_key_data() -> dict:
    return {
        "last_cleared_month": datetime.date.today().strftime("%Y-%m"),
        "keys": []
    }


def load_api_keys(fernet: Fernet | None = None) -> dict:
    """
    Load API keys from disk.
    If a Fernet key is provided (or a session DEK is active),
    key_string values are decrypted before returning.
    """
    f = fernet or _get_fernet()

    data, _meta = safe_read_json(
        API_KEY_FILE,
        default_factory=_init_api_key_data,
        create_if_missing=True,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
        indent=4,
    )

    # Ghi lại tháng hiện tại nếu chưa có (không tự động xóa keys)
    current_month = datetime.date.today().strftime("%Y-%m")
    if data.get("last_cleared_month") != current_month:
        data["last_cleared_month"] = current_month
        # Lưu ý: KHÔNG xóa keys khi đổi tháng (đã tắt tính năng auto-clear)

    if not isinstance(data.get("keys"), list):
        data["keys"] = []

    # Decrypt key_string values in memory (never write back here)
    if f is not None:
        for item in data.get("keys", []):
            if isinstance(item, dict) and is_encrypted(item.get("key_string", "")):
                decrypted = decrypt_value(f, item["key_string"])
                item["key_string"] = decrypted if decrypted else "[GIẢI MÃ THẤT BẠI]"

    return data


def save_api_keys(data: dict, fernet: Fernet | None = None):
    """
    Save API keys to disk.
    If a Fernet key is provided (or a session DEK is active),
    key_string values are encrypted before writing.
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
    f = fernet or _get_fernet()
    data = load_api_keys(fernet=f)
    target_model = resolve_model_alias(model)

    active = []
    for item in data.get("keys", []):
        item_model = resolve_model_alias(item.get("model"))
        if (item.get("provider") == provider
                and item_model == target_model
                and item.get("is_active") is True):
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
    except Exception:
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
    except Exception:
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
        # 4a: First tier candidate in model_config with a model-specific (or alias-matched) active key
        for candidate in candidates:
            if candidate in config_set and (prov, candidate) in active_model_keys:
                return (prov, candidate)
        # First tier candidate present in model_config (used by 4b & 4c)
        first_in_config = next((c for c in candidates if c in config_set), None)
        if not first_in_config:
            first_in_config = config_models[0] if config_models else candidates[0]
        return (prov, first_in_config)

    if chosen_provider in active_providers or pref is not None:
        return _pick_for_provider(chosen_provider)

    other_provider = "OpenAI" if chosen_provider == "Google API" else "Google API"
    if other_provider in active_providers:
        return _pick_for_provider(other_provider)

    # 4c: No active keys anywhere
    return _pick_for_provider(chosen_provider)


def migrate_keys_to_static_dek(user_dek: bytes):
    """
    Di chuyển các API key từ mã hóa bằng user_dek sang static_dek.
    Hàm này được gọi một lần khi người dùng đăng nhập thành công.
    """
    user_fernet = Fernet(user_dek)
    
    if os.path.exists(API_KEY_FILE):
        data, meta = safe_read_json(
            API_KEY_FILE,
            default_factory=dict,
            create_if_missing=False,
            expected_type=dict,
            allow_overwrite_on_corrupt=False,
        )
        if not meta["ok"] or meta["status"] == "missing":
            return
        
        # Giải mã bằng user key cũ
        for item in data.get("keys", []):
            ks = item.get("key_string", "")
            if ks and ks.startswith("enc:"):
                try:
                    dec = decrypt_value(user_fernet, ks)
                    if dec:
                        item["key_string"] = dec
                except Exception:
                    pass
        
        # Lưu lại tự động mã hóa bằng static key mới
        save_api_keys(data)
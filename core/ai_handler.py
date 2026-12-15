import base64
from collections import OrderedDict
import hashlib
import io
import logging
import random
import threading
import time


class MaxTokensTruncatedError(RuntimeError):
    """Raised when an AI response is truncated due to reaching max_tokens/MAX_TOKENS."""

    def __init__(self, partial_text: str = "", model: str = "", message: str | None = None):
        self.partial_text = partial_text or ""
        self.model = model or ""
        msg = message or f"Response from model '{self.model}' was truncated (MAX_TOKENS)."
        super().__init__(msg)


from google import genai
from google.genai import types
import openai
from core.ai_runtime_status import (
    begin_ai_call,
    finish_ai_call,
    mark_ai_call_fallback,
)
from core.crypto_utils import is_encrypted
from core.key_manager import (
    GOOGLE_MODEL_ALIASES,
    get_active_keys,
    get_default_model_for_task,
    resolve_model_alias,
)
from core.model_routing import (
    get_fallback_chain_for_task,
    get_tier_config,
    load_routing_config,
)
from core.processing.prompt_builders import STATIC_PROMPT_BOUNDARY
from core.processing.schemas import (
    compact_schema_hint,
    to_gemini_schema,
    to_openai_response_format,
)
from core.token_tracker import (
    extract_google_usage,
    extract_openai_usage,
    record_token_usage,
)

logger = logging.getLogger(__name__)

DEEPSEEK_BASE_URL = "https://api.deepseek.com"
_SUPPORTED_PROVIDERS = ("Google API", "DeepSeek", "OpenAI")

MIN_CACHE_CHARS = 4096
_FILES_CACHE_TTL_SECONDS = 36 * 3600
_FILES_CACHE_MAXSIZE = 256
_CONTEXT_CACHE_TTL_SECONDS = 600
_CONTEXT_CACHE_MAXSIZE = 128

_FILES_CACHE_LOCK = threading.RLock()
_FILES_CACHE: OrderedDict[tuple[str, str], dict] = OrderedDict()

_CONTEXT_CACHE_LOCK = threading.RLock()
_CONTEXT_CACHE: OrderedDict[tuple[str, str, str], dict] = OrderedDict()

_KEY_COOLDOWN_DEFAULT_SECONDS = 300.0
_KEY_COOLDOWN_DAILY_SECONDS = 1800.0
_KEY_STATE_LOCK = threading.RLock()
_KEY_COOLDOWN_UNTIL: dict[tuple[str, str], float] = {}
_LAST_SUCCESS_KEY: dict[tuple[str, str], str] = {}

_MODELS_SUPPORTING_MINIMAL_THINKING: frozenset[str] = frozenset({
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
})
_MODELS_SUPPORTING_XHIGH_THINKING: frozenset[str] = frozenset({
    "gemini-4-neon",
    "gemini-4-hydrogen",
})

GOOGLE_FALLBACK_MODELS = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
]

_GEMINI_25_THINKING_BUDGETS = {
    "none": 0,
    "off": 0,
    "disabled": 0,
    "minimal": 0,
    "low": 1024,
    "medium": 4096,
    "high": 8192,
    "xhigh": 16384,
    "auto": -1,
    "dynamic": -1,
}


def _resolve_google_model(model: str) -> str:
    """Map legacy/short Google model names to live API model IDs."""
    return resolve_model_alias(model)


def _is_usable_key(ks) -> bool:
    """Return True if key_string is non-empty, decrypted, and usable."""
    if not isinstance(ks, str):
        return False
    cleaned = ks.strip()
    return (
        bool(cleaned)
        and cleaned != "[GIẢI MÃ THẤT BẠI]"
        and not is_encrypted(cleaned)
    )


def _is_quota_429_error(err: Exception) -> bool:
    """Return True if err indicates a 429 / quota / rate-limit response."""
    msg = str(err).lower()
    return any(
        tok in msg
        for tok in ("429", "resource_exhausted", "rate_limit", "rate limit", "quota")
    )


def _mark_key_cooldown(provider: str, key: str, err: Exception) -> None:
    """Put (provider, hashed_key) in in-memory cooldown when a 429/quota error occurs."""
    if not _is_quota_429_error(err):
        return
    msg = str(err).lower()
    duration = (
        _KEY_COOLDOWN_DAILY_SECONDS
        if any(tok in msg for tok in ("perday", "per_day", "limit: 0", "limit:0", "daily"))
        else _KEY_COOLDOWN_DEFAULT_SECONDS
    )
    with _KEY_STATE_LOCK:
        _KEY_COOLDOWN_UNTIL[(provider, _hash_api_key(key))] = time.time() + duration


def _mark_key_success(provider: str, model: str, key: str) -> None:
    """Record last successful key for sticky affinity and clear any prior cooldown."""
    with _KEY_STATE_LOCK:
        _LAST_SUCCESS_KEY[(provider, model)] = key
        _KEY_COOLDOWN_UNTIL.pop((provider, _hash_api_key(key)), None)


def _get_keys_to_try(provider: str, model: str) -> list[str]:
    """Fetch active keys for (provider, model), ordered by sticky affinity & 429 cooldown."""
    raw_keys = [ks for ks in (get_active_keys(provider, model) or []) if _is_usable_key(ks)]
    if not raw_keys:
        from core.key_manager import load_api_keys
        try:
            key_data = load_api_keys()
            raw_keys = [
                item["key_string"] for item in key_data.get("keys", [])
                if item.get("provider") == provider
                and item.get("is_active") is True
                and _is_usable_key(item.get("key_string", ""))
            ]
        except Exception as e:
            logger.debug("Fallback load_api_keys failed for %s: %s", provider, e)

    if not raw_keys:
        raise Exception(
            f"Không có API Key nào được kích hoạt cho mô hình '{model}' thuộc nhà cung cấp '{provider}'! Vui lòng vào Cấu hình để cấp phát."
        )

    deduped: list[str] = []
    seen_keys: set[str] = set()
    for ks in raw_keys:
        norm = ks.strip()
        if norm not in seen_keys:
            seen_keys.add(norm)
            deduped.append(ks)

    with _KEY_STATE_LOCK:
        now = time.time()
        expired = [ck for ck, until in _KEY_COOLDOWN_UNTIL.items() if until <= now]
        for ck in expired:
            _KEY_COOLDOWN_UNTIL.pop(ck, None)

        healthy: list[str] = []
        cooling_pairs: list[tuple[float, str]] = []
        for k in deduped:
            until = _KEY_COOLDOWN_UNTIL.get((provider, _hash_api_key(k)))
            if until is not None and until > now:
                cooling_pairs.append((until, k))
            else:
                healthy.append(k)

        cooling_pairs.sort(key=lambda pair: pair[0])
        cooling = [k for _, k in cooling_pairs]

        preferred = _LAST_SUCCESS_KEY.get((provider, model))
        if preferred and preferred in healthy:
            healthy = [preferred] + [k for k in healthy if k != preferred]

    return healthy + cooling


def _classify_google_error(err: Exception) -> str:
    """
    Classify a Google API exception:
    - 'key_rotate': auth/billing/quota/429 -> rotate immediately to next key
    - 'model_unavailable': 404 not_found / 400 unsupported -> skip remaining keys on this model
    - 'transient': 500/502/503/504/timeout -> bounded retry on current key, then rotate
    - 'other': rotate to next key
    """
    msg = str(err).lower()
    if any(tok in msg for tok in (
        "401", "402", "403", "429", "quota", "resource_exhausted",
        "rate_limit", "rate limit", "permission_denied", "unauthenticated",
        "billing", "api key", "api_key", "invalid_api_key",
    )):
        return "key_rotate"
    if any(tok in msg for tok in (
        "404", "not_found", "not found", "model_not_found",
        "400", "unsupported", "invalid_argument",
    )):
        return "model_unavailable"
    if any(tok in msg for tok in (
        "500", "502", "503", "504", "unavailable", "overloaded", "timeout", "timed out",
    )):
        return "transient"
    return "other"


def _build_google_client(key: str):
    retry_options = types.HttpRetryOptions(
        initial_delay=1.0,
        attempts=2,
        http_status_codes=[429, 500, 502, 503, 504],
    )
    return genai.Client(
        api_key=key.strip(),
        http_options=types.HttpOptions(
            timeout=120_000,
            retry_options=retry_options,
            client_args={"timeout": 120.0},
        ),
    )


def _expects_array_output(system_instruction: str, user_content: str = "") -> bool:
    """Return True when system_instruction or user_content explicitly expects a JSON array."""
    combined = f"{system_instruction or ''}\n{user_content or ''}".lower()
    return (
        "json array" in combined
        or "mang rong: []" in combined
        or "mảng rỗng: []" in combined
        or "tra ve duy nhat mot json array" in combined
        or "trả về duy nhất một json array" in combined
        or "mảng json" in combined
    )


def _build_gemma_json_prefix(system_instruction: str, user_content: str = "", is_json: bool = False) -> str:
    """Build JSON framing prefix for legacy Gemma paths without forcing '{' on array prompts."""
    if not is_json:
        return ""
    if _expects_array_output(system_instruction, user_content):
        return (
            "CRITICAL INSTRUCTION: Your response MUST be ONLY a valid JSON array. "
            "Start your response IMMEDIATELY with '[' and end with ']'. "
            "No preamble, no explanation, no markdown code blocks.\n\n"
        )
    return (
        "CRITICAL INSTRUCTION: Your response MUST be ONLY a valid JSON object. "
        "Start your response IMMEDIATELY with '{' and end with '}'. "
        "No preamble, no explanation, no markdown code blocks.\n\n"
    )


def _build_thinking_config(target_model: str, thinking_level) -> types.ThinkingConfig | None:
    """Build generation-appropriate ThinkingConfig for Gemini models (omit for Gemma/others)."""
    if thinking_level is None:
        return None
    bare_model = (target_model or "").lower().removeprefix("models/")
    if "gemma" in bare_model:
        return None

    raw_val = thinking_level.value if isinstance(thinking_level, types.ThinkingLevel) else thinking_level

    # Gemini 3.x / 4.x: strictly thinking_level (NEVER thinking_budget)
    if bare_model.startswith("gemini-3") or bare_model.startswith("gemini-4"):
        if isinstance(raw_val, str):
            level_str = raw_val.strip().lower()
            if not level_str:
                return None
            if level_str == "minimal" and bare_model not in _MODELS_SUPPORTING_MINIMAL_THINKING:
                level_str = "low"
            elif level_str == "xhigh" and bare_model not in _MODELS_SUPPORTING_XHIGH_THINKING:
                level_str = "high"
            return types.ThinkingConfig(thinking_level=level_str)
        return None

    # Gemini 2.5.x: strictly thinking_budget (NEVER thinking_level)
    if bare_model.startswith("gemini-2.5"):
        if isinstance(raw_val, bool):
            return None
        if isinstance(raw_val, int):
            return types.ThinkingConfig(thinking_budget=raw_val)
        val_str = str(raw_val).strip().lower()
        if not val_str:
            return None
        if val_str.lstrip("-").isdigit():
            return types.ThinkingConfig(thinking_budget=int(val_str))
        budget = _GEMINI_25_THINKING_BUDGETS.get(val_str, 1024)
        return types.ThinkingConfig(thinking_budget=budget)

    return None


def _check_finish_reason_max_tokens(response, target_model: str) -> bool:
    """Log a warning and return True if response finish_reason indicates max_tokens truncation."""
    try:
        candidates = getattr(response, "candidates", None)
        if candidates:
            finish_reason = getattr(candidates[0], "finish_reason", None)
            if finish_reason is not None and (
                finish_reason == types.FinishReason.MAX_TOKENS
                or str(finish_reason).upper().endswith("MAX_TOKENS")
            ):
                logger.warning(
                    "Response from model '%s' may be truncated (finish_reason=%s).",
                    target_model,
                    finish_reason,
                )
                return True

        choices = getattr(response, "choices", None)
        if choices:
            finish_reason = getattr(choices[0], "finish_reason", None)
            if finish_reason is not None and str(finish_reason).strip().lower() == "length":
                logger.warning(
                    "Response from model '%s' may be truncated (finish_reason=%s).",
                    target_model,
                    finish_reason,
                )
                return True
    except Exception as e:
        logger.debug("Could not inspect finish_reason for %s: %s", target_model, e)
    return False


def _extract_pdf_for_openai(pdf_bytes: bytes, file_label: str, max_vision_pages: int = 6) -> list[dict]:
    """Extract PDF text/images for OpenAI/DeepSeek; delegates to file_ingestion when available."""
    try:
        import core.processing.file_ingestion as file_ingestion
        ext_fn = getattr(file_ingestion, "extract_pdf_for_openai_parts", None)
        if callable(ext_fn):
            return ext_fn(pdf_bytes, file_label, max_vision_pages=max_vision_pages)
    except Exception as exc:
        logger.debug("file_ingestion.extract_pdf_for_openai_parts fallback: %s", exc)

    import fitz

    parts = []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_texts = [(page.get_text("text") or "") for page in doc]
        extracted_text = "\n".join(page_texts).strip()
        if len(extracted_text) >= 40:
            parts.append({
                "type": "text",
                "text": f"Nội dung PDF {file_label}:\n{extracted_text}",
            })
        else:
            limit = max_vision_pages if (max_vision_pages and max_vision_pages > 0) else len(doc)
            max_pages = min(limit, len(doc))
            for page_idx in range(max_pages):
                pix = doc[page_idx].get_pixmap(dpi=150)
                png_b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
                parts.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/png;base64,{png_b64}"
                    },
                })
    finally:
        doc.close()
    return parts


def _build_openai_user_content(user_content: str, files=None) -> list[dict]:
    """Build OpenAI multimodal message content array supporting images, text, and PDFs."""
    messages_content = []
    if files:
        for f in files:
            mime_type = f.get("mime_type", "")
            file_label = f.get("file_name") or f.get("name", "file")
            file_data = f.get("data", "")
            if mime_type.startswith("image/"):
                messages_content.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{mime_type};base64,{file_data}"
                    },
                })
            elif mime_type.startswith("text/"):
                try:
                    text_content = base64.b64decode(file_data).decode("utf-8", errors="replace")
                    messages_content.append({
                        "type": "text",
                        "text": f"Nội dung file {file_label}:\n{text_content}",
                    })
                except Exception as text_err:
                    logger.debug("Failed to decode text attachment '%s': %s", file_label, text_err)
            elif mime_type == "application/pdf" or str(file_label).lower().endswith(".pdf"):
                try:
                    pdf_bytes = base64.b64decode(file_data)
                    messages_content.extend(_extract_pdf_for_openai(pdf_bytes, file_label))
                except Exception as pdf_err:
                    logger.warning("Failed to extract PDF '%s' for OpenAI: %s", file_label, pdf_err)

    messages_content.append({
        "type": "text",
        "text": user_content,
    })
    return messages_content


def clear_ai_caches() -> None:
    """Clear in-memory Gemini Files API, Explicit Context, and Key State Caches."""
    with _FILES_CACHE_LOCK:
        _FILES_CACHE.clear()
    with _CONTEXT_CACHE_LOCK:
        _CONTEXT_CACHE.clear()
    with _KEY_STATE_LOCK:
        _KEY_COOLDOWN_UNTIL.clear()
        _LAST_SUCCESS_KEY.clear()


def _hash_api_key(api_key: str | None) -> str:
    if not isinstance(api_key, str) or not api_key.strip():
        return "anon"
    return hashlib.sha256(api_key.strip().encode("utf-8")).hexdigest()


def _split_system_instruction(system_instruction: str | None) -> tuple[str, str]:
    """Split system_instruction at STATIC_PROMPT_BOUNDARY into (static_prefix, dynamic_tail)."""
    if not system_instruction:
        return "", ""
    if STATIC_PROMPT_BOUNDARY in system_instruction:
        static_prefix, dynamic_tail = system_instruction.split(STATIC_PROMPT_BOUNDARY, 1)
        return static_prefix, dynamic_tail
    return system_instruction, ""


def _evict_file_cache_keys(cache_keys: list[tuple[str, str]]) -> None:
    if not cache_keys:
        return
    with _FILES_CACHE_LOCK:
        for ck in cache_keys:
            _FILES_CACHE.pop(ck, None)


def _evict_context_cache_key(cache_key: tuple[str, str, str] | None) -> None:
    if not cache_key:
        return
    with _CONTEXT_CACHE_LOCK:
        _CONTEXT_CACHE.pop(cache_key, None)


def _get_or_upload_google_file_part(
    client,
    file_bytes: bytes,
    mime_type: str,
    file_label: str,
    api_key_hash: str,
    force_reupload: bool = False,
) -> tuple[types.Part, tuple[str, str], bool]:
    """
    Return (Part, cache_key, used_uri).
    Uses thread-safe TTL cache keyed by (sha256(file_bytes), api_key_hash).
    Falls back safely to types.Part.from_bytes on any upload or validation error.
    """
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()
    cache_key = (file_sha256, api_key_hash)
    now = time.time()

    if not force_reupload:
        with _FILES_CACHE_LOCK:
            entry = _FILES_CACHE.get(cache_key)
            if entry is not None:
                if (now - entry["created_at"]) < _FILES_CACHE_TTL_SECONDS:
                    _FILES_CACHE.move_to_end(cache_key)
                    return (
                        types.Part.from_uri(
                            file_uri=entry["file_uri"],
                            mime_type=entry["mime_type"],
                        ),
                        cache_key,
                        True,
                    )
                _FILES_CACHE.pop(cache_key, None)
    else:
        with _FILES_CACHE_LOCK:
            _FILES_CACHE.pop(cache_key, None)

    try:
        uploaded = client.files.upload(
            file=io.BytesIO(file_bytes),
            config=types.UploadFileConfig(
                mime_type=mime_type,
                display_name=str(file_label or "attachment"),
            ),
        )
        file_uri = getattr(uploaded, "uri", None)
        file_name = getattr(uploaded, "name", None)
        state = getattr(uploaded, "state", None)
        if state is not None and str(state).upper().endswith("FAILED"):
            raise RuntimeError(f"Uploaded file state={state}")
        if not isinstance(file_uri, str) or not file_uri.strip():
            raise ValueError("Invalid file_uri returned by client.files.upload")

        entry = {
            "file_uri": file_uri.strip(),
            "file_name": file_name.strip() if isinstance(file_name, str) else "",
            "mime_type": mime_type,
            "created_at": time.time(),
        }
        with _FILES_CACHE_LOCK:
            _FILES_CACHE[cache_key] = entry
            _FILES_CACHE.move_to_end(cache_key)
            while len(_FILES_CACHE) > _FILES_CACHE_MAXSIZE:
                _FILES_CACHE.popitem(last=False)

        return (
            types.Part.from_uri(file_uri=entry["file_uri"], mime_type=mime_type),
            cache_key,
            True,
        )
    except Exception as upload_err:
        logger.debug("Gemini Files API upload failed for '%s', falling back to inline bytes: %s", file_label, upload_err)
        return types.Part.from_bytes(data=file_bytes, mime_type=mime_type), cache_key, False


def _get_or_create_context_cache(
    client,
    bare_model: str,
    target_model: str,
    static_prefix: str,
    api_key_hash: str,
) -> tuple[str | None, tuple[str, str, str]]:
    """
    Return (cache_name_or_None, cache_key).
    Thread-safe cache keyed by (bare_model, sha256(static_prefix), api_key_hash).
    Only returns a cache_name when isinstance(cache_name, str) and non-empty.
    """
    prefix_sha256 = hashlib.sha256(static_prefix.encode("utf-8")).hexdigest()
    cache_key = (bare_model, prefix_sha256, api_key_hash)
    now = time.time()

    with _CONTEXT_CACHE_LOCK:
        entry = _CONTEXT_CACHE.get(cache_key)
        if entry is not None:
            if now < entry["expires_at"]:
                _CONTEXT_CACHE.move_to_end(cache_key)
                return entry.get("cache_name"), cache_key
            _CONTEXT_CACHE.pop(cache_key, None)

    try:
        cache_obj = client.caches.create(
            model=target_model,
            config=types.CreateCachedContentConfig(
                ttl=f"{_CONTEXT_CACHE_TTL_SECONDS}s",
                system_instruction=static_prefix,
            ),
        )
        cache_name = getattr(cache_obj, "name", None)
        if not isinstance(cache_name, str) or not cache_name.strip():
            logger.debug("Ignoring non-string cache_name from client.caches.create: %r", type(cache_name).__name__)
            return None, cache_key

        clean_name = cache_name.strip()
        expires_at = time.time() + max(60, _CONTEXT_CACHE_TTL_SECONDS - 30)
        with _CONTEXT_CACHE_LOCK:
            _CONTEXT_CACHE[cache_key] = {
                "cache_name": clean_name,
                "expires_at": expires_at,
            }
            _CONTEXT_CACHE.move_to_end(cache_key)
            while len(_CONTEXT_CACHE) > _CONTEXT_CACHE_MAXSIZE:
                _CONTEXT_CACHE.popitem(last=False)
        return clean_name, cache_key
    except Exception as cache_err:
        err_msg = str(cache_err).lower()
        is_deterministic_ineligible = any(
            tok in err_msg
            for tok in ("too small", "min", "minimum", "unsupported", "not support", "invalid_argument")
        )
        if is_deterministic_ineligible:
            with _CONTEXT_CACHE_LOCK:
                _CONTEXT_CACHE[cache_key] = {
                    "cache_name": None,
                    "expires_at": time.time() + _CONTEXT_CACHE_TTL_SECONDS,
                }
                _CONTEXT_CACHE.move_to_end(cache_key)
                while len(_CONTEXT_CACHE) > _CONTEXT_CACHE_MAXSIZE:
                    _CONTEXT_CACHE.popitem(last=False)
        logger.debug(
            "Explicit Context Caching skipped for model '%s' (falling back to standard system_instruction): %s",
            target_model,
            cache_err,
        )
        return None, cache_key


def _is_stale_cache_error(err: Exception, cache_meta: dict) -> bool:
    """Return True if err likely stems from a stale file URI or expired/invalid explicit cache."""
    if not (cache_meta.get("used_file_cache") or cache_meta.get("used_explicit_cache")):
        return False
    msg = str(err).lower()
    if any(
        tok in msg
        for tok in (
            "403", "404", "not_found", "not found", "permission_denied",
            "permission", "file", "uri", "cached", "cache", "expired",
        )
    ):
        return True
    if cache_meta.get("used_explicit_cache") and any(
        tok in msg for tok in ("400", "invalid_argument")
    ):
        return True
    return False


def _build_google_contents_and_config(
    target_model: str,
    system_instruction: str,
    user_content: str,
    is_json: bool,
    temperature: float,
    safety_settings: list,
    files=None,
    response_schema=None,
    thinking_level=None,
    max_output_tokens=None,
    client=None,
    api_key: str | None = None,
    allow_file_cache: bool = True,
    allow_context_cache: bool = False,
    force_file_reupload: bool = False,
    cache_meta: dict | None = None,
):
    """Build Google GenAI contents and GenerateContentConfig using target_model (already resolved)."""
    bare_model = (target_model or "").lower().removeprefix("models/")
    is_gemma = "gemma" in bare_model
    is_gemma_4 = bare_model.startswith("gemma-4")
    is_gemini = bare_model.startswith("gemini") and not is_gemma
    api_key_hash = _hash_api_key(api_key)

    config_args = {
        "temperature": temperature,
        "safety_settings": safety_settings,
    }
    if max_output_tokens is not None:
        config_args["max_output_tokens"] = max_output_tokens

    thinking_cfg = _build_thinking_config(bare_model, thinking_level)
    if thinking_cfg is not None:
        config_args["thinking_config"] = thinking_cfg

    file_cache_keys: list[tuple[str, str]] = []
    used_file_cache = False
    used_explicit_cache = False
    context_cache_key: tuple[str, str, str] | None = None

    def _attach_files(prompt_text: str):
        nonlocal used_file_cache
        if not files:
            return prompt_text
        parts = []
        for f in files:
            file_bytes = base64.b64decode(f["data"])
            mime_type = f.get("mime_type", "application/octet-stream")
            file_label = f.get("file_name") or f.get("name") or "attachment"
            if is_gemini and client is not None and allow_file_cache and file_bytes:
                part, f_key, used_uri = _get_or_upload_google_file_part(
                    client=client,
                    file_bytes=file_bytes,
                    mime_type=mime_type,
                    file_label=file_label,
                    api_key_hash=api_key_hash,
                    force_reupload=force_file_reupload,
                )
                if used_uri:
                    used_file_cache = True
                    file_cache_keys.append(f_key)
                parts.append(part)
            else:
                parts.append(types.Part.from_bytes(data=file_bytes, mime_type=mime_type))
        parts.append(prompt_text)
        return parts

    if is_gemma and not is_gemma_4:
        json_enforce_prefix = _build_gemma_json_prefix(system_instruction, user_content, is_json)
        gemma_prompt = f"{json_enforce_prefix}{system_instruction}\n\nYêu cầu:\n{user_content}"
        contents = _attach_files(gemma_prompt)
    else:
        if (is_gemini or is_gemma_4) and is_json:
            config_args["response_mime_type"] = "application/json"
        if response_schema is not None and (is_gemini or is_gemma_4):
            gemini_schema = to_gemini_schema(response_schema) if isinstance(response_schema, dict) else response_schema
            config_args["response_schema"] = gemini_schema
            config_args.setdefault("response_mime_type", "application/json")

        static_prefix, dynamic_tail = _split_system_instruction(system_instruction)
        cache_name = None
        c_key = None
        if (
            is_gemini
            and not bare_model.startswith("gemini-4")
            and client is not None
            and allow_context_cache
            and len(static_prefix) >= MIN_CACHE_CHARS
        ):
            cache_name, c_key = _get_or_create_context_cache(
                client=client,
                bare_model=bare_model,
                target_model=target_model,
                static_prefix=static_prefix,
                api_key_hash=api_key_hash,
            )

        if isinstance(cache_name, str) and cache_name.strip():
            # google-genai==2.7.0 rule: NEVER pass system_instruction alongside cached_content
            config_args["cached_content"] = cache_name.strip()
            used_explicit_cache = True
            context_cache_key = c_key
            dyn_clean = dynamic_tail.strip()
            effective_prompt = f"{dyn_clean}\n\n{user_content}" if dyn_clean else user_content
            contents = _attach_files(effective_prompt)
        else:
            dyn_clean = dynamic_tail.strip()
            if dyn_clean and static_prefix.strip():
                config_args["system_instruction"] = static_prefix.strip()
                effective_prompt = f"{dyn_clean}\n\n{user_content}"
            else:
                config_args["system_instruction"] = system_instruction
                effective_prompt = user_content
            contents = _attach_files(effective_prompt)

    if cache_meta is not None:
        cache_meta.update(
            {
                "used_file_cache": used_file_cache,
                "used_explicit_cache": used_explicit_cache,
                "file_cache_keys": file_cache_keys,
                "context_cache_key": context_cache_key,
                "api_key_hash": api_key_hash,
            }
        )

    return contents, types.GenerateContentConfig(**config_args), is_gemma


def _strip_gemma_json_fences(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("```"):
        lines_resp = stripped.split("\n")
        if lines_resp[-1].strip() == "```":
            lines_resp = lines_resp[1:-1]
        elif lines_resp[0].strip().startswith("```"):
            lines_resp = lines_resp[1:]
        return "\n".join(lines_resp).strip()
    return raw_text


def _resolve_call_plan(
    provider: str,
    model: str,
    *,
    temperature=None,
    thinking_level=None,
    max_output_tokens=None,
    task_tier=None,
    fallback_models=None,
):
    """
    Resolve effective generation parameters and ordered [(provider, model), ...]
    candidate chain from routing config, task tier, and explicit overrides.
    """
    if provider not in _SUPPORTED_PROVIDERS:
        raise Exception(f"Nhà cung cấp {provider} chưa được hỗ trợ!")

    try:
        routing_cfg = load_routing_config()
    except Exception as exc:
        logger.debug("Falling back to default routing config: %s", exc)
        routing_cfg = {"enable_auto_fallback": True}

    enable_auto_fallback = bool(routing_cfg.get("enable_auto_fallback", True))

    tier_cfg = {}
    if task_tier is not None and str(task_tier).strip():
        try:
            tier_cfg = get_tier_config(task_tier, config=routing_cfg)
        except Exception as exc:
            logger.debug("Failed loading tier config for %r: %s", task_tier, exc)
            tier_cfg = {}

    effective_temperature = (
        temperature
        if temperature is not None
        else (tier_cfg.get("temperature", 0.0) if tier_cfg else 0.0)
    )
    effective_thinking_level = (
        thinking_level
        if thinking_level is not None
        else (tier_cfg.get("thinking_level") if tier_cfg else None)
    )
    effective_max_output_tokens = (
        max_output_tokens
        if max_output_tokens is not None
        else (tier_cfg.get("max_output_tokens") if tier_cfg else None)
    )

    resolved_primary = _resolve_google_model(model) if provider == "Google API" else str(model or "").strip()
    candidates: list[tuple[str, str]] = [(provider, resolved_primary)]
    seen: set[tuple[str, str]] = {(provider, resolved_primary)}

    if enable_auto_fallback:
        if fallback_models is not None:
            for item in fallback_models:
                if isinstance(item, dict):
                    fb_prov = str(item.get("provider") or provider).strip()
                    fb_model = str(item.get("model") or "").strip()
                elif isinstance(item, (list, tuple)) and len(item) == 2:
                    fb_prov = str(item[0] or provider).strip()
                    fb_model = str(item[1] or "").strip()
                else:
                    fb_prov = provider
                    fb_model = str(item or "").strip()
                if fb_prov not in _SUPPORTED_PROVIDERS or not fb_model:
                    continue
                fb_res = _resolve_google_model(fb_model) if fb_prov == "Google API" else fb_model
                pair = (fb_prov, fb_res)
                if pair not in seen:
                    seen.add(pair)
                    candidates.append(pair)
        elif task_tier is not None and str(task_tier).strip():
            try:
                chain = get_fallback_chain_for_task(
                    task_tier,
                    provider,
                    resolved_primary,
                    config=routing_cfg,
                )
            except Exception as exc:
                logger.debug("get_fallback_chain_for_task failed: %s", exc)
                chain = []
            for item in chain:
                fb_prov = str(item.get("provider") or "").strip()
                fb_model = str(item.get("model") or "").strip()
                if fb_prov not in _SUPPORTED_PROVIDERS or not fb_model:
                    continue
                fb_res = _resolve_google_model(fb_model) if fb_prov == "Google API" else fb_model
                pair = (fb_prov, fb_res)
                if pair not in seen:
                    seen.add(pair)
                    candidates.append(pair)
        elif provider == "Google API":
            for m in GOOGLE_FALLBACK_MODELS:
                pair = ("Google API", m)
                if pair not in seen:
                    seen.add(pair)
                    candidates.append(pair)

    return (
        resolved_primary,
        candidates,
        effective_temperature,
        effective_thinking_level,
        effective_max_output_tokens,
    )


def _apply_deepseek_vision_guard(
    cand_provider: str,
    cand_model: str,
    has_image_payload: bool,
) -> str:
    if cand_provider == "DeepSeek" and cand_model == "deepseek-v4-pro" and has_image_payload:
        logger.info(
            "DeepSeek Vision guard: switching 'deepseek-v4-pro' -> 'deepseek-flash' for multimodal payload."
        )
        return "deepseek-flash"
    return cand_model


def _build_openai_or_deepseek_client(cand_provider: str, key: str):
    if cand_provider == "DeepSeek":
        return openai.OpenAI(api_key=key.strip(), base_url=DEEPSEEK_BASE_URL)
    return openai.OpenAI(api_key=key.strip())


def call_ai_engine(
    system_instruction,
    user_content,
    provider,
    model,
    google_keys=None,
    openai_keys=None,
    is_json=False,
    temperature=None,
    files=None,
    response_schema=None,
    thinking_level=None,
    max_output_tokens=None,
    task_tier=None,
    fallback_models=None,
    task_label: str | None = None,
    use_explicit_cache: bool = False,
    raise_on_max_tokens: bool = False,
):
    """
    Hàm gọi LLM đa nền tảng (Google API, DeepSeek, OpenAI).
    Lưu ý: Tham số google_keys và openai_keys được giữ lại để tương thích ngược với code cũ,
    hệ thống sẽ tự động sử dụng get_active_keys() để lấy key từ giao diện quản lý.
    """
    resolved_req_model = (
        _resolve_google_model(model) if provider == "Google API" else str(model or "").strip()
    )
    call_id = begin_ai_call(
        task_tier=task_tier or "manual",
        task_label=task_label,
        provider=provider,
        requested_model=resolved_req_model,
        current_model=resolved_req_model,
        mode="sync",
    )
    call_finished = False
    last_cand_provider = provider
    last_cand_model = resolved_req_model
    call_t0 = time.perf_counter()

    try:
        (
            resolved_primary,
            candidates,
            effective_temperature,
            effective_thinking_level,
            effective_max_output_tokens,
        ) = _resolve_call_plan(
            provider,
            model,
            temperature=temperature,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier,
            fallback_models=fallback_models,
        )

        has_openai_family = any(p in ("OpenAI", "DeepSeek") for p, _ in candidates)
        static_prefix, dynamic_tail = _split_system_instruction(system_instruction)
        if dynamic_tail.strip() and static_prefix.strip():
            openai_system_msg = static_prefix.strip()
            effective_openai_user_text = f"{dynamic_tail.strip()}\n\n{user_content}"
        else:
            openai_system_msg = system_instruction
            effective_openai_user_text = user_content
        openai_messages_content = (
            _build_openai_user_content(effective_openai_user_text, files) if has_openai_family else None
        )
        has_image_payload = bool(
            openai_messages_content
            and any(isinstance(part, dict) and part.get("type") == "image_url" for part in openai_messages_content)
        )

        is_single_provider = all(p == provider for p, _ in candidates)
        upfront_keys = None
        if is_single_provider:
            upfront_model = _apply_deepseek_vision_guard(provider, resolved_primary, has_image_payload)
            upfront_keys = _get_keys_to_try(provider, upfront_model)

        safety_settings = [
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_HARASSMENT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
        ]
        expects_array = _expects_array_output(system_instruction, user_content) if has_openai_family else False
        errors: list[str] = []

        for cand_idx, (cand_provider, cand_model) in enumerate(candidates):
            actual_model = _apply_deepseek_vision_guard(cand_provider, cand_model, has_image_payload)
            last_cand_provider = cand_provider
            last_cand_model = actual_model
            if cand_idx > 0 or actual_model != resolved_primary or cand_provider != provider:
                reason_str = errors[-1] if errors else ("vision_guard" if actual_model != cand_model else "fallback")
                mark_ai_call_fallback(call_id, cand_provider, actual_model, reason=reason_str)

            if cand_idx == 0 and upfront_keys is not None:
                keys_to_try = upfront_keys
            else:
                try:
                    keys_to_try = _get_keys_to_try(cand_provider, actual_model)
                except Exception as key_err:
                    errors.append(f"{cand_provider}/{actual_model}: {key_err}")
                    continue

            if cand_provider == "Google API":
                for key in keys_to_try:
                    max_attempts = 2
                    hit_model_unavailable = False
                    for attempt in range(max_attempts):
                        try:
                            client = _build_google_client(key)
                            cache_meta: dict = {}
                            contents, config, is_gemma = _build_google_contents_and_config(
                                target_model=actual_model,
                                system_instruction=system_instruction,
                                user_content=user_content,
                                is_json=is_json,
                                temperature=effective_temperature,
                                safety_settings=safety_settings,
                                files=files,
                                response_schema=response_schema,
                                thinking_level=effective_thinking_level,
                                max_output_tokens=effective_max_output_tokens,
                                client=client,
                                api_key=key,
                                allow_context_cache=use_explicit_cache,
                                cache_meta=cache_meta,
                            )
                            t0 = time.perf_counter()
                            try:
                                response = client.models.generate_content(
                                    model=actual_model, contents=contents, config=config
                                )
                            except Exception as first_err:
                                if not _is_stale_cache_error(first_err, cache_meta):
                                    raise
                                if cache_meta.get("used_file_cache"):
                                    _evict_file_cache_keys(cache_meta.get("file_cache_keys", []))
                                if cache_meta.get("used_explicit_cache"):
                                    _evict_context_cache_key(cache_meta.get("context_cache_key"))
                                logger.debug("Evicted stale Google cache after error (%s), retrying", first_err)
                                retry_meta: dict = {}
                                contents, config, is_gemma = _build_google_contents_and_config(
                                    target_model=actual_model,
                                    system_instruction=system_instruction,
                                    user_content=user_content,
                                    is_json=is_json,
                                    temperature=effective_temperature,
                                    safety_settings=safety_settings,
                                    files=files,
                                    response_schema=response_schema,
                                    thinking_level=effective_thinking_level,
                                    max_output_tokens=effective_max_output_tokens,
                                    client=client,
                                    api_key=key,
                                    allow_file_cache=True,
                                    allow_context_cache=False,
                                    force_file_reupload=bool(cache_meta.get("used_file_cache")),
                                    cache_meta=retry_meta,
                                )
                                try:
                                    t0 = time.perf_counter()
                                    response = client.models.generate_content(
                                        model=actual_model, contents=contents, config=config
                                    )
                                except Exception as second_err:
                                    if not (
                                        retry_meta.get("used_file_cache")
                                        and _is_stale_cache_error(second_err, retry_meta)
                                    ):
                                        raise
                                    _evict_file_cache_keys(retry_meta.get("file_cache_keys", []))
                                    contents, config, is_gemma = _build_google_contents_and_config(
                                        target_model=actual_model,
                                        system_instruction=system_instruction,
                                        user_content=user_content,
                                        is_json=is_json,
                                        temperature=effective_temperature,
                                        safety_settings=safety_settings,
                                        files=files,
                                        response_schema=response_schema,
                                        thinking_level=effective_thinking_level,
                                        max_output_tokens=effective_max_output_tokens,
                                        client=client,
                                        api_key=key,
                                        allow_file_cache=False,
                                        allow_context_cache=False,
                                    )
                                    t0 = time.perf_counter()
                                    response = client.models.generate_content(
                                        model=actual_model, contents=contents, config=config
                                    )
                            latency_ms = round((time.perf_counter() - t0) * 1000)
                            is_truncated = _check_finish_reason_max_tokens(response, actual_model)
                            raw_text = response.text if response.text else "{}"
                            if is_gemma and is_json and raw_text:
                                raw_text = _strip_gemma_json_fences(raw_text)

                            usage = extract_google_usage(response)
                            record_token_usage(
                                provider=cand_provider,
                                actual_model=actual_model,
                                requested_model=resolved_primary,
                                is_fallback=(actual_model != resolved_primary or cand_provider != provider),
                                task_tier=task_tier,
                                latency_ms=latency_ms,
                                **usage,
                            )
                            trunc_err = f"MAX_TOKENS truncated ({actual_model})" if (raise_on_max_tokens and is_truncated) else None
                            finish_ai_call(
                                call_id,
                                provider=cand_provider,
                                actual_model=actual_model,
                                status="error" if trunc_err else "success",
                                input_tokens=usage.get("input_tokens", 0),
                                cached_tokens=usage.get("cached_input_tokens", 0),
                                output_tokens=usage.get("output_tokens", 0),
                                thinking_tokens=usage.get("thinking_tokens", 0),
                                total_tokens=usage.get("total_tokens", 0),
                                latency_ms=latency_ms,
                                error=trunc_err,
                            )
                            call_finished = True
                            _mark_key_success(cand_provider, actual_model, key)
                            if raise_on_max_tokens and is_truncated:
                                raise MaxTokensTruncatedError(raw_text, actual_model)
                            return raw_text
                        except MaxTokensTruncatedError:
                            raise
                        except Exception as e:
                            if _is_quota_429_error(e):
                                _mark_key_cooldown(cand_provider, key, e)
                            err_kind = _classify_google_error(e)
                            errors.append(f"{actual_model}: {e}")
                            if err_kind == "transient" and attempt < max_attempts - 1:
                                sleep_sec = min(10, (2 ** attempt) + random.uniform(0.2, 0.8))
                                time.sleep(sleep_sec)
                                continue
                            if err_kind == "model_unavailable":
                                hit_model_unavailable = True
                            break
                    if hit_model_unavailable:
                        break

            elif cand_provider in ("OpenAI", "DeepSeek"):
                if openai_messages_content is None:
                    openai_messages_content = _build_openai_user_content(effective_openai_user_text, files)
                for key in keys_to_try:
                    for attempt in range(2):
                        try:
                            client = _build_openai_or_deepseek_client(cand_provider, key)
                            msg_user_content = openai_messages_content
                            if is_json and response_schema is not None and cand_provider == "DeepSeek" and isinstance(response_schema, dict):
                                schema_hint = compact_schema_hint(response_schema)
                                if schema_hint and isinstance(msg_user_content, list) and msg_user_content:
                                    msg_user_content = [dict(part) if isinstance(part, dict) else part for part in msg_user_content]
                                    last_part = msg_user_content[-1]
                                    if isinstance(last_part, dict) and last_part.get("type") == "text":
                                        last_part["text"] = f"{last_part.get('text', '')}\n\n{schema_hint}"

                            openai_kwargs = {
                                "model": actual_model,
                                "messages": [
                                    {"role": "system", "content": openai_system_msg},
                                    {"role": "user", "content": msg_user_content},
                                ],
                                "temperature": effective_temperature,
                            }
                            if effective_max_output_tokens is not None:
                                openai_kwargs["max_tokens"] = effective_max_output_tokens
                            if is_json:
                                if response_schema is not None and isinstance(response_schema, dict):
                                    if cand_provider == "OpenAI":
                                        openai_kwargs["response_format"] = to_openai_response_format(
                                            response_schema,
                                            name="qc_ai_output",
                                            strict=False,
                                        )
                                    else:
                                        openai_kwargs["response_format"] = {"type": "json_object"}
                                elif not expects_array:
                                    openai_kwargs["response_format"] = {"type": "json_object"}
                            else:
                                openai_kwargs["response_format"] = {"type": "text"}

                            t0 = time.perf_counter()
                            response = client.chat.completions.create(**openai_kwargs)
                            latency_ms = round((time.perf_counter() - t0) * 1000)
                            is_truncated = _check_finish_reason_max_tokens(response, actual_model)
                            raw_text = response.choices[0].message.content or "{}"

                            usage = extract_openai_usage(response)
                            record_token_usage(
                                provider=cand_provider,
                                actual_model=actual_model,
                                requested_model=resolved_primary,
                                is_fallback=(actual_model != resolved_primary or cand_provider != provider),
                                task_tier=task_tier,
                                latency_ms=latency_ms,
                                **usage,
                            )
                            trunc_err = f"MAX_TOKENS truncated ({actual_model})" if (raise_on_max_tokens and is_truncated) else None
                            finish_ai_call(
                                call_id,
                                provider=cand_provider,
                                actual_model=actual_model,
                                status="error" if trunc_err else "success",
                                input_tokens=usage.get("input_tokens", 0),
                                cached_tokens=usage.get("cached_input_tokens", 0),
                                output_tokens=usage.get("output_tokens", 0),
                                thinking_tokens=usage.get("thinking_tokens", 0),
                                total_tokens=usage.get("total_tokens", 0),
                                latency_ms=latency_ms,
                                error=trunc_err,
                            )
                            call_finished = True
                            _mark_key_success(cand_provider, actual_model, key)
                            if raise_on_max_tokens and is_truncated:
                                raise MaxTokensTruncatedError(raw_text, actual_model)
                            return raw_text
                        except MaxTokensTruncatedError:
                            raise
                        except Exception as e:
                            if _is_quota_429_error(e):
                                _mark_key_cooldown(cand_provider, key, e)
                            err_msg = str(e).lower()
                            errors.append(f"{cand_provider}/{actual_model}: {e}")
                            if ("rate_limit" in err_msg or "429" in err_msg or "quota" in err_msg) and attempt == 0:
                                time.sleep(2)
                                continue
                            break

        last_error = " | ".join(errors) if errors else "Unknown error"
        raise Exception(f"{provider} từ chối toàn bộ truy cập. Lỗi: {last_error}")
    except Exception as exc:
        if not call_finished:
            finish_ai_call(
                call_id,
                provider=last_cand_provider,
                actual_model=last_cand_model,
                status="error",
                latency_ms=round((time.perf_counter() - call_t0) * 1000),
                error=str(exc),
            )
            call_finished = True
        raise
    finally:
        if not call_finished:
            finish_ai_call(
                call_id,
                provider=last_cand_provider,
                actual_model=last_cand_model,
                status="error",
                latency_ms=round((time.perf_counter() - call_t0) * 1000),
                error="Aborted",
            )


def call_ai_engine_stream(
    system_instruction,
    user_content,
    provider,
    model,
    google_keys=None,
    openai_keys=None,
    temperature=None,
    files=None,
    is_json=False,
    response_schema=None,
    thinking_level=None,
    max_output_tokens=None,
    task_tier=None,
    fallback_models=None,
    task_label: str | None = None,
    use_explicit_cache: bool = False,
):
    """
    Hàm gọi LLM đa nền tảng có hỗ trợ STREAMING (trả về generator).
    """
    resolved_req_model = (
        _resolve_google_model(model) if provider == "Google API" else str(model or "").strip()
    )
    call_id = begin_ai_call(
        task_tier=task_tier or "manual",
        task_label=task_label,
        provider=provider,
        requested_model=resolved_req_model,
        current_model=resolved_req_model,
        mode="stream",
    )
    stream_finished = False
    last_cand_provider = provider
    last_cand_model = resolved_req_model
    stream_t0 = time.perf_counter()
    last_usage = {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "total_tokens": 0,
    }

    try:
        (
            resolved_primary,
            candidates,
            effective_temperature,
            effective_thinking_level,
            effective_max_output_tokens,
        ) = _resolve_call_plan(
            provider,
            model,
            temperature=temperature,
            thinking_level=thinking_level,
            max_output_tokens=max_output_tokens,
            task_tier=task_tier,
            fallback_models=fallback_models,
        )

        has_openai_family = any(p in ("OpenAI", "DeepSeek") for p, _ in candidates)
        static_prefix, dynamic_tail = _split_system_instruction(system_instruction)
        if dynamic_tail.strip() and static_prefix.strip():
            openai_system_msg = static_prefix.strip()
            effective_openai_user_text = f"{dynamic_tail.strip()}\n\n{user_content}"
        else:
            openai_system_msg = system_instruction
            effective_openai_user_text = user_content
        openai_messages_content = (
            _build_openai_user_content(effective_openai_user_text, files)
            if (has_openai_family and files)
            else None
        )
        has_image_payload = bool(
            openai_messages_content
            and any(isinstance(part, dict) and part.get("type") == "image_url" for part in openai_messages_content)
        )

        is_single_provider = all(p == provider for p, _ in candidates)
        upfront_keys = None
        if is_single_provider:
            upfront_model = _apply_deepseek_vision_guard(provider, resolved_primary, has_image_payload)
            upfront_keys = _get_keys_to_try(provider, upfront_model)

        safety_settings = [
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_HARASSMENT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
            types.SafetySetting(category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT, threshold=types.HarmBlockThreshold.BLOCK_NONE),
        ]
        expects_array = _expects_array_output(system_instruction, user_content) if has_openai_family else False
        errors: list[str] = []

        for cand_idx, (cand_provider, cand_model) in enumerate(candidates):
            actual_model = _apply_deepseek_vision_guard(cand_provider, cand_model, has_image_payload)
            last_cand_provider = cand_provider
            last_cand_model = actual_model
            if cand_idx > 0 or actual_model != resolved_primary or cand_provider != provider:
                reason_str = errors[-1] if errors else ("vision_guard" if actual_model != cand_model else "fallback")
                mark_ai_call_fallback(call_id, cand_provider, actual_model, reason=reason_str)

            if cand_idx == 0 and upfront_keys is not None:
                keys_to_try = upfront_keys
            else:
                try:
                    keys_to_try = _get_keys_to_try(cand_provider, actual_model)
                except Exception as key_err:
                    errors.append(f"{cand_provider}/{actual_model}: {key_err}")
                    continue

            if cand_provider == "Google API":
                for key in keys_to_try:
                    max_attempts = 2
                    hit_model_unavailable = False
                    for attempt in range(max_attempts):
                        yielded_any = False
                        stream_completed = False
                        last_usage = {
                            "input_tokens": 0,
                            "cached_input_tokens": 0,
                            "output_tokens": 0,
                            "thinking_tokens": 0,
                            "total_tokens": 0,
                        }
                        try:
                            client = _build_google_client(key)
                            cache_meta: dict = {}
                            contents, config, _ = _build_google_contents_and_config(
                                target_model=actual_model,
                                system_instruction=system_instruction,
                                user_content=user_content,
                                is_json=is_json,
                                temperature=effective_temperature,
                                safety_settings=safety_settings,
                                files=files,
                                response_schema=response_schema,
                                thinking_level=effective_thinking_level,
                                max_output_tokens=effective_max_output_tokens,
                                client=client,
                                api_key=key,
                                allow_context_cache=use_explicit_cache,
                                cache_meta=cache_meta,
                            )
                            t0 = time.perf_counter()
                            try:
                                response_stream = client.models.generate_content_stream(
                                    model=actual_model, contents=contents, config=config
                                )
                                for chunk in response_stream:
                                    chunk_usage = extract_google_usage(chunk)
                                    if any(chunk_usage.values()):
                                        last_usage = chunk_usage
                                    _check_finish_reason_max_tokens(chunk, actual_model)
                                    chunk_text = getattr(chunk, "text", None)
                                    if chunk_text:
                                        yielded_any = True
                                        yield chunk_text
                                stream_completed = True
                            except Exception as first_err:
                                if yielded_any or not _is_stale_cache_error(first_err, cache_meta):
                                    raise
                                if cache_meta.get("used_file_cache"):
                                    _evict_file_cache_keys(cache_meta.get("file_cache_keys", []))
                                if cache_meta.get("used_explicit_cache"):
                                    _evict_context_cache_key(cache_meta.get("context_cache_key"))
                                retry_meta: dict = {}
                                contents, config, _ = _build_google_contents_and_config(
                                    target_model=actual_model,
                                    system_instruction=system_instruction,
                                    user_content=user_content,
                                    is_json=is_json,
                                    temperature=effective_temperature,
                                    safety_settings=safety_settings,
                                    files=files,
                                    response_schema=response_schema,
                                    thinking_level=effective_thinking_level,
                                    max_output_tokens=effective_max_output_tokens,
                                    client=client,
                                    api_key=key,
                                    allow_file_cache=True,
                                    allow_context_cache=False,
                                    force_file_reupload=bool(cache_meta.get("used_file_cache")),
                                    cache_meta=retry_meta,
                                )
                                try:
                                    t0 = time.perf_counter()
                                    response_stream = client.models.generate_content_stream(
                                        model=actual_model, contents=contents, config=config
                                    )
                                    for chunk in response_stream:
                                        chunk_usage = extract_google_usage(chunk)
                                        if any(chunk_usage.values()):
                                            last_usage = chunk_usage
                                        _check_finish_reason_max_tokens(chunk, actual_model)
                                        chunk_text = getattr(chunk, "text", None)
                                        if chunk_text:
                                            yielded_any = True
                                            yield chunk_text
                                    stream_completed = True
                                except Exception as second_err:
                                    if yielded_any or not (
                                        retry_meta.get("used_file_cache")
                                        and _is_stale_cache_error(second_err, retry_meta)
                                    ):
                                        raise
                                    _evict_file_cache_keys(retry_meta.get("file_cache_keys", []))
                                    contents, config, _ = _build_google_contents_and_config(
                                        target_model=actual_model,
                                        system_instruction=system_instruction,
                                        user_content=user_content,
                                        is_json=is_json,
                                        temperature=effective_temperature,
                                        safety_settings=safety_settings,
                                        files=files,
                                        response_schema=response_schema,
                                        thinking_level=effective_thinking_level,
                                        max_output_tokens=effective_max_output_tokens,
                                        client=client,
                                        api_key=key,
                                        allow_file_cache=False,
                                        allow_context_cache=False,
                                    )
                                    t0 = time.perf_counter()
                                    response_stream = client.models.generate_content_stream(
                                        model=actual_model, contents=contents, config=config
                                    )
                                    for chunk in response_stream:
                                        chunk_usage = extract_google_usage(chunk)
                                        if any(chunk_usage.values()):
                                            last_usage = chunk_usage
                                        _check_finish_reason_max_tokens(chunk, actual_model)
                                        chunk_text = getattr(chunk, "text", None)
                                        if chunk_text:
                                            yielded_any = True
                                            yield chunk_text
                                    stream_completed = True

                            if stream_completed:
                                latency_ms = round((time.perf_counter() - t0) * 1000)
                                record_token_usage(
                                    provider=cand_provider,
                                    actual_model=actual_model,
                                    requested_model=resolved_primary,
                                    is_fallback=(actual_model != resolved_primary or cand_provider != provider),
                                    task_tier=task_tier,
                                    latency_ms=latency_ms,
                                    **last_usage,
                                )
                                finish_ai_call(
                                    call_id,
                                    provider=cand_provider,
                                    actual_model=actual_model,
                                    status="success",
                                    input_tokens=last_usage.get("input_tokens", 0),
                                    cached_tokens=last_usage.get("cached_input_tokens", 0),
                                    output_tokens=last_usage.get("output_tokens", 0),
                                    thinking_tokens=last_usage.get("thinking_tokens", 0),
                                    total_tokens=last_usage.get("total_tokens", 0),
                                    latency_ms=latency_ms,
                                    error=None,
                                )
                                stream_finished = True
                                _mark_key_success(cand_provider, actual_model, key)
                            return
                        except GeneratorExit:
                            raise
                        except Exception as e:
                            if _is_quota_429_error(e):
                                _mark_key_cooldown(cand_provider, key, e)
                            if yielded_any:
                                raise
                            err_kind = _classify_google_error(e)
                            errors.append(f"{actual_model}: {e}")
                            if err_kind == "transient" and attempt < max_attempts - 1:
                                sleep_sec = min(10, (2 ** attempt) + random.uniform(0.2, 0.8))
                                time.sleep(sleep_sec)
                                continue
                            if err_kind == "model_unavailable":
                                hit_model_unavailable = True
                            break
                    if hit_model_unavailable:
                        break

            elif cand_provider in ("OpenAI", "DeepSeek"):
                if files and openai_messages_content is None:
                    openai_messages_content = _build_openai_user_content(effective_openai_user_text, files)
                user_msg = openai_messages_content if files else effective_openai_user_text
                for key in keys_to_try:
                    for attempt in range(2):
                        yielded_any = False
                        stream_completed = False
                        last_usage = {
                            "input_tokens": 0,
                            "cached_input_tokens": 0,
                            "output_tokens": 0,
                            "thinking_tokens": 0,
                            "total_tokens": 0,
                        }
                        try:
                            client = _build_openai_or_deepseek_client(cand_provider, key)
                            openai_kwargs = {
                                "model": actual_model,
                                "messages": [
                                    {"role": "system", "content": openai_system_msg},
                                    {"role": "user", "content": user_msg},
                                ],
                                "temperature": effective_temperature,
                                "stream": True,
                                "stream_options": {"include_usage": True},
                            }
                            if effective_max_output_tokens is not None:
                                openai_kwargs["max_tokens"] = effective_max_output_tokens
                            if is_json and not expects_array:
                                openai_kwargs["response_format"] = {"type": "json_object"}

                            t0 = time.perf_counter()
                            try:
                                response_stream = client.chat.completions.create(**openai_kwargs)
                            except Exception as create_err:
                                if "stream_options" in openai_kwargs and (
                                    isinstance(create_err, TypeError)
                                    or "stream_options" in str(create_err).lower()
                                ):
                                    retry_kwargs = dict(openai_kwargs)
                                    retry_kwargs.pop("stream_options", None)
                                    response_stream = client.chat.completions.create(**retry_kwargs)
                                else:
                                    raise

                            for chunk in response_stream:
                                chunk_usage = extract_openai_usage(chunk)
                                if any(chunk_usage.values()):
                                    last_usage = chunk_usage
                                choices = getattr(chunk, "choices", None)
                                if choices:
                                    delta = getattr(choices[0], "delta", None)
                                    delta_content = getattr(delta, "content", None)
                                    if delta_content:
                                        yielded_any = True
                                        yield delta_content
                            stream_completed = True
                            if stream_completed:
                                latency_ms = round((time.perf_counter() - t0) * 1000)
                                record_token_usage(
                                    provider=cand_provider,
                                    actual_model=actual_model,
                                    requested_model=resolved_primary,
                                    is_fallback=(actual_model != resolved_primary or cand_provider != provider),
                                    task_tier=task_tier,
                                    latency_ms=latency_ms,
                                    **last_usage,
                                )
                                finish_ai_call(
                                    call_id,
                                    provider=cand_provider,
                                    actual_model=actual_model,
                                    status="success",
                                    input_tokens=last_usage.get("input_tokens", 0),
                                    cached_tokens=last_usage.get("cached_input_tokens", 0),
                                    output_tokens=last_usage.get("output_tokens", 0),
                                    thinking_tokens=last_usage.get("thinking_tokens", 0),
                                    total_tokens=last_usage.get("total_tokens", 0),
                                    latency_ms=latency_ms,
                                    error=None,
                                )
                                stream_finished = True
                                _mark_key_success(cand_provider, actual_model, key)
                            return
                        except GeneratorExit:
                            raise
                        except Exception as e:
                            if _is_quota_429_error(e):
                                _mark_key_cooldown(cand_provider, key, e)
                            if yielded_any:
                                raise
                            err_msg = str(e).lower()
                            errors.append(f"{cand_provider}/{actual_model}: {e}")
                            if ("rate_limit" in err_msg or "429" in err_msg or "quota" in err_msg) and attempt == 0:
                                time.sleep(2)
                                continue
                            break

        last_error = " | ".join(errors) if errors else "Unknown error"
        raise Exception(f"{provider} từ chối toàn bộ truy cập. Lỗi: {last_error}")
    except GeneratorExit:
        if not stream_finished:
            finish_ai_call(
                call_id,
                provider=last_cand_provider,
                actual_model=last_cand_model,
                status="cancelled",
                input_tokens=last_usage.get("input_tokens", 0),
                cached_tokens=last_usage.get("cached_input_tokens", 0),
                output_tokens=last_usage.get("output_tokens", 0),
                thinking_tokens=last_usage.get("thinking_tokens", 0),
                total_tokens=last_usage.get("total_tokens", 0),
                latency_ms=round((time.perf_counter() - stream_t0) * 1000),
                error="Stream closed by caller",
            )
            stream_finished = True
        raise
    except Exception as exc:
        if not stream_finished:
            finish_ai_call(
                call_id,
                provider=last_cand_provider,
                actual_model=last_cand_model,
                status="error",
                input_tokens=last_usage.get("input_tokens", 0),
                cached_tokens=last_usage.get("cached_input_tokens", 0),
                output_tokens=last_usage.get("output_tokens", 0),
                thinking_tokens=last_usage.get("thinking_tokens", 0),
                total_tokens=last_usage.get("total_tokens", 0),
                latency_ms=round((time.perf_counter() - stream_t0) * 1000),
                error=str(exc),
            )
            stream_finished = True
        raise
    finally:
        if not stream_finished:
            finish_ai_call(
                call_id,
                provider=last_cand_provider,
                actual_model=last_cand_model,
                status="cancelled",
                input_tokens=last_usage.get("input_tokens", 0),
                cached_tokens=last_usage.get("cached_input_tokens", 0),
                output_tokens=last_usage.get("output_tokens", 0),
                thinking_tokens=last_usage.get("thinking_tokens", 0),
                total_tokens=last_usage.get("total_tokens", 0),
                latency_ms=round((time.perf_counter() - stream_t0) * 1000),
                error="Stream terminated",
            )


def clean_translation_prefix(text):
    if not text: return ""
    import re
    text_str = str(text).strip()
    
    # 1. Clean leading colon if present
    text_str = re.sub(r'^:\s*', '', text_str)
    
    # 2. Clean outer quotes if they wrap the entire string
    if (text_str.startswith('"') and text_str.endswith('"')) or (text_str.startswith("'") and text_str.endswith("'")):
        text_str = text_str[1:-1].strip()
        
    # 3. Replace raw literal backslash-escapes with actual control chars safely
    # (Avoid mangling LaTeX commands like \rightarrow, \times, \neq)
    text_str = re.sub(r'\\n(?![a-zA-Z0-9_])', '\n', text_str)
    text_str = re.sub(r'\\r(?![a-zA-Z0-9_])', '\r', text_str)
    text_str = re.sub(r'\\t(?![a-zA-Z0-9_])', '\t', text_str)
    text_str = text_str.replace('\\"', '"').replace("\\'", "'")
    
    lines = text_str.split("\n")
    cleaned_lines = []
    for line in lines:
        stripped = line.strip()
        # Case 1: (Dịch: ...) or (Dich: ...)
        if (stripped.startswith("(") or stripped.startswith("(")) and stripped.endswith(")"):
            inner = stripped[1:-1].strip()
            m = re.match(r'^(?:Dịch|dịch|Bản dịch|bản dịch|Translation|translation|Dich|dich)\s*:\s*(.*)$', inner, re.IGNORECASE)
            if m:
                stripped = m.group(1).strip()
        # Case 2: Dịch: ...
        else:
            m = re.match(r'^(?:Dịch|dịch|Bản dịch|bản dịch|Translation|translation|Dich|dich)\s*:\s*(.*)$', stripped, re.IGNORECASE)
            if m:
                stripped = m.group(1).strip()
        
        # Clean any remaining inline "(Dịch: ...)"
        stripped = re.sub(r'\(\s*(?:Dịch|dịch|Bản dịch|bản dịch|Translation|translation|Dich|dich)\s*:\s*(.*?)\s*\)', r'\1', stripped, flags=re.IGNORECASE)
        
        cleaned_lines.append(stripped)
    return "\n".join(cleaned_lines)


def translate_text_to_bilingual(
    text,
    provider,
    model,
    context_type="sop",
    thinking_level=None,
    max_output_tokens=None,
    temperature=0.0,
    task_label="Dịch thuật",
):
    """
    Dịch văn bản sang song ngữ Việt - Anh.
    context_type: 'sop' (cho quy trình kiểm nghiệm), 'criteria' (cho tên chỉ tiêu), 'limit' (cho giới hạn)
    """
    if not text or not text.strip():
        return ""
        
    system_instruction = """Bạn là chuyên gia dịch thuật song ngữ Việt - Anh trong ngành Dược phẩm và Kiểm nghiệm chất lượng (QA/QC).
    NHIỆM VỤ: Dịch văn bản đầu vào sang dạng song ngữ Việt - Anh.
    TUYỆT ĐỐI KHÔNG thêm các từ như "Dịch:", "(Dịch: ...)", "Bản dịch:", hoặc bất kỳ chú thích dịch thuật tương tự nào vào kết quả. Chỉ trả về kết quả dịch trực tiếp dưới dạng song ngữ hoặc đơn ngữ theo yêu cầu.
    """
    
    if context_type == "sop":
        system_instruction += """
        QUY TẮC DỊCH SOP:
        - Giữ nguyên cấu trúc phân đoạn và xuống dòng của văn bản gốc.
        - Mọi mô tả, bước tiến hành, chuẩn bị mẫu, chuẩn bị thuốc thử, cách đo và công thức tính toán đều phải được trình bày song ngữ dòng-dòng hoặc câu-câu.
        - Định dạng song ngữ bắt buộc: `[Câu Tiếng Việt] / [Bản dịch Tiếng Anh]`. Cần dịch sát nghĩa chuyên ngành dược điển (ví dụ: USP, EP, BP, DĐVN).
        - Ví dụ: `Chuẩn bị điện cực / Prepare the electrode.`
        - Không thay đổi các giá trị số, đơn vị đo (ví dụ: ml, g, °C), hoặc công thức hóa học.
        - Tuyệt đối không thêm từ "Dịch:", "Bản dịch:" hay ngoặc đơn chú thích dịch thuật tương tự.
        """
        user_content = f"Hãy dịch đoạn SOP sau sang song ngữ Việt - Anh theo định dạng bắt buộc `[Câu Tiếng Việt] / [Bản dịch Tiếng Anh]`:\n\n{text}"
    elif context_type == "criteria":
        system_instruction += """
        QUY TẮC DỊCH TÊN CHỈ TIÊU:
        - Dịch tên chỉ tiêu kiểm nghiệm sang dạng song ngữ: `[Tên Tiếng Việt] / [Tên Tiếng Anh]`.
        - Ví dụ: `Hàm lượng nước / Water content`, `Độ ẩm / Moisture content`, `Tro sulfat / Sulfated ash`.
        - Chỉ trả về chuỗi song ngữ, không giải thích gì thêm.
        - Tuyệt đối không thêm từ "Dịch:", "Bản dịch:" hay ngoặc đơn chú thích dịch thuật tương tự.
        """
        user_content = f"Dịch tên chỉ tiêu này sang song ngữ: {text}"
    else:  # limit
        system_instruction += """
        QUY TẮC DỊCH GIỚI HẠN CHỈ TIÊU:
        - Dịch giới hạn/tiêu chuẩn chấp nhận sang dạng song ngữ: `[Tiếng Việt] / [Tiếng Anh]`.
        - Ví dụ: `Không quá 1,0% / Not more than 1.0%`, `Bột kết tinh màu trắng / White crystalline powder`.
        - Chỉ trả về chuỗi song ngữ, không giải thích gì thêm.
        - Tuyệt đối không thêm từ "Dịch:", "Bản dịch:" hay ngoặc đơn chú thích dịch thuật tương tự.
        """
        user_content = f"Dịch giới hạn chỉ tiêu này sang song ngữ: {text}"
        
    response = call_ai_engine(
        system_instruction=system_instruction,
        user_content=user_content,
        provider=provider,
        model=model,
        temperature=temperature,
        thinking_level=thinking_level,
        max_output_tokens=max_output_tokens,
        task_tier="fast",
        task_label=task_label,
    )
    return clean_translation_prefix(response.strip())


def translate_text_to_vietnamese_only(
    text,
    provider,
    model,
    context_type="sop",
    thinking_level=None,
    max_output_tokens=None,
    temperature=0.0,
    task_label="Dịch thuật",
):
    """
    Dịch văn bản sang tiếng Việt thuần túy (KHÔNG song ngữ).
    Dùng khi người dùng tắt chế độ song ngữ.
    context_type: 'sop' | 'criteria' | 'limit'
    """
    if not text or not text.strip():
        return ""

    system_instruction = """Bạn là chuyên gia dịch thuật chuyên ngành Dược phẩm và Kiểm nghiệm chất lượng (QA/QC).
    NHIỆM VỤ: Dịch văn bản đầu vào sang Tiếng Việt thuần túy (đơn ngữ).
    TUYỆT ĐỐI KHÔNG dịch sang dạng song ngữ "Việt / Anh".
    TUYỆT ĐỐI KHÔNG giữ lại bản dịch tiếng Anh kèm theo.
    TUYỆT ĐỐI KHÔNG thêm "Dịch:", "(Dịch: ...)", "Bản dịch:", hay bất kỳ chú thích nào.
    Ngoại lệ: Giữ nguyên ký hiệu hóa học (NaCl, H₂SO₄...), đơn vị đo (mg/mL, %, rpm...), tên phương pháp viết tắt (HPLC, UV-Vis...).
    Chỉ trả về bản dịch tiếng Việt, không có gì khác.
    """

    if context_type == "sop":
        system_instruction += """
        QUY TẮC DỊCH SOP:
        - Giữ nguyên cấu trúc phân đoạn và xuống dòng của văn bản gốc.
        - Dịch toàn bộ nội dung sang tiếng Việt chuẩn dược lý.
        - Không thay đổi các giá trị số, đơn vị đo, công thức hóa học.
        """
        user_content = f"Hãy dịch đoạn SOP sau sang Tiếng Việt thuần túy (không song ngữ):\n\n{text}"
    elif context_type == "criteria":
        system_instruction += """
        QUY TẮC DỊCH TÊN CHỈ TIÊU:
        - Dịch tên chỉ tiêu kiểm nghiệm sang tiếng Việt.
        - Ví dụ: "Water content" → "Hàm lượng nước", "Sulfated ash" → "Tro sulfat".
        - Chỉ trả về tên tiếng Việt, không kèm tiếng Anh.
        """
        user_content = f"Dịch tên chỉ tiêu này sang Tiếng Việt (không song ngữ): {text}"
    else:  # limit
        system_instruction += """
        QUY TẮC DỊCH GIỚI HẠN:
        - Dịch giới hạn/tiêu chuẩn chấp nhận sang tiếng Việt.
        - Ví dụ: "Not more than 1.0%" → "Không quá 1,0%".
        - Chỉ trả về chuỗi tiếng Việt, không kèm tiếng Anh.
        """
        user_content = f"Dịch giới hạn chỉ tiêu này sang Tiếng Việt (không song ngữ): {text}"

    response = call_ai_engine(
        system_instruction=system_instruction,
        user_content=user_content,
        provider=provider,
        model=model,
        temperature=temperature,
        thinking_level=thinking_level,
        max_output_tokens=max_output_tokens,
        task_tier="fast",
        task_label=task_label,
    )
    return clean_translation_prefix(response.strip())


def call_ai_engine_parallel(tasks, max_workers=4):
    """
    Gọi AI song song cho nhiều task cùng lúc.
    Mỗi task là một dict:
        {
            "index": int,
            "system_instruction": str,
            "user_content": str,
            "provider": str,
            "model": str,
            "is_json": bool,   # optional, default False
            "temperature": float,  # optional
            "task_tier": str,      # optional
            "fallback_models": list,  # optional
        }
    Trả về list kết quả (str) theo đúng thứ tự index, hoặc None nếu task đó lỗi.
    """
    import concurrent.futures

    def _run_task(task):
        idx = task["index"]
        try:
            result = call_ai_engine(
                system_instruction=task["system_instruction"],
                user_content=task["user_content"],
                provider=task["provider"],
                model=task["model"],
                is_json=task.get("is_json", False),
                temperature=task.get("temperature"),
                files=task.get("files"),
                response_schema=task.get("response_schema"),
                thinking_level=task.get("thinking_level"),
                max_output_tokens=task.get("max_output_tokens"),
                task_tier=task.get("task_tier"),
                fallback_models=task.get("fallback_models"),
                task_label=task.get("task_label"),
                use_explicit_cache=bool(task.get("use_explicit_cache", False)),
                raise_on_max_tokens=bool(task.get("raise_on_max_tokens", False)),
            )
            return (idx, result, None)
        except Exception as e:
            return (idx, None, str(e))

    results_map = {}
    errors_map = {}

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(_run_task, task): task["index"] for task in tasks}
        for future in concurrent.futures.as_completed(futures):
            idx, result, err = future.result()
            results_map[idx] = result
            if err:
                errors_map[idx] = err

    # Sắp xếp kết quả theo thứ tự index
    ordered_results = [results_map.get(i) for i in range(len(tasks))]
    return ordered_results, errors_map
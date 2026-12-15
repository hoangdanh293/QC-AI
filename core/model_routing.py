# -*- coding: utf-8 -*-
"""
Local per-device model priority & fallback routing configuration.
Persists to `model_routing_config.json` via `core.storage` atomic JSON helpers.
"""
from __future__ import annotations

import copy
import logging
import os
from typing import Any

from core.storage import (
    BASE_DIR,
    atomic_write_json,
    get_path_lock,
    resolve_repo_path,
    safe_read_json,
)

logger = logging.getLogger(__name__)

ROUTING_CONFIG_FILE: str = resolve_repo_path("model_routing_config.json", BASE_DIR)

TIER_ORDER: tuple[str, ...] = (
    "reasoning",
    "extraction",
    "fast",
    "fallback_open_weight",
)

SUPPORTED_THINKING_LEVELS: tuple[str, ...] = ("minimal", "low", "medium", "high")

PRESET_NAMES: tuple[str, ...] = ("balanced", "economy", "max_accuracy", "custom")

DEFAULT_GLOBAL_FALLBACK_ORDER: list[str] = ["Google API", "DeepSeek", "OpenAI"]

_GOOGLE_MODEL_ALIASES: dict[str, str] = {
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

TIER_LABELS: dict[str, dict[str, Any]] = {
    "reasoning": {
        "label": "Tier 1 · Đối chiếu & Suy luận",
        "short_label": "Suy luận (Reasoning)",
        "description": "Đối chiếu ngữ nghĩa đa nguồn, phát hiện sai khác giới hạn và thẩm định QA/QC.",
        "default_thinking_level": "low",
        "default_temperature": 0.0,
        "default_max_output_tokens": 16384,
    },
    "extraction": {
        "label": "Tier 2 · Bóc tách & Sinh SOP",
        "short_label": "Bóc tách (Extraction)",
        "description": "Quét chỉ tiêu, giới hạn và sinh quy trình kiểm nghiệm chi tiết từ Dược điển/COA/MOA.",
        "default_thinking_level": "low",
        "default_temperature": 0.0,
        "default_max_output_tokens": 16384,
    },
    "fast": {
        "label": "Tier 3 · Tác vụ Nhanh & Dịch thuật",
        "short_label": "Nhanh (Fast)",
        "description": "Nhận diện tên chuyên luận, dịch song ngữ nhanh và Trợ lý QC.",
        "default_thinking_level": "minimal",
        "default_temperature": 0.0,
        "default_max_output_tokens": 4096,
    },
    "fallback_open_weight": {
        "label": "Tier 4 · Dự phòng Open-Weight",
        "short_label": "Dự phòng (Open-Weight)",
        "description": "Chuỗi dự phòng chi phí thấp / hạn mức dự phòng khi các mô hình chính bận.",
        "default_thinking_level": None,
        "default_temperature": 0.0,
        "default_max_output_tokens": 8192,
    },
}

CROSS_PROVIDER_FALLBACK_DEFAULTS: dict[str, dict[str, list[str]]] = {
    "Google API": {
        "reasoning": ["gemini-4-neon", "gemini-3.1-pro-preview", "gemini-4-hydrogen", "gemini-3.8-flash"],
        "extraction": ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemma-4-31b-it"],
        "fast": ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemma-4-26b-a4b-it"],
        "fallback_open_weight": ["gemma-4-31b-it", "gemma-4-26b-a4b-it"],
    },
    "DeepSeek": {
        "reasoning": ["deepseek-v4-pro", "deepseek-flash"],
        "extraction": ["deepseek-flash", "deepseek-v4-pro"],
        "fast": ["deepseek-flash", "deepseek-v4-pro"],
        "fallback_open_weight": ["deepseek-flash", "deepseek-v4-pro"],
    },
    "OpenAI": {
        "reasoning": ["gpt-4o", "gpt-4o-mini"],
        "extraction": ["gpt-4o", "gpt-4o-mini"],
        "fast": ["gpt-4o-mini", "gpt-4o"],
        "fallback_open_weight": ["gpt-4o-mini", "gpt-4o"],
    },
}


def _g_entry(model: str, provider: str = "Google API") -> dict[str, str]:
    return {"provider": provider, "model": model}


_BALANCED_TIERS: dict[str, dict[str, Any]] = {
    "reasoning": {
        "primary": _g_entry("gemini-4-neon"),
        "fallbacks": [
            _g_entry("gemini-3.1-pro-preview"),
            _g_entry("gemini-4-hydrogen"),
            _g_entry("gemini-3.8-flash"),
        ],
        "thinking_level": "low",
        "temperature": 0.0,
        "max_output_tokens": 16384,
    },
    "extraction": {
        "primary": _g_entry("gemini-4-hydrogen"),
        "fallbacks": [
            _g_entry("gemini-3.8-flash"),
            _g_entry("gemini-3.6-flash"),
            _g_entry("gemma-4-31b-it"),
        ],
        "thinking_level": "low",
        "temperature": 0.0,
        "max_output_tokens": 16384,
    },
    "fast": {
        "primary": _g_entry("gemini-3.5-flash-lite"),
        "fallbacks": [
            _g_entry("gemini-3.1-flash-lite"),
            _g_entry("gemini-3.8-flash"),
            _g_entry("gemma-4-26b-a4b-it"),
        ],
        "thinking_level": "minimal",
        "temperature": 0.0,
        "max_output_tokens": 4096,
    },
    "fallback_open_weight": {
        "primary": _g_entry("gemma-4-31b-it"),
        "fallbacks": [
            _g_entry("gemma-4-26b-a4b-it"),
        ],
        "thinking_level": None,
        "temperature": 0.0,
        "max_output_tokens": 8192,
    },
}

_ECONOMY_TIERS: dict[str, dict[str, Any]] = {
    "reasoning": {
        "primary": _g_entry("gemini-4-hydrogen"),
        "fallbacks": [
            _g_entry("gemini-3.8-flash"),
            _g_entry("gemini-4-neon"),
            _g_entry("gemma-4-31b-it"),
        ],
        "thinking_level": "low",
        "temperature": 0.0,
        "max_output_tokens": 16384,
    },
    "extraction": {
        "primary": _g_entry("gemini-3.5-flash-lite"),
        "fallbacks": [
            _g_entry("gemini-3.8-flash"),
            _g_entry("gemma-4-31b-it"),
            _g_entry("gemma-4-26b-a4b-it"),
        ],
        "thinking_level": "low",
        "temperature": 0.0,
        "max_output_tokens": 16384,
    },
    "fast": {
        "primary": _g_entry("gemini-3.5-flash-lite"),
        "fallbacks": [
            _g_entry("gemini-3.1-flash-lite"),
            _g_entry("gemma-4-26b-a4b-it"),
        ],
        "thinking_level": "minimal",
        "temperature": 0.0,
        "max_output_tokens": 4096,
    },
    "fallback_open_weight": {
        "primary": _g_entry("gemma-4-26b-a4b-it"),
        "fallbacks": [
            _g_entry("gemma-4-31b-it"),
        ],
        "thinking_level": None,
        "temperature": 0.0,
        "max_output_tokens": 8192,
    },
}

_MAX_ACCURACY_TIERS: dict[str, dict[str, Any]] = {
    "reasoning": {
        "primary": _g_entry("gemini-4-carbon"),
        "fallbacks": [
            _g_entry("gemini-4-neon"),
            _g_entry("gemini-3.1-pro-preview"),
            _g_entry("gemini-4-hydrogen"),
        ],
        "thinking_level": "high",
        "temperature": 0.0,
        "max_output_tokens": 16384,
    },
    "extraction": {
        "primary": _g_entry("gemini-4-hydrogen"),
        "fallbacks": [
            _g_entry("gemini-4-neon"),
            _g_entry("gemini-3.8-flash"),
            _g_entry("gemini-3.6-flash"),
        ],
        "thinking_level": "medium",
        "temperature": 0.0,
        "max_output_tokens": 32768,
    },
    "fast": {
        "primary": _g_entry("gemini-3.8-flash"),
        "fallbacks": [
            _g_entry("gemini-3.5-flash-lite"),
            _g_entry("gemini-3.1-flash-lite"),
        ],
        "thinking_level": "low",
        "temperature": 0.0,
        "max_output_tokens": 4096,
    },
    "fallback_open_weight": {
        "primary": _g_entry("gemma-4-31b-it"),
        "fallbacks": [
            _g_entry("gemma-4-26b-a4b-it"),
        ],
        "thinking_level": None,
        "temperature": 0.0,
        "max_output_tokens": 8192,
    },
}

PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "label": "Cân bằng",
        "description": "Chuẩn GMP · Bền vững 2027 (~5.040 đ/bài · độ chính xác không đổi, Mặc định).",
        "tiers": copy.deepcopy(_BALANCED_TIERS),
    },
    "economy": {
        "label": "Tiết kiệm",
        "description": "Tiết kiệm · Bền vững 2027 (~2.300 đ/bài · ưu tiên mô hình nhẹ cho tác vụ thường quy).",
        "tiers": copy.deepcopy(_ECONOMY_TIERS),
    },
    "max_accuracy": {
        "label": "Chính xác tối đa",
        "description": "Ưu tiên mô hình suy luận sâu nhất cho chuyên luận phức tạp và thẩm định.",
        "tiers": copy.deepcopy(_MAX_ACCURACY_TIERS),
    },
    "custom": {
        "label": "Tùy chỉnh",
        "description": "Cấu hình thủ công từng tầng mô hình và chuỗi dự phòng.",
        "tiers": copy.deepcopy(_BALANCED_TIERS),
    },
}


def get_routing_pricing_tip_markdown() -> str:
    """Return live 2026-12-09 routing & pricing guidance Markdown for UI display."""
    return (
        "**💡 Tham khảo chi phí (`2026-12-09` · bài TCNL 16 chỉ tiêu):** "
        "**Cân bằng** `~5.040 đ/bài` *(chuẩn GMP, bền vững 2027)* · "
        "**Tiết kiệm** `~2.300 đ/bài` *(bền vững 2027)*.\n\n"
        "- **⚠️ Lộ trình giá `01/01/2027`:** `gemini-3.8-flash` sẽ tăng giá ngang bằng "
        "`gemini-4-hydrogen` (`$1.50/$7.50` mỗi 1M token), trong khi `gemini-4-hydrogen` "
        "mạnh hơn và giữ chiết khấu **95% cache (`$0.075`)**.\n"
        "- **⚡ Hybrid DeepSeek (khi nạp thêm DeepSeek API Key):** Chọn `deepseek-v4-pro` cho "
        "**Tier 1** + `deepseek-flash` cho **Tier 2/3** (`~680 – 1.360 đ/bài` ngoài giờ cao điểm)."
    )


def _normalize_model_id(provider: str, model: str | None) -> str:
    cleaned = str(model or "").strip()
    if provider == "Google API":
        return _GOOGLE_MODEL_ALIASES.get(cleaned, cleaned)
    return cleaned


def _normalize_candidate(raw: Any, fallback_candidate: dict[str, str] | None = None) -> dict[str, str] | None:
    if isinstance(raw, dict):
        prov = str(raw.get("provider") or "").strip()
        model = str(raw.get("model") or "").strip()
    elif isinstance(raw, (list, tuple)) and len(raw) == 2:
        prov = str(raw[0] or "").strip()
        model = str(raw[1] or "").strip()
    else:
        return copy.deepcopy(fallback_candidate) if fallback_candidate else None

    if not prov:
        prov = (fallback_candidate or {}).get("provider", "Google API")
    model = _normalize_model_id(prov, model)
    if not model:
        return copy.deepcopy(fallback_candidate) if fallback_candidate else None
    return {"provider": prov, "model": model}


def _normalize_tier_dict(raw_tier: Any, default_tier: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw_tier, dict):
        return copy.deepcopy(default_tier)

    primary = _normalize_candidate(raw_tier.get("primary"), default_tier["primary"])
    if primary is None:
        primary = copy.deepcopy(default_tier["primary"])

    raw_fallbacks = raw_tier.get("fallbacks")
    if isinstance(raw_fallbacks, list):
        fallbacks: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = {(primary["provider"], primary["model"])}
        for item in raw_fallbacks:
            cand = _normalize_candidate(item)
            if cand is None:
                continue
            key = (cand["provider"], cand["model"])
            if key not in seen:
                seen.add(key)
                fallbacks.append(cand)
    else:
        fallbacks = [
            copy.deepcopy(c)
            for c in default_tier["fallbacks"]
            if (c["provider"], c["model"]) != (primary["provider"], primary["model"])
        ]

    if "thinking_level" in raw_tier:
        raw_tl = raw_tier.get("thinking_level")
        if raw_tl is None or str(raw_tl).strip() == "":
            thinking_level = None
        else:
            tl_str = str(raw_tl).strip().lower()
            thinking_level = tl_str if tl_str in SUPPORTED_THINKING_LEVELS else default_tier["thinking_level"]
    else:
        thinking_level = default_tier["thinking_level"]

    raw_temp = raw_tier.get("temperature", default_tier["temperature"])
    try:
        temperature = float(raw_temp) if not isinstance(raw_temp, bool) else float(default_tier["temperature"])
    except (TypeError, ValueError):
        temperature = float(default_tier["temperature"])
    temperature = max(0.0, min(2.0, temperature))

    raw_max_out = raw_tier.get("max_output_tokens", default_tier["max_output_tokens"])
    if raw_max_out is None:
        max_output_tokens = default_tier["max_output_tokens"]
    else:
        try:
            max_output_tokens = int(raw_max_out) if not isinstance(raw_max_out, bool) else int(default_tier["max_output_tokens"])
        except (TypeError, ValueError):
            max_output_tokens = int(default_tier["max_output_tokens"])
        if max_output_tokens <= 0:
            max_output_tokens = int(default_tier["max_output_tokens"])

    return {
        "primary": primary,
        "fallbacks": fallbacks,
        "thinking_level": thinking_level,
        "temperature": temperature,
        "max_output_tokens": max_output_tokens,
    }


def _sanitize_monthly_limits(raw_limits: Any) -> dict[str, int]:
    if not isinstance(raw_limits, dict):
        return {}
    clean: dict[str, int] = {}
    for k, v in raw_limits.items():
        model_name = str(k or "").strip()
        if not model_name:
            continue
        if isinstance(v, bool):
            continue
        try:
            limit_val = int(v)
        except (TypeError, ValueError):
            continue
        if limit_val >= 0:
            clean[model_name] = limit_val
    return clean


def _sanitize_global_fallback_order(raw_order: Any) -> list[str]:
    if not isinstance(raw_order, list):
        return list(DEFAULT_GLOBAL_FALLBACK_ORDER)
    clean: list[str] = []
    for item in raw_order:
        s = str(item or "").strip()
        if s and s not in clean:
            clean.append(s)
    for default_prov in DEFAULT_GLOBAL_FALLBACK_ORDER:
        if default_prov not in clean:
            clean.append(default_prov)
    return clean


def default_routing_config() -> dict[str, Any]:
    return {
        "version": 1,
        "preset": "balanced",
        "enable_auto_fallback": True,
        "allow_cross_provider_fallback": False,
        "enable_auto_smart_routing": True,
        "optimize_bilingual_via_tier3": True,
        "global_fallback_order": list(DEFAULT_GLOBAL_FALLBACK_ORDER),
        "monthly_token_limits": {},
        "tiers": copy.deepcopy(PRESETS["balanced"]["tiers"]),
    }


def _normalize_routing_config(raw: Any, *, detect_custom: bool = False) -> dict[str, Any]:
    defaults = default_routing_config()
    if not isinstance(raw, dict):
        return defaults

    raw_preset = str(raw.get("preset") or "balanced").strip().lower()
    if raw_preset not in PRESET_NAMES:
        raw_preset = "balanced"

    base_tiers = PRESETS["balanced"]["tiers"]
    raw_tiers = raw.get("tiers") if isinstance(raw.get("tiers"), dict) else {}
    normalized_tiers: dict[str, dict[str, Any]] = {}
    for tier_key in TIER_ORDER:
        normalized_tiers[tier_key] = _normalize_tier_dict(raw_tiers.get(tier_key), base_tiers[tier_key])

    preset = raw_preset
    if detect_custom and preset in ("balanced", "economy", "max_accuracy"):
        if normalized_tiers != PRESETS[preset]["tiers"]:
            preset = "custom"

    return {
        "version": 1,
        "preset": preset,
        "enable_auto_fallback": bool(raw.get("enable_auto_fallback", True)),
        "allow_cross_provider_fallback": bool(raw.get("allow_cross_provider_fallback", False)),
        "enable_auto_smart_routing": bool(raw.get("enable_auto_smart_routing", True)),
        "optimize_bilingual_via_tier3": bool(raw.get("optimize_bilingual_via_tier3", True)),
        "global_fallback_order": _sanitize_global_fallback_order(raw.get("global_fallback_order")),
        "monthly_token_limits": _sanitize_monthly_limits(raw.get("monthly_token_limits")),
        "tiers": normalized_tiers,
    }


def _resolve_config_path(config_path: str | os.PathLike | None = None) -> str:
    if config_path is not None:
        return os.path.abspath(os.fspath(config_path))
    return os.path.abspath(os.fspath(ROUTING_CONFIG_FILE))


def load_routing_config(config_path: str | os.PathLike | None = None) -> dict[str, Any]:
    """
    Read device routing config safely without creating `model_routing_config.json` on disk
    when missing (`create_if_missing=False`).
    """
    target = _resolve_config_path(config_path)
    raw, _meta = safe_read_json(
        target,
        default_factory=default_routing_config,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
        indent=2,
    )
    return _normalize_routing_config(raw, detect_custom=False)


def save_routing_config(config: dict[str, Any], config_path: str | os.PathLike | None = None) -> dict[str, Any]:
    """
    Validate, normalize (auto-switching `preset` to `"custom"` if tiers diverge from named preset),
    and atomically persist routing config.
    """
    target = _resolve_config_path(config_path)
    normalized = _normalize_routing_config(config, detect_custom=True)
    with get_path_lock(target):
        atomic_write_json(target, normalized, indent=2, backup=False)
    return normalized


def apply_preset(
    preset_name: str,
    *,
    preserve_limits_and_flags: bool = True,
    config_path: str | os.PathLike | None = None,
) -> dict[str, Any]:
    """Apply a named routing preset (`balanced`, `economy`, `max_accuracy`, or `custom`) and save."""
    target = _resolve_config_path(config_path)
    requested = str(preset_name or "").strip().lower()
    if requested not in PRESET_NAMES:
        requested = "balanced"

    current = load_routing_config(target)
    if requested == "custom":
        new_cfg = copy.deepcopy(current)
        new_cfg["preset"] = "custom"
    else:
        new_cfg = default_routing_config()
        new_cfg["preset"] = requested
        new_cfg["tiers"] = copy.deepcopy(PRESETS[requested]["tiers"])
        if preserve_limits_and_flags:
            new_cfg["enable_auto_fallback"] = current["enable_auto_fallback"]
            new_cfg["allow_cross_provider_fallback"] = current["allow_cross_provider_fallback"]
            new_cfg["enable_auto_smart_routing"] = current.get("enable_auto_smart_routing", True)
            new_cfg["optimize_bilingual_via_tier3"] = current.get("optimize_bilingual_via_tier3", True)
            new_cfg["global_fallback_order"] = list(current["global_fallback_order"])
            new_cfg["monthly_token_limits"] = dict(current["monthly_token_limits"])

    return save_routing_config(new_cfg, config_path=target)


def reset_routing_config(config_path: str | os.PathLike | None = None) -> dict[str, Any]:
    """Restore full factory default `balanced` configuration and save atomically."""
    return save_routing_config(default_routing_config(), config_path=config_path)


def get_tier_config(task_tier: str | None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a deep copy of the tier configuration, mapping unknown/empty tiers to `extraction`."""
    tier_key = str(task_tier or "").strip().lower()
    if tier_key not in TIER_ORDER:
        tier_key = "extraction"
    cfg = _normalize_routing_config(config, detect_custom=False) if config is not None else load_routing_config()
    return copy.deepcopy(cfg["tiers"][tier_key])


def get_fallback_chain_for_task(
    task_tier: str | None,
    primary_provider: str,
    primary_model: str,
    *,
    config: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """
    Return ordered fallback candidates `[{"provider": ..., "model": ...}, ...]`
    excluding `(primary_provider, canonical_primary_model)` and deduplicated.
    """
    cfg = _normalize_routing_config(config, detect_custom=False) if config is not None else load_routing_config()
    if not cfg.get("enable_auto_fallback", True):
        return []

    tier_key = str(task_tier or "").strip().lower()
    if tier_key not in TIER_ORDER:
        tier_key = "extraction"

    tier_cfg = cfg["tiers"][tier_key]
    canon_primary = _normalize_model_id(primary_provider, primary_model)
    seen: set[tuple[str, str]] = {(primary_provider, canon_primary)}
    allow_cross = bool(cfg.get("allow_cross_provider_fallback", False))

    raw_candidates = [tier_cfg["primary"]] + list(tier_cfg.get("fallbacks", []))
    chain: list[dict[str, str]] = []

    for item in raw_candidates:
        prov = item.get("provider", "")
        model = _normalize_model_id(prov, item.get("model", ""))
        if not prov or not model:
            continue
        if not allow_cross and prov != primary_provider:
            continue
        pair = (prov, model)
        if pair not in seen:
            seen.add(pair)
            chain.append({"provider": prov, "model": model})

    if allow_cross:
        for prov in cfg.get("global_fallback_order", DEFAULT_GLOBAL_FALLBACK_ORDER):
            if prov == primary_provider:
                continue
            for model_id in CROSS_PROVIDER_FALLBACK_DEFAULTS.get(prov, {}).get(tier_key, []):
                canon_m = _normalize_model_id(prov, model_id)
                pair = (prov, canon_m)
                if canon_m and pair not in seen:
                    seen.add(pair)
                    chain.append({"provider": prov, "model": canon_m})

    return chain


def resolve_task_execution(
    task_tier: str,
    *,
    active_providers: set[str] | list[str] | tuple[str, ...] | None = None,
    config_path: str | os.PathLike | None = None,
) -> dict[str, Any]:
    """
    Resolve effective execution parameters for a task tier from local routing config
    and an optional set/sequence of active providers (never imports core.key_manager).
    """
    tier_key = str(task_tier or "").strip().lower()
    if tier_key not in TIER_ORDER:
        tier_key = "extraction"

    cfg = load_routing_config(config_path=config_path)
    tier_cfg = get_tier_config(tier_key, config=cfg)

    candidates: list[tuple[str, str]] = []
    seen_candidates: set[tuple[str, str]] = set()
    for raw_item in [tier_cfg["primary"]] + list(tier_cfg.get("fallbacks", [])):
        if not isinstance(raw_item, dict):
            continue
        prov = str(raw_item.get("provider") or "").strip()
        model = _normalize_model_id(prov, raw_item.get("model"))
        if prov and model and (prov, model) not in seen_candidates:
            seen_candidates.add((prov, model))
            candidates.append((prov, model))

    active_set: set[str] = set()
    if active_providers is not None:
        for p in active_providers:
            p_str = str(p or "").strip()
            if p_str:
                active_set.add(p_str)

    chosen_prov = str(tier_cfg["primary"].get("provider") or "Google API").strip()
    chosen_model = _normalize_model_id(chosen_prov, tier_cfg["primary"].get("model"))

    if active_set:
        matched = next(((p, m) for p, m in candidates if p in active_set), None)
        if matched is not None:
            chosen_prov, chosen_model = matched
        else:
            fallback_matched = None
            for fb_prov in cfg.get("global_fallback_order", DEFAULT_GLOBAL_FALLBACK_ORDER):
                if fb_prov in active_set:
                    fb_models = CROSS_PROVIDER_FALLBACK_DEFAULTS.get(fb_prov, {}).get(tier_key, [])
                    if fb_models:
                        cand_m = _normalize_model_id(fb_prov, fb_models[0])
                        if cand_m:
                            fallback_matched = (fb_prov, cand_m)
                            break
            if fallback_matched is not None:
                chosen_prov, chosen_model = fallback_matched

    fallback_models = get_fallback_chain_for_task(
        tier_key,
        chosen_prov,
        chosen_model,
        config=cfg,
    )

    return {
        "task_tier": tier_key,
        "preset": cfg.get("preset", "balanced"),
        "provider": chosen_prov,
        "model": chosen_model,
        "fallback_models": fallback_models,
        "thinking_level": tier_cfg.get("thinking_level"),
        "temperature": tier_cfg.get("temperature", 0.0),
        "max_output_tokens": tier_cfg.get("max_output_tokens"),
        "enable_auto_fallback": bool(cfg.get("enable_auto_fallback", True)),
        "allow_cross_provider_fallback": bool(cfg.get("allow_cross_provider_fallback", False)),
        "enable_auto_smart_routing": bool(cfg.get("enable_auto_smart_routing", True)),
        "optimize_bilingual_via_tier3": bool(cfg.get("optimize_bilingual_via_tier3", True)),
    }


def compute_complexity_score(
    metrics: dict[str, Any] | None = None,
    *,
    has_usp_revision: bool = False,
    has_hplc_or_multiproc: bool = False,
    criteria_count: int = 0,
    has_scanned_or_noisy_ocr: bool = False,
    ambiguous_ratio: float = 0.0,
) -> dict[str, Any]:
    """
    Deterministic complexity scorer (< 20 ms):
      Score = 3*I(USP_Revision) + 2*I(HPLC_or_MultiProc) + 2*I(N_crit > 12)
            + 2*I(Scanned_or_NoisyOCR) + 2*I(AmbigRatio > 0.25)
    `Score <= 2` -> `"fast"` tier recommendation; `Score >= 3` -> `"standard"`.
    """
    if isinstance(metrics, dict):
        has_usp_revision = bool(metrics.get("has_usp_revision", has_usp_revision))
        has_hplc_or_multiproc = bool(metrics.get("has_hplc_or_multiproc", has_hplc_or_multiproc))
        criteria_count = int(metrics.get("criteria_count", criteria_count) or 0)
        has_scanned_or_noisy_ocr = bool(metrics.get("has_scanned_or_noisy_ocr", has_scanned_or_noisy_ocr))
        ambiguous_ratio = float(metrics.get("ambiguous_ratio", ambiguous_ratio) or 0.0)

    reasons: list[str] = []
    score = 0
    if has_usp_revision:
        score += 3
        reasons.append("USP_Revision (+3)")
    if has_hplc_or_multiproc:
        score += 2
        reasons.append("HPLC_or_MultiProc (+2)")
    if int(criteria_count or 0) > 12:
        score += 2
        reasons.append(f"N_crit={criteria_count}>12 (+2)")
    if has_scanned_or_noisy_ocr:
        score += 2
        reasons.append("Scanned_or_NoisyOCR (+2)")
    if float(ambiguous_ratio or 0.0) > 0.25:
        score += 2
        reasons.append(f"AmbigRatio={ambiguous_ratio:.2f}>0.25 (+2)")

    return {
        "score": score,
        "tier_recommendation": "fast" if score <= 2 else "standard",
        "reasons": reasons,
    }


def resolve_smart_routing(
    task_tier: str,
    complexity_score: int | dict[str, Any],
    *,
    active_providers: set[str] | list[str] | tuple[str, ...] | None = None,
    config_path: str | os.PathLike | None = None,
) -> dict[str, Any]:
    """
    Downscale `reasoning` / `extraction` to `fast` ONLY when:
      - `enable_auto_smart_routing=True`
      - `preset != "max_accuracy"`
      - `complexity_score <= 2`
    """
    tier_key = str(task_tier or "").strip().lower()
    if tier_key not in TIER_ORDER:
        tier_key = "extraction"

    if isinstance(complexity_score, dict):
        score_val = int(complexity_score.get("score", 0) or 0)
    else:
        score_val = int(complexity_score or 0)

    cfg = load_routing_config(config_path=config_path)
    preset = str(cfg.get("preset") or "balanced").strip().lower()
    smart_enabled = bool(cfg.get("enable_auto_smart_routing", True))

    should_downscale = (
        smart_enabled
        and preset != "max_accuracy"
        and score_val <= 2
        and tier_key in ("reasoning", "extraction")
    )
    effective_tier = "fast" if should_downscale else tier_key
    resolved = resolve_task_execution(
        effective_tier,
        active_providers=active_providers,
        config_path=config_path,
    )
    resolved["requested_tier"] = tier_key
    resolved["effective_tier"] = effective_tier
    resolved["smart_routed"] = effective_tier != tier_key
    resolved["complexity_score"] = score_val
    return resolved

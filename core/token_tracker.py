# -*- coding: utf-8 -*-
"""
Thread-safe, non-blocking, atomic per-model token & cost telemetry.
Persists to `token_usage.json` via `core.storage`.
"""
from __future__ import annotations

import copy
import csv
import datetime
import io
import logging
import math
import os
import threading
from typing import Any

from core.key_manager import resolve_model_alias
from core.storage import (
    BASE_DIR,
    atomic_write_json,
    get_path_lock,
    resolve_repo_path,
    safe_read_json,
)

logger = logging.getLogger(__name__)

TOKEN_USAGE_FILE: str = resolve_repo_path("token_usage.json", BASE_DIR)
RETENTION_DAYS: int = 90
RECENT_EVENTS_MAX: int = 100

MODEL_PRICING_PER_1M_USD: dict[str, dict[str, float]] = {
    # Google Gemini 4.x (95% Implicit Cache discount) / 3.x / Gemma 4
    "gemini-4-neon": {"input": 3.00, "cached_input": 0.15, "output": 15.00},
    "gemini-4-carbon": {"input": 4.00, "cached_input": 0.20, "output": 20.00},
    "gemini-4-hydrogen": {"input": 1.50, "cached_input": 0.075, "output": 7.50},
    # gemini-3.8-flash promo rate until 2026-12-31; rises to 1.50/0.15/7.50 on 2027-01-01
    "gemini-3.8-flash": {"input": 0.75, "cached_input": 0.075, "output": 3.75},
    "gemini-3.6-flash": {"input": 0.75, "cached_input": 0.075, "output": 3.75},
    "gemini-3.5-flash-lite": {"input": 0.30, "cached_input": 0.0375, "output": 2.50},
    "gemini-3.1-pro-preview": {"input": 2.00, "cached_input": 0.50, "output": 12.00},
    "gemini-3.1-flash-lite": {"input": 0.10, "cached_input": 0.025, "output": 0.40},
    "gemma-4-31b-it": {"input": 0.00, "cached_input": 0.00, "output": 0.00},
    "gemma-4-26b-a4b-it": {"input": 0.00, "cached_input": 0.00, "output": 0.00},
    # DeepSeek (off-peak ~79% of week; peak hours x2)
    "deepseek-flash": {"input": 0.15, "cached_input": 0.003, "output": 0.60},
    "deepseek-v4-pro": {"input": 0.66, "cached_input": 0.022, "output": 1.98},
    # OpenAI
    "gpt-4o": {"input": 2.50, "cached_input": 1.25, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "cached_input": 0.075, "output": 0.60},
}

_LOCK = threading.RLock()
_SESSION_TOTALS: dict[str, Any] = {
    "total_tokens": 0,
    "requests": 0,
    "estimated_cost_usd": 0.0,
}


def _empty_usage_data() -> dict[str, Any]:
    return {
        "version": 1,
        "summary_by_model": {},
        "daily": {},
        "by_tier": {},
        "recent_events": [],
    }


def _resolve_usage_file(usage_file: str | os.PathLike | None = None) -> str:
    if usage_file is not None:
        return os.path.abspath(os.fspath(usage_file))
    env_path = os.environ.get("QC_AI_TOKEN_USAGE_FILE", "").strip()
    if env_path:
        return os.path.abspath(env_path)
    return os.path.abspath(os.fspath(TOKEN_USAGE_FILE))


def _is_tracking_disabled(usage_file: str | os.PathLike | None = None) -> bool:
    if usage_file is not None:
        return False
    return os.environ.get("QC_AI_DISABLE_TOKEN_TRACKING", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


def _safe_int_token(val: Any) -> int:
    """Safely coerce numeric token counts while rejecting bools, NaNs, and MagicMock objects."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return 0
    return max(0, int(val))


def _safe_float_cost(val: Any, default: float = 0.0) -> float:
    """Safely coerce non-negative finite float costs, rejecting bools, NaNs, Inf, and malformed values."""
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if math.isnan(num) or math.isinf(num) or num < 0.0:
        return default
    return num


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def extract_google_usage(obj: Any) -> dict[str, int]:
    """Safely extract normalized integer token counts from a Google GenAI response or chunk."""
    empty = {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "total_tokens": 0,
    }
    try:
        meta = _get_field(obj, "usage_metadata")
        if meta is None:
            return empty
        inp = _safe_int_token(_get_field(meta, "prompt_token_count"))
        cached = _safe_int_token(_get_field(meta, "cached_content_token_count"))
        out = _safe_int_token(_get_field(meta, "candidates_token_count"))
        think = _safe_int_token(_get_field(meta, "thoughts_token_count"))
        tot = _safe_int_token(_get_field(meta, "total_token_count"))
        if tot <= 0 and (inp + out + think) > 0:
            tot = inp + out + think
        return {
            "input_tokens": inp,
            "cached_input_tokens": min(cached, inp) if inp > 0 else cached,
            "output_tokens": out,
            "thinking_tokens": think,
            "total_tokens": tot,
        }
    except Exception as exc:
        logger.debug("extract_google_usage failed: %s", exc)
        return empty


def extract_openai_usage(obj: Any) -> dict[str, int]:
    """Safely extract normalized integer token counts from an OpenAI/DeepSeek response or chunk."""
    empty = {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "total_tokens": 0,
    }
    try:
        usage = _get_field(obj, "usage")
        if usage is None:
            return empty
        inp = _safe_int_token(_get_field(usage, "prompt_tokens"))
        out = _safe_int_token(_get_field(usage, "completion_tokens"))
        tot = _safe_int_token(_get_field(usage, "total_tokens"))

        prompt_details = _get_field(usage, "prompt_tokens_details")
        cached = _safe_int_token(_get_field(prompt_details, "cached_tokens"))
        if cached == 0:
            cached = _safe_int_token(_get_field(usage, "prompt_cache_hit_tokens"))

        comp_details = _get_field(usage, "completion_tokens_details")
        think = _safe_int_token(_get_field(comp_details, "reasoning_tokens"))

        if tot <= 0 and (inp + out + think) > 0:
            tot = inp + out + think

        return {
            "input_tokens": inp,
            "cached_input_tokens": min(cached, inp) if inp > 0 else cached,
            "output_tokens": out,
            "thinking_tokens": think,
            "total_tokens": tot,
        }
    except Exception as exc:
        logger.debug("extract_openai_usage failed: %s", exc)
        return empty


def is_deepseek_peak_hour_utc(dt: datetime.datetime | None = None) -> bool:
    """Return True if UTC time falls in DeepSeek peak window (00:30–08:30 UTC)."""
    if dt is None:
        utc_dt = datetime.datetime.now(datetime.timezone.utc)
    elif dt.tzinfo is not None:
        utc_dt = dt.astimezone(datetime.timezone.utc)
    else:
        utc_dt = dt
    t = utc_dt.time()
    return datetime.time(0, 30) <= t <= datetime.time(8, 30)


def _coerce_timestamp_and_date(
    timestamp: datetime.datetime | datetime.date | str | None,
) -> tuple[datetime.date, datetime.datetime | None]:
    if timestamp is None:
        return datetime.date.today(), None
    if isinstance(timestamp, datetime.datetime):
        return timestamp.date(), timestamp
    if isinstance(timestamp, datetime.date):
        return timestamp, None
    if isinstance(timestamp, str) and timestamp.strip():
        raw = timestamp.strip()
        try:
            dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.date(), dt
        except ValueError:
            try:
                d = datetime.date.fromisoformat(raw[:10])
                return d, None
            except ValueError:
                pass
    return datetime.date.today(), None


def get_model_pricing(
    model: str,
    *,
    timestamp: datetime.datetime | datetime.date | str | None = None,
    is_deepseek_peak_hour: bool | None = None,
    apply_peak_multiplier: bool = True,
) -> dict[str, float] | None:
    """
    Return effective per-1M-token USD pricing for `model`:
    - On/after `2027-01-01`, `gemini-3.8-flash` rises 2x to `$1.50 / $0.15 / $7.50`.
    - For `deepseek-*`, applies `2x` multiplier during DeepSeek peak UTC window when requested.
    """
    canon = resolve_model_alias(model)
    base_rates = MODEL_PRICING_PER_1M_USD.get(canon)
    if not base_rates:
        return None
    rates = dict(base_rates)

    eff_date, eff_dt = _coerce_timestamp_and_date(timestamp)
    if canon == "gemini-3.8-flash" and eff_date >= datetime.date(2027, 1, 1):
        rates = {"input": 1.50, "cached_input": 0.15, "output": 7.50}

    if canon.startswith("deepseek-"):
        if is_deepseek_peak_hour is True:
            peak = True
        elif is_deepseek_peak_hour is False:
            peak = False
        else:
            if not apply_peak_multiplier:
                peak = False
            elif eff_dt is not None:
                peak = is_deepseek_peak_hour_utc(eff_dt)
            elif timestamp is None:
                peak = is_deepseek_peak_hour_utc(None)
            else:
                peak = False
        if peak:
            rates = {k: round(v * 2.0, 6) for k, v in rates.items()}

    return rates


def estimate_cost_usd(
    model: str,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    thinking_tokens: int = 0,
    *,
    timestamp: datetime.datetime | datetime.date | str | None = None,
    apply_peak_multiplier: bool = False,
) -> float:
    """Estimate USD cost using `get_model_pricing` (0.0 for unknown models)."""
    rates = get_model_pricing(
        model,
        timestamp=timestamp,
        apply_peak_multiplier=apply_peak_multiplier,
    )
    if not rates:
        return 0.0
    inp = _safe_int_token(input_tokens)
    cached = min(inp, _safe_int_token(cached_input_tokens))
    out = _safe_int_token(output_tokens)
    think = _safe_int_token(thinking_tokens)
    non_cached = max(0, inp - cached)
    cost = (
        non_cached * rates["input"]
        + cached * rates["cached_input"]
        + (out + think) * rates["output"]
    ) / 1_000_000.0
    return round(cost, 8)


def build_gemini_batch_request(
    requests_list: list[dict[str, Any]],
    *,
    model: str = "gemini-4-hydrogen",
    display_name: str = "qc_ai_batch",
) -> dict[str, Any]:
    """Build a Gemini Batch API payload descriptor (50% cost reduction for large async batches)."""
    canon_model = resolve_model_alias(model)
    formatted_requests: list[dict[str, Any]] = []
    for idx, req in enumerate(requests_list or []):
        if not isinstance(req, dict):
            continue
        custom_id = str(req.get("custom_id") or f"req_{idx}")
        contents = req.get("contents")
        if contents is None:
            user_txt = str(req.get("user_content") or "")
            contents = [{"role": "user", "parts": [{"text": user_txt}]}]
        item: dict[str, Any] = {
            "key": custom_id,
            "request": {
                "contents": contents,
            },
        }
        sys_inst = str(req.get("system_instruction") or "").strip()
        if sys_inst:
            item["request"]["system_instruction"] = {"parts": [{"text": sys_inst}]}
        gen_cfg: dict[str, Any] = {}
        if req.get("temperature") is not None:
            gen_cfg["temperature"] = req["temperature"]
        if req.get("response_mime_type"):
            gen_cfg["response_mime_type"] = req["response_mime_type"]
        if req.get("response_schema") is not None:
            gen_cfg["response_schema"] = req["response_schema"]
        if gen_cfg:
            item["request"]["generation_config"] = gen_cfg
        formatted_requests.append(item)

    return {
        "model": f"models/{canon_model}" if not canon_model.startswith("models/") else canon_model,
        "display_name": str(display_name or "qc_ai_batch"),
        "requests": formatted_requests,
        "discount_factor": 0.5,
    }


def get_session_token_stats() -> dict[str, Any]:
    with _LOCK:
        return {
            "total_tokens": int(_SESSION_TOTALS["total_tokens"]),
            "requests": int(_SESSION_TOTALS["requests"]),
            "estimated_cost_usd": round(_safe_float_cost(_SESSION_TOTALS["estimated_cost_usd"]), 8),
        }


def get_session_token_total() -> int:
    with _LOCK:
        return int(_SESSION_TOTALS["total_tokens"])


def _parse_timestamp(timestamp: datetime.datetime | str | None) -> datetime.datetime:
    if isinstance(timestamp, datetime.datetime):
        return timestamp
    if isinstance(timestamp, str) and timestamp.strip():
        try:
            return datetime.datetime.fromisoformat(timestamp.strip())
        except ValueError as exc:
            logger.debug("Invalid timestamp %r: %s", timestamp, exc)
    return datetime.datetime.now().replace(microsecond=0)


def _accumulate_bucket(
    bucket: dict[str, Any],
    model_key: str,
    provider: str,
    *,
    is_fallback: bool,
    inp: int,
    cached: int,
    out: int,
    think: int,
    tot: int,
    cost: float,
    iso_ts: str | None = None,
) -> None:
    entry = bucket.get(model_key)
    if not isinstance(entry, dict):
        entry = {
            "provider": provider,
            "requests": 0,
            "fallback_hits": 0,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "thinking_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": 0.0,
        }
        bucket[model_key] = entry

    entry["provider"] = provider or entry.get("provider", "")
    entry["requests"] = _safe_int_token(entry.get("requests")) + 1
    entry["fallback_hits"] = _safe_int_token(entry.get("fallback_hits")) + (1 if is_fallback else 0)
    entry["input_tokens"] = _safe_int_token(entry.get("input_tokens")) + inp
    entry["cached_input_tokens"] = _safe_int_token(entry.get("cached_input_tokens")) + cached
    entry["output_tokens"] = _safe_int_token(entry.get("output_tokens")) + out
    entry["thinking_tokens"] = _safe_int_token(entry.get("thinking_tokens")) + think
    entry["total_tokens"] = _safe_int_token(entry.get("total_tokens")) + tot
    prev_cost = _safe_float_cost(entry.get("estimated_cost_usd"))
    entry["estimated_cost_usd"] = round(prev_cost + cost, 8)
    if iso_ts is not None:
        entry["last_used_at"] = iso_ts


def _prune_daily(daily: dict[str, Any], ref_date: datetime.date) -> dict[str, Any]:
    cutoff = (ref_date - datetime.timedelta(days=RETENTION_DAYS - 1)).strftime("%Y-%m-%d")
    valid_dates = sorted(
        (d for d in daily.keys() if isinstance(d, str) and len(d) == 10 and d >= cutoff),
        reverse=True,
    )[:RETENTION_DAYS]
    return {d: daily[d] for d in sorted(valid_dates)}


def record_token_usage(
    *,
    provider: str,
    actual_model: str,
    requested_model: str | None = None,
    is_fallback: bool | None = None,
    task_tier: str | None = None,
    input_tokens: int = 0,
    cached_input_tokens: int = 0,
    output_tokens: int = 0,
    thinking_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: int | float = 0,
    timestamp: datetime.datetime | str | None = None,
    usage_file: str | None = None,
) -> dict[str, Any] | None:
    """
    Record a single AI call's token usage & cost atomically.
    Strictly non-blocking: never raises exceptions to callers.
    """
    if _is_tracking_disabled(usage_file):
        return None

    try:
        target = _resolve_usage_file(usage_file)
        dt = _parse_timestamp(timestamp)
        iso_ts = dt.replace(microsecond=0).isoformat()
        date_str = dt.date().strftime("%Y-%m-%d")

        canon_actual = resolve_model_alias(actual_model) if provider == "Google API" else str(actual_model or "").strip()
        canon_req_raw = requested_model or actual_model
        canon_req = resolve_model_alias(canon_req_raw) if provider == "Google API" else str(canon_req_raw or "").strip()
        if not canon_actual:
            canon_actual = canon_req or "unknown"
        if not canon_req:
            canon_req = canon_actual

        fallback_flag = bool(is_fallback) if is_fallback is not None else (canon_req != canon_actual)
        tier_key = (task_tier or "").strip().lower() or "manual"

        inp = _safe_int_token(input_tokens)
        cached = min(inp, _safe_int_token(cached_input_tokens)) if inp > 0 else _safe_int_token(cached_input_tokens)
        out = _safe_int_token(output_tokens)
        think = _safe_int_token(thinking_tokens)
        tot = _safe_int_token(total_tokens)
        if tot <= 0:
            tot = inp + out + think

        lat_ms = _safe_int_token(latency_ms)
        cost = estimate_cost_usd(canon_actual, inp, cached, out, think)

        event = {
            "timestamp": iso_ts,
            "provider": provider,
            "requested_model": canon_req,
            "actual_model": canon_actual,
            "is_fallback": fallback_flag,
            "task_tier": tier_key,
            "input_tokens": inp,
            "cached_input_tokens": cached,
            "output_tokens": out,
            "thinking_tokens": think,
            "total_tokens": tot,
            "estimated_cost_usd": cost,
            "latency_ms": lat_ms,
        }

        with _LOCK:
            with get_path_lock(target):
                data, _meta = safe_read_json(
                    target,
                    default_factory=_empty_usage_data,
                    create_if_missing=False,
                    expected_type=dict,
                    allow_overwrite_on_corrupt=False,
                    indent=2,
                )
                if not isinstance(data.get("summary_by_model"), dict):
                    data["summary_by_model"] = {}
                if not isinstance(data.get("daily"), dict):
                    data["daily"] = {}
                if not isinstance(data.get("by_tier"), dict):
                    data["by_tier"] = {}
                if not isinstance(data.get("recent_events"), list):
                    data["recent_events"] = []

                data["version"] = 1

                _accumulate_bucket(
                    data["summary_by_model"],
                    canon_actual,
                    provider,
                    is_fallback=fallback_flag,
                    inp=inp,
                    cached=cached,
                    out=out,
                    think=think,
                    tot=tot,
                    cost=cost,
                    iso_ts=iso_ts,
                )

                day_bucket = data["daily"].setdefault(date_str, {})
                if not isinstance(day_bucket, dict):
                    day_bucket = {}
                    data["daily"][date_str] = day_bucket
                _accumulate_bucket(
                    day_bucket,
                    canon_actual,
                    provider,
                    is_fallback=fallback_flag,
                    inp=inp,
                    cached=cached,
                    out=out,
                    think=think,
                    tot=tot,
                    cost=cost,
                )
                # Prune daily relative to max date present (or event date)
                ref_date = dt.date()
                for d_key in data["daily"].keys():
                    try:
                        parsed_d = datetime.date.fromisoformat(d_key)
                        if parsed_d > ref_date:
                            ref_date = parsed_d
                    except ValueError:
                        continue
                data["daily"] = _prune_daily(data["daily"], ref_date)

                tier_bucket = data["by_tier"].setdefault(tier_key, {})
                if not isinstance(tier_bucket, dict):
                    tier_bucket = {}
                    data["by_tier"][tier_key] = tier_bucket
                _accumulate_bucket(
                    tier_bucket,
                    canon_actual,
                    provider,
                    is_fallback=fallback_flag,
                    inp=inp,
                    cached=cached,
                    out=out,
                    think=think,
                    tot=tot,
                    cost=cost,
                )

                data["recent_events"].append(event)
                if len(data["recent_events"]) > RECENT_EVENTS_MAX:
                    data["recent_events"] = data["recent_events"][-RECENT_EVENTS_MAX:]

                atomic_write_json(target, data, indent=2, backup=False)

            _SESSION_TOTALS["total_tokens"] += tot
            _SESSION_TOTALS["requests"] += 1
            _SESSION_TOTALS["estimated_cost_usd"] = round(
                _safe_float_cost(_SESSION_TOTALS["estimated_cost_usd"]) + cost, 8
            )

        return event
    except Exception as exc:
        logger.debug("record_token_usage failed safely: %s", exc)
        return None


def _merge_model_buckets(target_by_model: dict[str, dict[str, Any]], source_bucket: dict[str, Any]) -> None:
    if not isinstance(source_bucket, dict):
        return
    for model_name, raw_stats in source_bucket.items():
        if not isinstance(raw_stats, dict):
            continue
        existing = target_by_model.get(model_name)
        if existing is None:
            existing = {
                "provider": str(raw_stats.get("provider", "")),
                "requests": 0,
                "fallback_hits": 0,
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
            }
            target_by_model[model_name] = existing
        if not existing["provider"] and raw_stats.get("provider"):
            existing["provider"] = str(raw_stats.get("provider", ""))
        existing["requests"] += _safe_int_token(raw_stats.get("requests"))
        existing["fallback_hits"] += _safe_int_token(raw_stats.get("fallback_hits"))
        existing["input_tokens"] += _safe_int_token(raw_stats.get("input_tokens"))
        existing["cached_input_tokens"] += _safe_int_token(raw_stats.get("cached_input_tokens"))
        existing["output_tokens"] += _safe_int_token(raw_stats.get("output_tokens"))
        existing["thinking_tokens"] += _safe_int_token(raw_stats.get("thinking_tokens"))
        existing["total_tokens"] += _safe_int_token(raw_stats.get("total_tokens"))
        existing["estimated_cost_usd"] = round(
            existing["estimated_cost_usd"] + _safe_float_cost(raw_stats.get("estimated_cost_usd")),
            8,
        )
        if raw_stats.get("last_used_at"):
            prev_ts = existing.get("last_used_at", "")
            if str(raw_stats["last_used_at"]) > str(prev_ts):
                existing["last_used_at"] = raw_stats["last_used_at"]


def _compute_totals(by_model: dict[str, dict[str, Any]]) -> dict[str, Any]:
    requests = 0
    fallback_hits = 0
    inp = 0
    cached = 0
    out = 0
    think = 0
    tot = 0
    cost = 0.0
    for stats in by_model.values():
        requests += _safe_int_token(stats.get("requests"))
        fallback_hits += _safe_int_token(stats.get("fallback_hits"))
        inp += _safe_int_token(stats.get("input_tokens"))
        cached += _safe_int_token(stats.get("cached_input_tokens"))
        out += _safe_int_token(stats.get("output_tokens"))
        think += _safe_int_token(stats.get("thinking_tokens"))
        tot += _safe_int_token(stats.get("total_tokens"))
        cost += _safe_float_cost(stats.get("estimated_cost_usd"))
    cache_hit_pct = round((cached / inp) * 100.0, 2) if inp > 0 else 0.0
    return {
        "requests": requests,
        "fallback_hits": fallback_hits,
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "cache_hit_pct": cache_hit_pct,
        "output_tokens": out,
        "thinking_tokens": think,
        "total_tokens": tot,
        "estimated_cost_usd": round(cost, 8),
    }


def _date_matches_period(date_str: str, period: str, ref_date: datetime.date) -> bool:
    if period == "all":
        return True
    if period == "today":
        return date_str == ref_date.strftime("%Y-%m-%d")
    if period == "month":
        return date_str.startswith(ref_date.strftime("%Y-%m-"))
    try:
        d = datetime.date.fromisoformat(date_str)
    except ValueError:
        return False
    if period == "7d":
        start = ref_date - datetime.timedelta(days=6)
        return start <= d <= ref_date
    if period == "30d":
        start = ref_date - datetime.timedelta(days=29)
        return start <= d <= ref_date
    return True


def get_usage_summary(
    period: str = "all",
    *,
    usage_file: str | None = None,
    now: datetime.date | None = None,
) -> dict[str, Any]:
    """
    Read-only token usage summary (`create_if_missing=False`).
    Supported periods: `"all"`, `"today"`, `"7d"`, `"30d"`, `"month"`.
    """
    norm_period = (period or "all").strip().lower()
    if norm_period not in ("all", "today", "7d", "30d", "month"):
        norm_period = "all"

    ref_date = now or datetime.date.today()
    target = _resolve_usage_file(usage_file)

    data, _meta = safe_read_json(
        target,
        default_factory=_empty_usage_data,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
        indent=2,
    )

    daily_raw = data.get("daily") if isinstance(data.get("daily"), dict) else {}
    summary_raw = data.get("summary_by_model") if isinstance(data.get("summary_by_model"), dict) else {}
    by_tier_raw = data.get("by_tier") if isinstance(data.get("by_tier"), dict) else {}
    recent_raw = data.get("recent_events") if isinstance(data.get("recent_events"), list) else []

    filtered_daily: dict[str, dict[str, Any]] = {}
    for date_str, day_bucket in sorted(daily_raw.items()):
        if isinstance(date_str, str) and isinstance(day_bucket, dict) and _date_matches_period(date_str, norm_period, ref_date):
            filtered_daily[date_str] = copy.deepcopy(day_bucket)

    by_model: dict[str, dict[str, Any]] = {}
    if norm_period == "all":
        if summary_raw:
            _merge_model_buckets(by_model, summary_raw)
        elif filtered_daily:
            for day_bucket in filtered_daily.values():
                _merge_model_buckets(by_model, day_bucket)
    else:
        for day_bucket in filtered_daily.values():
            _merge_model_buckets(by_model, day_bucket)

    filtered_recent: list[dict[str, Any]] = []
    for ev in recent_raw:
        if not isinstance(ev, dict):
            continue
        if norm_period == "all":
            filtered_recent.append(copy.deepcopy(ev))
        else:
            ev_date = str(ev.get("timestamp", ""))[:10]
            if _date_matches_period(ev_date, norm_period, ref_date):
                filtered_recent.append(copy.deepcopy(ev))

    return {
        "period": norm_period,
        "totals": _compute_totals(by_model),
        "by_model": by_model,
        "daily": filtered_daily,
        "by_tier": copy.deepcopy(by_tier_raw),
        "recent_events": filtered_recent,
    }


def evaluate_monthly_token_alerts(
    monthly_limits: dict[str, int] | None = None,
    *,
    usage_file: str | None = None,
    now: datetime.date | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Purely informational visual budget evaluation (`"ok"`, `"warning"`, `"exceeded"`).
    Never blocks AI calls or raises exceptions.
    """
    if not monthly_limits or not isinstance(monthly_limits, dict):
        return {}
    try:
        month_summary = get_usage_summary(period="month", usage_file=usage_file, now=now)
        month_by_model = month_summary.get("by_model", {})
        alerts: dict[str, dict[str, Any]] = {}
        for model_name, raw_limit in monthly_limits.items():
            if raw_limit is None or isinstance(raw_limit, bool):
                continue
            try:
                limit_val = int(raw_limit)
            except (TypeError, ValueError):
                continue
            if limit_val <= 0:
                continue
            used = _safe_int_token(month_by_model.get(model_name, {}).get("total_tokens", 0))
            pct = round((used / limit_val) * 100.0, 2)
            if pct >= 100.0:
                status = "exceeded"
            elif pct >= 80.0:
                status = "warning"
            else:
                status = "ok"
            alerts[model_name] = {
                "model": model_name,
                "used_tokens": used,
                "limit_tokens": limit_val,
                "usage_pct": pct,
                "status": status,
            }
        return alerts
    except Exception as exc:
        logger.debug("evaluate_monthly_token_alerts failed safely: %s", exc)
        return {}


def export_usage_csv(period: str = "all", *, usage_file: str | None = None) -> str:
    """Export per-model aggregated usage as a UTF-8 CSV string sorted by total_tokens descending."""
    summary = get_usage_summary(period=period, usage_file=usage_file)
    by_model = summary.get("by_model", {})
    rows = sorted(
        by_model.items(),
        key=lambda item: (-_safe_int_token(item[1].get("total_tokens")), item[0]),
    )
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "model",
            "provider",
            "requests",
            "fallback_hits",
            "input_tokens",
            "cached_input_tokens",
            "output_tokens",
            "thinking_tokens",
            "total_tokens",
            "estimated_cost_usd",
        ]
    )
    for model_name, stats in rows:
        writer.writerow(
            [
                model_name,
                stats.get("provider", ""),
                _safe_int_token(stats.get("requests")),
                _safe_int_token(stats.get("fallback_hits")),
                _safe_int_token(stats.get("input_tokens")),
                _safe_int_token(stats.get("cached_input_tokens")),
                _safe_int_token(stats.get("output_tokens")),
                _safe_int_token(stats.get("thinking_tokens")),
                _safe_int_token(stats.get("total_tokens")),
                round(_safe_float_cost(stats.get("estimated_cost_usd")), 8),
            ]
        )
    return "\ufeff" + buf.getvalue()


def reset_usage_stats(*, usage_file: str | None = None) -> dict[str, Any]:
    """Reset persisted token usage stats and in-memory session totals."""
    target = _resolve_usage_file(usage_file)
    empty = _empty_usage_data()
    with _LOCK:
        with get_path_lock(target):
            atomic_write_json(target, empty, indent=2, backup=False)
        _SESSION_TOTALS["total_tokens"] = 0
        _SESSION_TOTALS["requests"] = 0
        _SESSION_TOTALS["estimated_cost_usd"] = 0.0
    return empty

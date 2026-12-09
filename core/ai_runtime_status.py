# -*- coding: utf-8 -*-
"""
Purely in-memory, thread-safe realtime AI execution status monitor.
Zero disk I/O (zero latency) for tracking active, fallback, and recent session AI calls.
"""
from __future__ import annotations

import copy
import datetime
import math
import threading
import time
import uuid
from typing import Any

RECENT_SESSION_CALLS_MAX: int = 15

_LOCK = threading.RLock()
_ACTIVE_CALLS: dict[str, dict[str, Any]] = {}
_LAST_COMPLETED: dict[str, Any] | None = None
_RECENT_SESSION_CALLS: list[dict[str, Any]] = []


def _safe_int(val: Any) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return 0
    return max(0, int(val))


def _safe_latency_ms(val: Any) -> int:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return 0
    return max(0, round(float(val)))


def _now_iso() -> str:
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def begin_ai_call(
    task_tier: str | None = None,
    task_label: str | None = None,
    provider: str = "",
    requested_model: str = "",
    current_model: str = "",
    mode: str = "sync",
) -> str:
    """Register an active AI call in memory and return its unique call_id."""
    call_id = uuid.uuid4().hex[:12]
    norm_tier = str(task_tier).strip() if task_tier is not None and str(task_tier).strip() else None
    norm_label = str(task_label).strip() if task_label is not None and str(task_label).strip() else None
    prov_str = str(provider or "").strip()
    req_model_str = str(requested_model or "").strip()
    curr_model_str = str(current_model or req_model_str).strip()
    mode_str = str(mode or "sync").strip() or "sync"

    entry: dict[str, Any] = {
        "call_id": call_id,
        "task_tier": norm_tier,
        "task_label": norm_label,
        "mode": mode_str,
        "status": "running",
        "provider": prov_str,
        "requested_model": req_model_str,
        "current_provider": prov_str,
        "current_model": curr_model_str,
        "started_at": _now_iso(),
        "started_perf": time.perf_counter(),
        "is_fallback": False,
        "fallback_reason": "",
        "fallback_history": [],
    }
    with _LOCK:
        _ACTIVE_CALLS[call_id] = entry
    return call_id


def mark_ai_call_fallback(
    call_id: str,
    provider: str,
    new_model: str,
    reason: str = "",
) -> None:
    """Record a fallback transition for an active AI call (no-op if call_id not active)."""
    if not call_id:
        return
    with _LOCK:
        entry = _ACTIVE_CALLS.get(call_id)
        if entry is None:
            return
        from_provider = str(entry.get("current_provider") or entry.get("provider") or "")
        from_model = str(entry.get("current_model") or entry.get("requested_model") or "")
        to_provider = str(provider or from_provider or "").strip()
        to_model = str(new_model or "").strip()
        reason_str = str(reason or "").strip()

        entry["current_provider"] = to_provider
        entry["current_model"] = to_model
        entry["is_fallback"] = True
        entry["fallback_reason"] = reason_str
        entry["fallback_history"].append(
            {
                "from_provider": from_provider,
                "from_model": from_model,
                "to_provider": to_provider,
                "to_model": to_model,
                "reason": reason_str,
                "timestamp": _now_iso(),
            }
        )


def finish_ai_call(
    call_id: str,
    provider: str = "",
    actual_model: str = "",
    status: str = "success",
    input_tokens: int = 0,
    cached_tokens: int = 0,
    output_tokens: int = 0,
    thinking_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: int | float = 0,
    error: str | None = None,
) -> dict[str, Any] | None:
    """Complete and archive an active AI call; returns the completed record or None."""
    global _LAST_COMPLETED
    if not call_id:
        return None

    with _LOCK:
        entry = _ACTIVE_CALLS.pop(call_id, None)
        if entry is None:
            return None

        eff_latency_ms = _safe_latency_ms(latency_ms)
        if eff_latency_ms <= 0:
            started_perf = entry.get("started_perf")
            if isinstance(started_perf, (int, float)):
                eff_latency_ms = max(0, round((time.perf_counter() - started_perf) * 1000))

        eff_provider = str(
            provider or entry.get("current_provider") or entry.get("provider") or ""
        ).strip()
        eff_model = str(
            actual_model or entry.get("current_model") or entry.get("requested_model") or ""
        ).strip()
        eff_status = str(status or "success").strip().lower()
        if eff_status not in ("success", "error", "cancelled"):
            eff_status = "error" if error else "success"

        inp = _safe_int(input_tokens)
        cached_raw = _safe_int(cached_tokens)
        cached = min(inp, cached_raw) if inp > 0 else cached_raw
        out = _safe_int(output_tokens)
        think = _safe_int(thinking_tokens)
        tot = _safe_int(total_tokens)
        if tot <= 0 and (inp + out + think) > 0:
            tot = inp + out + think

        req_provider = str(entry.get("provider") or "")
        req_model = str(entry.get("requested_model") or "")
        is_fallback = bool(entry.get("is_fallback"))
        if (eff_model and req_model and eff_model != req_model) or (
            eff_provider and req_provider and eff_provider != req_provider
        ):
            is_fallback = True

        record: dict[str, Any] = {
            "call_id": call_id,
            "task_tier": entry.get("task_tier"),
            "task_label": entry.get("task_label"),
            "mode": entry.get("mode", "sync"),
            "provider": eff_provider,
            "requested_provider": req_provider,
            "requested_model": req_model,
            "actual_model": eff_model,
            "is_fallback": is_fallback,
            "fallback_reason": entry.get("fallback_reason", ""),
            "fallback_history": copy.deepcopy(entry.get("fallback_history", [])),
            "status": eff_status,
            "input_tokens": inp,
            "cached_tokens": cached,
            "output_tokens": out,
            "thinking_tokens": think,
            "total_tokens": tot,
            "latency_ms": eff_latency_ms,
            "error": str(error) if error is not None else None,
            "started_at": entry.get("started_at"),
            "finished_at": _now_iso(),
        }

        if eff_status in ("success", "error"):
            _LAST_COMPLETED = copy.deepcopy(record)

        _RECENT_SESSION_CALLS.insert(0, copy.deepcopy(record))
        if len(_RECENT_SESSION_CALLS) > RECENT_SESSION_CALLS_MAX:
            del _RECENT_SESSION_CALLS[RECENT_SESSION_CALLS_MAX:]

        return copy.deepcopy(record)


def get_runtime_snapshot() -> dict[str, Any]:
    """Return a deep-copied snapshot of active calls, last completed call, and recent session calls."""
    with _LOCK:
        now_perf = time.perf_counter()
        active_calls: list[dict[str, Any]] = []
        for entry in _ACTIVE_CALLS.values():
            started_perf = entry.get("started_perf", now_perf)
            elapsed_ms = max(0, round((now_perf - float(started_perf)) * 1000))
            item = {k: copy.deepcopy(v) for k, v in entry.items() if k != "started_perf"}
            item["elapsed_ms"] = elapsed_ms
            item["elapsed_s"] = round(elapsed_ms / 1000.0, 2)
            active_calls.append(item)

        return {
            "active_calls": active_calls,
            "last_completed": copy.deepcopy(_LAST_COMPLETED),
            "recent_session_calls": copy.deepcopy(_RECENT_SESSION_CALLS[:RECENT_SESSION_CALLS_MAX]),
            "active_count": len(active_calls),
        }


def clear_runtime_status() -> None:
    """Reset all in-memory runtime status state (intended for unit tests)."""
    global _LAST_COMPLETED
    with _LOCK:
        _ACTIVE_CALLS.clear()
        _LAST_COMPLETED = None
        _RECENT_SESSION_CALLS.clear()

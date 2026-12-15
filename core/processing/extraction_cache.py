# -*- coding: utf-8 -*-
"""
Persistent SQLite WAL cache for deterministic SHA-256 keyed extractions & SOP generations.

Guards against test/repo pollution:
- Skips read/write when total input `file_bytes < 64` (protects dummy unit-test payloads).
- Skips read/write when running under unittest/pytest UNLESS `db_path` or
  `QC_AI_EXTRACTION_CACHE_DB` is explicitly supplied.
- Never caches empty outputs, error sentinels (`LOI:`, `LỖI_HỆ_THỐNG:`), or warnings (`[CẢNH BÁO`).
- `get_extraction_cache_stats()` is strictly read-only and never creates an empty DB file.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import sys
import threading
import time
import unicodedata
from typing import Any

from core.storage import BASE_DIR, resolve_repo_path

logger = logging.getLogger(__name__)

SCAN_SCHEMA_V = "v4.1"
SOP_SCHEMA_V = "v4.1"
DEFAULT_TTL_DAYS = 90
EXTRACTION_CACHE_DB: str = resolve_repo_path("extraction_cache.db", BASE_DIR)

_DB_LOCK = threading.RLock()
_ERROR_PREFIXES = ("LOI:", "LỖI:", "LỖI_HỆ_THỐNG:", "[CẢNH BÁO")


def _resolve_db_path(db_path: str | os.PathLike | None = None) -> str:
    if db_path is not None:
        return os.path.abspath(os.fspath(db_path))
    env_path = os.environ.get("QC_AI_EXTRACTION_CACHE_DB", "").strip()
    if env_path:
        return os.path.abspath(env_path)
    return os.path.abspath(os.fspath(EXTRACTION_CACHE_DB))


def _is_test_runner_without_explicit_db(db_path: str | os.PathLike | None = None) -> bool:
    if db_path is not None:
        return False
    if os.environ.get("QC_AI_EXTRACTION_CACHE_DB", "").strip():
        return False
    return ("unittest" in sys.modules) or bool(os.environ.get("PYTEST_CURRENT_TEST", "").strip())


def should_use_extraction_cache(
    total_input_bytes: int | None = None,
    *,
    db_path: str | os.PathLike | None = None,
) -> bool:
    if _is_test_runner_without_explicit_db(db_path):
        return False
    if total_input_bytes is not None and total_input_bytes < 64:
        return False
    return True


def _norm_str(val: str | None) -> str:
    txt = unicodedata.normalize("NFKC", str(val or "")).strip().lower()
    return " ".join(txt.split())


def _hash_bytes_list(files_bytes_list: list[bytes] | tuple[bytes, ...] | None) -> tuple[str, int]:
    h = hashlib.sha256()
    total_len = 0
    if not files_bytes_list:
        return h.hexdigest(), 0
    item_digests: list[str] = []
    for raw in files_bytes_list:
        if raw is None:
            continue
        b = bytes(raw) if isinstance(raw, (bytes, bytearray, memoryview)) else str(raw).encode("utf-8", errors="ignore")
        total_len += len(b)
        item_digests.append(hashlib.sha256(b).hexdigest())
    for d in sorted(item_digests):
        h.update(d.encode("ascii"))
    return h.hexdigest(), total_len


def make_scan_cache_key(
    files_bytes_list: list[bytes] | tuple[bytes, ...],
    source_label: str = "",
    monograph_name: str = "",
    bilingual: bool = True,
    pdf_mode: str = "raw",
    enable_second_pass_audit: bool = False,
    schema_v: str = SCAN_SCHEMA_V,
) -> str:
    """
    Build deterministic SHA-256 key for TCNL / HSNL document scans.
    Supports both `(files, source_label, monograph_name, bilingual, pdf_mode, ...)`
    and `(files, monograph_name, bilingual, pdf_mode, ...)` calling conventions.
    """
    if isinstance(monograph_name, bool):
        # Caller omitted source_label positionally: (files, monograph_name, bilingual[, pdf_mode[, enable_second_pass_audit]])
        orig_mono = source_label
        orig_bi = monograph_name
        orig_pdf = bilingual if isinstance(bilingual, str) else pdf_mode
        if isinstance(bilingual, str) and isinstance(pdf_mode, bool):
            enable_second_pass_audit = pdf_mode
        source_label = ""
        monograph_name = orig_mono
        bilingual = orig_bi
        pdf_mode = orig_pdf

    files_hash, _ = _hash_bytes_list(files_bytes_list)
    payload = "|".join([
        "scan",
        files_hash,
        _norm_str(source_label),
        _norm_str(monograph_name),
        "1" if bool(bilingual) else "0",
        _norm_str(pdf_mode or "raw"),
        "1" if bool(enable_second_pass_audit) else "0",
        str(schema_v or SCAN_SCHEMA_V),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_sop_cache_key(
    all_source_bytes_list: list[bytes] | tuple[bytes, ...],
    criterion_name: str,
    gioi_han_chot: str,
    bilingual: bool = True,
    schema_v: str = SOP_SCHEMA_V,
) -> str:
    """Build deterministic SHA-256 key for SOP generation / extraction."""
    files_hash, _ = _hash_bytes_list(all_source_bytes_list)
    crit_hash = hashlib.sha256(
        f"{_norm_str(criterion_name)}||{_norm_str(gioi_han_chot)}".encode("utf-8")
    ).hexdigest()
    payload = "|".join([
        "sop",
        files_hash,
        crit_hash,
        "1" if bool(bilingual) else "0",
        str(schema_v or SOP_SCHEMA_V),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _is_cacheable_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (list, dict, tuple, set, str)) and len(value) == 0:
        return False

    def _has_bad_sentinel(obj: Any) -> bool:
        if isinstance(obj, str):
            s = obj.strip()
            if not s:
                return False
            s_up = s.upper()
            return any(s_up.startswith(pref.upper()) for pref in _ERROR_PREFIXES)
        if isinstance(obj, dict):
            return any(_has_bad_sentinel(v) for v in obj.values())
        if isinstance(obj, (list, tuple)):
            return any(_has_bad_sentinel(v) for v in obj)
        return False

    if isinstance(value, str):
        if not value.strip():
            return False
    if _has_bad_sentinel(value):
        return False
    return True


def _connect(db_file: str) -> sqlite3.Connection:
    parent = os.path.dirname(db_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(db_file, timeout=15.0, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS extraction_cache (
            cache_key TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            last_accessed_at REAL NOT NULL
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_extraction_cache_created ON extraction_cache(created_at);"
    )
    return conn


def get_cached_extraction(
    cache_key: str,
    *,
    db_path: str | os.PathLike | None = None,
    ttl_days: int = DEFAULT_TTL_DAYS,
    total_input_bytes: int | None = None,
) -> Any | None:
    """Return cached JSON-decoded value or None if missing/expired/skipped."""
    if not cache_key:
        return None
    if not should_use_extraction_cache(total_input_bytes, db_path=db_path):
        return None

    target = _resolve_db_path(db_path)
    if not os.path.exists(target):
        return None

    now = time.time()
    ttl_seconds = max(0.0, float(ttl_days) * 86400.0)
    cutoff = now - ttl_seconds

    with _DB_LOCK:
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect(target)
            row = conn.execute(
                "SELECT payload_json, created_at FROM extraction_cache WHERE cache_key = ?;",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            payload_json, created_at = row
            if ttl_days >= 0 and float(created_at) < cutoff:
                conn.execute("DELETE FROM extraction_cache WHERE created_at < ?;", (cutoff,))
                conn.commit()
                return None
            conn.execute(
                "UPDATE extraction_cache SET last_accessed_at = ? WHERE cache_key = ?;",
                (now, cache_key),
            )
            conn.commit()
            return json.loads(payload_json)
        except Exception as exc:
            logger.debug("Extraction cache read failed (%s): %s", target, exc)
            return None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def set_cached_extraction(
    cache_key: str,
    value: Any,
    *,
    kind: str = "scan",
    db_path: str | os.PathLike | None = None,
    total_input_bytes: int | None = None,
    ttl_days: int = DEFAULT_TTL_DAYS,
) -> None:
    """Persist value into SQLite WAL cache if valid and cacheable."""
    if not cache_key:
        return
    if not should_use_extraction_cache(total_input_bytes, db_path=db_path):
        return
    if not _is_cacheable_value(value):
        return

    try:
        payload_json = json.dumps(value, ensure_ascii=False)
    except Exception as exc:
        logger.debug("Extraction cache serialization skipped: %s", exc)
        return

    target = _resolve_db_path(db_path)
    now = time.time()
    cutoff = now - max(0.0, float(ttl_days) * 86400.0)

    with _DB_LOCK:
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect(target)
            conn.execute(
                """
                INSERT INTO extraction_cache (cache_key, kind, payload_json, created_at, last_accessed_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    kind = excluded.kind,
                    payload_json = excluded.payload_json,
                    created_at = excluded.created_at,
                    last_accessed_at = excluded.last_accessed_at;
                """,
                (cache_key, str(kind or "scan"), payload_json, now, now),
            )
            if ttl_days >= 0:
                conn.execute("DELETE FROM extraction_cache WHERE created_at < ?;", (cutoff,))
            conn.commit()
        except Exception as exc:
            logger.debug("Extraction cache write failed (%s): %s", target, exc)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def clear_extraction_cache(*, db_path: str | os.PathLike | None = None) -> int:
    """Delete all cached entries if DB exists and return removed row count."""
    target = _resolve_db_path(db_path)
    if not os.path.exists(target):
        return 0

    with _DB_LOCK:
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect(target)
            cur = conn.execute("SELECT COUNT(*) FROM extraction_cache;")
            count = int(cur.fetchone()[0])
            conn.execute("DELETE FROM extraction_cache;")
            conn.commit()
            return count
        except Exception as exc:
            logger.debug("Extraction cache clear failed (%s): %s", target, exc)
            return 0
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def get_extraction_cache_stats(*, db_path: str | os.PathLike | None = None) -> dict[str, Any]:
    """Read-only cache statistics; NEVER creates an empty DB file if missing."""
    target = _resolve_db_path(db_path)
    if not os.path.exists(target):
        return {"entries": 0, "size_bytes": 0, "exists": False, "by_kind": {}}

    size_bytes = 0
    for suffix in ("", "-wal", "-shm"):
        p = target + suffix
        if os.path.exists(p):
            try:
                size_bytes += os.path.getsize(p)
            except OSError:
                pass

    with _DB_LOCK:
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(f"file:{target}?mode=ro", uri=True, timeout=5.0, check_same_thread=False)
            total = int(conn.execute("SELECT COUNT(*) FROM extraction_cache;").fetchone()[0])
            rows = conn.execute("SELECT kind, COUNT(*) FROM extraction_cache GROUP BY kind;").fetchall()
            by_kind = {str(k): int(c) for k, c in rows}
            return {
                "entries": total,
                "size_bytes": size_bytes,
                "exists": True,
                "by_kind": by_kind,
            }
        except Exception as exc:
            logger.debug("Extraction cache stats failed (%s): %s", target, exc)
            return {"entries": 0, "size_bytes": size_bytes, "exists": True, "by_kind": {}}
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

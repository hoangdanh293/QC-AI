"""
Centralized, thread-safe, atomic JSON storage and corruption-recovery helpers.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import threading
import time
from typing import Any

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}


def resolve_repo_path(path: str | os.PathLike, base_dir: str = BASE_DIR) -> str:
    """Resolve a relative path against base_dir, or normalize an absolute path."""
    raw = os.fspath(path)
    if not os.path.isabs(raw):
        return os.path.abspath(os.path.join(base_dir, raw))
    return os.path.abspath(raw)


def get_path_lock(path: str | os.PathLike) -> threading.RLock:
    """Return a process-wide reentrant lock keyed by canonical normalized path."""
    key = os.path.normcase(os.path.abspath(os.fspath(path)))
    with _LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock


def backup_corrupt_file(path: str | os.PathLike) -> str | None:
    """
    Create a deduplicated `.corrupt.<ts>.bak` backup copy of a corrupt file.
    Returns the backup path (existing matching backup or newly created copy), or None if absent.
    """
    target = os.path.abspath(os.fspath(path))
    with get_path_lock(target):
        if not os.path.isfile(target):
            return None

        parent_dir = os.path.dirname(target)
        base_name = os.path.basename(target)
        try:
            with open(target, "rb") as src_f:
                corrupt_bytes = src_f.read()
        except OSError:
            return None

        if parent_dir and os.path.isdir(parent_dir):
            try:
                for existing in sorted(os.listdir(parent_dir)):
                    if existing.startswith(f"{base_name}.corrupt.") and existing.endswith(".bak"):
                        existing_path = os.path.join(parent_dir, existing)
                        try:
                            with open(existing_path, "rb") as ef:
                                if ef.read() == corrupt_bytes:
                                    return existing_path
                        except OSError:
                            pass
            except OSError:
                pass

        bak_path = f"{target}.corrupt.{int(time.time())}.bak"
        if os.path.exists(bak_path):
            bak_path = f"{target}.corrupt.{time.time_ns()}.bak"
        counter = 1
        while os.path.exists(bak_path):
            bak_path = f"{target}.corrupt.{time.time_ns()}_{counter}.bak"
            counter += 1

        try:
            shutil.copy2(target, bak_path)
            return bak_path
        except OSError:
            return None


def atomic_write_json(
    path: str | os.PathLike,
    data: Any,
    *,
    indent: int | None = 4,
    ensure_ascii: bool = False,
    backup: bool = True,
    sort_keys: bool = False,
    default: Any = None,
) -> str:
    """
    Pre-serialize JSON in memory, optionally preserve a `.bak` of any non-empty existing file,
    and write atomically via same-directory temp file + flush + fsync + os.replace.
    """
    target = os.path.abspath(os.fspath(path))
    payload = json.dumps(
        data,
        ensure_ascii=ensure_ascii,
        indent=indent,
        sort_keys=sort_keys,
        default=default,
    )

    with get_path_lock(target):
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)

        if backup and os.path.isfile(target):
            try:
                if os.path.getsize(target) > 0:
                    shutil.copy2(target, f"{target}.bak")
            except OSError:
                pass

        tmp_path = ""
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=parent or ".",
                prefix=f".{os.path.basename(target)}.tmp_",
                suffix=".json",
                delete=False,
            ) as f:
                tmp_path = f.name
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, target)
            return target
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise


def safe_read_json(
    path: str | os.PathLike,
    default_factory: Any = dict,
    *,
    allow_overwrite_on_corrupt: bool = False,
    create_if_missing: bool = False,
    expected_type: type | tuple[type, ...] | None = None,
    indent: int | None = 4,
) -> tuple[Any, dict]:
    """
    Safely read and validate a JSON file under its path lock.
    Returns `(data, meta)` and never overwrites a non-empty corrupt file unless
    `allow_overwrite_on_corrupt=True`.
    """
    target = os.path.abspath(os.fspath(path))

    def _make_default() -> Any:
        raw_default = default_factory() if callable(default_factory) else default_factory
        return copy.deepcopy(raw_default)

    with get_path_lock(target):
        if not os.path.exists(target):
            default_val = _make_default()
            if create_if_missing:
                atomic_write_json(target, default_val, indent=indent, backup=False)
            return default_val, {
                "ok": True,
                "status": "missing",
                "error": None,
                "backup_path": None,
                "path": target,
            }

        try:
            with open(target, "r", encoding="utf-8-sig") as f:
                raw_text = f.read()
            data = json.loads(raw_text)
            if expected_type is not None and not isinstance(data, expected_type):
                raise ValueError(
                    f"Invalid JSON root type in '{target}': expected {expected_type}, got {type(data).__name__}"
                )
            return data, {
                "ok": True,
                "status": "ok",
                "error": None,
                "backup_path": None,
                "path": target,
            }
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            bak_path: str | None = None
            try:
                file_size = os.path.getsize(target) if os.path.isfile(target) else 0
            except OSError:
                file_size = 0

            if file_size > 0:
                bak_path = backup_corrupt_file(target)

            default_val = _make_default()
            if allow_overwrite_on_corrupt:
                atomic_write_json(target, default_val, indent=indent, backup=False)

            return default_val, {
                "ok": False,
                "status": "corrupt",
                "error": str(exc),
                "backup_path": bak_path,
                "path": target,
            }


def read_json_or_default(
    path: str | os.PathLike,
    default_factory: Any = dict,
    **kwargs: Any,
) -> Any:
    """Convenience wrapper returning only `data` from `safe_read_json`."""
    data, _meta = safe_read_json(path, default_factory=default_factory, **kwargs)
    return data

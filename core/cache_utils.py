# -*- coding: utf-8 -*-
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CACHE_DIR = os.path.join(BASE_DIR, "cache_print")

_FORBIDDEN_WIN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def get_safe_cache_path(cache_dir: str, file_name: str) -> str:
    """Resolve a sanitized, traversal-safe path inside ``cache_dir``.

    Strips directory components, replaces Windows forbidden/control characters,
    guards reserved Windows device names, verifies ``os.path.commonpath``
    containment, and appends ``(counter)`` suffixes when an existing target is
    locked by another process.
    """
    if not cache_dir or not str(cache_dir).strip():
        raise ValueError("cache_dir must be a non-empty directory path")

    cache_dir_abs = os.path.abspath(os.fspath(cache_dir))

    raw_str = str(file_name or "").strip()
    if not raw_str:
        raise ValueError("file_name must not be empty")

    # Reject explicit bare traversal names before basename stripping
    if raw_str in {".", ".."}:
        raise ValueError(f"Unsafe cache filename: {file_name!r}")

    # Split on '/' and '\' rather than os.path.basename so drive-like prefixes
    # such as 'a:b*?.docx' keep 'a:' to be sanitized into 'a_' instead of silently dropped.
    basename = raw_str.replace("\\", "/").split("/")[-1].strip()
    if not basename or basename in {".", ".."}:
        raise ValueError(f"Invalid cache filename: {file_name!r}")

    sanitized = _FORBIDDEN_WIN_CHARS_RE.sub("_", basename)
    sanitized = sanitized.rstrip(". ")
    if not sanitized or sanitized in {".", ".."}:
        raise ValueError(f"Invalid cache filename after sanitization: {file_name!r}")

    base, ext = os.path.splitext(sanitized)
    base = base.strip().rstrip(". ")
    ext = ext.rstrip(". ")
    if not base or base in {".", ".."}:
        raise ValueError(f"Empty base filename after sanitization: {file_name!r}")

    if base.upper() in _RESERVED_WIN_NAMES:
        base = f"_{base}"

    safe_name = f"{base}{ext}"
    temp_path = os.path.abspath(os.path.join(cache_dir_abs, safe_name))

    counter = 1
    while True:
        try:
            common = os.path.commonpath([cache_dir_abs, temp_path])
        except ValueError as exc:
            raise ValueError(f"Cache path escapes cache_dir: {temp_path!r}") from exc
        if common != cache_dir_abs or temp_path == cache_dir_abs:
            raise ValueError(f"Cache path escapes cache_dir: {temp_path!r}")

        if not os.path.exists(temp_path):
            return temp_path
        try:
            with open(temp_path, "r+b"):
                pass
            return temp_path
        except (IOError, OSError):
            temp_path = os.path.abspath(
                os.path.join(cache_dir_abs, f"{base} ({counter}){ext}")
            )
            counter += 1


def clean_print_cache(
    max_files: int = 30,
    max_bytes: int = 100 * 1024 * 1024,
    cache_dir: str | None = None,
) -> dict:
    """Evict oldest cache files until both count <= max_files and size <= max_bytes."""
    target_dir = os.path.abspath(os.fspath(cache_dir)) if cache_dir else DEFAULT_CACHE_DIR
    if not os.path.exists(target_dir):
        return {"removed": 0, "remaining_files": 0, "remaining_bytes": 0}

    files: list[tuple[str, float, int]] = []
    try:
        entries = os.listdir(target_dir)
    except OSError:
        return {"removed": 0, "remaining_files": 0, "remaining_bytes": 0}

    for item in entries:
        path = os.path.join(target_dir, item)
        try:
            if os.path.isfile(path):
                st = os.stat(path)
                files.append((path, st.st_mtime, st.st_size))
        except OSError:
            continue

    files.sort(key=lambda x: x[1])
    remaining_files = len(files)
    remaining_bytes = sum(sz for _, _, sz in files)
    removed = 0

    max_files = max(0, int(max_files))
    max_bytes = max(0, int(max_bytes))

    for path, _, sz in files:
        if remaining_files <= max_files and remaining_bytes <= max_bytes:
            break
        try:
            os.remove(path)
            removed += 1
            remaining_files -= 1
            remaining_bytes -= sz
        except (OSError, PermissionError):
            # Locked by Word/PDF viewer or permission denied: skip gracefully
            continue

    return {
        "removed": removed,
        "remaining_files": remaining_files,
        "remaining_bytes": max(0, remaining_bytes),
    }

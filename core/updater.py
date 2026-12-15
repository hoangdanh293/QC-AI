"""
GitHub Auto-Updater & Smart Library Merger for QC AI CPC1HN.
Supports both Private repositories (via GitHub Personal Access Token)
and Public repositories without requiring Git to be installed on client machines.
"""
from __future__ import annotations

import datetime
import email.utils
import hashlib
import io
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable

import requests

from core.storage import BASE_DIR, atomic_write_json, get_path_lock, safe_read_json
from core.version import APP_VERSION

logger = logging.getLogger(__name__)

REPO_OWNER = "hoangdanh293"
REPO_NAME = "QC-AI"
BRANCH = "main"

VERSION_FILE = "app_version.json"
GITHUB_TOKEN_FILE = "github_token.json"
UPDATER_CACHE_FILE = "updater_cache.json"
PENDING_PIP_FLAG_FILE = "pending_pip_install.flag"
DEFAULT_CHECK_CACHE_TTL = 120

# Files that must NEVER overwrite existing local machine files
PROTECTED_EXACT = {
    "api_key.json",
    "api_key.dpapi",
    "drive_token.json",
    "drive_config.json",
    "github_token.json",
    "app_version.json",
    "updater_cache.json",
    "pending_pip_install.flag",
    "model_routing_config.json",
    "token_usage.json",
    "extraction_cache.db",
    "extraction_cache.db-wal",
    "extraction_cache.db-shm",
    "personal_style.json",
    "ui_cache.dat",
    "render_state.dat",
    "streamlit_run.log",
    "restart.txt",
    ".restart_flag",
    "shutdown.txt",
    "desktop.ini",
}
PROTECTED_FILES = PROTECTED_EXACT

# Local secret / OAuth / cache files that must NEVER be seeded from an incoming archive even if missing locally
SECRET_NEVER_COPY_EXACT = {
    "api_key.json",
    "api_key.dpapi",
    "drive_token.json",
    "drive_config.json",
    "github_token.json",
    "updater_cache.json",
    "pending_pip_install.flag",
    "model_routing_config.json",
    "token_usage.json",
    "extraction_cache.db",
    "extraction_cache.db-wal",
    "extraction_cache.db-shm",
}
ARCHIVE_NEVER_SEED = SECRET_NEVER_COPY_EXACT

_SECRET_FILENAME_PREFIXES = (
    "client_secret",
    "service_account",
    "credentials",
    "drive_token",
    "drive_config",
)

# Prefixes/directories that should not be synced or overwritten from GitHub
IGNORED_DIR_PREFIXES = (
    ".git/",
    "__pycache__/",
    "cache_print/",
    "scratch/",
    "Test/",
)

# Runtime files that should never be created from repo if missing locally
RUNTIME_SKIP_IF_MISSING = {
    "ui_cache.dat",
    "render_state.dat",
    "streamlit_run.log",
    "restart.txt",
    ".restart_flag",
    "shutdown.txt",
    "pending_pip_install.flag",
    "extraction_cache.db",
    "extraction_cache.db-wal",
    "extraction_cache.db-shm",
    "desktop.ini",
}

# JSON dict libraries: preserve existing local keys, add new keys from GitHub
SMART_MERGE_DICT_JSON = {
    "criteria_master.json",
    "reagent_library.json",
    "sop_reference_library.json",
    "method_library.json",
    "style_examples_library.json",
}

MODEL_CONFIG_FILE = "model_config.json"

_BG_CHECK_LOCK = threading.Lock()
_BG_CHECK_IN_FLIGHT: set[str] = set()
_BG_CHECK_RESULTS: dict[str, dict[str, Any]] = {}


def _abs_path(base_dir: str, rel_path: str) -> str:
    return os.path.join(base_dir, *rel_path.split("/"))


def _file_sha256(path: str) -> str:
    if not os.path.exists(path):
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_file_raw(src_path: str, dest_path: str) -> None:
    """Copy raw bytes without relying on shutil.copy2 (keeps backup/rollback independent of copy2 mocks)."""
    parent = os.path.dirname(dest_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(src_path, "rb") as src_f, open(dest_path, "wb") as dst_f:
        shutil.copyfileobj(src_f, dst_f)


def _atomic_write_json(path: str, data: object, indent: int = 2) -> None:
    """Atomically write JSON data via core.storage.atomic_write_json (no .bak churn)."""
    atomic_write_json(path, data, indent=indent, backup=False)


# ══════════════════════════════════════════════════════════════════════
#  Updater Cache & GitHub Token Management
# ══════════════════════════════════════════════════════════════════════

def _load_updater_cache(base_dir: str = BASE_DIR) -> dict:
    path = os.path.join(base_dir, UPDATER_CACHE_FILE)
    data, meta = safe_read_json(
        path,
        default_factory=dict,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    if not meta["ok"] or meta["status"] == "missing":
        return {}
    return data


def _save_updater_cache(cache: dict, base_dir: str = BASE_DIR) -> None:
    path = os.path.join(base_dir, UPDATER_CACHE_FILE)
    try:
        _atomic_write_json(path, cache, indent=2)
    except OSError as exc:
        logger.warning("Failed saving updater cache %s: %s", path, exc)


def _invalidate_updater_cache(base_dir: str = BASE_DIR) -> None:
    path = os.path.join(base_dir, UPDATER_CACHE_FILE)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError as exc:
            logger.warning("Failed removing updater cache %s: %s", path, exc)
    abs_base = os.path.abspath(base_dir)
    with _BG_CHECK_LOCK:
        _BG_CHECK_RESULTS.pop(abs_base, None)


def load_github_token(base_dir: str = BASE_DIR) -> str:
    env_tok = os.environ.get("QC_AI_GITHUB_TOKEN", "").strip()
    if env_tok:
        return env_tok
    path = os.path.join(base_dir, GITHUB_TOKEN_FILE)
    data, meta = safe_read_json(
        path,
        default_factory=dict,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    if not meta["ok"] or meta["status"] == "missing":
        return ""
    return str(data.get("token", "")).strip()


def save_github_token(token: str, base_dir: str = BASE_DIR) -> None:
    path = os.path.join(base_dir, GITHUB_TOKEN_FILE)
    cleaned = token.strip()
    if not cleaned:
        clear_github_token(base_dir=base_dir)
        return
    _atomic_write_json(path, {"token": cleaned}, indent=2)
    _invalidate_updater_cache(base_dir=base_dir)


def clear_github_token(base_dir: str = BASE_DIR) -> None:
    path = os.path.join(base_dir, GITHUB_TOKEN_FILE)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError as exc:
            logger.warning("Failed removing GitHub token %s: %s", path, exc)
    _invalidate_updater_cache(base_dir=base_dir)


def _build_headers(token: str = "", etag: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "QC-AI-CPC1HN-Updater",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if etag:
        headers["If-None-Match"] = etag
    return headers


# ══════════════════════════════════════════════════════════════════════
#  Local Version Tracking
# ══════════════════════════════════════════════════════════════════════

def _no_window_flags() -> int:
    """Return CREATE_NO_WINDOW on Windows so pythonw never flashes a console."""
    if os.name == "nt":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _read_git_head_info(base_dir: str) -> tuple[str, float]:
    """Read current git commit SHA and latest ref mtime directly from .git files without spawning git.exe."""
    git_dir = os.path.join(base_dir, ".git")
    head_path = os.path.join(git_dir, "HEAD")
    if not os.path.isfile(head_path):
        return "", 0.0
    try:
        mtimes = [os.path.getmtime(head_path)]
        with open(head_path, "r", encoding="utf-8") as f:
            head = f.read().strip()
        if head.startswith("ref: "):
            ref = head[5:].strip()
            ref_path = os.path.join(git_dir, *ref.split("/"))
            packed_path = os.path.join(git_dir, "packed-refs")
            if os.path.isfile(ref_path):
                mtimes.append(os.path.getmtime(ref_path))
                if os.path.isfile(packed_path):
                    mtimes.append(os.path.getmtime(packed_path))
                with open(ref_path, "r", encoding="utf-8") as rf:
                    return rf.read().strip(), max(mtimes)
            if os.path.isfile(packed_path):
                mtimes.append(os.path.getmtime(packed_path))
                with open(packed_path, "r", encoding="utf-8") as pf:
                    for line in pf:
                        if not line.startswith("#") and not line.startswith("^"):
                            parts = line.strip().split(" ", 1)
                            if len(parts) == 2 and parts[1] == ref:
                                return parts[0], max(mtimes)
            return "", max(mtimes)
        return head, max(mtimes)
    except (OSError, UnicodeDecodeError) as exc:
        logger.debug("Unable to read git HEAD info under %s: %s", base_dir, exc)
        return "", 0.0


def _read_git_head_sha(base_dir: str) -> str:
    """Read current git commit SHA directly from .git files without spawning git.exe."""
    sha, _ = _read_git_head_info(base_dir)
    return sha


def get_local_version(base_dir: str = BASE_DIR) -> dict:
    path = os.path.join(base_dir, VERSION_FILE)
    app_ver: dict | None = None
    app_ver_mtime = 0.0
    with get_path_lock(path):
        if os.path.isfile(path):
            try:
                app_ver_mtime = os.path.getmtime(path)
            except OSError as exc:
                logger.debug("Failed stat on %s: %s", path, exc)
                app_ver_mtime = 0.0
            data, meta = safe_read_json(
                path,
                default_factory=dict,
                create_if_missing=False,
                expected_type=dict,
                allow_overwrite_on_corrupt=False,
            )
            if meta["ok"] and meta["status"] == "ok":
                app_ver = data

    app_ver_sha = str((app_ver or {}).get("commit_sha", "")).strip()

    # Read directly from .git files (zero subprocesses, no console flash)
    git_sha, git_mtime = _read_git_head_info(base_dir)
    if git_sha and (not app_ver_sha or (git_mtime > app_ver_mtime and git_sha != app_ver_sha)):
        return {
            "app_version": APP_VERSION,
            "commit_sha": git_sha,
            "commit_message": "Đang chạy từ mã nguồn Git",
            "commit_date": "",
            "updated_at": "",
        }

    if isinstance(app_ver, dict):
        result = dict(app_ver)
        result.setdefault("app_version", APP_VERSION)
        return result

    if git_sha:
        return {
            "app_version": APP_VERSION,
            "commit_sha": git_sha,
            "commit_message": "Đang chạy từ mã nguồn Git",
            "commit_date": "",
            "updated_at": "",
        }

    return {
        "app_version": APP_VERSION,
        "commit_sha": "",
        "commit_message": "Chưa đồng bộ phiên bản từ GitHub",
        "commit_date": "",
        "updated_at": "",
    }


def _save_local_version(info: dict, base_dir: str = BASE_DIR) -> None:
    path = os.path.join(base_dir, VERSION_FILE)
    _atomic_write_json(path, info, indent=2)


# ══════════════════════════════════════════════════════════════════════
#  Smart Merge Helpers
# ══════════════════════════════════════════════════════════════════════

def smart_merge_dict_json(local_path: str, incoming_path: str) -> tuple[bool, int]:
    """
    Merge incoming JSON dict into local JSON dict.
    Existing local keys are preserved untouched; only missing keys are added.
    Returns (changed, added_count).
    """
    incoming, inc_meta = safe_read_json(
        incoming_path,
        default_factory=dict,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    if not inc_meta["ok"] or inc_meta["status"] == "missing":
        return False, 0

    with get_path_lock(local_path):
        local, local_meta = safe_read_json(
            local_path,
            default_factory=dict,
            create_if_missing=False,
            expected_type=dict,
            allow_overwrite_on_corrupt=False,
        )
        if local_meta["status"] == "missing":
            _atomic_write_json(local_path, incoming, indent=4)
            return True, len(incoming)

        if not local_meta["ok"]:
            return False, 0

        added = 0
        for k, v in incoming.items():
            if k not in local:
                local[k] = v
                added += 1

        if added > 0:
            _atomic_write_json(local_path, local, indent=4)
            return True, added
        return False, 0


def smart_merge_model_config(local_path: str, incoming_path: str) -> tuple[bool, int]:
    """
    Merge provider model lists: preserve all local models and append new ones from GitHub.
    Returns (changed, added_count).
    """
    incoming, inc_meta = safe_read_json(
        incoming_path,
        default_factory=dict,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    if not inc_meta["ok"] or inc_meta["status"] == "missing":
        return False, 0

    with get_path_lock(local_path):
        local, local_meta = safe_read_json(
            local_path,
            default_factory=dict,
            create_if_missing=False,
            expected_type=dict,
            allow_overwrite_on_corrupt=False,
        )
        if local_meta["status"] == "missing":
            _atomic_write_json(local_path, incoming, indent=4)
            return True, sum(len(v) for v in incoming.values() if isinstance(v, list))

        if not local_meta["ok"]:
            return False, 0

        added = 0
        for provider, models in incoming.items():
            if not isinstance(models, list):
                continue
            if provider not in local or not isinstance(local[provider], list):
                local[provider] = list(models)
                added += len(models)
            else:
                existing_set = set(local[provider])
                for m in models:
                    if m not in existing_set:
                        local[provider].append(m)
                        existing_set.add(m)
                        added += 1

        if added > 0:
            _atomic_write_json(local_path, local, indent=4)
            return True, added
        return False, 0


# ══════════════════════════════════════════════════════════════════════
#  Check & Apply Update from GitHub
# ══════════════════════════════════════════════════════════════════════

_SHA40_RE = re.compile(r"([0-9a-fA-F]{40})")


def _get_resp_headers(resp) -> dict[str, str]:
    raw = getattr(resp, "headers", None) or {}
    if not hasattr(raw, "items"):
        return {}
    return {str(k).lower(): str(v) for k, v in raw.items()}


def _get_resp_text(resp) -> str:
    txt = getattr(resp, "text", "")
    if txt is None:
        return ""
    return txt if isinstance(txt, str) else str(txt)


def _is_rate_limited_response(status_code: int, headers: dict[str, str], text: str) -> bool:
    if status_code == 429:
        return True
    if status_code == 403:
        if headers.get("x-ratelimit-remaining", "").strip() == "0":
            return True
        if "retry-after" in headers and str(headers.get("retry-after", "")).strip():
            return True
        low = text.lower()
        if "rate limit" in low or "abuse detection" in low:
            return True
    return False


def _extract_retry_after_seconds(headers: dict[str, str], now: float | None = None) -> int:
    cur_now = time.time() if now is None else now
    retry_raw = headers.get("retry-after", "").strip()
    if retry_raw:
        try:
            return max(1, int(float(retry_raw)))
        except ValueError:
            try:
                dt = email.utils.parsedate_to_datetime(retry_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                return max(1, int(dt.timestamp() - cur_now))
            except (TypeError, ValueError, OverflowError) as exc:
                logger.debug("Unable to parse Retry-After header %r: %s", retry_raw, exc)

    reset_raw = headers.get("x-ratelimit-reset", "").strip()
    if reset_raw:
        try:
            reset_ts = float(reset_raw)
            return max(1, int(reset_ts - cur_now))
        except ValueError as exc:
            logger.debug("Unable to parse X-RateLimit-Reset header %r: %s", reset_raw, exc)
    return 60


def _format_wait_duration(seconds: int) -> str:
    secs = max(1, int(seconds))
    if secs < 60:
        return f"{secs} giây"
    mins, rem = divmod(secs, 60)
    if rem == 0:
        return f"{mins} phút"
    return f"{mins} phút {rem} giây"


def _format_rate_limit_error(wait_s: int, status_code: int = 429, has_token: bool = False) -> str:
    wait_txt = _format_wait_duration(wait_s)
    if has_token:
        return (
            f"GitHub API đang giới hạn lượt truy cập (HTTP {status_code}). "
            f"Vui lòng thử lại sau {wait_txt} hoặc kiểm tra Khóa truy cập GitHub (PAT) / Personal Access Token đang cấu hình."
        )
    return (
        f"GitHub API đang giới hạn lượt truy cập theo IP (HTTP {status_code}). "
        f"Vui lòng thử lại sau {wait_txt} hoặc nhập GitHub Personal Access Token "
        f"(tăng hạn mức từ 60 lên 5.000 lượt/giờ) trong mục 'Khóa truy cập GitHub (PAT)'."
    )


def _make_check_result(
    *,
    ok: bool,
    has_update: bool = False,
    local_sha: str = "",
    remote_sha: str = "",
    remote_short_sha: str = "",
    commit_message: str = "",
    commit_date: str = "",
    author: str = "",
    needs_token: bool = False,
    error: str | None = None,
    source: str = "",
    cached: bool = False,
    rate_limited: bool = False,
    retry_after_seconds: int = 0,
) -> dict:
    return {
        "ok": ok,
        "has_update": has_update,
        "local_sha": local_sha,
        "remote_sha": remote_sha,
        "remote_short_sha": remote_short_sha,
        "commit_message": commit_message,
        "commit_date": commit_date,
        "author": author,
        "needs_token": needs_token,
        "error": error,
        "source": source,
        "cached": cached,
        "rate_limited": rate_limited,
        "retry_after_seconds": retry_after_seconds,
    }


def _xml_local_tag(elem: ET.Element) -> str:
    tag = elem.tag
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _fetch_from_github_atom(timeout: int = 8) -> dict | None:
    """Fallback without api.github.com quota: fetch latest commit from public Atom feed."""
    atom_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}.atom"
    headers = {
        "User-Agent": "QC-AI-CPC1HN-Updater",
        "Accept": "application/atom+xml, application/xml, text/xml",
    }
    try:
        resp = requests.get(atom_url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        logger.debug("GitHub Atom feed request failed: %s", exc)
        return None

    if getattr(resp, "status_code", 0) != 200:
        return None

    xml_text = _get_resp_text(resp)
    if not xml_text.strip():
        return None

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.debug("GitHub Atom feed XML parse failed: %s", exc)
        return None

    first_entry = None
    for child in root:
        if _xml_local_tag(child) == "entry":
            first_entry = child
            break
    if first_entry is None:
        return None

    remote_sha = ""
    commit_message = ""
    commit_date = ""
    author = ""

    for elem in first_entry:
        tag = _xml_local_tag(elem)
        if tag == "id" and not remote_sha:
            m = _SHA40_RE.search(elem.text or "")
            if m:
                remote_sha = m.group(1)
        elif tag == "link" and not remote_sha:
            href = elem.attrib.get("href", "")
            m = _SHA40_RE.search(href)
            if m:
                remote_sha = m.group(1)
        elif tag == "title":
            lines = [ln.strip() for ln in (elem.text or "").splitlines() if ln.strip()]
            commit_message = lines[0] if lines else ""
        elif tag == "updated":
            commit_date = (elem.text or "").strip()
        elif tag == "author":
            for sub in elem:
                if _xml_local_tag(sub) == "name":
                    author = (sub.text or "").strip()
                    break

    if not remote_sha:
        return None

    return {
        "remote_sha": remote_sha,
        "remote_short_sha": remote_sha[:7],
        "commit_message": commit_message,
        "commit_date": commit_date,
        "author": author,
    }


def _fetch_from_git_ls_remote(timeout: int = 8) -> dict | None:
    """Secondary fallback without api.github.com: query remote branch head via git ls-remote."""
    repo_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}.git"
    ref_name = f"refs/heads/{BRANCH}"
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        proc = subprocess.run(
            ["git", "ls-remote", repo_url, ref_name],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            creationflags=_no_window_flags(),
            env=env,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("git ls-remote fallback failed: %s", exc)
        return None

    if getattr(proc, "returncode", 1) != 0:
        return None

    stdout = getattr(proc, "stdout", "") or ""
    for line in stdout.splitlines():
        m = re.match(r"^\s*([0-9a-fA-F]{40})\s+", line)
        if m:
            sha = m.group(1)
            return {
                "remote_sha": sha,
                "remote_short_sha": sha[:7],
                "commit_message": "",
                "commit_date": "",
                "author": "",
            }
    return None


def _try_non_api_fallbacks(timeout: int = 8) -> tuple[dict | None, str]:
    atom_data = _fetch_from_github_atom(timeout=timeout)
    if atom_data:
        return atom_data, "github_atom"
    git_data = _fetch_from_git_ls_remote(timeout=timeout)
    if git_data:
        return git_data, "git_ls_remote"
    return None, ""


def check_for_updates(
    base_dir: str = BASE_DIR,
    timeout: int = 8,
    force: bool = False,
    cache_ttl: int = DEFAULT_CHECK_CACHE_TTL,
) -> dict:
    """Check latest commit on GitHub main branch against local version."""
    local_info = get_local_version(base_dir=base_dir)
    local_sha = local_info.get("commit_sha", "")
    token = load_github_token(base_dir=base_dir)
    cache = _load_updater_cache(base_dir=base_dir)
    now = time.time()

    # 1. Short-term local cache hit (recomputes has_update against fresh local_sha)
    if not force and cache_ttl > 0 and cache.get("remote_sha"):
        try:
            last_checked = float(cache.get("last_checked_at") or 0.0)
        except (TypeError, ValueError):
            last_checked = 0.0
        if last_checked > 0 and (now - last_checked) < cache_ttl:
            r_sha = str(cache.get("remote_sha", "")).strip()
            return _make_check_result(
                ok=True,
                has_update=bool(r_sha and r_sha != local_sha),
                local_sha=local_sha,
                remote_sha=r_sha,
                remote_short_sha=str(cache.get("remote_short_sha") or r_sha[:7]),
                commit_message=str(cache.get("commit_message", "")),
                commit_date=str(cache.get("commit_date", "")),
                author=str(cache.get("author", "")),
                source="cache",
                cached=True,
            )

    # 2. Rate-limit cooldown active -> skip api.github.com and use non-API fallbacks
    try:
        rate_limited_until = float(cache.get("rate_limited_until") or 0.0)
    except (TypeError, ValueError):
        rate_limited_until = 0.0

    if not force and rate_limited_until > now:
        wait_remaining = max(1, int(rate_limited_until - now))
        fb_data, fb_source = _try_non_api_fallbacks(timeout=timeout)
        if fb_data:
            r_sha = fb_data["remote_sha"]
            updated_cache = dict(cache)
            updated_cache.update(
                {
                    "last_checked_at": time.time(),
                    "remote_sha": r_sha,
                    "remote_short_sha": fb_data["remote_short_sha"],
                    "commit_message": fb_data["commit_message"],
                    "commit_date": fb_data["commit_date"],
                    "author": fb_data["author"],
                    "source": fb_source,
                    "rate_limited_until": rate_limited_until,
                }
            )
            _save_updater_cache(updated_cache, base_dir=base_dir)
            return _make_check_result(
                ok=True,
                has_update=bool(r_sha and r_sha != local_sha),
                local_sha=local_sha,
                remote_sha=r_sha,
                remote_short_sha=fb_data["remote_short_sha"],
                commit_message=fb_data["commit_message"],
                commit_date=fb_data["commit_date"],
                author=fb_data["author"],
                source=fb_source,
            )
        return _make_check_result(
            ok=False,
            local_sha=local_sha,
            needs_token=True,
            error=_format_rate_limit_error(wait_remaining, status_code=429, has_token=bool(token)),
            rate_limited=True,
            retry_after_seconds=wait_remaining,
        )

    # 3. Call GitHub REST API with conditional ETag if available
    etag = str(cache.get("etag", "")).strip() if cache.get("remote_sha") else ""
    url = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}"
    try:
        resp = requests.get(url, headers=_build_headers(token, etag=etag), timeout=timeout)
    except requests.RequestException as exc:
        return _make_check_result(
            ok=False,
            local_sha=local_sha,
            error=f"Không thể kết nối GitHub: {exc}",
        )

    status_code = getattr(resp, "status_code", 0)
    headers = _get_resp_headers(resp)
    body_text = _get_resp_text(resp)

    if status_code == 304 and cache.get("remote_sha"):
        r_sha = str(cache.get("remote_sha", "")).strip()
        updated_cache = dict(cache)
        updated_cache["last_checked_at"] = time.time()
        updated_cache["rate_limited_until"] = 0.0
        _save_updater_cache(updated_cache, base_dir=base_dir)
        return _make_check_result(
            ok=True,
            has_update=bool(r_sha and r_sha != local_sha),
            local_sha=local_sha,
            remote_sha=r_sha,
            remote_short_sha=str(cache.get("remote_short_sha") or r_sha[:7]),
            commit_message=str(cache.get("commit_message", "")),
            commit_date=str(cache.get("commit_date", "")),
            author=str(cache.get("author", "")),
            source="github_api_304",
        )

    if _is_rate_limited_response(status_code, headers, body_text):
        wait_s = _extract_retry_after_seconds(headers, now=now)
        cooldown_until = time.time() + max(wait_s, 60)
        fb_data, fb_source = _try_non_api_fallbacks(timeout=timeout)
        if fb_data:
            r_sha = fb_data["remote_sha"]
            updated_cache = dict(cache)
            updated_cache.update(
                {
                    "last_checked_at": time.time(),
                    "remote_sha": r_sha,
                    "remote_short_sha": fb_data["remote_short_sha"],
                    "commit_message": fb_data["commit_message"],
                    "commit_date": fb_data["commit_date"],
                    "author": fb_data["author"],
                    "source": fb_source,
                    "rate_limited_until": cooldown_until,
                }
            )
            _save_updater_cache(updated_cache, base_dir=base_dir)
            return _make_check_result(
                ok=True,
                has_update=bool(r_sha and r_sha != local_sha),
                local_sha=local_sha,
                remote_sha=r_sha,
                remote_short_sha=fb_data["remote_short_sha"],
                commit_message=fb_data["commit_message"],
                commit_date=fb_data["commit_date"],
                author=fb_data["author"],
                source=fb_source,
            )

        updated_cache = dict(cache)
        updated_cache["rate_limited_until"] = cooldown_until
        _save_updater_cache(updated_cache, base_dir=base_dir)
        return _make_check_result(
            ok=False,
            local_sha=local_sha,
            needs_token=True,
            error=_format_rate_limit_error(wait_s, status_code=status_code, has_token=bool(token)),
            rate_limited=True,
            retry_after_seconds=wait_s,
        )

    if status_code in (401, 403, 404):
        if not token:
            msg = (
                "Không truy cập được repository (Repo đang ở chế độ Private). "
                "Vui lòng nhập GitHub Personal Access Token hoặc chuyển Repo sang Public."
            )
        else:
            msg = f"GitHub Token không hợp lệ hoặc không có quyền đọc repo (HTTP {status_code})."
        return _make_check_result(
            ok=False,
            local_sha=local_sha,
            needs_token=True,
            error=msg,
        )

    if status_code != 200:
        return _make_check_result(
            ok=False,
            local_sha=local_sha,
            error=f"GitHub API trả về lỗi HTTP {status_code}.",
        )

    try:
        data = resp.json()
    except (ValueError, TypeError) as exc:
        return _make_check_result(
            ok=False,
            local_sha=local_sha,
            error=f"Phản hồi GitHub API không hợp lệ: {exc}",
        )

    remote_sha = data.get("sha", "")
    commit_obj = data.get("commit", {})
    msg_lines = (commit_obj.get("message") or "").splitlines()
    commit_msg = msg_lines[0] if msg_lines else ""
    commit_date = (commit_obj.get("committer") or {}).get("date", "")
    author = (commit_obj.get("author") or {}).get("name", "")

    new_cache = {
        "etag": headers.get("etag", ""),
        "last_checked_at": time.time(),
        "remote_sha": remote_sha,
        "remote_short_sha": remote_sha[:7],
        "commit_message": commit_msg,
        "commit_date": commit_date,
        "author": author,
        "source": "github_api",
        "rate_limited_until": 0.0,
    }
    _save_updater_cache(new_cache, base_dir=base_dir)

    has_update = bool(remote_sha and remote_sha != local_sha)
    return _make_check_result(
        ok=True,
        has_update=has_update,
        local_sha=local_sha,
        remote_sha=remote_sha,
        remote_short_sha=remote_sha[:7],
        commit_message=commit_msg,
        commit_date=commit_date,
        author=author,
        source="github_api",
    )


def _matches_secret_filename(base_name: str) -> bool:
    lower = base_name.lower()
    if lower.endswith(".dpapi"):
        return True
    if not lower.endswith(".json"):
        return False
    return any(lower.startswith(prefix) for prefix in _SECRET_FILENAME_PREFIXES)


def _is_protected_file(rel_norm: str) -> bool:
    if rel_norm in PROTECTED_EXACT or rel_norm.lower().endswith(".dpapi"):
        return True
    if rel_norm.startswith("drive/"):
        return True
    return _matches_secret_filename(os.path.basename(rel_norm))


def _is_never_copy_secret(rel_norm: str) -> bool:
    if rel_norm in SECRET_NEVER_COPY_EXACT or rel_norm.lower().endswith(".dpapi"):
        return True
    if rel_norm.startswith("drive/"):
        return True
    return _matches_secret_filename(os.path.basename(rel_norm))


def _is_ignored_path(rel_norm: str) -> bool:
    if any(rel_norm.startswith(prefix) for prefix in IGNORED_DIR_PREFIXES):
        return True
    if "/__pycache__/" in f"/{rel_norm}" or rel_norm.endswith(".pyc"):
        return True
    return False


def _is_safe_archive_member(raw_name: str, tmp_abs: str) -> bool:
    if not raw_name:
        return False
    norm = raw_name.replace("\\", "/")
    if norm.startswith("/"):
        return False
    parts = [p for p in norm.split("/") if p]
    if not parts:
        return False
    if ":" in parts[0]:
        return False
    if any(p == ".." for p in parts):
        return False
    target_abs = os.path.abspath(os.path.join(tmp_abs, *parts))
    try:
        return os.path.commonpath([tmp_abs, target_abs]) == tmp_abs
    except ValueError:
        return False


def _rollback_staged_changes(
    backed_up_files: dict[str, str],
    created_files: list[str],
) -> None:
    """Restore pre-update files from staging backup and delete newly created files."""
    for dest_abs, bak_path in backed_up_files.items():
        try:
            _copy_file_raw(bak_path, dest_abs)
        except OSError as exc:
            logger.error("Rollback failed restoring %s from %s: %s", dest_abs, bak_path, exc)

    for created_abs in reversed(created_files):
        try:
            if os.path.isfile(created_abs):
                os.remove(created_abs)
        except OSError as exc:
            logger.error("Rollback failed removing newly created file %s: %s", created_abs, exc)


def apply_update_from_archive_bytes(
    zip_bytes: bytes,
    remote_info: dict,
    base_dir: str = BASE_DIR,
    install_deps: bool = True,
    progress_cb: Callable[[str], None] | None = None,
) -> dict:
    """
    Extract a GitHub repository zip archive and apply updates safely:
    - Validate archive paths against zip-slip traversal
    - Snapshot existing target files into a staging backup directory and roll back atomically on write OSError/PermissionError
    - Preserve protected local configs/keys and never seed missing secrets
    - Smart-merge JSON dictionary libraries and model_config.json
    - Record managed_files manifest in app_version.json
    - Re-install requirements.txt if changed, writing pending_pip_install.flag under base_dir if pip fails
    """
    def _log(msg: str):
        if progress_cb:
            progress_cb(msg)

    req_path = os.path.join(base_dir, "requirements.txt")
    old_req_hash = _file_sha256(req_path)
    pending_flag_path = os.path.join(base_dir, PENDING_PIP_FLAG_FILE)

    prev_version_data, prev_ver_meta = safe_read_json(
        os.path.join(base_dir, VERSION_FILE),
        default_factory=dict,
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
    )
    prev_managed_files: list[str] = []
    if prev_ver_meta["ok"] and isinstance(prev_version_data.get("managed_files"), list):
        prev_managed_files = [
            str(p).replace("\\", "/") for p in prev_version_data["managed_files"] if isinstance(p, str)
        ]

    updated_files = 0
    merged_files = 0
    merged_new_keys = 0
    skipped_protected = 0
    deps_installed = False
    deps_warning = ""

    tmp_dir = tempfile.mkdtemp(prefix="qc_ai_upd_")
    backup_dir = tempfile.mkdtemp(prefix="qc_ai_upd_bak_")
    try:
        _log("Đang giải nén gói cập nhật...")
        tmp_abs = os.path.abspath(tmp_dir)
        base_abs = os.path.abspath(base_dir)
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                for member in zf.infolist():
                    if not _is_safe_archive_member(member.filename or "", tmp_abs):
                        return {
                            "ok": False,
                            "message": f"Gói cập nhật chứa đường dẫn không hợp lệ (zip-slip): {member.filename}",
                            "updated_files": 0,
                            "merged_files": 0,
                            "merged_new_keys": 0,
                            "skipped_protected": 0,
                            "deps_installed": False,
                            "deps_warning": "",
                            "remote_sha": remote_info.get("remote_sha", ""),
                        }
                zf.extractall(tmp_dir)
        except zipfile.BadZipFile:
            return {
                "ok": False,
                "message": "Gói cập nhật không phải tệp ZIP hợp lệ.",
                "updated_files": 0,
                "merged_files": 0,
                "merged_new_keys": 0,
                "skipped_protected": 0,
                "deps_installed": False,
                "deps_warning": "",
                "remote_sha": remote_info.get("remote_sha", ""),
            }

        entries = [os.path.join(tmp_dir, d) for d in os.listdir(tmp_dir)]
        roots = [d for d in entries if os.path.isdir(d)]
        src_root = roots[0] if len(roots) == 1 else tmp_dir

        # Pre-flight path containment validation and plan collection
        planned_ops: list[tuple[str, str, str, str]] = []  # (kind, src_file, dest_file, rel_norm)
        managed_files_set: set[str] = set()
        for root, _, files in os.walk(src_root):
            for fname in files:
                src_file = os.path.join(root, fname)
                rel_path = os.path.relpath(src_file, src_root)
                rel_norm = rel_path.replace("\\", "/")

                if _is_ignored_path(rel_norm):
                    continue

                dest_file = _abs_path(base_dir, rel_norm)
                dest_abs = os.path.abspath(dest_file)
                try:
                    if os.path.commonpath([base_abs, dest_abs]) != base_abs:
                        return {
                            "ok": False,
                            "message": f"Đường dẫn đích nằm ngoài thư mục ứng dụng: {rel_norm}",
                            "updated_files": 0,
                            "merged_files": 0,
                            "merged_new_keys": 0,
                            "skipped_protected": 0,
                            "deps_installed": False,
                            "deps_warning": "",
                            "remote_sha": remote_info.get("remote_sha", ""),
                        }
                except ValueError:
                    return {
                        "ok": False,
                        "message": f"Đường dẫn đích không hợp lệ: {rel_norm}",
                        "updated_files": 0,
                        "merged_files": 0,
                        "merged_new_keys": 0,
                        "skipped_protected": 0,
                        "deps_installed": False,
                        "deps_warning": "",
                        "remote_sha": remote_info.get("remote_sha", ""),
                    }

                if _is_protected_file(rel_norm):
                    if (
                        os.path.exists(dest_file)
                        or rel_norm in RUNTIME_SKIP_IF_MISSING
                        or _is_never_copy_secret(rel_norm)
                    ):
                        skipped_protected += 1
                    else:
                        planned_ops.append(("copy", src_file, dest_abs, rel_norm))
                    continue

                if rel_norm in SMART_MERGE_DICT_JSON:
                    planned_ops.append(("merge_dict", src_file, dest_abs, rel_norm))
                    continue

                if rel_norm == MODEL_CONFIG_FILE:
                    planned_ops.append(("merge_model", src_file, dest_abs, rel_norm))
                    continue

                managed_files_set.add(rel_norm)
                planned_ops.append(("copy", src_file, dest_abs, rel_norm))

        # Stale managed files from previous manifest that are no longer in archive
        stale_managed_targets: list[tuple[str, str]] = []
        for old_rel in prev_managed_files:
            if (
                old_rel not in managed_files_set
                and not _is_ignored_path(old_rel)
                and not _is_protected_file(old_rel)
                and not _is_never_copy_secret(old_rel)
                and old_rel not in SMART_MERGE_DICT_JSON
                and old_rel != MODEL_CONFIG_FILE
            ):
                old_dest_abs = os.path.abspath(_abs_path(base_dir, old_rel))
                try:
                    if os.path.commonpath([base_abs, old_dest_abs]) == base_abs and os.path.isfile(old_dest_abs):
                        stale_managed_targets.append((old_dest_abs, old_rel))
                except ValueError as exc:
                    logger.debug("Skipping invalid stale manifest path %r: %s", old_rel, exc)

        # Stage backups of all existing targets before mutating base_dir
        backed_up_files: dict[str, str] = {}
        created_files: list[str] = []
        pre_existing_targets: set[str] = set()

        for _kind, _src_file, dest_abs, rel_norm in planned_ops:
            if os.path.isfile(dest_abs):
                pre_existing_targets.add(dest_abs)
                if dest_abs not in backed_up_files:
                    bak_path = os.path.join(backup_dir, *rel_norm.split("/"))
                    _copy_file_raw(dest_abs, bak_path)
                    backed_up_files[dest_abs] = bak_path

        for old_dest_abs, old_rel in stale_managed_targets:
            if old_dest_abs not in backed_up_files and os.path.isfile(old_dest_abs):
                bak_path = os.path.join(backup_dir, *old_rel.split("/"))
                _copy_file_raw(old_dest_abs, bak_path)
                backed_up_files[old_dest_abs] = bak_path

        _log("Đang cập nhật mã nguồn và hợp nhất thư viện...")
        try:
            for kind, src_file, dest_abs, _rel_norm in planned_ops:
                if kind == "merge_dict":
                    existed_before = dest_abs in pre_existing_targets
                    changed, added = smart_merge_dict_json(dest_abs, src_file)
                    if changed:
                        if not existed_before:
                            created_files.append(dest_abs)
                        merged_files += 1
                        merged_new_keys += added
                elif kind == "merge_model":
                    existed_before = dest_abs in pre_existing_targets
                    changed, added = smart_merge_model_config(dest_abs, src_file)
                    if changed:
                        if not existed_before:
                            created_files.append(dest_abs)
                        merged_files += 1
                        merged_new_keys += added
                else:
                    existed_before = dest_abs in pre_existing_targets
                    os.makedirs(os.path.dirname(dest_abs), exist_ok=True)
                    shutil.copy2(src_file, dest_abs)
                    if not existed_before:
                        created_files.append(dest_abs)
                    updated_files += 1

            for old_dest_abs, _old_rel in stale_managed_targets:
                if os.path.isfile(old_dest_abs):
                    os.remove(old_dest_abs)
        except (PermissionError, OSError) as exc:
            logger.error("Update write failed (%s); rolling back staged backup.", exc)
            _rollback_staged_changes(backed_up_files, created_files)
            return {
                "ok": False,
                "rolled_back": True,
                "message": f"Cập nhật thất bại do lỗi ghi tệp ({exc}). Đã khôi phục nguyên trạng hệ thống.",
                "updated_files": 0,
                "merged_files": 0,
                "merged_new_keys": 0,
                "skipped_protected": skipped_protected,
                "deps_installed": False,
                "deps_warning": "",
                "remote_sha": remote_info.get("remote_sha", ""),
            }

        new_req_hash = _file_sha256(req_path)
        if install_deps and os.path.exists(req_path) and new_req_hash != old_req_hash:
            _log("Phát hiện thư viện mới, đang cài đặt packages...")
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", req_path],
                check=False,
                capture_output=True,
                text=True,
                creationflags=_no_window_flags(),
            )
            deps_installed = proc.returncode == 0
            if proc.returncode == 0:
                if os.path.exists(pending_flag_path):
                    try:
                        os.remove(pending_flag_path)
                    except OSError as rm_exc:
                        logger.warning("Failed removing %s: %s", pending_flag_path, rm_exc)
            else:
                err_tail = (getattr(proc, "stderr", "") or "").strip().splitlines()
                detail = f" ({err_tail[-1]})" if err_tail else ""
                try:
                    _atomic_write_json(
                        pending_flag_path,
                        {
                            "req_hash": new_req_hash,
                            "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
                            "returncode": proc.returncode,
                            "detail": err_tail[-1] if err_tail else "",
                        },
                        indent=2,
                    )
                except OSError as flag_exc:
                    logger.warning("Failed writing %s: %s", pending_flag_path, flag_exc)
                logger.warning("pip install failed with code %s%s; flagged pending_pip_install.flag", proc.returncode, detail)
                deps_warning = (
                    f"Cài đặt thư viện từ requirements.txt gặp lỗi (mã {proc.returncode}){detail}. "
                    "Đã tạo cờ pending_pip_install.flag để tự động cài đặt lại trước khi khởi động lại ứng dụng."
                )

        version_payload = {
            "app_version": APP_VERSION,
            "commit_sha": remote_info.get("remote_sha", ""),
            "commit_message": remote_info.get("commit_message", ""),
            "commit_date": remote_info.get("commit_date", ""),
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "req_hash": new_req_hash,
            "managed_files": sorted(managed_files_set),
        }
        _save_local_version(version_payload, base_dir=base_dir)
        with _BG_CHECK_LOCK:
            _BG_CHECK_RESULTS.pop(os.path.abspath(base_dir), None)

        return {
            "ok": True,
            "message": "Cập nhật thành công!",
            "updated_files": updated_files,
            "merged_files": merged_files,
            "merged_new_keys": merged_new_keys,
            "skipped_protected": skipped_protected,
            "deps_installed": deps_installed,
            "deps_warning": deps_warning,
            "remote_sha": remote_info.get("remote_sha", ""),
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        shutil.rmtree(backup_dir, ignore_errors=True)


def apply_update(
    base_dir: str = BASE_DIR,
    remote_info: dict | None = None,
    install_deps: bool = True,
    progress_cb: Callable[[str], None] | None = None,
    timeout: int = 30,
) -> dict:
    """Download latest main branch archive from GitHub and apply update."""
    if remote_info is None or not remote_info.get("ok"):
        remote_info = check_for_updates(base_dir=base_dir, timeout=10)
        if not remote_info.get("ok"):
            return {
                "ok": False,
                "message": remote_info.get("error", "Không kiểm tra được phiên bản."),
                "needs_token": remote_info.get("needs_token", False),
            }

    if progress_cb:
        progress_cb("Đang tải mã nguồn mới từ GitHub...")

    token = load_github_token(base_dir=base_dir)
    direct_zip_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/heads/{BRANCH}.zip"
    api_zip_url = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/zipball/{BRANCH}"

    resp = None
    try:
        if token:
            resp = requests.get(api_zip_url, headers=_build_headers(token), timeout=timeout)
            r_status = getattr(resp, "status_code", 0)
            r_headers = _get_resp_headers(resp)
            r_text = _get_resp_text(resp)
            if _is_rate_limited_response(r_status, r_headers, r_text):
                resp = requests.get(
                    direct_zip_url,
                    headers={"User-Agent": "QC-AI-CPC1HN-Updater"},
                    timeout=timeout,
                )
        else:
            resp = requests.get(
                direct_zip_url,
                headers={"User-Agent": "QC-AI-CPC1HN-Updater"},
                timeout=timeout,
            )
    except requests.RequestException as exc:
        return {
            "ok": False,
            "message": f"Lỗi khi tải gói cập nhật từ GitHub: {exc}",
            "needs_token": False,
        }

    status_code = getattr(resp, "status_code", 0)
    if status_code != 200:
        r_headers = _get_resp_headers(resp)
        r_text = _get_resp_text(resp)
        if _is_rate_limited_response(status_code, r_headers, r_text):
            wait_s = _extract_retry_after_seconds(r_headers)
            return {
                "ok": False,
                "message": _format_rate_limit_error(wait_s, status_code=status_code, has_token=bool(token)),
                "needs_token": True,
                "rate_limited": True,
                "retry_after_seconds": wait_s,
            }
        return {
            "ok": False,
            "message": f"Không thể tải gói cập nhật (HTTP {status_code}).",
            "needs_token": status_code in (401, 403, 404),
        }

    content = getattr(resp, "content", b"") or b""
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return {
            "ok": False,
            "message": "Gói tải về từ GitHub không phải tệp ZIP hợp lệ.",
            "needs_token": False,
        }

    return apply_update_from_archive_bytes(
        zip_bytes=content,
        remote_info=remote_info,
        base_dir=base_dir,
        install_deps=install_deps,
        progress_cb=progress_cb,
    )


def start_background_update_check(
    base_dir: str = BASE_DIR,
    force: bool = False,
    cache_ttl: int = 1800,
) -> bool:
    """Spawn a daemon thread to check for updates without blocking the caller."""
    abs_base = os.path.abspath(base_dir)
    with _BG_CHECK_LOCK:
        if abs_base in _BG_CHECK_IN_FLIGHT:
            return False
        _BG_CHECK_IN_FLIGHT.add(abs_base)

    def _worker() -> None:
        try:
            res = check_for_updates(base_dir=base_dir, force=force, cache_ttl=cache_ttl)
            if isinstance(res, dict):
                res_copy = dict(res)
                res_copy["_checked_at"] = time.time()
                with _BG_CHECK_LOCK:
                    _BG_CHECK_RESULTS[abs_base] = res_copy
        except Exception as exc:
            logger.debug("Background update check failed for %s: %s", abs_base, exc)
        finally:
            with _BG_CHECK_LOCK:
                _BG_CHECK_IN_FLIGHT.discard(abs_base)

    thread = threading.Thread(
        target=_worker,
        name=f"qc-ai-update-check-{len(_BG_CHECK_IN_FLIGHT)}",
        daemon=True,
    )
    try:
        thread.start()
    except Exception as exc:
        with _BG_CHECK_LOCK:
            _BG_CHECK_IN_FLIGHT.discard(abs_base)
        logger.warning("Failed starting background update check thread: %s", exc)
        return False
    return True


def get_update_status_nonblocking(
    check_interval_seconds: int = 1800,
    base_dir: str = BASE_DIR,
) -> dict[str, Any]:
    """
    Return update status immediately from local version + updater cache / background results.
    Triggers a background daemon check when cache is missing or stale; never blocks on network/git.
    """
    abs_base = os.path.abspath(base_dir)
    local_info = get_local_version(base_dir=base_dir)
    local_sha = str(local_info.get("commit_sha", "") or "").strip()
    cache = _load_updater_cache(base_dir=base_dir)

    with _BG_CHECK_LOCK:
        bg_raw = _BG_CHECK_RESULTS.get(abs_base)
        bg_res = dict(bg_raw) if isinstance(bg_raw, dict) else None

    try:
        cache_ts = float(cache.get("last_checked_at") or 0.0)
    except (TypeError, ValueError):
        cache_ts = 0.0

    bg_ts = 0.0
    if bg_res is not None:
        try:
            bg_ts = float(bg_res.get("_checked_at") or 0.0)
        except (TypeError, ValueError):
            bg_ts = 0.0

    cache_sha = str(cache.get("remote_sha") or "").strip()
    result: dict[str, Any]

    if bg_res is not None and (bg_ts >= cache_ts or not cache_sha):
        if bg_res.get("ok") and str(bg_res.get("remote_sha") or "").strip():
            r_sha = str(bg_res.get("remote_sha") or "").strip()
            result = _make_check_result(
                ok=True,
                has_update=bool(r_sha and r_sha != local_sha),
                local_sha=local_sha,
                remote_sha=r_sha,
                remote_short_sha=str(bg_res.get("remote_short_sha") or r_sha[:7]),
                commit_message=str(bg_res.get("commit_message") or ""),
                commit_date=str(bg_res.get("commit_date") or ""),
                author=str(bg_res.get("author") or ""),
                source=str(bg_res.get("source") or "background"),
                cached=True,
            )
        elif not bg_res.get("ok") and not cache_sha:
            result = dict(bg_res)
            result.pop("_checked_at", None)
            result["local_sha"] = local_sha
            result["has_update"] = False
        elif cache_sha:
            result = _make_check_result(
                ok=True,
                has_update=bool(cache_sha and cache_sha != local_sha),
                local_sha=local_sha,
                remote_sha=cache_sha,
                remote_short_sha=str(cache.get("remote_short_sha") or cache_sha[:7]),
                commit_message=str(cache.get("commit_message") or ""),
                commit_date=str(cache.get("commit_date") or ""),
                author=str(cache.get("author") or ""),
                source=str(cache.get("source") or "cache"),
                cached=True,
            )
        else:
            result = _make_check_result(
                ok=True,
                has_update=False,
                local_sha=local_sha,
                source="none",
                cached=True,
            )
    elif cache_sha:
        result = _make_check_result(
            ok=True,
            has_update=bool(cache_sha and cache_sha != local_sha),
            local_sha=local_sha,
            remote_sha=cache_sha,
            remote_short_sha=str(cache.get("remote_short_sha") or cache_sha[:7]),
            commit_message=str(cache.get("commit_message") or ""),
            commit_date=str(cache.get("commit_date") or ""),
            author=str(cache.get("author") or ""),
            source=str(cache.get("source") or "cache"),
            cached=True,
        )
    else:
        result = _make_check_result(
            ok=True,
            has_update=False,
            local_sha=local_sha,
            source="none",
            cached=True,
        )

    now = time.time()
    latest_ts = max(cache_ts, bg_ts)
    interval = max(0, int(check_interval_seconds))
    r_sha_now = str(result.get("remote_sha") or "").strip()
    is_stale = (
        latest_ts <= 0.0
        or (now - latest_ts) >= interval
        or (not r_sha_now and bool(result.get("ok", True)))
    )
    if is_stale:
        start_background_update_check(base_dir=base_dir, force=False, cache_ttl=interval)

    with _BG_CHECK_LOCK:
        result["checking"] = abs_base in _BG_CHECK_IN_FLIGHT

    return result


def _is_running_under_streamlit() -> bool:
    """Check safely whether execution is inside an active Streamlit server runtime."""
    try:
        import streamlit as st
        runtime = getattr(st, "runtime", None)
        if runtime is None:
            return False
        exists_fn = getattr(runtime, "exists", None)
        if callable(exists_fn):
            return bool(exists_fn())
        return False
    except Exception as exc:
        logger.debug("Unable to inspect Streamlit runtime state: %s", exc)
        return False


def _resolve_streamlit_server_target() -> tuple[int, str]:
    """Resolve active Streamlit server port and bind address safely."""
    port = 2903
    bind_addr = "127.0.0.1"

    env_port = os.environ.get("QC_AI_PORT", "").strip()
    if env_port.isdigit() and int(env_port) > 0:
        port = int(env_port)
    else:
        try:
            from streamlit import config as st_config
            cfg_port = st_config.get_option("server.port")
            if cfg_port is not None and int(cfg_port) > 0:
                port = int(cfg_port)
        except Exception as exc:
            logger.debug("Could not read streamlit server.port option: %s", exc)

    env_addr = os.environ.get("QC_AI_BIND_ADDRESS", "").strip()
    if env_addr:
        bind_addr = env_addr
    else:
        try:
            from streamlit import config as st_config
            cfg_addr = st_config.get_option("server.address")
            if isinstance(cfg_addr, str) and cfg_addr.strip():
                bind_addr = cfg_addr.strip()
        except Exception as exc:
            logger.debug("Could not read streamlit server.address option: %s", exc)

    return port, bind_addr


def _detached_creation_flags() -> int:
    if os.name == "nt":
        return (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    return 0


def _schedule_process_exit(delay: float = 1.0) -> threading.Timer:
    """Schedule a daemon timer to exit the current process after flushing HTTP/WS output."""
    timer = threading.Timer(max(0.05, float(delay)), lambda: os._exit(0))
    timer.daemon = True
    timer.start()
    return timer


_UNSUPERVISED_RESPAWN_SCRIPT = """
import os, socket, subprocess, sys, time

base_dir = sys.argv[1]
port = int(sys.argv[2])
bind_addr = sys.argv[3]
probe_host = "127.0.0.1" if bind_addr in ("0.0.0.0", "::", "") else bind_addr

def is_port_in_use(p):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((probe_host, p)) == 0

deadline = time.monotonic() + 20.0
while is_port_in_use(port) and time.monotonic() < deadline:
    time.sleep(0.25)

no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
flag_path = os.path.join(base_dir, "pending_pip_install.flag")
req_path = os.path.join(base_dir, "requirements.txt")
if os.path.exists(flag_path):
    if os.path.exists(req_path):
        res = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", req_path],
            cwd=base_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=no_win,
        )
        if res.returncode == 0:
            try:
                os.remove(flag_path)
            except OSError as exc:
                sys.stderr.write(f"Could not remove pip flag: {exc}\\n")
    else:
        try:
            os.remove(flag_path)
        except OSError as exc:
            sys.stderr.write(f"Could not remove pip flag: {exc}\\n")

main_py = os.path.join(base_dir, "main.py")
log_path = os.path.join(base_dir, "streamlit_run.log")
log_fh = None
try:
    log_fh = open(log_path, "a", encoding="utf-8")
    out_target = log_fh
except OSError:
    out_target = subprocess.DEVNULL

popen_kwargs = {
    "cwd": base_dir,
    "stdin": subprocess.DEVNULL,
    "stdout": out_target,
    "stderr": out_target,
    "close_fds": True,
}
if os.name == "nt":
    popen_kwargs["creationflags"] = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
else:
    popen_kwargs["start_new_session"] = True

try:
    subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            main_py,
            "--server.headless",
            "true",
            "--server.port",
            str(port),
            "--server.address",
            bind_addr,
        ],
        **popen_kwargs,
    )
finally:
    if log_fh is not None:
        log_fh.close()
""".strip()


def trigger_restart(
    base_dir: str = BASE_DIR,
    target_sha: str = "",
    auto_respawn_if_unsupervised: bool = True,
) -> dict[str, Any]:
    """
    Restart Streamlit with updated source files.
    - Under run_app.py (QC_AI_SUPERVISED=1) or outside an active Streamlit runtime:
      atomically write restart.txt ("restart") so supervisor restarts the child cleanly.
    - Under unsupervised `streamlit run main.py`: spawn a detached respawn helper that waits
      for the port to close, executes pending_pip_install.flag if present, and launches a
      fresh Streamlit server, then schedules current process exit.
    """
    abs_base = os.path.abspath(base_dir)
    is_supervised = os.environ.get("QC_AI_SUPERVISED", "").strip() == "1"
    force_unsupervised = os.environ.get("QC_AI_FORCE_UNSUPERVISED_RESPAWN", "").strip() == "1"

    if not is_supervised and auto_respawn_if_unsupervised and (_is_running_under_streamlit() or force_unsupervised):
        port, bind_addr = _resolve_streamlit_server_target()
        log_path = os.path.join(abs_base, "streamlit_run.log")
        log_fh = None
        try:
            try:
                log_fh = open(log_path, "a", encoding="utf-8")
                out_target: Any = log_fh
            except OSError as exc:
                logger.debug("Could not open %s for respawn helper; using DEVNULL: %s", log_path, exc)
                out_target = subprocess.DEVNULL

            popen_kwargs: dict[str, Any] = {
                "cwd": abs_base,
                "stdin": subprocess.DEVNULL,
                "stdout": out_target,
                "stderr": out_target,
                "close_fds": True,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = _detached_creation_flags()
            else:
                popen_kwargs["start_new_session"] = True

            subprocess.Popen(
                [sys.executable, "-c", _UNSUPERVISED_RESPAWN_SCRIPT, abs_base, str(port), bind_addr],
                **popen_kwargs,
            )
        finally:
            if log_fh is not None:
                try:
                    log_fh.close()
                except OSError as exc:
                    logger.debug("Could not close respawn log handle: %s", exc)

        _schedule_process_exit(delay=1.0)
        return {"ok": True, "mode": "unsupervised_respawn", "target_sha": target_sha}

    restart_file = os.path.abspath(os.path.join(base_dir, "restart.txt"))
    parent = os.path.dirname(restart_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = ""
    with get_path_lock(restart_file):
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=parent or ".",
                prefix=".restart.txt.tmp_",
                suffix=".txt",
                delete=False,
            ) as f:
                tmp_path = f.name
                f.write("restart")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, restart_file)
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError as rm_exc:
                    logger.debug("Failed cleaning temp restart file %s: %s", tmp_path, rm_exc)
            raise
    return {"ok": True, "mode": "supervised", "target_sha": target_sha}


def _cli_main() -> int:
    print("=== KIEM TRA & CAP NHAT QC AI CPC1HN TU GITHUB ===")
    info = check_for_updates()
    if not info.get("ok"):
        print(f"[LOI] {info.get('error')}")
        return 1

    print(f"Phien ban hien tai : {(info.get('local_sha') or '')[:7] or 'Chua co'}")
    msg_part = f" - {info.get('commit_message')}" if info.get("commit_message") else ""
    print(f"Phien ban GitHub   : {info.get('remote_short_sha')}{msg_part}")

    if not info.get("has_update"):
        print("He thong dang o phien ban moi nhat!")
        return 0

    res = apply_update(remote_info=info, progress_cb=lambda m: print(f"-> {m}"))
    if not res.get("ok"):
        print(f"[LOI] {res.get('message')}")
        return 1

    if res.get("deps_warning"):
        print(f"[CANH BAO] {res.get('deps_warning')}")

    print(
        f"[HOAN TAT] Da cap nhat {res['updated_files']} file, "
        f"hop nhat {res['merged_new_keys']} muc thu vien moi "
        f"({res['skipped_protected']} file cau hinh cuc bo duoc giu nguyen)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(_cli_main())

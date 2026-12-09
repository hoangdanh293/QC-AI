"""
drive_manager.py
================
Quản lý tích hợp Google Drive API cho QC AI CPC1HN.

Hỗ trợ 2 phương thức xác thực:
  1. OAuth 2.0  – Đăng nhập tài khoản Google cá nhân (credentials.json)
  2. Service Account – Dùng JSON key từ Google Cloud Console (service_account.json)

Cấu hình lưu tại: drive_config.json (thư mục gốc ứng dụng)
"""

from collections import OrderedDict
from collections.abc import MutableMapping
import copy
import logging
import os
import io
import json
import mimetypes
import shutil
import socket
import ssl
import tempfile
import threading
import time
import traceback
from http import client as http_client
from pathlib import Path

from core.storage import (
    atomic_write_json,
    backup_corrupt_file,
    get_path_lock,
    safe_read_json,
)

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────
#  Config file path
# ─────────────────────────────────────────────────
_BASE_DIR   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.path.join(_BASE_DIR, "drive_config.json")

_DEFAULT_CONFIG = {
    "auth_type": "oauth",           # "oauth" hoặc "service_account"
    "credentials_file": "",         # Đường dẫn tương đối (VD: drive/client_secret_xxx.json)
    "token_file": "drive/drive_token.json",
    "root_folder_id": "",           # ID folder gốc trên Drive
    "root_folder_name": "QC Hồ Sơ Kiểm Nghiệm",
    "scopes": [
        "https://www.googleapis.com/auth/drive"
    ]
}

SCOPES = ["https://www.googleapis.com/auth/drive"]


# ══════════════════════════════════════════════════════════
#  Path & Atomic I/O Helpers
# ══════════════════════════════════════════════════════════

def _is_within_dir(path_abs: str, base_abs: str) -> bool:
    try:
        return os.path.commonpath([
            os.path.normcase(os.path.abspath(base_abs)),
            os.path.normcase(os.path.abspath(path_abs)),
        ]) == os.path.normcase(os.path.abspath(base_abs))
    except ValueError:
        return False


def _looks_like_windows_drive_path(path_str: str) -> bool:
    return len(path_str) >= 2 and path_str[0].isalpha() and path_str[1] == ":"


def resolve_drive_path(
    path_value: str,
    base_dir: str = _BASE_DIR,
    default_rel_dir: str = "drive",
) -> str:
    """Resolve a Drive credential/token path relative to base_dir, recovering from stale foreign paths."""
    raw = str(path_value or "").strip()
    if not raw:
        return ""

    base_abs = os.path.abspath(base_dir)
    if not os.path.isabs(raw) and not _looks_like_windows_drive_path(raw):
        return os.path.abspath(os.path.join(base_abs, raw))

    abs_val = os.path.abspath(raw)
    if os.path.exists(abs_val):
        return abs_val
    if _is_within_dir(abs_val, base_abs):
        return abs_val

    # Stale foreign absolute path (e.g., D:\QC_AI_Win\client_secret.json on a C:\ install)
    basename = os.path.basename(raw.replace("\\", "/"))
    if not basename:
        return abs_val

    if default_rel_dir:
        cand_rel = os.path.abspath(os.path.join(base_abs, default_rel_dir, basename))
        if os.path.exists(cand_rel):
            return cand_rel
    else:
        cand_rel = ""

    cand_root = os.path.abspath(os.path.join(base_abs, basename))
    if os.path.exists(cand_root):
        return cand_root

    return cand_rel or cand_root


def to_relative_drive_path(path_value: str, base_dir: str = _BASE_DIR) -> str:
    """Convert path_value under base_dir to a forward-slash relative path; otherwise return cleaned string."""
    raw = str(path_value or "").strip()
    if not raw:
        return ""

    base_abs = os.path.abspath(base_dir)
    if not os.path.isabs(raw) and not _looks_like_windows_drive_path(raw):
        candidate_abs = os.path.abspath(os.path.join(base_abs, raw))
    else:
        candidate_abs = os.path.abspath(raw)

    if _is_within_dir(candidate_abs, base_abs):
        rel = os.path.relpath(candidate_abs, base_abs).replace("\\", "/")
        return rel
    return raw


def _get_config_file(base_dir: str = _BASE_DIR) -> str:
    if os.path.normcase(os.path.abspath(base_dir)) == os.path.normcase(os.path.abspath(_BASE_DIR)):
        return CONFIG_FILE
    return os.path.join(os.path.abspath(base_dir), "drive_config.json")


def _atomic_write_bytes(file_path: str, data: bytes) -> None:
    target = os.path.abspath(file_path)
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(target)}.tmp_",
        dir=parent or ".",
    )
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError as rm_exc:
            logger.debug("Failed removing temp Drive file %s: %s", tmp_path, rm_exc)
        raise


def _atomic_write_text(file_path: str, content: str) -> None:
    _atomic_write_bytes(file_path, content.encode("utf-8"))


def _safe_remove_file(file_path: str) -> None:
    if not file_path:
        return
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
    except OSError as exc:
        logger.warning("Failed removing file %s: %s", file_path, exc)


def _backup_corrupt_file(file_path: str) -> None:
    try:
        backup_corrupt_file(file_path)
    except Exception as exc:
        logger.warning("Failed backing up corrupt file %s: %s", file_path, exc)


def _default_token_rel_path(base_dir: str = _BASE_DIR) -> str:
    drive_token = os.path.join(os.path.abspath(base_dir), "drive", "drive_token.json")
    legacy_token = os.path.join(os.path.abspath(base_dir), "drive_token.json")
    if not os.path.exists(drive_token) and os.path.exists(legacy_token):
        return "drive_token.json"
    return "drive/drive_token.json"


# ══════════════════════════════════════════════════════════
#  Config I/O
# ══════════════════════════════════════════════════════════

def load_drive_config(base_dir: str = _BASE_DIR) -> dict:
    """Tải cấu hình Drive. Tạo mới nếu chưa tồn tại."""
    cfg_path = _get_config_file(base_dir)
    defaults = copy.deepcopy(_DEFAULT_CONFIG)
    defaults["token_file"] = _default_token_rel_path(base_dir)

    cfg, meta = safe_read_json(
        cfg_path,
        default_factory=lambda: copy.deepcopy(defaults),
        create_if_missing=False,
        expected_type=dict,
        allow_overwrite_on_corrupt=False,
        indent=2,
    )
    if meta["status"] == "missing":
        save_drive_config(defaults, base_dir=base_dir)
        return defaults
    if not meta["ok"]:
        return defaults

    for k, v in defaults.items():
        if k not in cfg:
            cfg[k] = list(v) if isinstance(v, list) else v
    if not str(cfg.get("token_file") or "").strip():
        cfg["token_file"] = defaults["token_file"]
    return cfg


def save_drive_config(cfg: dict, base_dir: str = _BASE_DIR) -> None:
    """Lưu cấu hình Drive xuống file một cách atomic với đường dẫn tương đối."""
    cfg_path = _get_config_file(base_dir)
    out = dict(cfg or {})
    if "credentials_file" in out and out["credentials_file"]:
        out["credentials_file"] = to_relative_drive_path(out["credentials_file"], base_dir=base_dir)
    if "token_file" in out and out["token_file"]:
        out["token_file"] = to_relative_drive_path(out["token_file"], base_dir=base_dir)
    atomic_write_json(cfg_path, out, indent=2)


# ══════════════════════════════════════════════════════════
#  Credential Upload Validation & Persistence
# ══════════════════════════════════════════════════════════

def validate_drive_credentials_bytes(
    raw_bytes: bytes,
    auth_type: str = "oauth",
) -> tuple[bool, str, dict]:
    """Validate uploaded OAuth 2.0 or Service Account JSON bytes."""
    if not raw_bytes:
        return False, "File credentials trống.", {}
    try:
        data = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False, "File không phải JSON hợp lệ (UTF-8).", {}

    if not isinstance(data, dict):
        return False, "Cấu trúc file JSON credentials phải là một object.", {}

    if auth_type == "service_account":
        if ("installed" in data or "web" in data) and data.get("type") != "service_account":
            return (
                False,
                "Đây là file OAuth 2.0 Client ID, không phải Service Account JSON.",
                {},
            )
        if (
            data.get("type") == "service_account"
            and isinstance(data.get("client_email"), str)
            and data.get("client_email", "").strip()
            and isinstance(data.get("private_key"), str)
            and data.get("private_key", "").strip()
        ):
            return True, "File Service Account JSON hợp lệ.", data
        return (
            False,
            "File Service Account JSON không hợp lệ (thiếu type='service_account', client_email hoặc private_key).",
            {},
        )

    # Default: OAuth 2.0 ("installed" or "web")
    if data.get("type") == "service_account":
        return (
            False,
            "Đây là file Service Account JSON, không phải OAuth 2.0 credentials (cần khóa 'installed' hoặc 'web').",
            {},
        )
    for key in ("installed", "web"):
        section = data.get(key)
        if (
            isinstance(section, dict)
            and isinstance(section.get("client_id"), str)
            and section.get("client_id", "").strip()
        ):
            return True, "File OAuth 2.0 credentials JSON hợp lệ.", data

    return (
        False,
        "File OAuth 2.0 credentials không hợp lệ (thiếu khóa 'installed' hoặc 'web' chứa 'client_id').",
        {},
    )


def save_uploaded_credentials(
    file_name: str,
    raw_bytes: bytes,
    auth_type: str = "oauth",
    base_dir: str = _BASE_DIR,
) -> tuple[bool, str, str]:
    """Validate and save uploaded credentials JSON atomically under <base_dir>/drive/<safe_name>."""
    ok, msg, _ = validate_drive_credentials_bytes(raw_bytes, auth_type=auth_type)
    if not ok:
        return False, msg, ""

    raw_name = str(file_name or "").replace("\\", "/").strip()
    safe_name = os.path.basename(raw_name).strip()
    if (
        not safe_name
        or safe_name in (".", "..")
        or ".." in safe_name
        or not safe_name.lower().endswith(".json")
        or len(safe_name) <= 5
    ):
        return False, "Tên file credentials không hợp lệ (phải là tên file .json hợp lệ).", ""

    drive_dir = os.path.abspath(os.path.join(base_dir, "drive"))
    dest_path = os.path.abspath(os.path.join(drive_dir, safe_name))
    if os.path.dirname(dest_path) != drive_dir:
        return False, "Đường dẫn lưu credentials không hợp lệ.", ""

    _atomic_write_bytes(dest_path, raw_bytes)
    rel_path = f"drive/{safe_name}"
    return True, f"Đã lưu file credentials vào {rel_path}", rel_path


# ══════════════════════════════════════════════════════════
#  Authentication
# ══════════════════════════════════════════════════════════

class _ThreadLocalAuthorizedHttp:
    """Thread-safe transport wrapper providing per-thread AuthorizedHttp + httplib2.Http."""

    def __init__(self, creds, timeout: int = 30):
        self._creds = creds
        self._timeout = timeout
        self._local = threading.local()

    def _get_authed_http(self):
        authed = getattr(self._local, "authed_http", None)
        if authed is None:
            import httplib2
            from google_auth_httplib2 import AuthorizedHttp

            authed = AuthorizedHttp(
                self._creds,
                http=httplib2.Http(timeout=self._timeout),
            )
            self._local.authed_http = authed
        return authed

    @property
    def http(self):
        return self._get_authed_http().http

    def request(self, *args, **kwargs):
        return self._get_authed_http().request(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._get_authed_http(), name)


def _check_google_libs() -> bool:
    """Kiểm tra thư viện Google đã cài chưa."""
    try:
        import googleapiclient
        import google.auth
        return True
    except ImportError:
        return False


def authenticate_drive(
    cfg: dict = None,
    allow_interactive: bool = True,
    oauth_timeout: int = 120,
    base_dir: str = _BASE_DIR,
):
    """
    Xác thực và trả về Google Drive service object.

    Parameters
    ----------
    cfg : dict, optional
        Cấu hình drive (load từ load_drive_config() nếu None).
    allow_interactive : bool, default True
        Cho phép mở trình duyệt OAuth local server nếu chưa có token hợp lệ.
    oauth_timeout : int, default 120
        Thời gian chờ tối đa (giây) cho flow.run_local_server().
    base_dir : str, default _BASE_DIR
        Thư mục gốc để resolve đường dẫn tương đối.
    """
    if not _check_google_libs():
        raise ImportError(
            "Thư viện Google chưa được cài đặt. "
            "Chạy CaiDat_ThuVien.bat để cài đặt."
        )

    from googleapiclient.discovery import build

    if cfg is None:
        cfg = load_drive_config(base_dir=base_dir)

    auth_type = cfg.get("auth_type", "oauth")
    creds_file = resolve_drive_path(cfg.get("credentials_file", ""), base_dir=base_dir)
    raw_token_file = cfg.get("token_file") or _default_token_rel_path(base_dir)
    token_file = resolve_drive_path(raw_token_file, base_dir=base_dir)

    if not creds_file or not os.path.exists(creds_file):
        raise FileNotFoundError(
            f"File credentials không tìm thấy: '{creds_file}'\n"
            "Hãy vào tab Cài Đặt Drive để cấu hình."
        )

    creds = None

    if auth_type == "service_account":
        # ── Service Account ──────────────────────────────────────────
        from google.oauth2 import service_account
        creds = service_account.Credentials.from_service_account_file(
            creds_file, scopes=SCOPES
        )

    else:
        # ── OAuth 2.0 ────────────────────────────────────────────────
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from google.auth.exceptions import RefreshError

        # Thử load token đã lưu
        if token_file and os.path.exists(token_file):
            try:
                creds = Credentials.from_authorized_user_file(token_file, SCOPES)
            except Exception as exc:
                logger.warning("Failed loading stored Drive OAuth token %s: %s", token_file, exc)
                _safe_remove_file(token_file)
                creds = None

        # Nếu token hết hạn hoặc chưa có / không hợp lệ
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except RefreshError as exc:
                    logger.warning("Drive OAuth refresh token invalid/revoked: %s", exc)
                    _safe_remove_file(token_file)
                    creds = None
                except Exception as exc:
                    if _is_transient_connection_error(exc):
                        raise ConnectionError(
                            f"Lỗi kết nối mạng tạm thời khi làm mới phiên Google Drive: {exc}"
                        ) from exc
                    logger.warning("Unexpected error refreshing Drive OAuth token: %s", exc)
                    _safe_remove_file(token_file)
                    creds = None

            if not creds or not creds.valid:
                creds = None
                _safe_remove_file(token_file)
                if not allow_interactive:
                    raise RuntimeError(
                        "Phiên đăng nhập Google Drive chưa có hoặc đã hết hạn/bị thu hồi. "
                        "Vui lòng vào tab Cài Đặt Drive để đăng nhập lại."
                    )

                flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
                try:
                    creds = flow.run_local_server(
                        port=0,
                        timeout_seconds=oauth_timeout,
                        open_browser=True,
                    )
                except TimeoutError as exc:
                    raise TimeoutError(
                        f"Quá thời gian chờ đăng nhập Google ({oauth_timeout} giây) hoặc trình duyệt đã bị đóng."
                    ) from exc
                except Exception as exc:
                    if _is_transient_connection_error(exc) or "timeout" in str(exc).lower() or "timed out" in str(exc).lower():
                        raise TimeoutError(
                            f"Quá thời gian chờ đăng nhập Google ({oauth_timeout} giây) hoặc trình duyệt đã bị đóng."
                        ) from exc
                    raise RuntimeError(
                        f"Đăng nhập Google OAuth thất bại hoặc bị hủy: {exc}"
                    ) from exc

                if not creds or not getattr(creds, "valid", True):
                    raise TimeoutError(
                        f"Không nhận được xác thực Google hợp lệ trong {oauth_timeout} giây."
                    )

            # Lưu token atomically để dùng lần sau
            if token_file:
                with get_path_lock(token_file):
                    _atomic_write_text(token_file, creds.to_json())

    try:
        import httplib2  # noqa: F401
        from google_auth_httplib2 import AuthorizedHttp  # noqa: F401
        authed_http = _ThreadLocalAuthorizedHttp(creds, timeout=30)
        service = build("drive", "v3", http=authed_http, cache_discovery=False)
    except Exception as exc:
        logger.debug("Falling back to default Google Drive transport: %s", exc)
        service = build("drive", "v3", credentials=creds, cache_discovery=False)
    return service


def clear_folder_parents_cache() -> None:
    """Xóa bộ nhớ đệm quan hệ folder cha-con."""
    _FOLDER_PARENTS_CACHE.clear()


def disconnect_drive(
    cfg: dict | None = None,
    clear_token: bool = True,
    base_dir: str = _BASE_DIR,
) -> bool:
    """Ngắt kết nối Google Drive trên thiết bị hiện tại và xóa cache/token cục bộ."""
    clear_folder_parents_cache()
    if clear_token:
        if cfg is None:
            cfg = load_drive_config(base_dir=base_dir)
        raw_token = (cfg or {}).get("token_file") or _default_token_rel_path(base_dir)
        token_path = resolve_drive_path(raw_token, base_dir=base_dir)
        _safe_remove_file(token_path)
    return True


def get_connected_account_info(
    service,
    cfg: dict | None = None,
    base_dir: str = _BASE_DIR,
) -> dict:
    """Lấy thông tin thiết bị và tài khoản Google đang kết nối (an toàn, không làm gãy kết nối)."""
    auth_type = cfg.get("auth_type", "oauth") if isinstance(cfg, dict) else "oauth"
    info = {
        "device_name": socket.gethostname() or "unknown-device",
        "auth_type": auth_type,
        "email": "",
        "display_name": "",
    }
    if service is not None:
        try:
            about = _execute_with_retry(
                service,
                lambda: service.about().get(fields="user(displayName,emailAddress)"),
            )
            user = about.get("user", {}) if isinstance(about, dict) else {}
            info["email"] = str(user.get("emailAddress") or "")
            info["display_name"] = str(user.get("displayName") or "")
        except Exception as exc:
            logger.debug("Unable to fetch Drive about().get() user info: %s", exc)

    if not info["email"] and auth_type == "service_account" and isinstance(cfg, dict):
        creds_path = resolve_drive_path(cfg.get("credentials_file", ""), base_dir=base_dir)
        if creds_path and os.path.exists(creds_path):
            try:
                with open(creds_path, "r", encoding="utf-8") as f:
                    sa_data = json.load(f)
                info["email"] = str(sa_data.get("client_email") or "")
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                logger.debug("Unable to read service_account email from %s: %s", creds_path, exc)

    return info


# ══════════════════════════════════════════════════════════
#  Connection Resilience & Retry Helpers
# ══════════════════════════════════════════════════════════

def _is_transient_connection_error(exc: Exception) -> bool:
    """Return True if exc is a stale-socket / transient network error (e.g. WinError 10054)."""
    transient_types = (
        ConnectionError,
        ConnectionResetError,
        ConnectionAbortedError,
        BrokenPipeError,
        TimeoutError,
        ssl.SSLError,
        http_client.HTTPException,
    )
    if isinstance(exc, transient_types):
        return True
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) in (10053, 10054, 10060):
        return True

    type_name = type(exc).__name__.lower()
    if "transporterror" in type_name or "connectionerror" in type_name:
        return True

    msg = str(exc).lower()
    keywords = (
        "10054",
        "10053",
        "10060",
        "forcibly closed",
        "remotedisconnected",
        "connection reset",
        "broken pipe",
        "eof occurred",
        "timed out",
        "max retries exceeded",
        "name resolution",
        "network is unreachable",
        "connection aborted",
    )
    return any(kw in msg for kw in keywords)


def _reset_service_connections(service) -> None:
    """Close and clear cached httplib2 connections so the next request opens a fresh socket."""
    http_obj = getattr(service, "_http", None)
    if http_obj is None:
        return
    inner_http = getattr(http_obj, "http", http_obj)
    conns = getattr(inner_http, "connections", None)
    if isinstance(conns, dict):
        for conn in list(conns.values()):
            try:
                conn.close()
            except Exception as exc:
                logger.debug("Error closing Drive httplib2 connection: %s", exc)
        conns.clear()


def _execute_with_retry(service, make_request, max_retries: int = 3):
    """Execute a Google Drive API request, resetting stale sockets on transient errors."""
    last_err = None
    for attempt in range(max_retries):
        try:
            return make_request().execute()
        except Exception as exc:
            last_err = exc
            if _is_transient_connection_error(exc) and attempt < max_retries - 1:
                _reset_service_connections(service)
                time.sleep(0.4 * (attempt + 1))
                continue
            raise
    raise last_err


# ══════════════════════════════════════════════════════════
#  Folder Operations
# ══════════════════════════════════════════════════════════

def list_folders(service, parent_id: str = "root") -> list[dict]:
    """
    Liệt kê các folder con trong parent_id.

    Returns list of {id, name, createdTime, modifiedTime}
    """
    query = (
        f"'{parent_id}' in parents "
        "and mimeType = 'application/vnd.google-apps.folder' "
        "and trashed = false"
    )
    results = []
    page_token = None

    while True:
        params = dict(
            q=query,
            spaces="drive",
            fields="nextPageToken, files(id, name, createdTime, modifiedTime)",
            pageSize=100,
            orderBy="name"
        )
        if page_token:
            params["pageToken"] = page_token

        resp = _execute_with_retry(service, lambda p=params: service.files().list(**p))
        results.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return results


def create_folder(service, name: str, parent_id: str = "root") -> dict:
    """
    Tạo folder mới.

    Returns dict {id, name}
    """
    metadata = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id]
    }
    folder = _execute_with_retry(
        service,
        lambda: service.files().create(body=metadata, fields="id, name"),
    )
    return folder


def get_folder_path(service, folder_id: str) -> list[dict]:
    """
    Lấy breadcrumb path từ root đến folder_id.
    Returns list of {id, name} từ gốc → hiện tại.
    """
    path = []
    fid = folder_id
    visited = set()

    while fid and fid != "root" and fid not in visited:
        visited.add(fid)
        try:
            meta = _execute_with_retry(
                service,
                lambda f_id=fid: service.files().get(fileId=f_id, fields="id, name, parents"),
            )
            path.insert(0, {"id": meta["id"], "name": meta["name"]})
            parents = meta.get("parents", [])
            fid = parents[0] if parents else None
        except Exception as exc:
            logger.warning("Failed fetching Drive folder path for %s: %s", fid, exc)
            break

    return path


# ══════════════════════════════════════════════════════════
#  File Operations
# ══════════════════════════════════════════════════════════

def _escape_drive_query_literal(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("'", "\\'")


def list_files(service, folder_id: str, name_query: str = "") -> list[dict]:
    """
    Liệt kê files (không bao gồm folder) trong folder_id.
    name_query: lọc theo tên chứa chuỗi này (không phân biệt hoa thường).

    Returns list of {id, name, mimeType, size, createdTime, modifiedTime, webViewLink}
    """
    conditions = [
        f"'{folder_id}' in parents",
        "mimeType != 'application/vnd.google-apps.folder'",
        "trashed = false"
    ]
    if name_query:
        safe_q = _escape_drive_query_literal(name_query)
        conditions.append(f"name contains '{safe_q}'")

    query = " and ".join(conditions)
    results = []
    page_token = None

    while True:
        params = dict(
            q=query,
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType, size, createdTime, modifiedTime, webViewLink, webContentLink)",
            pageSize=100,
            orderBy="name"
        )
        if page_token:
            params["pageToken"] = page_token

        resp = _execute_with_retry(service, lambda p=params: service.files().list(**p))
        results.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return results


class _BoundedTTLCache(MutableMapping):
    """Thread-safe bounded LRU + TTL cache compatible with dict semantics."""

    def __init__(self, maxsize: int = 1024, ttl: float = 300.0):
        self.maxsize = maxsize
        self.ttl = ttl
        self._lock = threading.RLock()
        self._data: OrderedDict[str, tuple[object, float]] = OrderedDict()

    def _purge_expired_locked(self, now: float | None = None) -> None:
        cur = time.monotonic() if now is None else now
        expired_keys = [k for k, (_val, exp) in self._data.items() if exp <= cur]
        for k in expired_keys:
            del self._data[k]

    def __getitem__(self, key):
        with self._lock:
            now = time.monotonic()
            item = self._data.get(key)
            if item is None:
                raise KeyError(key)
            val, exp = item
            if exp <= now:
                del self._data[key]
                raise KeyError(key)
            self._data.move_to_end(key)
            return val

    def __setitem__(self, key, value):
        with self._lock:
            now = time.monotonic()
            self._purge_expired_locked(now)
            if key in self._data:
                del self._data[key]
            elif len(self._data) >= self.maxsize:
                self._data.popitem(last=False)
            self._data[key] = (value, now + self.ttl)

    def __delitem__(self, key):
        with self._lock:
            del self._data[key]

    def __iter__(self):
        with self._lock:
            self._purge_expired_locked()
            return iter(list(self._data.keys()))

    def __len__(self):
        with self._lock:
            self._purge_expired_locked()
            return len(self._data)

    def __contains__(self, key):
        with self._lock:
            now = time.monotonic()
            item = self._data.get(key)
            if item is None:
                return False
            if item[1] <= now:
                del self._data[key]
                return False
            return True

    def clear(self):
        with self._lock:
            self._data.clear()

    def __bool__(self):
        return len(self) > 0

    def __eq__(self, other):
        if isinstance(other, dict):
            with self._lock:
                self._purge_expired_locked()
                return {k: v for k, (v, _exp) in self._data.items()} == other
        return super().__eq__(other)

    def __repr__(self):
        with self._lock:
            self._purge_expired_locked()
            return repr({k: v for k, (v, _exp) in self._data.items()})


_FOLDER_PARENTS_CACHE = _BoundedTTLCache(maxsize=1024, ttl=300.0)  # folder_id -> list of parent folder_ids

def _is_descendant(
    service,
    folder_id: str,
    target_root_id: str,
    visited: set[str] | None = None,
) -> bool:
    """Kiểm tra đệ quy xem folder_id có nằm trong target_root_id hay không."""
    if not folder_id or not target_root_id:
        return False
    if folder_id == target_root_id:
        return True

    if visited is None:
        visited = set()
    if folder_id in visited:
        return False
    visited.add(folder_id)

    # Kiểm tra trong cache trước
    parents = _FOLDER_PARENTS_CACHE.get(folder_id)
    if parents is None:
        try:
            meta = _execute_with_retry(
                service,
                lambda f_id=folder_id: service.files().get(fileId=f_id, fields="parents"),
            )
            parents = meta.get("parents", [])
            _FOLDER_PARENTS_CACHE[folder_id] = parents
        except Exception as exc:
            logger.warning("Failed resolving parents for Drive folder %s: %s", folder_id, exc)
            parents = []
            _FOLDER_PARENTS_CACHE[folder_id] = parents

    for p in parents:
        if p == target_root_id or _is_descendant(service, p, target_root_id, visited=visited):
            return True

    return False


def search_files_global(
    service,
    root_folder_id: str,
    name_query: str = "",
    bfo_query: str = "",
    max_results: int = 200
) -> list[dict]:
    """
    Tìm kiếm file trên toàn Drive (trong root_folder_id).
    - name_query: tìm theo tên file chứa chuỗi
    - bfo_query : tìm file có tên chứa mã BFO

    Returns list of {id, name, mimeType, size, createdTime, modifiedTime,
                     webViewLink, webContentLink, parents}
    """
    conditions = ["trashed = false",
                  "mimeType != 'application/vnd.google-apps.folder'"]

    if name_query:
        safe_q = _escape_drive_query_literal(name_query)
        conditions.append(f"name contains '{safe_q}'")
    if bfo_query:
        safe_bfo = _escape_drive_query_literal(bfo_query)
        conditions.append(f"name contains '{safe_bfo}'")

    query = " and ".join(conditions)
    results = []
    page_token = None

    while True:
        params = dict(
            q=query,
            spaces="drive",
            fields="nextPageToken, files(id, name, mimeType, size, createdTime, modifiedTime, webViewLink, webContentLink, parents)",
            pageSize=min(max_results, 100),
            orderBy="modifiedTime desc"
        )
        if page_token:
            params["pageToken"] = page_token

        resp = _execute_with_retry(service, lambda p=params: service.files().list(**p))
        batch = resp.get("files", [])

        # Lọc chỉ lấy file nằm trong root_folder_id nếu có
        if root_folder_id and root_folder_id != "root":
            for f in batch:
                f_parents = f.get("parents", [])
                is_inside = False
                for p in f_parents:
                    if p == root_folder_id or _is_descendant(service, p, root_folder_id):
                        is_inside = True
                        break
                if is_inside:
                    results.append(f)
        else:
            results.extend(batch)

        page_token = resp.get("nextPageToken")
        if not page_token or len(results) >= max_results:
            break

    return results[:max_results]


def get_file_metadata(service, file_id: str) -> dict:
    """Lấy metadata của file."""
    return _execute_with_retry(
        service,
        lambda: service.files().get(
            fileId=file_id,
            fields="id, name, mimeType, size, createdTime, modifiedTime, webViewLink, webContentLink, parents",
        ),
    )


def download_file(service, file_id: str) -> bytes:
    """
    Download file về dạng bytes.
    Nếu là Google Doc thì export sang docx.
    """
    from googleapiclient.http import MediaIoBaseDownload

    meta = get_file_metadata(service, file_id)
    mime = meta.get("mimeType", "")

    for attempt in range(3):
        try:
            if mime == "application/vnd.google-apps.document":
                request = service.files().export_media(
                    fileId=file_id,
                    mimeType="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            else:
                request = service.files().get_media(fileId=file_id)

            buf = io.BytesIO()
            downloader = MediaIoBaseDownload(buf, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            return buf.getvalue()
        except Exception as exc:
            if _is_transient_connection_error(exc) and attempt < 2:
                _reset_service_connections(service)
                time.sleep(0.4 * (attempt + 1))
                continue
            raise


def upload_file(
    service,
    file_bytes: bytes,
    file_name: str,
    folder_id: str,
    mime_type: str = None,
    resumable_threshold: int = 1024 * 1024,
    chunk_size: int = 1024 * 1024,
) -> dict:
    """
    Upload file lên Google Drive folder.

    Với file > resumable_threshold (mặc định 1 MB), sử dụng resumable upload
    theo chunk và tự động retry khi gặp lỗi kết nối tạm thời.

    Returns dict {id, name, webViewLink}
    """
    from googleapiclient.http import MediaIoBaseUpload

    if mime_type is None:
        mime_type, _ = mimetypes.guess_type(file_name)
        if mime_type is None:
            mime_type = "application/octet-stream"

    metadata = {
        "name": file_name,
        "parents": [folder_id]
    }

    if len(file_bytes) > resumable_threshold:
        media = MediaIoBaseUpload(
            io.BytesIO(file_bytes),
            mimetype=mime_type,
            chunksize=chunk_size,
            resumable=True,
        )
        req = service.files().create(
            body=metadata,
            media_body=media,
            fields="id, name, webViewLink",
        )
        max_retries = 3
        attempt = 0
        response = None
        while response is None:
            try:
                _status, response = req.next_chunk()
                attempt = 0
            except Exception as exc:
                if _is_transient_connection_error(exc) and attempt < max_retries:
                    _reset_service_connections(service)
                    time.sleep(0.4 * (attempt + 1))
                    attempt += 1
                    continue
                raise
        return response

    uploaded = _execute_with_retry(
        service,
        lambda: service.files().create(
            body=metadata,
            media_body=MediaIoBaseUpload(
                io.BytesIO(file_bytes),
                mimetype=mime_type,
                resumable=False,
            ),
            fields="id, name, webViewLink",
        ),
    )

    return uploaded


def delete_file(service, file_id: str, permanent: bool = False):
    """Xóa file (mặc định chuyển vào thùng rác; chỉ xóa vĩnh viễn khi permanent=True)."""
    if permanent:
        return _execute_with_retry(service, lambda: service.files().delete(fileId=file_id))
    return _execute_with_retry(
        service,
        lambda: service.files().update(fileId=file_id, body={"trashed": True}),
    )


# ══════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════

def format_file_size(size_str) -> str:
    """Định dạng kích thước file thân thiện."""
    try:
        size = int(size_str)
    except (TypeError, ValueError):
        return "—"
    if size < 1024:
        return f"{size} B"
    elif size < 1024 ** 2:
        return f"{size / 1024:.1f} KB"
    elif size < 1024 ** 3:
        return f"{size / 1024 ** 2:.1f} MB"
    else:
        return f"{size / 1024 ** 3:.1f} GB"


def format_datetime(dt_str: str) -> str:
    """Định dạng datetime từ ISO 8601 sang dd/mm/yyyy HH:MM."""
    if not dt_str:
        return "—"
    try:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        local_dt = dt.astimezone()
        return local_dt.strftime("%d/%m/%Y %H:%M")
    except (ValueError, TypeError) as exc:
        logger.debug("Unable to parse Drive datetime %r: %s", dt_str, exc)
        return dt_str[:10]


def get_file_icon(mime_type: str) -> str:
    """Trả về icon emoji theo loại file."""
    icons = {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "📄",
        "application/msword": "📄",
        "application/vnd.google-apps.document": "📝",
        "application/pdf": "📕",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "📊",
        "application/vnd.ms-excel": "📊",
        "application/vnd.google-apps.spreadsheet": "📊",
        "image/jpeg": "🖼️",
        "image/png": "🖼️",
        "text/plain": "📃",
    }
    return icons.get(mime_type, "📎")


def is_printable(mime_type: str) -> bool:
    """Kiểm tra file có thể in qua browser không."""
    printable = {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
        "application/vnd.google-apps.document",
    }
    return mime_type in printable

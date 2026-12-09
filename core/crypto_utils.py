"""
Encryption utilities — internal module.
Do not import this directly from UI code.
Provides Windows DPAPI primitives for protecting the local Fernet DEK,
Fernet symmetric encryption/decryption with `"dpapi:"` prefix,
and a minimal one-way legacy `"enc:"` decryptor for seamless migration.
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import hashlib
import os
from cryptography.fernet import Fernet, InvalidToken

_ENC_PREFIX = "enc:"
_DPAPI_PREFIX = "dpapi:"
CRYPTPROTECT_UI_FORBIDDEN = 0x01

_LEGACY_PBKDF2_ITERATIONS = 260_000
_LEGACY_SALT = b"\x7fJ\x9c1\xe5\x82\xb7\rV?\xa8\x1cm\xf3)\x84\xc1^\x07\xb9Nr8\x96\xd4\x0ba\xf7*\x8dS\xe9"
_LEGACY_FERNET_CACHE: Fernet | None = None


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _ensure_windows_dpapi():
    if os.name != "nt" or not hasattr(ctypes, "windll"):
        raise RuntimeError("Windows DPAPI is only supported on Windows (nt).")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    if not getattr(crypt32.CryptProtectData, "argtypes", None):
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL

    if not getattr(crypt32.CryptUnprotectData, "argtypes", None):
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(DATA_BLOB),
            ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB),
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL

    if not getattr(kernel32.LocalFree, "argtypes", None):
        kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        kernel32.LocalFree.restype = wintypes.HLOCAL

    return crypt32, kernel32


def _make_blob(data: bytes) -> tuple[DATA_BLOB, ctypes.Array]:
    if data:
        buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    else:
        buf = (ctypes.c_ubyte * 1)()
    blob = DATA_BLOB(cbData=len(data), pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    return blob, buf


def dpapi_protect(raw_bytes: bytes) -> bytes:
    """Protect raw bytes using Windows DPAPI (current Windows user scope)."""
    if not isinstance(raw_bytes, (bytes, bytearray)):
        raise TypeError("raw_bytes must be bytes")
    data = bytes(raw_bytes)
    crypt32, kernel32 = _ensure_windows_dpapi()

    in_blob, _buf = _make_blob(data)
    out_blob = DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "QC_AI_CPC1HN_DEK",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err_code = ctypes.get_last_error() or ctypes.windll.kernel32.GetLastError()
        raise OSError(err_code, f"CryptProtectData failed (WinError {err_code})")
    try:
        if out_blob.cbData == 0:
            return b""
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def dpapi_unprotect(blob_bytes: bytes) -> bytes:
    """Unprotect Windows DPAPI-protected bytes for the current Windows user."""
    if not isinstance(blob_bytes, (bytes, bytearray)):
        raise TypeError("blob_bytes must be bytes")
    data = bytes(blob_bytes)
    if not data:
        raise ValueError("DPAPI blob is empty")
    crypt32, kernel32 = _ensure_windows_dpapi()

    in_blob, _buf = _make_blob(data)
    out_blob = DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err_code = ctypes.get_last_error() or ctypes.windll.kernel32.GetLastError()
        raise OSError(err_code, f"CryptUnprotectData failed (WinError {err_code})")
    try:
        if out_blob.cbData == 0:
            return b""
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _get_legacy_fernet() -> Fernet:
    """Minimal self-contained legacy Fernet key for one-way migration from `enc:` only."""
    global _LEGACY_FERNET_CACHE
    if _LEGACY_FERNET_CACHE is None:
        raw = hashlib.pbkdf2_hmac(
            "sha256",
            b"QC_AI_CPC1HN_STATIC_DEK_SECRET_KEY",
            _LEGACY_SALT,
            _LEGACY_PBKDF2_ITERATIONS,
            dklen=32,
        )
        _LEGACY_FERNET_CACHE = Fernet(base64.urlsafe_b64encode(raw))
    return _LEGACY_FERNET_CACHE


def decrypt_legacy_enc_value(ciphertext: str) -> str | None:
    """Decrypt legacy `enc:` ciphertext solely for one-way migration to DPAPI."""
    if not isinstance(ciphertext, str) or not ciphertext.startswith(_ENC_PREFIX):
        return None
    try:
        token = ciphertext[len(_ENC_PREFIX):].encode("utf-8")
        return _get_legacy_fernet().decrypt(token).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError):
        return None


def encrypt_value(fernet: Fernet, plaintext: str, prefix: str = _DPAPI_PREFIX) -> str:
    """Encrypt a plaintext string. Returns prefixed ciphertext string (`dpapi:` by default)."""
    token = fernet.encrypt(plaintext.encode("utf-8"))
    return prefix + token.decode("utf-8")


def decrypt_value(fernet: Fernet, ciphertext: str) -> str | None:
    """Decrypt a `dpapi:` or `enc:` ciphertext string. Returns plaintext or None on failure."""
    if not isinstance(ciphertext, str):
        return None
    try:
        if ciphertext.startswith(_DPAPI_PREFIX):
            token = ciphertext[len(_DPAPI_PREFIX):].encode("utf-8")
        elif ciphertext.startswith(_ENC_PREFIX):
            token = ciphertext[len(_ENC_PREFIX):].encode("utf-8")
        else:
            return ciphertext  # already plaintext (migration path)
        return fernet.decrypt(token).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeDecodeError):
        return None


def is_encrypted(value: str) -> bool:
    return isinstance(value, str) and value.startswith((_ENC_PREFIX, _DPAPI_PREFIX))

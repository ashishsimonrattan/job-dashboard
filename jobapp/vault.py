"""Local secrets (AI API key, Gmail App Password) encrypted with Windows DPAPI for the current Windows user.

Values are stored in data/secrets.json (git-ignored) as DPAPI blobs, so they are unreadable to other users or on
another machine, and are never sent to the browser UI.
"""
import base64
import ctypes
import json
import sys
import threading
from ctypes import wintypes

from .config import DATA

SECRETS_PATH = DATA / "secrets.json"
_ENTROPY = b"job-dashboard/v2"
_lock = threading.Lock()


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(data, protect):
    if sys.platform != "win32":
        raise RuntimeError("Secret storage needs Windows DPAPI")
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    blob_in, keep_in = _blob(data)
    entropy, keep_entropy = _blob(_ENTROPY)
    blob_out = _Blob()
    flags = 0x01  # CRYPTPROTECT_UI_FORBIDDEN
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), ctypes.c_wchar_p("job-dashboard"), ctypes.byref(entropy),
                                      None, None, flags, ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None, flags,
                                        ctypes.byref(blob_out))
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _read():
    if not SECRETS_PATH.exists():
        return {}
    return json.loads(SECRETS_PATH.read_text(encoding="utf-8"))


def set_secret(name, value):
    with _lock:
        stored = _read()
        if value:
            stored[name] = base64.b64encode(_dpapi(value.encode("utf-8"), True)).decode("ascii")
        else:
            stored.pop(name, None)
        SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SECRETS_PATH.write_text(json.dumps(stored, indent=2), encoding="utf-8")


def get_secret(name):
    with _lock:
        value = _read().get(name)
    if not value:
        return ""
    return _dpapi(base64.b64decode(value), False).decode("utf-8")


def has_secret(name):
    with _lock:
        return bool(_read().get(name))

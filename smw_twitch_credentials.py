"""Remember one Twitch live-sharing login in this user's Windows credential vault."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from functools import lru_cache
import json
import re
import sys


_TARGET = "SMWStreamTracker/TwitchLiveSharing/RefreshToken/v1"
_GENERIC = 1
_PERSIST_LOCAL_MACHINE = 2  # Current Windows user, across logons on this PC only.
_NOT_FOUND = 1168
_MAX_BLOB = 5 * 512
_INVALID = "Invalid saved Twitch login."


class _Credential(ctypes.Structure):
    """WinCred CREDENTIALW. The blob contains bytes, with no trailing NUL."""

    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", wintypes.LPBYTE),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


_Pointer = ctypes.POINTER(_Credential)


@lru_cache(maxsize=1)
def _api():
    if sys.platform != "win32":
        raise OSError("Remembering a Twitch login requires Windows Credential Manager.")
    api = ctypes.WinDLL("advapi32.dll", use_last_error=True)
    api.CredReadW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_Pointer))
    api.CredReadW.restype = wintypes.BOOL
    api.CredWriteW.argtypes = (_Pointer, wintypes.DWORD)
    api.CredWriteW.restype = wintypes.BOOL
    api.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
    api.CredDeleteW.restype = wintypes.BOOL
    api.CredFree.argtypes = (ctypes.c_void_p,)
    api.CredFree.restype = None
    return api


def _check_error(*, allow_missing=False):
    code = ctypes.get_last_error()
    if not (allow_missing and code == _NOT_FOUND):
        raise OSError(code, "Windows Credential Manager could not access the saved Twitch login.")


def _validate(record):
    # Older saved sign-ins have no opt-in. Never treat a string or number
    # from a malformed record as permission to publish on launch.
    fields = {"client_id", "login", "refresh_token"}
    if (not isinstance(record, dict) or record.keys() - {"resume_sharing"} != fields
            or type(record.get("resume_sharing", False)) is not bool
            or not all(isinstance(record[key], str) for key in fields)
            or not re.fullmatch(r"[a-zA-Z0-9]{1,128}", record["client_id"])
            or not re.fullmatch(r"[a-zA-Z0-9_]{1,25}", record["login"])
            or not re.fullmatch(r"[!-~]+", record["refresh_token"])):
        raise ValueError(_INVALID)
    return record


def load() -> dict | None:
    """Return None only if no login has been saved."""
    api = _api()
    result = _Pointer()
    if not api.CredReadW(_TARGET, _GENERIC, 0, ctypes.byref(result)):
        _check_error(allow_missing=True)
        return None
    try:
        entry = result.contents
        if not entry.CredentialBlob or not 0 < entry.CredentialBlobSize <= _MAX_BLOB:
            raise ValueError(_INVALID)
        blob = ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize)
    finally:
        api.CredFree(result)
    try:
        record = json.loads(blob.decode("utf-8"))
    except (ValueError, RecursionError):
        raise ValueError(_INVALID) from None
    return _validate(record)


def save(record: dict) -> None:
    """Replace the saved login, including after a successful token rotation."""
    blob = json.dumps(_validate(record), separators=(",", ":")).encode("utf-8")
    if len(blob) > _MAX_BLOB:
        raise ValueError("Twitch login is too large for Windows Credential Manager.")
    buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    entry = _Credential(Type=_GENERIC, TargetName=_TARGET, Persist=_PERSIST_LOCAL_MACHINE,
                        CredentialBlobSize=len(blob), CredentialBlob=buffer,
                        UserName="SMW Stream Tracker")
    try:
        if not _api().CredWriteW(ctypes.byref(entry), 0):
            _check_error()
    finally:
        ctypes.memset(buffer, 0, len(buffer))


def clear() -> None:
    """Forget the login. It is safe to sign out more than once."""
    if not _api().CredDeleteW(_TARGET, _GENERIC, 0):
        _check_error(allow_missing=True)

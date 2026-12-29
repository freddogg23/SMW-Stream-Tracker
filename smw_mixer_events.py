"""Windows playback session creation notifications for the tracker."""
from __future__ import annotations

import ctypes as ct
import os


WEBVIEW_NAMES = ("msedgewebview2.exe", "webview2.exe")


def windows_parent_lookup():
    """Read one parent ID without taking a snapshot of every Windows process."""
    # The Settings mixer can cache the first name before a process tree scan
    # finishes. Bind once, outside the time-sensitive session creation path.
    class BasicInfo(ct.Structure):
        _fields_ = [("exit_status", ct.c_long), ("peb", ct.c_void_p),
                    ("affinity", ct.c_size_t), ("priority", ct.c_long),
                    ("pid", ct.c_size_t), ("parent", ct.c_size_t)]

    kernel = ct.WinDLL("kernel32")
    open_process = kernel.OpenProcess
    open_process.argtypes = [ct.c_ulong, ct.c_int, ct.c_ulong]
    open_process.restype = ct.c_void_p
    close = kernel.CloseHandle
    close.argtypes = [ct.c_void_p]
    query = ct.WinDLL("ntdll").NtQueryInformationProcess
    query.argtypes = [ct.c_void_p, ct.c_ulong, ct.c_void_p, ct.c_ulong, ct.c_void_p]
    query.restype = ct.c_long

    def parent_id(pid):
        handle = open_process(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            info = BasicInfo()
            size = ct.c_ulong()
            status = query(handle, 0, ct.byref(info), ct.sizeof(info), ct.byref(size))
            if status == 0 and size.value == ct.sizeof(info) and info.pid == pid:
                return info.parent
            return None  # Older or unsupported layout. The regular scan still runs.
        finally:
            close(handle)

    return parent_id


def owns_session(pid, helpers, process, parent_id):
    """Only accept the app itself, live helper handles and their WebViews."""
    if pid == os.getpid():
        return True
    roots = {p.pid for p in helpers if p is not None and p.poll() is None}
    seen = set()
    while roots and pid and pid not in seen:
        if pid in roots:
            return True
        if process(pid).name().casefold() not in WEBVIEW_NAMES:
            return False
        seen.add(pid)
        pid = parent_id(pid)
    return False


class SessionNotifications:
    """Keep one registration per output on the audio worker's COM apartment."""

    def __init__(self, com, audio, pending):
        class Created(com.COMObject):
            _com_interfaces_ = (audio.IAudioSessionNotification,)

            def OnSessionCreated(self, new_session):
                # QueryInterface gives the worker an owned reference. Never
                # enumerate processes or change registrations in the callback.
                try:
                    pending.put(new_session.QueryInterface(audio.IAudioSessionControl2))
                except Exception:
                    pass  # An immediately closed session can already be gone.

        self.callback = Created()
        self.managers = {}

    def subscribe(self, key, manager):
        if key not in self.managers:
            try:
                manager.RegisterSessionNotification(self.callback)
            except Exception:
                return  # Still enumerate sessions, then retry on the next scan.
            self.managers[key] = manager

    def retain(self, connected):
        for key in self.managers.keys() - connected:
            manager = self.managers.pop(key)
            try:
                manager.UnregisterSessionNotification(self.callback)
            except Exception:
                pass  # The device may already have disappeared.

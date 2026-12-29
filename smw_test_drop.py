"""Receive Explorer file drops only on the visible ROM Testing controls."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sys


def validate(paths):
    if len(paths) != 1:
        raise ValueError("Drop one .smc or .sfc file at a time.")
    file = Path(paths[0])
    if file.suffix.casefold() not in (".smc", ".sfc") or not file.is_file():
        raise ValueError("Drop an existing .smc or .sfc ROM.")
    return file


def attach(widget, receive):
    """Install a per-control subclass without replacing Tk's window procedure.

    Extract the file and client coordinates in WM_DROPFILES. Defer all Tk
    operations, including modal confirmations, until the message has returned.
    """
    if sys.platform != "win32":
        return False
    try:
        com = c.WinDLL("comctl32")
        shell = c.WinDLL("shell32")
        hwnd = widget.winfo_id()
        word, result = c.c_size_t, c.c_ssize_t
        proc_type = c.WINFUNCTYPE(result, w.HWND, w.UINT, word, result, word, word)
        def signature(fn, restype, *args):
            fn.restype, fn.argtypes = restype, args
            return fn
        install = signature(com.SetWindowSubclass, w.BOOL, w.HWND, proc_type, word, word)
        uninstall = signature(com.RemoveWindowSubclass, w.BOOL, w.HWND, proc_type, word)
        forward = signature(com.DefSubclassProc, result, w.HWND, w.UINT, word, result)
        accept = signature(shell.DragAcceptFiles, None, w.HWND, w.BOOL)
        query = signature(shell.DragQueryFileW, w.UINT, w.HANDLE, w.UINT, w.LPWSTR, w.UINT)
        point = signature(shell.DragQueryPoint, w.BOOL, w.HANDLE, c.POINTER(w.POINT))
        finish = signature(shell.DragFinish, None, w.HANDLE)
    except (OSError, AttributeError):
        return False

    @proc_type
    def handle(window, msg, wp, lp, uid, ref):
        if msg == 0x0233:  # WM_DROPFILES
            try:
                location = w.POINT()
                if point(wp, c.byref(location)):
                    files = []
                    if query(wp, 0xffffffff, None, 0) == 1:
                        size = query(wp, 0, None, 0)
                        if 0 < size < 32768:
                            buffer = c.create_unicode_buffer(size + 1)
                            if query(wp, 0, buffer, size + 1) == size:
                                files.append(buffer.value)
                    def deliver():
                        if widget.winfo_exists():
                            receive(files, location.x, location.y)
                    widget._root().after_idle(deliver)
            except Exception:
                pass
            finally:
                finish(wp)
            return 0
        if msg == 0x0082:  # WM_NCDESTROY
            uninstall(window, handle, uid)
            _callbacks.pop(window, None)
        return forward(window, msg, wp, lp)

    if not install(hwnd, handle, id(widget), 0):
        return False
    _callbacks[hwnd] = handle
    accept(hwnd, True)
    return True


_callbacks = {}

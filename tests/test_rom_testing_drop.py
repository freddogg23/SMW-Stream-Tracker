"""Exercise real WM_DROPFILES delivery entirely inside a hidden test window."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest

import smw_test_drop as drop


class FileValidation(unittest.TestCase):
    def test_single_existing_snes_file_required(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        smc = root / "Demo.SMC"
        smc.write_bytes(b"fixture")
        bps = root / "Demo.bps"
        bps.write_bytes(b"patch")
        self.assertEqual(drop.validate([str(smc)]), smc)
        for paths in ([], [smc, smc], [bps], [root / "missing.sfc"]):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                drop.validate(paths)


@unittest.skipUnless(sys.platform == "win32", "Explorer drops are Windows-only")
class NativeDelivery(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.received = []
        self.errors = []
        self.root.report_callback_exception = lambda *args: self.errors.append(args)
        self.smc = self.directory / "New build 1.smc"
        self.sfc = self.directory / "Révision テスト.sfc"
        self.smc.write_bytes(b"A" * 512)
        self.sfc.write_bytes(b"B" * 512)

    def attach(self, control):
        control.pack()
        self.root.update_idletasks()
        self.assertTrue(drop.attach(control, lambda *args: self.received.append(args)))
        self.assertIn(control.winfo_id(), drop._callbacks)

    def deliver(self, control, files):
        class DropFiles(ctypes.Structure):
            _fields_ = [("offset", wintypes.DWORD), ("point", wintypes.POINT),
                        ("nonclient", wintypes.BOOL), ("unicode", wintypes.BOOL)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        user = ctypes.WinDLL("user32", use_last_error=True)
        kernel.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel.GlobalAlloc.restype = wintypes.HANDLE
        kernel.GlobalLock.argtypes = [wintypes.HANDLE]
        kernel.GlobalLock.restype = ctypes.c_void_p
        kernel.GlobalUnlock.argtypes = [wintypes.HANDLE]
        kernel.GlobalFree.argtypes = [wintypes.HANDLE]
        kernel.GlobalFree.restype = wintypes.HANDLE
        user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        user.SendMessageW.restype = ctypes.c_ssize_t
        user.IsWindow.argtypes = [wintypes.HWND]

        # Only address a live child of this test's own withdrawn root.
        self.assertIs(control.winfo_toplevel(), self.root)
        hwnd = control.winfo_id()
        self.assertIn(hwnd, drop._callbacks)
        self.assertTrue(user.IsWindow(hwnd))
        header = DropFiles(ctypes.sizeof(DropFiles), wintypes.POINT(19, 42), False, True)
        payload = bytes(header) + ("\0".join(map(str, files)) + "\0\0").encode("utf-16le")
        memory = kernel.GlobalAlloc(0x42, len(payload))
        self.assertTrue(memory)
        address = kernel.GlobalLock(memory)
        if not address:
            kernel.GlobalFree(memory)
            self.fail("Could not initialize fixture drop.")
        ctypes.memmove(address, payload, len(payload))
        kernel.GlobalUnlock(memory)
        # The control owns memory from this point and calls DragFinish.
        user.SendMessageW(hwnd, 0x0233, memory, 0)

    def test_unicode_paths_coordinates_deferred_delivery_and_teardown(self):
        for factory, file in ((ttk.Treeview, self.sfc), (tk.Frame, self.smc)):
            with self.subTest(factory=factory):
                control = factory(self.root)
                self.attach(control)
                hwnd = control.winfo_id()
                self.deliver(control, [file])
                self.assertFalse(self.received, "Drop reached the UI before the native callback returned")
                self.root.update()
                self.assertEqual(self.received, [([str(file)], 19, 42)])
                self.received.clear()
                control.destroy()
                self.root.update()
                self.assertNotIn(hwnd, drop._callbacks)
                self.assertFalse(self.errors)

    def test_multiple_dropped_files_never_choose_one_silently(self):
        control = ttk.Treeview(self.root)
        self.attach(control)
        self.deliver(control, [self.smc, self.sfc])
        self.root.update()
        self.assertEqual(self.received, [([], 19, 42)])
        self.assertFalse(self.errors)

    def test_close_before_idle_does_not_call_a_destroyed_control(self):
        self.root.tk.createcommand("bgerror", lambda msg: self.errors.append(msg))
        control = ttk.Treeview(self.root)
        self.attach(control)
        hwnd = control.winfo_id()
        self.deliver(control, [self.sfc])
        control.destroy()
        self.root.update()
        self.assertNotIn(hwnd, drop._callbacks)
        self.assertFalse(self.received)
        self.assertFalse(self.errors)

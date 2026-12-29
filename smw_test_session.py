"""Local playtest measurements, issue context and scoped screenshot shortcut."""
from __future__ import annotations

from contextlib import suppress
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time


HOTKEY_LABEL = "Ctrl+Shift+F9"
_ID = re.compile("[0-9a-f]{64}")
_log = logging.getLogger(__name__)


def _stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _key(game):
    if isinstance(game, dict) and game.get("_test_rom"):
        slot = game.get("id")
        sha = game.get("sha256", slot)
        if all(isinstance(v, str) and _ID.fullmatch(v) for v in (slot, sha)):
            return slot, sha
    return None


def _level(raw):
    if not isinstance(raw, int) or not 0 <= raw <= 255:
        return ""
    # Same translevel -> Lunar Magic numbering as hack_gauntlet_level_number.
    return f"{raw if raw <= 0x24 else raw + 0xDC:03X}"


def _folder(data_dir, slot):
    return Path(data_dir) / "ROM Test Sessions" / slot


def _level_stats():
    return dict(deaths=0, elapsed=0.0, clears=0)


def stats(data_dir, game):
    """One row per revision, newest first. Never infer deaths from saved totals."""
    key = _key(game)
    if not key:
        return []
    results = {}
    for path in _folder(data_dir, key[0]).glob("*.json"):
        try:
            session = json.loads(path.read_text(encoding="utf-8"))
            sha = session["sha256"]
            if not _ID.fullmatch(sha):
                continue
            played = str(session["last_played"])
            elapsed = max(0., float(session["elapsed"]))
            deaths = max(0, int(session["deaths"]))
            exits = max(0, int(session["exits"]))
            best = float(session.get("best_time") or 0)
            levels = {str(level): {k: max(0, type(v)(values[k])) for k, v in _level_stats().items()}
                      for level, values in session["levels"].items()}
            if not all(math.isfinite(t) for t in (elapsed, best, *(v["elapsed"] for v in levels.values()))):
                continue
        except (OSError, TypeError, KeyError, ValueError, OverflowError, AttributeError):
            continue  # Leave a damaged session alone without hiding other sessions.
        row = results.setdefault(sha, dict(sha256=sha, deaths=0, elapsed=0., exits=0,
                                           sessions=0, best_time=None, last_played="", levels={}))
        row["sessions"] += 1
        row["deaths"] += deaths
        row["elapsed"] += elapsed
        row["exits"] = max(exits, row["exits"])
        row["last_played"] = max(row["last_played"], played)
        if best > 0:
            row["best_time"] = min(best, row["best_time"] or best)
        for level, values in levels.items():
            target = row["levels"].setdefault(level, _level_stats())
            for name, value in values.items():
                target[name] += value
    return sorted(results.values(), key=lambda r: r["last_played"], reverse=True)


class Session:
    """The worker counts only new timer ticks, confirmed deaths and clears.

    Each mount owns one snapshot file. Periodic writes replace that snapshot,
    so reconnects, title-screen resets and repeated checkpoints don't add the
    same time or deaths twice. Only the UI thread writes these files.
    """
    def __init__(self, data_dir, game, platform):
        self.key = _key(game)
        slot, sha = self.key
        self.game = dict(game)
        self.platform = platform
        self.file = _folder(data_dir, slot) / (secrets.token_hex(12) + ".json")
        self.lock = threading.Lock()
        self.values = dict(sha256=sha, deaths=0, elapsed=0., exits=0, best_time=None, levels={})
        self.location = ("", "")
        self.last_sample = 0.
        self.dirty = False

    def _level(self, level):
        return self.values["levels"].setdefault(level, _level_stats())

    def event(self, level_id, name):
        with self.lock:
            level = _level(level_id)
            if name == "deaths":
                self.values[name] += 1
            if level:
                self._level(level)[name] += 1
            self.dirty = True

    def sample(self, worker, now, game_delta, level_delta, room):
        level = _level(worker.level_id)
        with self.lock:
            self.last_sample = now
            self.location = (level, f"{room:03X}" if isinstance(room, int) and 0 <= room <= 511 else "")
            if not worker.game_started:
                self.location = ("", "")
                return
            current = self.values
            if game_delta > 0:
                current["elapsed"] += game_delta
                self.dirty = True
            if level and level_delta > 0:
                self._level(level)["elapsed"] += level_delta
                self.dirty = True
            exits = worker.confirmed_completed_exit_count()
            if exits > current["exits"]:
                current["exits"] = exits
                self.dirty = True
            if worker.game_finished and worker.game_elapsed > 0 and current["elapsed"] > 0:
                best = current["best_time"]
                if best is None or worker.game_elapsed < best:
                    current["best_time"] = worker.game_elapsed
                    self.dirty = True

    def persist(self):
        with self.lock:
            if not self.dirty:
                return
            payload = json.dumps(dict(self.values, last_played=_stamp()), ensure_ascii=False)
            self.dirty = False
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            file = tempfile.NamedTemporaryFile(dir=self.file.parent, mode="w", encoding="utf-8", delete=False)
            temp = Path(file.name)
            try:
                with file:
                    file.write(payload)
                temp.replace(self.file)
            finally:
                temp.unlink(missing_ok=True)
        except OSError:
            with self.lock:
                self.dirty = True
            _log.warning("Could not save playtest statistics", exc_info=True)


def select(worker, data_dir, game):
    """Changing ROMs ends the last session even when the new ROM is untracked."""
    old = getattr(worker, "test_session", None)
    key = _key(game)
    if old is not None:
        if old.key == key:
            old.game = dict(game)
            return
        checkpoint(worker, detach=True)
    worker.test_session = Session(data_dir, game, worker.config.get("selected_platform", "")) if key else None


def checkpoint(worker, *, detach=False):
    session = getattr(worker, "test_session", None)
    if session is not None:
        if detach:
            session.last_sample = 0.
        if session.dirty:
            worker.send_event("test_session_save", session=session)


def _active(app):
    worker = getattr(app, "worker", None)
    session = getattr(worker, "test_session", None)
    if (session is None or session.last_sample <= 0 or time.monotonic() - session.last_sample > 3
            or getattr(app, "shutdown_in_progress", False)
            or getattr(app, "game_library_launching", False)
            or not getattr(app, "connection_is_connected", False)
            or session.key != _key(getattr(worker, "current_hack_record", None))
            or session.platform != app.config.get("selected_platform", "")):
        return None
    return session


def active_game(app):
    session = _active(app)
    return dict(session.game) if session is not None else None


def context(app, game):
    """Do not attach details from a different ROM, revision, or disconnected device."""
    session = _active(app)
    result = dict(timestamp=_stamp(), level="", room="", deaths=0, level_deaths=0, elapsed=0.,
                  exits=0, platform="", active=False, sha256=game.get("sha256", game.get("id", "")))
    if session is not None and _key(game) == session.key:
        with session.lock:
            level, room = session.location
            data = session.values
            result.update(active=True, level=level, room=room, platform=session.platform,
                          deaths=data["deaths"], elapsed=data["elapsed"], exits=data["exits"],
                          level_deaths=data["levels"].get(level, {}).get("deaths", 0))
    return result


def _capture_window(app, platform):
    """Only a RetroArch game or an OBS projector, never the full desktop."""
    import psutil

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.IsIconic.argtypes = [wintypes.HWND]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    handles = []
    paths = set()
    if platform == "RetroArch":
        configured = str(app.config.get("retroarch_executable_path") or "").strip()
        if configured:
            paths.add(Path(configured))
        names = {"retroarch.exe"}
    else:
        names = {"obs64.exe", "obs32.exe"}
    for proc in psutil.process_iter(["name", "exe"]):
        if str(proc.info["name"]).casefold() in names and proc.info["exe"]:
            paths.add(Path(proc.info["exe"]))
    for path in paths:
        for hwnd in app._find_windows_for_executable(path):
            if not hwnd or user.IsIconic(hwnd):
                continue
            text = ctypes.create_unicode_buffer(1024)
            user.GetWindowTextW(hwnd, text, len(text))
            if platform == "RetroArch":
                if "retroarch" not in text.value.casefold():
                    continue
            elif not _projector(text.value):
                continue
            handles.append(hwnd)
    # Multiple projectors could show unrelated sources. Let the user attach a picture instead.
    return handles[0] if len(set(handles)) == 1 else None


def _projector(title):
    # The main OBS window includes arbitrary profile and collection names.
    # Never treat it as a projector, even if a collection is named Projector.
    if title.lstrip().lower().startswith("obs"):
        return False
    return bool(re.search(r"\b(projector|projecteur|projektor|proyector|projetor)\b", title, re.I))


def capture(app):
    session = _active(app)
    if os.name != "nt" or session is None:
        return None
    try:
        from PIL import ImageGrab
        hwnd = _capture_window(app, session.platform)
        if not hwnd or _active(app) is not session:
            return None
        image = ImageGrab.grab(window=hwnd)
        if image and all(lo == hi for lo, hi in image.convert("RGB").getextrema()):
            return None  # Some GPU-backed windows refuse window capture.
        return image
    except (ImportError, OSError, AttributeError, TypeError, ValueError, RuntimeError):
        return None


def _windows_shortcut(stop, request):
    """Use an OS shortcut scoped to a test run, not keyboard polling."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                   wintypes.UINT, wintypes.UINT, wintypes.UINT]
    message = wintypes.MSG()
    # Register the key on this thread. Tk consumes unhandled WM_HOTKEY messages.
    if not user.RegisterHotKey(None, 1, 0x4000 | 0x0002 | 0x0004, 0x78):
        return  # Already owned by another app. The focused tracker binding still works.
    try:
        while not stop.wait(0.035):
            if user.PeekMessageW(ctypes.byref(message), None, 0x0312, 0x0312, 1):
                request.set()
    finally:
        user.UnregisterHotKey(None, 1)


class Shortcut:
    """Integrate the hotkey into Tk's existing queue pump with no cross-thread Tk calls."""
    def __init__(self, app):
        self.app = app
        self.stop_event = threading.Event()
        self.request = threading.Event()
        self.owner = None
        self.thread = None
        self.showing = False
        app.root.bind_all("<Control-Shift-F9>", self._focused, add="+")

    def _focused(self, _event):
        if self.owner is not None and self.owner is _active(self.app) and not self.showing:
            self.request.set()
            return "break"

    def poll(self):
        session = _active(self.app)
        if session is None:
            if self.owner is not None:
                self.close()
            return
        if self.owner is not session:
            if self.owner is not None:
                self.close()
            self.owner = session
            self.request = threading.Event()
            if os.name == "nt":
                self.stop_event = threading.Event()
                self.thread = threading.Thread(target=_windows_shortcut,
                                               args=(self.stop_event, self.request),
                                               name="Test ROM report shortcut", daemon=True)
                with suppress(RuntimeError):
                    self.thread.start()
        if self.request.is_set() and not self.showing:
            self.request.clear()
            self.showing = True
            try:
                self.app._report_test_issue(dict(session.game))
            finally:
                self.request.clear()
                self.showing = False

    def close(self):
        self.stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=0.15)
        self.thread = None
        self.owner = None
        self.request.clear()

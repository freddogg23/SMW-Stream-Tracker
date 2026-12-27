"""Read peak levels for a single Windows audio source, without opening a stream."""
from __future__ import annotations

import math
import sys
import threading
import time


def _name(value):
    return " ".join((value or "").split()).casefold()


def _target(player_pid, source):
    if player_pid:
        return ("player", player_pid) if type(player_pid) is int and player_pid > 0 else None
    if not isinstance(source, str):
        return None
    parts = _name(source).rsplit("|", 2)
    if len(parts) == 2 and parts[0] == "application" and parts[1]:
        return "application", parts[1]
    if len(parts) == 3 and parts[0] and parts[2] == "input":
        return "input", parts[0]
    return None


def _player_pids(pid, process):
    # The tracker and player may use the same executable. Only the player
    # and WebView processes below that particular helper are eligible.
    pids = {pid}
    try:
        children = process(pid).children(recursive=True)
    except Exception:
        return pids
    for child in children:
        try:
            if _name(child.name()) in ("msedgewebview2.exe", "webview2.exe"):
                pids.add(child.pid)
        except Exception:
            continue  # Child exited during enumeration.
    return pids


def _discover(target, audio, process, context):
    kind, value = target
    active = audio.DEVICE_STATE.ACTIVE.value
    meter = audio.IAudioMeterInformation
    if kind == "input":
        devices = audio.AudioUtilities.GetAllDevices(audio.EDataFlow.eCapture.value, active)
        matches = [d for d in devices if _name(d.FriendlyName) == value]
        if len(matches) != 1:
            return []  # Never substitute a default microphone or another endpoint.
        interface = matches[0]._dev.Activate(meter._iid_, context, None)
        return [interface.QueryInterface(meter)]

    pids = _player_pids(value, process) if kind == "player" else None
    meters = []
    # Enumerate all playback devices without opening each property store.
    # Query the matching sessions, never the device-wide output meter.
    devices = audio.AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(
        audio.EDataFlow.eRender.value, active)
    for i in range(devices.GetCount()):
        try:
            manager = audio.IAudioSessionManager2
            interface = devices.Item(i).Activate(manager._iid_, context, None)
            sessions = interface.QueryInterface(manager).GetSessionEnumerator()
            count = sessions.GetCount()
        except Exception:
            continue
        for j in range(count):
            try:
                session = sessions.GetSession(j).QueryInterface(audio.IAudioSessionControl2)
                pid = session.GetProcessId()
                if not pid or session.GetState() != 1:
                    continue
                if pids is not None:
                    if pid not in pids:
                        continue
                elif _name(process(pid).name()) != value:
                    continue
                meters.append(session.QueryInterface(meter))
            except Exception:
                continue  # Audio sessions may disappear or deny access.
    return meters


def _peak(meters):
    result = 0.0
    for meter in meters:
        try:
            level = float(meter.GetPeakValue())
        except Exception:
            continue
        if math.isfinite(level):
            result = max(result, min(1.0, level))
    return result


class MusicMeter:
    """Keep all COM objects on one worker. The UI only exchanges names and levels."""

    def __init__(self):
        self._condition = threading.Condition()
        self._target = self._thread = None
        self._generation = 0
        self._closed = False
        self._updated = self._level = 0.0

    def select(self, player_pid=0, source=""):
        target = _target(player_pid, source)
        with self._condition:
            if self._closed or target == self._target:
                return
            self._change(target)
            if target and self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True, name="MusicMeter")
                self._thread.start()

    def _change(self, target):
        self._target = target
        self._generation += 1
        self._level = 0.0
        self._condition.notify()

    def read(self):
        with self._condition:
            return self._level if time.monotonic()-self._updated < .25 else 0.0

    def close(self):
        with self._condition:
            self._closed = True
            self._change(None)

    def _run(self):
        if sys.platform != "win32":
            return
        try:
            import comtypes
            import psutil
            from pycaw import pycaw
            comtypes.CoInitialize()
        except Exception:
            return  # Optional bindings or COM initialization unavailable.
        try:
            self._poll(lambda target: _discover(target, pycaw, psutil.Process, comtypes.CLSCTX_ALL))
        finally:
            comtypes.CoUninitialize()

    def _poll(self, discover):
        previous, meters, next_scan = -1, [], 0.0
        while True:
            with self._condition:
                if self._closed:
                    return
                generation, target = self._generation, self._target
            if generation != previous:
                previous, meters, next_scan = generation, [], 0.0
            if target and time.monotonic() >= next_scan:
                try:
                    meters = discover(target)
                except Exception:
                    meters = []
                next_scan = time.monotonic() + (4 if meters else 1)
                with self._condition:
                    if generation != self._generation:
                        continue  # Hidden or switched while finding the session.
            now = time.monotonic()
            level = _peak(meters)
            with self._condition:
                if self._closed:
                    return
                # A source may have changed while COM was busy, even A -> B -> A.
                if generation != self._generation:
                    continue
                self._level, self._updated = level, now
                if not target:
                    self._condition.wait()
                else:
                    self._condition.wait(1/30 if meters else max(0, next_scan-now))

"""Label the tracker's Windows playback sessions and read source levels."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager, nullcontext, suppress
import math
import os
import queue
import sys
import threading
import time

from smw_mixer_events import (SessionNotifications, WEBVIEW_NAMES, owns_session,
                              windows_parent_lookup)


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
            if _name(child.name()) in WEBVIEW_NAMES:
                pids.add(child.pid)
        except Exception:
            continue  # Child exited during enumeration.
    return pids


def _render_sessions(audio, context, notifications=None):
    # A player can use a different output from the system default.
    devices = audio.AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(
        audio.EDataFlow.eRender.value, audio.DEVICE_STATE.ACTIVE.value)
    connected = set()
    for i in range(devices.GetCount()):
        try:
            device = devices.Item(i)
            key = device.GetId() if notifications else None
            manager = notifications.managers.get(key) if notifications else None
            if manager is None:
                interface = audio.IAudioSessionManager2
                manager = device.Activate(interface._iid_, context, None).QueryInterface(interface)
                if notifications:
                    notifications.subscribe(key, manager)
            sessions = manager.GetSessionEnumerator()
            # Windows starts delivering creation events only after GetCount.
            count = sessions.GetCount()
            connected.add(key)
        except Exception:
            continue
        for j in range(count):
            try:
                session = sessions.GetSession(j).QueryInterface(audio.IAudioSessionControl2)
            except Exception:
                continue  # Audio sessions may disappear or deny access.
            yield session
    if notifications:
        notifications.retain(connected)


def _label_sessions(sessions, pids, name, icon):
    for session in sessions:
        try:
            if session.GetProcessId() not in pids or session.GetState() not in (0, 1):
                continue
            if session.GetDisplayName() != name:
                session.SetDisplayName(name, None)
            if icon and session.GetIconPath() != icon:
                session.SetIconPath(icon, None)
        except Exception:
            continue  # A disconnected session must not block the other outputs.


def _tracker_pids(helpers, process):
    # Only follow the embedded player helpers. The main process may also
    # launch external apps (e.g. an emulator) that need their own labels.
    pids = {os.getpid()}
    for helper in helpers:
        if helper is not None and helper.poll() is None:
            pids.update(_player_pids(helper.pid, process))
    return pids


def _watch_playback(pending, helpers, name, icon):
    try:
        import comtypes
        import psutil
        from pycaw import pycaw
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except Exception:
        return  # Playback also works when the mixer bindings are unavailable.
    notifications = None
    try:
        try:
            parent_id = windows_parent_lookup()
            notifications = SessionNotifications(comtypes, pycaw, pending)
        except Exception:
            pass  # The periodic scan also works without notification support.
        next_scan = 0
        while True:
            if time.monotonic() >= next_scan:
                try:
                    pids = _tracker_pids(helpers(), psutil.Process)
                    sessions = _render_sessions(pycaw, comtypes.CLSCTX_ALL, notifications)
                    _label_sessions(sessions, pids, name, icon)
                except Exception:
                    if notifications:
                        notifications.retain(set())
                next_scan = time.monotonic() + 2
            try:
                session = pending.get(timeout=max(0, next_scan - time.monotonic()))
            except queue.Empty:
                continue
            if session is None:
                break
            try:
                pid = session.GetProcessId()
                if notifications and owns_session(pid, helpers(), psutil.Process, parent_id):
                    _label_sessions((session,), {pid}, name, icon)
            except Exception:
                pass  # Short-lived or protected processes can disappear.
            finally:
                del session
    finally:
        if notifications:
            notifications.retain(set())
        while not pending.empty():
            pending.get_nowait()
        comtypes.CoUninitialize()


@contextmanager
def tracker_audio_labels(helpers, name, icon):
    """Maintain mixer labels independently of the optional visual meter."""
    if sys.platform != "win32":
        yield
        return
    try:
        # comtypes initializes the importing thread as STA by default. Import
        # here so the notification worker can explicitly enter the MTA.
        import comtypes
    except Exception:
        yield
        return
    pending = queue.SimpleQueue()
    worker = threading.Thread(target=_watch_playback, args=(pending, helpers, name, icon),
                              name="TrackerAudioLabels", daemon=True)
    worker.start()
    try:
        yield
    finally:
        pending.put(None)
        worker.join(timeout=.2)


def _discover(target, audio, process, context):
    kind, value = target
    meter = audio.IAudioMeterInformation
    if kind == "input":
        devices = audio.AudioUtilities.GetAllDevices(
            audio.EDataFlow.eCapture.value, audio.DEVICE_STATE.ACTIVE.value)
        matches = [d for d in devices if _name(d.FriendlyName) == value]
        if len(matches) != 1:
            return []  # Never substitute a default microphone or another endpoint.
        interface = matches[0]._dev.Activate(meter._iid_, context, None)
        return [interface.QueryInterface(meter)]

    pids = _player_pids(value, process) if kind == "player" else None
    meters = []
    for session in _render_sessions(audio, context):
        try:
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
            continue
    return meters


def _peak(meters, default=0.0):
    result = None
    for meter in meters:
        try:
            level = float(meter.GetPeakValue())
        except Exception:
            continue
        if math.isfinite(level) and level >= 0:
            result = max(result or 0.0, min(1.0, level))
    return default if result is None else result


@contextmanager
def _player_monitor(pid, callback):
    """Monitor only the tracker's player tree. Never request a WAV file."""
    monitor = None

    def stop():
        if monitor is not None:
            with suppress(Exception):
                monitor.stop()

    try:
        from process_audio_capture import ProcessAudioCapture
        if ProcessAudioCapture.is_supported():
            monitor = ProcessAudioCapture(pid=pid, output_path=None, level_callback=callback)
            monitor.start()
    except Exception:
        stop()
        monitor = None
    try:
        yield monitor is not None
    finally:
        stop()


class MusicMeter:
    """Keep all COM objects on one worker. The UI only exchanges names and levels."""

    _INTERVAL = 1 / 120
    _PEAK_HOLD = .080
    _LEVEL_EXPIRY = .110
    _CALLBACK_TIMEOUT = .030

    def __init__(self):
        self._condition = threading.Condition()
        self._target = self._thread = None
        self._generation = 0
        self._closed = False
        self._updated = self._level = 0.0
        # Just over one peak window. A slow UI cannot build up a backlog.
        self._pending = deque(maxlen=math.ceil(self._PEAK_HOLD / self._INTERVAL) + 1)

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
        self._updated = self._level = 0.0
        self._pending.clear()
        self._condition.notify()

    def read(self):
        with self._condition:
            now = time.monotonic()
            level = self._level if now - self._updated < self._LEVEL_EXPIRY else 0.0
            # Consume transients once. A second read before the next poll
            # sees the current level instead of repeating a previous spike.
            for _, peak in self._take_samples(now):
                level = max(level, peak)
            return level

    def read_samples(self, now: float) -> list[tuple[float, float]]:
        """Consume fresh meter readings through this frame, oldest first."""
        with self._condition:
            return list(self._take_samples(now))

    def _take_samples(self, now):
        # A poll can finish between the frame timestamp and acquiring the
        # lock. Leave that observation for the next frame.
        while self._pending and self._pending[0][0] <= now:
            sample = self._pending.popleft()
            if now - sample[0] < self._PEAK_HOLD:
                yield sample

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
            self._poll(lambda target: [], _player_monitor)
            return
        try:
            self._poll(lambda target: _discover(target, pycaw, psutil.Process, comtypes.CLSCTX_ALL),
                       _player_monitor)
        finally:
            comtypes.CoUninitialize()

    def _poll(self, discover, player_monitor=None):
        while True:
            with self._condition:
                while not self._closed and not self._target:
                    self._condition.wait()
                if self._closed:
                    return
                generation, target = self._generation, self._target
            self._poll_target(generation, target, discover, player_monitor)

    def _poll_target(self, generation, target, discover, player_monitor):
        # Each player lifetime owns a separate queue, including A -> B -> A.
        samples = deque(maxlen=self._pending.maxlen)

        def receive(db):
            if not isinstance(db, (int, float)) or not math.isfinite(db):
                return
            peak = 10. ** (min(0., db) / 20.)
            with self._condition:
                if generation != self._generation:
                    return
                samples.append((time.monotonic(), peak))
                self._condition.notify()

        monitor = (player_monitor(target[1], receive) if player_monitor and target[0] == "player"
                   else nullcontext(False))
        # Starting and stopping can block on Windows. Never hold the UI lock here.
        with monitor as active:
            self._poll_levels(generation, target, discover, samples if active else None)

    def _poll_levels(self, generation, target, discover, samples):
        def monitor_resumed():
            return generation != self._generation or any(value > .001 for _, value in samples)

        meters, next_scan = [], 0.0
        while True:
            with self._condition:
                if generation != self._generation:
                    return
                # Skip COM entirely while the player delivers audible levels.
                check_mixer = not samples or samples[-1][1] <= .001
            if check_mixer and time.monotonic() >= next_scan:
                try:
                    meters = discover(target)
                except Exception:
                    meters = []
                next_scan = time.monotonic() + (4 if meters else 1)
                with self._condition:
                    if generation != self._generation:
                        return  # Hidden or switched while finding the session.
            # A failed poll isn't a measurement of silence.
            level = _peak(meters, default=None) if check_mixer else None
            with self._condition:
                if generation != self._generation:
                    return
                now = time.monotonic()
                while samples and now - samples[0][0] >= self._PEAK_HOLD:
                    samples.popleft()
                if samples:
                    # Never interleave silent player callbacks with mixer audio.
                    if (level or 0.) <= .001 or any(value > .001 for _, value in samples):
                        self._updated, self._level = samples[-1]
                        self._pending.extend(samples)
                        samples.clear()
                        self._condition.wait(self._CALLBACK_TIMEOUT)
                        continue
                    samples.clear()
                if level is not None or samples is None:
                    self._level, self._updated = level or 0.0, now
                if meters:
                    if level is not None:
                        self._pending.append((now, level))
                    if samples is None:
                        self._condition.wait(self._INTERVAL)
                    else:
                        # A stream of silent callbacks must not double the
                        # mixer polling rate while it supplies the waveform.
                        self._condition.wait_for(monitor_resumed, self._INTERVAL)
                else:
                    if samples is None:
                        self._pending.clear()
                    self._condition.wait(max(0, next_scan-now))

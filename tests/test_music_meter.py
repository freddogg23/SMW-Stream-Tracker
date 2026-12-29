"""Exercise level selection and worker shutdown without touching any audio devices."""
from types import SimpleNamespace
import queue
import sys
import threading
import time
import unittest
from unittest.mock import Mock, call, patch

import smw_music_meter as meter
import smw_mixer_events as events


def peak(value):
    return SimpleNamespace(GetPeakValue=lambda: value)


def process(pid, name):
    return SimpleNamespace(pid=pid, name=lambda: name)


class MeterSourceTests(unittest.TestCase):
    def test_saved_tokens_and_player_priority(self):
        self.assertEqual(meter._target(0, "application|4KCaptureUtility.EXE"),
                         ("application", "4kcaptureutility.exe"))
        self.assertEqual(meter._target(0, "USB   Capture|Windows WASAPI|input"),
                         ("input", "usb capture"))
        self.assertEqual(meter._target(42, "application|game.exe"), ("player", 42))
        for invalid in (None, "", "application|", "speakers|windows wasapi|loopback", "input"):
            self.assertIsNone(meter._target(0, invalid))
        self.assertIsNone(meter._target(-1, "application|game.exe"))

    def test_render_sessions_on_multiple_devices(self):
        audio = Mock()
        devices = audio.AudioUtilities.GetDeviceEnumerator.return_value.EnumAudioEndpoints.return_value
        root = process(42, "tracker.exe")
        processes = {42: root, 43: process(43, "msedgewebview2.exe"), 44: process(44, "chrome.exe"),
                     45: process(45, "msedgewebview2.exe"), 46: process(46, "TRACKER.EXE")}
        root.children = Mock(return_value=[processes[43], processes[44]])
        endpoints = []
        for entries in ([(0, 1), (42, .2), (44, .9)], [(43, .6), (45, 1), (46, .8), (42, 1)]):
            controls = []
            for pid, level in entries:
                control = Mock()
                session = control.QueryInterface.return_value
                session.GetProcessId.return_value = pid
                session.GetState.return_value = 2 if pid == 42 and level == 1 else 1
                session.QueryInterface.return_value = peak(level)
                controls.append(control)
            endpoint = Mock()
            manager = endpoint.Activate.return_value.QueryInterface.return_value
            sessions = manager.GetSessionEnumerator.return_value
            sessions.GetCount.return_value = len(controls)
            sessions.GetSession.side_effect = controls.__getitem__
            endpoints.append(endpoint)
        devices.GetCount.return_value = len(endpoints)
        devices.Item.side_effect = endpoints.__getitem__
        player = meter._discover(("player", 42), audio, processes.__getitem__, 1)
        root.children.assert_called_once_with(recursive=True)
        self.assertEqual([p.GetPeakValue() for p in player], [.2, .6])
        app = meter._discover(("application", "tracker.exe"), audio, processes.__getitem__, 1)
        self.assertEqual(meter._peak(app), .8)
        for endpoint in endpoints:
            endpoint.Activate.assert_called_with(audio.IAudioSessionManager2._iid_, 1, None)

    def test_only_exact_unambiguous_capture_input_is_eligible(self):
        audio = Mock()
        mic, card = Mock(FriendlyName="Mic"), Mock(FriendlyName="USB  Audio")
        card._dev.Activate.return_value.QueryInterface.return_value = peak(.75)
        devices = audio.AudioUtilities.GetAllDevices
        for inputs, expected in (([mic], 0), ([mic, card, card], 0), ([mic, card], .75)):
            devices.return_value = inputs
            meters = meter._discover(("input", "usb audio"), audio, None, 2)
            self.assertEqual(meter._peak(meters), expected)
        devices.assert_called_with(audio.EDataFlow.eCapture.value, audio.DEVICE_STATE.ACTIVE.value)
        mic._dev.Activate.assert_not_called()
        audio.AudioUtilities.GetMicrophone.assert_not_called()
        card._dev.Activate.assert_called_once_with(audio.IAudioMeterInformation._iid_, 2, None)

    def test_silent_invalid_and_disconnected_levels(self):
        bad = Mock()
        bad.GetPeakValue.side_effect = OSError("disconnected")
        self.assertEqual(meter._peak([]), 0)
        self.assertEqual(meter._peak([bad, peak(-1), peak(float("nan")), peak(float("inf"))]), 0)
        self.assertEqual(meter._peak([bad, peak(.25), peak(1.2)]), 1)


class PlaybackLabelTests(unittest.TestCase):
    title = "SMW Stream Tracker"
    icon = r"C:\Tracker\SMWStreamTracker.exe"

    def playback(self, pid, state=1, name="", icon=""):
        session = Mock()
        session.GetProcessId.return_value = pid
        session.GetState.return_value = state
        session.GetDisplayName.return_value = name
        session.GetIconPath.return_value = icon
        return session

    def test_only_live_tracker_helpers_and_their_webviews_are_owned(self):
        player, stopped = Mock(pid=2), Mock(pid=3)
        player.poll.return_value = None
        stopped.poll.return_value = 0
        root = Mock()
        root.children.return_value = [process(4, "msedgewebview2.EXE"),
                                      process(5, "browser.exe"), process(6, "webview2.exe")]
        lookup = Mock(return_value=root)
        with patch.object(meter.os, "getpid", return_value=1):
            owned = meter._tracker_pids((player, stopped, None), lookup)
        self.assertEqual(owned, {1, 2, 4, 6})
        lookup.assert_called_once_with(2)
        root.children.assert_called_once_with(recursive=True)

    def test_rename_active_and_idle_on_all_outputs_without_changing_audio(self):
        main, radio = self.playback(1, 0), self.playback(4, name="Microsoft Edge WebView2")
        expired, other, system = self.playback(4, 2), self.playback(5), self.playback(0)
        already = self.playback(4, name=self.title, icon=self.icon)
        broken = Mock()
        broken.GetProcessId.side_effect = OSError("disconnected")
        audio = Mock()
        enum = audio.AudioUtilities.GetDeviceEnumerator.return_value.EnumAudioEndpoints
        devices = enum.return_value
        devices.GetCount.return_value = 3
        speaker, headset = Mock(), Mock()
        devices.Item.side_effect = [speaker, OSError("unplugged"), headset]
        for endpoint, controls in [(speaker, [main, expired, other, system]),
                                   (headset, [broken, radio, already])]:
            sessions = endpoint.Activate.return_value.QueryInterface.return_value.GetSessionEnumerator.return_value
            sessions.GetCount.return_value = len(controls)
            sessions.GetSession.side_effect = lambda i, rows=controls: SimpleNamespace(
                QueryInterface=lambda _: rows[i])
        meter._label_sessions(meter._render_sessions(audio, 1), {1, 4}, self.title, self.icon)
        enum.assert_called_once_with(audio.EDataFlow.eRender.value, audio.DEVICE_STATE.ACTIVE.value)
        for session in (main, radio):
            self.assertEqual(session.method_calls, [
                call.GetProcessId(), call.GetState(), call.GetDisplayName(),
                call.SetDisplayName(self.title, None), call.GetIconPath(), call.SetIconPath(self.icon, None)])
        for session in (expired, other, system, already, broken):
            session.SetDisplayName.assert_not_called()
            session.SetIconPath.assert_not_called()

    def test_rescan_after_restart_and_audio_service_failure(self):
        pending = Mock()
        pending.empty.return_value = True
        pending.get.side_effect = [queue.Empty, queue.Empty, None]
        com, processes = Mock(), Mock()
        old, new = Mock(pid=11), Mock(pid=22)
        old.poll.return_value = new.poll.return_value = None
        helpers = Mock(side_effect=[(old,), (None,), (new,)])
        processes.Process.return_value.children.return_value = []
        first, stale, last = self.playback(11), self.playback(11), self.playback(22)
        with patch.dict("sys.modules", {"comtypes": com, "psutil": processes, "pycaw": Mock()}), \
             patch.object(meter, "time", Mock(monotonic=Mock(side_effect=range(0, 90, 3)))), \
             patch.object(meter, "windows_parent_lookup", side_effect=OSError), \
             patch.object(meter, "_render_sessions", side_effect=[
                 [first], OSError("service restarting"), [stale, last]]):
            meter._watch_playback(pending, helpers, self.title, self.icon)
        first.SetDisplayName.assert_called_once_with(self.title, None)
        stale.SetDisplayName.assert_not_called()
        last.SetDisplayName.assert_called_once_with(self.title, None)
        com.CoInitializeEx.assert_called_once_with(com.COINIT_MULTITHREADED)
        com.CoUninitialize.assert_called_once_with()

    def test_notification_labels_a_new_session_before_next_scan(self):
        helper = Mock(pid=2)
        helper.poll.return_value = None
        com, processes = Mock(COMObject=object), Mock()
        processes.Process.side_effect = {
            4: process(4, "msedgewebview2.exe"), 5: process(5, "WebView2.exe"),
            7: process(7, "msedgewebview2.exe"), 8: process(8, "teams.exe"),
        }.__getitem__
        radio, foreign = self.playback(4, 0), self.playback(7)
        pending = queue.SimpleQueue()
        pending.put(foreign)
        pending.put(radio)
        pending.put(None)
        parent = {4: 5, 5: 2, 7: 8}.__getitem__
        with patch.dict("sys.modules", {"comtypes": com, "psutil": processes, "pycaw": Mock()}), \
             patch.object(meter, "windows_parent_lookup", return_value=parent), \
             patch.object(meter, "_tracker_pids", return_value={2}), \
             patch.object(meter, "_render_sessions", return_value=[]) as scan:
            meter._watch_playback(pending, lambda: (helper,), self.title, self.icon)
        scan.assert_called_once()
        radio.SetDisplayName.assert_called_once_with(self.title, None)
        radio.SetIconPath.assert_called_once_with(self.icon, None)
        foreign.SetDisplayName.assert_not_called()
        foreign.SetIconPath.assert_not_called()

    def test_notifications_are_primed_once_per_device_then_released(self):
        audio, pending, output = Mock(), queue.SimpleQueue(), Mock()
        events_api = events.SessionNotifications(SimpleNamespace(COMObject=object), audio, pending)
        devices = audio.AudioUtilities.GetDeviceEnumerator.return_value.EnumAudioEndpoints.return_value
        devices.GetCount.side_effect = [1, 1, 0]
        devices.Item.return_value = output
        output.GetId.return_value = "headphones"
        manager = output.Activate.return_value.QueryInterface.return_value
        manager.GetSessionEnumerator.return_value.GetCount.return_value = 0
        for _ in range(2):
            self.assertEqual(list(meter._render_sessions(audio, 1, events_api)), [])
        manager.RegisterSessionNotification.assert_called_once_with(events_api.callback)
        self.assertEqual(manager.mock_calls[:3], [
            call.RegisterSessionNotification(events_api.callback),
            call.GetSessionEnumerator(), call.GetSessionEnumerator().GetCount()])
        new = Mock()
        events_api.callback.OnSessionCreated(new)
        self.assertIs(pending.get_nowait(), new.QueryInterface.return_value)
        new.QueryInterface.assert_called_once_with(audio.IAudioSessionControl2)
        self.assertEqual(list(meter._render_sessions(audio, 1, events_api)), [])
        manager.UnregisterSessionNotification.assert_called_once_with(events_api.callback)
        self.assertFalse(events_api.managers)

    def test_exited_helpers_cycles_and_unrelated_processes_are_ignored(self):
        exited = Mock(pid=123)
        exited.poll.return_value = 0
        other = Mock(pid=124)
        other.poll.return_value = None
        lookup = lambda pid: process(pid, "msedgewebview2.exe")
        self.assertFalse(events.owns_session(123, (exited,), lookup, lambda pid: 0))
        self.assertFalse(events.owns_session(123, (other,), lookup, lambda pid: pid))
        self.assertFalse(events.owns_session(123, (other,), lookup, lambda pid: None))
        self.assertFalse(events.owns_session(0, (other,), lookup, lambda pid: 124))

    @unittest.skipUnless(sys.platform == "win32", "Windows process API")
    def test_parent_lookup_matches_current_process(self):
        self.assertEqual(events.windows_parent_lookup()(meter.os.getpid()), meter.os.getppid())

    def test_worker_lifetime_follows_main_window(self):
        started, finished = threading.Event(), threading.Event()

        def watch(pending, *args):
            started.set()
            if pending.get(timeout=2) is None:
                finished.set()

        with patch.dict("sys.modules", {"comtypes": Mock()}), \
             patch.object(meter.sys, "platform", "win32"), patch.object(meter, "_watch_playback", watch):
            with meter.tracker_audio_labels(lambda: (), self.title, self.icon):
                self.assertTrue(started.wait(1))
            self.assertTrue(finished.wait(1))
        with patch.object(meter.sys, "platform", "linux"), patch.object(meter, "_watch_playback") as run:
            with meter.tracker_audio_labels(lambda: (), self.title, self.icon):
                pass
            run.assert_not_called()


class MeterPeakTests(unittest.TestCase):
    def poll(self, samples, after_sample):
        """Step the real polling loop synchronously, with a synthetic meter and clock."""
        levels = meter.MusicMeter()
        levels._thread = threading.current_thread()
        levels.select(player_pid=42)
        source = Mock()
        source.GetPeakValue.side_effect = samples
        clock = Mock(return_value=10.)

        def advance(timeout):
            self.assertAlmostEqual(timeout, 1 / 120)
            count = source.GetPeakValue.call_count
            after_sample(count, levels, clock)
            if count == len(samples):
                levels.close()
            clock.return_value += timeout

        with patch.object(meter, "time", monotonic=clock), patch.object(levels._condition, "wait", advance):
            levels._poll(lambda target: [source])
        self.assertEqual(source.GetPeakValue.call_count, len(samples))

    def test_frame_consumes_each_measurement_once_in_order(self):
        readings = [.2, .95, .4, 0., .3]
        observed = []

        def check(count, levels, clock):
            now = clock.return_value
            observed.append((now, readings[count-1]))
            if count == 4:
                # The last poll finished after this frame started.
                frame = observed[2][0]
                self.assertEqual(levels.read_samples(frame), observed[:3])
                self.assertEqual(levels.read_samples(frame), [])
            if count == 5:
                self.assertEqual(levels.read_samples(now), observed[3:])
                self.assertEqual(levels.read_samples(now), [])
                self.assertEqual(levels.read(), .3)
                self.assertEqual(levels.read_samples(now), [])

        self.poll(readings, check)

    def test_no_synthetic_silence_for_missing_or_failed_polls(self):
        self.assertEqual(meter.MusicMeter().read_samples(10.), [])

        def check(count, levels, clock):
            now = clock.return_value
            self.assertEqual(levels.read_samples(now), [(now, 0.)] if count == 3 else [])

        self.poll([OSError(), float("nan"), 0., float("inf")], check)

    def test_waveform_expires_peaks_before_the_latest_level_expires(self):
        observed = []

        def check(count, levels, clock):
            now = clock.return_value
            observed.append((now, .2))
            if count == 12:
                self.assertEqual(levels.read_samples(now), observed[-10:])
            if count == 13:
                clock.return_value += .09
                self.assertEqual(levels.read_samples(clock.return_value), [])
                self.assertEqual(levels.read(), .2)

        self.poll([.2]*13, check)

    def test_short_transient_is_consumed_once_between_ui_frames(self):
        def check(count, levels, clock):
            if count == 1:
                self.assertEqual(levels.read(), .2)
            if count == 4:
                self.assertEqual(levels.read(), .95)
                self.assertEqual(levels.read(), .1)
            if count == 5:
                self.assertEqual(levels.read(), .3)

        self.poll([.2, .95, .4, .1, .3], check)

    def test_ui_stall_skips_old_peak_but_keeps_more_recent_transient(self):
        def check(count, levels, clock):
            if count == 12:
                self.assertEqual(levels.read(), .7)
                self.assertEqual(levels.read(), .1)
                clock.return_value += .09
                self.assertEqual(levels.read(), .1)
                clock.return_value += .04
                self.assertEqual(levels.read(), 0)

        self.poll([1., .2, .7] + [.1]*9, check)

    def test_unread_peak_is_dropped_on_hide_switch_and_close(self):
        for action in ("hide", "switch", "close"):
            def check(count, levels, clock):
                if count == 2:
                    if action == "close":
                        levels.close()
                    else:
                        levels.select(player_pid=0 if action == "hide" else 43)
                    self.assertEqual(levels.read_samples(clock.return_value), [])
                    self.assertEqual(levels.read(), 0)

            with self.subTest(action=action):
                self.poll([1., .2], check)


class PlayerMonitorTests(unittest.TestCase):
    def setUp(self):
        self.levels = meter.MusicMeter()
        self.capture = Mock()
        self.monitor = self.capture.return_value
        self.capture.is_supported.return_value = True
        self.discover = Mock(return_value=[peak(.75)])
        module = SimpleNamespace(ProcessAudioCapture=self.capture)
        self.enterContext(patch.dict(sys.modules, {"process_audio_capture": module}))

    def emit(self, db):
        self.capture.call_args.kwargs["level_callback"](db)

    def step(self, steps, *, player_pid=42, source=""):
        """Drive one worker with a deterministic clock and no real audio APIs."""
        levels = self.levels
        levels._thread = threading.current_thread()
        levels.select(player_pid=player_pid, source=source)
        clock = Mock(return_value=10.)
        observed = []

        def advance(timeout):
            now = clock.return_value
            observed.append(levels.read_samples(now))
            if len(observed) > len(steps):
                levels.close()
                return
            clock.return_value += timeout
            for value in steps[len(observed)-1]:
                self.emit(value)

        def fallback_wait(resumed, timeout):
            self.assertFalse(resumed())
            self.assertAlmostEqual(timeout, 1 / 120)
            advance(timeout)
            if not levels._closed:
                values = steps[len(observed)-1]
                self.assertEqual(resumed(), any(v is not None and v > -60 for v in values))

        with (patch.object(meter, "time", monotonic=clock),
              patch.object(levels._condition, "wait", advance),
              patch.object(levels._condition, "wait_for", fallback_wait)):
            levels._poll(self.discover, meter._player_monitor)
        return observed

    def test_player_only_linear_peaks_with_original_times_and_no_wav(self):
        def start():
            self.emit(-20.)
            meter.time.monotonic.return_value += .01
            self.emit(+3.)

        self.monitor.start.side_effect = start
        readings = self.step([[-40.]])
        self.assertEqual(self.capture.call_args.kwargs["pid"], 42)
        self.assertIsNone(self.capture.call_args.kwargs["output_path"])
        self.assertEqual(readings[0], [(10., .1), (10.01, 1.)])
        self.assertEqual(readings[1][0][1], .01)
        self.discover.assert_not_called()
        self.monitor.stop.assert_called_once_with()

    def test_silent_or_missing_player_levels_fall_back_then_recover(self):
        readings = self.step([[-20.], [], [float("nan"), None], [-90.], [-40.]])
        self.assertEqual([[v for _, v in batch] for batch in readings],
                         [[.75], [.1], [.75], [.75], [.75], [.01]])
        self.discover.assert_called_once_with(("player", 42))

    def test_silent_meter_preserves_valid_quiet_monitor_readings(self):
        self.discover.return_value = [peak(0.)]
        self.monitor.start.side_effect = lambda: self.emit(-80.)
        self.assertEqual(self.step([]), [[(10., .0001)]])

    def test_callback_gap_without_a_mixer_neither_replays_nor_clears_latest_level(self):
        self.discover.return_value = []
        self.monitor.start.side_effect = lambda: self.emit(-20.)
        levels = self.levels
        levels._thread = threading.current_thread()
        levels.select(player_pid=42)
        clock = Mock(return_value=10.)

        def advance(timeout):
            now = clock.return_value
            if now == 10.:
                self.assertEqual(levels.read_samples(now), [(10., .1)])
                clock.return_value += timeout
                return
            self.assertEqual(levels.read_samples(now), [])
            self.assertEqual(levels.read(), .1)
            clock.return_value += .12
            self.assertEqual(levels.read(), 0.)
            levels.close()

        with patch.object(meter, "time", monotonic=clock), patch.object(levels._condition, "wait", advance):
            levels._poll(self.discover, meter._player_monitor)

    def test_start_failure_stops_monitor_and_drops_its_inflight_levels(self):
        def fail():
            self.emit(0.)
            raise OSError("monitor unavailable")

        self.monitor.start.side_effect = fail
        self.assertEqual(self.step([]), [[(10., .75)]])
        self.monitor.stop.assert_called_once_with()

    def test_unsupported_player_uses_mixer(self):
        self.capture.is_supported.return_value = False
        self.assertEqual(self.step([]), [[(10., .75)]])
        self.capture.assert_not_called()

    def test_application_and_input_never_start_a_player_monitor(self):
        for source in ("application|game.exe", "USB Capture|Windows WASAPI|input"):
            self.levels = meter.MusicMeter()
            with self.subTest(source=source):
                self.assertEqual(self.step([], player_pid=0, source=source), [[(10., .75)]])
        self.capture.is_supported.assert_not_called()
        self.capture.assert_not_called()

    def test_switch_hide_and_close_stop_worker_monitors_and_ignore_late_callbacks(self):
        levels = self.levels
        self.discover.return_value = []
        levels._run = lambda: levels._poll(self.discover, meter._player_monitor)
        started, stopped = queue.Queue(), queue.Queue()

        def create(*, pid, output_path, level_callback):
            return SimpleNamespace(start=lambda: started.put((pid, level_callback, threading.current_thread())),
                                   stop=lambda: stopped.put(pid))

        self.capture.side_effect = create
        levels.select(player_pid=42)
        try:
            pid, old, worker = started.get(timeout=2)
            self.assertEqual(pid, 42)
            self.assertIs(worker, levels._thread)
            levels.select(player_pid=43)
            self.assertEqual(stopped.get(timeout=2), 42)
            self.assertEqual(started.get(timeout=2)[0], 43)
            levels.select()
            self.assertEqual(stopped.get(timeout=2), 43)
            levels.select(player_pid=42)
            _, current, _ = started.get(timeout=2)
            old(0.)
            current(-20.)
            end = time.monotonic()+1
            readings = []
            while not readings and time.monotonic() < end:
                readings = levels.read_samples(time.monotonic())
                time.sleep(.005)
            self.assertEqual([level for _, level in readings], [.1])
        finally:
            levels.close()
            levels._thread.join(2)
        self.assertFalse(levels._thread.is_alive())
        self.assertEqual(stopped.get(timeout=2), 42)
        current(0.)
        self.assertEqual(levels.read_samples(time.monotonic()), [])


class MeterWorkerTests(unittest.TestCase):
    def setUp(self):
        self.levels = meter.MusicMeter()
        self.discover = Mock()
        self.levels._run = lambda: self.levels._poll(self.discover)
        self.addCleanup(self.stop)

    def stop(self):
        self.levels.close()
        worker = self.levels._thread
        if worker:
            worker.join(2)
            self.assertFalse(worker.is_alive())

    def wait_level(self, value):
        end = time.monotonic()+2
        while self.levels.read() != value and time.monotonic() < end:
            time.sleep(.005)
        self.assertEqual(self.levels.read(), value)

    def test_reuses_meters_resets_on_hide_and_expires_stale_samples(self):
        value = Mock()
        value.GetPeakValue.return_value = .75
        self.discover.return_value = [value]
        self.levels.select()
        self.assertIsNone(self.levels._thread)
        self.levels.select(source="application|game.exe")
        self.wait_level(.75)
        self.levels.select(source="application|game.exe")
        value.GetPeakValue.return_value = .5
        self.wait_level(.5)
        self.discover.assert_called_once_with(("application", "game.exe"))
        with self.levels._condition, patch.object(meter, "time", monotonic=lambda: time.monotonic()+5):
            self.assertEqual(self.levels.read(), 0)
        self.levels.select()
        self.assertEqual(self.levels.read(), 0)
        self.levels.select(source="application|game.exe")
        self.wait_level(.5)
        self.assertEqual(self.discover.call_count, 2)
        self.levels.close()
        self.levels.select(player_pid=123)
        self.assertEqual(self.levels.read(), 0)

    def test_hiding_during_session_discovery_skips_the_old_meter(self):
        entered, resume = threading.Event(), threading.Event()
        self.addCleanup(resume.set)
        old = Mock()

        def discover(target):
            if target == ("player", 42):
                entered.set()
                resume.wait(2)
                return [old]
            return [peak(.25)]

        self.discover.side_effect = discover
        self.levels.select(player_pid=42)
        self.assertTrue(entered.wait(2))
        self.levels.select()
        self.levels.select(player_pid=43)
        resume.set()
        self.wait_level(.25)
        old.GetPeakValue.assert_not_called()

    def test_old_inflight_peak_cannot_overwrite_a_new_source(self):
        entered, resume, next_source = threading.Event(), threading.Event(), threading.Event()
        self.addCleanup(resume.set)

        def stalled():
            entered.set()
            resume.wait(2)
            return 1.

        def discover(target):
            if target == ("player", 42):
                return [SimpleNamespace(GetPeakValue=stalled)]
            next_source.set()
            raise OSError("unavailable")

        self.discover.side_effect = discover
        self.levels.select(player_pid=42)
        self.assertTrue(entered.wait(2))
        self.levels.select(source="application|other.exe")
        self.assertEqual(self.levels.read(), 0)
        resume.set()
        self.assertTrue(next_source.wait(2))
        self.assertEqual(self.levels.read(), 0)

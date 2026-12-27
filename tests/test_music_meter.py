"""Exercise level selection and worker shutdown without touching any audio devices."""
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import Mock, patch

import smw_music_meter as meter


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

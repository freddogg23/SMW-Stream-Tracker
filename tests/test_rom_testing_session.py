"""Synthetic tracker events only. Never ask Windows for a real window or hotkey."""
from pathlib import Path
import queue
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

from PIL import Image

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom
import smw_test_session as session


class TestRunMeasurements(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", self.root))
        source = self.root / "Test ROM.smc"
        source.write_bytes(b"A" * 32768)
        self.game = rom.TestLibrary(self.root).add(source)
        self.config = dict(tracker.DEFAULT_CONFIG, output_folder=str(self.root / "obs"),
                           selected_platform="FXPAK Pro")
        self.worker = tracker.TrackerWorker(self.config, queue.Queue())
        self.worker.current_hack_record = self.game
        self.worker.previous_rom_path = self.game["filename"]
        self.worker.current_rom_key = "fixture"
        self.worker.current_time_key = "fixture-a"
        self.worker.active_save_slot = 0
        self.worker.game_started = True
        self.worker.level_id = 0x29
        self.worker.level_waiting_for_start = False
        self.worker.level_auto_tracking_armed = True
        self.worker.send_livesplit_command = Mock()
        self.worker.save_current_death_count = Mock()
        self.worker.save_current_level_progress = Mock()
        self.worker.append_streamerbot_level_event = Mock()
        self.worker.update_title_files = Mock()
        self.worker.update_death_file = Mock()
        self.app = SimpleNamespace(config=self.config, worker=self.worker, connection_is_connected=True,
                                   root=Mock(), _report_test_issue=Mock())
        session.select(self.worker, self.root, self.game)

    def sample(self, seconds=.1, room=0x1AB):
        self.worker.test_session.sample(self.worker, time.monotonic(), seconds, seconds, room)

    def flush(self):
        session.checkpoint(self.worker)
        while not self.worker.event_queue.empty():
            event = self.worker.event_queue.get()
            if event.get("type") == "test_session_save":
                event["session"].persist()
        return session.stats(self.root, self.game)

    def test_worker_counts_only_new_gameplay_with_restored_timer_and_confirmed_deaths(self):
        w = self.worker
        w.refresh_current_hack_metadata()
        self.assertEqual(w.current_hack_record["id"], self.game["id"])
        w.game_elapsed = 7100
        w.death_count = 50
        state = dict(mode=tracker.LEVEL_MODE, level_number=0x1AB, translevel=0x29, save_slot=0,
                     player_state=0, paused=0, exits=7, level_end_timer=0, joypad=0, joypad_axlr=0)
        w.update_timers_from_state(state, 0.25, time.monotonic())
        self.assertTrue(w.record_death("test"))
        self.assertFalse(w.record_death("test"))
        w.timers_paused = True
        w.update_timers_from_state(state, 0.5, time.monotonic())
        w.send_level_completion_event("test")
        w.send_level_completion_event("test")
        result, = self.flush()
        self.assertAlmostEqual(result["elapsed"], .25)
        self.assertEqual(result["deaths"], 1)
        self.assertEqual(result["sessions"], 1)
        self.assertEqual(result["levels"]["105"], dict(deaths=1, elapsed=.25, clears=1))
        self.assertEqual(self.flush(), [result])
        data = session.context(self.app, self.game)
        self.assertEqual((data["level"], data["room"], data["level_deaths"]), ("105", "1AB", 1))

    def test_best_finished_time_and_peak_exits_survive_a_timer_reset(self):
        self.worker.displayed_exit_count = 12
        self.sample(50)
        self.worker.game_elapsed = 50
        self.worker.game_finished = True
        self.sample(0)
        self.worker.displayed_exit_count = 0
        self.worker.game_elapsed = 0
        self.worker.game_finished = False
        self.sample(4)
        row, = self.flush()
        self.assertEqual((row["elapsed"], row["exits"], row["best_time"]), (54, 12, 50))

    def test_reloads_and_different_revisions_group_only_by_matching_content(self):
        self.sample(1)
        session.select(self.worker, self.root, None)
        session.select(self.worker, self.root, self.game)
        self.sample(2)
        new = dict(self.game, sha256="b" * 64)
        session.select(self.worker, self.root, new)
        self.worker.current_hack_record = new
        self.sample(9)
        results = {row["sha256"]: row for row in self.flush()}
        self.assertEqual(len(results), 2)
        self.assertEqual(results[self.game["sha256"]]["elapsed"], 3)
        self.assertEqual(results[self.game["sha256"]]["sessions"], 2)
        self.assertEqual(results[new["sha256"]]["elapsed"], 9)
        self.assertFalse(session.context(self.app, self.game)["active"])
        self.assertTrue(session.context(self.app, new)["active"])
        self.assertFalse(session.stats(self.root, dict(new, id="1" * 64)))

    def test_missing_or_damaged_data_cannot_shadow_valid_stats(self):
        self.assertEqual(self.flush(), [])
        self.sample()
        expected = self.flush()
        (self.worker.test_session.file.parent / "broken.json").write_text("{")
        self.assertEqual(session.stats(self.root, self.game), expected)
        self.assertEqual(session.stats(self.root, dict(self.game, id="../x")), [])

    def test_detach_and_non_test_games_do_not_claim_live_context(self):
        self.sample()
        self.assertEqual(session.active_game(self.app), self.game)
        session.checkpoint(self.worker, detach=True)
        self.assertIsNone(session.active_game(self.app))
        self.sample()
        self.app.connection_is_connected = False
        self.assertIsNone(session.active_game(self.app))
        self.app.connection_is_connected = True
        session.select(self.worker, self.root, {"title": "Other"})
        self.assertIsNone(session.active_game(self.app))
        self.assertFalse(session.context(self.app, self.game)["active"])

    def test_shortcut_expires_with_its_session(self):
        with patch.object(session, "_windows_shortcut"):
            shortcut = session.Shortcut(self.app)
            self.assertIsNone(shortcut._focused(None))
            self.sample()
            shortcut.poll()
            self.assertEqual(shortcut._focused(None), "break")
            shortcut.poll()
            self.app._report_test_issue.assert_called_once_with(self.game)
            shortcut.request.set()
            session.select(self.worker, self.root, None)
            shortcut.poll()
            self.app._report_test_issue.assert_called_once()
            self.assertTrue(shortcut.stop_event.is_set())
            self.assertFalse(shortcut.request.is_set())

    def test_capture_never_falls_back_to_desktop(self):
        self.assertFalse(session._projector("OBS Studio - Profile: Projector"))
        self.assertFalse(session._projector("OBS 32.1 - Scenes: Fullscreen Projector"))
        self.assertTrue(session._projector("Fullscreen Projector (Program)"))
        self.assertTrue(session._projector("Windowed Projector (Source) - Console"))
        with patch.object(session, "_capture_window", return_value=None) as find, \
             patch("PIL.ImageGrab.grab") as grab, patch.object(session.os, "name", "nt"):
            self.sample()
            self.assertIsNone(session.capture(self.app))
            grab.assert_not_called()
            find.return_value = 1234
            grab.return_value = Image.new("RGB", (20, 20))
            self.assertIsNone(session.capture(self.app))
            grab.return_value.putpixel((0, 0), (20, 0, 0))
            self.assertIs(session.capture(self.app), grab.return_value)
            grab.assert_called_with(window=1234)

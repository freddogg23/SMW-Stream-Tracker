"""Replay complete WRAM reads through reconciliation, timers and saved deaths."""
import importlib.util
from pathlib import Path
import queue
import sys
import tempfile
import unittest
from unittest import mock


class LevelDeathTrackingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / (
            "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
        )
        spec = importlib.util.spec_from_file_location("level_death_tracker", path)
        cls.tracker = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.tracker
        spec.loader.exec_module(cls.tracker)

    def setUp(self):
        t = self.tracker
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.multiple(
            t,
            DEATH_SAVE_FILE=folder / "deaths.json",
            LEVEL_PROGRESS_SAVE_FILE=folder / "levels.json",
            TIMER_SAVE_FILE=folder / "times.json",
            STATISTICS_RECONCILIATION_LOG_FILE=folder / "reconciliation.log",
        ))
        self.folder = folder
        self.worker = w = t.TrackerWorker(
            dict(t.DEFAULT_CONFIG, output_folder=str(folder), selected_platform="MiSTer"),
            queue.Queue(),
        )
        w.send_livesplit_command = lambda *_args, **_kwargs: True
        w.log = lambda *_args, **_kwargs: None
        w.current_rom_key = "testrom"
        w.game_started = True
        w.level_id = 0x1D
        w.level_auto_tracking_armed = True
        w.level_waiting_for_start = False
        w.select_save_slot(0)
        self.now = 10.0
        self.sample(3)

    def sample(self, count=1, *, action=0, late=None, lock=0, mode=0x14,
               lives=5, level=0x1D, room=0x105, pipe=0, direction=0,
               end=0, slot=0):
        t = self.tracker
        ram = bytearray(t.LIVE_STATE_SIZE)
        base = int(t.LIVE_STATE_BASE_ADDRESS, 16)
        for address, value in (
            (t.GAME_MODE_ADDRESS, mode), (t.PLAYER_STATE_ADDRESS, action),
            (t.SPRITE_LOCK_ADDRESS, lock), (t.PLAYER_LIVES_ADDRESS, lives),
            (t.SAVE_SLOT_ADDRESS, slot), (t.TRANSLEVEL_ADDRESS, level),
            (t.PIPE_TIMER_ADDRESS, pipe), (t.PIPE_ACTION_ADDRESS, direction),
            (t.LEVEL_END_TIMER_ADDRESS, end),
        ):
            ram[int(address, 16) - base] = value
        offset = int(t.LEVEL_NUMBER_ADDRESS, 16) - base
        ram[offset:offset + 2] = room.to_bytes(2, "little")

        def read_memory(_ws, address, size):
            if address == t.PLAYER_STATE_ADDRESS and late is not None:
                return bytes([late])
            offset = int(address, 16) - base
            return bytes(ram[offset:offset + size])

        w = self.worker
        w.read_memory = read_memory
        for _ in range(count):
            self.now += 0.1
            state = w.stabilize_live_state(w.read_game_state(None))
            if state is not None:
                w.update_timers_from_state(state, delta=0.1, now=self.now)

    def assert_counts(self, expected, prior=0):
        w = self.worker
        total = prior + expected
        self.assertEqual((w.level_death_count, w.death_count), (expected, total))
        self.assertEqual(w.get_saved_level_progress(w.level_id)[1], expected)
        self.assertEqual(w.load_saved_deaths().get(w.current_time_key, 0), total)
        self.assertEqual((self.folder / "level_deaths.txt").read_text(),
                         f"Level Deaths: {expected}")
        events = [e for e in w.event_queue.queue if e["type"] == "death_recorded"]
        self.assertEqual(len(events), expected)

    def test_repeated_level_22_retries_keep_previous_total(self):
        w = self.worker
        w.death_count = 3
        w.save_current_death_count()
        level = dict(level=0x22, room=0x22, lives=4)
        self.sample(2, action=5, mode=0x13, pipe=27, direction=5, **level)
        self.sample(2, action=5, pipe=14, direction=5, **level)
        self.sample(8, direction=5, **level)
        self.assert_counts(0, prior=3)
        # MiSTer retains pipe direction 5 during ordinary play. A poll may
        # straddle the death edge before the matching reads and $30 lock.
        for attempt, duration in enumerate((3, 3, 1), 1):
            self.sample(late=9, direction=5, **level)
            self.sample(duration, action=9, lock=48, direction=5, **level)
            self.sample(2, action=6, mode=0x0F, lock=48, **level)
            self.sample(5, action=5, mode=0x12, lock=48, pipe=28, direction=5, **level)
            self.sample(2, action=5, mode=0x13, pipe=27, direction=5, **level)
            self.sample(2, action=5, pipe=10, direction=5, **level)
            self.sample(8, direction=5, **level)
            self.assert_counts(attempt, prior=3)

    def test_late_lives_drop_between_recovery_and_next_death(self):
        self.sample(2, action=9, lock=1)
        self.sample(lives=4)
        self.sample(3, action=9, lock=1, lives=4)
        self.assert_counts(2)
        self.sample(3, lives=3)
        self.assert_counts(2)

    def test_death_on_first_confirmed_frame_of_new_level(self):
        self.sample(3, level=3, room=0x106, action=9, lock=1)
        self.assertEqual(self.worker.level_id, 3)
        self.assertEqual(self.worker.get_saved_level_progress(0x1D)[1], 0)
        self.assert_counts(1)

    def test_short_locked_death_and_reload_count_once(self):
        self.sample(action=9, lock=1)
        self.sample()
        self.assert_counts(1)
        self.sample(2, mode=0x10)
        self.sample(4)
        self.assert_counts(1)

    def test_stationary_pipe_direction_does_not_hide_repeated_deaths(self):
        self.sample(4, direction=1)
        for expected in range(1, 4):
            self.sample(3, direction=1, action=9)
            self.sample(4, direction=1)
            self.assert_counts(expected)

    def test_rapid_same_room_reloads_without_lives_or_animations(self):
        self.sample(2, mode=0x10)
        self.sample(2)
        self.sample(2, mode=0x10)
        self.sample(4)
        self.assert_counts(2)

    def test_rapid_locked_pulses_separated_by_one_verified_respawn(self):
        self.sample(3, direction=5)
        for expected in range(1, 4):
            self.sample(action=9, lock=48, direction=5)
            self.sample(direction=5)
            self.assert_counts(expected)

    def test_conservative_mode_still_requires_three_death_polls(self):
        self.worker.config["statistics_reconciliation_mode"] = "Conservative"
        self.sample(3, direction=5)
        self.sample(2, action=9, lock=48, direction=5)
        self.assert_counts(0)
        self.sample(action=9, lock=48, direction=5)
        self.assert_counts(1)

    def test_disagreement_is_not_a_respawn(self):
        self.sample(2, action=9, lock=1)
        self.sample(action=9, late=0)
        self.sample(2, action=9, lock=1)
        self.assert_counts(1)

    def test_transient_pipe_action_is_not_a_clean_baseline(self):
        self.sample(action=5, pipe=7)
        self.sample(action=9, lock=1, pipe=7)
        self.sample(4)
        self.assert_counts(0)

    def test_unlocked_pulse_needs_checkpoint_reload(self):
        self.sample(action=9)
        self.sample(2)
        self.assert_counts(0)
        self.sample(34, mode=0x10)
        self.sample(4, room=0x106)
        self.assert_counts(1)

    def test_unconfirmed_signals_and_active_transitions_do_not_count(self):
        for kwargs in (
            dict(late=0), dict(slot=1), dict(room=0x106), dict(end=1),
            dict(pipe=7), dict(direction=1),
        ):
            self.sample(action=9, lock=1, **kwargs)
            self.sample(4)
            self.assert_counts(0)
        self.sample(2, action=5, pipe=7)
        self.sample(action=9, lock=1, pipe=6)
        self.sample(action=9, lock=1, pipe=5)
        self.sample(2, mode=0x10)
        self.sample(4)
        self.assert_counts(0)

    def test_door_after_unlocked_pulse_does_not_count(self):
        self.sample(action=9)
        self.sample(2, action=0x0D)
        self.sample(2, mode=0x10)
        self.sample(4, room=0x106)
        self.assert_counts(0)

    def test_expired_pulse_does_not_turn_room_change_into_retry(self):
        self.sample(action=9)
        self.sample(65)
        self.sample(3, mode=0x10)
        self.sample(4, room=0x106)
        self.assert_counts(0)

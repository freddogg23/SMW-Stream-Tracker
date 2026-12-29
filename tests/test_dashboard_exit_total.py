import importlib.util
import json
from pathlib import Path
import queue
import sys
import time
import tkinter as tk
import unittest
from unittest.mock import Mock, call


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
)


def load_tracker_module():
    spec = importlib.util.spec_from_file_location(
        "smw_tracker_dashboard_exit_total_test",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class DashboardExitTotalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = load_tracker_module()

    def make_worker(self):
        events = queue.Queue()
        worker = self.tracker.TrackerWorker(
            dict(self.tracker.DEFAULT_CONFIG),
            events,
        )
        worker.update_title_files = lambda *_args, **_kwargs: None
        worker.log = lambda *_args, **_kwargs: None
        return worker, events

    def make_event_app(self):
        """Exercise real StringVar traces without a window, profile or device."""
        app = self.tracker.TrackerApp.__new__(self.tracker.TrackerApp)
        app.root = tk.Tcl()
        app.root.after = lambda *_: None
        app.config = {}
        app.main_ui_scale = 1
        app.event_queue = queue.Queue()
        app.stream_dashboard_room_number = None
        app.stream_dashboard_progress_structure = "exits"
        app.streamerbot_last_exit_count = None
        app.streamerbot_last_game_identity = None
        app.streamerbot_last_game_timer_running = False
        for name in ("exits", "game_timer", "level_timer", "game", "author", "difficulty",
                     "hack_type", "smwc_rating", "stream_dashboard_current_exit",
                     "stream_dashboard_progress"):
            setattr(app, name + "_var", tk.StringVar(app.root))
        app.appearance_var = tk.StringVar(app.root, "dark")
        app.stream_dashboard_timeline_canvas = Mock()
        app.stream_dashboard_timeline_canvas.winfo_width.return_value = 860
        app._timeline_marker_photo = Mock(return_value=None)
        app._format_ui_text = lambda fmt, **kwargs: fmt.format(**kwargs)
        app._translate_ui_text = str
        app._refresh_obs_widget_state = Mock()
        app._dispatch_streamerbot_event = Mock()
        app._handle_hot_potato_exits = Mock()
        app._refresh_non_smw_dashboard_mode = Mock()
        app._remember_last_launched_hack = Mock()
        app.game_toggle_button = Mock()
        app.level_toggle_button = Mock()
        app.both_toggle_button = Mock()
        for var in (app.exits_var, app.game_timer_var):
            token = var.trace_add("write", lambda *_: app._refresh_session_timeline())
            self.addCleanup(var.trace_remove, "write", token)
        return app

    def test_duplicate_samples_skip_redraws_without_losing_exit_events(self):
        app = self.make_event_app()
        for count, total in [(1, 8)] * 10 + [(1, 10), (2, 10), (4, 10), (4, 10)]:
            app.event_queue.put(dict(type="exits", completed=count, total=total, room_number=7))
        app.process_events()
        self.assertEqual(app.stream_dashboard_timeline_canvas.delete.call_count, 4)
        self.assertEqual(app.stream_dashboard_current_exit_var.get(), "4 / 10")
        self.assertEqual(app.stream_dashboard_progress_var.get(), "40%")
        self.assertEqual((app.obs_widget_completed_exits, app.obs_widget_total_exits), (4, 10))
        self.assertEqual(app._handle_hot_potato_exits.call_count, 14)
        self.assertEqual(app._dispatch_streamerbot_event.call_args_list, [
            call(kind, {"exitsGained": new - old, "previousExits": old, "currentExits": new})
            for old, new in ((1, 2), (2, 4))
            for kind in ("exit_collected", "level_completed")
        ])

    def test_room_number_updates_even_if_exit_count_is_unchanged(self):
        app = self.make_event_app()
        app.stream_dashboard_progress_structure = "rooms"
        for room, display in ((0x105, "105"), (0x106, "106"), ("262", "106"), (None, "—")):
            app.event_queue.put(dict(type="exits", completed=0, total="Unknown", room_number=room))
            app.process_events()
            self.assertEqual(app.stream_dashboard_current_exit_var.get(), display)
        self.assertEqual(app.stream_dashboard_timeline_canvas.delete.call_count, 3)
        self.assertIsNone(app.obs_widget_total_exits)

    def test_same_exit_text_after_challenge_handoff_uses_new_game(self):
        app = self.make_event_app()
        app.config.update(mario_kaizo_challenge_active=True, mario_kaizo_challenge_target_levels=20,
                          mario_kaizo_challenge_completed_levels=5,
                          mario_kaizo_challenge_playlist=[{"title": "Second", "catalog_key": "two"}])
        for title, key, expected in (("First", "one", "5 / 20"), ("Second", "two", "7 / 20")):
            app.event_queue.put(dict(type="game", title=title, catalog_key=key, completed=2, total=8))
            app.event_queue.put(dict(type="exits", completed=2, total=8))
            app.process_events()
            self.assertEqual(app.stream_dashboard_current_exit_var.get(), expected)

    def test_equal_timer_text_still_updates_running_state_and_streamerbot(self):
        app = self.make_event_app()
        level_writes = Mock()
        token = app.level_timer_var.trace_add("write", level_writes)
        self.addCleanup(app.level_timer_var.trace_remove, "write", token)
        for running, level in ((False, "00:05"), (True, "00:05"), (True, "00:06"), (False, "00:06")):
            app.event_queue.put(dict(type="timers", game="00:25", level=level,
                                     game_running=running, level_running=running))
        app.process_events()
        self.assertEqual(app.stream_dashboard_timeline_canvas.delete.call_count, 1)
        self.assertEqual(level_writes.call_count, 2)
        self.assertEqual(app.level_timer_var.get(), "00:06")
        self.assertEqual(app.game_timer_var.get(), "00:25")
        self.assertIn("Start Game Timer", app.game_toggle_button.configure.call_args.kwargs["text"])
        self.assertEqual(app._dispatch_streamerbot_event.call_args_list, [
            call("game_timer_started", {"gameTimerRunning": True, "levelTimerRunning": True}),
            call("game_timer_finished", {"gameTimerRunning": False, "levelTimerRunning": False}),
        ])

    def test_catalog_launch_command_carries_known_game_and_rom_path(self):
        worker, _events = self.make_worker()
        game = {
            "title": "Example Hack",
            "author": "Creator",
            "total_exits": 12,
        }

        worker.notify_catalog_launch(
            game,
            "/media/fat/games/SNES/Example Hack.sfc",
        )

        command = worker.command_queue.get_nowait()
        self.assertTrue(command.startswith("catalog_launch:"))
        payload = json.loads(command.split(":", 1)[1])
        self.assertEqual(payload["game"]["total_exits"], 12)
        self.assertEqual(
            payload["rom_path"],
            "/media/fat/games/SNES/Example Hack.sfc",
        )

        worker.command_queue.put(command)
        worker.reset_all_timers_for_new_rom = lambda: None
        worker.process_commands()
        self.assertEqual(
            worker.pending_catalog_launch_game["title"],
            "Example Hack",
        )
        self.assertEqual(
            worker.pending_catalog_launch_path,
            "/media/fat/games/SNES/Example Hack.sfc",
        )
        self.assertGreater(worker.pending_catalog_launch_at, 0.0)

    def test_matching_launch_path_keeps_dashboard_exit_denominator(self):
        worker, events = self.make_worker()
        worker.database = {}
        worker.previous_rom_path = "Example Hack.sfc"
        worker.pending_catalog_launch_game = {
            "title": "Example Hack",
            "author": "Creator",
            "total_exits": "12",
            "catalog_key": "SMWC:123",
        }
        worker.pending_catalog_launch_path = (
            "/media/fat/games/SNES/Example Hack.sfc"
        )
        worker.pending_catalog_launch_at = time.monotonic()

        worker.refresh_current_hack_metadata()

        self.assertTrue(worker.current_matched)
        self.assertEqual(worker.current_total, 12)
        game_event = events.get_nowait()
        self.assertEqual(game_event["type"], "game")
        self.assertEqual(game_event["total"], 12)
        self.assertEqual(game_event["title"], "Example Hack")

    def test_saved_smw_mapping_beats_same_named_non_smw_fallback(self):
        worker, events = self.make_worker()
        remote_path = (
            "/media/fat/games/SNES/SMW Stream Tracker/"
            "Super Little Miss A.D.D. World.sfc"
        )
        worker.config["selected_platform"] = "MiSTer"
        worker.config["platform_rom_mappings"] = {
            "MiSTer": {"smwc:32714": remote_path}
        }
        worker.hack_catalog = [
            {
                "catalog_key": "SMWC:32714",
                "smwc_id": "32714",
                "title": "Super Little Miss A.D.D. World",
                "author": "Creator",
                "total_exits": 9,
            }
        ]
        worker.database = {}
        worker.previous_rom_path = remote_path
        original_fallback = self.tracker.find_non_smw_rom_record
        self.tracker.find_non_smw_rom_record = lambda _path: {
            "title": "Super Little Miss A.D.D. World",
            "_non_smw_rom": True,
        }
        try:
            worker.refresh_current_hack_metadata()
        finally:
            self.tracker.find_non_smw_rom_record = original_fallback

        self.assertFalse(worker.generic_game_active)
        self.assertTrue(worker.current_matched)
        self.assertEqual(worker.current_total, 9)
        game_event = events.get_nowait()
        self.assertEqual(game_event["title"], "Super Little Miss A.D.D. World")
        self.assertNotIn("generic_game", game_event)

    def test_room_dashboard_uses_lunar_magic_room_number(self):
        self.assertEqual(
            self.tracker.dashboard_progress_metric_label("rooms"),
            "Room number",
        )
        self.assertEqual(
            self.tracker.dashboard_progress_metric_label("hybrid"),
            "Current exit",
        )
        self.assertEqual(
            self.tracker.dashboard_room_number_text(0x105),
            "105",
        )
        self.assertEqual(
            self.tracker.dashboard_room_number_text(None),
            "—",
        )

    def test_different_rom_does_not_reuse_pending_exit_total(self):
        worker, _events = self.make_worker()
        worker.pending_catalog_launch_game = {
            "title": "Expected Hack",
            "author": "Creator",
            "total_exits": 12,
        }
        worker.pending_catalog_launch_path = (
            "/media/fat/games/SNES/Expected Hack.sfc"
        )
        worker.pending_catalog_launch_at = time.monotonic()

        self.assertIsNone(
            worker.pending_catalog_hack_for_rom("Different Hack.sfc")
        )
        self.assertEqual(
            worker.pending_catalog_launch_game["title"],
            "Expected Hack",
        )

    def test_same_rom_reconnect_keeps_completed_exit_denominator(self):
        worker, _events = self.make_worker()
        worker.previous_rom_path = "Completed Hack.sfc"
        worker.current_hack_title = "Completed Hack"
        worker.current_hack_record = {
            "title": "Completed Hack",
            "author": "Creator",
            "total_exits": 12,
        }
        worker.current_total = 12
        worker.current_matched = True
        worker.displayed_exit_count = 12
        written_exits = []

        class Connection:
            def close(self):
                return None

        worker.start_qusb2snes_if_needed = lambda: None
        worker.connect_to_fxpak = lambda: (Connection(), "MiSTer")
        worker.process_commands = lambda *_args: None
        worker.get_loaded_rom_path = lambda *_args: "Completed Hack.sfc"
        worker.read_game_state = lambda *_args: {
            "mode": self.tracker.LEVEL_MODE,
            "level_number": 0x0105,
            "save_slot": 0,
            "player_state": 0,
            "player_lives": 5,
            "translevel": 3,
            "exits": 12,
        }
        worker.update_timers_from_state = (
            lambda *_args, **_kwargs: worker.stop_event.set()
        )
        worker.update_exit_file = (
            lambda completed, total: written_exits.append((completed, total))
        )
        worker.save_current_level_progress = lambda: None
        worker.save_current_game_time = lambda: None
        worker.save_current_death_count = lambda: None

        worker._run_connection({})

        self.assertTrue(worker.current_matched)
        self.assertEqual(worker.current_total, 12)
        self.assertIn((12, 12), written_exits)


if __name__ == "__main__":
    unittest.main()

"""Exercise both saved dashboard music cards without network, audio, or game files."""
import json
import time
from types import SimpleNamespace
import threading
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_dashboard_widgets import build_widgets
from smw_game_music import GameMusic, _context, details_url
from smw_live_rom import platform_mapping_key
from smw_music_live_ui import LiveMusicUI


class DashboardMusicTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        root.geometry("600x440+0+0")
        root.tk.call("tk", "scaling", 2)
        self.errors = []
        root.report_callback_exception = lambda *args: self.errors.append(args[1])
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app.appearance_var = tk.StringVar(root, "dark")
        app.shutdown_in_progress = False
        app._translate_ui_text = str
        app._ui_px = round
        app._open_smwcentral_music_player = Mock()
        app.smwcentral_spc_widget_status = tk.StringVar(root)
        app._open_music_identifier_page = Mock()
        app._refresh_obs_widget_state = Mock()
        for key in ("total_death_counter", "death_counter", "stream_dashboard_current_exit",
                    "stream_dashboard_current_progress_label", "game_timer", "level_timer",
                    "stream_dashboard_progress"):
            setattr(app, key + "_var", tk.StringVar(root, "0"))
        config = dict(selected_platform="MiSTer", active_mister_profile="Example",
                      mister_host="test.invalid", platform_rom_library_folder=r"C:\ROMs")
        rom = "/media/fat/games/SNES/SMW Stream Tracker/Chicanery [SMWC 33810].sfc"
        config["platform_rom_mappings"] = {platform_mapping_key(config, "MiSTer"): {"smwc:33810": rom}}
        app.worker = SimpleNamespace(
            stop_event=threading.Event(), config=config, previous_rom_path=rom,
            current_hack_record=dict(title="Chicanery", smwc_id="33810"),
            current_amk_identity=(55, 213, 3), amk_tracking_enabled=False)
        live = self.live = app.live_music = LiveMusicUI.__new__(LiveMusicUI)
        live.app, live.state = app, None
        live.sharing = Mock()
        live.sharing.status.return_value = {"enabled": False}
        live.line = tk.StringVar(root)
        live.game = GameMusic()
        self.tracks = {k * 64: dict(title="Sample track", submission_id=sid, strategy="ROM sequence")
                       for k, sid in (("a", "123"), ("b", "456"))}
        self.tracks["c"*64] = dict(title="Original track", strategy="Stock SMW")
        slots = {55: ("a"*64,), 56: ("b"*64,), 57: ("c"*64,)}
        live.game.inbox.put((_context(app.worker), ("d"*64, slots), self.tracks, ""))
        self.enterContext(patch("smw_game_music.analyze_file", side_effect=AssertionError))
        self.enterContext(patch("smw_game_music.fetch_catalog", side_effect=AssertionError))
        self.cards = build_widgets(app, root, tracker.STREAM_DESK, Mock(), tracker.MarioCheckbutton)

    def mount(self, key="identify"):
        card = self.cards[key][0]
        card.pack(fill="x")
        self.root.update()
        label, button = card.winfo_children()[-1].winfo_children()
        self.assertIsInstance(button, tracker.OutlinedButton)
        return label, button

    def tick(self):
        self.live.tick()
        self.root.after_cancel(self.live.after)
        self.root.update()
        self.assertFalse(self.errors)

    def test_search_from_song_and_identifier_cards_opens_inline(self):
        self.app._open_music_search = Mock()
        for key in ("song", "identify"):
            self.mount(key)
            header = self.cards[key][1]
            search, = [child for child in header.winfo_children() if isinstance(child, tracker.OutlinedButton)]
            for width in (225, 600):
                self.root.geometry(f"{width}x760+0+0")
                self.root.update()
                self.assertTrue(search.winfo_ismapped())
                self.assertGreaterEqual(search.winfo_width(), search.winfo_reqwidth())
                self.assertLessEqual(search.winfo_x()+search.winfo_width(), header.winfo_width())
            search.invoke()
            self.app._open_music_search.assert_called_once_with(inline=True)
            self.app._open_music_search.reset_mock()
            self.app._open_music_identifier_page.assert_not_called()

    def test_current_game_updates_without_opening_page_and_rechecks_before_play(self):
        title, play = self.mount()
        self.tick()
        self.assertEqual(title.cget("text"), "Sample track")
        play.invoke()
        self.app._open_smwcentral_music_player.assert_called_once_with(details_url(123), inline=True)
        self.app.worker.current_amk_identity = (56, 214, 3)
        play.invoke()
        self.assertEqual(self.app._open_smwcentral_music_player.call_count, 1)
        self.tick()
        play.invoke()
        self.app._open_smwcentral_music_player.assert_called_with(details_url(456), inline=True)
        self.app._open_music_identifier_page.assert_not_called()

    def test_inline_player_lifecycle_without_webview_or_network(self):
        a = self.app
        a.smwcentral_spc_overlay_poll_after_id = a.smwcentral_webview_process = None
        a.smwcentral_spc_ready_signal_path = a.smwcentral_spc_profile_dir = None
        a.smwcentral_spc_overlay_host = None
        a.app_language = "en"
        a._monitor_work_area_for_widget = lambda root: (0, 0, 1280, 900)
        a._render_smwcentral_native_spc_player = Mock()
        a.status_var = tk.StringVar(self.root)
        a._open_smwcentral_music_player = tracker.TrackerApp._open_smwcentral_music_player.__get__(a)
        create = self.enterContext(patch.object(tracker.subprocess, "Popen"))
        self.enterContext(patch.object(tracker, "IS_WINDOWS", False))
        child = create.return_value
        child.poll.return_value = None
        self.addCleanup(a._stop_smwcentral_webview_process)
        title, play = self.mount()
        self.tick()
        play.invoke()
        self.root.update_idletasks()
        create.assert_called_once()
        self.assertTrue(a.smwcentral_spc_inline)
        self.assertFalse(a.smwcentral_spc_overlay_host.winfo_ismapped())
        self.assertEqual(a.smwcentral_spc_widget_status.get(), "loading")

        def update(**state):
            self.root.after_cancel(a.smwcentral_spc_overlay_poll_after_id)
            a.smwcentral_spc_state_path.write_text(json.dumps(state))
            a._watch_smwcentral_spc_player_process()

        update(verification_required=True, updated_at=time.time())
        self.assertEqual(a.smwcentral_spc_widget_status.get(), "verification")
        update(ready=True, playing=True, title="Active track", duration="2:00")
        self.assertEqual(title.cget("text"), "Active track")
        self.assertEqual(a.smwcentral_spc_widget_status.get(), "playing")
        update(ready=True, playing=False, title="Active track")
        a._open_smwcentral_music_player(details_url(123), inline=True)
        self.assertEqual(json.loads(a.smwcentral_spc_command_path.read_text())["action"], "toggle")
        self.assertFalse(a.smwcentral_spc_overlay_host.winfo_ismapped())
        a._render_smwcentral_native_spc_player.assert_not_called()
        create.assert_called_once()
        play.invoke()
        self.assertFalse(a.smwcentral_spc_inline)
        self.assertIsNone(a.smwcentral_spc_overlay_host)
        self.assertEqual(a.smwcentral_spc_widget_status.get(), "")
        self.assertEqual(title.cget("text"), "Sample track")
        self.root.update_idletasks()
        self.assertFalse(self.errors)

    def test_original_unknown_and_unloaded_tracks_never_play_an_old_match(self):
        title, play = self.mount("song")
        self.tick()
        self.app.music_identifier_last_result = {"smwcentral_url": details_url(999)}
        for identity, expected in (((57, 215, 3), "Original track"),
                                   ((80, 216, 4), "No verified match"), (None, "Waiting")):
            self.app.worker.current_amk_identity = identity
            self.tick()
            self.assertIn(expected, title.cget("text"))
            self.assertFalse(play._is_enabled())
            play.invoke()
        self.app._open_smwcentral_music_player.assert_not_called()

    def test_small_radio_card_starts_and_stops_inline(self):
        radio = self.cards["radio"][0]
        radio.pack(fill="x")
        self.root.update()
        button, = radio.winfo_children()[-1].winfo_children()
        self.app._open_smwcentral_radio = Mock()
        self.app._stop_smwcentral_webview_process = Mock()
        button.invoke()
        self.app._open_smwcentral_radio.assert_called_once_with(inline=True)
        self.app.smwcentral_spc_inline = True
        self.app.smwcentral_spc_overlay_mode = "radio"
        self.app.smwcentral_spc_widget_status.set("playing")
        self.root.update()
        self.assertEqual(button.cget("text"), "Stop")
        button.invoke()
        self.app._stop_smwcentral_webview_process.assert_called_once_with()
        radio.destroy()
        self.root.update_idletasks()
        self.assertFalse(self.errors)

    def test_long_title_and_button_fit_at_narrow_and_wide_sizes_and_detach(self):
        title, play = self.mount()
        self.tracks["a"*64]["title"] = "A long game title - " + "Extended track " * 6
        self.tick()
        for width in (225, 440, 820, 312):
            self.root.geometry(f"{width}x760+0+0")
            self.root.update()
            self.assertEqual(title.cget("text"), self.tracks["a"*64]["title"])
            for control in (title, play):
                self.assertTrue(control.winfo_ismapped())
                self.assertLessEqual(control.winfo_x()+control.winfo_width(), control.master.winfo_width())
                self.assertGreaterEqual(control.winfo_height(), control.winfo_reqheight())
            self.assertGreaterEqual(play.winfo_width(), play.winfo_reqwidth())
        self.assertFalse(self.errors)
        for key in ("identify", "song"):
            self.cards[key][0].destroy()
        self.assertFalse(self.live.line.trace_info())

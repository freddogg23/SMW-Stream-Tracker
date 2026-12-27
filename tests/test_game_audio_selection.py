"""Use the real Tk source picker with simulated Windows audio sessions."""
import threading
import tkinter as tk
from types import SimpleNamespace
from unittest import TestCase, SkipTest, mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_game_audio import SOURCE


APP = {"label": "4K Capture Utility", "token": "application|4kcaptureutility.exe",
       "process_name": "4KCaptureUtility.exe", "capture_type": "process"}
BROWSER = {"label": "Chrome", "token": "application|chrome.exe", "is_browser": True}
CARD = {"label": "USB audio", "token": "usb audio|windows wasapi|input"}
EMULATOR = {"label": "Emulator", "token": "application|emulator.exe"}


class GameAudioSelectionTests(TestCase):
    def setUp(self):
        try:
            self.root = root = tk.Tk()
        except tk.TclError as exc:
            raise SkipTest("Requires a Tk display") from exc
        self.addCleanup(root.destroy)
        self.addCleanup(root.update_idletasks)
        root.attributes("-alpha", 0)
        root.geometry("780x660+0+0")
        self.errors = []
        root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app.config = {SOURCE: APP["token"], "music_identifier_audio_source": APP["token"]}
        app._ui_px = round
        app._translate_ui_text = str
        app.appearance_var = tk.StringVar(root, "dark")
        app._stream_action_button_icon = lambda *_: None
        page = tracker.InAppPage(root, app, "settings", "Settings")
        self.addCleanup(page._destroy_from_app)
        page.pack(fill="both", expand=True)
        app.active_in_app_page = page
        app._draw_music_identifier_listening_art = mock.Mock()
        app._draw_music_identifier_progress = mock.Mock()
        app._draw_music_identifier_input_level = mock.Mock()
        app.music_index_last_read = 0
        app.music_identifier_thread = None
        app.music_identifier_cancel_event = threading.Event()
        app.music_identifier_state = "idle"
        app.music_identifier_last_result = {}
        app.music_identifier_sources = {}
        app.music_community_learning_enabled_var = tk.BooleanVar(root, False)
        app.game_audio = SimpleNamespace(automatic=False, retry=None, reset=mock.Mock())
        app.live_music = SimpleNamespace(line=tk.StringVar(root, "Game music"))
        for suffix in ("identifier_source_type", "identifier_source", "identifier_reward_source",
                       "index_status", "index_last_update", "index_next_update", "community_learning_status",
                       "identifier_status", "identifier_detail", "identifier_input_status",
                       "identifier_title", "identifier_artist", "identifier_confidence", "identifier_learning"):
            setattr(app, "music_" + suffix + "_var", tk.StringVar(root))
        app.music_identifier_source_type_var.set("Application audio")
        self.apps = self.enterContext(mock.patch.object(
            tracker, "enumerate_windows_music_application_sources", return_value=[BROWSER, APP, EMULATOR]))
        self.enterContext(mock.patch.object(tracker, "enumerate_windows_music_audio_sources", return_value=[CARD]))
        self.save = self.enterContext(mock.patch.object(tracker, "save_config"))
        tab = tk.Frame(page)
        tab.pack(fill="both", expand=True)
        _, controls = app._build_music_identifier_panel(tab, page)
        root.update()
        app._activate_music_identifier_panel(controls)
        self.widgets = app.music_identifier_widgets

    def wait_for_sources(self):
        def check():
            if self.app.music_identifier_source_refresh_thread is None:
                self.root.quit()
            else:
                self.root.after(10, check)
        timeout = self.root.after(4000, self.root.quit)
        self.root.after(10, check)
        self.root.mainloop()
        self.root.after_cancel(timeout)
        self.assertIsNone(self.app.music_identifier_source_refresh_thread)
        self.assertFalse(self.errors)

    def choose(self, widget, label):
        picker = self.widgets[widget]
        self.assertTrue(picker.winfo_ismapped())
        self.assertTrue(picker.instate(["readonly", "!disabled"]))
        picker.current(picker["values"].index(label))
        picker.event_generate("<<ComboboxSelected>>")
        self.assertFalse(self.errors)

    def test_leave_and_reenter_music_during_automatic_listening(self):
        self.wait_for_sources()
        app = self.app
        app.game_audio.automatic = True
        app._cancel_music_identifier = mock.Mock()
        app._close_music_identifier_page()
        self.assertFalse(app._music_identifier_page_is_open())
        app._cancel_music_identifier.assert_not_called()
        app._activate_music_identifier_panel(self.widgets)
        self.wait_for_sources()
        self.assertTrue(app._music_identifier_page_is_open())
        self.assertIs(app.music_identifier_widgets["source_box"], self.widgets["source_box"])
        app.game_audio.automatic = False
        app.game_audio.finish = mock.Mock()
        app._close_music_identifier_page()
        app._cancel_music_identifier.assert_called_once_with(silent=True)
        self.assertFalse(app._music_identifier_page_is_open())

    def test_reassign_while_auto_listening_and_refresh(self):
        self.wait_for_sources()
        app = self.app
        app.game_audio.automatic = True
        app.music_identifier_state = "listening"
        app.music_identifier_status_var.set("Listening")
        app._set_music_identifier_running_ui(True)
        self.assertFalse(self.widgets["identify_button"]._is_enabled())
        self.choose("source_type_box", "Capture card / audio input")
        self.wait_for_sources()
        self.choose("source_box", CARD["label"])
        self.widgets["reward_source_button"].invoke()
        self.assertEqual(app.config[SOURCE], CARD["token"])
        self.assertEqual(self.save.call_args.args[0][SOURCE], CARD["token"])
        self.assertTrue(app.music_identifier_cancel_event.is_set())
        self.assertEqual(app.music_identifier_status_var.get(), "Listening")
        self.assertEqual(app._resolve_streamerbot_song_audio_source()["token"], CARD["token"])
        app.game_audio.automatic = False
        app._set_music_identifier_running_ui(False)
        self.choose("source_type_box", "Application audio")
        self.wait_for_sources()
        self.choose("source_box", APP["label"])
        self.widgets["reward_source_button"].invoke()
        self.apps.return_value = [EMULATOR, dict(APP, label="4K Capture Utility (running)")]
        self.widgets["refresh_button"].invoke()
        self.wait_for_sources()
        self.assertEqual(app.music_identifier_source_var.get(), "4K Capture Utility (running)")
        self.assertEqual(app.config[SOURCE], APP["token"])

    def test_change_type_before_initial_scan_completes(self):
        self.root.update_idletasks()
        self.choose("source_type_box", "Capture card / audio input")
        self.wait_for_sources()
        self.assertEqual(self.widgets["source_box"]["values"], (CARD["label"],))
        self.assertEqual(self.app.config["music_identifier_audio_source"], CARD["token"])
        self.assertEqual(self.app.config[SOURCE], APP["token"])

    def test_missing_application_recovers_without_selecting_browser(self):
        self.wait_for_sources()
        self.apps.return_value = [BROWSER]
        self.widgets["refresh_button"].invoke()
        self.wait_for_sources()
        self.assertEqual(self.widgets["source_box"].current(), -1)
        self.assertEqual(self.app.config["music_identifier_audio_source"], APP["token"])
        self.apps.return_value = [BROWSER, APP]
        self.widgets["refresh_button"].invoke()
        self.wait_for_sources()
        self.assertEqual(self.app.music_identifier_source_var.get(), APP["label"])

    def test_refresh_cannot_unlock_manual_recording(self):
        self.app._set_music_identifier_running_ui(True)
        self.wait_for_sources()
        self.assertTrue(self.widgets["source_box"].instate(["disabled"]))
        self.assertFalse(self.widgets["reward_source_button"]._is_enabled())


class CaptureAppTests(TestCase):
    def test_capture_utility_visible_before_audio_starts(self):
        capture = mock.Mock()
        capture.is_supported.return_value = True
        sources = tracker.enumerate_windows_music_application_sources(
            capture, volume_mixer_processes=(), process_snapshot={},
            running_processes=[{"name": "4KCaptureUtility.exe", "pid": 42,
                                "window_title": "4K Capture Utility", "is_visible": True}],
        )
        self.assertEqual([source["token"] for source in sources], [APP["token"]])
        self.assertEqual(sources[0]["capture_pid"], 42)

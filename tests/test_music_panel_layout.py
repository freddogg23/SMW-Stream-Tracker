"""Check real Tk geometry without recording, connecting to Twitch, or contacting SMWC."""
from types import SimpleNamespace
import tkinter as tk
from unittest import TestCase, SkipTest, mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_music_live_ui import LiveMusicUI


class MusicLayoutTests(TestCase):
    def setUp(self):
        try:
            self.root = root = tk.Tk()
        except tk.TclError as exc:
            raise SkipTest("Requires a Tk display") from exc
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        self.errors = []
        root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        root.tk.call("tk", "scaling", 2.0)
        root.geometry("600x480+0+0")
        self.app = app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app._ui_px = round
        app._translate_ui_text = str
        app.appearance_var = tk.StringVar(root, "dark")
        app._stream_action_button_icon = lambda *_: None
        app.game_audio = SimpleNamespace(enabled=True, sharing=True, retry=False, shared=None)
        app.worker = None

    def settle(self):
        for _ in range(3):
            self.root.update_idletasks()
            self.root.update()
        self.assertFalse(self.errors)

    def assert_visible(self, child):
        self.assertTrue(child.winfo_ismapped(), str(child))
        self.assertGreaterEqual(child.winfo_x(), 0, str(child))
        self.assertLessEqual(child.winfo_x() + child.winfo_width(), child.master.winfo_width(), str(child))
        self.assertGreaterEqual(child.winfo_height(), child.winfo_reqheight(), str(child))

    def test_identifier_pulse_uses_elapsed_time_and_reuses_the_image(self):
        app, root = self.app, self.root
        canvas = tk.Canvas(root, width=164, height=164, bd=0, highlightthickness=0)
        canvas.pack()
        self.settle()
        app.active_in_app_page = root
        app.music_identifier_widgets = {"page": root, "listening_canvas": canvas}
        app.music_identifier_status_var = mock.Mock()
        app.music_identifier_state = "listening"
        app._identifier_pulse_start = 10.
        app._identifier_pulse_deadline = app._identifier_pulse_status = None

        with mock.patch.object(root, "after") as after, mock.patch("time.monotonic") as clock:
            def frame(elapsed):
                clock.return_value = 10. + elapsed
                app._animate_music_identifier()
                return tracker.ImageTk.getimage(canvas._music_identifier_listening_photo).tobytes()

            initial = frame(0)
            photo = canvas._music_identifier_listening_photo
            self.assertEqual(after.call_args.args[0], 8)
            self.assertNotEqual(frame(1/120), initial)
            app.music_identifier_status_var.set.assert_called_once_with("Listening.")
            phase = frame(.375)
            app.music_identifier_status_var.set.assert_called_with("Listening..")
            # A delayed frame advances the animation by the time actually lost.
            self.assertEqual(frame(.375 + 2.7), phase)
            app.music_identifier_state = "identifying"
            self.assertNotEqual(frame(.375 + 2.7), phase)
            app.music_identifier_status_var.set.assert_called_with("Identifying...")
            self.assertIs(canvas._music_identifier_listening_photo, photo)
            self.assertEqual(len(canvas.find_all()), 1)

            with mock.patch.object(app, "_draw_music_identifier_listening_art") as draw:
                canvas.pack_forget()
                app._animate_music_identifier()
                self.assertEqual(after.call_args.args[0], 100)
                after.reset_mock()
                app.active_in_app_page = None
                app._animate_music_identifier()
                draw.assert_not_called()
                after.assert_not_called()
                self.assertIsNone(app.music_identifier_animation_after_id)

    def test_identifier_resizes_while_listening_with_a_long_song_name(self):
        app = self.app
        page = tracker.InAppPage(self.root, app, "settings", "Settings")
        self.addCleanup(page._destroy_from_app)
        page.pack(fill="both", expand=True)
        app.active_in_app_page = page
        app._refresh_music_identifier_sources = mock.Mock()
        app._draw_music_identifier_listening_art = mock.Mock()
        app._draw_music_identifier_progress = mock.Mock()
        app._draw_music_identifier_input_level = mock.Mock()
        app.music_index_last_read = 0
        app.music_identifier_thread = None
        app.music_identifier_state = "idle"
        app.music_identifier_last_result = {"title": "Track", "smwcentral_url": "test"}
        app.music_community_learning_enabled_var = tk.BooleanVar(self.root, False)
        app.live_music = SimpleNamespace(line=tk.StringVar(self.root, "Song name " * 10))
        for suffix in ("identifier_source_type", "identifier_source", "identifier_reward_source",
                       "index_status", "index_last_update", "index_next_update", "community_learning_status",
                       "identifier_status", "identifier_detail", "identifier_input_status",
                       "identifier_title", "identifier_artist", "identifier_confidence", "identifier_learning"):
            setattr(app, "music_" + suffix + "_var", tk.StringVar(self.root, suffix + " " + "Long text " * 5))
        # Supply the scrollable space that the Settings viewport normally manages.
        canvas = tk.Canvas(page, bd=0, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        tab = tk.Frame(canvas)
        item = canvas.create_window(0, 0, window=tab, anchor="nw")
        panel, controls = app._build_music_identifier_panel(tab, page)
        def fit(_event):
            canvas.itemconfigure(item, width=canvas.winfo_width(),
                                 height=max(canvas.winfo_height(), panel.winfo_reqheight()))
        canvas.bind("<Configure>", fit)
        panel.bind("<Configure>", fit, add="+")
        app._activate_music_identifier_panel(controls)
        app._set_music_identifier_running_ui(True)
        self.settle()
        self.assertTrue(panel.winfo_ismapped())
        self.assertTrue(app._music_identifier_page_is_open())
        widgets = app.music_identifier_widgets
        for name in ("identify_button", "cancel_button", "index_button", "community_toggle",
                     "play_button", "track_button", "teach_button", "reject_button", "radio_button"):
            self.assert_visible(widgets[name])
        self.assertEqual(widgets["cancel_button"].pack_info()["side"], "top")
        self.assertGreaterEqual(widgets["source_box"].winfo_width(), 160)
        self.root.geometry("1280x800+0+0")
        self.settle()
        self.assertEqual(widgets["cancel_button"].pack_info()["side"], "left")
        app._set_music_identifier_running_ui(False)
        self.settle()
        self.assertFalse(widgets["cancel_button"].winfo_manager())

    def test_twitch_panel_keeps_close_visible_and_scrolls_long_messages(self):
        app = self.app
        def new_dialog(*_, **kwargs):
            dialog = tk.Toplevel(self.root)
            dialog.attributes("-alpha", 0)
            return dialog
        app._create_tracker_dialog = new_dialog
        view = LiveMusicUI.__new__(LiveMusicUI)
        view.app, view.dialog, view.state = app, None, None
        view.sharing = mock.Mock()
        view.sharing.status.return_value = {
            "enabled": False, "message": "A long account message " * 8,
            "channel": "example", "user_code": "EXAMPLE", "saved_login": "example", "login_notice": "",
        }
        view.game = mock.Mock(message="Ready", catalog={})
        view.game.current.return_value = {"_game_audio_key": "saved"}
        view.open(tracker.MarioCheckbutton)
        view.dialog.geometry("460x370+0+0")
        self.settle()
        children = view.dialog.winfo_children()
        close = next(child for child in children if isinstance(child, tracker.OutlinedButton))
        canvas = next(child for child in children if type(child) is tk.Canvas)
        self.assert_visible(close)
        self.assertLess(canvas.yview()[1], 1)
        self.assertGreaterEqual(close.winfo_y(), canvas.winfo_height())
        canvas.yview_moveto(1)
        self.settle()
        self.assert_visible(close)
        timers = [job for job in self.root.tk.call("after", "info")
                  if str(self.root.tk.call("after", "info", job)[0]).endswith("refresh")]
        self.assertTrue(timers)
        close.invoke()
        self.assertFalse(set(timers).intersection(self.root.tk.call("after", "info")))

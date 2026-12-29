"""Exercise the interactive startup flow without accessing tracker data or hardware."""
import tempfile
import sys
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

import smw_star_launch as launch
import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class LaunchTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows window styles")
    def test_opaque_tracker_drops_only_the_launch_cards_temporary_transparency(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.overrideredirect(True)
        root.geometry("320x200+18000+18000")
        root.update_idletasks()
        self.assertFalse(launch._layered_window(root))
        with patch.object(tk.Toplevel, "geometry", lambda w, size: w.wm_geometry("+18000+18000")):
            card = launch.LaunchCard(root, tracker.bundled_resource_path("app_assets"),
                                     tracker.APP_VERSION, tracker.STREAM_DESK_DARK)
        try:
            self.assertTrue(launch._layered_window(root))
            card.draw(3, "Game Library")
            self.assertEqual(card.canvas.itemcget(card.caption, "text"), "Game Library…")
        finally:
            card.close()
        self.assertEqual(root.attributes("-alpha"), 1.)
        self.assertFalse(launch._layered_window(root))

    def test_310_notes_are_localized_and_keep_the_301_notes_separate(self):
        for language in ("en", "es", "fr", "de", "pt-BR"):
            with self.subTest(language=language):
                current = launch.release_notes("3.1.0", language)
                previous = launch.release_notes("3.0.1", language)
                self.assertEqual(len(current), 4)
                self.assertEqual(current[0], previous[0])
                self.assertIn("now_playing.txt", current[2])
                self.assertNotIn("now_playing.txt", " ".join(previous))

    def test_release_notes_skip_new_installs_and_silent_startup_checks(self):
        with tempfile.TemporaryDirectory() as folder:
            app = SimpleNamespace(root=Mock(), config={}, startup_check=True)
            launch.schedule_notes(app, tracker.APP_VERSION, folder)
            self.assertFalse(list(Path(folder).iterdir()))
            app.startup_check = False
            launch.schedule_notes(app, tracker.APP_VERSION, folder)
            app.config["first_launch_welcome_completed"] = True
            launch.schedule_notes(app, tracker.APP_VERSION, folder)
            app.root.after.assert_not_called()
            for language in tracker.APP_LANGUAGE_LABELS:
                self.assertEqual(len(launch.release_notes(tracker.APP_VERSION, language)), 4)
            self.assertFalse(launch.release_notes("99.0.0", "en"))

    def test_notes_wait_for_recovery_and_display_once_per_release(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Mock(startup_check=False, config={"first_launch_welcome_completed": True})
            app.root.winfo_viewable.return_value = True
            app.root.tk.call.return_value = ""
            app.pending_crash_recovery = {"game": "test"}
            app._active_language_code.return_value = "es"
            launch.schedule_notes(app, tracker.APP_VERSION, folder)
            app.root.after.call_args.args[1]()
            app._show_stream_desk_message_dialog.assert_not_called()
            app.pending_crash_recovery = {}
            app.root.tk.call.return_value = ".selector.popdown"
            app.root.after.call_args.args[1]()
            app.root.tk.call.assert_called_with("grab", "current", app.root)
            app._show_stream_desk_message_dialog.assert_not_called()
            app.root.tk.call.return_value = ""
            app.root.after.call_args.args[1]()
            app._show_stream_desk_message_dialog.assert_called_once()
            self.assertIn("Novedades", app._show_stream_desk_message_dialog.call_args.args[0])
            app.root.after.reset_mock()
            launch.schedule_notes(app, tracker.APP_VERSION, folder)
            app.root.after.assert_not_called()

    def test_notifications_ignore_boot_retries_and_quick_handoffs(self):
        app = Mock()
        n = launch.HardwareNotices(app, {})
        n.show = Mock()
        n.observe("MiSTer", False)
        n.observe("MiSTer", True)
        n.observe("MiSTer", True, uncertain=True)
        app.root.after.assert_not_called()
        n.observe("MiSTer", False, uncertain=True)
        n.observe("MiSTer", False)
        app.root.after.assert_called_once()
        n.observe("MiSTer", True)
        app.root.after_cancel.assert_called_once()
        n.show.assert_not_called()
        n.observe("MiSTer", False)
        app.root.after.call_args.args[1]()
        n.show.assert_called_once_with(False)
        n.observe("MiSTer", True, uncertain=True)
        n.observe("MiSTer", False)
        n.show.assert_called_once()
        n.observe("MiSTer", True)
        n.observe("MiSTer", True)
        self.assertEqual([c.args for c in n.show.call_args_list], [(False,), (True,)])
        n.observe("MiSTer", False)
        n.observe("RetroArch", True)
        self.assertIsNone(n.pending)
        self.assertEqual(n.show.call_count, 2)

    def test_desktop_and_setup_share_scalable_icons_and_banners(self):
        base = tracker.bundled_resource_path()
        for suffix in ("", "_tracking"):
            name = "smw_stream_tracker_icon" + suffix
            with Image.open(base / "app_assets" / (name + ".ico")) as ico:
                self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= ico.ico.sizes())
                self.assertEqual(ico.convert("RGBA").getpixel((0, 0))[3], 0)
        self.assertEqual((base / "installer/star_road.ico").read_bytes(),
                         (base / "app_assets/smw_stream_tracker_icon.ico").read_bytes())
        for suffix in ("", "_light"):
            name = "star_road_banner" + suffix + ".png"
            self.assertEqual((base / "installer" / name).read_bytes(),
                             (base / "app_assets" / name).read_bytes())

    def test_windows_sets_taskbar_icon_on_initial_connect_and_disconnect(self):
        app = SimpleNamespace(root=Mock(), app_icon_idle_photo=object(),
                              app_icon_tracking_photo=object(), tray_icon=None,
                              app_icon_idle_image=None, app_icon_tracking_image=None)
        app.root.winfo_children.return_value = []
        with patch.object(tracker, "IS_WINDOWS", True):
            for connected in (False, True, False):
                photo = app.app_icon_tracking_photo if connected else app.app_icon_idle_photo
                app.root.iconphoto.reset_mock()
                tracker.TrackerApp._set_tracking_icon(app, connected)
                app.root.iconphoto.assert_any_call(True, photo)
                app.root.iconphoto.assert_any_call(False, photo)

    def test_loading_card_fits_languages_and_restores_window_attributes(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        for dpi in (96, 144, 192):
            for light in (False, True):
                palette = tracker.STREAM_DESK_LIGHT if light else tracker.STREAM_DESK_DARK
                with patch.object(root, "winfo_fpixels", return_value=dpi):
                    window = launch.LaunchCard(root, tracker.bundled_resource_path("app_assets"),
                                               tracker.APP_VERSION, palette, light=light)
                try:
                    window.window.attributes("-alpha", 0)
                    root._star_launch = window
                    for language in tracker.APP_LANGUAGE_LABELS:
                        for stage in range(5):
                            launch.launch_stage(root, stage, language)
                            canvas = window.canvas
                            bounds = canvas.bbox(window.caption)
                            self.assertLess(bounds[2], canvas.winfo_width()-window.pad*3)
                            self.assertLess(bounds[3], canvas.winfo_height())
                            self.assertEqual(canvas.cget("background"), palette["window"])
                finally:
                    window.close()
                self.assertEqual(float(root.attributes("-alpha")), 0)

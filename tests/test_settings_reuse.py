"""Exercise a real Settings form and navigation host without reading any user profile."""
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class SettingsReuseTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        root.geometry("1120x760+0+0")
        self.errors = []
        root.report_callback_exception = lambda _kind, err, _tb: self.errors.append(err)
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app.config = {"streamerbot_event_actions": {"launch": {"id": "first"}}}
        app.main_ui_scale = 1.
        app.app_language = "en"
        for name, value in {
            "appearance": "dark", "language": "en", "in_app_page_title": "", "platform": "FXPAK Pro",
            "sni_path": "", "qusb_path": "", "connection_service": "Automatic",
            "spreadsheet_path": "", "idle_seconds": "15", "game_livesplit_port": "1234",
            "level_livesplit_port": "1235",
        }.items():
            setattr(app, name + "_var", tk.StringVar(root, value))
        app.main_shell = tk.Frame(root)
        app.main_shell.pack(fill="both", expand=True)
        app._saved_rail_pages = {}
        app.active_in_app_page = app.in_app_page_shell = app.dashboard_editor = None
        app._guided_setup_navigation_stage = app._guided_setup_stage = ""
        app.in_app_original_scale = app._pending_settings_action_flash = None
        app._compact_mode_active = app._pending_fxpak_sd_setup_return = False
        app._queue_responsive_ui_scale = Mock()
        app._active_language_code = lambda: "en"
        app._translate_ui_text = str
        app._make_action_button = lambda parent, text, command, *a, **kw: tk.Button(
            parent, text=text, command=command)
        app._draw_stream_desk_icon = Mock()
        self.enterContext(patch.object(root, "wait_window", side_effect=AssertionError("nested loop")))
        root.update()

    def tearDown(self):
        self.app._close_in_app_page()
        self.app._discard_rail_pages()
        self.root.update()
        self.assertEqual(self.errors, [])

    def visit(self, section):
        self.app._open_navigation_section(section)
        self.root.update()
        self.assertEqual(self.errors, [])
        return self.app.active_in_app_page

    def select(self, name):
        self.app.settings_sidebar_targets[name].event_generate("<Button-1>")
        self.root.update()
        self.assertEqual(self.app.active_settings_section_name, name)

    def test_clean_form_resumes_on_platform_with_the_same_buttons(self):
        page = self.visit("settings")
        buttons = self.app.settings_sidebar_targets
        self.select("Timers")
        self.visit("home")
        self.assertFalse(self.app.settings_sidebar_targets)
        self.assertIsNone(self.app.settings_update_badge)
        self.assertIs(self.visit("settings"), page)
        self.assertIs(self.app.settings_sidebar_targets, buttons)
        self.assertEqual(self.app.active_settings_section_name, "Platform")
        page.request_close()
        self.root.update()
        self.assertFalse(page.winfo_exists())
        self.assertFalse(self.app.settings_sidebar_targets)

    def test_unsaved_timer_edit_is_discarded(self):
        page = self.visit("settings")
        self.select("Timers")

        def walk(parent):
            for widget in parent.winfo_children():
                yield widget
                yield from walk(widget)

        entry = next(w for w in walk(page) if isinstance(w, tk.Entry) and w.winfo_ismapped()
                     and w.get() == "15")
        entry.insert("end", "9")
        self.visit("home")
        self.assertFalse(page.winfo_exists())
        self.assertEqual(self.app.idle_seconds_var.get(), "15")

    def test_stale_view_and_guided_setup_are_never_reused(self):
        page = self.visit("settings")
        self.visit("home")
        self.app.config["streamerbot_event_actions"]["launch"]["id"] = "new"
        rebuilt = self.visit("settings")
        self.assertIsNot(rebuilt, page)
        self.assertFalse(page.winfo_exists())
        self.visit("home")
        self.app.platform_var.set("MiSTer")
        self.assertIsNot(self.visit("settings"), rebuilt)
        self.app._mister_setup_busy = True
        self.visit("home")
        self.assertNotIn("settings", self.app._saved_rail_pages)
        self.app._mister_setup_busy = False
        page = self.visit("settings")
        self.visit("home")
        self.app._guided_setup_navigation_stage = "pending"
        self.assertIsNot(self.visit("settings"), page)

    def test_live_music_cleans_up_when_leaving_settings(self):
        app = self.app
        app.music_identifier_widgets = {}
        app._build_music_identifier_panel = lambda parent, page: (tk.Frame(parent), {"page": page})
        app._activate_music_identifier_panel = lambda widgets: setattr(app, "music_identifier_widgets", widgets)
        app._close_music_identifier_page = Mock()
        page = self.visit("settings")
        self.select("Music")
        self.visit("home")
        self.assertFalse(page.winfo_exists())
        app._close_music_identifier_page.assert_called_once()

    def test_preparation_skips_setup_and_direct_integration_routes(self):
        app = self.app
        app._preparing_rail_page = True
        with patch.object(app, "_open_in_app_page") as build:
            app._guided_setup_stage = "connection"
            app._open_settings_dialog()
            app._guided_setup_stage = ""
            app._pending_settings_action_flash = ("Help", "App Setup")
            app._open_settings_dialog()
            app._pending_settings_action_flash = None
            app._open_settings_dialog("Music")
            app._open_settings_dialog("Streamer.bot")
        build.assert_not_called()

    def test_password_only_loaded_when_streamerbot_is_selected(self):
        app = self.app
        app.config["streamerbot_password"] = "old-test-value"
        app.streamerbot_status_var = tk.StringVar(self.root)
        app._managed_streamerbot_executable = Mock(return_value=None)
        app.save_settings = Mock(return_value=False)  # Stop before any external actions.
        buttons = {}

        def button(parent, text, command, *args, **kwargs):
            buttons[text] = command
            return tk.Button(parent, command=command)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        app._make_action_button = button
        app._refresh_help_update_badge = Mock()
        app._stop_settings_update_flash = Mock()
        app._prepare_rail_page("settings")
        self.assertIsNone(app.active_in_app_page)
        self.assertTrue(app.main_shell.winfo_ismapped())
        page = app._saved_rail_pages["settings"][1]
        app._stop_settings_update_flash.assert_not_called()
        app._refresh_help_update_badge.assert_not_called()
        app.config["streamerbot_password"] = "changed-test-value"
        self.assertIs(self.visit("settings"), page)
        app._refresh_help_update_badge.assert_called_once()
        buttons["Save Settings"]()
        app.save_settings.assert_called_once()
        self.assertEqual(app.config["streamerbot_password"], "changed-test-value")
        self.select("Streamer.bot")
        password = next(w for w in descendants(page) if isinstance(w, tk.Entry) and w.cget("show"))
        self.assertEqual(password.get(), "changed-test-value")
        password.delete(0, "end")
        buttons["Save Settings"]()
        self.assertEqual(app.config["streamerbot_password"], "")
        self.visit("home")
        self.assertFalse(page.winfo_exists())

    def test_hidden_settings_stop_and_resume_update_notification(self):
        self.app.update_available_version = "9.0"
        page = self.visit("settings")
        self.select("About & Updates")
        self.assertIsNotNone(self.app.settings_update_flash_after_id)
        self.visit("home")
        self.assertIsNone(self.app.settings_update_flash_after_id)
        self.assertIs(self.visit("settings"), page)
        self.assertIsNotNone(self.app.settings_update_flash_after_id)
        page.request_close()
        self.root.update()
        self.assertIsNone(self.app.settings_update_flash_after_id)

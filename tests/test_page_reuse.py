"""Exercise the actual page host without opening any user files or services."""
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class PageReuseTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        self.root.attributes("-alpha", 0)
        self.root.geometry("1120x760+0+0")
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = self.root
        app.config = {}
        app.main_ui_scale = 1.
        app.appearance_var = tk.StringVar(self.root, "dark")
        app.in_app_page_title_var = tk.StringVar(self.root)
        app.main_shell = tk.Frame(self.root)
        app.main_shell.pack(fill="both", expand=True)
        app._saved_rail_pages = {}
        app.active_in_app_page = app.in_app_page_shell = app.dashboard_editor = None
        app.in_app_original_scale = app._guided_setup_navigation_stage = None
        app._compact_mode_active = False
        app._queue_responsive_ui_scale = Mock()
        app._active_language_code = lambda: "en"
        app._translate_ui_text = str
        app._make_action_button = lambda parent, **kw: tk.Button(parent, command=kw["command"])
        app._apply_widget_appearance = Mock()
        app._library_palette = lambda: {"window": "#000000"}
        app._open_language_page = lambda: self.build("language")
        app._open_game_modes_page = lambda: self.build("game_modes")
        app.open_stats_overview = lambda: self.build("overview")
        app.open_game_library = lambda: self.build("platform_game_library")
        self.errors = []
        self.root.report_callback_exception = lambda _kind, err, _tb: self.errors.append(err)
        self.root.update()

    def tearDown(self):
        self.app._close_in_app_page()
        self.app._discard_rail_pages()
        self.root.update()
        self.assertEqual(self.errors, [])

    def build(self, key):
        page = self.app._open_in_app_page(key, key)
        tk.Entry(page).pack()
        if key == "game_modes":
            self.app.game_modes_widgets = {"owner": page}
        elif key == "overview":
            self.app.stats_overview_dialog = page
            self.app.stats_overview_widgets = {"owner": page}
            page._refresh_achievements = Mock()

    def visit(self, section):
        self.app._open_navigation_section(section)
        self.root.update()
        self.assertEqual(self.errors, [])
        return self.app.active_in_app_page

    def test_returns_to_same_view_and_restores_title_and_widget_owner(self):
        page = self.visit("modes")
        self.assertIs(self.visit("modes"), page)
        self.visit("language")
        self.assertFalse(page.winfo_ismapped())
        self.assertEqual(self.app.game_modes_widgets, {})
        self.assertIs(self.visit("modes"), page)
        self.assertTrue(page.winfo_ismapped())
        self.assertIs(self.app.game_modes_widgets["owner"], page)
        self.assertEqual(self.app.in_app_page_title_var.get(), "game_modes")
        self.visit("home")
        self.assertTrue(self.app.main_shell.winfo_ismapped())
        self.app._discard_rail_pages()
        self.assertFalse(page.winfo_exists())
        self.assertIsNot(self.visit("modes"), page)

    def test_overview_refreshes_or_rebuilds_if_data_changed(self):
        page = self.visit("overview")
        self.visit("language")
        self.assertIsNone(self.app.stats_overview_dialog)
        self.assertIs(self.visit("overview"), page)
        page._refresh_achievements.assert_called_once()
        page._can_resume = lambda: False
        self.visit("home")
        self.assertIsNot(self.visit("overview"), page)
        self.assertFalse(page.winfo_exists())

    def test_dynamic_page_closes_even_when_switching_to_an_existing_view(self):
        modes = self.visit("modes")
        library = self.visit("library")
        closed = Mock()
        library.protocol("WM_DELETE_WINDOW", closed)
        self.assertIs(self.visit("modes"), modes)
        closed.assert_called_once()
        self.assertFalse(library.winfo_exists())
        self.assertIsNot(self.visit("library"), library)

    def test_navigation_before_first_paint_does_not_retain_incomplete_view(self):
        self.app._open_navigation_section("language")
        original = self.app.active_in_app_page
        self.visit("modes")
        self.assertFalse(original.winfo_exists())
        self.assertIsNot(self.visit("language"), original)

    def test_startup_prepares_first_click_without_visiting_any_section(self):
        app = self.app
        app.startup_check = False
        app.app_language = "en"
        app._guided_setup_stage = ""
        app.stream_top_title_var = tk.StringVar(self.root, "Dashboard")
        app.navigation_rail_active_section = "home"
        seen = []
        def build(key):
            self.build(key)
            page = app.active_in_app_page
            page._can_park = lambda: True
            page.add_prepaint_callback(lambda: seen.append(
                (page.page_key, page.winfo_width(), page._preparing, app.main_shell.winfo_ismapped())))
        app.open_game_library = lambda: build("platform_game_library")
        app.open_my_tracker = lambda: build("my_tracker")
        app._open_settings_dialog = lambda: build("settings")
        app._prepare_startup_pages()
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(w > 1 and prepared and mapped for _, w, prepared, mapped in seen))
        self.assertEqual(app.navigation_rail_active_section, "home")
        self.assertEqual(app.stream_top_title_var.get(), "Dashboard")
        self.assertIsNone(app.active_in_app_page)
        self.assertIsNone(app.in_app_page_shell)
        self.assertTrue(app.main_shell.winfo_ismapped())
        pages = dict(app._saved_rail_pages)
        self.assertTrue(all(not shell.winfo_manager() for shell, _, _ in pages.values()))
        for name in ("tracker", "library", "settings"):
            page = self.visit(name)
            self.assertIs(page, pages[app._rail_views[name]][1])
            self.assertFalse(page._preparing)
        self.assertEqual(len(seen), 3)

    def test_installer_probes_compact_startup_and_setup_skip_preparation(self):
        app = self.app
        app._prepare_rail_page = Mock()
        app.startup_check = True
        app._prepare_startup_pages()
        app.startup_check = False
        app.config["start_compact"] = True
        app._prepare_startup_pages()
        app.config["start_compact"] = False
        app._guided_setup_stage = "connection"
        app._prepare_startup_pages()
        app._prepare_rail_page.assert_not_called()

    def test_failed_preparation_still_allows_regular_open(self):
        app = self.app
        def fail():
            self.build("platform_game_library")
            raise OSError("library unavailable")
        with patch.object(app, "open_game_library", fail), patch.object(tracker, "append_error_log") as log:
            app._prepare_rail_page("library")
            log.assert_called_once()
        self.assertFalse(app._saved_rail_pages)
        self.assertTrue(app.main_shell.winfo_ismapped())
        self.assertIsNone(app.active_in_app_page)
        self.assertFalse(app._preparing_rail_page)
        self.assertTrue(self.visit("library").winfo_ismapped())

    def test_reusable_library_releases_and_restores_its_controls(self):
        app = self.app
        page = app.game_library_dialog = self.visit("library")
        controls = app.game_library_widgets = {"owner": page}
        page._rail_fields = {"game_library_dialog": None, "game_library_widgets": {}}
        page._can_park = lambda: True
        lifecycle = []
        page._park_view = lambda: lifecycle.append(("pause", app.game_library_dialog))
        page._can_resume = lambda: app.game_library_dialog is None
        page._resume_view = lambda: lifecycle.append(("resume", app.game_library_widgets))
        page._discard_view = lambda: lifecycle.append(("discard", app.game_library_dialog))
        for _ in range(2):
            self.visit("home")
            self.assertIsNone(app.game_library_dialog)
            self.assertEqual(app.game_library_widgets, {})
            app.game_library_widgets["unrelated"] = True
            self.assertIs(self.visit("library"), page)
            self.assertIs(app.game_library_widgets, controls)
            self.assertIs(app.game_library_dialog, page)
        self.visit("language")
        page._can_resume = lambda: False
        self.assertIsNot(self.visit("library"), page)
        self.assertFalse(page.winfo_exists())
        self.assertEqual(lifecycle, [("pause", page), ("resume", controls)] * 2
                         + [("pause", page), ("discard", None)])

    def test_changed_display_or_unsaved_changes_force_a_fresh_page(self):
        self.app._open_settings_dialog = lambda: self.build("settings")
        original = self.visit("settings")
        original._can_park = lambda: False
        self.visit("home")
        self.assertFalse(original.winfo_exists())
        for change in (lambda: self.app.appearance_var.set("light"),
                       lambda: setattr(self.app, "main_ui_scale", 1.25),
                       lambda: setattr(self.app, "_active_language_code", lambda: "es")):
            page = self.visit("settings")
            page._can_park = lambda: True
            self.visit("home")
            self.assertTrue(page.winfo_exists())
            change()
            self.assertIsNot(self.visit("settings"), page)
            self.assertFalse(page.winfo_exists())

    def test_window_bindings_do_not_accumulate_while_switching(self):
        page = self.visit("library")
        page._can_park = lambda: True
        nested = tracker._FormViewport(page, bg="black", step=20)
        nested.attach(tk.Frame(nested.canvas))
        nested.pack()
        shell = self.app.in_app_page_shell
        self.assertIn(nested, shell._rail_viewports)
        counts = {v: len(v._bindings) for v in shell._rail_viewports}
        self.assertTrue(all(counts.values()))
        for _ in range(3):
            self.visit("home")
            self.assertTrue(all(not view._bindings for view in counts))
            self.assertIs(self.visit("library"), page)
            self.assertEqual({v: len(v._bindings) for v in shell._rail_viewports}, counts)
        nested.destroy()
        self.assertNotIn(nested, shell._rail_viewports)

    def test_unavailable_data_or_controls_fall_back_to_rebuilding(self):
        page = self.visit("library")
        page._can_park = Mock(side_effect=tk.TclError("incomplete edit"))
        self.visit("home")
        self.assertFalse(page.winfo_exists())
        page = self.visit("library")
        page._can_park = lambda: True
        page._can_resume = Mock(side_effect=OSError("unavailable drive"))
        self.visit("home")
        self.assertIsNot(self.visit("library"), page)
        self.assertFalse(page.winfo_exists())
        self.assertTrue(self.app.in_app_page_shell.winfo_ismapped())


class PageDataStampTests(unittest.TestCase):
    def test_data_stamp_detects_writes_replacement_and_wal_activity(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            app.stats_db = SimpleNamespace(path=path)
            self.assertIsNone(app._rail_data_stamp())
            path.write_bytes(b"initial")
            initial = app._rail_data_stamp()
            self.assertIsNotNone(initial)
            wal = Path(str(path) + "-wal")
            wal.touch()
            self.assertEqual(app._rail_data_stamp(), initial)
            wal.write_bytes(b"write")
            self.assertNotEqual(app._rail_data_stamp(), initial)
            wal.unlink()
            path.write_bytes(b"more content")
            current = app._rail_data_stamp()
            self.assertNotEqual(current, initial)
            app.stats_db = SimpleNamespace(path=path)
            self.assertNotEqual(app._rail_data_stamp(), current)

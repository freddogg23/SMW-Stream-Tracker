"""Exercise the real Game Library widgets without touching a profile or console."""

import io
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


def game(title, types, difficulty="Expert", date="2026-01-01"):
    return dict(title=title, catalog_key=title, author="Tester", hack_type=types,
                difficulty=difficulty, added_date=date)


class LibraryTypesTests(unittest.TestCase):
    def test_catalog_types_are_exact_tokens(self):
        record = game("Pit puzzle", " Standard , KAIZO , Tool-Assisted, ")
        self.assertEqual(tracker.catalog_hack_types(record),
                         {"standard", "kaizo", "tool-assisted"})
        self.assertEqual(tracker.catalog_hack_types({}), set())
        self.assertEqual(tracker.catalog_hack_types({"hack_type": None}), set())

    def test_standard_difficulties_do_not_read_the_catalog(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app._difficulty_values = Mock(side_effect=AssertionError("unexpected scan"))
        for name in tracker.DIFFICULTY_ROW_COLORS:
            self.assertEqual(app._difficulty_name_from_display_text(name), name)
        app._difficulty_values.assert_not_called()

    def test_viewport_includes_partial_last_row(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        tree = Mock()
        tree.tk.call.return_value = 34
        tree.identify_row.side_effect = lambda y: "" if y <= 21 else str(3000 + (y - 22) // 34)
        self.assertEqual(app._identify_rows_in_view(tree, 89), ["3000", "3001"])
        self.assertEqual(app._identify_rows_in_view(tree, 90), ["3000", "3001", "3002"])
        tree.get_children.assert_not_called()


class LibraryWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        root.geometry("1450x870+0+0")
        self.errors = []
        root.report_callback_exception = lambda _kind, value, _tb: self.errors.append(value)
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app.config = {}
        app.main_ui_scale = 1
        app.appearance_var = tk.StringVar(root, "dark")
        app.platform_var = tk.StringVar(root, "RetroArch")
        app.non_smw_rom_library = []
        app._build_non_smw_game_library_tab = Mock(return_value={})
        app._add_dialog_window_controls = Mock()
        app._start_game_library_retroachievements_scan = Mock()
        app._reload_catalog_new_since_refresh_state = Mock()
        app._refresh_catalog_notification_badges = Mock()
        app._catalog_game_has_downloaded_rom = lambda *args, **kwargs: True
        app._translate_ui_text = str
        app._format_ui_text = lambda fmt, **kw: fmt.format(**kw)
        app._retroachievements_trophy_photo = Mock(return_value=None)
        self.games = [
            game("Zero", "Standard"), game("Item", "kaizo, Puzzle"),
            game("Beta", "Standard, Kaizo", "Casual", "2026-03-01"),
            game("First", "Tool-Assisted, Pit"), game("Alpha", "Kaizo"),
            game("Hero", "Tool-Assisted"), game("Pit in title", None),
        ]
        app.stats_db = SimpleNamespace(load_catalog=lambda: self.games, list_tracked=list,
                                       get_catalog_game=lambda key: None)

    def build(self):
        with patch.object(tracker.threading, "Thread") as thread:
            self.app._build_stream_desk_game_library(self.root, "RetroArch")
            self.scan = thread.call_args.kwargs["target"]
        self.root.update()
        self.widgets = self.app.game_library_widgets
        self.tree = self.widgets["ready_tree"]

    def tearDown(self):
        self.root.update()
        self.assertEqual(self.errors, [])

    def titles(self):
        return [g["title"] for g in self.widgets["filtered_games"]]

    def test_library_banner_keeps_actions_badge_and_live_tab_counts(self):
        self.app._launch_catalog_game = Mock()
        self.app._open_settings_dialog = Mock()
        self.app.open_hack_downloader = Mock()
        self.build()
        banner = next(w for w in self.root.winfo_children() if isinstance(w, tracker.MenuBanner))
        self.assertIsNotNone(banner._photo)
        launch, scan, download = banner._actions.winfo_children()
        self.assertIs(download, self.app.game_library_download_button)
        download.set_notification_badge(True)
        self.widgets["type_combo"].set("Pit")
        self.root.update()
        self.assertIn("RetroArch", banner.itemcget("caption", "text"))
        self.assertIn("1 ready-to-play", banner.itemcget("caption", "text"))
        launch.invoke()
        self.app._launch_catalog_game.assert_called_once_with(self.widgets["selected_game"])
        scan.invoke()
        download.invoke()
        self.app._open_settings_dialog.assert_called_once_with()
        self.app.open_hack_downloader.assert_called_once_with()
        self.widgets["library_tabs"].select(self.widgets["non_smw_library_tab"])
        self.root.update()
        self.assertIn("0 imported ROMs", banner.itemcget("caption", "text"))
        self.assertTrue(download._notification_badge)
        self.root.geometry("850x650")
        self.root.update()
        self.assertGreaterEqual(banner._actions.winfo_y(), banner._photo.height())
        for button in (launch, scan, download):
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_x() + button.winfo_width(), banner.winfo_width())

    def test_expand_and_return_preserve_selection_filters_and_scroll(self):
        self.games = [dict(game(f"Game {i:03}", "Kaizo"), description="Long description. " * 300)
                      for i in range(100)]
        self.build()
        w = self.widgets
        w["advanced_filters_button"].invoke()
        w["type_combo"].set("Kaizo")
        w["select_game"](self.games[50])
        self.root.update()
        canvas = w["detail_canvas"]
        size = canvas.winfo_width(), canvas.winfo_height()
        position = self.tree.yview()
        button = w["detail_expand_button"]
        button.invoke()
        self.root.update()
        self.assertGreater(canvas.winfo_width(), size[0])
        self.assertGreater(canvas.winfo_height(), size[1])
        self.assertLess(canvas.yview()[1], 1)
        self.assertFalse(self.tree.winfo_ismapped())
        self.assertFalse(w["filter_bar"].winfo_ismapped())
        self.assertEqual(button.cget("text"), "Back to library")
        button.invoke()
        self.root.update()
        self.assertTrue(w["filter_bar"].winfo_ismapped())
        self.assertEqual(self.tree.yview(), position)
        self.assertEqual(w["selected_game"]["title"], "Game 050")
        self.assertEqual(w["type_var"].get(), "Kaizo")
        self.assertEqual(button.cget("text"), "Expand")

    def test_resize_in_details_and_clearing_selection_restore_the_list(self):
        self.build()
        w = self.widgets
        button = w["detail_expand_button"]
        button.invoke()
        self.root.geometry("960x740+0+0")
        self.root.update()
        self.assertFalse(self.tree.winfo_ismapped())
        self.assertTrue(button.winfo_ismapped())
        w["search_var"].set("Nothing matches this")
        self.root.update()
        self.assertTrue(self.tree.winfo_ismapped())
        self.assertFalse(w["filter_bar"].winfo_ismapped())
        self.assertFalse(button._is_enabled())
        w["search_var"].set("")
        self.root.update()
        self.assertTrue(button._is_enabled())
        button.invoke()
        self.root.update()
        self.assertGreater(w["detail_canvas"].winfo_height(), 240)
        button.invoke()
        self.root.update()
        self.assertTrue(self.tree.winfo_ismapped())

    @unittest.skipUnless(tracker.Image and tracker.ImageTk, "Requires Pillow")
    def test_expanding_resizes_loaded_images_without_downloading_again(self):
        screenshots = [f"https://example.invalid/preview-{i}.png" for i in range(5)]
        self.games = [dict(game("Preview", "Standard"), screenshots=screenshots)]
        data = io.BytesIO()
        tracker.Image.new("RGB", (256, 224)).save(data, "PNG")
        labels = []

        def load_images(urls, current, complete, *, game):
            self.assertTrue(current())
            self.assertEqual(urls, screenshots[:4])
            self.assertEqual(game["screenshots"], screenshots)
            complete([(url, data.getvalue()) for url in urls], 0)

        def collect(widget):
            if isinstance(widget, tk.Label) and hasattr(widget, "_preview_size"):
                labels.append(widget)
            for child in widget.winfo_children():
                collect(child)

        self.app._queue_hack_screenshots = Mock(side_effect=load_images)
        self.build()
        self.root.after(300, self.root.quit)
        self.root.mainloop()
        collect(self.widgets["detail_canvas"])
        self.assertEqual(len(labels), 4)
        size = labels[0]._preview_size
        button = self.widgets["detail_expand_button"]
        button.invoke()
        self.root.update()
        self.assertGreater(labels[0]._preview_size[0], size[0])
        button.invoke()
        self.root.update()
        self.assertEqual(labels[0]._preview_size, size)
        self.app._queue_hack_screenshots.assert_called_once()

    def test_visible_selector_filters_hybrids_and_composes_with_other_controls(self):
        self.build()
        w = self.widgets
        combo = w["type_combo"]
        self.assertTrue(combo.winfo_ismapped())
        self.assertFalse(w["filter_bar"].winfo_ismapped())
        self.assertEqual(tuple(combo["values"]),
                         ("All", "Standard", "Kaizo", "Puzzle", "Tool-Assisted", "Pit"))
        for choice, titles in (("Standard", ["Beta", "Zero"]), ("Kaizo", ["Alpha", "Beta", "Item"]),
                               ("Puzzle", ["Item"]), ("Tool-Assisted", ["First", "Hero"]),
                               ("Pit", ["First"])):
            combo.set(choice)
            self.assertEqual(self.titles(), titles)
        combo.set("Kaizo")
        w["sort_var"].set("Released (Newest)")
        self.assertEqual(self.titles()[0], "Beta")
        w["difficulty_var"].set("Casual")
        self.assertEqual(self.titles(), ["Beta"])
        w["search_var"].set("Alpha")
        self.assertEqual(self.titles(), [])
        self.assertFalse(w["selected_game"])
        w["difficulty_var"].set("Any")
        self.assertEqual(self.titles(), ["Alpha"])
        w["search_var"].set("")
        combo.set("All")
        self.assertEqual(len(self.titles()), len(self.games))

    def test_grouping_orders_types_once_then_titles_and_keeps_unknowns(self):
        self.build()
        self.widgets["sort_var"].set("Type")
        self.assertEqual(self.titles(), ["Zero", "Alpha", "Beta", "Item", "Hero", "First", "Pit in title"])
        self.assertEqual(self.tree["displaycolumns"][0], "type")
        self.assertEqual([self.tree.set(item, "type") for item in self.tree.get_children()],
                         ["Standard", "Kaizo", "Kaizo", "Puzzle", "Tool-Assisted", "Pit", "—"])
        self.widgets["sort_var"].set("Title (A-Z)")
        self.assertNotIn("type", self.tree["displaycolumns"])
        self.assertEqual(self.titles(), sorted(self.titles()))

    def test_open_current_game_clears_conflicting_filters(self):
        self.build()
        self.widgets["type_var"].set("Pit")
        self.widgets["new_since_filter_var"].set("Yes")
        self.app.open_game_library = Mock()
        self.app.game_library_dialog = Mock()
        self.app._open_game_library_for_game(self.games[0])
        self.assertEqual(self.titles(), ["Zero"])
        self.assertEqual(self.widgets["selected_game"]["title"], "Zero")

    def test_scroll_and_background_refresh_keep_the_correct_rows(self):
        self.games = [game(f"ABC {i:04}", "Standard") for i in range(500)]
        self.build()
        tree = self.tree
        original = tree.get_children()
        with patch.object(tree, "get_children", side_effect=AssertionError("full table scan")), \
             patch.object(self.app, "_difficulty_values", side_effect=AssertionError("catalog scan")):
            self.widgets["ready_scrollbar"]._command("moveto", 1.0)
            self.root.update()
            overlay = tree._smw_game_title_overlay
            labels = [overlay.itemcget(item, "text") for item in overlay.find_all()
                      if overlay.type(item) == "text"]
            self.assertEqual(labels[-1], "ABC 0499")
            self.assertLess(len(labels), 50)
            overlay.event_generate("<MouseWheel>", delta=120, x=15, y=40)
            self.root.update()
            self.assertLess(tree.yview()[1], 1)
        position = tree.yview()
        self.scan()
        self.root.update()
        self.assertEqual(tree.get_children(), original)
        on_achievements = self.app._start_game_library_retroachievements_scan.call_args.args[1]
        on_achievements()
        self.root.update()
        self.assertEqual(tree.yview(), position)

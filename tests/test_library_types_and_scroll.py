"""Exercise the real Game Library widgets without touching a profile or console."""

import io
from pathlib import Path
from tempfile import TemporaryDirectory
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

    def click(self, widget):
        self.assertTrue(widget.winfo_ismapped())
        widget.event_generate("<ButtonPress-1>", x=3, y=3)
        widget.event_generate("<ButtonRelease-1>", x=3, y=3)
        self.root.update()

    def build_rail_library(self, preparing=False, stamp=("unchanged",)):
        app = self.app
        app._rail_data_stamp = Mock(return_value=stamp)
        page = tracker.InAppPage(self.root, app, "platform_game_library", "Game Library")
        page._preparing = preparing
        self.addCleanup(page._destroy_from_app)
        page.pack(fill="both", expand=True)
        app.game_library_dialog = page
        self.thread = self.enterContext(patch.object(tracker.threading, "Thread"))
        app._build_stream_desk_game_library(page, "RetroArch")
        if not preparing:
            self.scan = self.thread.call_args.kwargs["target"]
        self.root.update()
        self.widgets = app.game_library_widgets
        self.assertTrue(page._can_park())
        return page

    def test_preparation_never_contacts_services_or_updates_visible_badges(self):
        app = self.app
        app.hack_catalog = self.games
        app._startup_catalog_stamp = ("unchanged",)
        app._startup_catalog_id = id(app.hack_catalog)
        app.stats_db.load_catalog = Mock(side_effect=AssertionError("redundant read"))
        app._queue_hack_screenshots = Mock()
        app._start_hack_feature_metadata_fetch = Mock()
        app._cached_retroachievements_progress = Mock(return_value=tracker.empty_retroachievements_summary())
        app._start_retroachievements_progress_refresh = Mock()
        self.games[4].update(smwc_id="123", screenshots=["https://example.invalid/screen.png"],
                             _retroachievements_game_id=22)
        page = self.build_rail_library(preparing=True)
        self.assertEqual(self.widgets["selected_game"]["title"], "Alpha")
        self.assertEqual(len(self.titles()), len(self.games))
        page._park_view()
        self.root.after(310, self.root.quit)
        self.root.mainloop()
        for action in (self.thread, app._refresh_catalog_notification_badges,
                       app._reload_catalog_new_since_refresh_state,
                       app._start_game_library_retroachievements_scan, app._cached_retroachievements_progress,
                       app._start_retroachievements_progress_refresh, app._queue_hack_screenshots,
                       app._start_hack_feature_metadata_fetch):
            action.assert_not_called()
        self.assertTrue(page._can_resume())
        page._preparing = False
        page._resume_view()
        self.root.after(310, self.root.quit)
        self.root.mainloop()
        app._refresh_catalog_notification_badges.assert_called_once()
        app._start_game_library_retroachievements_scan.assert_called_once()
        app._start_retroachievements_progress_refresh.assert_called_once()
        self.thread.assert_called_once()
        self.assertEqual(self.thread.call_args.kwargs["name"], "GameLibraryCompleteScan")
        app._queue_hack_screenshots.assert_called_once()
        app._start_hack_feature_metadata_fetch.assert_called_once()

    def test_preparation_keeps_private_snapshot_until_open_and_rejects_stale_data(self):
        app = self.app
        app.hack_catalog = original = self.games[:1]
        app._startup_catalog_stamp = ("old",)
        app._startup_catalog_id = id(original)
        app._reload_catalog_new_since_refresh_state.side_effect = lambda: setattr(
            app, "catalog_new_moderated_keys", {"Alpha"})
        page = self.build_rail_library(preparing=True)
        self.assertIs(app.hack_catalog, original)
        self.assertEqual(len(self.titles()), len(self.games))
        app._reload_catalog_new_since_refresh_state.assert_not_called()
        page._park_view()
        app._rail_data_stamp.return_value = ("updated",)
        self.assertFalse(page._can_resume())
        self.assertIs(app.hack_catalog, original)
        app._rail_data_stamp.return_value = ("unchanged",)
        self.assertTrue(page._can_resume())
        page._preparing = False
        page._resume_view()
        self.root.update()
        self.assertIs(app.hack_catalog, self.games)
        tree = self.widgets["ready_tree"]
        self.assertEqual(tree.set(tree.get_children()[0], "new_status"), "NEW MODERATED")
        page._park_view()
        self.assertTrue(page._can_resume())

    def test_checkpoint_during_preparation_rechecks_titles_and_stats(self):
        app = self.app
        before = (1, "catalog", (1, 3, 1024, 1), (1, 5, 8192, 2))
        after = (1, "catalog", (1, 3, 2048, 3), None)
        app.hack_catalog = self.games
        app._startup_catalog_stamp = before
        app._startup_catalog_id = id(self.games)
        page = self.build_rail_library(preparing=True, stamp=before)
        app._rail_data_stamp.return_value = after
        app.stats_db.load_catalog = lambda: self.games[:-1]
        self.assertFalse(page._can_park())
        app.stats_db.load_catalog = lambda: list(self.games)
        app.stats_db.list_tracked = lambda: [{"catalog_key": "Alpha"}]
        self.assertFalse(page._can_park())
        app.stats_db.list_tracked = list
        self.assertTrue(page._can_park())
        page._park_view()
        self.assertTrue(page._can_resume())
        app._rail_data_stamp.return_value = (1, "catalog", (1, 3, 2048, 4), None)
        self.assertFalse(page._can_resume())

    def test_reuse_keeps_expanded_details_but_requires_current_data_and_platform(self):
        page = self.build_rail_library()
        app = self.app
        self.widgets["detail_expand_button"].invoke()
        self.root.update()
        self.assertTrue(page._can_park())
        page._park_view()
        self.assertTrue(page._can_resume())
        app.platform_var.set("FXPAK Pro")
        self.assertFalse(page._can_resume())
        app.platform_var.set("RetroArch")
        app.config["platform_rom_mappings"] = {"RetroArch": {"Alpha": "changed.smc"}}
        self.assertFalse(page._can_resume())
        app.config.clear()
        app.hack_catalog = list(self.games)
        self.assertFalse(page._can_resume())
        app.hack_catalog = self.games
        app._rail_data_stamp.return_value = ("changed",)
        self.assertFalse(page._can_resume())
        app._rail_data_stamp.return_value = ("unchanged",)
        self.assertTrue(page._can_resume())
        page._resume_view()
        self.root.update()
        self.assertFalse(self.widgets["ready_tree"].winfo_ismapped())
        self.assertEqual(self.widgets["detail_expand_button"].cget("text"), "Back to library")
        self.widgets["ensure_non_smw"]()
        self.assertFalse(page._can_park())

    def test_scan_finishing_while_library_hidden_waits_for_resume(self):
        page = self.build_rail_library()
        clock = self.enterContext(patch.object(tracker.time, "monotonic", return_value=100.0))
        page._park_view()
        self.app.game_library_widgets = {}
        self.app.game_library_dialog = None
        self.app._catalog_game_has_downloaded_rom = lambda g, *args, **kw: g["title"] == "Alpha"
        self.scan()
        self.root.update()
        self.assertEqual(len(self.titles()), len(self.games))
        self.assertEqual(self.app.game_library_widgets, {})
        self.app.game_library_dialog = page
        self.app.game_library_widgets = self.widgets
        self.assertTrue(page._can_resume())
        before_resume = self.thread.call_count
        page._resume_view()
        self.root.update()
        self.assertEqual(self.titles(), ["Alpha"])
        self.assertEqual(self.thread.call_count, before_resume)
        page._park_view()
        clock.return_value += 10
        page._resume_view()
        self.root.update()
        self.assertEqual(self.thread.call_args.kwargs["name"], "GameLibraryCompleteScan")
        self.assertEqual(self.thread.call_count, before_resume + 1)

    def test_hidden_tabs_are_created_once_on_their_direct_shortcut(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", Path(directory)))
        self.app.open_game_library = Mock()
        refresh = Mock()
        self.app._build_non_smw_game_library_tab.return_value = {"refresh": refresh}
        with patch.object(tracker.rom_testing, "TestTab", wraps=tracker.rom_testing.TestTab) as build_testing:
            self.build()
            w = self.widgets
            self.app._build_non_smw_game_library_tab.assert_not_called()
            build_testing.assert_not_called()
            self.app._open_rom_testing()
            self.root.update()
            tabs = w["library_tabs"]
            self.assertEqual(tabs.select(), str(w["testing_tab"]))
            self.assertTrue(w["testing"].tree.winfo_ismapped())
            self.app.non_smw_mode_active = True
            self.app.current_hack_record = {"id": "rom-9"}
            self.app._open_current_game_in_library()
            self.root.update()
            self.assertEqual(tabs.select(), str(w["non_smw_library_tab"]))
            refresh.assert_called_once_with("rom-9")
            for name in ("smw_library_tab", "testing_tab", "non_smw_library_tab"):
                tabs.select(w[name])
                self.root.update()
            self.app._build_non_smw_game_library_tab.assert_called_once()
            build_testing.assert_called_once()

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

    def assert_sections(self, *, summary, details):
        w = self.widgets
        self.assertTrue(self.tree.winfo_ismapped())
        self.assertTrue(w["detail_body"].stream_title_label.winfo_ismapped())
        self.assertTrue(w["detail_heading_label"].winfo_ismapped())
        self.assertTrue(w["detail_expand_button"].winfo_ismapped())
        self.assertEqual(w["detail_expand_button"].cget("text"), "Open in New Page")
        self.assertEqual(w["detail_summary"].winfo_ismapped(), summary)
        self.assertEqual(w["selected_name"].winfo_ismapped(), not summary)
        self.assertEqual(w["detail_canvas"].winfo_ismapped(), details)
        self.assertEqual(w["summary_arrow"].cget("text"), "▼" if summary else "▶")
        self.assertEqual(w["details_arrow"].cget("text"), "▼" if details else "▶")
        if not summary and not details:
            card = w["detail_body"].stream_card
            self.assertEqual(card.winfo_height(), card.winfo_reqheight())

    def test_headings_fold_independently_and_keep_current_title(self):
        self.build()
        w = self.widgets
        selected = w["detail_body"].stream_title_label
        details = w["detail_heading_label"]
        canvas = w["detail_canvas"]
        normal_height = canvas.winfo_height()
        self.assert_sections(summary=True, details=True)
        self.click(selected)
        self.assert_sections(summary=False, details=True)
        self.assertGreater(canvas.winfo_height(), normal_height)
        self.assertEqual(w["selected_name"].cget("text"), w["selected_game"]["title"])
        self.click(details)
        self.assert_sections(summary=False, details=False)

        item, other = next((item, record) for item, record in w["tree_item_games"].items()
                           if record["title"] != w["selected_game"]["title"])
        self.tree.selection_set(item)
        self.root.update()
        self.assertEqual(w["selected_name"].cget("text"), other["title"])
        self.assert_sections(summary=False, details=False)
        self.click(selected)
        self.assert_sections(summary=True, details=False)
        self.click(details)
        self.assert_sections(summary=True, details=True)
        self.click(w["details_arrow"])
        self.assert_sections(summary=True, details=False)
        self.click(w["summary_arrow"])
        self.assert_sections(summary=False, details=False)
        self.click(details)
        self.assert_sections(summary=False, details=True)

    def test_page_back_preserves_folded_details_and_both_scroll_positions(self):
        self.games = [dict(game(f"Game {i:03}", "Standard"), description="Long text. " * 600)
                      for i in range(80)]
        self.build()
        w = self.widgets
        w["select_game"](self.games[45])
        self.root.update()
        canvas = w["detail_canvas"]
        self.click(canvas)
        self.assert_sections(summary=False, details=True)
        canvas.yview_moveto(0.35)
        self.root.update()
        detail_position, list_position = canvas.yview(), self.tree.yview()
        self.assertGreater(detail_position[0], 0)
        self.assertGreater(list_position[0], 0)
        button = w["detail_expand_button"]
        button.invoke()
        self.root.update()
        self.assertFalse(self.tree.winfo_ismapped())
        self.assertEqual(button.cget("text"), "Back to library")
        canvas.yview_moveto(0.7)
        button.invoke()
        self.root.update()
        self.assert_sections(summary=False, details=True)
        self.assertEqual(w["selected_name"].cget("text"), "Game 045")
        self.assertEqual(self.tree.yview(), list_position)
        self.assertEqual(canvas.yview(), detail_position)

    def test_open_page_from_closed_details_restores_folds_and_reading_position(self):
        self.games = [dict(game("Example", "Standard"), description="A long paragraph. " * 600)]
        self.build()
        w = self.widgets
        canvas = w["detail_canvas"]
        button = w["detail_expand_button"]
        for summary in (True, False):
            with self.subTest(summary=summary):
                if not summary:
                    self.click(w["detail_body"].stream_title_label)
                canvas.yview_moveto(0.3)
                self.root.update()
                top = canvas.yview()[0]
                self.assertGreater(top, 0)
                self.click(w["detail_heading_label"])
                self.assert_sections(summary=summary, details=False)
                button.invoke()
                self.root.update()
                self.assertTrue(canvas.winfo_ismapped())
                self.assertFalse(self.tree.winfo_ismapped())
                self.assertEqual(button.cget("text"), "Back to library")
                canvas.yview_moveto(0.7)
                button.invoke()
                self.root.update()
                self.assert_sections(summary=summary, details=False)
                self.click(w["detail_heading_label"])
                self.assert_sections(summary=summary, details=True)
                self.assertEqual(canvas.yview()[0], top)

    def test_fold_while_achievements_are_open_in_stacked_layout(self):
        self.root.geometry("960x740+0+0")
        self.build()
        w = self.widgets
        title = next(label for row in w["achievement_panel"].winfo_children()
                     for label in row.winfo_children() if isinstance(label, tk.Label)
                     and label.cget("text") == "RETROACHIEVEMENTS")
        self.click(title)
        self.assertFalse(w["detail_heading_label"].winfo_ismapped())
        self.click(w["detail_body"].stream_title_label)
        self.assertFalse(w["achievement_panel"].winfo_ismapped())
        self.assertTrue(w["detail_canvas"].winfo_ismapped())
        self.assertTrue(w["detail_expand_button"].winfo_ismapped())
        self.assertTrue(self.tree.winfo_ismapped())
        # On a stacked screen a mapped heading may still be below the fold.
        viewport = w["detail_body"].stream_card.master.library_viewport.canvas
        heading = w["detail_heading_label"]
        y = heading.winfo_rooty() - viewport.winfo_rooty()
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(y + heading.winfo_height(), viewport.winfo_height())
        self.click(w["detail_body"].stream_title_label)
        self.assertTrue(w["achievement_panel"].winfo_ismapped())
        self.assertTrue(w["detail_canvas"].winfo_ismapped())
        self.click(w["detail_heading_label"])
        self.assert_sections(summary=True, details=False)
        self.click(title)
        self.click(title)
        self.assert_sections(summary=True, details=False)
        self.click(title)
        self.click(w["detail_body"].stream_title_label)
        self.assert_sections(summary=False, details=False)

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
        self.assertEqual(button.cget("text"), "Open in New Page")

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

    def settle_wheel(self):
        done = tk.BooleanVar(self.root)
        self.root.after(140, done.set, True)
        self.root.wait_variable(done)
        self.root.update()

    def test_one_wheel_target_across_library_and_painted_columns(self):
        self.games = [game(f"ABC {i:04}", "Standard") for i in range(220)]
        self.build()
        tree = self.tree
        overlay = tree._smw_game_title_overlay
        initial = tree.selection(), tree.focus()
        with patch.object(tree, "get_children", side_effect=AssertionError("full table scan")), \
             patch.object(self.app, "_difficulty_values", side_effect=AssertionError("catalog scan")):
            for n, target in enumerate((tree, overlay, tree._smw_difficulty_pill_overlay), 1):
                target.event_generate("<MouseWheel>", delta=-120, x=15, y=40)
                self.settle_wheel()
                self.assertEqual(round(tree.yview()[0] * len(self.games)), 4 * n)
                labels = [overlay.itemcget(item, "text") for item in overlay.find_all()
                          if overlay.type(item) == "text"]
                self.assertEqual(labels[0], f"ABC {4 * n:04}")
                self.assertEqual((tree.selection(), tree.focus()), initial)
            with patch.object(tree, "xview_scroll") as horizontal:
                overlay.event_generate("<Shift-MouseWheel>", delta=-120, x=15, y=40)
                horizontal.assert_called_once_with(1, "units")
                self.assertEqual(round(tree.yview()[0] * len(self.games)), 12)

    def test_pending_rows_do_not_override_scrollbar_drag_or_list_rebuild(self):
        self.games = [game(f"ABC {i:04}", "Standard") for i in range(220)]
        self.build()
        tree = self.tree
        tree.event_generate("<MouseWheel>", delta=-120, x=15, y=40)
        self.widgets["ready_scrollbar"]._command("moveto", .5)
        position = tree.yview()
        self.settle_wheel()
        self.assertEqual(tree.yview(), position)

        tree.event_generate("<MouseWheel>", delta=-120, x=15, y=40)
        position = tree.yview()
        on_achievements = self.app._start_game_library_retroachievements_scan.call_args.args[1]
        on_achievements()
        self.settle_wheel()
        self.assertEqual(tree.yview(), position)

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

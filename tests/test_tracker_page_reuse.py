"""Exercise My Tracker through the real page host with offline records."""
import unittest
from unittest.mock import Mock, patch

from tests import test_page_reuse


class TrackerPageReuseTests(unittest.TestCase):
    def setUp(self):
        host = test_page_reuse.PageReuseTests()
        self.addCleanup(host.doCleanups)
        host.setUp()
        self.addCleanup(host.tearDown)
        self.visit = host.visit
        app = self.app = host.app
        # Use the full tracker controls and palette instead of page stubs.
        del app._library_palette, app._make_action_button
        app.tracker_list_dialog = None
        app.tracker_list_widgets = {}
        app.tracker_list_records = {}
        app.tracker_overlay_after_id = None
        app.tracker_filter_after_id = None
        app.tracker_paint_cover_after_id = None
        app._start_game_library_retroachievements_scan = Mock()
        app._rail_data_stamp = Mock(return_value=1)
        app.hack_catalog = [
            dict(catalog_key=str(i), title=f"Game {i:03d}") for i in range(100)
        ]
        self.rows = [
            dict(game, id=i, display_order=i, author="Test", difficulty="Expert",
                 hack_type="Kaizo", status="In Progress", total_exits=32, completed_exits=1,
                 total_deaths=2, playtime_seconds=90, date_started="", date_completed="")
            for i, game in enumerate(app.hack_catalog)
        ]
        app.stats_db = Mock()
        app.stats_db.list_tracked.side_effect = lambda: [dict(row) for row in self.rows]
        self.page = self.visit("tracker")
        self.widgets = app.tracker_list_widgets
        self.tree = self.widgets["tree"]

    def test_unchanged_rows_survive_navigation_and_unrelated_writes(self):
        app, tree = self.app, self.tree
        app._sort_treeview_by_column(tree, "title", toggle=True)
        app._sort_treeview_by_column(tree, "title", toggle=True)
        tree.selection_set("tracked::49")
        tree.focus("tracked::49")
        tree.yview_moveto(.48)
        before = tree.yview()
        with patch.object(tree, "delete", wraps=tree.delete) as clear:
            self.visit("home")
            self.assertIsNone(app.tracker_list_dialog)
            self.assertEqual(app.tracker_list_widgets, {})
            self.assertEqual(app.tracker_list_records, {})
            app.hack_catalog[0]["_retroachievements_game_id"] = 0
            self.assertIs(self.visit("tracker"), self.page)
            app.stats_db.list_tracked.assert_called_once()
            self.visit("home")
            self.assertIsNone(app.tracker_scan_after_id)
            app._rail_data_stamp.return_value = 2
            self.visit("tracker")
            clear.assert_not_called()
            self.visit("home")
            self.rows[49]["total_deaths"] = 13
            app._rail_data_stamp.return_value = 3
            self.assertIs(self.visit("tracker"), self.page)
            clear.assert_called_once()
        self.assertEqual(tree.set("tracked::49", "deaths"), "13")
        self.assertEqual(tree.selection(), ("tracked::49",))
        self.assertEqual(tree.focus(), "tracked::49")
        self.assertEqual(tree.yview(), before)
        self.assertEqual(tree.get_children()[0], "tracked::99")

    def test_pending_filter_and_achievements_do_not_refresh_a_hidden_page(self):
        app = self.app
        scan_finished = app._start_game_library_retroachievements_scan.call_args.args[1]
        self.widgets["search_var"].set("Game 003")
        app._queue_my_tracker_refresh(60000)
        self.visit("home")
        self.assertIsNone(app.tracker_filter_after_id)
        self.assertIsNone(app.tracker_overlay_after_id)
        self.assertIsNone(app.tracker_paint_cover_after_id)
        app.hack_catalog[3]["_retroachievements_game_id"] = 42
        scan_finished()
        self.assertEqual(len(self.tree.get_children()), 100)
        self.assertIs(self.visit("tracker"), self.page)
        self.assertEqual(self.tree.get_children(), ("tracked::3",))
        self.assertEqual(app.tracker_list_records["tracked::3"]["_retroachievements_game_id"], 42)
        self.visit("home")
        app.hack_catalog[3]["_retroachievements_game_id"] = 77
        self.visit("tracker")
        self.assertEqual(app.tracker_list_records["tracked::3"]["_retroachievements_game_id"], 77)
        app.stats_db.list_tracked.assert_called_once()

    def test_removal_selection_and_old_scan_are_not_restored(self):
        app = self.app
        scan_finished = app._start_game_library_retroachievements_scan.call_args.args[1]
        self.widgets["remove_mode"] = True
        self.visit("home")
        self.assertFalse(self.page.winfo_exists())
        self.assertIsNot(self.visit("tracker"), self.page)
        self.assertFalse(app.tracker_list_widgets["remove_mode"])
        with patch.object(app, "_refresh_my_tracker") as refresh:
            scan_finished()
            refresh.assert_not_called()

    def test_preparation_paints_rows_but_delays_scans_until_first_visit(self):
        app = self.app
        self.page.request_close()
        app.root.update()
        app._start_game_library_retroachievements_scan.reset_mock()
        app._prepare_rail_page("tracker")
        shell, page, attrs = app._saved_rail_pages["my_tracker"]
        self.assertFalse(shell.winfo_ismapped())
        self.assertIsNone(app.tracker_list_dialog)
        widgets = attrs["tracker_list_widgets"]
        table = widgets["cell_overlays"]["table"]
        self.assertFalse(widgets["page_paint_cover"].winfo_manager())
        self.assertFalse(widgets["paint_cover"].winfo_manager())
        app._start_game_library_retroachievements_scan.assert_not_called()
        self.assertIsNone(app.tracker_overlay_after_id)
        self.assertIsNone(app.tracker_paint_cover_after_id)
        self.assertIs(self.visit("tracker"), page)
        self.assertFalse(page._preparing)
        self.assertIs(app.tracker_list_widgets["cell_overlays"]["table"], table)
        self.assertTrue(table.winfo_ismapped())
        self.assertIsNotNone(app.tracker_scan_after_id)

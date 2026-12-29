"""Check catalog reads and visible My Tracker cells against real SQLite and Tk."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class CatalogReadTests(unittest.TestCase):
    def test_keyed_read_matches_catalog_without_decoding_unrelated_records(self):
        folder = self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))
        db = tracker.TrackerDatabase(Path(folder) / "catalog.db")
        games = [
            dict(title=f"Game {i}", smwc_id=str(i), author="Test", total_exits=i,
                 tags="test", screenshots=[f"https://example.org/{i}.png"])
            for i in (2, 1, 3)
        ]
        db.refresh_from_smwcentral(games, "2026-06-02T12:00:00-05:00", "test")
        rows = db.load_catalog()
        self.assertEqual([record["title"] for record in rows], ["Game 1", "Game 2", "Game 3"])
        first = rows[0]
        with patch.object(tracker, "smwc_author_text", wraps=tracker.smwc_author_text) as decode:
            self.assertEqual(db.get_catalog_game(first["catalog_key"]), first)
            self.assertIsNone(db.get_catalog_game("missing"))
            self.assertEqual(decode.call_count, 1)
        first["screenshots"].clear()
        self.assertEqual(db.load_catalog()[0]["screenshots"], ["https://example.org/1.png"])
        with db.connect() as connection:
            connection.execute(
                "UPDATE catalog_hacks SET screenshots_json=? WHERE catalog_key=?",
                ('["https://example.org/updated.png", "file:///untrusted"]', first["catalog_key"]),
            )
        self.assertEqual(db.get_catalog_game(first["catalog_key"])["screenshots"],
                         ["https://example.org/updated.png"])


class TrackerViewportTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        root.geometry("1200x390+0+0")
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app.config = {}
        app.main_ui_scale = 1
        app.appearance_var = tk.StringVar(root, "dark")
        app.tracker_paint_cover_after_id = None
        app.tracker_overlay_retry_count = 0
        app.tracker_list_records = {}
        columns = ("title", "author", "difficulty", "type", "exits", "deaths",
                   "percentage", "rating", "playtime", "started", "completed", "smwc_rating")
        tree = self.tree = ttk.Treeview(root, columns=columns)
        for col in ("#0", *columns):
            tree.column(col, width=92)
        tree.pack(fill="both", expand=True)
        for i in range(500):
            iid = f"tracked::{i}"
            app.tracker_list_records[iid] = dict(title=f"Hack {i}", difficulty="Expert")
            tree.insert("", "end", iid=iid, text=str(i), values=(f"Hack {i}", "Tester", "Expert"))
        app.tracker_list_widgets = dict(tree=tree)
        tree.configure(yscrollcommand=lambda *_: app._sync_tracker_overlay_scroll())
        root.update()
        app._render_tracker_cell_overlays()
        root.update()
        self.canvas = app.tracker_list_widgets["cell_overlays"]["table"]

    def assert_first_row(self):
        w = self.app.tracker_list_widgets
        row = round(self.tree.yview()[0] * 500)
        self.assertEqual(w["overlay_first_row"], row)
        self.assertEqual(self.canvas.canvasy(0), row * w["overlay_row_height"])
        first = self.tree.identify_row(w["overlay_origin_y"] + 5)
        event = SimpleNamespace(widget=self.canvas, y=5)
        self.assertEqual(self.app._tracker_overlay_iid_at_event(event), first)
        drawn = self.canvas.find_withtag(f"tracker_row_{row}")
        self.assertIn(self.tree.set(first, "title"), [
            self.canvas.itemcget(item, "text") for item in drawn if self.canvas.type(item) == "text"
        ])

    def test_first_paint_and_scroll_work_only_on_visible_rows(self):
        w = self.app.tracker_list_widgets
        self.assertLess(len(w["overlay_painted_rows"]), 40)
        self.assert_first_row()
        with patch.object(self.tree, "get_children", side_effect=AssertionError("full table scan")), \
                patch.object(self.app, "_draw_tracker_cell_overlay",
                             wraps=self.app._draw_tracker_cell_overlay) as draw:
            self.tree.yview_scroll(1, "units")
            self.root.update()
            self.assert_first_row()
            self.assertEqual(draw.call_count, 13)
            self.assertFalse(self.canvas.find_withtag("tracker_row_0"))
            for position in (.5, 1., .3, .0):
                self.tree.yview_moveto(position)
                self.root.update()
                self.assert_first_row()
                self.assertLess(len(self.canvas.find_all()), 40 * 13 * 8)

    def test_reordered_and_remove_rows_stay_aligned_after_scroll(self):
        w = self.app.tracker_list_widgets
        self.tree.move("tracked::499", "", 0)
        w["remove_mode"] = True
        self.app.appearance_var.set("light")
        self.app._render_tracker_cell_overlays()
        self.root.update()
        self.assert_first_row()
        self.assertIn("tracked::499", w["remove_checkbox_boxes"])
        self.tree.yview_moveto(.5)
        self.root.update()
        self.assert_first_row()
        self.assertNotIn("tracked::499", w["remove_checkbox_boxes"])
        self.assertIn("tracked::249", w["remove_checkbox_boxes"])

"""Exercise narrow Star Road cards using real font metrics and local artwork."""
from itertools import combinations, product
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock

from smw_dashboard_modes import MODE_TITLES
from smw_star_layout import mode_columns
from smw_star_road import StarRoad


class NarrowCardTests(unittest.TestCase):
    def setUp(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        b = self.board = StarRoad.__new__(StarRoad)
        tk.Canvas.__init__(b, root, width=1, height=1)
        b.base = Path(__file__).resolve().parents[1]
        b._images, b._fonts, b.actions = {}, {}, {}
        b.tr = str
        b.app = SimpleNamespace(
            _open_dashboard_game_action=Mock(), open_game_library=Mock(),
            _open_current_game_in_library=Mock(), non_smw_mode_active=False,
            add_current_hack_to_tracker=Mock(), finish_game_timer=Mock(), complete_in_spreadsheet=Mock(),
            _dashboard_game_modes=lambda: [
                (key[5:], name, "time_capsule_icon.png", Mock())
                for key, name in MODE_TITLES.items()],
            _game_mode_definitions=lambda: [(0, "Mode description", 0, 0, 0, 0, 0, key[5:])
                                            for key in MODE_TITLES])

    def card(self, key, width, height, scale, editing):
        b = self.board
        b.delete("all")
        b._images.clear()
        b.actions.clear()
        b.editor, b.group, b.s = editing, key, scale
        b.boxes = {key: (16, 31, b.px(width), b.px(height))}
        return b

    def labels(self):
        b = self.board
        x, y, w, h = b.boxes[b.group]
        elements = [(b.itemcget(i, "text") if b.type(i) == "text" else "icon", b.bbox(i))
                    for i in b.find_all() if b.type(i) in ("image", "text")]
        for label, (l, t, r, bottom) in elements:
            self.assertTrue(x <= l < r <= x+w and y <= t < bottom <= y+h, (label, (l, t, r, bottom)))
        if b.editor:
            elements.append(("remove", (x+w-b.px(53), y, x+w-b.px(27), y+b.px(21))))
            elements.append(("drag", (x+w//2-b.px(26), y, x+w//2+b.px(26), y+b.px(13))))
        for (name, a), (other, c) in combinations(elements, 2):
            # Tk includes a small margin around each text bounding box.
            self.assertTrue(a[2] <= c[0]+2 or c[2] <= a[0]+2 or
                            a[3] <= c[1]+2 or c[3] <= a[1]+2, (name, a, other, c))
        for name, (_, (l, t, r, bottom), _) in b.actions.items():
            self.assertTrue(x <= l < r <= x+w and y <= t < bottom <= y+h, name)
        return [name for name, _ in elements]

    def test_current_run_keeps_each_timer_and_counter_readable(self):
        values = ("123:45:56", "00:59:23", "123,456", "789")
        for width, height, scale, editing in product((230, 349, 350), (224, 300, 350, 630),
                                                      (.82, 1, 1.5), (False, True)):
            with self.subTest(width=width, height=height, scale=scale, editing=editing):
                b = self.card("stats", width, height, scale, editing)
                b._stats()
                for (x, cy, span, size), value in zip(b.stat_rects, values):
                    b._text(x, cy, value, span, size)
                b._progress("Current exit", "119 / 120", "99%", False)
                labels = self.labels()
                self.assertEqual(labels.count("icon"), 4)
                for name in (*values, "Game Time", "Level Time", "Game Deaths", "Level Deaths",
                             "Game Library", "Complete Hack", "Current exit"):
                    self.assertIn(name, labels)
                self.assertTrue(any("119 / 120" in t and "99%" in t for t in labels))
                self.assertEqual(set(b.actions), {"library", "complete"})

    def test_queue_keeps_three_thumbnails_and_actions_and_stacks_difficulty(self):
        items = [(title, "Intermediate") for title in ("Donut Plains 1", "Forest", "Star World 4")]
        for height, scale, editing in product((116, 215), (.82, 1, 1.5), (False, True)):
            with self.subTest(height=height, scale=scale, editing=editing):
                b = self.card("queue", 230, height, scale, editing)
                b._queue(items, True)
                labels = self.labels()
                self.assertEqual(labels.count("icon"), 3)
                self.assertTrue(all(title in labels for title, _ in items))
                self.assertEqual(labels.count("Intermediate"), 3 if height == 215 else 0)
                self.assertEqual(set(b.actions), {"queue_library", "row0", "row1", "row2"})
                b.actions["row2"][2]()
                b.app._open_dashboard_game_action.assert_called_with("recent", 2)

    def test_header_and_save_leave_room_for_editor_handles(self):
        for scale, editing in product((.82, 1, 1.5), (False, True)):
            with self.subTest(scale=scale, editing=editing):
                b = self.card("header", 230, 116, scale, editing)
                b._header("Chocolate Island 1", "Sample", "Kaizo", "Hard", "Live session", "")
                self.assertIn("Chocolate Island 1", self.labels())
                self.assertEqual(set(b.actions), {"details", "game0", "game1"})
                b = self.card("save", 230, 72, scale, editing)
                b._sram("Last saved today at 5:34:21 PM on Multisystem 2 · level clear.", "#ffffff")
                self.assertIn("5:34:21 PM", " ".join(self.labels()))
                self.assertIn("sram_details", b.actions)

    def test_verified_save_badge_fits_minimum_card_and_updates_color(self):
        stamp = datetime.now().astimezone().replace(hour=11, minute=56, second=58)
        for width, height, scale, editing in product((230, 370, 550), (72, 112), (.82, 1, 1.5), (False, True)):
            with self.subTest(width=width, height=height, scale=scale, editing=editing):
                b = self.card("save", width, height, scale, editing)
                b._panel_inset = b.px(4)
                b.app.config = {}
                b.app._translate_ui_text = str
                b.app._manual_mister_sram_save = Mock()
                b.app._mister_manual_save_pending = False
                b.app._mister_dashboard_notice = (("console", "game"), "", "green")
                b.app._mister_sram_saved_record = lambda: dict(
                    saved_at=stamp.isoformat(), live_verified_bytes=2048, verified_bytes=2048)
                b._sram("Last saved today at 11:56:58 AM on Multisystem 2 · level clear.", "#ffffff")
                labels = " ".join(self.labels())
                self.assertIn("✓ Saved", labels)
                self.assertNotIn("sram_save", b.actions)
                self.assertIn("11:56:58 AM", labels)
                fills = [b.itemcget(i, "fill") for i in b.find_all() if b.type(i) == "polygon"]
                self.assertEqual(fills, [b.colors["green"]])
                b.delete("all")
                warning = "Save manually. The live SRAM buffer is blank."
                b.app._mister_dashboard_notice = (("console", "game"), warning, "red")
                b._sram(warning, "#ffffff")
                labels = " ".join(self.labels())
                self.assertIn("Save manually", labels)
                self.assertNotIn("✓", labels)
                fills = [b.itemcget(i, "fill") for i in b.find_all() if b.type(i) == "polygon"]
                if editing:
                    self.assertEqual(fills, [b.colors["red"]])
                    self.assertNotIn("sram_save", b.actions)
                    continue
                self.assertEqual(fills, [b.colors["red"], b.colors["purple"]])
                self.assertIn("Save now", labels)
                _, (l, t, r, bottom), _ = b.actions["sram_save"]
                self.assertLess(b.actions["sram_details"][1][2], l)
                point = SimpleNamespace(x=(l+r)/2, y=(t+bottom)/2)
                self.assertEqual(b._hit(point), "sram_save")
                b = self.card("save", width, height, scale, editing)
                b.app._mister_manual_save_pending = True
                b._sram(warning, "#ffffff")
                self.assertIn("Saving…", self.labels())
                self.assertNotIn("sram_save", b.actions)
                self.assertIsNone(b._hit(point))

    def test_mode_titles_wrap_at_minimum_width(self):
        key = "mode_mario_kaizo_challenge"
        for scale, editing in product((.82, 1, 1.5), (False, True)):
            with self.subTest(scale=scale, editing=editing):
                b = self.card(key, 160, 60, scale, editing)
                b._mode_shortcuts()
                self.assertIn(MODE_TITLES[key], " ".join(self.labels()))
                self.assertIn("shortcut_"+key, b.actions)
                width = 230
                rows = len(MODE_TITLES) // mode_columns(round(width*scale), scale)
                b = self.card("modes", width, 44+rows*47, scale, editing)
                b._game_modes()
                labels = " ".join(self.labels())
                for title in MODE_TITLES.values():
                    self.assertIn(title, labels)
                self.assertEqual(set(b.actions), set(MODE_TITLES))

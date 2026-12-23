"""Pixel-level alignment checks for the live dashboard editor."""

import json
import unittest

from smw_dashboard import (COLUMNS, DashboardGrid, Cell, normalize_panels, panel_positions)


class DashboardSnapTests(unittest.TestCase):
    def setUp(self):
        self.grid = DashboardGrid(1760, 8, 1)
        self.slots = {"game_time": Cell(0, 0, 4, 3), "level_time": Cell(4, 0, 4, 3),
                      "current_exit": Cell(8, 0, 4, 3)}

    def test_gutters_match_exactly_on_fractional_scaling(self):
        for width, scale in ((1365, .875), (1709, 1.25), (1997, 1.5)):
            grid = DashboardGrid(width, round(scale * 9), scale)
            a, b, c = (grid.box(cell) for cell in self.slots.values())
            below = grid.box(Cell(0, 3, 8, 2))
            self.assertEqual(b[0] - a[0] - a[2], grid.gap)
            self.assertEqual(c[0] - b[0] - b[2], grid.gap)
            self.assertEqual(c[0] + c[2], width)
            self.assertEqual(below[1] - a[3], grid.gap)
            self.assertEqual(below[2], b[0] + b[2])

    def test_saved_mister_rows_fit_after_edit_headers_are_removed(self):
        grid = DashboardGrid(3633, 15, 1.75)
        rows = {"sram": 0, "timeline": 3, "run": 7}
        panels = normalize_panels()
        for p in panels:
            p["visible"] = p["id"] in rows
            if p["visible"]:
                p["cell"] = [0, rows[p["id"]]]
        snapshot = json.dumps(panels)
        positions = panel_positions(panels, grid.width, grid=True)
        edit = grid.arrange(panels, positions, {"sram": 224, "timeline": 340, "run": 470},
                            240, editing=True)
        self.assertEqual({k: slot.row for k, slot in edit.items()}, rows)
        sizes = {"sram": 145, "timeline": 290, "run": 430}
        home = grid.arrange(panels, positions, sizes, 240)
        sram, timeline, run = (grid.box(home[key]) for key in rows)
        self.assertEqual(timeline[1] - sram[1] - sram[3], grid.gap)
        self.assertEqual(run[1] - timeline[1] - timeline[3], grid.gap)
        self.assertEqual((sram[3], timeline[3]), (209, 321))
        other = panel_positions(panels, grid.width, unavailable={"sram"}, grid=True)
        self.assertEqual(grid.arrange(panels, other, sizes, 240)["timeline"].row, 0)
        self.assertEqual(json.dumps(panels), snapshot)

    def test_only_wholly_empty_rows_close_and_side_by_side_cards_stay_aligned(self):
        slots = {"left": Cell(0, 0, 4, 2), "right": Cell(4, 0, 8, 4),
                 "below": Cell(0, 2, 4, 1), "a": Cell(0, 6, 6, 3), "b": Cell(6, 6, 6, 2),
                 "full": Cell(0, 11, 12, 4)}
        panels = [{"id": k, "cell": [v.col, v.row]} for k, v in slots.items()]
        result = self.grid._fit_display_rows(slots, panels)
        self.assertEqual(result["below"], slots["below"])
        self.assertEqual(result["a"], (0, 4, 6, 3))
        self.assertEqual(result["b"], (6, 4, 6, 2))
        self.assertEqual(result["full"], (0, 7, 12, 4))

    def test_occupied_drop_swaps_equal_cards_without_moving_others(self):
        slots = self.grid.resolve(self.slots, "game_time", self.slots["level_time"])
        self.assertEqual(slots["game_time"], self.slots["level_time"])
        self.assertEqual(slots["level_time"], self.slots["game_time"])
        self.assertEqual(slots["current_exit"], self.slots["current_exit"])

    def test_crowded_drop_uses_only_available_grid_spaces(self):
        for col in range(7):
            for row in range(4):
                target = Cell(col, row, 6, 4)
                slots = self.grid.resolve(self.slots, "game_time", target)
                self.assertEqual(slots["game_time"], target)
                self.assertEqual(set(slots), set(self.slots))
                for key, cell in slots.items():
                    self.assertLessEqual(cell.col + cell.cols, COLUMNS)
                    self.assertGreaterEqual(min(cell.col, cell.row), 0)
                    self.assertFalse(any(cell.overlaps(v) for k,v in slots.items() if k != key))

    def test_resize_keeps_opposite_corner_and_minimum_size(self):
        for corner in ("nw", "ne", "sw", "se"):
            cell = Cell(3, 2, 5, 5)
            dx = -1 if "w" in corner else 1
            dy = -1 if "n" in corner else 1
            grown = self.grid.resize(cell, corner, dx, dy, 3, 2)
            self.assertEqual(grown, (3 - int(dx < 0), 2 - int(dy < 0), 6, 6))
            shrunk = self.grid.resize(cell, corner, -dx * 10, -dy * 10, 3, 2)
            self.assertEqual(shrunk[2:], (3, 2))
            self.assertEqual(shrunk[:2], (3 + 2*int(dx < 0), 2 + 3*int(dy < 0)))

    def test_grid_clamps_to_board_and_maximum_height(self):
        cell = Cell(4, 2, 5, 3)
        self.assertEqual(self.grid.move(cell, -100, -100, 15), (0, 0, 5, 3))
        self.assertEqual(self.grid.move(cell, 100, 100, 15), (7, 15, 5, 3))
        self.assertEqual(self.grid.resize(cell, "nw", -100, -100, 3, 2), (0, 0, 9, 5))
        self.assertEqual(self.grid.resize(cell, "se", 100, 100, 3, 2, True), (4, 2, 8, 6))

    def test_bad_slots_are_ignored_and_well_formed_slots_round_trip(self):
        for invalid in ([0], [1,2,3], [0,False], [-1,0], [0,1.2], [12,0], [0,100000], {}):
            rows = normalize_panels([{"id": "banner", "cell": invalid}])
            row = next(p for p in rows if p["id"] == "banner")
            self.assertNotIn("cell", row)
        rows = normalize_panels([{"id": "banner", "cell":[0, 7]}])
        saved = normalize_panels(json.loads(json.dumps(rows)))
        self.assertEqual(next(p for p in saved if p["id"] == "banner")["cell"], [0, 7])

    def test_pre_grid_positions_resolve_without_rewriting_the_original(self):
        rows = normalize_panels()
        for p in rows:
            p["visible"] = p["id"] in self.slots
            if p["visible"]:
                p.update(width=33, x=.26, y=113)
        snapshot = json.dumps(rows)
        for width in (1760, 350, 1760):
            positions = panel_positions(rows, width, grid=True)
            cells = DashboardGrid(width, 8, 1).arrange(rows, positions, dict.fromkeys(positions, 130), 220)
            self.assertEqual(len(cells), 3)
            self.assertEqual(next(iter(cells.values())).row, 2)
            for key, slot in cells.items():
                self.assertFalse(any(slot.overlaps(v) for k,v in cells.items() if k != key))
        self.assertEqual(json.dumps(rows), snapshot)

    def test_precise_sizes_survive_save_and_reload_at_fractional_display_scale(self):
        raw = [{"id": "game_time", "visible": True, "width": 31.625, "height": 163.75,
                "x": 0.413, "y": 208.5}]
        saved = normalize_panels(raw)
        reloaded = normalize_panels(json.loads(json.dumps(saved)))
        self.assertEqual(next(item for item in reloaded if item["id"] == "game_time"), raw[0])

    def test_invalid_numeric_dimensions_still_use_the_defaults(self):
        for invalid in (float("inf"), float("nan"), -1, True, "23.75"):
            with self.subTest(value=invalid):
                items = normalize_panels([{"id": "game_time", "width": invalid, "height": invalid}])
                item = next(row for row in items if row["id"] == "game_time")
                self.assertEqual((item["width"], item["height"]), (25, 0))

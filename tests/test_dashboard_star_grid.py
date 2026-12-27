"""Check the illustrated dashboard's snap grid without starting the tracker."""

from copy import deepcopy
from itertools import combinations, product
import json
import unittest

from smw_dashboard_modes import MODE_TITLES
from smw_star_layout import (
    CARDS, HEIGHT_LIMITS, MIN_CARD_WIDTH, MIN_SHORTCUT_WIDTH, StarGrid,
    board_layout, grid_edit, grid_layout, mode_columns, normalize_layout,
)


class StarGridTests(unittest.TestCase):
    viewport = (1500, 930, .8, True, False)

    def check_board(self, args, layout):
        scale, boxes, height = board_layout(*args, layout)
        visible = set(layout["order"]) - set(layout["hidden"])
        if not args[3]:
            visible.discard("save")
        self.assertEqual(set(boxes), visible)
        grid = StarGrid(args[0], scale)
        slots = grid.slots(layout, args[3])
        # Compute the dashed lattice independently so a shared inset in the
        # layout and helper methods cannot make a misaligned card pass.
        margin, top, step = round(22*scale), round(8*scale), round(32*scale)
        xs = [margin + (i*(args[0]-2*margin)+12)//24 for i in range(25)]
        for key, (x, y, w, h) in boxes.items():
            self.assertTrue(0 <= x < x+w <= args[0] and 0 <= y < y+h <= height, key)
            col, row, cols, rows = grid.mirror(slots[key]) if args[4] else slots[key]
            self.assertEqual((x, x+w), (xs[col], xs[col+cols]), key)
            self.assertEqual((y, y+h), (top+row*step, top+(row+rows)*step), key)
            minimum = MIN_SHORTCUT_WIDTH if key in MODE_TITLES else MIN_CARD_WIDTH
            self.assertGreaterEqual(w, round(minimum*scale), key)
            min_h = HEIGHT_LIMITS[key][0]
            if key == "modes":
                min_h = 44 + 47 * (len(MODE_TITLES) // mode_columns(w, scale))
            self.assertGreaterEqual(h, round(min_h*scale), key)
        for a, b in combinations(boxes, 2):
            x, y, w, h = boxes[a]
            u, v, r, t = boxes[b]
            self.assertTrue(x+w <= u or u+r <= x or y+h <= v or v+t <= y, (a, b, boxes))
        return boxes

    def test_old_layout_becomes_integral_cells_and_survives_json(self):
        old = {"order": [*CARDS, *MODE_TITLES], "split": 44,
               "heights": {"music": 276, "stats": 305}, "hidden": ["queue"]}
        original = deepcopy(old)
        draft = grid_layout(*self.viewport, old)
        self.assertEqual(old, original)
        self.assertEqual(draft["grid_columns"], 24)
        self.assertEqual(draft["grid_step"], 32)
        boxes = self.check_board(self.viewport, draft)
        for key in boxes:
            col, row, cols, rows = draft["cells"][key]
            self.assertTrue(all(type(n) is int for n in (col, row, cols, rows)))
            self.assertTrue(0 <= col < col+cols <= 24 and 0 <= row < row+rows)
        restored = normalize_layout(json.loads(json.dumps(draft)))
        self.assertEqual(self.check_board(self.viewport, restored), boxes)
        self.assertEqual(grid_layout(*self.viewport, restored)["cells"], draft["cells"])

    def test_unmarked_build_39_cells_migrate_once_including_inactive_and_hidden_cards(self):
        old = {"cells": {"header": [0, 0, 12, 10], "music": [0, 10, 7, 20],
                         "stats": [7, 10, 5, 22], "queue": [0, 30, 7, 10], "save": [7, 32, 5, 8]},
               "hidden": ["queue"]}
        original = deepcopy(old)
        args = (1370, 850, .75, False, False)
        converted = grid_layout(*args, old)
        self.assertEqual(original, old)
        self.assertEqual(converted["grid_columns"], 24)
        self.assertEqual(converted["grid_step"], 32)
        self.assertEqual(converted["cells"], {
            "header": [0, 0, 24, 5], "music": [0, 5, 14, 10], "stats": [14, 5, 10, 11],
            "queue": [0, 15, 14, 5], "save": [14, 16, 10, 4],
        })
        restored = normalize_layout(json.loads(json.dumps(converted)))
        self.assertEqual(converted, restored)
        restored["hidden"].remove("queue")
        args = (*args[:3], True, False)
        boxes = self.check_board(args, restored)
        self.assertEqual(sum(boxes["music"][1::2]), boxes["queue"][1])
        self.assertEqual(sum(boxes["stats"][1::2]), boxes["save"][1])

    def test_build_40_and_41_fine_rows_snap_shared_boundaries_once(self):
        # Rounding the header's height in isolation would give six rows and
        # push both cards below it off their shared boundary at row six.
        old = {"grid_columns": 24, "cells": {
            "header": [0, 3, 24, 22], "music": [0, 25, 11, 31], "stats": [11, 25, 13, 35],
            "queue": [0, 56, 11, 17], "save": [11, 60, 13, 12],
        }}
        original = deepcopy(old)
        converted = grid_layout(*self.viewport, old)
        self.assertEqual(original, old)
        self.assertEqual(converted["grid_step"], 32)
        self.assertEqual(converted["cells"], {
            "header": [0, 1, 24, 5], "music": [0, 6, 11, 8], "stats": [11, 6, 13, 9],
            "queue": [0, 14, 11, 4], "save": [11, 15, 13, 3],
        })
        restored = normalize_layout(json.loads(json.dumps(converted)))
        self.assertEqual(restored, converted)
        boxes = self.check_board(self.viewport, restored)
        self.assertEqual(sum(boxes["header"][1::2]), boxes["music"][1])
        self.assertEqual(sum(boxes["music"][::2]), boxes["stats"][0])
        self.assertEqual(sum(boxes["queue"][1::2]), sum(boxes["save"][1::2]))

    def test_four_neighboring_corners_meet_at_one_intersection_after_reload(self):
        layout = normalize_layout({"grid_columns": 24, "grid_step": 32, "hidden": ["header"],
                                   "cells": {"music": [0, 0, 13, 9], "stats": [13, 0, 11, 9],
                                             "queue": [0, 9, 13, 4], "save": [13, 9, 11, 4]}})
        for width, scale, mirror in product((1371, 1493), (.75, 1.25), (False, True)):
            with self.subTest(width=width, scale=scale, mirror=mirror):
                args = (width, 930, scale, True, mirror)
                restored = grid_layout(*args, json.loads(json.dumps(layout)))
                boxes = self.check_board(args, restored)
                corners = [{(x+dx, y+dy) for dx, dy in product((0, w), (0, h))}
                           for x, y, w, h in boxes.values()]
                self.assertEqual(len(set.intersection(*corners)), 1)

    def test_one_visible_step_moves_or_resizes_on_each_axis(self):
        for scale, mirror in product((.75, .8, 1.25), (False, True)):
            with self.subTest(scale=scale, mirror=mirror):
                args = (1472, 920, scale, False, mirror)
                draft = normalize_layout({"grid_columns": 24, "grid_step": 32,
                                          "cells": {"header": [4, 3, 12, 6]},
                                          "hidden": ["music", "stats", "queue", "save"]})
                grid = StarGrid(args[0], board_layout(*args, draft)[0])
                self.assertEqual(grid.step, round(32*grid.scale))
                original = self.check_board(args, draft)["header"]
                for corner in ("", "se", "nw"):
                    self.assertIsNone(grid_edit(*args, draft, "header", corner,
                                                int(.49*grid.pitch), int(.49*grid.step)))
                    moved = grid_edit(*args, draft, "header", corner, 0, round(grid.step))
                    self.assertIsNotNone(moved)
                    self.assertEqual(moved["cells"]["header"], {
                        "": [4, 4, 12, 6], "se": [4, 3, 12, 7], "nw": [4, 4, 12, 5],
                    }[corner])
                    x, y, w, h = self.check_board(args, moved)["header"]
                    self.assertEqual((x, w), original[::2])
                    if corner == "nw":
                        self.assertEqual(y+h, original[1]+original[3])
                    elif corner == "se":
                        self.assertEqual(y, original[1])
                    # Odd rows at fractional DPI must be saved as-is.
                    self.assertEqual(normalize_layout(json.loads(json.dumps(moved))), moved)
                right = grid_edit(*args, draft, "header", "", round(grid.pitch), 0)
                self.assertEqual(right["cells"]["header"], [3 if mirror else 5, 3, 12, 6])
                resized = grid_edit(*args, draft, "header", "se", round(grid.pitch), 0)
                self.assertEqual(resized["cells"]["header"], [3 if mirror else 4, 3, 13, 6])
                self.check_board(args, right)
                self.check_board(args, resized)

    def test_drag_snaps_into_empty_rows_and_small_pointer_jitter_is_ignored(self):
        draft = grid_layout(*self.viewport, {})
        original = deepcopy(draft)
        before = self.check_board(self.viewport, draft)
        moved = grid_edit(*self.viewport, draft, "queue", "", 0, 95)
        self.assertIsNotNone(moved)
        after = self.check_board(self.viewport, moved)
        self.assertGreater(after["queue"][1], before["queue"][1])
        self.assertEqual(after["queue"][2:], before["queue"][2:])
        self.assertEqual(after["music"], before["music"])
        self.assertEqual(draft, original)
        jitter = grid_edit(*self.viewport, moved, "queue", "", 1, -1)
        self.assertEqual(self.check_board(self.viewport, jitter or moved), after)

    def test_horizontal_motion_clamps_to_board_even_when_mirrored(self):
        for mirrored in (False, True):
            args = (*self.viewport[:4], mirrored)
            draft = grid_layout(*args, {"hidden": ["queue", "stats", "save"]})
            thin = grid_edit(*args, draft, "music", "se", -9000, 0)
            before = self.check_board(args, thin)
            x, y, w, h = before["music"]
            self.assertLess(w, before["header"][2])
            moved = grid_edit(*args, thin, "music", "", 9000, 0)
            after = self.check_board(args, moved)
            self.assertGreater(after["music"][0], x)
            self.assertEqual(after["music"][1:], (y, w, h))
            self.assertAlmostEqual(after["music"][0]+w, sum(before["header"][::2]), delta=1)
            back = grid_edit(*args, moved, "music", "", -9000, -9000)
            self.assertEqual(self.check_board(args, back)["music"][:2], before["header"][:2])

    def test_resize_into_neighbor_keeps_the_grabbed_card_and_all_neighbors(self):
        draft = grid_layout(*self.viewport, {})
        initial = self.check_board(self.viewport, draft)
        enlarged = grid_edit(*self.viewport, draft, "music", "se", 300, 120)
        final = self.check_board(self.viewport, enlarged)
        self.assertEqual(final["music"][:2], initial["music"][:2])
        self.assertGreater(final["music"][2], initial["music"][2])
        self.assertGreater(final["music"][3], initial["music"][3])
        self.assertNotEqual(final["stats"], initial["stats"])
        self.assertNotEqual(final["queue"], initial["queue"])

    def test_narrow_drop_uses_visible_neighbors_instead_of_old_wide_positions(self):
        args = (690, 960, .8, True, False)
        draft = normalize_layout({"hidden": ["header", "save"], "cells": {
            "music": [0, 0, 2, 20], "stats": [2, 0, 2, 20], "queue": [4, 0, 2, 20],
        }})
        # Three equal tiles fit on the wide monitor. On a smaller screen the
        # first two grow and the queue moves into a second row.
        before = self.check_board(args, draft)
        self.assertGreater(before["queue"][1], before["music"][1])
        edited = grid_edit(*args, draft, "queue", "", -9000, -9000)
        after = self.check_board(args, json.loads(json.dumps(edited)))
        self.assertEqual(after["queue"][:2], before["music"][:2])

    def test_each_corner_keeps_its_opposite_edge_fixed_when_shrinking(self):
        for corner, mirrored in product(("nw", "sw", "ne", "se"), (False, True)):
            with self.subTest(corner=corner, mirrored=mirrored):
                args = (*self.viewport[:4], mirrored)
                draft = grid_layout(*args, {"heights": {"header": 240}})
                x, y, w, h = self.check_board(args, draft)["header"]
                dx = 260 if "w" in corner else -260
                dy = 50 if "n" in corner else -50
                edited = grid_edit(*args, draft, "header", corner, dx, dy)
                left, top, width, height = self.check_board(args, edited)["header"]
                self.assertLess(width, w)
                self.assertLess(height, h)
                self.assertEqual(left + (width if dx > 0 else 0), x + (w if dx > 0 else 0))
                self.assertEqual(top + (height if dy > 0 else 0), y + (h if dy > 0 else 0))

    def test_malformed_cells_recover_without_losing_the_valid_anchor(self):
        anchor = [0, 0, 12, 12]
        broken = {"order": list(CARDS), "cells": {
            "header": anchor, "queue": [3, -1, 4, 8], "music": [11, 0, 2, 10],
            "save": [True, 0, 3, 5], "stats": None, "modes": [2, 0, 3, 0],
            "removed_widget": [1, 0, 2, 10],
        }}
        migrated = [0, 0, 24, 6]
        self.assertEqual(normalize_layout(broken)["cells"], {"header": migrated})
        recovered = grid_layout(*self.viewport, broken)
        self.assertEqual(recovered["cells"]["header"], migrated)
        self.check_board(self.viewport, recovered)

    def test_hidden_and_inactive_cells_survive_an_unrelated_edit(self):
        draft = grid_layout(*self.viewport, {})
        saved = deepcopy(draft["cells"])
        draft["hidden"].append("queue")
        offline = (*self.viewport[:3], False, False)
        edited = grid_edit(*offline, draft, "header", "se", -280, 0)
        self.check_board(offline, edited)
        revived = normalize_layout(json.loads(json.dumps(edited)))
        for key in ("queue", "save"):
            self.assertEqual(revived["cells"][key], saved[key])
        revived["hidden"].remove("queue")
        self.check_board(self.viewport, revived)

    def test_narrow_grouped_modes_and_shortcuts_reflow_without_rewriting_wide_cells(self):
        draft = grid_layout(*self.viewport, {"order": [*CARDS, *MODE_TITLES]})
        draft = grid_edit(*self.viewport, draft, "modes", "se", -9000, -9000)
        saved = deepcopy(draft)
        wide = self.check_board(self.viewport, draft)
        self.assertLess(wide["modes"][2], wide["header"][2])
        for width, scale, mister, swap in product((510, 880, 1480), (.75, 1.25),
                                                  (False, True), (False, True)):
            with self.subTest(width=width, scale=scale, mister=mister, swap=swap):
                self.check_board((width, 780, scale, mister, swap), draft)
        self.assertEqual(draft, saved)
        self.assertEqual(self.check_board(self.viewport, draft), wide)

    def test_new_tiles_fill_the_gap_beside_a_shortened_banner(self):
        args = self.viewport
        draft = grid_layout(*args, {})
        draft = grid_edit(*args, draft, "header", "se", -740, 0)
        shortcuts = list(MODE_TITLES)[:2]
        draft["order"].extend(shortcuts)
        result = grid_layout(*args, draft)
        self.assertEqual([result["cells"][k][:2] for k in shortcuts], [[12, 0], [18, 0]])
        self.assertEqual(result["cells"]["music"], draft["cells"]["music"])
        self.check_board(args, result)

    def test_half_pixel_edges_do_not_steal_width_from_a_minimum_card(self):
        # At this width, columns 12 and 20 land on half pixels exactly 309
        # pixels apart. Rounding to even would shrink the card to 308.
        layout = {"grid_columns": 24, "grid_step": 32, "cells": {"music": [12, 0, 8, 7]},
                  "hidden": ["header", "queue", "save", "stats"]}
        for mirror in (False, True):
            self.check_board((987, 740, 1.1, True, mirror), normalize_layout(layout))

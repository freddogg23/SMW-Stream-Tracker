"""Free placement and responsive fallback without a Tk window."""

from copy import deepcopy
from itertools import combinations
import json
import unittest

from smw_dashboard import normalize_panels, panel_positions, widget_boxes


def cards(**settings):
    panels = normalize_panels()
    for panel in panels:
        key = panel["id"]
        panel["visible"] = key in settings
        panel.update(settings.get(key, {}))
    return normalize_panels(panels)


def layout(panels, width=1200, scale=1, active=None, unavailable=()):
    def px(value):
        return round(value * scale)

    positions = panel_positions(panels, width, px, unavailable)
    heights = {p["id"]: px(p["height"] or 100) for p in panels if p["id"] in positions}
    return widget_boxes(panels, positions, width, heights, px(8), scale, active=active)


class WidgetPlacementTests(unittest.TestCase):
    def assert_layout_fits(self, boxes, width):
        for key, (x, y, w, h) in boxes.items():
            self.assertGreaterEqual(min(x, y), 0, key)
            self.assertGreater(min(w, h), 0, key)
            self.assertLessEqual(x + w, width, key)
        for (a, (x, y, w, h)), (b, (u, v, s, t)) in combinations(boxes.items(), 2):
            self.assertTrue(x + w <= u or u + s <= x or y + h <= v or v + t <= y,
                            (a, boxes[a], b, boxes[b]))

    def test_saved_coordinates_keep_intentional_gaps_at_different_scales(self):
        panels = cards(game_time={"x": 0.611, "y": 319}, level_time={"x": 0.137, "y": 57})
        restored = normalize_panels(json.loads(json.dumps(panels)))
        for width, scale in ((1200, 1), (1832, 1.5), (1341, 0.8)):
            with self.subTest(width=width, scale=scale):
                boxes = layout(restored, width, scale)
                self.assert_layout_fits(boxes, width)
                for key, x, y in (("game_time", 0.611, 319), ("level_time", 0.137, 57)):
                    self.assertAlmostEqual(boxes[key][0], width * x, delta=10)
                    self.assertAlmostEqual(boxes[key][1], scale * y, delta=1)

    def test_malformed_coordinates_fall_back_to_auto_layout_as_a_pair(self):
        for bad in ({"x": 0.2}, {"y": 10}, {"x": -0.1, "y": 20}, {"x": 1.1, "y": 20},
                    {"x": True, "y": 5}, {"x": "0.25", "y": 10}, {"x": 0, "y": False},
                    {"x": 0, "y": -1}, {"x": 0, "y": 50001}, {"x": float("nan"), "y": 0},
                    {"x": 0, "y": float("inf")}, {"x": [], "y": {}}):
            with self.subTest(bad=bad):
                panels = cards(game_time=bad)
                item = next(p for p in panels if p["id"] == "game_time")
                self.assertNotIn("x", item)
                self.assertNotIn("y", item)
                self.assertEqual(layout(panels), layout(cards(game_time={})))

    def test_dropped_card_keeps_occupied_destination_and_distant_card_stays_put(self):
        panels = cards(game_deaths={"x": 0.28, "y": 244, "height": 180},
                       level_deaths={"x": 0.28, "y": 244},
                       game_time={"x": 0.7, "y": 810})
        before = deepcopy(panels)
        boxes = layout(panels, active="level_deaths")
        self.assert_layout_fits(boxes, 1200)
        self.assertAlmostEqual(boxes["level_deaths"][0], 336, delta=10)
        self.assertAlmostEqual(boxes["level_deaths"][1], 244, delta=1)
        self.assertAlmostEqual(boxes["game_time"][0], 840, delta=10)
        self.assertAlmostEqual(boxes["game_time"][1], 810, delta=1)
        self.assertEqual(panels, before)

    def test_shrinking_and_restoring_the_window_does_not_rewrite_positions(self):
        panels = cards(game_time={"x": 0, "y": 0, "height": 155},
                       level_time={"x": 0.32, "y": 0},
                       current_exit={"x": 0.72, "y": 0},
                       song={"x": 0.35, "y": 212, "height": 130},
                       timeline={"x": 0, "y": 400, "height": 240})
        saved = deepcopy(panels)
        wide = layout(panels)
        for width in (850, 437, 200):
            boxes = layout(panels, width, scale=1.5)
            self.assertEqual(set(boxes), set(wide))
            self.assert_layout_fits(boxes, width)
        self.assertEqual(layout(panels), wide)
        self.assertEqual(panels, saved)

    def test_hidden_and_platform_only_cards_do_not_block_open_space(self):
        panels = cards(game_time={"x": 0.22, "y": 97}, sram={"x": 0, "y": 97},
                       game_deaths={"visible": False, "x": 0.22, "y": 97})
        expected = layout(cards(game_time={"x": 0.22, "y": 97}))
        self.assertEqual(layout(panels, unavailable={"sram"}), expected)
        self.assertEqual(layout(cards()), {})

    def test_new_automatic_card_does_not_push_an_anchored_card_out_of_the_way(self):
        panels = cards(game_time={}, level_time={"x": 0, "y": 0})
        boxes = layout(panels)
        self.assertEqual(boxes["level_time"][:2], (0, 0))
        self.assert_layout_fits(boxes, 1200)

    def test_crowded_drop_keeps_every_card_reachable_even_at_right_edge(self):
        keys = ("game_deaths", "level_deaths", "game_time", "level_time", "song", "current_exit")
        panels = cards(**{key: {"x": 1, "y": 0, "height": 110 + i * 17}
                          for i, key in enumerate(keys)})
        for width in (340, 1200):
            boxes = layout(panels, width, active="song")
            self.assertEqual(set(boxes), set(keys))
            self.assert_layout_fits(boxes, width)
            left, top, w, _ = boxes["song"]
            self.assertEqual((left + w, top), (width, 0))
            self.assertEqual(layout(panels, width, active="song"), boxes)

    def test_old_layout_still_uses_rows_until_a_widget_is_placed(self):
        panels = cards(timeline={"height": 158}, queue={"height": 220}, recent={"height": 170})
        boxes = layout(panels)
        self.assert_layout_fits(boxes, 1200)
        self.assertEqual(boxes["timeline"][1], 0)
        self.assertGreaterEqual(boxes["queue"][1], 158)
        self.assertEqual(boxes["queue"][1], boxes["recent"][1])
        self.assertLess(boxes["queue"][0], boxes["recent"][0])

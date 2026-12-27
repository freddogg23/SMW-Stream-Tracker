"""The Star Road game lists can coexist without changing the old list's identity."""

import json
import unittest
from unittest.mock import Mock, patch

import smw_dashboard_layouts as layouts
from smw_star_editor import StarRoadEditor
from smw_star_layout import CARDS, StarGrid, board_layout, grid_edit, grid_layout, normalize_layout


class RecentWidgetTests(unittest.TestCase):
    viewport = (1440, 850, .8, True, False)

    def editor(self, config):
        app = Mock(config=config, active_in_app_page=None, _translate_ui_text=str)
        app.main_canvas.yview.return_value = (0, 1)
        editor = StarRoadEditor(app, {})
        editor._refresh = Mock()
        editor.add_button = Mock()
        editor.add_button.winfo_rooty.return_value = editor.add_button.winfo_height.return_value = 10
        return editor

    def gallery(self, editor):
        menu = Mock()
        with patch("smw_star_editor.tk.Menu", side_effect=[menu, Mock()]), \
                patch("smw_star_editor.tk.BooleanVar", side_effect=lambda parent, value: value), \
                patch("smw_star_editor.star_menu.popup"):
            editor._gallery()
        return {item.kwargs["label"]: item.kwargs for item in menu.add_checkbutton.call_args_list}

    def test_each_menu_entry_controls_one_list_including_legacy_layouts(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                editor = self.editor({"star_road_recent": legacy})
                original, extra = ("Recently Played", "Up next") if legacy else ("Up next", "Recently Played")
                choices = self.gallery(editor)
                self.assertTrue(choices[original]["variable"])
                self.assertFalse(choices[extra]["variable"])
                self.assertFalse(any("instead of" in title for title in choices))
                choices[extra]["command"]()
                self.assertEqual(editor.selection, "recent")
                self.assertEqual(editor._title("queue"), original)
                self.assertEqual(editor._title("recent"), extra)
                self.assertTrue({"queue", "recent"} <= board_layout(*self.viewport, editor.layout)[1].keys())
                choices[original]["command"]()
                choices = self.gallery(editor)
                self.assertFalse(choices[original]["variable"])
                self.assertTrue(choices[extra]["variable"])
                choices[extra]["command"]()
                self.assertTrue({"queue", "recent"}.issubset(editor.layout["hidden"]))
                choices[extra]["command"]()
                self.assertEqual(editor.layout["order"].count("recent"), 1)

    def test_new_list_snaps_resizes_and_survives_named_layout_switch(self):
        old = grid_layout(*self.viewport, {"hidden": list(CARDS[:4])})
        old["cells"]["queue"] = [0, 0, 10, 4]
        config = {"star_road_recent": True, "star_road_layout": old}
        editor = self.editor(config)
        editor._toggle("recent")
        layout = grid_layout(*self.viewport, editor.layout)
        scale, boxes, _ = board_layout(*self.viewport, layout)
        grid = StarGrid(self.viewport[0], scale)
        self.assertEqual(boxes["recent"][0], sum(boxes["queue"][::2]))
        edited = grid_edit(*self.viewport, layout, "recent", "se", grid.pitch, grid.step)
        self.assertEqual(edited["cells"]["queue"], old["cells"]["queue"])
        self.assertEqual(edited["cells"]["recent"], [10, 0, 11, 5])
        editor.draft["star_road_layout"] = edited
        editor._toggle("queue")
        saved = layouts.save_star_layout(config, editor.draft, "Both lists")
        original = layouts.switch_star_layout(json.loads(json.dumps(saved)), "Star Road")
        self.assertEqual(original["star_road_layout"], old)
        restored = self.editor(layouts.switch_star_layout(original, "Both lists"))
        self.assertEqual(restored._title("recent"), "Up next")
        self.assertIn("queue", restored.layout["hidden"])
        restored._toggle("queue")
        self.assertEqual(normalize_layout(restored.layout)["cells"], edited["cells"])

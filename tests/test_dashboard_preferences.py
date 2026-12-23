import copy
import json
from types import SimpleNamespace
import tkinter as tk
import unittest

from smw_dashboard import DashboardSettings, normalize_panels, panel_positions


class PanelLayoutTests(unittest.TestCase):
    def test_default_layout_and_platform_only_card(self):
        panels = normalize_panels()
        self.assertEqual(panel_positions(panels, 1400, unavailable={"sram"}), {
            "banner": (0, 0, 100), "game": (1, 0, 100),
            "timeline": (2, 0, 100), "run": (3, 0, 100),
            "queue": (4, 0, 50), "recent": (4, 50, 50),
        })
        self.assertEqual(panel_positions(panels, 1400)["sram"], (2, 0, 100))

    def test_invalid_entries_are_ignored_and_missing_widgets_are_appended(self):
        saved = [None, {"id": []}, {"id": "retired"}, {"id": "run", "width": "third"},
                 {"id": "run", "visible": False}, {"id": "recent", "visible": False},
                 {"id": "game_time", "height": -30, "width": True},
                 {"id": "level_time", "height": 10**9, "width": 105}]
        clean = normalize_panels(saved)
        self.assertEqual([p["id"] for p in clean[:5]], ["banner", "game", "sram", "run", "recent"])
        self.assertEqual(clean[3], {"id": "run", "width": 100, "height": 0, "visible": True})
        self.assertFalse(clean[4]["visible"])
        for item in clean[5:7]:
            self.assertEqual((item["width"], item["height"], item["visible"]), (25, 0, False))
        self.assertEqual(normalize_panels("old format"), normalize_panels())
        self.assertEqual(normalize_panels(clean), clean)

    def test_old_saved_layout_keeps_order_and_hidden_banner(self):
        panels = normalize_panels([{"id":"run", "width":"half"},
                                   {"id":"queue", "width":"half"},
                                   {"id":"recent", "width":"full", "visible":False}], show_banner=False)
        self.assertEqual(panel_positions(panels, 1400, unavailable={"sram"}), {
            "game": (0, 0, 100), "run": (1, 0, 50), "queue": (1, 50, 50),
            "timeline": (2, 0, 100),
        })
        self.assertEqual(normalize_panels(json.loads(json.dumps(panels))), panels)

    def test_arbitrary_widths_and_heights_survive_a_narrow_window(self):
        panels = normalize_panels()
        widths = {"game_deaths": 23, "level_deaths": 27, "current_exit": 19, "game_time": 31}
        for panel in panels:
            panel["visible"] = panel["id"] in widths
            if panel["visible"]:
                panel.update(width=widths[panel["id"]], height=234)
        snapshot = copy.deepcopy(panels)
        self.assertEqual(panel_positions(panels, 1800), {
            "game_deaths": (0, 0, 23), "level_deaths": (0, 23, 27),
            "current_exit": (0, 50, 19), "game_time": (0, 69, 31),
        })
        for size in (310, 600, 950, 1240, 2000):
            positions = panel_positions(panels, size, lambda value: round(value * 1.5))
            occupied = set()
            for row, col, span in positions.values():
                self.assertLessEqual(col + span, 100)
                cells = {(row, c) for c in range(col, col + span)}
                self.assertTrue(occupied.isdisjoint(cells))
                occupied.update(cells)
        self.assertEqual(panels, snapshot)
        self.assertEqual(normalize_panels(snapshot), snapshot)
        for panel in panels:
            panel["visible"] = False
        self.assertEqual(panel_positions(panels, 1400), {})


class SettingsDraftTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.app = SimpleNamespace(
            _ui_px=int, _translate_ui_text=str, _wrap_settings_text=lambda w: None,
            _make_action_button=lambda host, **kwargs: tk.Button(
                host, text=kwargs["text"], command=kwargs["command"]),
            _ui_scale_percent=lambda: self.app.config.get("ui_scale_percent", 100),
            _edit_dashboard=self.edit_dashboard,
            config={"dashboard_panels": normalize_panels()},
        )
        self.editor_visits = 0

    def edit_dashboard(self):
        self.editor_visits += 1

    def draft(self):
        colors = dict.fromkeys(
            ("surface", "text_strong", "muted", "border", "green", "green_dark"), "black")
        return DashboardSettings(self.app, tk.Frame(self.root), colors, tk.Checkbutton,
                                 (80, 90, 100, 110, 125, 150))

    def test_customize_opens_editor_and_preserves_unsaved_display_choices(self):
        draft = self.draft()
        draft.start_compact.set(True)
        draft.scale.current(4)
        self.assertEqual(self.editor_visits, 0)
        draft.customize.invoke()
        self.assertEqual(self.editor_visits, 1)
        self.assertEqual(self.app.config, {"dashboard_panels": normalize_panels()})
        self.assertEqual(draft.values(), {"ui_scale_percent": 125, "start_compact": True})

    def test_settings_save_does_not_overwrite_layout_edited_after_open(self):
        draft = self.draft()
        draft.start_compact.set(True)
        draft.scale.current(4)
        self.app.config["dashboard_panels"][0]["visible"] = False
        self.app.config["dashboard_show_banner"] = False
        self.app.config.update(json.loads(json.dumps(draft.values())))
        self.assertFalse(self.app.config["dashboard_panels"][0]["visible"])
        self.assertFalse(self.app.config["dashboard_show_banner"])
        self.assertEqual(self.draft().values(), draft.values())

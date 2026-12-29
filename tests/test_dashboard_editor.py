"""Regression tests for direct manipulation of the live dashboard."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_dashboard import Cell, DashboardGrid, RUN_PARTS, normalize_panels, panel_positions
from smw_dashboard_editor import DashboardDraft, DashboardEditor


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.config = {"dashboard_panels": normalize_panels(), "dashboard_show_banner": True}
        self.draft = DashboardDraft(self.config)

    def test_layout_is_isolated_from_config_until_done(self):
        self.draft.item("run").update(width=43, height=371)
        self.draft.show_banner = False
        self.assertTrue(self.draft.move("queue", 3))
        values = self.draft.values()
        self.assertEqual(self.config["dashboard_panels"], normalize_panels())
        self.assertTrue(self.config["dashboard_show_banner"])
        self.assertEqual(panel_positions(values["dashboard_panels"], 1500)["run"], (3, 50, 43))
        self.assertFalse(values["dashboard_show_banner"])
        self.draft.item("run").update(width=100, height=0)
        restored = DashboardDraft(values).item("run")
        self.assertEqual((restored["width"], restored["height"]), (43, 371))

    def test_reordering_skips_hidden_cards_and_keeps_them_recoverable(self):
        self.draft.item("run")["visible"] = False
        self.assertTrue(self.draft.move("recent", 0))
        self.assertFalse(self.draft.move("run", 0))
        self.assertFalse(self.draft.move("recent", -1))
        self.assertFalse(self.draft.move("queue", 30))
        self.draft.item("run")["visible"] = True
        self.assertEqual([p["id"] for p in self.draft.visible()],
                         ["recent", "banner", "game", "sram", "run", "timeline", "queue"])

    def test_split_preserves_custom_widgets_and_allows_removing_one_metric(self):
        self.draft.set_visible("level_time", True)
        self.draft.item("level_time").update(width=34, height=211)
        self.draft.move("level_time", 0)
        self.draft.split_run()
        self.assertEqual(self.draft.visible()[0]["id"], "level_time")
        self.assertFalse(self.draft.item("run")["visible"])
        self.assertTrue(all(self.draft.item(k)["visible"] for k in RUN_PARTS))
        self.draft.set_visible("current_exit", False)
        restored = DashboardDraft(self.draft.values())
        self.assertFalse(restored.item("current_exit")["visible"])
        self.assertFalse(restored.item("run")["visible"])
        self.assertEqual(restored.item("level_time")["width"], 34)
        self.assertEqual(self.config["dashboard_panels"], normalize_panels())

    def test_detach_last_metric_and_recombine_without_duplicates(self):
        for key in RUN_PARTS:
            self.draft.set_visible(key, True)
        self.assertFalse(self.draft.item("run")["visible"])
        self.draft.set_visible("run", True)
        self.assertTrue(self.draft.item("run")["visible"])
        self.assertFalse(any(self.draft.item(k)["visible"] for k in RUN_PARTS))

    def test_save_uses_current_tracker_config_and_only_commits_after_success(self):
        app = object.__new__(tracker.TrackerApp)
        app.config = self.config
        app.root = Mock()
        self.draft.show_banner = False
        app.config["selected_platform"] = "MiSTer"
        with patch.object(tracker, "save_config", side_effect=OSError("disk full")), \
                patch.object(tracker.messagebox, "showerror") as report:
            self.assertFalse(app._save_dashboard_layout(self.draft.values()))
            report.assert_called_once()
            self.assertTrue(app.config["dashboard_show_banner"])
        with patch.object(tracker, "save_config") as save:
            self.assertTrue(app._save_dashboard_layout(self.draft.values()))
            save.assert_called_once_with(app.config)
            self.assertFalse(app.config["dashboard_show_banner"])
            self.assertEqual(app.config["selected_platform"], "MiSTer")

    def _editor(self):
        canvas = Mock()
        canvas.canvasy.return_value = 0
        canvas.yview.return_value = (0, 1)
        canvas.winfo_height.return_value = 720
        card = Mock()
        card.master.cget.return_value = 0
        card.master.winfo_rootx.return_value = card.master.winfo_rooty.return_value = 0
        card.winfo_reqheight.return_value = 110
        app = SimpleNamespace(root=Mock(), config=self.config, _ui_px=int, main_ui_scale=1,
                              _translate_ui_text=str, main_canvas=canvas,
                              _dashboard_cards={"timeline": card}, _hide_pointer_tooltip=Mock(),
                              active_in_app_page=None)
        editor = DashboardEditor(app, {}, Mock())
        editor.layout_width = 1000
        editor.handles["timeline"] = Mock()
        editor._reveal = Mock()
        editor._scroll_direction = lambda: 0
        for item in editor.panels:
            item["visible"] = item["id"] in ("timeline", "recent")
        editor.item("timeline").update(width=50, cell=[2, 2], height=183)
        editor.item("recent").update(width=50, cell=[0, 7])
        def layout():
            grid = DashboardGrid(editor.layout_width, 8, 1)
            editor.positions = panel_positions(editor.panels, editor.layout_width, grid=True)
            slots = grid.arrange(editor.panels, editor.positions, dict.fromkeys(editor.positions, 110),
                                 150, editing=True)
            editor.set_board(grid, slots, {k:grid.box(c) for k,c in slots.items()}, 568)
        editor._refresh = Mock(side_effect=layout)
        layout()
        return editor

    @staticmethod
    def event(x, y, shift=False):
        return SimpleNamespace(x_root=x, y_root=y, state=int(shift))

    def test_motion_is_coalesced_and_only_drop_changes_widgets(self):
        editor = self._editor()
        before = editor.values()
        editor._press(self.event(200, 200), "timeline")
        for x in range(210, 400):
            editor._motion(self.event(x, 240))
        editor.root.after.assert_called_once()
        self.assertEqual(editor.root.after.call_args.args[0], 8)
        editor.root.after.call_args.args[1]()
        self.assertEqual(editor.target, Cell(4, 3, 6, 3))
        editor._refresh.assert_not_called()
        self.assertEqual(editor.values(), before)
        editor._release(self.event(460, 265))
        editor._refresh.assert_called_once()
        self.assertEqual(editor.slots["timeline"], Cell(5, 3, 6, 3))
        self.assertEqual(editor.slots["recent"][:2], (0, 7))
        self.assertEqual(self.config["dashboard_panels"], normalize_panels())
        self.assertIsNone(editor.target)
        self.assertIsNone(editor.motion_job)

    def test_quick_flick_uses_final_grid_cell_even_with_shift(self):
        editor = self._editor()
        editor._press(self.event(200, 200), "timeline")
        editor._motion(self.event(245, 205))
        editor._release(self.event(100, 4, shift=True))
        editor.root.after_cancel.assert_called_once()
        self.assertEqual(editor.slots["timeline"][:2], (1, 0))
        saved = DashboardDraft(editor.values())
        self.assertEqual(saved.item("timeline")["cell"], [1, 0])
        self.assertNotIn("x", saved.item("timeline"))
        self.assertIsNone(editor.press)
        self.assertIsNone(editor.drag_key)

    def test_edge_scroll_tracks_elapsed_time_and_final_drop_before_idle_layout(self):
        editor = self._editor()
        editor._scroll_direction = lambda: 1
        editor.canvas.yview_scroll.side_effect = lambda n, mode: setattr(
            editor.canvas.canvasy, "return_value", editor.canvas.canvasy.return_value+n)
        editor._press(self.event(200, 200), "timeline")
        editor._motion(self.event(240, 200))
        with patch("smw_dashboard_editor.time") as clock:
            for frame in range(12):
                clock.monotonic.return_value = 12 + frame/120
                editor._motion_frame()
        self.assertEqual(editor.canvas.canvasy.return_value, 58)
        self.assertIsNotNone(editor.motion_job)
        editor._release(self.event(240, 200))
        self.assertEqual(editor.slots["timeline"].row, 3)
        self.assertIsNone(editor.motion_job)
        editor.root.after_cancel.assert_called_once()

    def test_small_click_leaves_position_unchanged(self):
        editor = self._editor()
        before = editor.values()
        editor._press(self.event(200, 200), "timeline")
        editor._motion(self.event(202, 203))
        editor._release(self.event(202, 203))
        self.assertEqual(editor.values(), before)
        editor._refresh.assert_not_called()

    def test_keyboard_moves_and_resizes_by_slots(self):
        editor = self._editor()
        editor.strips["timeline"] = Mock()
        editor._nudge("timeline", "Right", 1)
        editor._nudge("timeline", "Up", 3)
        editor._size_key("timeline", "Right")
        self.assertEqual(editor.slots["timeline"], (3, 0, 7, 3))

    def test_all_four_corners_resize_without_changing_other_axes_or_order(self):
        for corner in ("nw", "ne", "sw", "se"):
            with self.subTest(corner=corner):
                editor = self._editor()
                grip = editor.corners["timeline", corner] = Mock()
                editor._start_size(self.event(200, 200), "timeline", corner)
                x, y = (105 if "w" in corner else 295), (124 if "n" in corner else 276)
                editor._resize(self.event(x, y))
                editor._preview()
                self.assertEqual(editor.slots["timeline"], (2, 2, 6, 3))
                editor._release(self.event(x, y))
                self.assertEqual(editor.slots["timeline"],
                                 (1 if "w" in corner else 2, 1 if "n" in corner else 2, 7, 4))
                grip.grab_release.assert_called_once()
                self.assertIsNone(editor.sizing)
                self.assertIsNone(editor.resize_key)
                self.assertEqual(editor.visible()[0]["id"], "timeline")

    def test_vertical_drag_does_not_replace_width_on_a_narrow_screen(self):
        editor = self._editor()
        editor.layout_width = 300
        editor._refresh()
        editor.corners["timeline", "se"] = Mock()
        editor._start_size(self.event(200, 200), "timeline", "se")
        editor._resize(self.event(200, 280))
        editor._release(self.event(200, 280))
        self.assertEqual(editor.slots["timeline"].cols, 12)
        self.assertEqual(editor.item("timeline")["width"], 50)
        editor.layout_width = 1000
        editor._refresh()
        self.assertEqual(editor.slots["timeline"].cols, 6)
        self.assertEqual(editor.slots["timeline"].col, 2)

    def test_intentional_space_is_preserved_without_adding_editor_height(self):
        editor = self._editor()
        editor.item("timeline").update(cell=[0, 0], height=0)
        editor.item("recent").update(cell=[0, 2])
        editor._refresh()
        editor._commit("recent", Cell(0, 3, 6, 2))
        saved = DashboardDraft(editor._grid_values())
        self.assertEqual(saved.item("recent")["space_above"], 1)
        home = editor.grid.arrange(saved.panels, editor.positions, {"timeline": 52, "recent": 110}, 150)
        self.assertEqual(home["recent"].row, 2)
        editor._commit("timeline", Cell(0, 0, 6, 3))
        self.assertNotIn("space_above", DashboardDraft(editor._grid_values()).item("recent"))

    def test_save_as_converts_only_the_new_copy_to_slots(self):
        editor = self._editor()
        item = editor.item("recent")
        item.pop("cell")
        item.update(x=.37, y=461)
        editor._refresh()
        before = editor.values()
        editor._close = Mock()
        editor.save.return_value = False
        with patch("smw_dashboard_layouts.ask_layout_name", return_value="Stream"):
            editor.save_as()
        values = editor.save.call_args.args[0]
        self.assertEqual(values["dashboard_active_layout"], "Stream")
        new = next(p for p in values["dashboard_panels"] if p["id"] == "recent")
        self.assertNotIn("x", new)
        self.assertEqual(new["cell"], list(editor.slots["recent"][:2]))
        self.assertEqual(editor.values(), before)
        editor._close.assert_not_called()

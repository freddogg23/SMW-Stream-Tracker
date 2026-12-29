"""Star Road must stay selected throughout edits, restart and Settings."""

import ctypes
import itertools
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_dashboard_layouts as layouts
import smw_star_menu as star_menu
from smw_star_editor import StarRoadEditor
from smw_dashboard_modes import MODE_TITLES
from smw_star_layout import CARDS, StarGrid, board_layout, exchanged, grid_layout, normalize_layout, resized


class WidgetMenuTests(unittest.TestCase):
    @unittest.skipUnless(tracker.IS_WINDOWS, "Windows monitor lookup")
    def test_menu_can_open_after_tracker_and_player_measure_the_monitor(self):
        widget = SimpleNamespace(winfo_rootx=lambda: 0, winfo_rooty=lambda: 0,
                                 winfo_width=lambda: 520, winfo_height=lambda: 200)
        bounds = star_menu.work_area(widget, 260, 100)
        for _ in range(2):
            self.assertEqual(tracker.TrackerApp._monitor_work_area_for_widget(widget), bounds)
            self.assertEqual(star_menu.work_area(widget, 260, 100), bounds)
            self.assertEqual(tracker._windows_monitor_work_area_for_point(260, 100), bounds)
            self.assertEqual(star_menu.work_area(widget, 260, 100), bounds)

    def test_menu_uses_screen_size_if_windows_rejects_the_monitor_call(self):
        widget = SimpleNamespace(winfo_screenwidth=lambda: 1440, winfo_screenheight=lambda: 900)
        with patch.object(ctypes, "WinDLL", create=True, side_effect=ctypes.ArgumentError("bad pointer")):
            self.assertEqual(star_menu.work_area(widget, 260, 100), (0, 0, 1440, 900))


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.app = app = object.__new__(tracker.TrackerApp)
        app.config = {"dashboard_star_road": True, "dashboard_active_layout": "Existing",
                      "dashboard_layouts": {"Existing": []}}
        app._star_road = Mock()
        app.dashboard_editor = app.active_in_app_page = None
        app._compact_mode_active = False
        app._dashboard_layout_name = None
        app.root = Mock()
        app.main_canvas = Mock()
        app.main_canvas.yview.return_value = (0, 1)
        app.stream_dashboard_resize_callback = Mock()
        app._queue_main_canvas_layout = Mock()
        app._fit_dashboard_layout_name = Mock()
        app.in_app_page_shell = Mock()

    def test_all_four_corners_land_on_visible_dashed_intersections(self):
        editor = StarRoadEditor(self.app, {})
        view = editor.view
        for width, mirrored in itertools.product((875, 1304, 1740), (False, True)):
            args = (width, 850, .75, True, mirrored)
            layout = grid_layout(*args, {"order": [*CARDS, *MODE_TITLES]})
            layout["cells"]["header"] = [1, 1, 21, 5]
            view._size = (*args, layout)
            view.s, view.boxes, height = board_layout(*view._size)
            view.cget.return_value = height
            view.create_line.reset_mock()
            view.find_withtag.return_value = ()
            editor._draw_grid()
            grid = StarGrid(width, view.s)
            calls = view.create_line.call_args_list
            lines = [call.args for call in calls if call.kwargs.get("dash")]
            xs = sorted(x for x, y, right, bottom in lines if x == right)
            ys = sorted(y for x, y, right, bottom in lines if y == bottom)
            self.assertEqual(len(xs), 25)
            self.assertEqual((xs[0], xs[-1]), (grid.margin, width-grid.margin))
            self.assertEqual(ys, list(range(grid.top, height+1, round(32*view.s))))
            view.find_withtag.return_value = (1,)
            for key, (x, y, w, h) in view.boxes.items():
                self.assertTrue({x, x+w}.issubset(xs), key)
                self.assertTrue({y, y+h}.issubset(ys), key)
                editor.selection = key
                view.create_line.reset_mock()
                editor._draw_alignment()
                guides = [call.args for call in view.create_line.call_args_list]
                self.assertEqual({l for l, t, r, b in guides if l == r}, {x, x+w})
                self.assertEqual({t for l, t, r, b in guides if t == b}, {y, y+h})

    def test_shared_intersection_can_resize_each_of_the_four_neighbors(self):
        editor = StarRoadEditor(self.app, {})
        editor.view.px = round
        editor.view.boxes = {"music": (20, 8, 300, 256), "stats": (320, 8, 300, 256),
                             "queue": (20, 264, 300, 160), "save": (320, 264, 300, 160)}
        for key, corner, dx, dy in (("music", "se", -1, -1), ("stats", "sw", 1, -1),
                                    ("queue", "ne", -1, 1), ("save", "nw", 1, 1)):
            event = SimpleNamespace(x=320+dx, y=264+dy)
            self.assertEqual(editor._hit(event), (key, corner))
            editor.selection = key
            self.assertEqual(editor._hit(SimpleNamespace(x=320, y=264)), (key, corner))

    def test_sideways_drag_keeps_row_and_edge_scroll_uses_current_canvas_position(self):
        editor = StarRoadEditor(self.app, {})
        editor.px = round
        canvas, view = editor.canvas, editor.view
        canvas.winfo_rooty.return_value = 50
        canvas.winfo_height.return_value = 550
        canvas.yview.return_value = (.2, .8)
        view.winfo_rootx.return_value = 5
        view.winfo_rooty.return_value = -50
        view.px = round
        editor.press = ("music", "se", 200, 641)
        editor.press_root_y = 591
        editor._press_scroll = canvas.canvasy.return_value = 100
        editor.pointer = (408, 592)
        editor._preview = Mock()
        editor._motion_frame()
        canvas.yview_scroll.assert_not_called()
        self.assertIsNone(editor.motion_job)
        for y, dy in ((599, 18), (57, -18)):
            editor.press = ("music", "se", 200, 350)
            editor.press_root_y = 300
            editor.pointer = (408, y)
            canvas.canvasy.return_value = 100
            canvas.yview_scroll.reset_mock()
            with patch("smw_dashboard_editor.time") as clock:
                clock.monotonic.return_value = 10
                editor._motion_frame()
                self.assertIsNotNone(editor.motion_job)
                canvas.yview_scroll.assert_not_called()
                clock.monotonic.return_value += .175 + .030
                canvas.canvasy.return_value += dy
                editor._motion_frame()
            canvas.yview_scroll.assert_called_once_with(dy, "units")
            event = editor._preview.call_args.args[0]
            self.assertEqual((event.x, event.y), (403, y+50+dy))
        editor.interrupt()
        self.assertIsNone(editor.motion_job)

    def test_pointer_bursts_share_one_frame_and_drop_uses_latest_position(self):
        editor = StarRoadEditor(self.app, {})
        editor.draw_handles, editor._edited = Mock(), Mock()
        editor.px = round
        view = editor.view
        view._size = (1540, 900, .8, True, False, editor.layout)
        view.s, view.boxes, _ = board_layout(*view._size)
        view.px = round
        view.winfo_rootx.return_value = 0
        editor.canvas.winfo_rooty.return_value = 0
        editor.canvas.winfo_height.return_value = 2000
        editor.canvas.canvasy.return_value = 0
        x, y, w, h = view.boxes["stats"]
        start = SimpleNamespace(x=x+2, y=y+h-2, y_root=y+h-2)
        editor._press(start)
        editor._preview = Mock()
        for dx in range(1, 201):
            editor._motion(SimpleNamespace(x_root=start.x+dx, y_root=start.y))
        editor.root.after.assert_called_once()
        delay, draw = editor.root.after.call_args.args
        self.assertEqual(delay, 8)
        draw()
        self.assertEqual(editor._preview.call_args.args[0].x, start.x+200)
        end = SimpleNamespace(x_root=start.x+300, y_root=start.y)
        editor._motion(end)
        editor.canvas.canvasy.return_value = 50
        expected = editor._proposal(SimpleNamespace(x=end.x_root, y=start.y+50))
        editor._release(end)
        self.assertEqual(editor.layout, expected)
        self.assertIsNone(editor.motion_job)
        editor.root.after_cancel.assert_called_once()

    def test_motion_within_one_grid_cell_does_not_restart_preview(self):
        editor = StarRoadEditor(self.app, {})
        view = editor.view
        view._size = (1540, 900, .8, True, False, editor.layout)
        view.s, view.boxes, _ = board_layout(*view._size)
        editor.start_boxes = view.boxes
        editor.press = ("stats", "", 250, 300)
        editor._draw_alignment = Mock()
        editor._proposal = Mock(return_value=None)
        for x in range(250, 261):
            editor._preview(SimpleNamespace(x=x, y=300))
        editor._proposal.assert_called_once()
        editor._draw_alignment.assert_called_once()
        editor._preview(SimpleNamespace(x=310, y=300))
        self.assertEqual(editor._proposal.call_count, 2)

    def test_live_preview_does_not_accumulate_width_or_edit_the_saved_layout(self):
        editor = StarRoadEditor(self.app, {})
        editor.draw_handles = Mock()
        view = editor.view
        view._size = (1540, 900, .8, True, False, editor.layout)
        view.s, view.boxes, _ = board_layout(*view._size)
        view.px = lambda value: round(value*view.s)
        original = view.boxes
        x, y, w, h = original["stats"]
        press = SimpleNamespace(x=x+2, y=y+h-2)
        motion = SimpleNamespace(x=press.x+190, y=press.y)
        editor._press(press)
        draft = editor._proposal(motion)
        _, preview, _ = board_layout(*view._size[:5], draft)
        editor._show_resize(preview)
        self.assertLess(view.boxes["stats"][2], w)
        self.assertEqual(editor._proposal(motion), draft)
        self.assertEqual(editor.layout["split"], 58)
        editor.interrupt()
        self.assertEqual(view.boxes, original)
        self.assertNotIn("star_road_layout", self.app.config)
        editor._press(press)
        editor._show_resize(preview)
        editor._release(motion)
        self.assertEqual(editor.layout, draft)
        self.assertNotIn("star_road_layout", self.app.config)

    def test_individual_mode_remove_needs_press_and_release_within_the_same_x(self):
        editor = StarRoadEditor(self.app, {})
        editor._refresh = Mock()
        editor.draw_handles = Mock()
        editor.view.px = round
        key = "mode_hack_draft"
        editor._toggle(key)
        self.assertIn("modes", editor.layout["hidden"])
        editor.view.boxes = board_layout(1440, 900, 1, True, layout=editor.layout)[1]
        def close_target(card):
            x, y, _ = editor._remove_button(editor.view.boxes[card])
            return SimpleNamespace(x=x, y=y)
        event = close_target(key)
        self.assertEqual(editor._press(event), "break")
        editor._release(close_target("music"))
        self.assertNotIn(key, editor.layout["hidden"])
        self.assertNotIn("music", editor.layout["hidden"])
        editor._press(event)
        editor._release(event)
        self.assertIn(key, editor.layout["hidden"])
        editor._toggle(key)
        self.assertEqual(editor.layout["order"].count(key), 1)
        self.assertNotIn(key, editor.layout["hidden"])
        self.assertNotIn("star_road_layout", self.app.config)

    def test_customize_from_dashboard_and_settings_pins_the_live_board(self):
        app = self.app
        for page in (None, SimpleNamespace(page_key="settings")):
            app.active_in_app_page = page
            app._star_road.winfo_manager.return_value = "pack" if not page else ""
            app.dashboard_editor = None
            app.hot_potato_active = False
            with patch.object(StarRoadEditor, "open") as opened:
                app._edit_dashboard()
                app._edit_dashboard()
                opened.assert_called_once()
            self.assertIsInstance(app.dashboard_editor, StarRoadEditor)
            self.assertIs(app.dashboard_editor.view, app._star_road)
            self.assertTrue(app._use_star_dashboard())
            app.hot_potato_active = True
            self.assertTrue(app._use_star_dashboard())

    def test_challenge_mode_never_changes_the_normal_dashboard_preference(self):
        a = self.app
        a.hot_potato_active = True
        self.assertFalse(a._use_star_dashboard())
        with patch.object(tracker, "save_config"):
            a._save_dashboard_layout(layouts.switch_layout(a.config, "Existing"))
            a.hot_potato_active = False
            self.assertTrue(a._use_star_dashboard())
            a._save_dashboard_layout(layouts.switch_layout(a.config, "Existing"))
            self.assertFalse(a._use_star_dashboard())

    def test_failed_write_leaves_editor_open_and_draft_separate(self):
        a = self.app
        editor = a.dashboard_editor = StarRoadEditor(a, {})
        editor._close = Mock()
        editor.layout["hidden"].append("queue")
        original = json.dumps(a.config)
        with patch.object(tracker, "save_config", side_effect=OSError("no space")), \
                patch.object(tracker.messagebox, "showerror") as error:
            editor.done()
            error.assert_called_once()
        editor._close.assert_not_called()
        self.assertEqual(json.dumps(a.config), original)
        with patch.object(tracker, "save_config") as save:
            editor.done()
            self.assertEqual(save.call_args.args[0], a.config)
        editor._close.assert_called_once()
        self.assertCountEqual(a.config["star_road_layout"]["hidden"], ["modes", "queue"])
        self.assertTrue(a.config["dashboard_star_road"])
        self.assertEqual(a.config["dashboard_layouts"], {"Existing": []})

    def test_preview_recovery_is_once_only_and_never_erases_a_grid(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "test.json"
            old = {"dashboard_star_road": False, "dashboard_active_layout": "My layout",
                   "star_road_swap": True, "dashboard_panels": [{"id": "run", "visible": False}]}
            file.write_text(json.dumps(old), encoding="utf-8")
            with patch.object(tracker, "CONFIG_FILE", file):
                first = tracker.load_config()
                self.assertTrue(first["dashboard_star_road"])
                self.assertTrue(first["star_road_swap"])
                self.assertIn("My layout", first["dashboard_layouts"])
                first["dashboard_star_road"] = False
                file.write_text(json.dumps(first), encoding="utf-8")
                second = tracker.load_config()
                self.assertFalse(second["dashboard_star_road"])
                self.assertEqual(second["dashboard_layouts"], first["dashboard_layouts"])


class GeometryTests(unittest.TestCase):
    def test_narrow_columns_snap_at_content_minimum_on_either_side(self):
        for mirror, key, corner in itertools.product(
                (False, True), ("music", "stats", "save", "queue"), ("se", "nw")):
            args = (1690, 990, .92, True, mirror)
            s, boxes, _ = board_layout(*args)
            draft = resized({}, boxes, s, key, corner, 9000 if "w" in corner else -9000, 0)
            saved = json.loads(json.dumps(draft))
            for width in (1320, 1690, 3000):
                scale, cards, _ = board_layout(width, *args[1:], saved)
                self.assertEqual(cards[key][2], round(230*scale))
                self.assertEqual(cards["music"][2], cards["queue"][2])
                self.assertEqual(cards["stats"][2], cards["save"][2])
                self.assertEqual(cards["music"][2]+cards["stats"][2]+round(17*scale),
                                 cards["header"][2])
            _, thin, _ = board_layout(*args, saved)
            restored = resized(saved, thin, s, key, "se", 100, 0)
            self.assertGreater(board_layout(*args, restored)[1][key][2], thin[key][2])

    def test_independent_rows_resize_from_either_edge_and_leave_split_alone(self):
        mode = next(iter(MODE_TITLES))
        for key, corner in itertools.product((*CARDS, mode), ("sw", "ne")):
            width = 1420
            layout = {"order": [*CARDS, mode], "stack": True}
            s, boxes, _ = board_layout(width, 900, .85, True, layout=layout)
            draft = resized(layout, boxes, s, key, corner, 1800 if corner == "sw" else -1800, 0,
                            board_width=width)
            draft = normalize_layout(json.loads(json.dumps(draft)))
            _, thin, _ = board_layout(width, 900, .85, True, layout=draft)
            a, b = boxes[key], thin[key]
            self.assertEqual(b[2], round((160 if key == mode else 230)*s))
            if corner == "sw":
                self.assertEqual(a[0]+a[2], b[0]+b[2])
            else:
                self.assertEqual(a[0], b[0])
            self.assertEqual(draft["split"], 58)
            if key == "modes":
                self.assertGreaterEqual(b[3], round((44 + 8*47)*s))
            back = resized(draft, thin, s, key, corner, -1800 if corner == "sw" else 1800, 0,
                           board_width=width)
            self.assertEqual(board_layout(width, 900, .85, True, layout=back)[1], boxes)

    def test_launcher_divider_moves_to_minimum_and_uses_remaining_width(self):
        keys = list(MODE_TITLES)[:4]
        draft = {"order": [*CARDS, *keys]}
        s, original, _ = board_layout(1450, 900, .8, True, layout=draft)
        for key in keys[:3]:
            _, boxes, _ = board_layout(1450, 900, .8, True, layout=draft)
            draft = resized(draft, boxes, s, key, "se", -2000, 0)
        _, compact, _ = board_layout(1450, 900, .8, True, layout=draft)
        for key in keys[:3]:
            self.assertEqual(compact[key][2], round(160*s))
        self.assertGreater(compact[keys[3]][2], original[keys[3]][2])
        self.assertEqual(sum(compact[k][2] for k in keys)+3*round(17*s), compact["header"][2])
        # A smaller window may put only previously minimized launchers together.
        _, narrow, _ = board_layout(720, 900, .8, True, layout=draft)
        self.assertTrue(all(narrow[k][2] >= round(160*s) for k in keys))

    def test_all_widgets_can_shrink_further_and_keep_their_sizes_after_save(self):
        modes = list(MODE_TITLES)
        layout = {"order": [*CARDS, *modes]}
        for key in (*CARDS, modes[0]):
            scale, boxes, _ = board_layout(1450, 920, .8, True, layout=layout)
            layout = resized(layout, boxes, scale, key, "se", 0, -1000)
        saved = json.loads(json.dumps(layout))
        s, boxes, _ = board_layout(1450, 920, .8, True, layout=saved)
        for key, size in {"header": 116, "music": 190, "stats": 224, "save": 72,
                          "queue": 116, "modes": 138, modes[0]: 60}.items():
            self.assertEqual(boxes[key][3], round(size*s), key)
        self.assertEqual(boxes[modes[0]][3], boxes[modes[1]][3])
        # More rows are required when the all-modes panel becomes narrow.
        _, narrow, _ = board_layout(540, 800, .8, True, layout=saved)
        self.assertGreater(narrow["modes"][3], boxes["modes"][3])

    def test_modes_reflow_swap_resize_and_restore_without_overlaps(self):
        modes = list(MODE_TITLES)
        layout = normalize_layout({"order": [*CARDS, *modes], "hidden": ["modes"]})
        s, boxes, _ = board_layout(1550, 850, .8, True, layout=layout)
        enlarged = resized(layout, boxes, s, modes[0], "se", 90, 40)
        _, changed, _ = board_layout(1550, 850, .8, True, layout=enlarged)
        self.assertGreater(changed[modes[0]][2], boxes[modes[0]][2])
        self.assertGreater(changed[modes[0]][3], boxes[modes[0]][3])
        self.assertEqual(changed[modes[0]][3], changed[modes[1]][3])
        for target, width, count in itertools.product(CARDS, (480, 950, 1490), range(1, 9)):
            saved = exchanged(enlarged, modes[0], target)
            saved["hidden"] += modes[count:]
            restored = normalize_layout(json.loads(json.dumps(saved)))
            _, cards, height = board_layout(width, 850, .9, True, layout=restored)
            self.assertEqual(set(cards), set(CARDS[:-1]) | set(modes[:count]))
            for x, y, w, h in cards.values():
                self.assertTrue(0 <= x < x+w <= width and 0 <= y < y+h <= height)
            for (x, y, w, a), (u, v, b, c) in itertools.combinations(cards.values(), 2):
                self.assertTrue(x+w <= u or u+b <= x or y+a <= v or v+c <= y)

    def test_game_modes_does_not_leave_uneven_columns_on_short_windows(self):
        _, boxes, _ = board_layout(1374, 824, .75, True, layout={"order": CARDS})
        self.assertEqual(boxes["modes"][2], boxes["header"][2])
        self.assertEqual(sum(boxes["queue"][1::2]), sum(boxes["save"][1::2]))

    def test_five_slot_layout_keeps_custom_order_without_adding_a_visible_widget(self):
        order = ["music", "stats", "queue", "save", "header"]
        data = normalize_layout({"order": order, "hidden": ["save"], "heights": {"music": 390}})
        self.assertEqual(data["order"], [*order, "modes"])
        self.assertEqual(data["hidden"], ["save", "modes"])
        self.assertEqual(data["heights"], {"music": 390})
        self.assertEqual(normalize_layout(data), data)
        self.assertNotIn("modes", board_layout(1440, 900, 1, True, False, data)[1])
        data["hidden"].remove("modes")
        self.assertIn("modes", board_layout(1440, 900, 1, True, False, data)[1])

    def test_swap_keeps_the_default_columns_aligned_and_preserves_hidden_slots(self):
        data = exchanged({}, "music", "stats")
        _, boxes, h = board_layout(1390, 820, .75, True, False, data)
        self.assertLess(boxes["stats"][0], boxes["music"][0])
        self.assertEqual(sum(boxes["queue"][1::2]), sum(boxes["save"][1::2]))
        self.assertEqual(h, 820)
        _, compact, _ = board_layout(700, 820, .75, False, False, data)
        self.assertNotIn("save", compact)
        self.assertEqual(list(compact), ["header", "stats", "music", "queue"])
        self.assertEqual(board_layout(1390, 820, .75, True, False, data)[1], boxes)

    def test_resize_snaps_both_columns_and_narrow_edits_preserve_width(self):
        args = (1390, 820, .75, True)
        for mirrored in (True, False):
            s, boxes, _ = board_layout(*args, mirrored)
            result = resized({}, boxes, s, "music", "se", -110, 48)
            self.assertLess(result["split"], 58)
            _, moved, _ = board_layout(*args, mirrored, result)
            self.assertGreater(moved["music"][3], boxes["music"][3])
            self.assertEqual(moved["music"][2], moved["queue"][2])
            self.assertEqual(moved["stats"][2], moved["save"][2])
            self.assertGreater(moved["stats"][2], boxes["stats"][2])
            _, narrow, _ = board_layout(700, 820, .75, True, mirrored, result)
            narrow_edit = resized(result, narrow, s, "music", "nw", 100, 45)
            self.assertEqual(result["split"], narrow_edit["split"])

    def test_every_card_in_every_slot_is_accessible_and_nonoverlapping(self):
        for order, width, mister, mirror in itertools.product(itertools.permutations(CARDS),
                                                            (780, 1310), (False, True), (False, True)):
            _, boxes, h = board_layout(width, 800, .9, mister, mirror, {"order": order})
            self.assertEqual(len(boxes), 5 + int(mister))
            for x, y, w, height in boxes.values():
                self.assertTrue(0 <= x < x+w <= width and 0 <= y < y+height <= h)
            for (x, y, w, a), (u, v, b, c) in itertools.combinations(boxes.values(), 2):
                self.assertTrue(x+w <= u or u+b <= x or y+a <= v or v+c <= y)

    def test_bad_data_cannot_create_duplicates_or_negative_sizes(self):
        bad = {"order": ["stats"]*5, "hidden": [None, ["x"], "stats", "stats"],
               "heights": {"music": -900, "queue": "large"}, "split": 999}
        data = normalize_layout(bad)
        self.assertEqual(data["order"], list(CARDS))
        self.assertEqual(data["hidden"], ["stats", "modes"])
        self.assertGreater(data["heights"]["music"], 0)
        self.assertEqual(data["split"], 100)
        s, boxes, _ = board_layout(1400, 900, 1, True, layout=data)
        self.assertEqual(boxes["save"][2], round(230*s))
        _, empty, height = board_layout(640, 620, 1, False, False, {"hidden": list(CARDS)})
        self.assertEqual(empty, {})
        self.assertGreaterEqual(height, 620)

"""History stays local to the editor. Shared files contain only display options."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_dashboard import normalize_panels
from smw_dashboard_editor import DashboardEditor
import smw_dashboard_layouts as layouts
from smw_star_editor import StarRoadEditor
from smw_star_layout import board_layout, grid_layout


class SharingTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "Dashboard.json")
        self.config = {"star_road_layout": grid_layout(1440, 900, 1, True),
                       "star_road_swap": True, "star_road_sleeve": False, "star_road_recent": True,
                       "dashboard_active_layout": "Private name", "dashboard_panels": normalize_panels(),
                       "device_address": "Private address", "password": "Private password"}
        self.config["star_road_layout"]["secret"] = "Private data"
        self.config["dashboard_panels"][0].update(height=222, cell=[0, 5], extra="Private data")

    def test_exports_are_portable_and_never_contain_configuration_or_names(self):
        original = json.dumps(self.config)
        for star in (True, False):
            layouts.export_layout_file(self.path, self.config, star)
            self.assertNotIn("Private", self.path.read_text())
            style, values = layouts.import_layout_file(self.path)
            self.assertIs(style, star)
            if star:
                self.assertEqual(values["star_road_layout"]["cells"], self.config["star_road_layout"]["cells"])
                self.assertTrue(values["star_road_swap"] and values["star_road_recent"])
                self.assertFalse(values["star_road_sleeve"])
            else:
                self.assertEqual(values["dashboard_panels"], normalize_panels(self.config["dashboard_panels"]))
        self.assertEqual(json.dumps(self.config), original)

    def test_invalid_files_and_embedded_settings_are_rejected(self):
        layouts.export_layout_file(self.path, self.config, True)
        raw = self.path.read_text()
        doc = json.loads(raw)
        doc["layout"]["star_road_layout"]["cells"]["header"] = [2, 0, 50, 16]
        for bad in ("{}", "x"*65537, raw.replace('"version": 1', '"version": 2'),
                    raw.replace('"star_road_swap": true', '"star_road_swap": 1'),
                    raw.replace('"layout": {', '"layout": {"device": "hidden",'),
                    raw.replace('"layout": {', '"layout": {}, "layout": {'), json.dumps(doc)):
            self.path.write_text(bad)
            with self.assertRaises(ValueError):
                layouts.import_layout_file(self.path)

    def test_cancelling_overwrite_or_failing_export_leaves_previous_data_intact(self):
        layouts.export_layout_file(self.path, self.config, True)
        original = self.path.read_bytes()
        with patch.object(layouts.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            layouts.export_layout_file(self.path, self.config, False)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        app = Mock(config=self.config, _translate_ui_text=str)
        app._ask_stream_desk_string.return_value = "Star Road"
        app._ask_localized_yes_no.return_value = False
        with patch.object(layouts.filedialog, "askopenfilename", return_value=self.path):
            layouts._share_dialog(app, {}, importing=True, star=False)
            app._ask_localized_yes_no.assert_called_once()
            app._set_star_road.assert_not_called()
            app._ask_stream_desk_string.return_value = "Imported"
            layouts._share_dialog(app, {}, importing=True, star=False)
        self.assertEqual(app._set_star_road.call_args.kwargs["star_road_active_layout"], "Imported")
        app._save_dashboard_layout.assert_not_called()


class HistoryTests(unittest.TestCase):
    def setUp(self):
        app = self.app = Mock(config={}, active_in_app_page=None, _ui_px=round, _translate_ui_text=str)
        app.main_canvas.yview.return_value = (0, 1)
        app._dashboard_cards = {"timeline": Mock(), "recent": Mock()}
        self.editor = StarRoadEditor(app, {})
        self.editor._refresh = Mock()

    def test_add_remove_reset_and_fork_undo_while_game_data_changes(self):
        editor = self.editor
        snapshots = [editor._snapshot()]
        for action in (lambda: editor._toggle("mode_hack_draft"), lambda: editor._toggle("music"),
                       lambda: editor._flip(editor.layout, "stack"), lambda: editor._flip(editor.draft, "star_road_swap"),
                       editor.reset):
            action()
            snapshots.append(editor._snapshot())
        self.app.config["game_deaths"] = 5
        for expected in reversed(snapshots[:-1]):
            editor.undo()
            self.assertEqual(editor.draft, expected)
        for expected in snapshots[1:]:
            editor.redo()
            self.assertEqual(editor.draft, expected)
        editor.undo()
        editor._toggle("queue")
        current = editor._snapshot()
        editor.redo()
        self.assertEqual(editor.draft, current)
        self.assertEqual(self.app.config, {"game_deaths": 5})

    def test_move_and_resize_one_step_per_gesture_including_displaced_neighbors(self):
        editor = self.editor
        view = editor.view
        view.px = round
        editor.draw_handles = Mock()
        for corner, dx, dy in (("", 0, 230), ("se", -130, 70)):
            view._size = (1440, 900, 1, True, False, editor.layout)
            view.s, view.boxes, _ = board_layout(*view._size)
            x, y, w, h = view.boxes["header"]
            before = editor._snapshot()
            editor.press = "header", corner, x+w, y+h
            editor._release(SimpleNamespace(x=x+w+dx, y=y+h+dy))
            after = editor._snapshot()
            self.assertNotEqual(before, after)
            editor.undo()
            self.assertEqual(editor.draft, before)
            editor.redo()
            self.assertEqual(editor.draft, after)

    def test_classic_hide_split_and_reset_roundtrip(self):
        editor = DashboardEditor(self.app, {}, Mock())
        editor._refresh = editor._reveal = Mock()
        editor.handles["game_deaths"] = editor.cards["game_deaths"] = Mock()
        original = editor._snapshot()
        editor._visible("recent", False)
        editor._split()
        split = editor._snapshot()
        editor.reset()
        editor.undo()
        self.assertEqual(editor.panels, split)
        editor.undo()
        self.assertFalse(editor.item("recent")["visible"])
        editor.undo()
        self.assertEqual(editor.panels, original)
        editor.redo()
        self.assertFalse(editor.item("recent")["visible"])

    def test_translated_toolbar_wraps_and_keyboard_shortcuts_are_scoped(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        root.tk.call("tk", "scaling", 2)
        errors = []
        root.report_callback_exception = lambda *args: errors.append(args[1])
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root, app.config, app.app_language = root, {}, "fr"
        app._ui_px, app.shutdown_in_progress = round, False
        app._star_road, app.main_canvas, app.active_in_app_page = tk.Canvas(root), tk.Canvas(root), None
        app.main_shell = tk.Frame(root)
        app.main_shell.pack(fill="both", expand=True)
        app.main_shell.columnconfigure(0, weight=1)
        app.stream_top_title_label, app.stream_top_title_var = tk.Label(root), tk.StringVar(root)
        app.appearance_var = tk.StringVar(root, "dark")
        editor = StarRoadEditor(app, tracker.STREAM_DESK)
        editor._refresh = Mock()
        editor._toolbar()
        for width in (1530, 875, 595, 1260):
            root.geometry(f"{width}x550")
            root.update()
            for widget in (editor.add_button, editor.undo_button, editor.redo_button, editor.reset_button,
                           editor.cancel_button, editor.save_as_button, editor.done_button, editor.hint):
                self.assertTrue(widget.winfo_ismapped())
                self.assertGreaterEqual(widget.winfo_x(), 0)
                self.assertLessEqual(widget.winfo_x()+widget.winfo_reqwidth(), editor.bar.winfo_width())
        editor._toggle("recent")
        editor._history_key(SimpleNamespace(keysym="z", state=4, widget=tk.Entry(root)))
        self.assertIn("recent", editor.layout["order"])
        editor._history_key(SimpleNamespace(keysym="z", state=4, widget=editor.bar))
        self.assertNotIn("recent", editor.layout["order"])
        editor.redo_button.invoke()
        self.assertIn("recent", editor.layout["order"])
        editor._unbind_shortcuts()
        self.assertFalse(root.bind("<Control-z>"))
        self.assertFalse(errors)

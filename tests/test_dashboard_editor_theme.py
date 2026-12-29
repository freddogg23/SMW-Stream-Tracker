"""Check live palette changes while a layout draft is open."""

import tkinter as tk
from tkinter import font as tkfont
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_dashboard import DashboardGrid
from smw_dashboard_editor import DashboardEditor
from smw_star_editor import StarRoadEditor
from smw_star_layout import board_layout
from smw_star_theme import button_ink


class EditorThemeTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        root.geometry("1150x650")
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root, app.config, app.shutdown_in_progress = root, {}, False
        app._ui_px, app._translate_ui_text = round, str
        app.main_canvas, app._star_road = tk.Canvas(root), tk.Canvas(root, height=850)
        app.active_in_app_page = None
        app.main_shell = tk.Frame(root)
        app.main_shell.pack(fill="both", expand=True)
        app.main_shell.columnconfigure(0, weight=1)
        app.stream_top_title_label, app.stream_top_title_var = tk.Label(root), tk.StringVar(root)
        app.appearance_var = tk.StringVar(root, "dark")
        self.palette = dict(tracker.STREAM_DESK_DARK)

    def themes(self, editor):
        editor._toolbar()
        self.root.update()
        for c in (tracker.STREAM_DESK_LIGHT, tracker.STREAM_DESK_DARK):
            self.palette.update(c)
            previous_icon = editor.undo_button.cget("image")
            editor.refresh_theme()
            self.root.update()
            self.assertEqual(editor.bar["bg"], c["surface"])
            self.assertEqual(editor.hint["fg"], c["text"])
            self.assertEqual(editor.undo_button.cget("bg"), c["action"])
            self.assertEqual(editor.done_button.cget("bg"), c["green"])
            self.assertEqual(editor.done_button.cget("fg"), button_ink(c["green"]))
            self.assertIsNot(editor.undo_button.cget("image"), previous_icon)
            yield c

    def test_grid_drag_preview_and_remove_button_follow_the_live_palette(self):
        editor = StarRoadEditor(self.app, self.palette)
        view = editor.view
        view._size = (1440, 900, 1, True, False, editor.layout)
        view.s, view.boxes, _ = board_layout(*view._size)
        view.px, view.panel_box = round, lambda box: box
        view.draw_frame = Mock()
        font = tkfont.Font(root=view, family="Segoe UI", size=11)
        view._font = lambda size: font
        view.refresh = editor.draw_handles
        editor.selection = "header"
        original = editor._snapshot()
        for c in self.themes(editor):
            self.assertEqual(view.itemcget("snap_grid", "fill"), c["border_strong"])
            self.assertEqual(view.itemcget("alignment", "fill"), c["green"])
            handles = view.find_withtag("handles")
            remove = next(item for item in handles if view.type(item) == "oval")
            self.assertEqual(view.itemcget(remove, "fill"), c["alert"])
            editor.start_boxes = view.boxes
            editor.press = "header", "se", 0, 0
            editor._preview(SimpleNamespace(x=-180, y=0))
            preview = view.find_withtag("preview")
            caption = next(item for item in preview if view.type(item) == "text")
            self.assertEqual(view.itemcget(caption, "fill"), button_ink(c["green"]))
            outlines = {view.itemcget(item, "outline") for item in preview if view.type(item) == "rectangle"}
            self.assertIn(c["green"], outlines)
            editor.interrupt()
            self.assertEqual(editor.draft, original)

    def test_resize_during_classic_header_creation_uses_latest_size(self):
        card = tk.Frame(self.root)
        self.app._dashboard_cards = {"timeline": card}
        self.app._dashboard_heads = {"timeline": tk.Frame(card)}
        editor = DashboardEditor(self.app, self.palette, Mock())

        def resize_during_setup(_label):
            editor.fit_header("timeline", 640, 220)
            editor.fit_header("timeline", 180, 120)

        self.app._wrap_to_label_width = resize_during_setup
        editor._edit_header("timeline", card)
        self.assertFalse(editor.grips["timeline"].winfo_manager())
        self.assertFalse(editor.size_labels["timeline"].winfo_manager())
        editor.fit_header("timeline", 640, 220)
        self.assertEqual(editor.grips["timeline"].winfo_manager(), "pack")
        self.assertEqual(editor.size_labels["timeline"].winfo_manager(), "pack")

    def test_classic_editor_grid_handles_and_size_labels_repaint(self):
        app = self.app
        body, card = tk.Frame(self.root), tk.Frame(self.root)
        app._dashboard_heads = {}
        app._dashboard_cards = {"timeline": tk.Frame(body), "banner": card}
        editor = DashboardEditor(app, self.palette, Mock())
        editor.grid_canvas, editor.badge = tk.Canvas(body), tk.Label(body)
        editor.grid, editor.board_height = DashboardGrid(950, 6, 1), 800
        editor._edit_header("banner", card)
        for c in self.themes(editor):
            self.assertEqual(editor.grid_canvas["bg"], c["window"])
            self.assertEqual(editor.badge["fg"], button_ink(c["purple"]))
            self.assertEqual(editor.handles["banner"]["fg"], c["text_strong"])
            self.assertEqual(editor.size_labels["banner"]["fg"], c["muted"])
            self.assertEqual(editor.corners["banner", "nw"].itemcget("all", "fill"), c["green"])

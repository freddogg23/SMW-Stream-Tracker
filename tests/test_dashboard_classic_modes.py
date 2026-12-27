"""Exercise the optional classic dashboard launchers without starting a game."""

import tkinter as tk
import unittest
from unittest.mock import Mock, call

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_dashboard import COLUMNS, Cell, DashboardGrid, panel_positions
from smw_dashboard_editor import DashboardDraft, DashboardEditor
from smw_dashboard_modes import MODE_TITLES
from smw_dashboard_widgets import _fit_card, _modes


class ClassicModesTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        root.tk.call("tk", "scaling", 2)
        self.errors = []
        root.report_callback_exception = lambda *args: self.errors.append(args[1])
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app.appearance_var = tk.StringVar(root, "dark")
        app.stream_dashboard_current_progress_label_var = tk.StringVar(root, "Current exit")
        app.shutdown_in_progress = False
        app._translate_ui_text = str
        app._ui_px = round
        app._request_game_mode_start = Mock()

    def gallery(self):
        editor = DashboardEditor.__new__(DashboardEditor)
        DashboardDraft.__init__(editor, {})
        editor.app, editor.colors = self.app, tracker.STREAM_DESK
        editor.px, editor.tr = round, str
        editor.bar = tk.Frame(self.root)
        editor.bar.columnconfigure(1, weight=1)
        editor.bar.pack(fill="x")
        editor.gallery, editor.add_buttons = None, {}
        editor._visible = editor.set_visible
        self.root.geometry("930x520")
        self.root.update()
        editor._gallery()
        self.root.update()
        return editor

    def test_add_from_gallery_and_restore_without_changing_defaults(self):
        editor = self.gallery()
        self.assertFalse(editor.item("modes")["visible"])
        add = editor.add_buttons["modes"]
        self.assertIn("All Game Modes", add.cget("text"))
        self.assertTrue(add.winfo_ismapped())
        self.assertLessEqual(editor.gallery.winfo_height(), self.root.winfo_height())
        add.invoke()
        self.assertTrue(DashboardDraft(editor.values()).item("modes")["visible"])
        self.assertFalse(self.errors)

    def test_gallery_reveals_last_mode_and_removal_only_hides_that_card(self):
        editor = self.gallery()
        self.assertEqual(len(MODE_TITLES), 8)
        self.root.geometry("930x380")
        self.root.update()
        self.assertLessEqual(editor.gallery.winfo_height(), self.root.winfo_height() // 2)
        first, last = next(iter(MODE_TITLES)), next(reversed(MODE_TITLES))
        for key, title in MODE_TITLES.items():
            self.assertFalse(editor.item(key)["visible"])
            button = editor.add_buttons[key]
            self.assertIn(title, button.cget("text"))
            editor.gallery.reveal(button)
            self.root.update()
            offset = button.winfo_rooty() - editor.gallery.winfo_rooty()
            self.assertGreaterEqual(offset, 0)
            self.assertLessEqual(offset + button.winfo_height(), editor.gallery.winfo_height())
            if key in (first, last):
                button.invoke()
        editor._close_gallery()
        self.app._bind_pointer_tooltip = Mock()
        self.app._hide_pointer_tooltip = Mock()
        editor.remove_buttons = {}
        remove = editor._remove_control(editor.bar, last)
        remove.grid(row=0, column=0)
        self.root.update()
        remove.event_generate("<Button-1>", x=10, y=10)
        saved = DashboardDraft(editor.values())
        self.assertTrue(saved.item(first)["visible"])
        self.assertFalse(saved.item(last)["visible"])
        self.assertFalse(saved.item("modes")["visible"])
        self.assertFalse(self.errors)

    def test_each_individual_mode_starts_its_own_guarded_action_after_editing(self):
        menu = self.app._game_mode_definitions()
        for mode, definition in zip(self.app._dashboard_game_modes(), menu, strict=True):
            key, title, _, _ = mode
            self.assertEqual(MODE_TITLES["mode_" + key], title)
            body = tk.Frame(self.root)
            body.pack(fill="both", expand=True)
            _modes(self.app, body, tracker.STREAM_DESK, single=mode)
            self.root.geometry("210x120")
            self.root.update()
            (button,) = body.winfo_children()
            self.assertTrue(button.winfo_ismapped())
            self.assertEqual(button._layout[0], "Start Mode")
            self.app.dashboard_editor = object()
            button.invoke()
            self.app._request_game_mode_start.assert_not_called()
            self.app.dashboard_editor = None
            button.invoke()
            self.app._request_game_mode_start.assert_called_once_with(title, definition[3])
            self.app._request_game_mode_start.reset_mock()
            body.destroy()
        self.assertFalse(self.errors)

    def test_smallest_corner_drag_reflows_instead_of_clamping_to_the_previous_content(self):
        editor = DashboardEditor.__new__(DashboardEditor)
        editor.grid = DashboardGrid(1800, 9, 1)
        editor.layout_width, editor.px = 1800, round
        editor.content_height = Mock(return_value=170)
        for key in ("mode_hot_potato", "level_time", "progress"):
            cell = editor._resized(key, Cell(0, 0, 3, 3), "se", -4, -4)
            self.assertEqual(cell, Cell(0, 0, 1, 1))
        for key in ("queue", "recent", "controls", "modes"):
            cell = editor._resized(key, Cell(0, 0, 8, 8), "se", -10, -10)
            self.assertEqual(cell, Cell(0, 0, 2, 2))

    def test_one_row_mode_button_reuses_command_and_restores_normal_header(self):
        mode = self.app._dashboard_game_modes()[1]
        body = self.app._stream_desk_card(self.root, mode[1], header_pad_y=9, body_pad=12)
        body.stream_card.pack(fill="both", expand=True)
        button = _modes(self.app, body, tracker.STREAM_DESK, single=mode)
        fit = _fit_card(self.app, body, "mode_" + mode[0], None, button)
        self.root.geometry("145x55")
        fit(145, 55, False)
        self.root.update()
        self.assertFalse(body.stream_header.winfo_ismapped())
        self.assertTrue(button.winfo_ismapped())
        self.assertEqual(button._layout[0], mode[1])
        button.invoke()
        self.app._request_game_mode_start.assert_called_once_with(mode[1], self.app._open_mario_kaizo_challenge)
        fit(145, 55, True)
        self.root.update()
        self.assertFalse(button.winfo_ismapped())
        self.root.geometry("310x180")
        fit(310, 180, False)
        self.root.update()
        self.assertTrue(body.stream_header.winfo_ismapped())
        self.assertTrue(button.winfo_ismapped())
        self.assertEqual(button._layout[0], "Start Mode")
        self.assertFalse(self.errors)

    def test_narrow_corner_width_survives_reopening_in_the_same_grid(self):
        editor = DashboardEditor.__new__(DashboardEditor)
        editor.grid = DashboardGrid(1440, 9, 1)
        editor.layout_width, editor.px = 1440, round
        for key, expected in (("level_time", 1), ("progress", 1), ("run", 2), ("game", 2),
                              ("queue", 2), ("recent", 2), ("sram", 2), ("modes", 2)):
            with self.subTest(key=key):
                new = editor._resized(key, Cell(0, 0, 8, 3), "se", -8, 0)
                self.assertEqual(new.cols, expected)
                row = dict(id=key, width=new.cols * 100 / COLUMNS, visible=True)
                position = panel_positions([row], 1440, grid=True)[key]
                self.assertEqual(position[2], row["width"])

    def test_minimum_width_is_rounded_once_at_the_grid_boundary(self):
        # Exactly enough space for one counter. Rounding up to 9% before
        # converting to twelfths would incorrectly force a second column.
        row = dict(id="game_time", width=1, visible=True)
        for width, expected in ((1367, 2), (1368, 1), (1440, 1)):
            self.assertEqual(panel_positions([row], width, grid=True)["game_time"][2],
                             expected * 100 / COLUMNS)

    def test_mode_buttons_reflow_and_use_each_guarded_menu_action_only_outside_edit(self):
        body = tk.Frame(self.root, padx=12, pady=12)
        body.pack(fill="both", expand=True)
        _modes(self.app, body, tracker.STREAM_DESK)
        buttons = body.winfo_children()
        menu = self.app._game_mode_definitions()
        self.assertEqual(len(buttons), 8)
        self.assertEqual([b.cget("text") for b in buttons], [mode[0] for mode in menu])
        for width, rows in ((420, 4), (730, 3), (1080, 2), (250, 8), (420, 4)):
            self.root.geometry(f"{width}x{max(340, 70 * rows)}")
            self.root.update()
            self.assertEqual(len({b.grid_info()["row"] for b in buttons}), rows)
            for button in buttons:
                self.assertTrue(button.winfo_ismapped())
                self.assertEqual(button._layout[0], button.cget("text"))
                self.assertLessEqual(button.winfo_y() + button.winfo_height(), body.winfo_height())
            self.assertFalse(self.errors)
        self.app.dashboard_editor = object()
        for button in buttons:
            button.invoke()
        self.app._request_game_mode_start.assert_not_called()
        self.app.dashboard_editor = None
        for button in buttons:
            button.invoke()
        self.assertEqual(self.app._request_game_mode_start.call_args_list,
                         [call(mode[0], mode[3]) for mode in menu])

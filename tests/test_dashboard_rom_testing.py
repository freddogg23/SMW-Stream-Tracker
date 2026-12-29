"""The optional ROM Testing widget uses the selected local build only."""
from itertools import product
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_star_editor import StarRoadEditor
from smw_star_layout import CARDS, board_layout, grid_edit, grid_layout, normalize_layout
from tests import test_star_narrow_cards, test_star_road


class RomTestingWidgetTests(unittest.TestCase):
    def fixture(self, case):
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.board.app._play_selected_test_game = Mock()
        case.board.app._report_test_issue = Mock()
        case.board.app._open_rom_testing = Mock()
        return case

    def test_opt_in_edit_remove_and_restore(self):
        ui = self.fixture(test_star_road.StarRoadTests())
        app = ui.app
        app._ui_px = round
        app.main_canvas = ui.board
        app._star_road = ui.board
        app.active_in_app_page = None
        app._style_stream_desk_menu_tree = Mock()
        editor = StarRoadEditor(app, ui.board.colors)
        editor.add_button = ui.root
        editor._refresh = Mock()
        self.assertNotIn("rom_testing", editor.layout["order"])
        with patch("smw_star_menu.popup"):
            editor._gallery()
        entry = editor.menu.index("ROM Testing")
        editor.menu.invoke(entry)
        args = (1260, 810, .9, True, False)
        data = grid_layout(*args, editor.layout)
        self.assertIn("rom_testing", data["cells"])
        edited = grid_edit(*args, data, "rom_testing", "se", 120, 65)
        self.assertNotEqual(edited["cells"]["rom_testing"], data["cells"]["rom_testing"])
        self.assertEqual(normalize_layout(edited), edited)
        editor.menu.invoke(entry)
        self.assertNotIn("rom_testing", board_layout(*args, editor.layout)[1])
        editor._history_step(False)
        self.assertIn("rom_testing", board_layout(*args, editor.layout)[1])
        self.assertEqual(ui.original, ui.config)
        self.assertFalse(ui.errors)

    def test_library_actions_empty_state_and_refresh(self):
        ui = self.fixture(test_star_road.StarRoadTests())
        app, board = ui.app, ui.board
        app._star_road = board
        app._selected_test_game = Mock(return_value=None)
        tracker.TrackerApp._refresh_test_widget(app)
        ui.flush()
        app._selected_test_game.assert_not_called()
        ui.config["star_road_layout"] = dict(order=[*CARDS, "rom_testing"], hidden=list(CARDS))
        board.resize()
        ui.root.after(90, ui.root.quit)
        ui.root.mainloop()
        ui.flush()
        self.assertEqual(set(board.actions), {"test_library"})
        ui.click("test_library")
        app._open_rom_testing.assert_called_once_with()
        game = dict(title="Garden", creator="Ivy", status="Testing", sha256="ab"*32)
        app._selected_test_game.return_value = game
        tracker.TrackerApp._refresh_test_widget(app)
        ui.flush()
        self.assertTrue({"Garden", "Ivy", "Testing", "Play", "Report Issue"} <= set(ui.text()))
        ui.click("test_play")
        app._play_selected_test_game.assert_called_once_with()
        ui.click("test_issue")
        app._report_test_issue.assert_called_once_with(game)
        for i in range(5):
            app.game_timer_var.set(str(i))
            ui.flush()
        self.assertEqual(app._selected_test_game.call_count, 2)
        app._selected_test_game.return_value = dict(game, title="Night", creator="", status="Completed")
        tracker.TrackerApp._refresh_test_widget(app)
        ui.flush()
        self.assertTrue({"Night", "Unassigned", "Completed"} <= set(ui.text()))
        self.assertFalse({"Garden", "Ivy", "Testing"} & set(ui.text()))
        ui.click("test_issue")
        app._report_test_issue.assert_called_with(app._selected_test_game.return_value)
        app._selected_test_game.return_value = None
        tracker.TrackerApp._refresh_test_widget(app)
        ui.flush()
        self.assertEqual(set(board.actions), {"test_library"})
        self.assertNotIn("Night", ui.text())

    def test_narrow_and_wide_card_text_stays_in_its_slot(self):
        ui = self.fixture(test_star_narrow_cards.NarrowCardTests())
        game = dict(title="An especially long example game name with many words", creator="Creator name",
                    status="Awaiting Update", sha256="42"*32)
        for w, h, scale, editing, light in product((230, 454, 770), (180, 226, 384), (.82, 1, 1.5),
                                                  (False, True), (False, True)):
            with self.subTest(w=w, h=h, scale=scale, editing=editing, light=light):
                board = ui.card("rom_testing", w, h, scale, editing)
                board.colors = tracker.STREAM_DESK_LIGHT if light else tracker.STREAM_DESK_DARK
                board._panel_inset = board.px(4)
                board._test_card(game)
                labels = ui.labels()
                self.assertTrue({"Creator name", "Awaiting Update", "Play", "Report Issue"} <= set(labels))
                self.assertEqual(set(board.actions), {"test_library", "test_play", "test_issue"})

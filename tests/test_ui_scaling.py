"""Exercise the live dashboard sizing lifecycle without a display or a real profile."""

import time
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class UiScalingTests(unittest.TestCase):
    def setUp(self):
        app = self.app = object.__new__(tracker.TrackerApp)
        app.root = Mock()
        app.root.winfo_width.return_value = 1920
        app.root.winfo_height.return_value = 1080
        app.root.winfo_children.return_value = []
        app.config = {}
        app.main_ui_scale = 1.0
        app._applied_ui_scale_percent = 100
        app.responsive_ui_after_id = None
        app.responsive_ui_rebuilding = False
        app._dialog_scale_windows = set()
        app._dialog_scale_original = None
        app._build_ui = Mock()
        app._capture_main_ui_state = Mock(return_value={"game_toggle_button": {"state": "disabled"}})
        app._restore_main_ui_state = Mock()

    def test_invalid_or_missing_choices_use_automatic(self):
        self.assertEqual(self.app._target_main_ui_scale(), 1.0)
        for value in (None, 0, -80, 220, "85", "nan", {}, 125.9):
            with self.subTest(value=value):
                self.assertEqual(tracker.normalize_ui_scale_percent(value), 100)

    def test_user_choice_multiplies_automatic_scale_once(self):
        app = self.app
        for width, height, automatic in ((900, 640, 0.75), (1920, 1080, 1), (3840, 2160, 2)):
            app.root.winfo_width.return_value = width
            app.root.winfo_height.return_value = height
            for percent in (80, 90, 100, 110, 125, 150):
                with self.subTest(width=width, percent=percent):
                    app.config["ui_scale_percent"] = str(percent)
                    app._apply_responsive_ui_scale()
                    self.assertAlmostEqual(app.main_ui_scale, automatic * percent / 100)
                    self.assertAlmostEqual(app._target_main_ui_scale(), app.main_ui_scale)

    def test_small_manual_change_is_applied_once_when_page_closes(self):
        app = self.app
        app.config["ui_scale_percent"] = 110
        app.active_in_app_page = Mock()
        app._apply_responsive_ui_scale()
        app._build_ui.assert_not_called()
        app.active_in_app_page = None
        app._queue_responsive_ui_scale()
        app.root.after.call_args.args[1]()
        app._apply_responsive_ui_scale()
        app._build_ui.assert_called_once_with(defer_mapping=True)
        app._restore_main_ui_state.assert_called_once_with(app._capture_main_ui_state.return_value)
        app.root.tk.call.assert_called_once_with("tk", "scaling", (4 / 3) * 1.1)
        self.assertEqual(app.main_ui_scale, 1.1)

    def test_single_rebuild_when_language_and_size_change_together(self):
        app = self.app
        app.config["ui_scale_percent"] = 90
        app.language_var = Mock()
        app._relocalize_main_text_variables = Mock()
        app._set_app_language("de", persist=False)
        app._apply_responsive_ui_scale()
        self.assertEqual(app.main_ui_scale, 0.9)
        app._build_ui.assert_called_once_with(defer_mapping=True)

    def test_compact_mode_blocks_queued_and_pending_rebuilds(self):
        app = self.app
        app._compact_mode_active = True
        app._last_root_configure_at = time.monotonic()
        app.config["ui_scale_percent"] = 90
        app._queue_responsive_ui_scale()
        app._apply_responsive_ui_scale_when_quiet()
        app._apply_responsive_ui_scale()
        app._build_ui.assert_not_called()
        app.root.after.assert_not_called()
        app._compact_mode_active = False
        app._queue_responsive_ui_scale()
        app.root.after.call_args.args[1]()
        self.assertAlmostEqual(app.main_ui_scale, 0.9)

    def test_nested_dialogs_respect_user_choice_and_restore_dashboard(self):
        app = self.app
        app.config["ui_scale_percent"] = 125
        app.main_ui_scale = 0.75 * 1.25
        first, second = Mock(), Mock()
        app._activate_full_size_dialog_ui(first)
        app._activate_full_size_dialog_ui(second)
        app._apply_responsive_ui_scale()
        app._build_ui.assert_not_called()
        self.assertEqual(app.main_ui_scale, 1.25)
        first.bind.call_args.args[1]()
        self.assertEqual(app.main_ui_scale, 1.25)
        second.bind.call_args.args[1]()
        self.assertEqual(app.main_ui_scale, 0.75 * 1.25)
        app.root.tk.call.assert_called_with("tk", "scaling", (4 / 3) * app.main_ui_scale)

    def test_dashboard_scroll_restored_after_geometry_settles(self):
        app = self.app
        app.config["ui_scale_percent"] = 150
        app.main_canvas = Mock()
        app.main_canvas.yview.return_value = (0.3, 0.8)
        app.main_scrollbar_visible = True
        rebuilt_canvas = Mock()
        app._build_ui.side_effect = lambda **kwargs: setattr(app, "main_canvas", rebuilt_canvas)
        app._apply_responsive_ui_scale()
        app.root.after_idle.call_args.args[0]()
        rebuilt_canvas.yview_moveto.assert_not_called()
        app.root.after.call_args.args[1]()
        rebuilt_canvas.yview_moveto.assert_called_once_with(0.3)

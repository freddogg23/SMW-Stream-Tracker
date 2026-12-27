"""Star Road saves and switches independently of the classic dashboard."""

from copy import deepcopy
import json
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import smw_dashboard_layouts as layouts


class StarLayouts(unittest.TestCase):
    def setUp(self):
        self.config = {
            "dashboard_star_road": True,
            "dashboard_active_layout": "Stream",
            "dashboard_layouts": {"Stream": [{"id": "game", "visible": False}]},
            "star_road_swap": True,
            "star_road_sleeve": False,
            "star_road_recent": True,
        }

    def test_legacy_options_and_classic_layout_survive_first_save(self):
        config = deepcopy(self.config)
        first = layouts.normalize_star_layouts(config)
        self.assertEqual(tuple(first["star_road_layouts"]), ("Star Road",))
        self.assertTrue(first["star_road_swap"])
        self.assertFalse(first["star_road_sleeve"])
        self.assertTrue(first["star_road_recent"])
        saved = layouts.save_star_layout(config, {"star_road_layout": {"hidden": ["music"]}})
        self.assertTrue(all(k.startswith("star_road_") for k in saved))
        self.assertEqual(config, self.config)
        self.assertEqual(layouts.normalize_star_layouts(json.loads(json.dumps(saved))), saved)

    def test_save_as_and_done_do_not_share_lists_with_the_original_or_draft(self):
        order = ["header", "stats", "music", "save", "queue"]
        draft = {"star_road_layout": {"order": order.copy()}, "star_road_recent": False}
        saved = layouts.save_star_layout(self.config, draft, "Stream")
        draft["star_road_layout"]["order"].reverse()
        self.assertEqual(saved["star_road_layout"]["order"], order)
        changed = layouts.save_star_layout(saved, draft)
        self.assertEqual(changed["star_road_active_layout"], "Stream")
        changed["star_road_layout"]["order"].clear()
        original = layouts.switch_star_layout(changed, "Star Road")
        self.assertEqual(original["star_road_layout"], {})
        self.assertTrue(original["star_road_recent"])
        restored = layouts.switch_star_layout(original, "Stream")
        self.assertEqual(restored["star_road_layout"]["order"], order[::-1])
        self.assertFalse(restored["star_road_recent"])

    def test_overwrite_rename_and_delete_only_target_star_layouts(self):
        saved = layouts.save_star_layout(self.config, {}, "Stream")
        with self.assertRaises(ValueError):
            layouts.save_star_layout(saved, {}, "star road")
        saved = layouts.save_star_layout(saved, {"star_road_swap": False}, "star road", overwrite=True)
        self.assertEqual(saved["star_road_active_layout"], "Star Road")
        self.assertFalse(saved["star_road_swap"])
        renamed = layouts.rename_star_layout(saved, "Game night")
        self.assertEqual(tuple(renamed["star_road_layouts"]), ("Game night", "Stream"))
        remaining = layouts.delete_star_layout(renamed)
        self.assertEqual(remaining["star_road_active_layout"], "Stream")
        self.assertTrue(remaining["star_road_swap"])
        with self.assertRaises(ValueError):
            layouts.delete_star_layout(remaining)

    def test_choice_of_existing_name_never_overwrites_without_consent(self):
        app = SimpleNamespace(config=self.config, root=object(), _translate_ui_text=str,
                              _ask_stream_desk_string=Mock(return_value="star ROAD"),
                              _ask_localized_yes_no=Mock(side_effect=[False, True]))
        self.assertIsNone(layouts.ask_layout_name(app, {}, star=True))
        self.assertEqual(app._ask_stream_desk_string.call_args.kwargs["choices"], ("Star Road",))
        self.assertEqual(layouts.ask_layout_name(app, {}, star=True), "Star Road")

    def test_invalid_names_options_and_layouts_are_filtered(self):
        state = layouts.normalize_star_layouts({
            "star_road_layouts": {"A": {"star_road_layout": [], "star_road_swap": "false",
                                       "star_road_sleeve": 0, "other": True},
                                  " a ": {}, "B": [], "": {}},
            "star_road_active_layout": "a",
        })
        self.assertEqual(tuple(state["star_road_layouts"]), ("A",))
        self.assertEqual(state["star_road_layouts"]["A"], {
            "star_road_layout": {}, "star_road_swap": False,
            "star_road_sleeve": True, "star_road_recent": False,
        })

    def _menu_fixture(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.withdraw()
        button = tk.Button(root)
        config = {**self.config, **layouts.save_star_layout(self.config, {}, "Stream")}
        app = SimpleNamespace(config=config, root=root, _translate_ui_text=str,
                              _star_road=SimpleNamespace(winfo_manager=Mock(return_value="pack")),
                              _style_stream_desk_menu_tree=Mock(), _game_mode_session_is_active=lambda: False,
                              _set_star_road=Mock(return_value=True), _save_dashboard_layout=Mock(return_value=False))
        return app, button

    @patch.object(layouts.star_menu, "popup")
    def test_explicit_menu_switches_disambiguate_identical_names(self, popup):
        app, button = self._menu_fixture()
        layouts.show_layout_menu(app, button, {})
        menu = button.dashboard_layout_menu
        choices = {menu.entrycget(i, "accelerator"): i for i in range(menu.index("end")+1)
                   if menu.type(i) == "radiobutton" and menu.entrycget(i, "label") == "Stream"}
        self.assertEqual(set(choices), {"Star Road", "Classic"})
        selected = menu.selection.get()
        menu.invoke(choices["Classic"])
        app._save_dashboard_layout.assert_called_once()
        app._set_star_road.assert_not_called()
        self.assertEqual(menu.selection.get(), selected)
        app._star_road.winfo_manager.return_value = ""
        layouts.show_layout_menu(app, button, {})
        button.dashboard_layout_menu.invoke(choices["Star Road"])
        app._set_star_road.assert_called_once_with(True, **layouts.switch_star_layout(app.config, "Stream"))
        self.assertEqual(app._save_dashboard_layout.call_count, 1)

    @patch.object(layouts.star_menu, "popup")
    def test_management_actions_in_star_road_never_apply_a_classic_layout(self, popup):
        app, button = self._menu_fixture()
        app._ask_stream_desk_string = Mock(side_effect=["Practice", "Practice 2"])
        app._ask_localized_yes_no = Mock(return_value=True)
        for command, active in (("Save as…", "Practice"), ("Rename…", "Practice 2"), ("Delete…", "Star Road")):
            layouts.show_layout_menu(app, button, {})
            button.dashboard_layout_menu.invoke(command)
            call = app._set_star_road.call_args
            self.assertEqual(call.args, (True,))
            self.assertEqual(call.kwargs["star_road_active_layout"], active)
            app.config.update(call.kwargs)
        self.assertEqual(tuple(app.config["star_road_layouts"]), ("Star Road", "Stream"))
        self.assertEqual(app.config["dashboard_layouts"], self.config["dashboard_layouts"])
        app._save_dashboard_layout.assert_not_called()

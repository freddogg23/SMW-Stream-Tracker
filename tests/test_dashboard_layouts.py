"""Named dashboard layouts and legacy preference migration."""

from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from smw_dashboard import normalize_panels
from smw_dashboard_layouts import (
    ask_layout_name, delete_layout, normalize_layouts, rename_layout, save_layout, switch_layout,
)


def legacy():
    return {
        "dashboard_show_banner": False,
        "dashboard_panels": normalize_panels([
            {"id": "queue", "visible": False},
            {"id": "game_time", "visible": True, "width": 32.125, "height": 220.5, "x": .41, "y": 214},
        ], show_banner=False),
        "selected_platform": "MiSTer",
    }


class LayoutTests(unittest.TestCase):
    def test_retired_settings_widget_is_filtered_from_all_layouts(self):
        config = legacy()
        original = config["dashboard_panels"]
        desk = deepcopy(original)
        next(p for p in desk if p["id"] == "radio").update(visible=True, cell=[4, 6])
        config["dashboard_panels"] = [*original, {"id": "settings", "visible": True, "cell": [0, 6]}]
        config["dashboard_layouts"] = {"Desk": [*desk, {"id": "settings", "visible": False}]}
        config["dashboard_active_layout"] = "Default"
        loaded = normalize_layouts(config)
        self.assertEqual(loaded["dashboard_layouts"], {"Default": original, "Desk": desk})
        self.assertFalse(any(p["id"] == "settings" for p in normalize_panels()))
        self.assertEqual(switch_layout(loaded, "Desk")["dashboard_panels"], desk)

    def test_first_load_keeps_positional_data_and_hidden_items(self):
        config = legacy()
        state = normalize_layouts(config)
        self.assertEqual(state, {"dashboard_active_layout": "Default",
                                 "dashboard_layouts": {"Default": config["dashboard_panels"]}})
        self.assertEqual(normalize_layouts({**config, **state}), state)
        self.assertIsNot(state["dashboard_layouts"]["Default"][0], config["dashboard_panels"][0])

    def test_save_as_preserves_original_and_switches_banner(self):
        config = legacy()
        before = deepcopy(config)
        copy = save_layout(config, {"dashboard_panels": normalize_panels()}, "  Show all  ")
        self.assertEqual(config, before)
        self.assertNotIn("selected_platform", copy)
        self.assertEqual(list(copy["dashboard_layouts"]), ["Default", "Show all"])
        self.assertEqual(copy["dashboard_active_layout"], "Show all")
        self.assertTrue(copy["dashboard_show_banner"])
        restored = switch_layout(json.loads(json.dumps(copy)), "Default")
        self.assertEqual(restored["dashboard_panels"], config["dashboard_panels"])
        self.assertFalse(restored["dashboard_show_banner"])
        self.assertEqual(switch_layout(restored, "Show all"), copy)

    def test_done_updates_only_the_active_layout(self):
        config = legacy()
        current = save_layout(config, config, "Stream")
        values = deepcopy(current)
        next(row for row in values["dashboard_panels"] if row["id"] == "queue")["visible"] = True
        saved = save_layout(current, values)
        self.assertEqual(saved["dashboard_layouts"]["Default"], config["dashboard_panels"])
        self.assertEqual(saved["dashboard_layouts"]["Stream"], values["dashboard_panels"])
        values["dashboard_panels"].clear()
        self.assertTrue(saved["dashboard_panels"])
        saved["dashboard_panels"][0]["visible"] = True
        self.assertFalse(saved["dashboard_layouts"]["Stream"][0]["visible"])

    def test_rename_retains_order_and_works_for_case_changes(self):
        config = legacy()
        current = save_layout(config, config, "stream")
        renamed = rename_layout(current, "Stream")
        self.assertEqual(renamed["dashboard_active_layout"], "Stream")
        self.assertEqual(list(renamed["dashboard_layouts"]), ["Default", "Stream"])
        with self.assertRaises(ValueError):
            rename_layout(current, "DEFAULT")
        self.assertEqual(list(current["dashboard_layouts"]), ["Default", "stream"])

    def test_delete_requires_another_layout(self):
        config = legacy()
        with self.assertRaises(ValueError):
            delete_layout(config)
        new = save_layout(config, {"dashboard_panels": normalize_panels()}, "Extra")
        restored = delete_layout(new)
        self.assertEqual(restored["dashboard_active_layout"], "Default")
        self.assertEqual(restored["dashboard_panels"], config["dashboard_panels"])
        self.assertFalse(restored["dashboard_show_banner"])
        self.assertEqual(len(new["dashboard_layouts"]), 2)

    def test_invalid_and_unconfirmed_names_never_replace_a_saved_layout(self):
        config = legacy()
        config = save_layout(config, config, "Café")
        for name in ("  ", "a" * 49, "a\nb", " dEfaulT ", "Cafe\u0301", []):
            with self.subTest(name=name), self.assertRaises(ValueError):
                save_layout(config, config, name)
        self.assertEqual(list(config["dashboard_layouts"]), ["Default", "Café"])

    def test_confirmed_save_replaces_only_the_target_and_preserves_its_name(self):
        config = legacy()
        current = save_layout(config, config, "Café")
        current = save_layout(current, current, "Practice")
        before = deepcopy(current)
        draft = {"dashboard_panels": normalize_panels()}
        saved = save_layout(current, draft, "  CAFE\u0301 ", overwrite=True)
        self.assertEqual(saved["dashboard_active_layout"], "Café")
        self.assertEqual(list(saved["dashboard_layouts"]), ["Default", "Café", "Practice"])
        self.assertTrue(saved["dashboard_show_banner"])
        self.assertEqual(current, before)
        for key in ("Default", "Practice"):
            self.assertEqual(saved["dashboard_layouts"][key], before["dashboard_layouts"][key])
        reopened = normalize_layouts(json.loads(json.dumps(saved)))
        self.assertEqual(reopened["dashboard_layouts"]["Café"], draft["dashboard_panels"])

    def test_confirmed_rename_replaces_either_earlier_or_later_target(self):
        config = legacy()
        saved = save_layout(config, {"dashboard_panels": normalize_panels()}, "Stream")
        saved = save_layout(saved, saved, "Spare")
        for source, target in (("Stream", "Default"), ("Default", "Stream")):
            with self.subTest(source=source):
                active = switch_layout(saved, source)
                result = rename_layout(active, target.upper(), overwrite=True)
                self.assertEqual(list(result["dashboard_layouts"]), [target, "Spare"])
                self.assertEqual(result["dashboard_active_layout"], target)
                self.assertEqual(result["dashboard_panels"], saved["dashboard_layouts"][source])
                self.assertEqual(result["dashboard_layouts"]["Spare"], saved["dashboard_layouts"]["Spare"])
                self.assertIn(source, active["dashboard_layouts"])

    def test_malformed_library_ignores_bad_entries_and_preserves_valid_ones(self):
        config = legacy()
        config.update(dashboard_layouts={"A": normalize_panels(), "a ": [], "  ": [], "Bad": 3},
                      dashboard_active_layout=" a ")
        normalized = normalize_layouts(config)
        self.assertEqual(normalized["dashboard_active_layout"], "A")
        self.assertEqual(normalized["dashboard_layouts"], {"A": config["dashboard_panels"]})
        config.update(dashboard_layouts=False, dashboard_active_layout=[])
        self.assertEqual(normalize_layouts(config)["dashboard_active_layout"], "Default")

    def test_save_as_lists_all_saved_names_and_still_accepts_new_text(self):
        config = save_layout(legacy(), legacy(), "On Air")
        config = save_layout(config, config, "Café")
        app = SimpleNamespace(config=config, root=object(), _translate_ui_text=str,
                              _ask_stream_desk_string=Mock(side_effect=["On Air", "New layout", None]),
                              _ask_localized_yes_no=Mock(return_value=True))
        self.assertEqual(ask_layout_name(app, {}), "On Air")
        self.assertEqual(ask_layout_name(app, {}), "New layout")
        self.assertIsNone(ask_layout_name(app, {}))
        for call in app._ask_stream_desk_string.call_args_list:
            self.assertEqual(call.kwargs["choices"], ("Default", "On Air", "Café"))
            self.assertEqual(call.kwargs["initialvalue"], "")
        app._ask_localized_yes_no.assert_called_once()
        self.assertIn("On Air", app._ask_localized_yes_no.call_args.args[1])

    def test_invalid_name_retries_and_case_only_rename_skips_overwrite(self):
        config = legacy()
        app = SimpleNamespace(config=config, root=object(), _translate_ui_text=str,
                              _ask_stream_desk_string=Mock(side_effect=["", "  Practice ", "DEFAULT", None]),
                              _show_localized_error=Mock(), _ask_localized_yes_no=Mock())
        self.assertEqual(ask_layout_name(app, {}), "Practice")
        app._show_localized_error.assert_called_once()
        self.assertEqual(ask_layout_name(app, {}, "Default"), "DEFAULT")
        self.assertEqual(app._ask_stream_desk_string.call_args.kwargs["choices"], ())
        self.assertEqual(app._ask_stream_desk_string.call_args.kwargs["initialvalue"], "Default")
        app._ask_localized_yes_no.assert_not_called()
        self.assertIsNone(ask_layout_name(app, {}, "Default"))
        self.assertEqual(config, legacy())

    def test_overwrite_prompt_names_the_destination_and_respects_no(self):
        config = save_layout(legacy(), legacy(), "Stream")
        before = deepcopy(config)
        app = SimpleNamespace(config=config, root=object(), _translate_ui_text=str,
                              _ask_stream_desk_string=Mock(return_value="  dEFauLT "),
                              _ask_localized_yes_no=Mock(side_effect=[False, True, False, True]))
        for initial in ("", "Stream"):
            self.assertIsNone(ask_layout_name(app, {}, initial))
            self.assertEqual(ask_layout_name(app, {}, initial), "Default")
            message = app._ask_localized_yes_no.call_args.args[1]
            self.assertIn("Default", message)
            if initial:
                self.assertIn(initial, message)
        self.assertEqual(config, before)

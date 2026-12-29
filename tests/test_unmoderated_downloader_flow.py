import ast
import importlib.util
import inspect
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = (
    PROJECT_ROOT
    / "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
)


def load_tracker_module():
    spec = importlib.util.spec_from_file_location(
        "smw_tracker_unmoderated_downloader_test",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class UnmoderatedDownloaderFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = load_tracker_module()
        cls.source = MODULE_PATH.read_text(encoding="utf-8")
        tree = ast.parse(cls.source)
        cls.methods = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def method_source(self, name):
        return ast.get_source_segment(
            self.source,
            self.methods[name],
        )

    def test_saved_custom_hack_is_a_downloadable_catalog_record(self):
        with tempfile.TemporaryDirectory(
            ignore_cleanup_errors=True
        ) as temporary_directory:
            database = self.tracker.TrackerDatabase(
                Path(temporary_directory) / "tracker.db"
            )
            catalog_key = database.save_custom(
                {
                    "title": "Unmoderated Test Hack",
                    "author": "Test Author",
                    "download_url": "https://example.com/test-hack.zip",
                }
            )
            game = database.get_catalog_game(catalog_key)

            self.assertIsNotNone(game)
            self.assertTrue(game["is_custom"])
            self.assertEqual(
                game["download_url"],
                "https://example.com/test-hack.zip",
            )

    def test_catalog_edits_reload_the_ui_immediately(self):
        source = self.method_source("_reload_database_catalog")
        self.assertIn(
            "self.hack_catalog = self.stats_db.load_catalog()",
            source,
        )
        self.assertIn(
            "self._downloader_catalog_metadata_cache = None",
            source,
        )
        self.assertIn("force_library_scan=True", source)

    def test_downloader_buttons_match_the_editor_signature(self):
        signature = inspect.signature(self.tracker.TrackerApp._edit_custom_hack)
        calls = [
            node for node in ast.walk(self.methods["open_hack_downloader"])
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_edit_custom_hack"
        ]
        self.assertTrue(calls)
        for call in calls:
            with self.subTest(line=call.lineno):
                options = {kw.arg: ast.literal_eval(kw.value) for kw in call.keywords}
                bound = signature.bind(None, **options)
                self.assertTrue(bound.arguments["new_record"])
                self.assertTrue(bound.arguments["return_to_downloader"])
        self.assertFalse(signature.parameters["return_to_downloader"].default)

    def test_downloader_checks_only_the_saved_hack_after_async_preview(self):
        app = self.tracker.TrackerApp.__new__(self.tracker.TrackerApp)
        app.platform_var = mock.Mock()
        app.platform_var.get.return_value = "RetroArch"
        app._translate_ui_text = str
        app._start_downloader_preview_build = mock.Mock()
        app._start_filtered_hack_download = mock.Mock()
        app._schedule_treeview_cell_grid = mock.Mock()
        app._schedule_downloader_difficulty_overlays = mock.Mock()
        app._queue_downloader_overlay_retry = mock.Mock()
        app._update_downloader_select_heading = mock.Mock()
        tree = mock.Mock(_smw_sort_column="", _smw_sort_descending=False)
        tree.get_children.return_value = ()
        widgets = app.downloader_widgets = dict(
            tree=tree, selected_row_keys=set(), selection_initialized=False,
            added_custom_key="key-101",
        )
        for name in ("minimum_rating maximum_rating library_folder type difficulty search "
                     "letter_filter released sa1 hall_of_fame waiting retroachievements "
                     "only_missing count selection_count base_rom base_rom_status status").split():
            var = widgets[name + "_var"] = mock.Mock()
            var.get.return_value = ""
        # The last two titles are identical and both are past the first 96 rows.
        games = app.hack_catalog = [
            dict(title=f"Hack {min(i, 100):03}", catalog_key=f"key-{i}",
                 _downloader_row_key=f"row-{i}", download_url="https://example.invalid/test.zip")
            for i in range(102)
        ]
        app._refresh_downloader_preview()
        self.assertFalse(widgets["selected_row_keys"])
        signature = app._start_downloader_preview_build.call_args.kwargs["signature"]
        widgets["prepared_preview_cache"] = dict(signature=signature, filtered=games, missing=games)
        app._refresh_downloader_preview()
        self.assertEqual(len(app.downloader_preview_games), len(games))
        self.assertEqual(len(widgets["games_by_iid"]), 96)
        self.assertEqual(widgets["selected_row_keys"], {"row-101"})
        tree.selection_set.assert_called_once_with(widgets["row_iids"]["row-101"])
        app._start_selected_downloader_hacks()
        app._start_filtered_hack_download.assert_called_once_with(games_override=[games[-1]])
        app._toggle_downloader_selection_iid(widgets["row_iids"]["row-101"])
        app._refresh_downloader_preview()
        self.assertFalse(widgets["selected_row_keys"])

    def test_unmoderated_form_uses_correct_hack_type_label(self):
        source = self.method_source("_edit_custom_hack")
        self.assertIn('(\"Hack Type:\", \"type\")', source)
        self.assertNotIn('(\"Typee:\", \"type\")', source)

    def test_custom_hacks_use_generic_download_confirmation(self):
        source = self.method_source("_start_filtered_hack_download")
        self.assertIn("contains_unmoderated", source)
        self.assertIn(
            "Download and patch {count} matching hack(s)?",
            source,
        )

    def test_new_flow_text_is_translated_in_every_language(self):
        texts = (
            (
                "A direct download URL is required when adding a hack from "
                "Download & Patch Missing Hacks."
            ),
            'Added "{title}" and selected it for download.',
            "Download and patch {count} matching hack(s)?",
            "Hack Type:",
        )
        for language in ("au", "es", "fr", "de", "pt-BR"):
            translations = self.tracker.UI_TRANSLATIONS[language]
            for text in texts:
                with self.subTest(language=language, text=text):
                    self.assertIn(text, translations)
                    self.assertNotEqual(translations[text], text)


if __name__ == "__main__":
    unittest.main()

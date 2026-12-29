import ast
import importlib.util
import inspect
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
)


def load_tracker_module():
    spec = importlib.util.spec_from_file_location(
        "smw_tracker_obs_text_test",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ObsTextFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = load_tracker_module()

    def test_author_and_exit_prefixes_can_be_removed(self):
        self.assertEqual(
            self.tracker.render_obs_text_template(
                "{author}",
                "By: {author}",
                author="Sample Creator",
            ),
            "Sample Creator",
        )
        self.assertEqual(
            self.tracker.render_obs_text_template(
                "{completed} / {total}",
                "Exits: {completed} / {total}",
                completed=7,
                total=12,
            ),
            "7 / 12",
        )
        self.assertEqual(
            self.tracker.render_obs_text_template(
                "{deaths}",
                "Level Deaths: {deaths}",
                deaths=9,
            ),
            "9",
        )
        self.assertEqual(
            self.tracker.render_obs_text_template(
                "{total_deaths}",
                "Total Deaths: {total_deaths}",
                total_deaths=42,
            ),
            "42",
        )

    def test_obs_setup_dialog_has_no_out_of_scope_chart_scale(self):
        source = inspect.getsource(
            self.tracker.TrackerApp.open_guided_obs_text_setup
        )
        self.assertNotIn("chart_scale", source)
        self.assertIn(
            "self._size_dialog_for_ui(dialog, 1040, 900, 900, 720)",
            source,
        )
        self.assertNotIn('dialog.state("zoomed")', source)

    def test_obs_text_settings_uses_the_new_card_ui(self):
        source = inspect.getsource(
            self.tracker.TrackerApp.open_obs_settings_dialog
        )
        self.assertIn(
            'body = self._stream_desk_card(\n            form_host,',
            source,
        )
        self.assertIn('"Text file formats"', source)
        self.assertIn('trailing_text="OBS-ready output"', source)
        self.assertIn("content_scrollbar.grid_remove()", source)
        self.assertIn("obs_settings_scroll_state", source)

    def test_achievements_text_format_is_editable_and_previewed(self):
        self.assertEqual(
            self.tracker.DEFAULT_CONFIG["obs_achievements_text_format"],
            "{default}",
        )
        source = inspect.getsource(
            self.tracker.TrackerApp.open_obs_settings_dialog
        )
        self.assertIn("achievements_format_var = tk.StringVar", source)
        self.assertIn('add_label(9, "Achievements file format:")', source)
        self.assertIn("achievements_preview_var", source)
        self.assertIn('"obs_achievements_text_format": achievements_template', source)
        export_source = inspect.getsource(
            self.tracker.TrackerApp._export_achievements_to_obs
        )
        self.assertIn(
            'self.config.get("obs_achievements_text_format")',
            export_source,
        )

    def test_custom_achievement_text_supports_placeholders_and_lines(self):
        summary = {
            "status": "ready",
            "game_title": "Sample Game",
            "unlocked": 7,
            "total": 12,
            "hardcore": True,
            "recent": [{"title": "Latest Badge"}],
            "next": {"title": "Next Badge"},
        }
        text = self.tracker.format_achievement_obs_text(
            summary,
            "{game}: {progress}{hardcore_suffix}\\nLatest: {latest}",
        )
        self.assertEqual(
            text,
            "Sample Game: 7/12 (hardcore)\nLatest: Latest Badge",
        )

    def test_obs_capture_mode_is_opt_in_and_saved_from_obs_settings(self):
        self.assertIs(self.tracker.DEFAULT_CONFIG["obs_capture_mode"], False)
        source = inspect.getsource(
            self.tracker.TrackerApp.open_obs_settings_dialog
        )
        self.assertIn("obs_capture_mode_var = tk.BooleanVar", source)
        self.assertIn("Show tracker popups inside the main app window", source)
        self.assertIn(
            '"obs_capture_mode": bool(obs_capture_mode_var.get())',
            source,
        )

    def test_capture_mode_uses_in_app_dialog_factory(self):
        factory_source = inspect.getsource(
            self.tracker.TrackerApp._create_tracker_dialog
        )
        self.assertIn("InAppOverlayDialog", factory_source)
        self.assertIn("obs_capture_mode", factory_source)
        self.assertTrue(
            issubclass(self.tracker.InAppOverlayDialog, self.tracker.tk.Frame)
        )

    def test_only_intentional_native_toplevels_bypass_capture_mode(self):
        tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"))
        parent_by_node = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parent_by_node[child] = parent

        native_callers = set()
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "tk"
                and node.func.attr == "Toplevel"
            ):
                continue
            owner = node
            while owner is not None and not isinstance(
                owner,
                (ast.FunctionDef, ast.AsyncFunctionDef),
            ):
                owner = parent_by_node.get(owner)
            native_callers.add(owner.name if owner is not None else "<module>")

        self.assertEqual(
            native_callers,
            {
                "_create_tracker_dialog",
                "_post_main_hack_selector_popup",
            },
        )
        timer_source = inspect.getsource(
            self.tracker.TrackerApp.open_native_obs_timer_window
        )
        self.assertIn(
            "self._create_tracker_dialog(self.root, force_native=True)",
            timer_source,
        )

    def test_capture_mode_wording_is_translated_in_every_language(self):
        keys = (
            "OBS Capture Mode",
            "Show tracker popups inside the main app window",
            "One OBS Window Capture source will then include the tracker's blue popups.",
            "External browsers, installers, and file pickers remain separate windows.",
        )
        for language in ("au", "es", "fr", "de", "pt-BR"):
            with self.subTest(language=language):
                for key in keys:
                    self.assertIn(key, self.tracker.UI_TRANSLATIONS[language])
                    self.assertTrue(
                        self.tracker.UI_TRANSLATIONS[language][key].strip()
                    )

    def test_all_obs_files_are_created_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_folder = Path(temporary_directory)
            existing_hack_name = output_folder / "hack_name.txt"
            existing_hack_name.write_text(
                "Keep this value",
                encoding="utf-8",
            )
            config = {
                "output_folder": str(output_folder),
                "obs_author_text_format": "{author}",
                "obs_exits_text_format": "{completed}/{total}",
                "obs_deaths_text_format": "{deaths}",
                "obs_total_deaths_text_format": "{total_deaths}",
            }

            result = self.tracker.ensure_obs_text_files(config)

            self.assertEqual(result, output_folder)
            self.assertEqual(
                {path.name for path in output_folder.glob("*.txt")},
                {
                    "author.txt",
                    "death_counter.txt",
                    "level_deaths.txt",
                    "total_deaths.txt",
                    "exits.txt",
                    "hack_name.txt",
                    "achievements.txt",
                    "level_timer.txt",
                    "game_timer.txt",
                    "now_playing.txt",
                    "streamerbot_level_events.txt",
                },
            )
            self.assertEqual((output_folder / "now_playing.txt").read_bytes(), b"")
            self.assertEqual(
                existing_hack_name.read_text(encoding="utf-8"),
                "Keep this value",
            )
            self.assertEqual(
                (output_folder / "author.txt").read_text(
                    encoding="utf-8"
                ),
                "Unknown",
            )
            self.assertEqual(
                (output_folder / "exits.txt").read_text(
                    encoding="utf-8"
                ),
                "0/Unknown",
            )
            self.assertEqual(
                (output_folder / "death_counter.txt").read_text(
                    encoding="utf-8"
                ),
                "0",
            )
            self.assertEqual(
                (output_folder / "level_deaths.txt").read_text(
                    encoding="utf-8"
                ),
                "0",
            )
            self.assertEqual(
                (output_folder / "total_deaths.txt").read_text(
                    encoding="utf-8"
                ),
                "0",
            )

    def test_guided_setup_selects_folder_and_immediately_creates_paths(self):
        class Value:
            def __init__(self, value=""):
                self.value = value

            def get(self):
                return self.value

            def set(self, value):
                self.value = value

        with tempfile.TemporaryDirectory() as temporary_directory:
            output_folder = Path(temporary_directory) / "OBS Text Files"
            app = self.tracker.TrackerApp.__new__(self.tracker.TrackerApp)
            app.output_folder_var = Value()
            app.config = {}
            app.worker = None
            app.root = object()
            app._translate_ui_text = lambda text: text
            app._show_localized_info = lambda *_args, **_kwargs: None

            with (
                mock.patch.object(
                    self.tracker.filedialog,
                    "askdirectory",
                    return_value=str(output_folder),
                ),
                mock.patch.object(self.tracker, "save_config"),
            ):
                selected = app._select_guided_obs_text_folder()

            self.assertEqual(selected, output_folder)
            self.assertEqual(app.output_folder_var.get(), str(output_folder))
            self.assertEqual(app.config["output_folder"], str(output_folder))
            for filename in (
                "now_playing.txt",
                "hack_name.txt",
                "author.txt",
                "exits.txt",
                "level_deaths.txt",
                "total_deaths.txt",
            ):
                self.assertTrue((output_folder / filename).is_file())

    def test_music_selection_and_format(self):
        music = self.tracker.obs_music
        game = {"title": "Game track", "author": "Porter"}
        player = {"title": "  Another\ntrack ", "subtitle": "Artist", "playing": True, "ready": True}
        self.assertEqual(music.track(player, game), ("Another track", "Artist"))
        for override in ({"playing": False}, {"ready": False}, {"title": ""},
                         {"verification_required": True}, {"updated_at": time.time() - 10}):
            self.assertEqual(music.track({**player, **override}, game), ("Game track", "Porter"))
        self.assertEqual(music.render("{title}{credit}", "Track", ""), "Track")
        self.assertEqual(music.render(r"{title}\n{artist}", "Track", "Artist"), "Track\nArtist")
        self.assertEqual(music.render("Now playing {title}", "", "Artist"), "")
        for template in ("{artist}", "{title}{unknown}", "{title.__class__}",
                         "{title!s}", "{title:100000}", "{title", None):
            self.assertFalse(music.valid_format(template))
            self.assertEqual(music.render(template, "Track", "Artist"), "Track — Artist")

    def assert_file_becomes(self, path, value):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if path.is_file() and path.read_text(encoding="utf-8") == value:
                return
            time.sleep(.02)
        self.assertEqual(path.read_text(encoding="utf-8"), value)

    def test_music_text_follows_player_and_live_game_without_obs_server(self):
        tracker = self.tracker
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.shutdown_in_progress = False
        app.current_hack_record = {}
        app._retroachievements_overview_summary = {}
        app.obs_widget_completed_exits = 0
        app.obs_widget_total_exits = None
        app.connection_is_connected = True
        app.app_language = "en"
        app._translate_ui_text = lambda text: text
        app.live_music = mock.Mock()
        app.live_music.game.current.return_value = {"title": "Fête", "author": "Álex"}
        app.worker = None
        app.obs_widget_server = None
        app.obs_widget_state_lock = threading.Lock()
        app.obs_widget_state = {}
        app._obs_music_display = None
        app.smwcentral_spc_native_state = {}
        for name in ("author", "game", "exits", "death_counter", "total_death_counter",
                     "game_timer", "level_timer", "obs_music_preview", "obs_music_path"):
            var = mock.Mock()
            var.get.return_value = ""
            setattr(app, name + "_var", var)

        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(
            tracker.DEFAULT_CONFIG, output_folder=folder
        ):
            app.config = {"output_folder": ""}
            path = Path(folder) / "now_playing.txt"
            app.obs_music_output = tracker.obs_music.NowPlayingOutput()
            try:
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "Fête — Álex")
                app.obs_music_preview_var.set.assert_called_with("Fête — Álex")
                app.obs_music_path_var.set.assert_called_with(str(path))
                app._refresh_obs_widget_state()
                app.obs_music_preview_var.set.assert_called_once()
                app.config["obs_music_text_format"] = "{title}"
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "Fête")
                app.config["output_folder"] = str(Path(folder) / "custom")
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "")
                path = path.parent / "custom" / path.name
                self.assert_file_becomes(path, "Fête")
                app.smwcentral_spc_native_state = dict(ready=True, playing=True, title="Radio")
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "Radio")
                app.live_music.game.current.return_value = {"title": "Next area"}
                app.smwcentral_spc_native_state["playing"] = False
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "Next area")
                app.connection_is_connected = False
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "")
                app.obs_music_preview_var.set.assert_called_with("Waiting for a song")
                app.smwcentral_spc_native_state["playing"] = True
                app._refresh_obs_widget_state()
                self.assert_file_becomes(path, "Radio")
            finally:
                app.obs_music_output.close()
            self.assert_file_becomes(path, "")

    def test_music_retries_a_locked_file(self):
        music = self.tracker.obs_music
        write = music._write
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "now_playing.txt"
            output = music.NowPlayingOutput()
            try:
                with mock.patch.object(music, "_write") as attempt:
                    def write_after_failure(path, text):
                        if attempt.call_count == 1:
                            raise PermissionError("locked")
                        write(path, text)
                    attempt.side_effect = write_after_failure
                    output.update(path, "Track")
                    self.assert_file_becomes(path, "Track")
                    self.assertEqual(attempt.call_count, 2)
                    self.assertEqual(output.error, "")
            finally:
                output.close()

    def test_obs_music_card_shows_path_and_copies_it(self):
        tracker = self.tracker
        try:
            root = tracker.tk.Tk()
        except tracker.tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app._ui_px = int
        app.config = {"output_folder": "My OBS folder"}
        app.app_language = "en"
        app._translate_ui_text = lambda text: text
        expected = str(Path("My OBS folder") / "now_playing.txt")
        app.obs_music_preview_var = tracker.tk.StringVar(root, "Track")
        app.obs_music_path_var = tracker.tk.StringVar(root, expected)
        app._build_obs_music_card(root, 0)
        card, = root.grid_slaves()
        copy, = card.grid_slaves(row=0, column=1)
        preview, = card.grid_slaves(row=1)
        app.obs_music_preview_var.set("Another track")
        self.assertEqual(preview.cget("text"), "Another track")
        with mock.patch.object(root, "clipboard_clear"), mock.patch.object(root, "clipboard_append") as append:
            copy.invoke()
            append.assert_called_once_with(expected)
        for lang in tracker.SETUP_GUIDE_TRANSLATIONS:
            app.app_language = lang
            self.assertNotEqual(app._setup_guide_text("obs_now_playing"), "obs_now_playing")


if __name__ == "__main__":
    unittest.main()

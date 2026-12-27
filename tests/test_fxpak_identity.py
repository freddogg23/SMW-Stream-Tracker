"""FXPAK copies, Boot and SRAM must identify the same cartridge, even after sanitizing."""
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class FxpakIdentityTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.card = root / "card" / "All_Hacks"
        self.card.mkdir(parents=True)
        self.folder = root / "Library"
        self.folder.mkdir()
        self.base = root / "Base.sfc"
        self.base.write_bytes(b"base")
        self.enterContext(patch.object(tracker, "save_config"))
        self.enterContext(patch.object(tracker.time, "sleep"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {"rom_builder_sd_folder": str(self.card), "platform_rom_library_folder": str(self.folder)}
        app.hack_catalog = [{"title": "My Hack?", "smwc_id": "11"}, {"title": "My Hack:", "smwc_id": "22"}]
        app.fxpak_settings = {"PythonPath": __file__, "LauncherScriptPath": __file__}
        app._run_installed_fxpak_launcher = Mock(side_effect=AssertionError("title-only lookup"))
        app.root = SimpleNamespace(after=lambda _, callback: callback())
        app.downloader_cancel_event = threading.Event()
        app._post_downloader_progress = Mock()
        app._finish_filtered_hack_download = Mock()
        app._translate_ui_text = str
        app._ensure_qusb2snes_running = Mock()
        app._pause_tracker_bridge_for_fxpak_files = Mock()
        app._resume_tracker_bridge_after_fxpak_files = Mock()
        self.ws = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(self.ws, "FXPAK Pro"))
        app._fxpak_request = Mock()
        self.usb = {}

        def upload(_ws, source, remote):
            self.assertEqual(Path(source).name, PurePosixPath(remote).name)
            if remote in self.usb:
                return "already_on_usb"
            self.usb[remote] = Path(source).read_bytes()
            return "uploaded"

        app._upload_rom_to_fxpak_usb = upload
        app._list_fxpak_folder = lambda _ws, folder: [
            PurePosixPath(path).name for path in self.usb if str(PurePosixPath(path).parent) == folder
        ]

    def test_bulk_copy_repeated_send_launch_and_save_use_the_same_two_stems(self):
        app = self.app
        for game in app.hack_catalog:
            local = tracker.rom_builder_expected_rom_path(self.folder, app._distinct_library_game(game))
            local.parent.mkdir(exist_ok=True)
            local.write_bytes(game["smwc_id"].encode())
        for repeat in (False, True):
            app._filtered_hack_download_worker(
                app.hack_catalog, self.base, self.folder, self.card, "/All_Hacks", "", ""
            )
            results = app._finish_filtered_hack_download.call_args.args[0]
            self.assertEqual(len(results), 2)
            for row in results:
                number = row["smwc_id"]
                path = f"/All_Hacks/M/My Hack_ [SMWC {number}].sfc"
                self.assertEqual(row["fxpak_path"], path)
                self.assertEqual(row["sd_copy_status"], "already_on_sd" if repeat else "copied")
                self.assertEqual(row["usb_upload_status"], "already_on_usb" if repeat else "uploaded")
                self.assertEqual(Path(row["sd_output_path"]).read_bytes(), number.encode())
                self.assertEqual(self.usb[path], number.encode())

        self.usb["/All_Hacks/M/My Hack_.sfc"] = b"unknown"
        for game in reversed(app.hack_catalog):
            number = game["smwc_id"]
            path = f"/All_Hacks/M/My Hack_ [SMWC {number}].sfc"
            self.assertEqual(app._run_fxpak_game_launch(game, "FXPAK Pro")["path"], path)
            app._fxpak_request.assert_called_with(self.ws, "Boot", [path])
            result = app._perform_fxpak_save_import(game, self.base, prepared=(number.encode(), False))
            save = Path(result["destination"])
            self.assertEqual(save.stem, PurePosixPath(path).stem)
            self.assertEqual(save.read_bytes(), number.encode())
        self.assertEqual(len(list((self.card.parent / "sd2snes" / "saves").glob("*.srm"))), 2)

    def test_only_one_explicit_legacy_owner_can_keep_untagged_save(self):
        app = self.app
        first, second = app.hack_catalog
        old = "/All_Hacks/M/My Hack_.sfc"
        self.usb[old] = b"original"
        app.config["fxpak_rom_mappings"] = {"smwc:11": old}
        self.assertEqual(app._fxpak_remote_rom_path_for_game(first), old)
        self.assertEqual(app._run_fxpak_game_launch(first, "FXPAK Pro")["path"], old)
        self.assertIn("[SMWC 22]", app._fxpak_remote_rom_path_for_game(second))
        with self.assertRaises(FileNotFoundError):
            app._run_fxpak_game_launch(second, "FXPAK Pro")
        app._fxpak_request.assert_called_once_with(self.ws, "Boot", [old])

    def test_shared_legacy_mappings_ignore_folder_and_extension_and_do_not_guess(self):
        app = self.app
        first, second = app.hack_catalog
        first["rom_path"] = "/All_Hacks/M/My Hack_.sfc"
        second["rom_path"] = "/Other/MY HACK_.smc"
        app.config["fxpak_rom_mappings"] = {"smwc:11": first["rom_path"], "smwc:22": second["rom_path"]}
        for game in app.hack_catalog:
            self.usb[game["rom_path"]] = b"ambiguous"
            expected = f'/All_Hacks/M/My Hack_ [SMWC {game["smwc_id"]}].sfc'
            self.assertEqual(app._fxpak_remote_rom_path_for_game(game), expected)
            with self.assertRaises(FileNotFoundError):
                app._resolve_fxpak_rom_path(self.ws, game, "/All_Hacks")
            local = tracker.rom_builder_expected_rom_path(self.folder, app._distinct_library_game(game))
            local.parent.mkdir(exist_ok=True)
            local.write_bytes(game["smwc_id"].encode())
            self.assertEqual(app._run_fxpak_game_launch(game, "FXPAK Pro")["path"], expected)
            self.assertEqual(self.usb[expected], game["smwc_id"].encode())
            self.assertEqual(self.usb[game["rom_path"]], b"ambiguous")

    def test_managed_rom_usb_and_mounted_names_match_even_for_ascii_alias_collisions(self):
        app = self.app
        app.non_smw_rom_library = []
        for name in ("My Game (A).smc", "My Game [A].sfc"):
            source = self.folder / name
            source.write_bytes(name.encode())
            tracker.import_non_smw_rom(source, app.non_smw_rom_library, self.folder / "managed")
        for game in app.non_smw_rom_library:
            expected = app._fxpak_remote_rom_path_for_game(game)
            self.assertIn(" [ROM ", expected)
            result = app._run_fxpak_game_launch(game, "FXPAK Pro")
            self.assertEqual(result["path"], expected)
            self.assertEqual(self.usb[expected], game["filename"].encode())
            path, _ = tracker.rom_builder_copy_rom_to_sd(
                Path(game["local_rom_path"]), self.card, app._fxpak_identity_game(game)
            )
            self.assertEqual("/All_Hacks/" + path.relative_to(self.card).as_posix(), expected)
        self.assertEqual(len(self.usb), 2)

    def test_previous_shared_save_does_not_gain_an_owner_after_one_repair(self):
        app = self.app
        first, second = app.hack_catalog
        app.worker = None
        app.stats_db = Mock()
        old = "/All_Hacks/M/My Hack_.sfc"
        self.usb[old] = b"unknown"
        app.config["fxpak_rom_mappings"] = {"smwc:11": old, "smwc:22": old}
        for game in app.hack_catalog:
            self.assertFalse(app._catalog_game_has_downloaded_rom(game, "FXPAK Pro"))
        app._save_fxpak_mapping(first, "/All_Hacks/M/My Hack_ [SMWC 11].sfc")
        opened = tracker.TrackerApp.__new__(tracker.TrackerApp)
        opened.config = dict(app.config)
        opened.hack_catalog = [dict(first), dict(second)]
        self.assertIn("[SMWC 22]", opened._fxpak_remote_rom_path_for_game(second))
        self.assertFalse(opened._catalog_game_has_downloaded_rom(second, "FXPAK Pro"))
        self.assertTrue(opened._catalog_game_has_downloaded_rom(first, "FXPAK Pro"))

    def test_sd_browser_maps_only_tagged_ids_when_legacy_filename_is_ambiguous(self):
        app = self.app
        app.fxpak_sd_widgets = {"status_var": Mock()}
        app._set_fxpak_sd_busy = Mock()
        app._refresh_fxpak_sd_rows = Mock()
        records = [{"filename": name, "title": name, "path": "/All_Hacks/M/" + name} for name in (
            "My Hack_.sfc", "My Hack_ [SMWC 22].sfc", "My Hack_ [SMWC 11].sfc"
        )]
        app._finish_fxpak_sd_scan(records, "FXPAK Pro", "/All_Hacks")
        self.assertEqual([record.get("smwc_id") for record in records], [None, "22", "11"])

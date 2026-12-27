"""Check the card path seen by Play after a transfer or a successful scan."""
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from tests.test_fxpak_usb_inventory import Card


class FxpakCardPathTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.volume = root / "card"
        self.hacks = self.volume / "SNES" / "My Hacks"
        self.hacks.mkdir(parents=True)
        (self.volume / "sd2snes").mkdir()
        self.library = root / "library"
        self.library.mkdir()
        self.base = root / "Base.sfc"
        self.base.write_bytes(b"base")
        self.enterContext(patch.object(tracker, "save_config"))
        self.enterContext(patch.object(tracker.time, "sleep"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.card = Card()
        self.card.files.clear()
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(rom_builder_sd_folder=str(self.hacks), fxpak_sd_root="/All_Hacks")
        app.fxpak_settings = {"SDRoot": "/All_Hacks"}
        app.hack_catalog = [{"title": "My Hack", "smwc_id": "11", "download_url": "mock.zip"}]
        app.root = SimpleNamespace(after=lambda _, cb: cb())
        app._translate_ui_text = str
        app._ensure_qusb2snes_running = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(self.card, "FXPAK Pro"))
        app._mounted_fxpak_sd_volume_roots = Mock(return_value=[self.volume])
        app._pause_tracker_bridge_for_fxpak_files = Mock()
        app._resume_tracker_bridge_after_fxpak_files = Mock()
        app.downloader_cancel_event = threading.Event()
        app._post_downloader_progress = Mock()
        app._finish_filtered_hack_download = Mock()
        app.fxpak_sd_widgets = {"status_var": Mock()}
        app._set_fxpak_sd_busy = app._refresh_fxpak_sd_rows = Mock()
        self.expected = "/SNES/My Hacks/M/My Hack.sfc"

    def transfer(self, usb=""):
        app = self.app
        app._filtered_hack_download_worker(app.hack_catalog, self.base, self.library, self.hacks, usb, "", "")
        rows, _, _, error = app._finish_filtered_hack_download.call_args.args[:4]
        self.assertFalse(error, error)
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_card_relative_paths_for_existing_and_newly_patched_games(self):
        with patch.object(tracker, "rom_builder_download_file"), \
                patch.object(tracker, "rom_builder_extract_patches", return_value=[Path("patch.bps")]), \
                patch.object(tracker, "rom_builder_apply_patch_with_variants", return_value=(b"new", "raw")):
            newly_patched = self.transfer()
        again = self.transfer()
        for result, status in [(newly_patched, "copied"), (again, "already_on_sd")]:
            with self.subTest(status=status):
                self.assertEqual(result["sd_copy_status"], status, result)
                self.assertEqual(Path(result["sd_output_path"]).read_bytes(), b"new")
                self.assertEqual(result["fxpak_path"], self.expected)

    def test_sd_success_keeps_its_actual_path_if_usb_fails(self):
        (self.library / "My Hack.sfc").write_bytes(b"original")
        self.app._upload_catalog_rom_to_fxpak_usb = Mock(side_effect=RuntimeError("offline"))
        result = self.transfer("/USB")
        self.assertEqual(result["sd_copy_status"], "copied")
        self.assertEqual(result["usb_upload_status"], "failed")
        self.assertEqual(result["fxpak_path"], self.expected)

    def test_detected_volume_without_firmware_folder(self):
        (self.volume / "sd2snes").rmdir()
        (self.library / "My Hack.sfc").write_bytes(b"original")
        self.assertEqual(self.transfer()["fxpak_path"], self.expected)

    def scan(self, *paths):
        self.card.files = {path: b"game" for path in paths}
        records = [dict(filename=PurePosixPath(path).name, title="My Hack", path=path) for path in paths]
        self.app._finish_fxpak_sd_scan(records, "FXPAK Pro", "/SNES/My Hacks")

    def play(self):
        return self.app._run_fxpak_game_launch(self.app.hack_catalog[0], "FXPAK Pro")["path"]

    def random_titles(self):
        self.app.platform_var = SimpleNamespace(get=lambda: "FXPAK Pro")
        return [g["title"] for g in self.app._random_main_hack_candidates("Any", "Any", "Any")]

    def test_rescan_after_play_excludes_removed_card_game_without_losing_its_mapping(self):
        app = self.app
        app.stats_db = Mock()
        app.worker = None
        self.scan(self.expected)
        app._save_fxpak_mapping(app.hack_catalog[0], self.play())
        self.assertEqual(self.random_titles(), ["My Hack"])
        self.scan()
        self.assertEqual(self.random_titles(), [])
        self.assertEqual(app.config["fxpak_rom_mappings"]["smwc:11"], self.expected)
        self.scan(self.expected)
        self.assertEqual(self.random_titles(), ["My Hack"])
        self.assertEqual(self.play(), self.expected)

    def test_empty_scan_does_not_offer_an_unlaunchable_pc_only_game_on_fxpak(self):
        source = self.library / "My Hack.sfc"
        source.write_bytes(b"game")
        self.app.hack_catalog[0]["local_rom_path"] = str(source)
        self.scan()
        with self.assertRaises(FileNotFoundError):
            self.play()
        self.assertEqual(self.random_titles(), [])
        self.assertTrue(self.app._catalog_game_has_downloaded_rom(self.app.hack_catalog[0], "RetroArch"))

    def test_scan_matches_existing_smc_as_direct_play_does(self):
        path = self.expected.replace(".sfc", ".SMC")
        self.scan(path)
        self.assertEqual(self.play(), path)
        self.assertEqual(self.random_titles(), ["My Hack"])

    def test_rescan_limits_absence_to_scanned_folder_and_accepts_later_success(self):
        app = self.app
        app.stats_db = Mock()
        app.worker = None
        app.config["fxpak_rom_mappings"] = {"smwc:11": "/SNES/My Hacks Backup/M/My Hack.sfc"}
        self.scan()
        self.assertEqual(self.random_titles(), ["My Hack"])
        self.card.files[self.expected] = b"game"
        app._save_fxpak_mapping(app.hack_catalog[0], self.play())
        self.assertEqual(self.random_titles(), ["My Hack"])
        self.scan()
        self.assertEqual(self.random_titles(), [])
        self.card.files[self.expected] = b"game"
        app._save_fxpak_mapping(app.hack_catalog[0], self.play())
        self.assertEqual(self.random_titles(), ["My Hack"])

    def test_fresh_scan_finds_moved_game_in_nested_folder_and_rechecks_before_boot(self):
        path = "/SNES/My Hacks/Favorites/Finished/My Hack.sfc"
        self.app.config["fxpak_rom_mappings"] = {"smwc:11": "/All_Hacks/M/My Hack.sfc"}
        self.scan(path)
        self.assertEqual(self.play(), path)
        self.card.files.clear()
        with self.assertRaises(FileNotFoundError):
            self.play()
        self.assertEqual([r for r in self.card.requests if r[0] == "Boot"], [("Boot", path)])

    def test_only_unambiguous_scan_matches_are_offered_to_random(self):
        self.scan("/SNES/My Hacks/A1/My Hack.sfc", "/SNES/My Hacks/A2/My Hack.sfc")
        with self.assertRaises(FileNotFoundError):
            self.play()
        self.app._catalog_playable_filter_cache = {"results": {"smwc:11": False}}
        self.scan(self.expected)
        self.assertIsNone(self.app._catalog_playable_filter_cache)
        self.assertTrue(self.app._catalog_game_has_downloaded_rom(self.app.hack_catalog[0], "FXPAK Pro"))
        self.assertEqual(self.play(), self.expected)
        self.scan()
        self.assertFalse(self.app._catalog_game_has_downloaded_rom(self.app.hack_catalog[0], "FXPAK Pro"))

    def test_scanned_files_respect_collision_tags_and_card_deletion(self):
        app = self.app
        app.hack_catalog.append(dict(title="My Hack", smwc_id="22"))
        tagged = "/SNES/My Hacks/M/My Hack [SMWC 11].sfc"
        self.scan(self.expected, tagged)
        self.assertEqual(self.play(), tagged)
        self.assertFalse(app._catalog_game_has_downloaded_rom(app.hack_catalog[1], "FXPAK Pro"))
        app.fxpak_sd_widgets = {}
        app.stats_db = Mock()
        app._catalog_playable_filter_cache = {"results": {"smwc:11": True}}
        app._finish_fxpak_sd_delete([tagged])
        self.assertIsNone(app._catalog_playable_filter_cache)
        self.assertFalse(app._catalog_game_has_downloaded_rom(app.hack_catalog[0], "FXPAK Pro"))

    def test_configured_usb_folder_and_legacy_import(self):
        self.card.files[self.expected] = b"game"
        self.app.config["rom_builder_usb_folder"] = "/SNES/My Hacks"
        self.assertEqual(self.play(), self.expected)
        self.app.config["rom_builder_usb_folder"] = "/All_Hacks"
        self.app.fxpak_settings["SDRoot"] = "/Legacy"
        legacy = "/Legacy/M/My Hack.sfc"
        self.card.files[legacy] = b"game"
        self.assertEqual(self.play(), legacy)

    def test_imported_snes_game_uses_same_file_instead_of_uploading_another_copy(self):
        app = self.app
        source = self.library / "My Game.sfc"
        source.write_bytes(b"game")
        app.non_smw_rom_library = []
        app.platform_var = SimpleNamespace(get=lambda: "FXPAK Pro")
        app.downloader_dialog = None
        app.downloader_widgets = {"copy_to_sd_var": SimpleNamespace(get=lambda: True),
                                  "sd_folder_var": SimpleNamespace(get=lambda: str(self.hacks))}
        app.status_var = Mock()
        app._format_ui_text = lambda text, **kw: text.format(**kw)
        app._start_game_library_retroachievements_scan = Mock()
        original = tracker.import_non_smw_rom
        with patch.object(tracker.filedialog, "askopenfilenames", return_value=[str(source)]), \
                patch.object(tracker, "import_non_smw_rom", side_effect=lambda p, r: original(p, r, self.library / "managed")), \
                patch.object(tracker, "save_non_smw_rom_library"), patch.object(tracker.messagebox, "showinfo"), \
                patch.object(tracker.threading, "Thread", side_effect=lambda target, **kw: SimpleNamespace(start=target)):
            app._import_snes_roms_from_downloader()
        copied = next(self.hacks.rglob("*.sfc"))
        remote = "/" + copied.relative_to(self.volume).as_posix()
        self.card.files[remote] = copied.read_bytes()
        self.card.folders.update(str(p) for p in PurePosixPath(remote).parents if str(p) != "/")
        result = app._run_fxpak_game_launch(app.non_smw_rom_library[0], "FXPAK Pro")
        self.assertEqual(result["path"], remote)
        self.assertFalse(any(op == "PutFile" for op, path in self.card.requests))

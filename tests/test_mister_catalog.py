"""Catalog and transfer regression tests using an in-memory MiSTer."""
import io
from pathlib import Path
from types import SimpleNamespace
import stat
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class MisterCatalogTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {
            "selected_platform": "MiSTer", "active_mister_profile": "Nano",
            "mister_host": "nano.local", "mister_ssh_fingerprint": "known",
            "mister_profiles": [{"name": "Nano"}, {"name": "Multisystem"}],
        }
        app.platform_var = SimpleNamespace(get=lambda: app.config["selected_platform"])
        app._open_mister_ssh_client = Mock()
        app._verified_mister_peer = Mock()
        app._mister_host_key_fingerprint = Mock(return_value="known")
        app.mister_session_password = ""
        app.worker = SimpleNamespace(config={})
        app.root = SimpleNamespace(after=lambda _, fn: fn())
        app.downloader_dialog = None
        app.downloader_widgets = {}
        app._show_localized_info = Mock()
        self.target = app._mister_launch_target()
        self.game = {"title": "My Hack", "smwc_id": "12"}
        self.root = tracker.MISTER_DEFAULT_ROM_ROOT
        self.name = tracker.mister_safe_rom_filename(self.game)
        self.rom = self.root + "/" + self.name
        self.client = app._open_mister_ssh_client.return_value
        self.sftp = self.client.open_sftp.return_value
        self.sftp.open.side_effect = FileNotFoundError
        self.sftp.listdir_attr.return_value = [self.file(self.name)]

    @staticmethod
    def file(name, size=1234):
        return SimpleNamespace(filename=name, st_size=size, st_mode=stat.S_IFREG)

    def scan(self, catalog=None):
        return self.app._scan_mister_catalog_paths(self.target, catalog or [self.game], "")

    def switch(self):
        self.app.config.update(active_mister_profile="Multisystem", mister_host="second.local")

    def test_legacy_upgrade_scans_console_once_and_preserves_card_only_game(self):
        app = self.app
        app.config["platform_rom_mappings"] = {"MiSTer": {"smwc:12": self.rom}}
        self.assertFalse(app._catalog_game_has_downloaded_rom(self.game, probe_direct_paths=False))
        catalog = [self.game] + [dict(title=f"Missing {n}", smwc_id=str(n)) for n in range(100, 400)]
        matches = self.scan(catalog)
        self.assertEqual(matches, {"smwc:12": self.rom})
        self.sftp.listdir_attr.assert_called_once_with(self.root)
        self.sftp.stat.assert_not_called()
        self.assertTrue(app._catalog_game_has_downloaded_rom(self.game, mister_paths=matches))
        with patch.object(tracker, "save_config") as save:
            app._remember_mister_catalog_paths(self.target, matches)
            save.assert_called_once()
        self.assertTrue(app._catalog_game_has_downloaded_rom(self.game))
        self.assertTrue(app._catalog_game_has_downloaded_rom(self.game, probe_direct_paths=False))
        self.switch()
        self.assertFalse(app._catalog_game_has_downloaded_rom(self.game))

    def test_usb_first_and_sd_fallback(self):
        usb = self.root.replace("/media/fat", "/media/usb2")
        def read(path, mode):
            if path.endswith("device.bin"):
                return io.BytesIO((1).to_bytes(4, "little"))
            return io.BytesIO(b"device /media/usb2 exfat rw 0 0\n")
        self.sftp.open.side_effect = read
        self.sftp.listdir_attr.side_effect = lambda folder: (
            [self.file(self.name.upper())] if folder == usb
            else [self.file(self.name), self.file("Second.smc")])
        matches = self.scan([self.game, dict(title="Second")])
        self.assertEqual(matches["smwc:12"], usb + "/" + self.name.upper())
        self.assertEqual(matches["title:second"], self.root + "/Second.smc")
        self.assertEqual(self.sftp.listdir_attr.call_count, 2)
        self.assertTrue(self.app._catalog_game_has_downloaded_rom(dict(self.game, rom_path=matches["smwc:12"])))

    def test_invalid_and_ambiguous_entries_are_skipped(self):
        self.sftp.listdir_attr.return_value = [self.file(self.name), self.file("My Hack.smc")]
        self.assertEqual(self.scan(), {})
        self.sftp.listdir_attr.return_value = [self.file(self.name, 0), self.file("../" + self.name)]
        self.assertEqual(self.scan(), {})

    def test_remote_paths_and_mappings_are_platform_specific(self):
        app = self.app
        fx_game = dict(self.game, rom_path="/All_Hacks/M/My Hack.sfc")
        app.config["fxpak_rom_mappings"] = {"smwc:12": fx_game["rom_path"]}
        app.fxpak_path_map = {"title:myhack": fx_game["rom_path"]}
        for game in (self.game, fx_game):
            for probe in (False, True):
                self.assertFalse(app._catalog_game_has_downloaded_rom(game, "MiSTer", probe_direct_paths=probe))
                self.assertFalse(app._catalog_game_has_downloaded_rom(game, "RetroArch", probe_direct_paths=probe))
                self.assertTrue(app._catalog_game_has_downloaded_rom(game, "FXPAK Pro", probe_direct_paths=probe))
        app.config["fxpak_rom_mappings"] = {}
        app.fxpak_path_map = {}
        self.assertFalse(app._catalog_game_has_downloaded_rom(dict(self.game, rom_path=self.rom), "FXPAK Pro"))

    def test_downloader_remembers_completed_uploads_only_for_its_own_console(self):
        results = [
            dict(self.game, mister_upload_status="already_on_mister", mister_upload_path=self.rom),
            dict(title="B", mister_upload_status="failed", mister_upload_path=self.root + "/B.sfc"),
        ]
        with patch.object(tracker, "save_config") as save:
            self.app._finish_filtered_hack_download(results, {}, False, "", Path("."), None, "", self.root, self.target)
            self.assertTrue(self.app._catalog_game_has_downloaded_rom(self.game))
            self.assertFalse(self.app._catalog_game_has_downloaded_rom({"title": "B"}))
            self.switch()
            self.app._finish_filtered_hack_download(results, {}, False, "", Path("."), None, "", self.root, self.target)
            self.assertFalse(self.app._catalog_game_has_downloaded_rom(self.game))
            save.assert_called_once()

    def test_inventory_failure_preserves_paths_and_closes_connection(self):
        with patch.object(tracker, "save_config"):
            self.app._remember_mister_catalog_paths(self.target, {"smwc:12": self.rom})
        self.sftp.listdir_attr.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.scan()
        self.sftp.close.assert_called_once()
        self.client.close.assert_called_once()
        self.assertTrue(self.app._catalog_game_has_downloaded_rom(self.game))

    def test_missing_file_on_successful_scan_removes_stale_mapping(self):
        with patch.object(tracker, "save_config"):
            self.app._remember_mister_catalog_paths(self.target, {"smwc:12": self.rom})
            self.sftp.listdir_attr.return_value = []
            matches = self.scan()
            self.assertFalse(self.app._catalog_game_has_downloaded_rom(self.game, mister_paths=matches))
            self.app._remember_mister_catalog_paths(self.target, matches)
        self.assertFalse(self.app._catalog_game_has_downloaded_rom(self.game))

    def test_scan_mismatch_aborts_before_listing(self):
        self.app._mister_host_key_fingerprint.return_value = "other"
        with self.assertRaises(RuntimeError):
            self.scan()
        self.client.open_sftp.assert_not_called()
        self.client.close.assert_called_once()

    def test_picker_profile_switch_does_not_import_to_new_device(self):
        def pick(**kwargs):
            self.switch()
            return ("test.sfc",)
        self.app.downloader_widgets = {"upload_to_mister_var": SimpleNamespace(get=lambda: True)}
        with patch.object(tracker.filedialog, "askopenfilenames", side_effect=pick):
            self.app._import_snes_roms_from_downloader()
        self.app._show_localized_info.assert_called_once()
        self.app._open_mister_ssh_client.assert_not_called()

    def test_queued_download_aborts_if_target_changes(self):
        self.app._finish_filtered_hack_download = Mock()
        self.switch()
        self.app._filtered_hack_download_worker([], Path("base"), Path("."), None, "", "", "", self.root, self.target)
        self.app._open_mister_ssh_client.assert_not_called()
        self.assertIn("changed", self.app._finish_filtered_hack_download.call_args.args[3])


if __name__ == "__main__":
    unittest.main()

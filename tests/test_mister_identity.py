"""Launch identity and drive-change regressions, with no network or hardware."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import stat
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class MisterIdentityTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        # Windows can supply TEMP through a short (8.3) path alias.
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(tracker, "save_config"))
        app.config = {"selected_platform": "MiSTer", "active_mister_profile": "Test",
                      "mister_host": "test.invalid", "platform_rom_library_folder": str(self.folder)}
        app.platform_var = SimpleNamespace(get=lambda: "MiSTer")
        self.game = {"title": "My Hack", "smwc_id": "11"}
        app.hack_catalog = [self.game]
        self.target = app._mister_launch_target()
        self.root = tracker.MISTER_DEFAULT_ROM_ROOT
        self.client = Mock()
        self.card = self.client.open_sftp.return_value
        self.card.open.side_effect = FileNotFoundError
        self.card.stat.return_value = self.entry("My Hack.sfc")
        self.card.listdir_attr.return_value = []
        self.card.listdir.return_value = []
        app._open_mister_ssh_client = Mock(return_value=self.client)
        app._verified_mister_peer = Mock()
        app._mister_sftp_makedirs = Mock()
        app.mister_session_password = ""

    @staticmethod
    def entry(name):
        return SimpleNamespace(filename=name, st_mode=stat.S_IFREG, st_size=4096)

    def test_local_sequel_never_selected_for_launch_or_save_import(self):
        app = self.app
        (self.folder / "My Hack 2.sfc").write_bytes(b"sequel")
        self.card.listdir_attr.return_value = [self.entry("SNES_20250605.rbf")]
        with self.assertRaises(FileNotFoundError):
            app._run_mister_game_launch(dict(self.game))
        self.card.put.assert_not_called()
        self.client.exec_command.assert_not_called()
        with self.assertRaises(FileNotFoundError):
            app._mister_save_destination(self.game)
        app._list_fxpak_folder = Mock(return_value=["My Hack 2.sfc"])
        with self.assertRaises(FileNotFoundError):
            app._resolve_fxpak_rom_path(Mock(), self.game, "/All_Hacks")

    def test_exact_title_or_id_required_and_duplicate_copies_do_not_guess(self):
        resolve = self.app._resolve_local_rom_path
        correct = self.folder / "My Hack.sfc"
        (self.folder / "My Hack v2.sfc").write_bytes(b"later version")
        with self.assertRaises(FileNotFoundError):
            resolve(self.game, "MiSTer")
        correct.write_bytes(b"original")
        self.assertEqual(resolve(self.game, "MiSTer")[0], correct)
        (self.folder / "My Hack.smc").write_bytes(b"other copy")
        with self.assertRaisesRegex(RuntimeError, "Multiple"):
            resolve(self.game, "MiSTer")
        (self.folder / "_library_index.json").write_text(
            json.dumps({"entries": {"11": {"output_path": correct.name}}}), encoding="utf-8")
        self.assertEqual(resolve(self.game, "MiSTer")[0], correct)

    def colliding_titles(self):
        first, second = dict(self.game, title="My Hack?"), dict(self.game, title="My Hack:", smwc_id="22")
        self.app.hack_catalog = [first, second]
        return first, second

    def test_two_ids_with_one_unclaimed_legacy_basename_do_not_share_save(self):
        first, second = self.colliding_titles()
        app = self.app
        self.card.listdir.return_value = ["My Hack_.sfc"]
        self.card.listdir_attr.return_value = [self.entry("My Hack_.sfc")]
        self.assertEqual(app._scan_mister_catalog_paths(self.target, app.hack_catalog, ""), {})
        (self.folder / "My Hack_.sfc").write_bytes(b"unknown owner")
        saves = []
        for game in (first, second):
            self.assertFalse(app._mister_rom_on_card(self.card, game))
            with self.assertRaisesRegex(FileNotFoundError, "share"):
                app._resolve_local_rom_path(game, "MiSTer")
            name = app._mister_rom_filename(game)
            self.assertIn(f'[SMWC {game["smwc_id"]}]', name)
            path = self.folder / name
            path.write_bytes(b"identified")
            self.assertEqual(app._resolve_local_rom_path(game, "MiSTer")[0], path)
            saves.append(app._mister_save_destination(game))
        self.assertNotEqual(*saves)
        self.card.listdir_attr.return_value = [self.entry(app._mister_rom_filename(g)) for g in (first, second)]
        found = app._scan_mister_catalog_paths(self.target, app.hack_catalog, "")
        self.assertEqual(len(set(found.values())), 2)

    def test_unique_legacy_mapping_keeps_save_and_other_game_gets_tag(self):
        first, second = self.colliding_titles()
        app = self.app
        old_path = self.root + "/My Hack_.sfc"
        app._remember_mister_catalog_paths(self.target, {"smwc:11": old_path})
        self.card.listdir.return_value = ["My Hack_.sfc"]
        self.assertEqual(app._mister_rom_on_card(self.card, first), old_path)
        self.assertEqual(app._mister_rom_filename(first), "My Hack_.sfc")
        self.assertFalse(app._mister_rom_on_card(self.card, second))
        self.assertIn("[SMWC 22]", app._mister_rom_filename(second))
        app._remember_mister_catalog_paths(self.target, {"smwc:22": old_path})
        for game in (first, second):
            self.assertFalse(app._mister_rom_on_card(self.card, game))
            self.assertFalse(app._catalog_game_has_downloaded_rom(game))

    def test_repairing_one_old_mapping_never_gives_the_other_game_its_save(self):
        first, second = self.colliding_titles()
        shared = self.root + "/My Hack_.sfc"
        self.card.listdir.return_value = ["My Hack_.sfc"]
        for method in ("play", "scan"):
            with self.subTest(method=method):
                app = self.app
                app.config.pop("mister_ambiguous_sram_stems", None)
                app.config["platform_rom_mappings"] = {"MiSTer": {"smwc:11": shared, "smwc:22": shared}}
                self.assertFalse(app._mister_rom_on_card(self.card, second))
                repaired = self.root + "/My Hack_ [SMWC 11].sfc"
                if method == "play":
                    app._save_platform_rom_mapping(first, "MiSTer", repaired)
                else:
                    app._remember_mister_catalog_paths(self.target, {"smwc:11": repaired})
                self.assertEqual(app._mister_rom_on_card(self.card, first), repaired)
                self.assertFalse(app._mister_rom_on_card(self.card, second))
                reopened = tracker.TrackerApp.__new__(tracker.TrackerApp)
                reopened.config = json.loads(json.dumps(app.config))
                reopened.hack_catalog = [first, second]
                self.assertFalse(reopened._mister_rom_on_card(self.card, second))
                self.assertFalse(reopened._mister_rom_on_card(self.card, dict(second, rom_path=shared)))
                self.assertIn("[SMWC 22]", reopened._mister_rom_filename(second))
                reopened.config["active_mister_profile"] = "Other"
                reopened._remember_mister_catalog_paths(reopened._mister_launch_target(), {"smwc:22": shared})
                self.assertEqual(reopened._mister_rom_on_card(self.card, second), shared)

    def test_tagged_rom_is_tracked_as_the_correct_catalog_title(self):
        first, second = self.colliding_titles()
        worker = tracker.TrackerWorker.__new__(tracker.TrackerWorker)
        worker.hack_catalog = [first, second]
        stem = Path(self.app._mister_rom_filename(second)).stem
        self.assertEqual(worker.find_hack(stem, {})[0], second)

    def test_downloader_and_scan_agree_on_tagged_rom_per_id(self):
        first, second = self.colliding_titles()
        (self.folder / "My Hack_.sfc").write_bytes(b"legacy")
        tagged_game = self.app._distinct_library_game(second)
        path = tracker.rom_builder_expected_rom_path(self.folder, tagged_game)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"second")
        self.assertEqual(path.name, self.app._mister_rom_filename(second))
        self.assertFalse(self.app._catalog_game_exists_in_local_library(first))
        self.assertTrue(self.app._catalog_game_exists_in_local_library(second))
        self.assertEqual(self.app._resolve_local_rom_path(second, "MiSTer")[0], path)

    def test_different_folders_and_extensions_cannot_hide_a_shared_save(self):
        first = dict(self.game, rom_path="/media/fat/games/SNES/A/Shared.sfc")
        second = dict(title="Other", smwc_id="22", rom_path="/media/fat/games/SNES/B/SHARED.smc")
        self.app.hack_catalog = [first, second]
        for game in self.app.hack_catalog:
            self.assertFalse(self.app._mister_rom_on_card(self.card, game))
            self.assertFalse(self.app._catalog_game_has_downloaded_rom(game))

    def test_inactive_usb_path_is_no_longer_random_eligible_after_successful_scan(self):
        app = self.app
        usb_path = self.root.replace("/media/fat", "/media/usb2") + "/My Hack.sfc"
        self.game["rom_path"] = usb_path
        app._remember_mister_catalog_paths(self.target, {"smwc:11": usb_path})
        self.assertTrue(app._catalog_game_has_downloaded_rom(self.game))
        found = app._scan_mister_catalog_paths(self.target, app.hack_catalog, "")
        self.assertFalse(app._catalog_game_has_downloaded_rom(self.game, mister_paths=found))
        app._remember_mister_catalog_paths(self.target, found)
        self.assertFalse(app._catalog_game_has_downloaded_rom(self.game))
        self.assertEqual(app._random_main_hack_candidates("Any", "Any", "Any"), [])
        self.card.listdir_attr.return_value = [self.entry("My Hack.sfc")]
        found = app._scan_mister_catalog_paths(self.target, app.hack_catalog, "")
        app._remember_mister_catalog_paths(self.target, found)
        self.assertEqual(app._random_main_hack_candidates("Any", "Any", "Any"), [self.game])


if __name__ == "__main__":
    unittest.main()

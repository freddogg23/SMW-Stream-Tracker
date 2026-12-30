"""Verify the exact RetroArch folder and MiSTer RetroAchievements section."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from tests import test_mister_extended as fixtures


class RetroArchDestinationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.app = object.__new__(tracker.TrackerApp)
        self.app.config = {
            "selected_platform": "RetroArch",
            "retroarch_executable_path": str(self.root / "retroarch.exe"),
            "retroarch_core_path": str(self.root / "cores" / "bsnes_mercury_performance_libretro.dll"),
        }
        self.rom = self.root / "games" / "World B" / "Game.sfc"
        self.rom.parent.mkdir(parents=True)
        self.rom.write_bytes(b"dummy")
        self.game = dict(title="Game", local_rom_path=str(self.rom))
        self.source = self.root / "import.srm"
        self.source.write_bytes(b"N" * 2048)
        self.saves = self.root / "saves"
        self.sibling = self.saves / "World A" / "Game.srm"
        self.sibling.parent.mkdir(parents=True)
        self.sibling.write_bytes(b"A" * 2048)

    def import_save(self, settings):
        (self.root / "retroarch.cfg").write_text(
            f'savefile_directory = "{self.saves}"\n{settings}\n', encoding="utf-8")
        result = self.app._perform_save_file_import(self.game, self.source, "RetroArch")
        self.assertEqual(self.sibling.read_bytes(), b"A" * 2048)
        self.assertEqual(list(self.sibling.parent.iterdir()), [self.sibling])
        return result

    def test_import_backs_up_and_overwrites_only_the_selected_content_folder(self):
        target = self.saves / "World B" / "Game.srm"
        target.parent.mkdir()
        target.write_bytes(b"B" * 2048)
        result = self.import_save('sort_savefiles_by_content_enable = "true"')
        self.assertEqual(Path(result["destination"]), target)
        self.assertEqual(Path(result["backup"]).read_bytes(), b"B" * 2048)
        self.assertEqual(target.read_bytes(), self.source.read_bytes())

    def test_first_import_never_borrows_a_same_named_save(self):
        for settings, target in [
            ('sort_savefiles_by_content_enable = "true"', self.saves / "World B" / "Game.srm"),
            ('sort_savefiles_enable = "true"', self.saves / "bsnes-mercury" / "Game.srm"),
            ('sort_savefiles_enable = "true"\nsort_savefiles_by_content_enable = "true"',
             self.saves / "World B" / "bsnes-mercury" / "Game.srm"),
            ('savefiles_in_content_dir = "true"\nsort_savefiles_enable = "true"', self.rom.with_suffix(".srm")),
            ('sort_savefiles_enable = "false"', self.saves / "Game.srm"),
        ]:
            with self.subTest(settings=settings):
                result = self.import_save(settings)
                self.assertEqual(result["backup"], "")
                self.assertEqual(Path(result["destination"]), target)
                self.assertEqual(target.read_bytes(), self.source.read_bytes())

    def test_forced_profile_uses_retroarch_library_name_and_portable_root(self):
        self.app.config.update(retroarch_force_performance=True, retroarch_core_path="snes9x_libretro.dll")
        (self.root / "retroarch.cfg").write_text(
            'savefile_directory = ":\\saves"\nsort_savefiles_enable = "true"\n', encoding="utf-8")
        old = self.saves / "Snes9x" / "Game.srm"
        old.parent.mkdir()
        old.write_bytes(b"old")
        with unittest.mock.patch.object(tracker, "IS_WINDOWS", True):
            target, _ = self.app._retroarch_save_destination(self.game)
        self.assertEqual(target, self.saves / "bsnes-mercury" / "Game.srm")
        self.assertEqual(old.read_bytes(), b"old")


class RetroAchievementsSectionTests(unittest.TestCase):
    def test_commented_headers_keep_the_standard_core_intact(self):
        prefix = "\ufeff[MiSTer]\r\nbootscreen=1\r\n[RA_*] ; achievements\r\n"
        regular = "[SNES] ; standard core\r\nmain=Other\r\nvideo_mode=1"
        original = prefix + "vsync_adjust=2\r\n" + regular
        result = tracker.mister_retroachievements_ini_text(original)
        self.assertEqual(result, prefix + "main=MiSTer_RA\r\nvsync_adjust=2\r\n" + regular)
        self.assertTrue(tracker._mister_ra_ini_ready(result))
        self.assertEqual(result, tracker.mister_retroachievements_ini_text(result))

    def test_duplicate_keys_and_comment_only_values_do_not_pass(self):
        for source in ("[RA_*]\n;main=MiSTer_RA\n", "[RA_*]\nmain=MiSTer_RA_old\n",
                       "[RA_*]\nmain=MiSTer_RA\n[RA_*]\nmain=Old\n",
                       "[RA_*]\n[SNES] ; normal\nmain=MiSTer_RA\n"):
            with self.subTest(source=source):
                self.assertFalse(tracker._mister_ra_ini_ready(source))
                fixed = tracker.mister_retroachievements_ini_text(source)
                self.assertTrue(tracker._mister_ra_ini_ready(fixed))
                self.assertEqual(fixed, tracker.mister_retroachievements_ini_text(fixed))

    def test_installer_rejects_a_write_that_lands_in_the_wrong_section(self):
        fixture = fixtures.StorageSetupTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path = fixture.drive + "/MiSTer.ini"
        fixture.files[path] = b"[RA_*]\nvsync_adjust=2\n[SNES] ; standard\nvideo_mode=1\n"

        def corrupt_write(_, filename, payload):
            if filename == path:
                payload = fixture.files[path] + b"main=MiSTer_RA\n"
            fixture.files[filename] = payload

        fixture.app._mister_sftp_write.side_effect = corrupt_write
        with self.assertRaisesRegex(RuntimeError, "Could not verify"):
            fixture.app._install_mister_retroachievements_components(fixture.client, Mock())
        self.assertEqual(fixture.client.exec_command.call_count, 1)


if __name__ == "__main__":
    unittest.main()

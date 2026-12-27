"""Exercise mounted-card imports and automatic backup retention on synthetic files."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zipfile

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class MountedSaveImportTests(unittest.TestCase):
    def test_selected_hacks_folder_always_uses_the_card_firmware_directory(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = root / "input.srm"
        source.write_bytes(b"N" * 2048)
        deep = "Roms/Nintendo/SNES/SMW/Hacks"
        for name, relative in [("control", "Hacks"), ("deep", deep), ("retry", deep)]:
            with self.subTest(case=name):
                card = root / name
                folder = card / relative
                folder.mkdir(parents=True)
                (folder / "Game.sfc").write_bytes(b"dummy")
                target = card / "sd2snes/saves/Game.srm"
                target.parent.mkdir(parents=True)
                target.write_bytes(b"P" * 2048)
                misplaced = folder.parent / "sd2snes/saves/Game.srm"
                if name == "retry":
                    misplaced.parent.mkdir(parents=True)
                    misplaced.write_bytes(b"X" * 2048)

                app = object.__new__(tracker.TrackerApp)
                app.config = {}
                app.root = Mock()
                app._translate_ui_text = str
                app._mounted_fxpak_sd_volume_roots = Mock(return_value=[])
                app._ensure_qusb2snes_running = Mock(side_effect=AssertionError("USB not expected"))
                game = dict(title="Game", rom_path=f"/{relative}/Game.sfc")
                with patch.object(tracker.filedialog, "askdirectory", return_value=str(folder)), \
                        patch.object(Path, "is_mount", lambda path: path == card):
                    selected = app._setup_fxpak_sd_folder()
                    self.assertEqual(selected, folder)
                    app.config["rom_builder_sd_folder"] = str(selected)
                    result = app._perform_save_file_import(game, source, "FXPAK Pro")
                self.assertEqual(Path(result["destination"]), target)
                self.assertEqual(target.read_bytes(), source.read_bytes())
                self.assertEqual(Path(result["backup"]).read_bytes(), b"P" * 2048)
                if name == "retry":
                    self.assertEqual(misplaced.read_bytes(), b"X" * 2048)
                elif name == "deep":
                    self.assertFalse(misplaced.parent.exists())


class RecoveryRetentionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = root / "AutomaticBackups"
        files = {key: root / key for key in (
            "CONFIG_FILE", "TIMER_SAVE_FILE", "DEATH_SAVE_FILE", "LEVEL_PROGRESS_SAVE_FILE",
            "SESSION_RECOVERY_FILE", "STATISTICS_RECONCILIATION_LOG_FILE", "NON_SMW_ROM_LIBRARY_FILE",
        )}
        self.enterContext(patch.multiple(
            tracker, AUTOMATIC_BACKUP_DIR=self.directory, append_error_log=Mock(), **files
        ))
        tracker.CONFIG_FILE.write_bytes(b'{"sample":true}')
        self.app = object.__new__(tracker.TrackerApp)
        self.app.stats_db = Mock()
        self.app.stats_db.backup_to.side_effect = lambda path: path.write_bytes(b"statistics")
        self.app.config = {"automatic_backup_retention": 3}

    def successful_backup(self):
        result = self.app._create_recovery_backup("manual")
        self.assertIsNotNone(result)
        with zipfile.ZipFile(result) as archive:
            self.assertEqual(archive.read("SMWStreamTracker.db"), b"statistics")
            self.assertEqual(archive.read("SMWStreamTrackerConfig.json"), tracker.CONFIG_FILE.read_bytes())
            self.assertIn("backup_info.json", archive.namelist())
        return result

    def test_locked_config_leaves_no_partial_archive_and_preserves_good_backups(self):
        before = [self.successful_backup(), self.successful_backup()]
        write = zipfile.ZipFile.write

        def locked_config(archive, path, *args, **kwargs):
            if path == tracker.CONFIG_FILE:
                self.assertIn("SMWStreamTracker.db", archive.namelist())
                self.assertCountEqual(self.directory.glob("*.zip"), before)
                raise PermissionError("configuration locked")
            return write(archive, path, *args, **kwargs)

        with patch.object(zipfile.ZipFile, "write", locked_config):
            self.assertIsNone(self.app._create_recovery_backup("manual"))
        self.assertIn("configuration locked", tracker.append_error_log.call_args.args[1])
        self.assertCountEqual(self.directory.iterdir(), before)
        after = self.successful_backup()
        self.assertCountEqual(self.directory.iterdir(), [*before, after])

    def test_legacy_partial_archives_are_ignored_and_only_old_completed_backups_rotate(self):
        oldest = self.successful_backup()
        os.utime(oldest, (1000000000, 1000000000))
        second = self.successful_backup()
        partial = self.directory / "SMWStreamTracker_manual_partial.zip"
        with zipfile.ZipFile(partial, "w") as archive:
            archive.writestr("SMWStreamTracker.db", b"partial backup")
        broken = self.directory / "SMWStreamTracker_exit_interrupted.zip"
        broken.write_bytes(b"truncated")
        untouched = {path: path.read_bytes() for path in (partial, broken)}
        third = self.successful_backup()
        self.assertCountEqual(self.app._completed_recovery_backups(), [oldest, second, third])
        fourth = self.successful_backup()
        self.assertFalse(oldest.exists())
        self.assertCountEqual(self.app._completed_recovery_backups(), [second, third, fourth])
        for path, data in untouched.items():
            self.assertEqual(path.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()

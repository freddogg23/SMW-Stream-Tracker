"""MiSTer first-save and missing-only transfer checks without a live console."""

from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from tests import test_mister_save_safety as safety
from tests import test_save_file_import as imports


class MisterTransferChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.rom = self.root / "Game.sfc"
        self.rom.write_bytes(safety.rom_with_headers((0x7FC0, 0x20, 2, 3), copier=512))
        self.game = {"title": "Game", "local_rom_path": str(self.rom)}
        self.remote = tracker.MISTER_DEFAULT_ROM_ROOT + "/Game.sfc"
        fixture = imports.SaveFileImportTests()
        fixture.tracker = tracker
        self.app, self.card = fixture.make_mister_import()
        self.card.files.clear()
        self.app._mister_rom_on_card.return_value = ""
        del self.app._normalized_snes_save_payload
        self.client = self.app._open_mister_ssh_client.return_value

    def test_first_local_import_checks_known_header_without_a_remote_copy(self):
        source = self.root / "progress.srm"
        source.write_bytes(b"A" * 2048)
        with self.assertRaisesRegex(ValueError, "2,048.*game cartridge.*8,192"):
            self.app._perform_mister_save_import(self.game, source)
        self.app._mister_sftp_write.assert_not_called()
        self.app._run_mister_game_launch.assert_not_called()
        self.assertEqual(self.card.files, {})
        source.write_bytes(b"B" * 8192)
        result = self.app._perform_mister_save_import(self.game, source)
        self.assertEqual(self.card.files, {"/media/fat/saves/SNES/Game.sav": source.read_bytes()})
        self.assertTrue(result["relaunched"])

    def test_unknown_local_header_does_not_assume_a_2k_save(self):
        self.rom.write_bytes(bytes(32768))
        source = self.root / "progress.srm"
        source.write_bytes(b"A" * 8192)
        result = self.app._perform_mister_save_import(self.game, source)
        self.assertEqual(self.card.files[result["destination"]], source.read_bytes())

    def upload(self):
        return self.app._upload_rom_to_mister_sd(
            self.client, self.card, self.rom, tracker.MISTER_DEFAULT_ROM_ROOT, self.game
        )

    def test_empty_card_rom_is_flagged_without_an_upload(self):
        self.card.listdir_attr.return_value = [
            SimpleNamespace(filename="GAME.SFC", st_mode=stat.S_IFREG, st_size=0)
        ]
        with self.assertRaisesRegex(RuntimeError, "empty"):
            self.upload()
        self.card.stat.assert_not_called()
        self.card.put.assert_not_called()
        self.card.remove.assert_not_called()

    def test_valid_existing_rom_keeps_its_actual_case_and_skips_transfer(self):
        self.card.listdir_attr.return_value = [
            SimpleNamespace(filename="GAME.SFC", st_mode=stat.S_IFREG, st_size=65536)
        ]
        for _ in range(2):
            self.assertEqual(self.upload(), (tracker.MISTER_DEFAULT_ROM_ROOT + "/GAME.SFC", "already_on_mister"))
        self.card.listdir_attr.assert_called_once()
        self.card.stat.assert_not_called()
        self.card.put.assert_not_called()

    def test_names_only_listing_checks_size_once_and_preserves_existing_copy(self):
        self.card.listdir_attr.side_effect = OSError()
        self.card.listdir.return_value = ["Game.sfc"]
        self.card.stat.return_value = SimpleNamespace(st_size=2048, st_mode=stat.S_IFREG)
        for _ in range(2):
            self.assertEqual(self.upload(), (self.remote, "already_on_mister"))
        self.card.stat.assert_called_once_with(self.remote)
        self.card.put.assert_not_called()

    def test_unavailable_listing_checks_size_and_never_treats_timeout_as_missing(self):
        self.card.listdir_attr.side_effect = self.card.listdir.side_effect = OSError()
        self.card.stat.return_value = SimpleNamespace(st_size=0, st_mode=stat.S_IFREG)
        with self.assertRaisesRegex(RuntimeError, "empty"):
            self.upload()
        for failure in (TimeoutError, PermissionError):
            self.card.stat.side_effect = failure("metadata unavailable")
            with self.assertRaisesRegex(failure, "metadata unavailable"):
                self.upload()
        self.card.put.assert_not_called()

    def test_file_added_after_listing_is_not_replaced(self):
        self.card.listdir_attr.return_value = []
        self.app._mister_remote_file_sha256 = Mock(return_value=tracker.file_sha256(self.rom))
        self.card.put.side_effect = lambda src, dst, **kw: self.card.files.update(
            {dst: Path(src).read_bytes(), self.remote: b"other user's copy"}
        )
        self.card.remove.side_effect = lambda path: self.card.files.pop(path, None)
        self.card.stat.side_effect = lambda path: SimpleNamespace(st_size=len(self.card.files[path]))
        self.card.rename.side_effect = FileExistsError(self.remote)
        with self.assertRaises(FileExistsError):
            self.upload()
        self.card.posix_rename.assert_not_called()
        self.app._mister_run_checked.assert_not_called()
        self.assertEqual(self.card.files, {self.remote: b"other user's copy"})


if __name__ == "__main__":
    unittest.main()

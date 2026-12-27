"""Readback, backup and failure tests using temporary files and fake bridges."""
from collections import deque
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tests import test_save_file_import as helpers


OLD = b"A" * 2048
NEW = bytes(range(256)) * 8
SAVE = "/sd2snes/saves/Hack.srm"


class Bridge:
    """SNI-compatible GetFile, PutFile and same-directory Rename messages."""

    def __init__(self):
        self.files = {SAVE: OLD}
        self.pending = deque()
        self.requests = []
        self.fail = ""
        self.closed = False

    def close(self):
        self.closed = True

    shutdown = close

    def recv(self):
        return self.pending.popleft()

    def reply(self, *results):
        self.pending.append(json.dumps({"Results": list(results)}))

    def send(self, text):
        request = json.loads(text)
        op, args = request["Opcode"], request["Operands"]
        self.requests.append((op, args))
        path = args[0]
        if op == "List":
            if self.fail == "list":
                self.pending.append("{}")
                return
            if not self.files:
                self.pending.append('{"Results":null}')
                return
            self.reply(*(item for p in self.files for item in ("1", PurePosixPath(p).name)))
        elif op == "GetFile":
            if self.fail == "invalid_length":
                self.reply("fffffff")
                return
            data = self.files[path]
            self.reply(f"{len(data):x}")
            self.pending.append(data[:500])
            self.pending.append(data[500:] if self.fail != "truncated" else b"")
        elif op == "PutFile":
            self.out = path
            self.files[path] = b""
        elif op == "Rename":
            if self.fail == "rename":
                return
            if self.fail == "disconnected" and args[1] == "Hack.srm":
                raise OSError("Disconnected")
            assert "/" not in args[1]
            new_path = str(PurePosixPath(path).with_name(args[1]))
            assert new_path not in self.files
            self.files[new_path] = self.files.pop(path)
            if self.fail == "postcommit" and new_path == SAVE:
                self.files[new_path] = b"Z" * 2048
        elif op == "Remove":
            assert path != SAVE
            del self.files[path]
        else:
            raise AssertionError(op)

    def send_binary(self, chunk):
        if self.fail == "upload":
            raise OSError("USB disconnected")
        if self.fail == "concurrent":
            self.files[SAVE] = b"C" * 2048
        self.files[self.out] += b"0" * len(chunk) if self.fail == "corrupt" else chunk


class SafeSaveImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = helpers.load_tracker_module()

    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.root = Path(self.directory)
        self.enterContext(patch.object(self.tracker, "APP_DATA_DIR", self.root))
        self.case = helpers.SaveFileImportTests()
        self.case.tracker = self.tracker
        self.app = self.case.make_app()
        self.source = self.root / "headered.srm"
        self.source.write_bytes(bytes(512) + NEW)
        self.card = Bridge()
        self.app._ensure_fxpak_usb_folder = Mock()
        self.app._ensure_qusb2snes_running = Mock()
        self.app._connect_fxpak_for_launch = Mock(return_value=(self.card, "FXPAK Pro"))
        self.app._fxpak_mounted_save_destination = Mock(return_value=None)
        self.game = {"title": "Hack", "rom_path": "/All_Hacks/Hack.sfc"}

    def usb_import(self):
        return self.app._perform_save_file_import(self.game, self.source, "FXPAK Pro")

    def test_verified_backup_then_stage_and_read_back_replacement(self):
        result = self.usb_import()
        self.assertEqual(self.card.files, {SAVE: NEW})
        self.assertEqual(Path(result["backup"]).read_bytes(), OLD)
        self.assertTrue(result["normalized"])
        self.assertTrue(self.card.closed)
        ops = self.card.requests
        self.assertLess(ops.index(("GetFile", [SAVE])),
                        next(i for i, (op, _) in enumerate(ops) if op == "PutFile"))
        self.assertFalse(any(op == "Remove" and args == [SAVE] for op, args in ops))

    def test_first_usb_save_does_not_require_existing_file(self):
        self.card.files.clear()
        self.assertFalse(self.usb_import()["backup"])
        self.assertEqual(self.card.files, {SAVE: NEW})

    def test_invalid_or_missing_source_never_touches_card(self):
        self.source.write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.usb_import()
        self.source.unlink()
        with self.assertRaises(FileNotFoundError):
            self.app._put_fxpak_save_file(self.card, self.source, SAVE)
        self.assertEqual(self.card.requests, [])
        self.app._connect_fxpak_for_launch.assert_not_called()

    def test_usb_read_or_staging_failure_leaves_original_in_place(self):
        for fail in ("list", "invalid_length", "truncated", "upload", "corrupt", "rename"):
            with self.subTest(fail=fail):
                self.card.fail = fail
                self.card.closed = False
                self.card.pending.clear()
                with self.assertRaises(RuntimeError):
                    self.usb_import()
                self.assertTrue(self.card.closed)
                self.assertEqual(self.card.files[SAVE], OLD)

    def test_no_card_write_if_local_backup_cannot_be_verified(self):
        with patch.object(self.app, "_write_verified_save_copy", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.usb_import()
        self.assertEqual(self.card.files, {SAVE: OLD})
        self.assertTrue(self.card.closed)

    def test_usb_concurrent_edit_prevents_replacement(self):
        self.card.fail = "concurrent"
        with self.assertRaisesRegex(RuntimeError, "changed"):
            self.usb_import()
        self.assertEqual(self.card.files[SAVE], b"C" * 2048)

    def test_disconnect_or_failure_after_swap_reports_verified_backup(self):
        for fail in ("disconnected", "postcommit"):
            with self.subTest(fail=fail):
                self.card.files = {SAVE: OLD}
                self.card.fail = fail
                with self.assertRaisesRegex(RuntimeError, "backed up") as caught:
                    self.usb_import()
                backups = list((self.root / "FXPAK SRAM Backups").glob("*.srm"))
                reported = next(b for b in backups if str(b) in str(caught.exception))
                self.assertEqual(reported.read_bytes(), OLD)
                self.assertIn(OLD, self.card.files.values())
                self.assertTrue(self.card.closed)

    def test_usb_size_mismatch_never_changes_card(self):
        self.card.files[SAVE] = b"S" * 8192
        with self.assertRaisesRegex(ValueError, "2,048.*8,192"):
            self.usb_import()
        self.assertEqual(self.card.files, {SAVE: b"S" * 8192})

    def test_mister_rejects_smaller_save_before_staging_or_launch(self):
        app, card = self.case.make_mister_import()
        card.files[card.save] = b"X" * 8192
        with self.assertRaisesRegex(ValueError, "2,048.*8,192"):
            app._perform_mister_save_import({}, self.source)
        self.assertEqual(card.files, {card.save: b"X" * 8192})
        app._mister_sftp_write.assert_not_called()
        app._run_mister_game_launch.assert_not_called()

    def test_mister_first_save_checks_known_rom_size(self):
        app, card = self.case.make_mister_import()
        card.files.clear()
        with patch.object(self.tracker, "mister_live_sram_size", return_value=8192):
            with self.assertRaisesRegex(ValueError, "game cartridge"):
                app._perform_mister_save_import({}, self.source)
        app._mister_sftp_write.assert_not_called()
        self.assertFalse(card.files)

    def test_local_platforms_install_approved_bytes_and_report_header_removal(self):
        for platform in ("RetroArch", "FXPAK Pro"):
            with self.subTest(platform=platform):
                dest = self.root / (platform + ".srm")
                dest.write_bytes(OLD)
                self.app._retroarch_save_destination = Mock(return_value=(dest, "test"))
                self.app._fxpak_mounted_save_destination.return_value = dest
                self.source.write_bytes(bytes(512) + NEW)
                prepared = self.app._normalized_snes_save_payload(self.source)
                self.source.write_bytes(b"X" * len(NEW))
                result = self.app._perform_save_file_import(
                    self.game, self.source, platform, prepared=prepared)
                self.assertTrue(result["normalized"])
                self.assertEqual(dest.read_bytes(), NEW)
                self.assertEqual(Path(result["backup"]).read_bytes(), OLD)
                self.source.write_bytes(b"B" * 8192)
                with self.assertRaisesRegex(ValueError, "8,192.*2,048"):
                    self.app._perform_save_file_import(self.game, self.source, platform)
                self.assertEqual(dest.read_bytes(), NEW)


if __name__ == "__main__":
    unittest.main()

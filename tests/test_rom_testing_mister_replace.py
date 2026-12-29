"""Exercise replacing a ROM on the in-memory MiSTer with a disposable PC library."""

import unittest
from unittest.mock import patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom
from tests import test_rom_testing_mister_rename as mister


class MisterTestRomReplaceTests(unittest.TestCase):
    def setUp(self):
        device = self.device = mister.MisterTestRomRenameTests()
        self.addCleanup(device.doCleanups)
        device.setUp()
        self.source = tracker.APP_DATA_DIR / "Demo revision 2.smc"
        self.revision = b"U" * 65536
        self.source.write_bytes(self.revision)
        self.backups = tracker.APP_DATA_DIR / "ROM Test Backups"
        self.progress = b"P" * 8192
        self.sram = device.save(device.old)
        device.files[self.sram] = self.progress

    def replace(self):
        d = self.device
        d.app._replace_console_test_rom(d.game, "MiSTer", d.target, self.source)

    def assert_local(self, expected):
        d = self.device
        library = rom.TestLibrary(tracker.APP_DATA_DIR)
        (record,) = library.entries()
        for key in ("id", "filename", "title"):
            self.assertEqual(record[key], d.game[key])
        self.assertEqual(library.verified_path(record["id"]).read_bytes(), expected)
        self.assertEqual(self.source.read_bytes(), self.revision)
        self.assertEqual(d.source.read_bytes(), d.data)
        return record

    def backup_contents(self):
        return [p.read_bytes() for p in self.backups.rglob("*") if p.is_file()]

    def assert_refused(self):
        before = self.device.files.copy()
        with self.assertRaises((RuntimeError, OSError, ValueError)):
            self.replace()
        for path, data in before.items():
            self.assertEqual(self.device.files[path], data, path)
        self.assert_local(self.device.data)

    def test_backups_before_swap_and_unchanged_sram_and_states(self):
        d = self.device
        states = {d.save(d.old, suffix): suffix.encode().ljust(8192, b".")
                  for suffix in (".ss", "_1.ss", "_11.ss")}
        d.files.update(states)
        d.files[self.sram + ".bak"] = b"unrelated"
        expected = {**d.files, d.old: self.revision}

        def move(src, dst):
            if str(src) == d.old:
                backups = self.backup_contents()
                for payload in (d.data, self.progress, *states.values()):
                    self.assertIn(payload, backups)
                self.assertNotIn(b"unrelated", backups)
            d.move(src, dst)

        d.sftp.rename.side_effect = move
        self.replace()
        self.assertEqual(d.files, expected)
        self.assert_local(self.revision)
        self.assertIn(d.data, self.backup_contents())
        self.assertNotIn(self.sram, [call.args[1] for call in d.app._mister_sftp_write.call_args_list])

    def test_renamed_build_uses_same_file_for_replay_and_delete(self):
        d = self.device
        d.rename()
        d.library.rename(d.game["id"], "New Name")
        d.game = d.library.find(d.new)
        current = d.save(d.new)
        d.files[current] = b"A" * 8192
        self.replace()
        game = self.assert_local(self.revision)
        self.assertEqual(rom.TestLibrary(tracker.APP_DATA_DIR).find(d.new), game)
        self.assertIn(d.files[current], self.backup_contents())
        self.assertNotIn(d.old, d.files)
        self.assertEqual(d.files[d.new], self.revision)
        replay = d.app._upload_rom_to_mister_sd(
            d.client, d.sftp, d.library.verified_path(game["id"]), d.folder, game)
        self.assertEqual(replay, (d.new, "already_on_mister"))
        d.sftp.put.assert_not_called()
        self.assertTrue(d.app._remove_console_test_rom(game, "MiSTer", d.target))
        self.assertNotIn(d.new, d.files)
        self.assertEqual(d.files[current], b"A" * 8192)
        self.assertEqual(d.files[self.sram], self.progress)

    def test_usb_saves_are_backed_up_when_rom_is_on_sd(self):
        d = self.device
        d.storage.return_value = "/media/usb1"
        usb_save = d.save(d.old, volume="/media/usb1")
        d.files[usb_save] = b"USB save" * 1024
        self.replace()
        self.assertIn(d.files[usb_save], self.backup_contents())
        self.assertEqual(d.files[usb_save], b"USB save" * 1024)
        self.assertEqual(d.files[self.sram], self.progress)

    def test_second_replacement_uses_current_checksum_and_progress(self):
        d = self.device
        self.replace()
        d.game = self.assert_local(self.revision)
        previous = self.revision
        self.revision = b"V" * len(previous)
        self.source.write_bytes(self.revision)
        d.files[self.sram] = b"Z" * 8192
        self.replace()
        self.assert_local(self.revision)
        self.assertEqual(d.files[d.old], self.revision)
        self.assertEqual(d.files[self.sram], b"Z" * 8192)
        backups = self.backup_contents()
        for data in (d.data, previous, self.progress, d.files[self.sram]):
            self.assertIn(data, backups)

    def test_offline_console_does_not_commit_local_update(self):
        d = self.device
        d.app._open_mister_ssh_client.side_effect = TimeoutError("device offline")
        self.assert_refused()
        d.app._mister_sftp_write.assert_not_called()

    def test_active_game_or_pending_mount_blocks_update(self):
        d = self.device
        d.markers.update({"/tmp/CORENAME": (2, "SNES"), "/tmp/FULLPATH": (2, d.old)})
        self.assert_refused()
        d.markers["/tmp/CORENAME"] = (3, "MENU")
        d.files["/tmp/smw_sram_session"] = b"pending"
        self.assert_refused()
        d.app._mister_sftp_write.assert_not_called()

    def test_different_console_or_different_rom_of_same_size_is_protected(self):
        d = self.device
        d.app._mister_host_key_fingerprint.return_value = "other-device"
        self.assert_refused()
        d.app._mister_host_key_fingerprint.return_value = "fixture-key"
        d.files[d.old] = b"!" * len(d.data)
        self.assert_refused()
        d.sftp.rename.assert_not_called()

    def test_unavailable_pc_backup_aborts_swap(self):
        with patch.object(self.device.app, "_write_verified_save_copy", side_effect=OSError("disk full")):
            self.assert_refused()
        self.device.sftp.rename.assert_not_called()

    def test_resume_after_connection_lost_after_rom_moves(self):
        d = self.device
        d.rename()
        d.library.rename(d.game["id"], "New Name")
        d.game = d.library.find(d.new)
        previous = d.new[:-4] + ".t-old"
        d.files[previous] = d.files[d.new]
        d.files[d.new] = self.revision
        before = d.files.copy()
        with self.assertRaisesRegex(RuntimeError, "unfinished"):
            d.app._remove_console_test_rom(d.game, "MiSTer", d.target)
        self.assertEqual(d.files, before)
        self.replace()
        self.assertNotIn(previous, d.files)
        self.assertEqual(d.files[d.new], self.revision)
        self.assertEqual(d.files[d.save(d.new)], self.progress)
        self.assert_local(self.revision)

    def test_save_changed_during_staging_stops_before_rom_moves(self):
        d = self.device
        def late_save(sftp, path, data):
            d.write(sftp, path, data)
            d.files[self.sram] = b"newer progress"
        d.app._mister_sftp_write.side_effect = late_save
        with self.assertRaisesRegex(RuntimeError, "save changed"):
            self.replace()
        self.assertEqual(d.files[self.sram], b"newer progress")
        self.assertEqual(d.files[d.old], d.data)
        d.sftp.rename.assert_not_called()
        self.assert_local(d.data)

    def test_invalid_source_cannot_initiate_a_transfer(self):
        d = self.device
        for filename, data in (("new.bps", b"patch"), ("empty.sfc", b"")):
            self.source = tracker.APP_DATA_DIR / filename
            self.source.write_bytes(data)
            with self.assertRaises(ValueError):
                self.replace()
        d.app._open_mister_ssh_client.assert_not_called()

    def test_corrupt_staged_transfer_keeps_original_playable(self):
        d = self.device
        d.app._mister_sftp_write.side_effect = lambda sftp, path, data: d.write(sftp, path, b"!" * len(data))
        self.assert_refused()
        d.app._mister_sftp_write.assert_called()
        self.assertFalse(any(str(call.args[0]) == d.old for call in d.sftp.rename.call_args_list))

    def test_failed_promotion_restores_old_filename_and_allows_retry(self):
        d = self.device
        failed = []

        def move(src, dst):
            if str(dst) == d.old and d.files[str(src)] == self.revision:
                failed.append(src)
                raise PermissionError("card refused the new ROM")
            d.move(src, dst)

        d.sftp.rename.side_effect = move
        self.assert_refused()
        self.assertTrue(failed)
        self.assertIn(self.progress, self.backup_contents())
        d.sftp.rename.side_effect = d.move
        self.replace()
        self.assert_local(self.revision)
        self.assertEqual(d.files[d.old], self.revision)
        self.assertEqual(d.files[self.sram], self.progress)

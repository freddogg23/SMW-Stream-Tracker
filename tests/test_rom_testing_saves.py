"""Menus, immutable history, and save swaps on two simulated test consoles."""
from pathlib import Path
import unittest
from unittest.mock import patch

import smw_test_saves as saves
from tests import test_rom_testing_fxpak_rename as fx
from tests import test_rom_testing_mister_rename as mi


class _Managed:
    def setUp(self):
        d = self.device = self.fixture()
        self.addCleanup(d.doCleanups)
        d.setUp()
        self.app = d.app
        self.library = d.library
        self.game = d.game
        self.update = d.source.with_name("rev2.sfc")
        self.update.write_bytes(b"v2" * 32768)
        if self.platform == "MiSTer":
            self.files, self.save, self.state = d.files, d.save(d.old), d.save(d.old, "_11.ss")
        else:
            d.card.folders.add("/sd2snes/states")
            self.files, self.save = d.card.files, d.old_save
            self.state = "/sd2snes/states/" + Path(d.old).stem + "03.state"
        self.files[self.save] = b"progress"
        self.files[self.state] = b"save state"

    def run_action(self, operation, point=None):
        message = self.app._manage_test_saves(
            self.game, self.platform, self.device.target, operation, point["id"] if point else None,
        )
        self.game, = self.library.entries()
        self.assertTrue(message)

    def history(self):
        return self.library.snapshots(self.game)

    def replace(self):
        self.game = self.app._replace_console_test_rom(self.game, self.platform, self.device.target, self.update)

    def test_backup_fresh_restore(self):
        before = self.files.copy()
        self.run_action("backup")
        snapshot, = self.history()
        self.assertEqual(snapshot["saves"], 2)
        self.assertEqual(snapshot["platform"], self.platform)
        self.assertEqual(snapshot["sha256"], self.game["sha256"])
        self.assertEqual(before, self.files)
        self.run_action("fresh")
        self.assertEqual(self.files, {k: v for k, v in before.items() if k not in (self.save, self.state)})
        self.assertEqual(self.history()[0]["reason"], "fresh")
        self.files[self.save] = b"new run"
        self.run_action("restore", snapshot)
        self.assertEqual(self.files, before)
        self.run_action("restore", self.history()[0])
        self.assertEqual(self.files[self.save], b"new run")
        self.assertNotIn(self.state, self.files)

    def test_rollback_and_reapply_new_version_and_matching_saves(self):
        before = self.files.copy()
        self.replace()
        self.files[self.save] = b"progress v2"
        self.files[self.state] = b"state v2"
        later = self.files.copy()
        snapshot, = self.history()
        self.assertEqual(snapshot["reason"], "replace")
        with self.assertRaisesRegex(RuntimeError, "Rollback"):
            self.run_action("restore", snapshot)
        self.assertEqual(self.files, later)
        self.run_action("rollback", snapshot)
        self.assertEqual(self.library.verified_path(self.game["id"]).read_bytes(), self.device.data)
        self.assertEqual(before, self.files)
        self.run_action("rollback", self.history()[0])
        self.assertEqual(self.files, later)
        self.assertEqual(self.library.verified_path(self.game["id"]).read_bytes(), self.update.read_bytes())

    def test_snapshot_can_be_restored_to_renamed_slot(self):
        self.run_action("backup")
        snapshot, = self.history()
        self.device.rename()
        self.library.rename(self.game["id"], "New Name")
        self.game, = self.library.entries()
        self.run_action("fresh")
        self.run_action("restore", snapshot)
        new_save = self.save.replace(Path(self.device.old).stem, Path(self.device.new).stem)
        self.assertEqual(self.files[new_save], b"progress")
        self.assertEqual(self.files[self.save], b"progress")

    def test_invalid_or_damaged_data_never_touches_live_files(self):
        self.run_action("backup")
        snapshot, = self.history()
        self.files[self.save] = b"new progress"
        before = self.files.copy()
        directory, doc = saves._manifest(self.library.backup_root, self.game["id"], snapshot["id"])
        (directory / doc["files"][0]["copy"]).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.run_action("restore", snapshot)
        for bad in ("../../foo", "invalid", snapshot["id"] + "/.."):
            with self.assertRaises(ValueError):
                self.run_action("restore", {"id": bad})
        self.assertEqual(self.files, before)

    def test_failed_local_update_reverts_all_remote_files(self):
        self.replace()
        self.files[self.save] = b"newer"
        self.files[self.state] = b"newer state"
        before = self.files.copy()
        with patch.object(type(self.library), "_write_info", side_effect=OSError("storage full")):
            with self.assertRaises(OSError):
                self.run_action("rollback", self.history()[0])
        self.assertEqual(before, self.files)
        self.assertEqual(self.library.verified_path(self.game["id"]).read_bytes(), self.update.read_bytes())

    def test_failed_backup_or_changed_rom_stops_before_mutation(self):
        before = self.files.copy()
        with patch.object(self.app, "_write_verified_save_copy", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.run_action("fresh")
        self.assertEqual(self.files, before)
        self.assertEqual(self.history(), [])
        self.files[self.device.old] = b"other ROM"
        before = self.files.copy()
        with self.assertRaises(RuntimeError):
            self.run_action("fresh")
        self.assertEqual(self.files, before)


class MiSTerSaveTests(_Managed, unittest.TestCase):
    fixture, platform = mi.MisterTestRomRenameTests, "MiSTer"

    def test_no_restore_on_other_storage_volume(self):
        self.run_action("backup")
        self.device.storage.return_value = "/media/usb1"
        before = self.files.copy()
        with self.assertRaisesRegex(RuntimeError, "same console"):
            self.run_action("restore", self.history()[0])
        self.assertEqual(self.files, before)

    def test_no_action_while_loaded(self):
        self.device.markers["/tmp/CORENAME"] = (34, "SNES")
        with self.assertRaisesRegex(RuntimeError, "menu"):
            self.run_action("fresh")
        self.device.sftp.rename.assert_not_called()

    def test_changed_save_during_upload_has_priority(self):
        d = self.device
        self.run_action("backup")
        self.files[self.save] = b"changed"
        def late_save(sftp, path, data):
            d.write(sftp, path, data)
            self.files[self.save] = b"latest"
        d.app._mister_sftp_write.side_effect = late_save
        with self.assertRaises(RuntimeError):
            self.run_action("restore", self.history()[0])
        self.assertEqual(self.files[self.save], b"latest")
        d.sftp.rename.assert_not_called()

    def test_failed_activation_returns_to_previous_progress(self):
        d = self.device
        self.run_action("backup")
        self.files[self.save] = b"changed"
        before = self.files.copy()
        def interrupt(src, dest):
            if str(dest) == self.save and self.files[str(src)] == b"progress":
                raise OSError("simulated card error")
            d.move(src, dest)
        d.sftp.rename.side_effect = interrupt
        with self.assertRaises(OSError):
            self.run_action("restore", self.history()[0])
        self.assertEqual(before, self.files)


class FxpakSaveTests(_Managed, unittest.TestCase):
    fixture, platform = fx.FxpakTestRomRenameTests, "FXPAK Pro"

    def test_wrong_fxpak_device_is_rejected(self):
        self.run_action("backup")
        self.app._connect_fxpak_for_launch.return_value = self.device.card, "Other FXPAK"
        before = self.files.copy()
        with self.assertRaisesRegex(RuntimeError, "same console"):
            self.run_action("restore", self.history()[0])
        self.assertEqual(self.files, before)

    def test_unconfirmed_menu_prevents_changes(self):
        self.device.card.active = "No Info"
        with self.assertRaisesRegex(RuntimeError, "menu"):
            self.run_action("fresh")
        self.assertFalse(any(op in ("PutFile", "Rename", "Remove") for op, _ in self.device.card.requests))

    def test_bad_staging_prevents_swap(self):
        self.run_action("backup")
        self.files[self.save] = b"latest"
        self.device.card.corrupt_upload = True
        with self.assertRaises(RuntimeError):
            self.run_action("restore", self.history()[0])
        self.assertEqual(self.files[self.save], b"latest")
        self.assertFalse(any(op == "Rename" for op, _ in self.device.card.requests))

"""MiSTer test ROM renames against an in-memory SD card and USB save volume."""

from hashlib import sha256
from pathlib import Path, PurePosixPath
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom


class MisterTestRomRenameTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", root))
        self.storage = self.enterContext(patch.object(tracker, "mister_storage_root", return_value="/media/fat"))
        self.library = rom.TestLibrary(root)
        self.source = root / "Demo.SMC"
        self.data = b"T" * 32768
        self.source.write_bytes(self.data)
        self.game = self.library.add(self.source)

        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(selected_platform="MiSTer", active_mister_profile="Nano",
                          mister_host="device.invalid", mister_ssh_port=22, mister_ssh_user="root",
                          mister_rom_root="/media/fat/games/SNES/Tracker",
                          mister_ssh_fingerprint="fixture-key")
        app.worker = None
        app.mister_session_password = ""
        app.platform_var = SimpleNamespace(get=lambda: app.config["selected_platform"])
        self.client = Mock()
        app._open_mister_ssh_client = Mock(return_value=self.client)
        app._verified_mister_peer = Mock()
        app._mister_host_key_fingerprint = Mock(return_value="fixture-key")
        app._mister_remote_file_sha256 = Mock(side_effect=lambda client, path: sha256(self.files[str(path)]).hexdigest())
        self.markers = {"/tmp/CORENAME": (1, "MENU")}
        app._mister_launch_marker = Mock(side_effect=lambda sftp, path: self.markers.get(path, (0, "")))

        self.folder = "/media/fat/games/SNES/Tracker/ROM Tests"
        self.old = self.folder + "/" + self.game["filename"]
        self.filename = f'New Name [T-{self.game["id"][:10]}].smc'
        self.new = self.folder + "/" + self.filename
        self.files = {self.old: self.data}
        self.dirs = {"/tmp", self.folder}
        for volume in ("/media/fat", "/media/usb1"):
            self.dirs.update({volume + "/saves/SNES", volume + "/savestates/SNES"})
        for directory in tuple(self.dirs):
            self.dirs.update(map(str, PurePosixPath(directory).parents))
        self.sftp = self.client.open_sftp.return_value
        self.sftp.normalize.side_effect = lambda path: str(PurePosixPath(path))
        self.sftp.lstat.side_effect = self.lookup
        self.sftp.stat.side_effect = self.lookup
        self.sftp.listdir_attr.side_effect = self.entries
        self.sftp.listdir.side_effect = lambda path: [entry.filename for entry in self.entries(path)]
        self.sftp.rename.side_effect = self.move
        self.sftp.remove.side_effect = lambda path: self.files.pop(str(path))
        app._mister_sftp_read = Mock(side_effect=self.read)
        app._mister_sftp_write = Mock(side_effect=self.write)
        self.target = app._test_rom_target("MiSTer")

    def lookup(self, path):
        path = str(PurePosixPath(path))
        if path in self.dirs:
            mode, size = stat.S_IFDIR, 0
        elif path in self.files:
            mode, size = stat.S_IFREG, len(self.files[path])
        else:
            raise FileNotFoundError(path)
        return SimpleNamespace(filename=PurePosixPath(path).name, st_mode=mode, st_size=size, st_mtime=123)

    def entries(self, path):
        self.lookup(path)
        return [self.lookup(item) for item in sorted(self.dirs.union(self.files))
                if item != "/" and PurePosixPath(item).parent == PurePosixPath(path)]

    def read(self, sftp, path, maximum_bytes):
        self.assertIs(sftp, self.sftp)
        self.lookup(path)
        data = self.files[str(path)]
        self.assertLessEqual(len(data), maximum_bytes)
        return data

    def write(self, sftp, path, data):
        self.assertIs(sftp, self.sftp)
        self.assertNotIn(str(path), self.files)
        self.files[str(path)] = bytes(data)

    def move(self, source, destination):
        source, destination = str(source), str(destination)
        self.lookup(source)
        if destination in self.files:
            raise FileExistsError(destination)
        if source == self.old:
            self.before_rom_move = self.files.copy()
        self.files[destination] = self.files.pop(source)

    def save(self, rom_path, suffix=".sav", volume="/media/fat"):
        folder = "saves" if suffix == ".sav" else "savestates"
        return f"{volume}/{folder}/SNES/{PurePosixPath(rom_path).stem}{suffix}"

    def rename(self):
        return self.app._rename_console_test_rom(self.game, "MiSTer", self.target, "New Name")

    def test_sram_and_native_and_virtual_states_are_ready_before_rom_moves(self):
        copies = {}
        for suffix in (".sav", ".ss", "_1.ss", "_11.ss"):
            payload = suffix.encode().ljust(8192, b".")
            self.files[self.save(self.old, suffix)] = payload
            copies[self.save(self.new, suffix)] = payload
        self.files[self.save(self.old) + ".bak"] = b"unrelated"
        original = self.files.copy()
        self.assertEqual(self.rename(), self.filename)
        for path, payload in copies.items():
            self.assertEqual(self.before_rom_move[path], payload)
        del original[self.old]
        self.assertEqual(self.files, {**original, **copies, self.new: self.data})
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(self.library.verified_path(self.game["id"]).read_bytes(), self.data)

    def test_uses_active_usb_save_storage_even_when_rom_is_on_sd(self):
        self.storage.return_value = "/media/usb1"
        self.files[self.save(self.old)] = b"S" * 8192
        usb = self.save(self.old, volume="/media/usb1")
        self.files[usb] = b"U" * 8192
        self.assertEqual(self.rename(), self.filename)
        self.assertEqual(self.files[self.save(self.new, volume="/media/usb1")], b"U" * 8192)
        self.assertEqual(self.files[usb], b"U" * 8192)
        self.assertEqual(self.files[self.save(self.old)], b"S" * 8192)
        self.assertNotIn(self.save(self.new), self.files)

    def test_delete_after_rename_leaves_both_saves(self):
        self.files[self.save(self.old)] = b"A" * 8192
        self.assertEqual(self.rename(), self.filename)
        self.library.rename(self.game["id"], "New Name")
        game = self.library.entries()[0]
        self.files[self.save(self.new)] = b"B" * 8192
        self.assertIs(self.app._remove_console_test_rom(game, "MiSTer", self.target), True)
        self.assertEqual(self.files, {self.save(self.old): b"A" * 8192, self.save(self.new): b"B" * 8192})

    def test_second_rename_carries_forward_the_latest_progress(self):
        self.files[self.save(self.old)] = b"A" * 8192
        self.assertEqual(self.rename(), self.filename)
        self.library.rename(self.game["id"], "New Name")
        game = self.library.entries()[0]
        self.files[self.save(self.new)] = b"B" * 8192
        final = self.app._rename_console_test_rom(game, "MiSTer", self.target, "Final")
        self.assertEqual(final, f'Final [T-{game["id"][:10]}].smc')
        self.assertNotIn(self.new, self.files)
        self.assertEqual(self.files[self.save(final)], b"B" * 8192)
        self.assertEqual(self.files[self.save(self.new)], b"B" * 8192)
        self.assertEqual(self.files[self.save(self.old)], b"A" * 8192)

    def test_first_rename_without_save_does_not_create_empty_save(self):
        self.assertEqual(self.rename(), self.filename)
        self.assertEqual(self.files, {self.new: self.data})

    def test_play_reuses_renamed_rom_and_recognizes_it_after_reopening(self):
        self.assertEqual(self.rename(), self.filename)
        self.library.rename(self.game["id"], "New Name")
        game = rom.TestLibrary(tracker.APP_DATA_DIR).find(self.new)
        self.assertEqual(game["title"], "New Name")
        result = self.app._upload_rom_to_mister_sd(
            self.client, self.sftp, self.library.verified_path(game["id"]), self.folder, game)
        self.assertEqual(result, (self.new, "already_on_mister"))
        self.sftp.put.assert_not_called()

    def test_backup_verified_before_writing_and_only_active_core_save_names_copied(self):
        old = self.save(self.old).replace("/SNES/", "/RA_SNES/")
        new = self.save(self.new).replace("/SNES/", "/RA_SNES/")
        self.dirs.add(str(PurePosixPath(old).parent))
        self.files[old] = b"progress"
        backup = tracker.APP_DATA_DIR / "ROM Test Backups"
        with patch.object(self.app, "_write_verified_save_copy", side_effect=OSError("disk full")):
            self.assert_refused()
        self.app._mister_sftp_write.assert_not_called()
        self.assertEqual(self.rename(), self.filename)
        self.assertEqual(self.files[new], self.files[old])
        self.assertEqual([p.read_bytes() for p in backup.rglob("*.sav")], [b"progress"])

    def test_unexpected_destination_save_without_source_prevents_move(self):
        self.files[self.save(self.new)] = b"unrelated progress"
        self.assert_refused()

    def test_late_save_during_transfer_keeps_latest_progress_with_old_rom(self):
        self.files[self.save(self.old)] = b"initial"
        def save_during_copy(src, dest):
            self.move(src, dest)
            if dest == self.save(self.new):
                self.files[self.save(self.old)] = b"latest"
        self.sftp.rename.side_effect = save_during_copy
        with self.assertRaisesRegex(RuntimeError, "original save changed"):
            self.rename()
        self.assertEqual(self.files[self.save(self.old)], b"latest")
        self.assertEqual(self.files[self.old], self.data)
        self.assertNotIn(self.new, self.files)

    def test_retry_when_final_confirmation_was_lost(self):
        self.files[self.save(self.old)] = b"progress"
        def disconnect(old, new):
            self.move(old, new)
            if old == self.old:
                raise TimeoutError("lost after move")
        self.sftp.rename.side_effect = disconnect
        with self.assertRaises(TimeoutError):
            self.rename()
        self.assertEqual(self.rename(), self.filename)
        self.assertEqual(self.files[self.save(self.new)], b"progress")

    def assert_refused(self):
        original = self.files.copy()
        with self.assertRaises((RuntimeError, OSError, ValueError)):
            self.rename()
        self.assertEqual(self.files, original)

    def test_occupied_rom_is_never_overwritten(self):
        self.files[self.new] = b"X" * len(self.data)
        self.assert_refused()

    def test_different_destination_save_or_state_is_never_overwritten(self):
        for suffix in (".sav", "_11.ss"):
            with self.subTest(suffix=suffix):
                self.files = {self.old: self.data, self.save(self.old, suffix): b"A" * 8192,
                              self.save(self.new, suffix): b"B" * 8192}
                self.assert_refused()

    def test_loaded_game_is_not_renamed(self):
        self.markers.update({"/tmp/CORENAME": (2, "SNES"), "/tmp/FULLPATH": (3, self.old),
                             "/tmp/GAMEID": (4, "CRC32: 1234ABCD")})
        self.files[self.save(self.old)] = b"A" * 8192
        self.assert_refused()

    def test_rejects_changed_target_and_changed_console(self):
        self.app.config["active_mister_profile"] = "Other"
        self.assert_refused()
        self.app.config["active_mister_profile"] = "Nano"
        self.app._mister_host_key_fingerprint.return_value = "other-console"
        self.assert_refused()

    def test_different_build_of_same_size_is_not_renamed(self):
        self.files[self.old] = b"X" * len(self.data)
        self.assert_refused()

    def test_corrupt_staged_copy_does_not_replace_original_or_move_rom(self):
        self.files[self.save(self.old)] = b"A" * 8192
        self.app._mister_sftp_write.side_effect = lambda sftp, path, data: self.write(sftp, path, b"!" * len(data))
        self.assert_refused()
        self.app._mister_sftp_write.assert_called()

    def test_rom_move_failure_keeps_original_save_and_allows_retry(self):
        def deny_rom_move(source, destination):
            if str(source) == self.old:
                raise PermissionError("ROM is read only")
            self.move(source, destination)

        self.files[self.save(self.old)] = b"A" * 8192
        self.sftp.rename.side_effect = deny_rom_move
        with self.assertRaises((RuntimeError, PermissionError)):
            self.rename()
        self.assertEqual(self.files[self.save(self.old)], b"A" * 8192)
        self.assertEqual(self.files[self.old], self.data)
        self.assertNotIn(self.new, self.files)
        self.sftp.rename.side_effect = self.move
        self.assertEqual(self.rename(), self.filename)
        self.assertEqual(self.files[self.save(self.new)], b"A" * 8192)

"""MiSTer test-copy removal against an in-memory SD card and a disposable library."""

from pathlib import Path, PurePosixPath
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom


class MisterTestRomDeletionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", root))
        self.library = rom.TestLibrary(root)
        self.source = root / "Demo.SMC"
        self.data = b"T" * 32768
        self.source.write_bytes(self.data)
        imported = self.library.add(self.source)
        self.library.rename(imported["id"], "Renamed build")
        self.game = self.library.entries()[0]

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
        app._mister_remote_file_sha256 = Mock(return_value=self.game["id"])
        self.markers = {"/tmp/CORENAME": (1, "MENU")}
        app._mister_launch_marker = Mock(side_effect=lambda sftp, path: self.markers.get(path, (0, "")))

        self.folder = "/media/fat/games/SNES/Tracker/ROM Tests"
        self.remote = self.folder + "/" + imported["filename"]
        self.files = {self.remote: SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(self.data))}
        for parent in PurePosixPath(self.remote).parents:
            self.files[str(parent)] = SimpleNamespace(st_mode=stat.S_IFDIR, st_size=0)
        self.sftp = self.client.open_sftp.return_value
        self.sftp.normalize.side_effect = lambda path: path
        self.sftp.lstat.side_effect = self.lookup
        self.sftp.stat.side_effect = self.lookup
        self.sftp.listdir.side_effect = lambda path: [
            PurePosixPath(p).name for p in self.files if str(PurePosixPath(p).parent) == path
        ]
        self.sftp.remove.side_effect = self.files.pop
        self.target = app._test_rom_target("MiSTer")

    def lookup(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def remove(self):
        return self.app._remove_console_test_rom(self.game, "MiSTer", self.target)

    def test_removes_only_verified_copy_under_configured_test_folder(self):
        saved = "/media/fat/saves/SNES/" + PurePosixPath(self.remote).stem + ".sav"
        same_name = "/media/fat/games/SNES/" + self.game["filename"]
        for path in (saved, same_name, self.folder + "/Renamed build.smc"):
            self.files[path] = SimpleNamespace(st_mode=stat.S_IFREG, st_size=len(self.data))
        expected = set(self.files) - {self.remote}
        self.assertIs(self.remove(), True)
        self.assertEqual(set(self.files), expected)
        self.app._verified_mister_peer.assert_called_once_with(self.client)
        self.app._mister_remote_file_sha256.assert_called_once_with(self.client, self.remote)
        self.sftp.remove.assert_called_once_with(self.remote)
        self.sftp.close.assert_called_once()
        self.client.close.assert_called_once()
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(self.library.entries(), [self.game])

    def test_absent_copy_is_safe_to_retry(self):
        del self.files[self.remote]
        self.assertIs(self.remove(), False)
        self.sftp.remove.assert_not_called()
        self.app._mister_remote_file_sha256.assert_not_called()

    def test_rejects_currently_playing_copy(self):
        self.markers.update({"/tmp/CORENAME": (2, "SNES"), "/tmp/FULLPATH": (3, self.remote),
                             "/tmp/GAMEID": (4, "CRC32: 1234ABCD")})
        with self.assertRaises(RuntimeError):
            self.remove()
        self.sftp.remove.assert_not_called()

    def test_rejects_symlink_in_place_of_rom(self):
        self.files[self.remote].st_mode = stat.S_IFLNK
        with self.assertRaises(RuntimeError):
            self.remove()
        self.sftp.remove.assert_not_called()

    def test_rejects_different_build_with_identical_size(self):
        self.app._mister_remote_file_sha256.return_value = "0" * 64
        with self.assertRaises(RuntimeError):
            self.remove()
        self.sftp.remove.assert_not_called()

    def test_refuses_changed_console_key(self):
        self.app._mister_host_key_fingerprint.return_value = "other-console"
        with self.assertRaises(RuntimeError):
            self.remove()
        self.sftp.remove.assert_not_called()

    def test_refuses_profile_switch_during_hash_check(self):
        def switch_profile(client, path):
            self.app.config["active_mister_profile"] = "Multisystem"
            return self.game["id"]

        self.app._mister_remote_file_sha256.side_effect = switch_profile
        with self.assertRaises(RuntimeError):
            self.remove()
        self.sftp.remove.assert_not_called()

    def test_file_still_present_after_remove_is_not_success(self):
        self.sftp.remove.side_effect = None
        with self.assertRaises(RuntimeError):
            self.remove()
        self.sftp.remove.assert_called_once_with(self.remote)
        self.assertEqual(self.library.entries(), [self.game])

    def test_access_denied_is_not_an_absent_copy(self):
        self.sftp.lstat.side_effect = PermissionError("SD card access denied")
        with self.assertRaises((PermissionError, RuntimeError)):
            self.remove()
        self.sftp.remove.assert_not_called()

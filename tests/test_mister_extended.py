"""Exercise active USB setup, larger saves, and delayed results without hardware."""
import io
import queue
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as t
from tests import test_mister_save_safety as safety


class ExtendedSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.fixture = safety.MisterSaveSafetyTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.app = self.fixture.app
        self.worker = object.__new__(t.TrackerWorker)
        self.worker.config = dict(selected_platform="MiSTer", active_mister_profile="Nano",
                                  mister_host="test.invalid", mister_ssh_fingerprint="mock-key")
        self.worker.event_queue = queue.Queue()
        self.worker.log = Mock()
        self.worker.previous_rom_path = safety.ROM
        self.app.config = self.worker.config.copy()

    def test_blank_first_block_gets_full_verification_for_extended_ram(self):
        for fill in (0, 255):
            with self.subTest(fill=fill):
                blank = bytes([fill]) * 2048
                image = blank + b"L" * 6144
                self.worker.read_memory = Mock(return_value=blank)
                self.worker.send_mister_sram_save_event("test", Mock())
                event = self.worker.event_queue.get_nowait()
                self.assertEqual(event["type"], "mister_sram_save")
                self.assertEqual(event["sram_payload"], blank)
                self.app.worker.confirm_mister_sram_snapshot.return_value = image
                self.app._mister_sftp_read = Mock(side_effect=[b"O" * len(image), image])
                self.assertTrue(self.app._flush_mister_sram_in_background(
                    dict(self.fixture.target, sram_payload=event["sram_payload"])))
                saved = self.app._record_mister_sram_save_success.call_args.args[0]
                self.assertEqual(saved["verification"], "core write and SRAM match")
                self.assertEqual(saved["live_verified_bytes"], 8192)

    def test_wholly_blank_sram_never_reaches_core_write(self):
        for length in (2048, 8192):
            with self.subTest(length=length):
                self.fixture.set_rom(safety.rom_with_headers((0x7FC0, 0x20, 2, 1 if length == 2048 else 3)))
                self.app.worker.confirm_mister_sram_snapshot.return_value = b"\x00\xff" * (length // 2)
                self.assertFalse(self.app._flush_mister_sram_in_background(self.fixture.target))
                self.app._request_mister_core_sram_flush.assert_not_called()
                self.app._mister_sftp_write.assert_not_called()
                self.assertIn("blank", self.app._record_mister_sram_save_failure.call_args.args[0])

    def test_no_write_requires_a_matching_prefix_and_unchanged_padding(self):
        live = self.fixture.live
        disk = live + bytes(8192)
        self.app._request_mister_core_sram_flush.return_value = "no-write"
        self.app._mister_sftp_read = Mock(return_value=disk)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.fixture.target))
        saved = self.app._record_mister_sram_already_saved.call_args.kwargs["target"]
        self.assertEqual(saved["verification"], "partial SRAM match (8192 of 16384 bytes)")
        self.assertIn("8,192 of 16,384", self.app._mister_verification_note(saved))
        changed = disk[:-1] + b"X"
        wrong = b"X" + disk[1:]
        for samples in [[disk, disk, changed], [disk, changed, changed], [wrong, wrong, wrong]]:
            self.app._mister_sftp_read.side_effect = samples
            self.assertFalse(self.app._flush_mister_sram_in_background(self.fixture.target))
        self.app._record_mister_sram_already_saved.assert_called_once()
        self.app._record_mister_sram_save_success.assert_not_called()

    def test_capture_warning_belongs_only_to_originating_worker_console_and_game(self):
        self.app.worker = self.worker
        self.worker.read_memory = Mock(side_effect=OSError("test error"))
        self.worker.send_mister_sram_save_event("test", Mock())
        failed = self.worker.event_queue.get_nowait()
        self.assertEqual(failed["type"], "mister_sram_save_failed")
        self.app._report_mister_sram_capture_failure(failed)
        self.app._record_mister_sram_save_failure.assert_called_once()
        self.app._record_mister_sram_save_failure.reset_mock()
        self.app._report_mister_sram_capture_failure(dict(failed, source_worker=0))
        with patch.dict(self.app.config, active_mister_profile="Other"):
            self.app._report_mister_sram_capture_failure(failed)
        with patch.dict(self.app.config, selected_platform="RetroArch"):
            self.app._report_mister_sram_capture_failure(failed)
        self.worker.previous_rom_path = "/media/fat/games/SNES/Other.sfc"
        self.app._report_mister_sram_capture_failure(failed)
        self.app._record_mister_sram_save_failure.assert_not_called()


class StorageSetupTests(unittest.TestCase):
    def setUp(self):
        self.app = object.__new__(t.TrackerApp)
        self.app.config = {}
        self.app._mister_sftp_makedirs = Mock()
        self.app._set_optional_install_status = Mock()
        self.app._verified_mister_peer = Mock()
        self.app._mister_run_checked = Mock()
        self.client = Mock()
        self.app._open_mister_ssh_client = Mock(return_value=self.client)
        self.card = self.client.open_sftp.return_value
        self.drive = "/media/usb1"
        self.files = {
            "/media/fat/config/device.bin": (1).to_bytes(4, "little"),
            "/proc/mounts": b"/dev/sda /media/usb1 exfat rw 0 0\n",
            "/media/fat/Scripts/downloader.sh": b"script",
            "/media/fat/MiSTer.ini": b"unrelated",
            "/media/usb1/MiSTer.ini": b"[MiSTer]\nfoo=bar\n",
            "/media/usb1/MiSTer_RA": b"client",
        }

        def read(path):
            if path not in self.files:
                raise FileNotFoundError(path)
            return self.files[path]

        self.card.open.side_effect = lambda path, mode: io.BytesIO(read(path))
        self.card.stat.side_effect = lambda path: SimpleNamespace(st_size=len(read(path)))
        self.card.listdir_attr.return_value = [
            SimpleNamespace(filename="SNES.rbf", st_size=5500, st_mode=stat.S_IFREG)
        ]
        self.app._mister_sftp_write = Mock(side_effect=lambda _, path, data: self.files.update({path: data}))
        stream = Mock()
        stream.channel.recv_exit_status.return_value = 0
        stream.read.side_effect = [b"ok", b"RA_CLIENT_READY"]
        self.client.exec_command.return_value = (None, stream, io.BytesIO())
        self.enterContext(patch.object(t, "urlopen", side_effect=AssertionError("unexpected download")))

    def test_tracking_installed_on_active_drive_only_and_reused_on_next_launch(self):
        for root in (self.drive, "/media/fat"):
            if root == "/media/fat":
                del self.files["/media/fat/config/device.bin"]
            self.app._mister_sftp_write.reset_mock()
            self.app._configure_mister_snes_live_tracking(self.card)
            self.app._configure_mister_snes_live_tracking(self.card)
            self.assertEqual(self.app._mister_sftp_write.call_count, 2)
            for core in ("SNES", "RA_SNES"):
                self.assertEqual(self.files[f"{root}/config/uartmode.{core}"], b"\x06\0\0\0")
        with self.assertRaisesRegex(RuntimeError, "storage changed"):
            self.app._configure_mister_snes_live_tracking(self.card, expected_root=self.drive)

    def test_ra_setup_writes_and_verifies_active_usb_without_copying_credentials(self):
        self.assertTrue(self.app._configure_mister_retroachievements(
            username="user", password="pretend", hardcore=False, ssh_password="", status_variable=Mock()))
        self.assertIn(b"base_path = /media/usb1", self.files["/tmp/smw_stream_tracker_ra_downloader.ini"])
        self.assertIn(b"base_system_path = /media/usb1", self.files["/tmp/smw_stream_tracker_ra_downloader.ini"])
        self.assertIn(b"main=MiSTer_RA", self.files[self.drive + "/MiSTer.ini"])
        self.assertEqual(self.files["/media/fat/MiSTer.ini"], b"unrelated")
        self.assertEqual(self.files[self.drive + "/MiSTer.ini.smw_tracker_retroachievements.bak"],
                         b"[MiSTer]\nfoo=bar\n")
        self.assertIn("/media/fat/retroachievements.cfg", self.files)
        self.assertNotIn(self.drive + "/retroachievements.cfg", self.files)
        self.card.listdir_attr.assert_called_once_with(self.drive + "/_RA_Cores/Cores")
        command = self.client.exec_command.call_args.args[0]
        for name in ("MiSTer_RA", "_RA_Cores/Cores", "MiSTer.ini"):
            self.assertIn(self.drive + "/" + name, command)

    def test_incomplete_ra_install_does_not_enable_missing_core(self):
        self.card.listdir_attr.return_value = []
        with self.assertRaisesRegex(RuntimeError, "SNES core is missing"):
            self.app._install_mister_retroachievements_components(self.client, Mock())
        self.assertEqual(self.files[self.drive + "/MiSTer.ini"], b"[MiSTer]\nfoo=bar\n")


if __name__ == "__main__":
    unittest.main()

"""Exercise autosave verification and stalled transports without a live console."""

from concurrent.futures import Future
import io
from pathlib import Path
import queue
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


ROM = "/media/fat/games/SNES/Test.sfc"
SAVE = "/media/fat/saves/SNES/Test.sav"
MOUNT = "a" * 32


def rom_with_headers(*headers, copier=0):
    result = bytearray(0x8000 * (1 + max(h[0] for h in headers) // 0x8000) + copier)
    for offset, mapper, board, exponent in headers:
        base = offset + copier
        result[base + 0x15:base + 0x19] = bytes([mapper, board, 10, exponent])
        result[base + 0x1C:base + 0x20] = b"\x34\x12\xcb\xed"
        result[base + 0x3D] = 0x80
    return bytes(result)


class MisterSaveSafetyTests(unittest.TestCase):
    def setUp(self):
        app = self.app = object.__new__(tracker.TrackerApp)
        app.config = {}
        app.root = SimpleNamespace(after=lambda delay, callback: callback())
        app.mister_session_password = ""
        self.client = mock.Mock()
        self.card = self.client.open_sftp.return_value
        app._open_mister_ssh_client = mock.Mock(return_value=self.client)
        app._verified_mister_peer = mock.Mock()
        app._mister_host_key_fingerprint = mock.Mock(return_value="card-key")
        app._read_mister_sram_session = mock.Mock(return_value=(MOUNT, SAVE))
        app._record_mister_sram_save_failure = mock.Mock()
        app._record_mister_sram_save_success = mock.Mock()
        app._record_mister_sram_already_saved = mock.Mock()
        app._mister_run_checked = mock.Mock()
        app._request_mister_core_sram_flush = mock.Mock(return_value="saved")
        app._write_local_mister_sram_snapshot = mock.Mock()
        app._mister_sftp_write = mock.Mock()
        app.worker = mock.Mock()
        self.live = b"L" * 8192
        app.worker.confirm_mister_sram_snapshot.return_value = self.live
        self.target = dict(host="example.invalid", profile="Example", rom_path=ROM,
                           sram_payload=self.live[:2048])
        self.set_rom(rom_with_headers((0x7FC0, 0x20, 0x02, 3)))
        self.enterContext(mock.patch.object(tracker, "append_error_log"))
        self.enterContext(mock.patch.object(tracker, "APP_DATA_DIR", mock.MagicMock()))

    def set_rom(self, rom):
        self.card.stat.return_value = SimpleNamespace(st_size=len(rom))
        self.card.open.side_effect = lambda path, mode: io.BytesIO(rom)

    def test_supported_sram_sizes_and_copier_headers(self):
        for offset, mapper, board, exponent in [
            (0x7FC0, 0x20, 2, 3), (0x7FC0, 0x23, 0x35, 8),
            (0xFFC0, 0x31, 2, 5), (0x40FFC0, 0x35, 2, 6),
        ]:
            for copier in (0, 512):
                with self.subTest(offset=offset, copier=copier):
                    self.set_rom(rom_with_headers((offset, mapper, board, exponent), copier=copier))
                    self.assertEqual(tracker.mister_live_sram_size(self.card, ROM), 1024 << exponent)

    def test_unknown_or_ambiguous_headers_never_expand_probe(self):
        for rom in [
            bytes(0x8000), rom_with_headers((0x7FC0, 0x20, 2, 9)),
            rom_with_headers((0x7FC0, 0x20, 0x13, 5)),
            rom_with_headers((0x7FC0, 0x20, 2, 3), (0xFFC0, 0x21, 2, 4)),
        ]:
            self.set_rom(rom)
            self.assertEqual(tracker.mister_live_sram_size(self.card, ROM), 2048)
        self.card.stat.side_effect = FileNotFoundError()
        self.assertEqual(tracker.mister_live_sram_size(self.card, ROM), 2048)

    def test_live_commands_use_bounded_2kib_reads_for_bigger_save(self):
        worker = object.__new__(tracker.TrackerWorker)
        worker.config = {"selected_platform": "MiSTer", "mister_host": "test"}
        worker.send_request = mock.Mock()
        worker.find_rom_path_in_info = mock.Mock(return_value=ROM)
        worker.read_memory = mock.Mock(return_value=b"L" * 2048)
        worker.command_queue = queue.Queue()
        result = Future()
        worker.command_queue.put(("test", ROM, result, 8192))
        ws = mock.Mock()
        ws.recv.return_value = '{"Results":[]}'
        worker.process_commands(ws)
        self.assertEqual(result.result(timeout=0.1), self.live)
        self.assertEqual(worker.read_memory.call_args_list, [
            mock.call(ws, addr, 2048) for addr in ("E00000", "E00800", "E01000", "E01800")
        ])
        for size in (0, 1000, 2049, 524288):
            with self.assertRaises(ValueError):
                worker._read_mister_sram_snapshot(ws, size)
        self.assertEqual(worker.read_memory.call_count, 4)

    def test_extended_bytes_are_compared_and_short_current_image_is_not_skipped(self):
        self.app._mister_sftp_read = mock.Mock(side_effect=[self.live[:2048], self.live])
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app.worker.confirm_mister_sram_snapshot.assert_called_once_with(
            self.target["host"], ROM, 8192
        )
        self.app._request_mister_core_sram_flush.assert_called_once()
        completed = self.app._record_mister_sram_save_success.call_args.args[0]
        self.assertEqual(completed["verified_bytes"], 8192)
        self.assertEqual(completed["live_verified_bytes"], 8192)
        self.assertEqual(completed["verification"], "core write and SRAM match")
        self.card.get_channel.return_value.settimeout.assert_called_once_with(8)

    def test_last_byte_mismatch_rejected_even_with_good_first_2kib(self):
        old = b"O" * 8192
        self.app._mister_sftp_read = mock.Mock(side_effect=[old, self.live[:-1] + b"x"])
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.app._record_mister_sram_save_success.assert_not_called()
        self.app._record_mister_sram_save_failure.assert_called_once()
        self.app._write_local_mister_sram_snapshot.assert_called_once()
        self.assertEqual(self.app._write_local_mister_sram_snapshot.call_args.args[2], old)

    def test_padded_save_requires_stable_readback_and_reports_partial_coverage(self):
        padded = self.live + b"P" * 8192
        self.app._mister_sftp_read = mock.Mock(side_effect=[b"O" * 8192, padded, padded])
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        completed = self.app._record_mister_sram_save_success.call_args.args[0]
        self.assertEqual(completed["live_verified_bytes"], 8192)
        self.assertEqual(completed["verified_bytes"], len(padded))
        self.assertEqual(completed["verification"], "partial SRAM match (8192 of 16384 bytes)")
        self.assertEqual(self.app._write_local_mister_sram_snapshot.call_args.args[2], padded)
        self.app._mister_sftp_read.side_effect = [b"O" * 8192, padded, padded[:-1] + b"!"]
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.app._record_mister_sram_save_success.assert_called_once()

    def test_unchanged_save_reports_its_own_metadata(self):
        self.app._mister_sftp_read = mock.Mock(return_value=self.live)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_not_called()
        target = self.app._record_mister_sram_already_saved.call_args.kwargs["target"]
        self.assertEqual((target["profile"], target["rom_path"], target["live_verified_bytes"]),
                         ("Example", ROM, 8192))

    def use_real_local_backups(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(tracker, "APP_DATA_DIR", root))
        del self.app._write_local_mister_sram_snapshot
        files = {}
        self.app._mister_sftp_write.side_effect = lambda _, path, data: files.update({path: data})
        self.card.posix_rename.side_effect = lambda src, dst: files.update({dst: files.pop(src)})
        self.card.remove.side_effect = files.pop
        return root, files

    def test_unchanged_padded_checks_preserve_distinct_backups_for_both_replies(self):
        root, files = self.use_real_local_backups()
        old = b"O" * 8192 + bytes(8192)
        disk = self.live + bytes(8192)
        self.app._mister_sftp_read = mock.Mock(side_effect=[old, disk, disk])
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app._mister_sftp_read = mock.Mock(return_value=disk)
        for reply, checks in [("saved", 25), ("no-write", 52)]:
            with self.subTest(reply=reply):
                self.app._request_mister_core_sram_flush.return_value = reply
                for _ in range(checks):
                    self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
                self.assertEqual(files, {SAVE + ".smwtracker-previous": old})
                self.assertCountEqual([p.read_bytes() for p in root.rglob("*.sav")], [old, disk])
        self.assertEqual(self.app._request_mister_core_sram_flush.call_count, 78)
        self.assertEqual(self.app._mister_sftp_read.call_count, 77 * 3)

    def test_changed_padding_rotates_previous_only_after_stable_verification(self):
        root, files = self.use_real_local_backups()
        previous = SAVE + ".smwtracker-previous"
        files[previous] = b"earlier"
        disk = self.live + bytes(8192)
        changed = disk[:-1] + b"X"
        self.app._mister_sftp_read = mock.Mock(side_effect=[disk, changed, disk])
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.assertEqual(files[previous], b"earlier")
        self.assertIn(disk, files.values())
        self.app._mister_sftp_read.side_effect = [disk, changed, changed]
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.assertEqual(files, {previous: disk})
        self.assertCountEqual([p.read_bytes() for p in root.rglob("*.sav")], [disk, changed])

    def test_failed_flushes_and_no_write_checks_cannot_overrun_retention(self):
        root, _ = self.use_real_local_backups()
        self.app._request_mister_core_sram_flush.return_value = "rejected"
        for i in range(51):
            disk = self.live + bytes([i]) * 8192
            self.app._mister_sftp_read = mock.Mock(return_value=disk)
            self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.assertEqual(len(list(root.rglob("*.sav"))), 48)
        self.app._request_mister_core_sram_flush.return_value = "no-write"
        new = self.live + b"N" * 8192
        self.app._mister_sftp_read = mock.Mock(return_value=new)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        snapshots = [p.read_bytes() for p in root.rglob("*.sav")]
        self.assertEqual(len(snapshots), 48)
        self.assertIn(new, snapshots)

    def test_distinct_saves_with_one_timestamp_keep_the_latest_48(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write = tracker.TrackerApp._write_local_mister_sram_snapshot
        name = "20261227-090000-000000-verified.sav"
        versions = [bytes([n]) * 8192 for n in range(53)]
        for data in versions:
            write(root, name, data)
        self.assertCountEqual([p.read_bytes() for p in root.glob("*-verified.sav")],
                              versions[-48:])
        self.assertFalse(list(root.glob("*.tmp")))

    def test_trimming_existing_duplicate_backups_keeps_the_last_distinct_copy(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = root / "000-before.sav"
        old.write_bytes(b"O" * 16384)
        disk = self.live + bytes(8192)
        for index in range(1, 54):
            (root / f"{index:03d}-before.sav").write_bytes(disk)
        tracker.TrackerApp._write_local_mister_sram_snapshot(root, "054-before.sav", disk)
        self.assertEqual(len(list(root.glob("*.sav"))), 48)
        self.assertEqual(old.read_bytes(), b"O" * 16384)
        self.assertFalse((root / "054-before.sav").exists())

    def test_stalled_pipe_cannot_wait_forever_for_command_status(self):
        output = mock.Mock()
        output.channel.exit_status_ready.return_value = False
        self.client.exec_command.return_value = (None, output, mock.Mock())
        with mock.patch.object(tracker.time, "monotonic", side_effect=[0, 11]):
            with self.assertRaises(TimeoutError):
                tracker.TrackerApp._request_mister_core_sram_flush(self.client, MOUNT)
        command = self.client.exec_command.call_args.args[0]
        self.assertIn("test -p /dev/MiSTer_cmd", command)
        self.assertIn("1<>/dev/MiSTer_cmd", command)
        output.channel.recv_exit_status.assert_not_called()
        output.channel.close.assert_called_once()

    def test_stuck_ssh_handshake_after_login_cannot_block_the_next_save(self):
        closed = threading.Event()
        self.client.close.side_effect = closed.set

        def stalled_channel():
            if not closed.wait(1.5):
                raise AssertionError("The connection watchdog did not run")
            raise EOFError("stalled channel closed")

        self.client.open_sftp.side_effect = stalled_channel
        with mock.patch.object(tracker, "MISTER_SRAM_SSH_TIMEOUT", 0.03):
            self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.assertTrue(closed.is_set())
        self.assertIn("timed out", self.app._record_mister_sram_save_failure.call_args.args[0])
        self.app._request_mister_core_sram_flush.assert_not_called()
        self.client.open_sftp.side_effect = None
        self.app._mister_sftp_read = mock.Mock(return_value=self.live)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))


if __name__ == "__main__":
    unittest.main()

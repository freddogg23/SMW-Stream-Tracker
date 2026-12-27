"""Start with an already loaded game. No real SSH, console, files or game saves."""
import errno
import io
import queue
import threading
import time
import unittest
from pathlib import PurePosixPath
from types import SimpleNamespace
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_live_rom import local_candidate
from tests.test_mister_launch_title import Bridge, CHICANERY, GENERIC


LUCKY = "/media/fat/games/SNES/SMW Stream Tracker/Lucky [SMWC 32513].sfc"


class StartupGameTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(tracker.DEFAULT_CONFIG, selected_platform="MiSTer",
                          active_mister_profile="Multisystem 2", mister_host="unit.invalid",
                          mister_ssh_fingerprint="known", platform_rom_library_folder=r"C:\ROMs",
                          platform_rom_mappings={})
        console = tracker.platform_mapping_key(app.config, "MiSTer")
        app.config["platform_last_roms"] = {console: {"path": CHICANERY}}
        app.mister_session_password = ""
        app.event_queue = queue.Queue()
        app.status_var = Mock()
        app.worker = None
        app.save_settings = Mock(return_value=True)
        app._mister_host_key_fingerprint = Mock(return_value="known")
        self.client = Mock()
        app._open_mister_ssh_client = Mock(return_value=self.client)
        self.sftp = self.client.open_sftp.return_value
        self.data = {"/tmp/CORENAME": b"SNES"}
        self.mount(LUCKY)
        self.times = {}
        self.sftp.open.side_effect = self.open_file
        self.sftp.stat.side_effect = lambda name: SimpleNamespace(
            st_size=len(self.open_file(name, "rb").getvalue()), st_mtime=self.times.get(name, 10))
        self.bridge = Bridge()
        with patch.object(tracker.TrackerWorker, "start"):
            app.start_tracker()
        self.w = w = app.worker
        self.files = {}
        w.write_text_file = self.files.__setitem__
        w.log = Mock()
        w.hack_catalog = [dict(title="Lucky", smwc_id="32513", total_exits=7, author="Test"),
                          dict(title="Chicanery", smwc_id="33810", total_exits=12, author="Test")]
        w.database = {"supermarioworld": [dict(title="A"), dict(title="B")]}
        for name in ("start_qusb2snes_if_needed", "reset_all_timers_for_new_rom",
                     "save_current_level_progress", "save_current_game_time", "save_current_death_count",
                     "write_session_recovery_checkpoint", "update_timer_files", "_poll_amk_slot"):
            setattr(w, name, Mock())
        w.connect_to_fxpak = Mock(return_value=(self.bridge, "MiSTer"))
        w.read_game_state = Mock(side_effect=lambda ws: w.stop_event.set())
        w.stabilize_live_state = Mock(return_value=None)
        self.enterContext(patch.object(tracker, "find_non_smw_rom_record", return_value=None))

    def mount(self, path):
        save = "/media/fat/saves/SNES/" + PurePosixPath(path).with_suffix(".sav").name
        self.data["/tmp/smw_sram_session"] = ("a" * 32 + f"\n{path}\n{save}\n").encode()

    def open_file(self, name, mode):
        self.assertEqual(mode, "rb")
        if name not in self.data:
            raise FileNotFoundError(errno.ENOENT, "File not found", name)
        return io.BytesIO(self.data[name])

    def poll(self):
        return self.w.get_loaded_rom_path(self.bridge)

    def resolve(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = self.poll()
            if result is not None:
                return result
            time.sleep(.005)
        self.fail("No result from the simulated console")

    def test_already_playing_on_startup_identifies_game_before_stats_obs_and_music(self):
        w = self.w
        w._run_connection(w.database)
        games = [ev["title"] for ev in self.app.event_queue.queue if ev["type"] == "game"]
        self.assertEqual(games, ["Lucky"])
        self.assertEqual(w.current_rom_key, w.make_rom_save_key(LUCKY))
        self.assertEqual(self.files["hack_name.txt"], "Lucky")
        self.assertEqual(w.current_total, 7)
        self.assertEqual(local_candidate(w), (r"C:\ROMs\L\Lucky.sfc", ""))
        for _ in range(20):
            self.assertEqual(self.poll(), LUCKY)
        self.app._open_mister_ssh_client.assert_called_once()
        self.assertFalse(self.app._open_mister_ssh_client.call_args.kwargs["remember_host"])
        self.client.exec_command.assert_not_called()
        self.sftp.close.assert_called_once()
        self.client.close.assert_called_once()

    def test_reconnect_identical_headers_reads_new_mount(self):
        for game in (LUCKY, CHICANERY):
            self.mount(game)
            self.w.stop_event.clear()
            self.w._run_connection(self.w.database)
            self.assertEqual(self.w.previous_rom_path, game)
        self.assertEqual(self.files["hack_name.txt"], "Chicanery")

    def test_wram_only_needs_both_memory_and_mounted_game(self):
        self.bridge.info.append("NO_ROM_READ")
        self.assertEqual(self.resolve(), LUCKY)
        with patch.object(self.w, "read_memory", side_effect=OSError):
            self.assertEqual(self.resolve(), "")
        self.data.clear()
        self.assertEqual(self.resolve(), "")

    def prepare_live_save(self):
        """Exercise the real confirmation queue against a simulated SNID and SD card."""
        self.bridge.info = ["0.1.0", "MiSTer", "No Info", "NO_FILE_CMD", "NO_CONTROL_CMD"]
        self.assertEqual(self.resolve(), LUCKY)
        self.w.previous_rom_path = LUCKY
        self.save = self.data["/tmp/smw_sram_session"].decode().splitlines()[2]
        self.assertNotIn(self.save, self.data)
        self.live = b"L" * 2048 + b"Z" * 2048
        self.target = dict(host="unit.invalid", fingerprint="known", profile="Multisystem 2",
                           rom_path=LUCKY, sram_payload=self.live[:2048])
        original_recv = self.bridge.recv

        def recv():
            request = self.bridge.request
            if request["Opcode"] == "GetAddress":
                offset, size = (int(arg, 16) for arg in request["Operands"])
                if tracker.SRAM_BASE_ADDRESS <= offset < tracker.SRAM_BASE_ADDRESS + len(self.live):
                    start = offset - tracker.SRAM_BASE_ADDRESS
                    return self.live[start:start + size]
            return original_recv()

        def write_core(_client, session):
            self.assertEqual(session, "a" * 32)
            self.data[self.save] = self.live
            return "saved"

        self.bridge.recv = recv
        enqueue = self.w.command_queue.put

        def put(command):
            enqueue(command)
            self.w.process_commands(self.bridge)

        self.w.command_queue.put = put
        app = self.app
        app.root = SimpleNamespace(after=lambda delay, callback: callback())
        app._verified_mister_peer = Mock()
        app._mister_run_checked = Mock()
        app._request_mister_core_sram_flush = Mock(side_effect=write_core)
        app._write_local_mister_sram_snapshot = Mock()
        app._record_mister_sram_save_failure = Mock()
        app._record_mister_sram_save_success = Mock()
        self.enterContext(patch.object(tracker, "append_error_log"))
        self.enterContext(patch.object(tracker, "mister_live_sram_size", return_value=4096))

    def prepare_manual_retry(self):
        self.prepare_live_save()
        app = self.app
        self.enterContext(patch.object(tracker, "save_config"))
        del app._record_mister_sram_save_failure, app._record_mister_sram_save_success
        app._mister_sftp_write = Mock()
        app.startup_check = False
        app.connection_is_connected = True
        app.mister_sram_dashboard_prompt = object()
        app.mister_sram_dashboard_status_var = Mock()
        app.mister_sram_save_after_id = None
        self.w.active_save_slot, self.w.authoritative_exit_count = 0, 24
        app._record_mister_sram_save_failure("Previous failure", target=self.target)
        self.timers = []

        def schedule(delay, callback):
            if delay:
                self.timers.append(callback)
                return "scheduled"
            callback()

        app.root.after = schedule

    def finish_manual_retry(self):
        app = self.app
        self.assertTrue(app._mister_manual_save_pending)
        self.assertEqual(len(self.timers), 1)
        self.timers.pop()()
        app.mister_sram_save_thread.join(timeout=5)
        self.assertFalse(app._mister_manual_save_pending)
        return app.mister_sram_receipt.result(timeout=1)

    def test_manual_save_forces_core_request_once_even_when_bytes_match(self):
        self.prepare_manual_retry()
        app = self.app
        self.data[self.save] = self.live
        app._manual_mister_sram_save()
        app._manual_mister_sram_save()
        app._request_mister_core_sram_flush.assert_not_called()
        self.assertEqual(app._mister_dashboard_notice[2], "red")
        self.assertTrue(self.finish_manual_retry())
        app._request_mister_core_sram_flush.assert_called_once()
        self.assertEqual(app._mister_dashboard_notice[2], "green")
        self.assertEqual(app._mister_sram_saved_record()["reason"], "manual save")
        self.assertFalse(app._mister_sram_warning(app._mister_sram_context()))
        app._manual_mister_sram_save()
        self.assertFalse(self.timers)

    def test_manual_save_uses_fresh_bytes_and_keeps_warning_until_progress_catches_up(self):
        self.prepare_manual_retry()
        app = self.app

        def file(exits):
            image = bytearray(4096)
            image[0x8C] = exits
            image[0x8D:0x8F] = (0x5A5A - exits).to_bytes(2, "little")
            return bytes(image)

        self.live = self.data[self.save] = file(19)
        app._manual_mister_sram_save()
        self.assertFalse(self.finish_manual_retry())
        self.assertEqual(app._mister_dashboard_notice[2], "red")
        self.assertIn("game shows 24", app._mister_dashboard_notice[1])
        app._manual_mister_sram_save()
        self.live = file(24)
        self.assertTrue(self.finish_manual_retry())
        self.assertEqual(self.data[self.save], file(24))
        self.assertEqual(app._mister_dashboard_notice[2], "green")
        self.assertEqual(app._request_mister_core_sram_flush.call_count, 2)

    def test_manual_save_blocks_newer_disk_progress_and_changed_source(self):
        self.prepare_manual_retry()
        app = self.app
        self.live = bytes(4096)
        app._manual_mister_sram_save()
        self.assertFalse(self.finish_manual_retry())
        self.assertIn("blank", app._mister_dashboard_notice[1])
        self.live = b"x" * 4096
        newer = bytearray(4096)
        newer[0x8C] = 30
        newer[0x8D:0x8F] = (0x5A5A - 30).to_bytes(2, "little")
        self.data[self.save] = bytes(newer)
        app._manual_mister_sram_save()
        self.assertFalse(self.finish_manual_retry())
        self.assertIn("protect newer progress", app._mister_dashboard_notice[1])
        self.data.pop(self.save)
        app._manual_mister_sram_save()
        self.w.active_save_slot = 1
        self.assertFalse(self.finish_manual_retry())
        self.w.active_save_slot = 0
        app._manual_mister_sram_save()
        self.mount(CHICANERY)
        self.assertFalse(self.finish_manual_retry())
        self.assertEqual(app._mister_dashboard_notice[2], "red")
        app._request_mister_core_sram_flush.assert_not_called()
        app._mister_sftp_write.assert_not_called()

    def test_manual_retry_does_not_follow_a_new_console_or_start_disconnected(self):
        self.prepare_manual_retry()
        app = self.app
        app.connection_is_connected = False
        app._manual_mister_sram_save()
        self.assertIn("Reconnect", app.status_var.set.call_args.args[0])
        self.assertFalse(self.timers)
        app.connection_is_connected = True
        app._manual_mister_sram_save()
        app.config["mister_host"] = "other.invalid"
        self.assertFalse(self.finish_manual_retry())
        app._request_mister_core_sram_flush.assert_not_called()

    def test_older_live_and_disk_exits_are_not_reported_as_current(self):
        self.prepare_live_save()

        def file(exits):
            payload = bytearray(4096)
            payload[0x8C] = exits
            payload[0x8D:0x8F] = (0x5A5A - exits).to_bytes(2, "little")
            return bytes(payload)

        self.app._mister_sftp_write = Mock()
        self.live = self.data[self.save] = file(19)
        self.target.update(sram_payload=self.live[:2048], mister_slot=0, mister_exits=24)
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        warning = self.app._record_mister_sram_save_failure.call_args.args[1]
        self.assertIn("Mario A has 19 saved exits", warning)
        self.assertIn("24", warning)
        self.app._request_mister_core_sram_flush.assert_not_called()
        self.app._record_mister_sram_save_success.assert_not_called()

        # The game then commits the updated progress to live memory.
        self.live = file(24)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_called_once()
        self.app._record_mister_sram_save_success.assert_called_once()
        self.assertEqual(self.data[self.save], self.live)
        self.app._mister_sftp_write.assert_called_once_with(
            self.sftp, self.save + ".smwtracker-previous", file(19))

    def test_earlier_request_does_not_hide_later_exit_with_only_backup_valid(self):
        self.prepare_live_save()
        sample = bytearray(4096)
        offset = tracker.SMW_SRAM_BACKUP_SLOT_DELTA
        sample[offset + 0x8C] = 19
        sample[offset + 0x8D:offset + 0x8F] = (0x5A5A - 19).to_bytes(2, "little")
        self.live = self.data[self.save] = bytes(sample)
        self.w.active_save_slot, self.w.authoritative_exit_count = 0, 20
        self.target.update(sram_payload=self.live[:2048], mister_slot=0, mister_exits=19)
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.assertIn("game shows 20", self.app._record_mister_sram_save_failure.call_args.args[1])
        self.app._request_mister_core_sram_flush.assert_not_called()

    def test_unrecognized_slot_format_still_gets_verified_by_full_bytes(self):
        self.prepare_live_save()
        self.target.update(mister_slot=1, mister_exits=107)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app._record_mister_sram_save_success.assert_called_once()

    def test_no_filename_bridge_verifies_live_save_and_rechecks_disk(self):
        self.prepare_live_save()
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.assertEqual(self.data[self.save], self.live)
        saved = self.app._record_mister_sram_save_success.call_args.args[0]
        self.assertEqual(saved["live_verified_bytes"], 4096)
        self.assertEqual(saved["verification"], "core write and SRAM match")
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_called_once()

    def test_basename_on_startup_resolves_only_through_matching_mount(self):
        self.bridge.info.append(PurePosixPath(LUCKY).name)
        self.assertEqual(self.resolve(), LUCKY)
        self.bridge.info[-1] = "Other.sfc"
        self.assertEqual(self.resolve(), "Other.sfc")

    def test_wram_only_and_basename_bridge_can_confirm_same_mount(self):
        self.prepare_live_save()
        self.w._mister_launch = self.w._mister_probe = None
        self.bridge.info.append("NO_ROM_READ")
        self.assertEqual(self.resolve(), LUCKY)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.bridge.info.append(PurePosixPath(LUCKY).name)
        self.assertTrue(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_called_once()

    def test_blank_live_sram_does_not_write_or_claim_success(self):
        self.prepare_live_save()
        self.live = b"\xff" * 1024 + bytes(192) + b"\xff" * 2880
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_not_called()
        self.app._record_mister_sram_save_success.assert_not_called()
        message = self.app._record_mister_sram_save_failure.call_args
        with patch.object(tracker, "save_config"):
            tracker.TrackerApp._record_mister_sram_save_failure(
                self.app, *message.args, **message.kwargs)
        context, warning, color = self.app._mister_dashboard_notice
        self.assertEqual(context, self.app._mister_sram_context(self.target))
        self.assertEqual(color, "red")
        self.assertIn("Save manually", warning)
        self.assertIn("SRAM buffer is blank", warning)

    def test_conflicting_filename_directory_and_menu_abort_before_write(self):
        self.prepare_live_save()
        for path in (CHICANERY, "/media/usb0/games/SNES/" + PurePosixPath(LUCKY).name,
                     "/sd2snes/menu.bin"):
            self.bridge.info = ["MiSTer", path]
            self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_not_called()

    def test_changed_header_without_filename_aborts_before_write(self):
        self.prepare_live_save()
        self.bridge.checksum += 1
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_not_called()

    def test_new_session_for_same_filename_after_probe_aborts_before_write(self):
        self.prepare_live_save()
        read = self.w._read_mister_sram_snapshot

        def switch(ws, size):
            sample = read(ws, size)
            key = "/tmp/smw_sram_session"
            self.data[key] = b"b" * 32 + self.data[key][32:]
            return sample

        self.w._read_mister_sram_snapshot = switch
        self.assertFalse(self.app._flush_mister_sram_in_background(self.target))
        self.app._request_mister_core_sram_flush.assert_not_called()
        self.assertNotIn(self.save, self.data)

    def test_no_cartridge_and_reported_filename_skip_ssh(self):
        self.bridge.title = ""
        self.assertEqual(self.poll(), "")
        self.bridge.info.append(CHICANERY)
        self.assertEqual(self.poll(), CHICANERY)
        self.app._open_mister_ssh_client.assert_not_called()

    def test_wrong_console_falls_back_without_using_history_or_reading_files(self):
        self.app._mister_host_key_fingerprint.return_value = "different"
        self.assertEqual(self.resolve(), GENERIC)
        self.client.open_sftp.assert_not_called()
        self.client.close.assert_called_once()

    def test_menu_invalid_or_missing_mount_never_restores_saved_hint(self):
        for core, marker in [(b"MENU", self.data["/tmp/smw_sram_session"]),
                             (b"SNES", b"invalid\n" + LUCKY.encode() + b"\nwrong.sav"),
                             (b"SNES", b"")]:
            self.data.update({"/tmp/CORENAME": core, "/tmp/smw_sram_session": marker})
            self.bridge.checksum += 1
            self.assertEqual(self.resolve(), GENERIC)

    def test_slow_lookup_cannot_replace_new_launch(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.w.mister_game_reader = lambda *_: gate.wait(2) and LUCKY
        self.assertIsNone(self.poll())
        old = self.w._mister_probe
        self.w.notify_catalog_launch(self.w.hack_catalog[1], CHICANERY)
        self.w.process_commands()
        gate.set()
        self.assertEqual(old.result.result(timeout=1), LUCKY)
        self.assertEqual(self.poll(), CHICANERY)

    def test_late_answer_after_header_or_profile_change_is_discarded(self):
        self.w.mister_game_reader = Mock(side_effect=[LUCKY, CHICANERY, ""])
        self.assertIsNone(self.poll())
        self.w._mister_probe.result.result(timeout=1)
        self.bridge.checksum += 1
        self.assertIsNone(self.poll())
        self.w._mister_probe.result.result(timeout=1)
        self.w.config["active_mister_profile"] = "Nano"
        self.assertEqual(self.resolve(), GENERIC)

    def test_timeout_does_not_block_tracking_or_spawn_repeated_logins(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.w.mister_game_reader = Mock(side_effect=lambda *_: gate.wait(2) and LUCKY)
        self.assertIsNone(self.poll())
        self.w._mister_probe.deadline = 0
        self.assertEqual(self.poll(), GENERIC)
        gate.set()
        self.w._mister_probe.result.result(timeout=1)
        self.assertEqual(self.poll(), GENERIC)
        self.w.mister_game_reader.assert_called_once()

    def test_stock_logging_needs_current_core_completed_load_and_matching_header(self):
        self.data.pop("/tmp/smw_sram_session")
        self.data.update({"/tmp/FULLPATH": LUCKY.encode(), "/tmp/GAMEID": b"CRC32: 1234ABCD"})
        self.times["/tmp/FULLPATH"] = 11
        self.assertEqual(self.resolve(), GENERIC)
        self.times["/tmp/GAMEID"] = 11
        self.bridge.checksum += 1
        self.data[LUCKY] = bytes(0x8000)
        self.assertEqual(self.resolve(), GENERIC)
        self.bridge.checksum += 1
        self.w.read_loaded_rom_header_title(self.bridge)
        self.data[LUCKY] = bytes(512 + 0x7FC0) + self.w._loaded_rom_header + bytes(32)
        self.assertEqual(self.resolve(), LUCKY)

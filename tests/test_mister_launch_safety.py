"""Offline launch, profile and checkpoint regression tests. No network or console required."""
from concurrent.futures import Future
import io
import queue
import stat
from types import SimpleNamespace
import unittest
from unittest import mock
from xml.etree import ElementTree

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_live_rom import platform_mapping, platform_mapping_key


class MisterLaunchSafetyTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(selected_platform="MiSTer", active_mister_profile="Nano",
                          mister_host="mister.local", mister_ssh_port=22)
        app.root = SimpleNamespace(after=lambda delay, fn: fn())
        app.status_var = mock.Mock()
        app.game_library_dialog = None
        app.platform_var = SimpleNamespace(get=lambda: app.config["selected_platform"])
        app.worker = None
        app.mister_session_password = ""
        self.client = mock.Mock()
        self.sftp = self.client.open_sftp.return_value
        self.sftp.open.side_effect = FileNotFoundError()
        self.sftp.listdir.return_value = ["My Game.sfc"]
        self.sftp.stat.return_value = SimpleNamespace(st_mode=stat.S_IFREG, st_size=16384)
        self.set_core("SNES_20250605.rbf")
        output = mock.Mock()
        output.channel.recv_exit_status.return_value = 0
        self.client.exec_command.return_value = (None, output, io.BytesIO())
        app._open_mister_ssh_client = mock.Mock(return_value=self.client)
        app._verified_mister_peer = mock.Mock()
        app._configure_mister_snes_live_tracking = mock.Mock()
        app._mister_sftp_write = mock.Mock()
        app._mister_sftp_makedirs = mock.Mock()
        app._mister_launch_marker = mock.Mock(return_value=(0, ""))
        app._confirm_mister_launch = mock.Mock(return_value=True)
        app._resolve_local_rom_path = mock.Mock(side_effect=AssertionError("local ROM required"))
        app._upload_rom_to_mister_sd = mock.Mock(side_effect=AssertionError("unexpected upload"))
        self.game = {"title": "My Game"}

    def set_core(self, filename):
        self.sftp.listdir_attr.return_value = [SimpleNamespace(
            filename=filename, st_mode=stat.S_IFREG, st_size=5500)]

    def test_complete_card_only_launch_with_old_new_and_ra_cartridge_slots(self):
        for name, ra, slot in (("SNES_20250605.rbf", False, "0"),
                               ("SNES_20260603.rbf", False, "1"), ("SNES.rbf", True, "1")):
            with self.subTest(name=name, ra=ra):
                self.set_core(name)
                self.client.exec_command.reset_mock()
                game = dict(self.game, _mister_use_retroachievements_core=ra)
                result = self.app._run_mister_game_launch(game)
                xml = ElementTree.fromstring(self.app._mister_sftp_write.call_args.args[2])
                self.assertEqual(xml.find("file").get("index"), slot)
                self.assertEqual(xml.find("file").get("path"), result["path"])
                self.assertEqual(xml.findtext("rbf"), "_RA_Cores/Cores/SNES" if ra else "_Console/SNES")
                self.assertEqual(result["core"], name)
                self.client.exec_command.assert_called_once()
        self.app._configure_mister_snes_live_tracking.assert_called_once()

    def test_stock_launch_requires_a_real_game_id_after_selection_on_this_core(self):
        app = self.app
        del app._confirm_mister_launch
        path = "/media/fat/games/SNES/My Game.sfc"
        crc = "CRC32: 1234ABCD"
        for selection, game, confirmed in (
            (22, (23, "# No game ID available"), False),
            (22, (21, crc), False),
            (9, (23, crc), False),
            (22, (22, crc), True),  # MiSTer file timestamps have second precision.
            (22, (23, crc + "\nSerial: ABCD"), True),
        ):
            with self.subTest(selection=selection, game=game):
                markers = {"/tmp/CORENAME": (10, "SNES"), "/tmp/FULLPATH": (selection, path),
                           "/tmp/GAMEID": game}
                app._mister_launch_marker = lambda _, key: markers.get(key, (0, ""))
                with mock.patch.object(tracker.time, "sleep"), mock.patch.object(
                    tracker.time, "monotonic", side_effect=[0, 1, 2, 7, 11]
                ):
                    self.assertEqual(app._confirm_mister_launch(
                        None, path, "", (1, "MENU"), (0, "")), confirmed)

    def test_core_only_launch_prompt_identifies_the_core_and_slot(self):
        app = self.app
        self.set_core("SNES_20260603.rbf")
        app._confirm_mister_launch.return_value = False
        app._ask_localized_yes_no = mock.Mock(return_value=False)
        app._remember_last_launched_hack = mock.Mock()
        result = app._run_mister_game_launch(self.game)
        app._finish_catalog_game_launch(self.game, result, None)
        prompt = app._ask_localized_yes_no.call_args.args[1]
        self.assertIn("SNES_20260603.rbf", prompt)
        self.assertIn("Slot 1", prompt)
        app._remember_last_launched_hack.assert_not_called()

    def test_unsure_about_custom_core_cancels_without_writing(self):
        self.set_core("SNES_Custom.rbf")
        with mock.patch.object(tracker.messagebox, "askyesnocancel", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                self.app._run_mister_game_launch(self.game)
        self.app._mister_sftp_write.assert_not_called()
        self.client.exec_command.assert_not_called()

    def select_usb(self):
        self.sftp.open.side_effect = lambda path, mode: io.BytesIO(
            (1).to_bytes(4, "little") if path.endswith("device.bin")
            else b"/dev/sda1 /media/usb1 exfat rw 0 0\n"
        )

    def test_usb_primary_launch_can_use_rom_on_usb_or_sd(self):
        self.select_usb()
        for drive in ("/media/usb1", "/media/fat"):
            with self.subTest(drive=drive):
                self.sftp.listdir.side_effect = lambda path: ["My Game.sfc"] if path.startswith(drive) else []
                actual = self.app._run_mister_game_launch(self.game)
                path = tracker.MISTER_DEFAULT_ROM_ROOT.replace("/media/fat", drive) + "/My Game.sfc"
                self.assertEqual(actual["path"], path)
                xml = ElementTree.fromstring(self.app._mister_sftp_write.call_args.args[2])
                self.assertEqual(xml.find("file").get("path"), path)
                self.assertEqual(self.sftp.listdir_attr.call_args.args[0], "/media/usb1/_Console")

    def test_usb_session_accepts_only_matching_active_save(self):
        self.select_usb()
        for drive in ("/media/usb1", "/media/fat"):
            rom = drive + "/games/SNES/Hacks/My Game.sfc"
            for core in ("SNES", "RA_SNES"):
                with self.subTest(drive=drive, core=core):
                    save = f"/media/usb1/saves/{core}/My Game.sav"
                    self.app._mister_sftp_read = mock.Mock(return_value=(
                        "a" * 32 + f"\n{rom}\n{save}\n").encode())
                    self.assertEqual(self.app._read_mister_sram_session(self.sftp, rom),
                                     ("a" * 32, save))
            for bad_save in ("/media/fat/saves/SNES/My Game.sav", "/media/usb0/saves/SNES/My Game.sav",
                             "/media/usb1/saves/SNES/Another.sav", "/media/usb1/saves/SNES/../My Game.sav"):
                with self.subTest(drive=drive, bad_save=bad_save):
                    self.app._mister_sftp_read.return_value = ("a" * 32 + f"\n{rom}\n{bad_save}\n").encode()
                    with self.assertRaisesRegex(RuntimeError, "unexpected SRAM disk path"):
                        self.app._read_mister_sram_session(self.sftp, rom)

    def test_import_relaunch_aborts_when_usb_changes(self):
        self.select_usb()
        with self.assertRaisesRegex(RuntimeError, "storage changed"):
            self.app._run_mister_game_launch(self.game, expected_storage_root="/media/usb2")
        self.client.exec_command.assert_not_called()

    def test_usb_selection_change_before_load_never_restarts_console(self):
        self.select_usb()
        self.app._mister_sftp_write.side_effect = lambda *_: setattr(
            self.sftp.open, "side_effect", FileNotFoundError()
        )
        with self.assertRaisesRegex(RuntimeError, "storage changed"):
            self.app._run_mister_game_launch(self.game)
        self.client.exec_command.assert_not_called()

    def test_generic_regional_rom_does_not_reuse_an_untagged_file(self):
        self.select_usb()
        game = dict(self.game, _non_smw_rom=True, id="123", filename="My Game (USA) (Rev 1).sfc")
        self.assertFalse(self.app._mister_rom_on_card(self.sftp, game))
        self.sftp.listdir.return_value = ["My Game.sfc", "My Game (USA) (Rev 1).sfc"]
        identified = self.app._mister_rom_on_card(self.sftp, game)
        self.assertEqual(identified, "/media/usb1/games/SNES/SMW Stream Tracker/My Game (USA) (Rev 1).sfc")
        self.assertEqual(
            self.app._mister_save_destination(dict(game, rom_path=identified), storage_root="/media/usb1"),
            "/media/usb1/saves/SNES/My Game (USA) (Rev 1).sav",
        )

    def test_fig_cartridge_only_passes_on_old_core(self):
        self.sftp.listdir.return_value = ["My Game.FIG"]
        self.set_core("SNES_20260603.rbf")
        with self.assertRaisesRegex(RuntimeError, "cannot load .fig"):
            self.app._run_mister_game_launch(self.game)
        self.client.exec_command.assert_not_called()
        self.set_core("SNES_20250605.rbf")
        result = self.app._run_mister_game_launch(self.game)
        self.assertTrue(result["path"].endswith("My Game.FIG"))
        self.client.exec_command.assert_called_once()

    def test_unknown_core_answer_cannot_follow_a_profile_switch(self):
        self.set_core("SNES_Custom.rbf")
        def choose(*args, **kw):
            self.app.config["mister_ssh_port"] = 2022
            return True
        with mock.patch.object(tracker.messagebox, "askyesnocancel", side_effect=choose):
            with self.assertRaisesRegex(RuntimeError, "changed"):
                self.app._run_mister_game_launch(self.game)
        self.client.exec_command.assert_not_called()

    def test_ambiguous_empty_and_unsafe_paths_are_rejected(self):
        self.sftp.listdir.return_value = ["My Game.sfc", "My Game.smc"]
        with self.assertRaisesRegex(RuntimeError, "Multiple copies"):
            self.app._run_mister_game_launch(self.game)
        self.sftp.listdir.return_value = ["My Game.sfc"]
        self.sftp.stat.return_value.st_size = 0
        with self.assertRaisesRegex(RuntimeError, "empty"):
            self.app._run_mister_game_launch(self.game)
        with self.assertRaises(ValueError):
            self.app._run_mister_game_launch(dict(self.game, rom_path="/media/fat/games/SNES/../other.sfc"))
        self.client.exec_command.assert_not_called()

    def test_card_missing_still_uploads_a_local_game(self):
        self.sftp.listdir.side_effect = FileNotFoundError()
        self.app._resolve_local_rom_path = mock.Mock(return_value=("local.sfc", "local"))
        self.app._upload_rom_to_mister_sd = mock.Mock(return_value=("/media/fat/games/SNES/My Game.sfc", "uploaded"))
        result = self.app._run_mister_game_launch(self.game)
        self.assertIn("upload", result["method"])
        self.app._upload_rom_to_mister_sd.assert_called_once()

    def test_confirmed_profile_mapping_and_hint_are_isolated(self):
        app = self.app
        path = "/media/fat/games/SNES/custom/Specific.smc"
        app._remember_last_launched_hack = mock.Mock()
        with mock.patch.object(tracker, "save_config"):
            app._finish_catalog_game_launch(self.game, dict(device="MiSTer", path=path,
                host="mister.local", confirmation="rom", target=app._mister_launch_target()), None)
        hints = app.config["platform_last_roms"]
        self.assertEqual(platform_mapping(app.config, hints, "MiSTer")["path"], path)
        self.sftp.listdir.return_value = []
        self.assertEqual(app._mister_rom_on_card(self.sftp, self.game), path)
        app.config["active_mister_profile"] = "Multisystem"
        self.assertFalse(platform_mapping(app.config, hints, "MiSTer"))
        self.assertFalse(app._mister_rom_on_card(self.sftp, self.game))
        self.assertEqual(platform_mapping_key(app.config, "RetroArch"), "RetroArch")

    def test_level_save_copy_uses_real_mount_without_replacing_original_mapping(self):
        from smw_mister_game_save import LURN_SIZE, LURN_SHA256, LEVEL_SAVE_SHA256
        original = "/media/fat/games/SNES/SMW Stream Tracker/Lurn 2 Shell [SMWC 33600].sfc"
        variant = original.replace("/Lurn", "/Tracker Autosave/Lurn")
        game = dict(title="Lurn 2 Shell", smwc_id="33600", rom_path=original)
        app = self.app
        self.sftp.lstat.side_effect = lambda path: SimpleNamespace(
            st_size=LURN_SIZE, st_mode=stat.S_IFDIR if path.endswith("Autosave") else stat.S_IFREG)
        app._mister_remote_file_sha256 = mock.Mock(
            side_effect=lambda client, path: {original: LURN_SHA256, variant: LEVEL_SAVE_SHA256}[path])
        result = app._run_mister_game_launch(game)
        xml = ElementTree.fromstring(app._mister_sftp_write.call_args.args[2])
        self.assertEqual(xml.find("file").get("path"), variant)
        self.assertEqual(app._confirm_mister_launch.call_args.args[1], variant)
        self.assertEqual(tracker.mister_sram_save_destination_for_rom_path(variant),
                         tracker.mister_sram_save_destination_for_rom_path(original))
        app._remember_last_launched_hack = mock.Mock()
        with mock.patch.object(tracker, "save_config"):
            app._finish_catalog_game_launch(game, result, None)
        mappings = platform_mapping(app.config, app.config["platform_rom_mappings"], "MiSTer")
        self.assertEqual(mappings["smwc:33600"], original)
        hints = platform_mapping(app.config, app.config["platform_last_roms"], "MiSTer")
        self.assertEqual(hints["path"], variant)
        app._mister_remote_file_sha256.reset_mock()
        ra = app._run_mister_game_launch(dict(game, _mister_use_retroachievements_core=True))
        self.assertEqual(ra["path"], original)
        app.config["mister_save_sram_after_level"] = False
        self.assertEqual(app._run_mister_game_launch(game)["path"], original)
        app._mister_remote_file_sha256.assert_not_called()

    def test_legacy_hints_only_apply_to_one_console(self):
        legacy = {"MiSTer": {"path": "Previous.sfc"}}
        self.assertTrue(platform_mapping(self.app.config, legacy, "MiSTer"))
        self.app.config["mister_profiles"] = [{"name": "Nano"}, {"name": "Multisystem"}]
        self.assertFalse(platform_mapping(self.app.config, legacy, "MiSTer"))

    def test_worker_drops_queued_launch_on_other_console(self):
        worker = tracker.TrackerWorker.__new__(tracker.TrackerWorker)
        worker.config = dict(self.app.config)
        worker.command_queue = queue.Queue()
        worker.notify_catalog_launch(self.game, "File.sfc")
        worker.config["active_mister_profile"] = "Other"
        worker.process_commands(None)
        self.assertFalse(getattr(worker, "pending_catalog_launch_game", {}))

    def test_tv_confirmation_cannot_write_to_different_profile_on_same_host(self):
        app = self.app
        app.game_library_launching = True
        app._remember_last_launched_hack = mock.Mock()
        app.worker = mock.Mock(config={})
        def confirm(*args, **kwargs):
            self.assertTrue(app.game_library_launching)
            app.config["active_mister_profile"] = "Other"
            return True
        app._ask_localized_yes_no = confirm
        app._finish_catalog_game_launch(self.game, dict(target=app._mister_launch_target(),
            host="mister.local", device="MiSTer", confirmation="core", path="file.sfc"), None)
        self.assertFalse(app.game_library_launching)
        app._remember_last_launched_hack.assert_not_called()
        app.worker.notify_catalog_launch.assert_not_called()
        self.assertFalse(app.config.get("platform_last_roms"))

    def test_mister_changes_while_launch_is_preparing(self):
        app = self.app
        app._mister_launch_marker.side_effect = lambda *_: (
            app.config.update(mister_host="another.local") or (0, ""))
        with self.assertRaisesRegex(RuntimeError, "changed"):
            app._run_mister_game_launch(self.game)
        self.client.exec_command.assert_not_called()

    def test_pending_checkpoint_waits_for_actual_verified_save(self):
        app = self.app
        app.worker = tracker.TrackerWorker.__new__(tracker.TrackerWorker)
        app.worker.event_queue = queue.Queue()
        app.worker.config = app.config
        app.worker.previous_rom_path = "/media/fat/games/SNES/Old.sfc"
        app.worker._read_mister_sram_snapshot = lambda ws: bytes(tracker.MISTER_SRAM_SIZE)
        app.worker.send_mister_sram_save_event("checkpoint", object())
        event = app.worker.event_queue.get_nowait()
        app.mister_sram_save_thread = app.mister_sram_save_after_id = None
        app.startup_check = False
        callbacks, order = [], []
        app.root.after = lambda delay, fn: callbacks.append(fn) if delay else fn()
        app._set_mister_sram_dashboard_status = mock.Mock()
        app._mister_sram_saved_status_text = lambda: ""
        app._flush_mister_sram_in_background = lambda _: order.append("verified") or True
        app._pause_tracker_bridge_for_fxpak_files = lambda: order.append("pause")
        def step(_):
            if not callbacks:
                app._schedule_mister_sram_save_after_level(event)
                return
            callbacks.pop()()
            app.mister_sram_save_thread.join(timeout=1)
        with mock.patch.object(tracker.time, "sleep", side_effect=step):
            app._pause_for_mister_switch(app._mister_launch_target())
        self.assertEqual(order, ["verified", "pause"])

    def test_failed_save_does_not_let_play_through(self):
        app = self.app
        app.mister_sram_receipt = Future()
        app._pause_tracker_bridge_for_fxpak_files = mock.Mock()
        with mock.patch.object(tracker.time, "sleep", side_effect=lambda _: app.mister_sram_receipt.set_result(False)):
            with self.assertRaisesRegex(RuntimeError, "pending SRAM save"):
                app._pause_for_mister_switch(app._mister_launch_target())
        app._pause_tracker_bridge_for_fxpak_files.assert_not_called()

    def test_checkpoint_queued_during_bridge_pause_resumes_before_verification(self):
        app = self.app
        worker = app.worker = mock.Mock()
        order = []
        worker.resume_connection.side_effect = lambda: order.append("resume")
        def pause():
            if not order:
                worker.mister_sram_receipt = Future()
            order.append("pause")
            return worker
        app._pause_tracker_bridge_for_fxpak_files = pause
        def flush(_):
            order.append("save")
            worker.mister_sram_receipt.set_result(True)
        with mock.patch.object(tracker.time, "sleep", side_effect=flush):
            self.assertIs(app._pause_for_mister_switch(app._mister_launch_target()), worker)
        self.assertEqual(order, ["pause", "resume", "save", "pause"])


if __name__ == "__main__":
    unittest.main()

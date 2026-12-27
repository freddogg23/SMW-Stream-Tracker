"""Regression tests for platform changes, connection stalls and update retries."""
from concurrent.futures import Future
from pathlib import Path
import queue
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as t


class HandoffTests(unittest.TestCase):
    def setUp(self):
        app = self.app = t.TrackerApp.__new__(t.TrackerApp)
        app.config = dict(selected_platform="MiSTer", active_mister_profile="Nano",
                          mister_host="nano.invalid", mister_ssh_fingerprint="unit")
        app.worker = Mock(config=app.config.copy(), previous_rom_path="/media/fat/games/SNES/A.sfc")
        app.worker.thread.is_alive.return_value = True
        app.worker.pause_connection.return_value = True
        app.root = Mock()
        app.root.after.side_effect = lambda delay, callback: callback() if delay == 0 else None
        app.status_var = Mock()
        app._show_localized_info = Mock()
        app._translate_ui_text = str
        app._set_connection_display = Mock()
        app.game_library_dialog = None
        app.platform_icon_photos = {}
        app.fxpak_icon_photo = None
        app.refresh_tracker_button = Mock()
        app.connection_is_connected = True
        app._finish_hot_potato_launch = Mock()
        app._remember_last_launched_hack = Mock()
        app._save_fxpak_mapping = Mock()
        app._populate_game_library = Mock()
        app.platform_var = SimpleNamespace(get=lambda: self.platform,
                                           set=lambda value: setattr(self, "platform", value))
        self.platform = "MiSTer"
        self.saved = self.enterContext(patch.object(t, "save_config"))

    def synchronous(self):
        return patch.object(t.threading, "Thread",
                            side_effect=lambda **kw: SimpleNamespace(start=kw["target"]))

    def test_delayed_platform_switch_keeps_mister_until_success(self):
        app = self.app
        receipt = app.worker.mister_sram_receipt = Future()
        order = []
        def checkpoint(_):
            self.assertEqual(self.platform, "MiSTer")
            self.assertEqual(app.config["selected_platform"], "MiSTer")
            app.worker.stop.assert_not_called()
            self.saved.assert_not_called()
            order.append("save")
            receipt.set_result(True)
        app.worker.stop.side_effect = lambda: order.append("stop")
        self.platform = "RetroArch"
        with self.synchronous(), patch.object(t.time, "sleep", side_effect=checkpoint):
            app._on_platform_selected(on_selected=order.append)
        self.assertEqual(order, ["save", "stop", "RetroArch"])
        self.assertEqual(app.config["selected_platform"], "RetroArch")
        self.assertEqual(self.platform, "RetroArch")
        self.assertEqual(app.worker.config["selected_platform"], "MiSTer")

    def test_failed_pending_save_keeps_the_live_console(self):
        app = self.app
        receipt = app.worker.mister_sram_receipt = Future()
        select = Mock()
        self.platform = "FXPAK Pro"
        with self.synchronous(), patch.object(t.time, "sleep", side_effect=lambda _: receipt.set_result(False)):
            app._on_platform_selected(on_selected=select)
        select.assert_not_called()
        self.assertEqual(self.platform, "MiSTer")
        app.worker.stop.assert_not_called()
        app.worker.request_console_refresh.assert_not_called()
        app._show_localized_info.assert_called_once()
        self.assertFalse(app._mister_exit_pending)

    def test_switch_to_fxpak_never_sends_reset_to_the_old_device(self):
        app = self.app
        for old in ("MiSTer", "RetroArch", "FXPAK Pro"):
            with self.subTest(old=old):
                app.config["selected_platform"] = app.worker.config["selected_platform"] = old
                self.platform = "FXPAK Pro"
                app.worker.reset_mock()
                with self.synchronous():
                    app._on_platform_selected()
                app.worker.stop.assert_called_once()
                app.worker.request_console_refresh.assert_not_called()
        app.refresh_tracker()
        app.worker.request_console_refresh.assert_called_once()

    def test_queued_reset_is_rejected_by_non_fxpak_worker(self):
        worker = t.TrackerWorker.__new__(t.TrackerWorker)
        worker.config = self.app.config.copy()
        worker.command_queue = queue.Queue()
        worker._reset_attached_console = Mock()
        worker.stop_event, worker.send_event, worker.log = Mock(), Mock(), Mock()
        worker.request_console_refresh()
        worker.process_commands(Mock())
        worker._reset_attached_console.assert_not_called()
        self.assertFalse(worker.send_event.call_args.kwargs["success"])

    def test_stale_launch_cannot_update_history_or_any_mapping(self):
        app = self.app
        app.game_library_launching = True
        self.platform = app.config["selected_platform"] = "FXPAK Pro"
        app._finish_catalog_game_launch({"title": "Game"},
            dict(device="RetroArch", path="C:/ROMs/Game.sfc"), None)
        app._save_fxpak_mapping.assert_not_called()
        app._remember_last_launched_hack.assert_not_called()
        app.worker.notify_catalog_launch.assert_not_called()
        self.assertNotIn("platform_last_roms", app.config)
        self.assertFalse(app.game_library_launching)
        self.saved.assert_not_called()

    def test_fxpak_device_label_does_not_override_origin_after_switch(self):
        app = self.app
        app._run_fxpak_game_launch = Mock(return_value=dict(device="SD2SNES", path="/Game.sfc"))
        app.game_library_launching = True
        self.platform = app.config["selected_platform"] = "RetroArch"
        app._launch_catalog_game_thread({"title": "Game"}, "FXPAK Pro")
        app.worker.notify_catalog_launch.assert_not_called()
        self.saved.assert_not_called()
        self.assertFalse(app.game_library_launching)

    def test_update_reenables_buttons_when_busy_or_when_save_fails(self):
        app = self.app
        for busy in (False, True):
            with self.subTest(busy=busy):
                app.game_library_launching = busy
                app._pause_for_mister_switch = Mock(side_effect=RuntimeError("Save could not be confirmed"))
                dialog = Mock()
                app._set_update_download_ui(dialog, "Opening...", progress=100, running=True)
                with self.synchronous(), patch.object(t.subprocess, "Popen") as spawn:
                    app._launch_update_package(Path("test.exe"), dialog)
                spawn.assert_not_called()
                self.assertFalse(dialog._update_download_in_progress)
                dialog._update_download_button.configure.assert_called_with(state="normal")
                dialog._update_close_button.configure.assert_called_with(state="normal")
                app.worker.stop.assert_not_called()

    def test_usb_import_cannot_be_cancelled_by_x_mid_swap(self):
        app = self.app
        app.config["selected_platform"] = self.platform = "FXPAK Pro"
        app.save_file_import_thread = Mock()
        app.shutdown()
        app._show_localized_info.assert_called_once()
        app.worker.stop.assert_not_called()
        app.root.destroy.assert_not_called()

    def test_peer_check_and_flush_do_not_block_on_exit_status(self):
        client = Mock()
        out = Mock()
        out.channel.exit_status_ready.return_value = False
        client.exec_command.return_value = (None, out, Mock())
        for action in (lambda: t.TrackerApp._verified_mister_peer(client),
                       lambda: t.TrackerApp._mister_run_checked(client, "sync", "failed")):
            with patch.object(t.time, "monotonic", side_effect=[0, 26]):
                with self.assertRaises(TimeoutError):
                    action()
            out.channel.recv_exit_status.assert_not_called()
        self.assertEqual(out.channel.close.call_count, 2)

    def test_stalled_launch_releases_busy_flag_and_bridge(self):
        app = self.app
        app.mister_session_password = ""
        app.game_library_launching = True
        app._verified_mister_peer = Mock()
        app._mister_host_key_fingerprint = Mock(return_value="unit")
        client = Mock()
        app._open_mister_ssh_client = Mock(return_value=client)
        closed = threading.Event()
        client.close.side_effect = closed.set
        def stall():
            self.assertTrue(closed.wait(2))
            raise EOFError("interrupted")
        client.open_sftp.side_effect = stall
        with patch.object(t, "MISTER_TRANSFER_TIMEOUT", 0.03), patch.object(t, "append_error_log"):
            app._launch_catalog_game_thread({"title": "Game"}, "MiSTer")
        self.assertTrue(closed.is_set())
        self.assertFalse(app.game_library_launching)
        app.worker.resume_connection.assert_called_once()
        self.assertIn("timed out", app.status_var.set.call_args.args[0])
        app._remember_last_launched_hack.assert_not_called()

    def test_stalled_import_disconnects_before_writing(self):
        app = self.app
        app.mister_session_password = ""
        app._normalized_snes_save_payload = Mock(return_value=(b"X" * 2048, False))
        client = Mock()
        app._open_mister_ssh_client = Mock(return_value=client)
        closed = threading.Event()
        client.close.side_effect = closed.set
        def stall(*args, **kwargs):
            self.assertTrue(closed.wait(2))
            raise EOFError("interrupted")
        client.exec_command.side_effect = stall
        with patch.object(t, "MISTER_TRANSFER_TIMEOUT", 0.03):
            with self.assertRaisesRegex(TimeoutError, "timed out"):
                app._perform_mister_save_import({"title": "A"}, Path("dummy.sav"))
        client.open_sftp.assert_not_called()


if __name__ == "__main__":
    unittest.main()

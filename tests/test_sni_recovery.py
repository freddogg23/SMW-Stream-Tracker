"""RetroArch discovery tests. All sockets and process operations are simulated."""
from pathlib import Path
import json
import queue
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_sni as sni

PLAYING = "GET_STATUS PLAYING snes,Game,crc32=aaaa0001"
DEVICE = "ra://127.0.0.1:55355"
LOCAL = ("127.0.0.1", 23074)
CLIENT = ("127.0.0.1", 51000)


def socket_for(devices):
    ws = Mock()
    ws.sock.getsockname.return_value = CLIENT
    ws.sock.getpeername.return_value = LOCAL
    ws.recv.return_value = json.dumps({"Results": devices})
    return ws


def connection(peer=CLIENT, local=LOCAL):
    return SimpleNamespace(laddr=local, raddr=peer,
                           status="ESTABLISHED" if peer else "LISTEN")


class SniRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.exe = self.dir / "sni.exe"
        self.exe.write_bytes(b"fixture")
        self.config = dict(selected_platform="RetroArch", sni_path=str(self.exe))
        self.enterContext(patch.object(tracker, "IS_WINDOWS", True))
        self.enterContext(patch.object(sni, "_last_restart", {}))
        self.enterContext(patch.object(sni, "_last_start", {}))
        self.popen = self.enterContext(patch.object(sni.subprocess, "Popen"))
        self.enterContext(patch.object(sni.psutil, "Process", return_value=Mock(username=lambda: "tester")))
        self.instances = self.enterContext(patch.object(sni.psutil, "process_iter", return_value=[]))
        self.enterContext(patch.object(tracker, "launch_local_application", side_effect=AssertionError("unmanaged launch")))
        self.proc = Mock(info={"name": "SNI.exe"})
        self.proc.exe.return_value = str(self.exe)
        self.proc.username.return_value = "tester"
        self.proc.is_running.return_value = True
        self.proc.net_connections.return_value = [connection(None), connection()]
        self.proc.wait.side_effect = self.exited
        self.worker = self.make_worker()
        self.enterContext(patch.dict(sni.os.environ, {},clear=False))
        sni.os.environ.pop("SNI_RETROARCH_HOSTS", None)

    def exited(self, timeout):
        self.instances.return_value = []

    def make_worker(self):
        worker = tracker.TrackerWorker(self.config, queue.Queue())
        worker.try_connect_websocket = Mock(side_effect=AssertionError("unexpected socket"))
        worker.log = Mock()
        worker.stop_event.wait = Mock(return_value=False)
        worker.get_retroarch_network_status = Mock(return_value=PLAYING)
        return worker

    def missing(self, devices=None):
        ws = socket_for(devices or [])
        self.worker.try_connect_websocket.side_effect = [ws]
        with self.assertRaises(RuntimeError):
            self.worker.connect_to_fxpak()
        ws.close.assert_called_once()
        return ws

    def test_absent_sni_starts_once_on_configured_retroarch_port(self):
        self.config["retroarch_port"] = 55444
        for worker in (self.worker, self.make_worker()):
            worker.try_connect_websocket.side_effect = [OSError("offline"), socket_for([])]
            worker.start_qusb2snes_if_needed()
        self.popen.assert_called_once()
        self.assertEqual(self.popen.call_args.args[0], [str(self.exe)])
        self.assertEqual(self.popen.call_args.kwargs["env"]["SNI_RETROARCH_HOSTS"], "127.0.0.1:55444")
        self.assertNotIn("SNI_RETROARCH_HOSTS", sni.os.environ)

    def test_sni_already_starting_and_healthy_service_do_not_spawn_duplicates(self):
        self.instances.return_value = [self.proc]
        self.worker.try_connect_websocket.side_effect = [OSError("starting"), socket_for([]), socket_for([])]
        self.worker.start_qusb2snes_if_needed()
        self.worker.start_qusb2snes_if_needed()
        self.popen.assert_not_called()
        self.proc.terminate.assert_not_called()

    def test_two_misses_restart_sni_and_attach_without_relaunching_game(self):
        self.instances.return_value = [self.proc]
        self.missing()
        self.proc.terminate.assert_not_called()
        old = socket_for(["FXPAK Pro"])
        ready = socket_for([DEVICE])
        self.worker.try_connect_websocket.side_effect = [old, socket_for([]), ready]
        ws, device = self.worker.connect_to_fxpak()
        self.assertEqual(device, DEVICE)
        self.assertIs(ws, ready)
        self.assertEqual(json.loads(ready.send.call_args.args[0])["Opcode"], "Attach")
        old.close.assert_called_once()
        self.proc.terminate.assert_called_once()
        self.proc.wait.assert_called_once()
        self.popen.assert_called_once()
        self.assertEqual(self.popen.call_args.args[0], [str(self.exe)])

    def test_permanent_failure_does_not_loop_and_new_worker_honors_cooldown(self):
        self.instances.return_value = [self.proc]
        self.missing()
        self.worker.try_connect_websocket.side_effect = [socket_for([]) for _ in range(3)]
        with self.assertRaisesRegex(RuntimeError, "SNI restarted"):
            self.worker.connect_to_fxpak()
        self.instances.return_value = [self.proc]
        for _ in range(5):
            self.missing()
        self.worker = self.make_worker()
        self.missing()
        self.missing()
        self.proc.terminate.assert_called_once()
        self.popen.assert_called_once()

    def test_healthy_second_poll_never_restarts_sni(self):
        self.instances.return_value = [self.proc]
        for _ in range(2):
            self.missing()
            self.worker.try_connect_websocket.side_effect = [socket_for([DEVICE])]
            self.worker.connect_to_fxpak()
        self.proc.terminate.assert_not_called()
        self.popen.assert_not_called()

    def test_no_game_no_reply_and_changed_content_do_not_trigger_restart(self):
        self.instances.return_value = [self.proc]
        for status in (PLAYING, "", PLAYING, "GET_STATUS CONTENTLESS", PLAYING, "unexpected",
                       PLAYING, "GET_STATUS PAUSED snes,New Game,crc32=ab123456"):
            self.worker.get_retroarch_network_status.return_value = status
            self.missing()
        self.proc.terminate.assert_not_called()

    def test_does_not_touch_another_user_or_client_or_unverified_socket(self):
        self.instances.return_value = [self.proc]
        self.missing()
        self.proc.username.return_value = "someone else"
        self.missing()
        self.proc.username.return_value = "tester"
        self.proc.net_connections.return_value = [connection(None), connection(("127.0.0.1", 55000))]
        self.missing()
        self.proc.net_connections.return_value.append(connection())
        self.missing()
        self.proc.net_connections.return_value = [connection(None), connection()]
        self.proc.is_running.return_value = False
        self.missing()
        self.proc.terminate.assert_not_called()
        self.popen.assert_not_called()

    def test_wrong_executable_and_qusb_are_never_stopped(self):
        self.instances.return_value = [self.proc]
        other = self.dir / "other" / "sni.exe"
        other.parent.mkdir()
        other.touch()
        self.proc.exe.return_value = str(other)
        self.missing()
        self.missing()
        self.proc.info["name"] = "QUsb2Snes.exe"
        self.missing()
        self.proc.terminate.assert_not_called()
        self.popen.assert_not_called()

    def test_remote_custom_and_console_endpoints_are_not_managed(self):
        for overrides in (dict(selected_platform="MiSTer"), dict(selected_platform="FXPAK Pro"),
                          dict(fxpak_websocket_url="ws://remote.example:23074"),
                          dict(fxpak_websocket_url="ws://localhost:8000"),
                          dict(retroarch_host="remote.example"),
                          dict(connection_service_preference="QUsb2Snes")):
            with self.subTest(overrides):
                with patch.dict(self.config, overrides):
                    self.assertIsNone(self.worker._local_retroarch_sni())

    def test_pause_and_shutdown_cancel_recovery(self):
        self.instances.return_value = [self.proc]
        self.missing()
        self.worker.connection_pause_event.set()
        self.missing()
        self.worker.connection_pause_event.clear()
        self.worker.stop_event.set()
        self.missing()
        self.proc.terminate.assert_not_called()
        self.popen.assert_not_called()

    def test_restart_timeout_never_starts_a_second_copy(self):
        self.instances.return_value = [self.proc]
        self.proc.wait.side_effect = sni.psutil.TimeoutExpired(4)
        self.missing()
        self.missing()
        self.missing()
        self.proc.terminate.assert_called_once()
        self.popen.assert_not_called()

    def test_unreadable_device_reply_is_not_a_missing_device(self):
        self.instances.return_value = [self.proc]
        self.missing()
        bad = socket_for(None)
        bad.recv.return_value = '{"Error":"Invalid reply"}'
        self.worker.try_connect_websocket.side_effect = [bad]
        with self.assertRaisesRegex(RuntimeError, "did not return a device list"):
            self.worker.connect_to_fxpak()
        bad.close.assert_called_once()
        self.proc.terminate.assert_not_called()

    def test_ipv4_mapped_loopback_device_owner(self):
        self.proc.net_connections.return_value = [
            connection(None, ("::", 23074)),
            connection(("::ffff:127.0.0.1", 51000), ("::ffff:127.0.0.1", 23074)),
        ]
        self.assertTrue(sni._exclusive_owner(self.proc, socket_for([])))

    def test_manual_play_starts_tracking_when_startup_connection_was_disabled(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.worker = None
        app.config = dict(self.config, auto_connect_on_startup=False)
        app.platform_var = Mock()
        app.platform_var.get.return_value = "RetroArch"
        app.status_var = Mock()
        app.start_tracker = Mock()
        app._apply_catalog_game_launch({"title":"Test", "_test_rom":True},
                                       {"device":"RetroArch", "path":"Test.sfc"}, None)
        app.start_tracker.assert_called_once()

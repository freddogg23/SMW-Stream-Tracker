"""FXPAK Pro and RetroArch startup checks using synthetic ROM images and bridge replies."""
import hashlib
import json
from pathlib import Path
import queue
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import zlib

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_live_rom import local_candidate


def cartridge(seed):
    data = bytearray(0x80000)
    data[0x7FC0:0x7FD5] = b"SUPER MARIOWORLD".ljust(21)
    data[0x7FD5] = 0x20
    data[0x7FDC:0x7FE0] = b"\xCB\xED\x34\x12"
    for offset in (0, 0x2E000, 0x70000):
        data[offset:offset + 64] = bytes((seed + i) % 256 for i in range(64))
    return bytes(data)


class Bridge:
    def __init__(self, rom):
        self.rom = rom
        self.info = []
        self.reads = []

    def send(self, data):
        self.query = json.loads(data)

    def recv(self):
        if self.query["Opcode"] == "Info":
            return json.dumps({"Results": self.info})
        assert self.query["Opcode"] == "GetAddress"
        start, size = [int(x,16) for x in self.query["Operands"]]
        self.reads.append(start)
        return self.rom[start:start + size].ljust(size, b"\0")

    def close(self):
        pass


class PlatformStartupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.rom = cartridge(4)
        self.lucky = self.root / "L" / "Lucky.sfc"
        self.lucky.parent.mkdir()
        self.lucky.write_bytes(self.rom)
        self.other = self.root / "Chicanery.smc"
        self.other.write_bytes(bytes(512) + cartridge(7))
        (self.root / "_library_index.json").write_text(json.dumps({"entries": {
            "32513": {"output_path": "L/Lucky.sfc"}, "33810": {"output_path": "Chicanery.smc"}
        }}))
        self.bridge = Bridge(self.rom)
        self.enterContext(patch.object(tracker, "find_non_smw_rom_record", return_value=None))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("No network")))

    def start(self, platform):
        config = dict(selected_platform=platform, platform_rom_library_folder=str(self.root),
                      platform_last_roms={platform: {"path": "/Old/Previous.sfc"}})
        w = self.worker = tracker.TrackerWorker(config, queue.Queue())
        w.log = Mock()
        w.get_retroarch_network_status = Mock(return_value="")
        self.files = {}
        w.write_text_file = self.files.__setitem__
        w.hack_catalog = [dict(title="Lucky", author="Test", smwc_id="32513", total_exits=8),
                          dict(title="Chicanery", author="Test", smwc_id="33810", total_exits=9)]
        w.database = {g["title"].lower(): [g] for g in w.hack_catalog}
        w.connect_to_fxpak = Mock(return_value=(self.bridge,platform))
        w.read_game_state = Mock(side_effect=lambda ws: w.stop_event.set())
        w.stabilize_live_state = Mock(return_value=None)
        for attr in ("start_qusb2snes_if_needed", "update_timer_files", "save_current_level_progress",
                     "save_current_game_time", "save_current_death_count", "write_session_recovery_checkpoint",
                     "reset_all_timers_for_new_rom", "_poll_amk_slot"):
            setattr(w, attr, Mock())
        return w

    def resolve(self):
        deadline = time.monotonic()+3
        while time.monotonic() < deadline:
            value = self.worker.get_loaded_rom_path(self.bridge)
            if value is not None:
                return value
            time.sleep(0.005)
        self.fail("Startup identification did not settle")

    def test_retroarch_response_requires_bridge_device_and_retries(self):
        w = self.start("RetroArch")
        del w.connect_to_fxpak
        w.get_retroarch_network_status.return_value = "GET_STATUS PLAYING snes,Lucky,crc32=00000000"
        w.try_connect_websocket = Mock(return_value=self.bridge)
        listing = iter([[], ["FXPAK Pro"], ["ra://127.0.0.1:55355"]])
        receive = self.bridge.recv

        def recv():
            if self.bridge.query["Opcode"] == "DeviceList":
                return json.dumps({"Results": next(listing)})
            return receive()

        self.bridge.recv = recv
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "restart SNI"):
                w.connect_to_fxpak()
            w.read_game_state.assert_not_called()
        w._run_connection(w.database)
        w.read_game_state.assert_called_once()
        self.assertEqual(self.files["hack_name.txt"], "Lucky")

    def test_both_platforms_ignore_history_and_select_verified_game_stats_and_music(self):
        for platform in ("FXPAK Pro","RetroArch"):
            with self.subTest(platform=platform):
                w = self.start(platform)
                w._run_connection(w.database)
                games = [e["title"] for e in w.event_queue.queue if e["type"] == "game"]
                self.assertEqual(games, ["Lucky"])
                self.assertEqual(self.files["hack_name.txt"], "Lucky")
                self.assertEqual((w.current_rom_key,w.current_total), ("lucky",8))
                self.assertEqual(local_candidate(w), (str(self.lucky), hashlib.sha256(self.rom).hexdigest()))

    def test_identical_headers_switch_rechecks_samples_and_strips_copier_header(self):
        w = self.start("FXPAK Pro")
        w.previous_rom_path = self.resolve()
        self.assertEqual(w.previous_rom_path, str(self.lucky))
        w.current_hack_record = w.hack_catalog[0]
        w.current_amk_identity = (12,42,3)
        self.bridge.rom = cartridge(7)
        w._rom_probe.recheck_at = 0
        self.assertIsNone(w.get_loaded_rom_path(self.bridge))
        self.assertIsNone(w.current_amk_identity)
        self.assertIsNone(local_candidate(w))
        w.previous_rom_path = self.resolve()
        self.assertEqual(w.previous_rom_path, str(self.other))
        self.assertEqual(local_candidate(w), (str(self.other),hashlib.sha256(self.other.read_bytes()).hexdigest()))

    def test_inflight_result_cannot_overwrite_game_switched_during_scan(self):
        w = self.start("RetroArch")
        self.assertIsNone(w.get_loaded_rom_path(self.bridge))
        w._rom_probe.result.result(timeout=2)
        self.bridge.rom = cartridge(7)
        self.assertEqual(self.resolve(), str(self.other))

    def test_distinct_revision_with_identical_probes_is_ambiguous(self):
        w = self.start("FXPAK Pro")
        (self.root / "Different.sfc").write_bytes(self.rom[:-1]+b"z")
        w._run_connection(w.database)
        self.assertEqual(w.current_hack_title, "Unidentified game")
        self.assertIsNone(w.current_rom_key)
        self.assertIsNone(local_candidate(w))

    def test_direct_filename_supersedes_pending_lookup(self):
        w = self.start("FXPAK Pro")
        self.assertIsNone(w.get_loaded_rom_path(self.bridge))
        # The filename cancels the lookup asynchronously. Wait for its open
        # index handle to close before TemporaryDirectory cleans up on Windows.
        self.addCleanup(w._rom_probe.result.result, timeout=3)
        self.bridge.info = ["/All_Hacks/Other Game.sfc"]
        self.assertEqual(self.resolve(), self.bridge.info[0])
        self.assertIsNone(w.verified_live_rom)
        self.assertFalse(w.live_rom_music_blocked)

    def test_fxpak_menu_and_retroarch_contentless_are_not_the_previous_rom(self):
        self.start("FXPAK Pro")
        self.bridge.info = ["/sd2snes/menu.bin"]
        self.assertEqual(self.resolve(), "")
        self.bridge.info = ["/All_Hacks/Previous.sfc"]
        w = self.start("RetroArch")
        w.get_retroarch_network_status.return_value = "GET_STATUS CONTENTLESS"
        self.assertEqual(self.resolve(), "")

    def test_wram_does_not_prove_the_last_played_game(self):
        self.bridge.info = ["NO_ROM_READ"]
        for platform in ("RetroArch", "FXPAK Pro"):
            w = self.start(platform)
            self.assertEqual(self.resolve(), "memory://Unidentified game.sfc")
            w.notify_catalog_launch(w.hack_catalog[0], "Lucky.sfc")
            w.process_commands()
            self.assertEqual(self.resolve(), "Lucky.sfc")
            with patch.object(w, "read_memory", side_effect=OSError):
                self.assertEqual(self.resolve(), "")
            self.assertEqual(self.resolve(), "memory://Unidentified game.sfc")

    def test_retroarch_filename_preserves_dots_commas_and_paused_state(self):
        w = self.start("RetroArch")
        name = "Test, A.D.D. World"
        file = self.root / (name + ".smc")
        file.write_bytes(self.other.read_bytes())
        for state in ("PLAYING", "PAUSED"):
            status = f"GET_STATUS {state} snes,{name},crc32={zlib.crc32(cartridge(7)):08X}"
            w.get_retroarch_network_status.return_value = status
            self.assertEqual(self.resolve(), name)
            self.assertEqual(tracker.clean_rom_filename(name), name)
            self.assertEqual(tracker.TrackerApp._retroarch_status_content_key(status), tracker.normalize_title(name))
            self.assertEqual(w.verified_live_rom[2], str(file))
        self.assertFalse(self.bridge.reads)

    def test_retroarch_crc_mismatch_skips_wrong_music_and_fresh_crc_recovers(self):
        w = self.start("RetroArch")
        w.get_retroarch_network_status.return_value = "GET_STATUS PLAYING snes,Lucky,crc32=00000001"
        w.previous_rom_path = self.resolve()
        w.current_hack_record = dict(w.hack_catalog[0], local_rom_path=str(self.lucky))
        self.assertEqual(w.previous_rom_path, "Lucky")
        self.assertIsNone(local_candidate(w))
        w.get_retroarch_network_status.return_value = f"GET_STATUS PLAYING snes,Lucky,crc32={zlib.crc32(self.rom):08x}"
        self.assertEqual(self.resolve(), "Lucky")
        self.assertEqual(local_candidate(w)[0], str(self.lucky))
        old = w.verified_live_rom
        w.get_retroarch_network_status.return_value = ""
        self.assertIsNone(w.get_loaded_rom_path(self.bridge))
        self.assertEqual(w.verified_live_rom, old)

    def test_generic_retroarch_status_still_uses_cartridge_data(self):
        w = self.start("RetroArch")
        w.get_retroarch_network_status.return_value = (
            f"GET_STATUS PLAYING snes,SUPER MARIOWORLD,crc32={zlib.crc32(self.rom):08X}")
        self.assertEqual(self.resolve(), str(self.lucky))

    def test_library_change_discards_pending_match(self):
        w = self.start("FXPAK Pro")
        self.assertIsNone(w.get_loaded_rom_path(self.bridge))
        w._rom_probe.result.result(timeout=2)
        w.config["platform_rom_library_folder"] = ""
        self.assertEqual(self.resolve(), "memory://Unidentified game.sfc")
        self.assertIsNone(w.verified_live_rom)

    def test_fast_polls_do_not_repeat_library_lookup_or_read_extra_banks(self):
        w = self.start("FXPAK Pro")
        self.assertEqual(self.resolve(), str(self.lucky))
        probe = w._rom_probe
        self.bridge.reads.clear()
        for _ in range(8):
            self.assertEqual(w.get_loaded_rom_path(self.bridge), str(self.lucky))
        self.assertIs(probe, w._rom_probe)
        self.assertEqual(set(self.bridge.reads), {0x7FC0,0xFFC0,0x40FFC0})

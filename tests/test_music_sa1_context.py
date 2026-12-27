"""SA-1 music uses independent BW-RAM snapshots, never the timer socket."""
from concurrent.futures import wait
import json
import queue
import threading
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_legacy_music import LegacyMusic
from smw_music_stock_variants import SA1Stock


class Bridge:
    def __init__(self, memory):
        self.memory = memory
        self.requests = []
        self.closed = threading.Event()
        self.fail = False
        self.before_response = None

    def send(self, message):
        self.requests.append(json.loads(message))

    def recv(self):
        address, size = self.requests[-1]["Operands"]
        if self.before_response:
            self.before_response(address)
        if self.fail:
            return b""
        if address == "F6A200":
            return b"\x2b"
        pos = int(address, 16) - 0xe00000
        return bytes(self.memory[pos:pos+int(size, 16)])

    def close(self, timeout):
        self.closed.set()


class MusicSA1ContextTests(unittest.TestCase):
    def setUp(self):
        w = self.worker = tracker.TrackerWorker({}, queue.Queue())
        w.music_sa1 = w.amk_tracking_enabled = True
        bank = SA1Stock(bytes((2, 3, 4, 6, 7, 9, 5)))
        w.original_music_map = bank.submaps
        w.original_music_title = bank.title_slot
        w.amk_song_slots = bank.level_slots
        w.read_memory = Mock(side_effect=AssertionError("timer socket used"))
        self.raw = dict(mode=tracker.LEVEL_MODE, level_number=0x102, translevel=8,
                        player_state=9, music_track=2, music_submap=1, level_end_timer=1)
        ram = self.ram = bytearray(0x2000)
        ram[0x100] = tracker.LEVEL_MODE
        ram[0x10b:0x10d] = (0x105).to_bytes(2, "little")
        ram[0x13bf] = 3
        ram[0xdda] = 6
        self.connections = []

        def connect(url, timeout):
            bridge = Bridge(self.ram)
            self.connections.append(bridge)
            return bridge

        self.enterContext(patch.object(tracker.websocket, "create_connection", side_effect=connect))
        self.addCleanup(w._stop_amk_reader)

    def tick(self, device="Device A"):
        w = self.worker
        if w._amk_reader and w._amk_reader.pending:
            w._amk_reader.pending.result(timeout=2)
        if w._sa1_music_reader:
            w._sa1_music_reader.next_read = 0
        w._poll_amk_slot(self.raw, device)
        reader = w._sa1_music_reader
        self.assertIsNotNone(reader)
        self.assertIsNotNone(reader.sample)
        self.assertFalse(wait([reader.sample], timeout=2).not_done)
        w._poll_amk_slot(self.raw, device)
        return w.current_amk_identity

    def test_context_selection_and_goal_leave_timer_fields_unchanged(self):
        original = self.raw.copy()
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (6, 0x105, 3))
        self.ram[0x1493] = 1
        self.assertIsNone(self.tick())
        self.ram[0x1493] = 0
        self.assertIsNone(self.tick())
        self.ram[0x100] = tracker.OVERWORLD_MODE
        self.ram[0xdb3] = 1
        self.ram[0x1f11:0x1f13] = bytes((1, 5))
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (9, *tracker.AMK_OVERWORLD_CONTEXT))
        self.ram[0x100] = 7
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (1, *tracker.AMK_TITLE_CONTEXT))
        self.assertEqual(self.raw, original)
        self.worker.read_memory.assert_not_called()
        self.assertEqual(len(self.connections), 1)
        for request in self.connections[0].requests:
            self.assertIn(request["Opcode"], ("Name", "Attach", "GetAddress"))
            if request["Opcode"] == "GetAddress":
                self.assertTrue(request["Operands"][0].startswith("E0"))

    def test_independent_amk_slot_reader_uses_confirmed_sa1_room(self):
        w = self.worker
        w.original_music_map = None
        w.legacy_music = LegacyMusic({43: ("a"*64,)}, "F6A200")
        w.amk_song_slots = w.legacy_music.level_slots
        self.assertIsNone(self.tick())
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (43, 0x105, 3))
        self.assertEqual(len(self.connections), 2)
        self.assertEqual(self.connections[1].requests[-1]["Operands"], ["F6A200", "1"])
        self.assertIsNone(w._amk_reader)
        self.ram[0x10b] = 8
        self.assertIsNone(self.tick())

    def test_invalid_and_torn_context_never_confirms_a_stale_song(self):
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (6, 0x105, 3))
        bridge = self.connections[0]

        def change(address):
            if address == "E00DB3":
                self.ram[0x10b] += 1

        bridge.before_response = change
        self.assertIsNone(self.tick())
        self.assertIsNone(self.tick())
        bridge.before_response = None
        self.ram[0x10c] = 2
        self.assertIsNone(self.tick())
        self.ram[0x100] = tracker.OVERWORLD_MODE
        self.ram[0xdb3] = 255
        self.assertIsNone(self.tick())
        self.assertIsNone(self.tick())
        self.assertFalse(self.worker._amk_unavailable)

    def test_read_error_retries_without_falling_back_to_wram(self):
        w = self.worker
        self.tick()
        self.tick()
        self.connections[0].fail = True
        self.assertIsNone(self.tick())
        self.assertTrue(w._amk_unavailable)
        self.assertIsNone(w._sa1_music_reader)
        w._poll_amk_slot(self.raw, "Device A")
        self.assertEqual(len(self.connections), 1)
        w._amk_retry_at = 1
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (6, 0x105, 3))
        self.assertEqual(len(self.connections), 2)

    def test_driver_game_and_device_switches_discard_pending_state(self):
        w = self.worker
        self.tick()
        self.assertIsNone(self.tick("Device B"))
        self.assertTrue(self.connections[0].closed.wait(2))
        w.current_rom_key = "other"
        self.assertIsNone(self.tick("Device B"))
        self.assertTrue(self.connections[1].closed.wait(2))
        self.assertEqual(self.tick("Device B"), (6, 0x105, 3))
        w.music_sa1 = False
        w._poll_amk_slot(self.raw, "Device B")
        self.assertIsNone(w._sa1_music_reader)
        self.assertIsNone(w.current_amk_identity)
        self.assertTrue(self.connections[2].closed.wait(2))

    def test_inflight_read_does_not_block_or_survive_disable(self):
        w = self.worker
        self.tick()
        bridge = self.connections[0]
        started, resume = threading.Event(), threading.Event()
        self.addCleanup(resume.set)

        def pause(address):
            started.set()
            resume.wait(2)

        bridge.before_response = pause
        w._sa1_music_reader.next_read = 0
        w._poll_amk_slot(self.raw, "Device A")
        self.assertTrue(started.wait(2))
        count = len(bridge.requests)
        w.amk_tracking_enabled = False
        w._poll_amk_slot(self.raw, "Device A")
        self.assertIsNone(w._sa1_music_reader)
        self.assertIsNone(w.current_amk_identity)
        resume.set()
        self.assertTrue(bridge.closed.wait(2))
        self.assertEqual(len(bridge.requests), count)
        self.assertIsNone(w.current_amk_identity)

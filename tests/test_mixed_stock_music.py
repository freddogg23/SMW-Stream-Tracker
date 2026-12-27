"""Verified original banks with some nonstandard overworld selectors."""
import queue
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_music as music
import smw_stock_music as stock


SUBMAPS = bytes([2, 3, 25, 6, 7, 9, 26])
HOOKS = ((0x52, 0x55), (0xE8, 0x159), (0x1702, 0x1705), (0x1728, 0x1740),
         (0x20B3, 0x20B6), (0x20E38, 0x20E49), (0x25BF3, 0x25C02))


class MixedStockParserTests(unittest.TestCase):
    def setUp(self):
        rom = self.rom = bytearray(0x80000)
        rom[0x7FD5] = 0x20
        rom[0x20D8A:0x20D91] = rom[0x25BC8:0x25BCF] = SUBMAPS
        rom[0x16C3:0x16CB] = bytes.fromhex("20 0e 81 a9 01 8d fb 1d")
        for n, (start, end) in enumerate(HOOKS, 1):
            rom[start:end] = bytes([n]) * (end - start)
        # Only the unchanged synthetic bank and hook bytes pass verification.
        signatures = {
            bytes(0x770DB - 0x70000):
                "5e28ea2b4324abf486af24249cee644045937f5da352bab7ba29521f74d1b09b",
            b"".join(rom[start:end] for start, end in HOOKS):
                "0c850a410013b2e51576fa422f76dc4cec8c0f001dedca58993d73c7329ffd90",
        }
        hasher = self.enterContext(patch.object(stock, "hashlib"))
        hasher.sha256.side_effect = lambda data: Mock(
            **{"hexdigest.return_value": signatures.get(bytes(data), "0" * 64)})

    def test_unknown_submaps_do_not_hide_known_songs(self):
        bank = stock.original_music(bytes(self.rom))
        self.assertIsInstance(bank, stock.OriginalMusic)
        self.assertEqual(bank.title_slot, 1)
        self.assertEqual(bank.resolve(6, False)["title"], "Super Mario World - Cave")
        self.assertEqual(bank.resolve(6, True)["title"], "Super Mario World - Forest of Illusion")
        for slot in (25, 26):
            self.assertIsNone(bank.resolve(slot, True))

    def test_bank_hooks_and_both_selector_tables_remain_mandatory(self):
        self.assertIsNotNone(stock.original_music(bytes(self.rom)))
        for pos in (0x70000, 0x770DA, 0x20D8C, 0x25BCE, *(start for start, _ in HOOKS)):
            with self.subTest(offset=hex(pos)):
                changed = self.rom.copy()
                changed[pos] ^= 1
                self.assertIsNone(stock.original_music(bytes(changed)))


class MixedStockWorkerTests(unittest.TestCase):
    def setUp(self):
        worker = self.worker = tracker.TrackerWorker({}, queue.Queue())
        worker.previous_rom_path = "test.sfc"
        worker.current_hack_record = {"title": "Test", "local_rom_path": "C:/Games/test.sfc"}
        self.addCleanup(worker._stop_amk_reader)
        self.connect = self.enterContext(patch.object(tracker.websocket, "create_connection"))
        self.game = music.GameMusic()
        bank = stock.OriginalMusic(SUBMAPS, title_slot=1)
        self.game.inbox.put((music._context(worker), ("a" * 64, bank), {"online": True}, ""))
        self.assertIsNone(self.game.tick(worker))

    def sample(self, mode, submap=0):
        # Keep the WRAM track byte identical across submaps to ensure an
        # unknown destination cannot inherit the previous submap's result.
        raw = dict(mode=mode, level_number=0x105, translevel=3, music_track=6, music_submap=submap)
        self.worker._poll_amk_slot(raw, "mock")
        return self.worker.current_amk_identity

    def test_each_unknown_map_has_its_own_visit_and_no_stock_label(self):
        sessions = []
        for submap, slot, title in ((0, 2, "Overworld"), (2, 0, None), (6, 0, None),
                                    (3, 6, "Forest of Illusion")):
            with self.subTest(submap=submap):
                self.assertIsNone(self.sample(tracker.OVERWORLD_MODE, submap))
                self.assertFalse(self.game.current(self.worker))
                expected = (slot, *music.AMK_OVERWORLD_CONTEXT)
                self.assertEqual(self.sample(tracker.OVERWORLD_MODE, submap), expected)
                state = self.game.tick(self.worker)
                self.assertTrue(state["overworld"])
                if title:
                    self.assertEqual(state["song"]["title"], "Super Mario World - " + title)
                else:
                    self.assertIsNone(state["song"])
                    self.assertFalse(self.game.current(self.worker))
                    session = self.worker.amk_map_session
                    self.assertTrue(session)
                    self.assertEqual(self.sample(tracker.OVERWORLD_MODE, submap), expected)
                    self.assertEqual(self.worker.amk_map_session, session)
                    sessions.append(session)
        self.assertEqual(len(set(sessions)), 2)
        self.connect.assert_not_called()

    def test_title_and_level_remain_directly_readable(self):
        self.assertIsNone(self.sample(7))
        self.assertEqual(self.sample(7), (1, *music.AMK_TITLE_CONTEXT))
        self.assertEqual(self.game.tick(self.worker)["song"]["title"], "Super Mario World - Title")
        self.assertIsNone(self.sample(tracker.LEVEL_MODE))
        self.assertEqual(self.sample(tracker.LEVEL_MODE), (6, 0x105, 3))
        self.assertEqual(self.game.tick(self.worker)["song"]["title"], "Super Mario World - Cave")
        self.connect.assert_not_called()

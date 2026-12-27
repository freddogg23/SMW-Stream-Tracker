"""Verify driver selection, live music, matching and fallback together."""
import hashlib
import json
import queue
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_music as music
from smw_game_audio import GameAudio, MEMORY
from smw_legacy_music import LegacyMusic
from smw_music_am4 import AM4Songs
from smw_music_amm import STOCK_BY_DIGEST
from smw_music_carol import CarolSongs
from smw_shared_music import sequence_key
from tests import test_game_audio, test_game_music, test_music_am4, test_music_amm


def result(title, sid):
    return dict(title=title, submission_id=str(sid), submission_url=music.details_url(sid))


class LegacyDriverTests(unittest.TestCase):
    def setUp(self):
        w = self.w = tracker.TrackerWorker({}, queue.Queue())
        self.addCleanup(w._stop_amk_reader)
        w.previous_rom_path = "Music.sfc"
        w.current_hack_record = {"title": "Music", "local_rom_path": "C:/Games/Music.sfc"}
        self.game = music.GameMusic()
        self.connect = self.enterContext(patch.object(tracker.websocket, "create_connection"))
        self.bridge = self.connect.return_value

    def load(self, parsed, catalog):
        self.game.inbox.put((music._context(self.w), parsed, catalog, ""))
        self.game.tick(self.w)

    def poll(self, track, mode=tracker.LEVEL_MODE, room=0x105, submap=0, **kw):
        reader = self.w._amk_reader
        if reader and reader.pending:
            reader.pending.result(timeout=2)
        self.w._poll_amk_slot(dict(mode=mode, music_track=track, music_submap=submap,
                                   level_number=room, translevel=3, **kw), "Test bridge")
        return self.game.tick(self.w)

    def read_slot(self, slot, track, address, **kw):
        self.bridge.recv.return_value = bytes([slot])
        self.assertIsNone(self.poll(track, **kw))
        self.assertIsNone(self.poll(track, **kw))
        state = self.poll(track, **kw)
        requests = [json.loads(c.args[0]) for c in self.bridge.send.call_args_list]
        self.assertEqual([r["Operands"] for r in requests if r["Opcode"] == "GetAddress"][-2:],
                         [[address, "1"], [address, "1"]])
        return state

    def test_amk_format_one_preserves_rom_identity_and_requires_valid_loader(self):
        rom = bytearray(test_game_music.rom_data())
        rom[0x70004] = 1
        parsed = music.read_rom(bytes(512) + rom)
        self.assertEqual(parsed[0], hashlib.sha256(rom).hexdigest())
        self.load(parsed, test_game_music.catalog("123"))
        self.assertEqual(self.read_slot(10, 2, tracker.AMK_SLOT_ADDRESS)["song"]["title"], "Test music")
        for address in (0x70004, 0x70060, 0x70FF8, 0x70FFF):
            damaged = rom.copy()
            damaged[address] ^= 2
            with self.assertRaises(music.UnsupportedMusicDriver):
                music.read_rom(bytes(damaged))

    def test_hfd_and_romi_confirm_shadow_not_folded_upload_and_hold_through_death(self):
        for hfd, track, address in ((True, 0x21, "F6A200"), (False, 0x24, "F5C100")):
            with self.subTest(hfd=hfd):
                parsed = music.read_rom(bytes(test_music_am4.image(hfd)))
                layout = parsed[1]
                self.assertIsInstance(layout, LegacyMusic)
                self.load(parsed, {layout.songs[0x27][0]: result("Level", 111),
                                   layout.map_songs[11][0]: result("Map", 222)})
                state = self.read_slot(0x27, track, address)
                self.assertEqual(state["slot"], 0x27)
                self.assertEqual(state["song"]["title"], "Level")
                before = self.bridge.recv.call_count
                self.poll(9, player_state=9)
                self.assertEqual(self.poll(track)["song"]["title"], "Level")
                self.assertIsNone(self.poll(track, level_end_timer=1))
                for mode in (tracker.OVERWORLD_MODE, 7):
                    self.assertIsNone(self.poll(0, mode, submap=2))
                    self.assertEqual(self.poll(0, mode, submap=2)["song"]["title"], "Map")
                self.assertEqual(self.bridge.recv.call_count, before)
                self.poll(0, mode=0)

    def test_carol_room_selection_and_unknown_room_avoid_false_match(self):
        bank = CarolSongs("", True)
        bank[0x28] = ("a"*64,)
        bank.room_slots[0x105] = 0x28
        self.load(("e"*64, LegacyMusic(bank, "", {}, b"")), {"a"*64: result("Known", 11)})
        self.assertIsNone(self.poll(0))
        self.assertEqual(self.poll(0)["song"]["title"], "Known")
        self.assertIsNone(self.poll(0, room=0x106))
        new = self.poll(0, room=0x106)
        self.assertEqual(new["slot"], 0)
        self.assertIsNone(new["song"])
        self.assertTrue(self.game.uses_audio_only(self.w.current_amk_identity))
        self.connect.assert_not_called()

    def test_amm_uses_verified_register_in_all_three_contexts(self):
        parsed = music.read_rom(bytes(test_music_amm.amm_rom(0x7E0F5E)))
        self.load(parsed, {parsed[1].songs[44][0]: result("Custom", 55)})
        for mode in (7, tracker.OVERWORLD_MODE, tracker.LEVEL_MODE):
            with self.subTest(mode=mode):
                self.assertEqual(self.read_slot(44, 2, "F50F5E", mode=mode)["song"]["title"], "Custom")

    def test_amm_stock_match_uses_digest_not_slot_number(self):
        digest = next(k for k, title in STOCK_BY_DIGEST.items() if title == "Cave")
        layout = LegacyMusic({70: (digest, digest), 6: ("c"*64,)}, "F5C100")
        self.assertEqual(layout.stock(70, False)["title"], "Super Mario World - Cave")
        self.assertFalse(layout.stock(6, False))

    def test_mismatched_playback_number_falls_back_for_this_visit(self):
        parsed = music.read_rom(bytes(test_music_am4.image(True)))
        self.load(parsed, {parsed[1].songs[0x27][0]: result("Other track", 111)})
        state = self.read_slot(0x27, 0x24, "F6A200")
        self.assertEqual(state["slot"], 0)
        self.assertIsNone(state["song"])
        self.assertTrue(self.game.uses_audio_only(self.w.current_amk_identity))


class LegacyAudioTests(unittest.TestCase):
    patched = test_game_audio.GameAudioTests.patched
    start = test_game_audio.GameAudioTests.start
    scan = test_game_audio.GameAudioTests.scan
    finish = test_game_audio.GameAudioTests.finish

    def setUp(self):
        test_game_audio.GameAudioTests.setUp(self)
        self.bank = AM4Songs("F5C100", 0, 0x21)
        self.bank[75] = ("e"*64, "e"*64)
        self.game.slots = LegacyMusic(self.bank, "F5C100", {75: ("c"*64, "c"*64)}, b"K", 75)
        self.worker.amk_area_generation = 1
        self.worker.amk_death_generation = 0
        self.app.live_music.tick()

    def test_saved_and_shared_results_cannot_cross_banks(self):
        self.audio.shared = Mock(pending=None)
        self.audio.shared.answer.return_value = None
        level = self.worker.current_amk_identity
        title = (75, *music.AMK_TITLE_CONTEXT)
        overworld = (75, *music.AMK_OVERWORLD_CONTEXT)
        self.assertNotEqual(self.audio._sequence(level), self.audio._sequence(title))
        self.assertEqual(self.audio._sequence(overworld), sequence_key(("c"*64,)))
        self.assertEqual(self.audio.key(title), self.audio.key(overworld))
        self.assertNotEqual(self.audio.key(level), self.audio.key(title))
        self.app.config[MEMORY] = {self.audio.key(title): test_game_audio.MATCH}
        audio = GameAudio(self.app, self.game, Mock())
        self.assertIsNone(audio.recalled(level))
        self.assertEqual(audio.recalled(overworld)["title"], test_game_audio.MATCH["title"])

    def test_unknown_id_has_no_durable_key_and_audio_expires_on_departure(self):
        self.worker.current_amk_identity = (0, 257, 3)
        self.assertFalse(self.audio.key(self.worker.current_amk_identity))
        self.assertIn("|audio|", self.app._current_tracker_music_context_key())
        self.start()
        self.finish()
        self.assertEqual(self.game.current(self.worker)["title"], test_game_audio.MATCH["title"])
        self.save.assert_not_called()
        self.worker.amk_area_generation += 1
        self.assertFalse(self.game.current(self.worker))

    def test_community_answer_precedes_listening_for_unmatched_legacy_slot(self):
        self.audio.shared = Mock(pending=None)
        self.audio.shared.answer.return_value = dict(test_game_audio.MATCH, track_key="7"*64)
        for _ in range(4):
            self.audio.since -= 2
            self.app.live_music.tick()
        self.assertEqual(self.app.live_music.state["song"]["title"], test_game_audio.MATCH["title"])
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()

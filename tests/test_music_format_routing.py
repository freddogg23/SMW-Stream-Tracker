"""Verify new layout readers reach the right live identity and lookup."""
import queue
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_music as gm
from smw_game_audio import GameAudio, MEMORY
from smw_legacy_music import LegacyMusic
from smw_music_am4 import AM4Songs
from smw_music_carol import CarolSongs
from smw_music_live_ui import _now_playing, _submission_link
from smw_music_stock_variants import AlternateSubmaps, EditedTitle
from tests import test_music_amk_variants as variants, test_music_banks as banks


class MusicRoutingTests(unittest.TestCase):
    def setUp(self):
        self.worker = tracker.TrackerWorker({}, queue.Queue())
        self.addCleanup(self.worker._stop_amk_reader)
        self.worker.previous_rom_path = "test.sfc"
        self.worker.current_hack_record = {"title": "Test", "local_rom_path": "C:/Games/test.sfc"}
        self.game = gm.GameMusic()
        self.connect = self.enterContext(patch.object(tracker.websocket, "create_connection"))

    def load(self, layout, catalog=None):
        self.game.inbox.put((gm._context(self.worker), ("a" * 64, layout), catalog or {"test": None}, ""))
        self.game.tick(self.worker)

    def poll(self, mode, **extra):
        raw = dict(mode=mode, translevel=2, level_number=3, music_track=1, music_submap=0)
        raw.update(extra)
        self.worker._poll_amk_slot(raw, "bridge")
        return self.game.tick(self.worker)

    def test_separate_title_level_map_keys_and_live_matches(self):
        rom = banks._rom()
        bank = banks._read(rom)
        with patch("smw_legacy_music.read_fixed", return_value=bank):
            _, layout = gm.read_rom(bytes(512) + rom)
        catalog = {b[1][0]: dict(title=t, submission_id=str(i))
                   for i, (b, t) in enumerate(((bank, "Level"), (bank.map_songs, "Map"),
                                              (bank.title_songs, "Title")), 1)}
        self.load(layout, catalog)
        app = SimpleNamespace(config={}, worker=self.worker, music_index_details={})
        audio = GameAudio(app, self.game, lambda: None)
        for mode, name, suffix in ((7, "Title", "title:01"), (tracker.OVERWORLD_MODE, "Map", "map:01"),
                                   (tracker.LEVEL_MODE, "Level", "01")):
            self.assertIsNone(self.poll(mode))
            state = self.poll(mode)
            self.assertEqual(state["song"]["title"], name)
            key = audio.key(self.worker.current_amk_identity)
            self.assertEqual(key, "a" * 64 + ":" + suffix)
            self.assertEqual(self.game.current(self.worker)["title"], name)
        app.config[MEMORY] = {"a" * 64 + ":title:01": dict(title="Remembered", submission_id="123")}
        self.assertIn("a" * 64 + ":title:01", GameAudio(app, self.game, lambda: None).matches)
        self.connect.assert_not_called()

    def test_reused_title_bank_keeps_its_own_existing_key(self):
        for call, prefix in ((0x48, ""), (0x0e, "map:")):
            rom = banks._rom()
            rom[0x16C4] = call
            with patch("smw_legacy_music.read_fixed", return_value=banks._read(rom)):
                self.load(gm.read_rom(bytes(rom))[1])
            audio = GameAudio(SimpleNamespace(config={}), self.game, lambda: None)
            self.assertEqual(audio.key((1, *gm.AMK_TITLE_CONTEXT)), "a" * 64 + ":" + prefix + "01")

    def test_pokey_overworld_uses_map_selector_even_when_track_is_zero(self):
        target, sid = gm._ROCK_STAR_SELECT
        score = "7f553e4545ca266cd60853cba116530458d6bb3dd95945b2432f5dbc5b81fe80"
        maps = {0x11: ("raw", "relative", "volume", score),
                0x13: ("title",), 0x15: ("other",)}
        layout = LegacyMusic(CarolSongs("", True), "", maps, bytes([21, 17, 4, 6, 7, 9, 5]), 19)
        ref = dict(title="Rock Star Select", submission_id=sid, author="Different port")
        self.load(layout, {target: ref, "title": dict(title="Chai Kingdom", submission_id="7147"),
                           "other": dict(title="Main Overworld Map", submission_id="8043")})
        app = SimpleNamespace(config={}, worker=self.worker, music_index_details={})
        audio = GameAudio(app, self.game, lambda: None)
        for mode, submap, name in ((7, 1, "Chai Kingdom"),
                                   (tracker.OVERWORLD_MODE, 1, "Rock Star Select"),
                                   (tracker.OVERWORLD_MODE, 0, "Main Overworld Map"),
                                   (tracker.OVERWORLD_MODE, 1, "Rock Star Select")):
            self.poll(mode, music_submap=submap, music_track=0)
            state = self.poll(mode, music_submap=submap, music_track=0)
            self.assertEqual(state["song"]["title"], name)
            self.assertEqual(audio.tick(state), "")
        current = self.game.current(self.worker)
        self.assertEqual(current["submission_url"], gm.details_url("25958"))
        self.assertNotIn("author", current)
        self.assertEqual(ref["author"], "Different port")
        self.connect.assert_not_called()

    def test_arrangement_needs_a_verified_reference_and_never_masks_ambiguity(self):
        target, sid = gm._ROCK_STAR_SELECT
        ref = dict(title="Rock Star Select", submission_id=sid)
        exact = dict(title="Exact port", submission_id="123")
        for score in ("7f553e4545ca266cd60853cba116530458d6bb3dd95945b2432f5dbc5b81fe80",
                      "1b58723404c87632784280642d875498b5f388b4bb5a37d809bbca2f6f026582"):
            keys = ("raw", "relative", score)
            self.assertEqual(gm.lookup(keys, {target: ref})["submission_id"], "25958")
            self.assertIs(gm.lookup(keys, {target: ref, "raw": exact}), exact)
            for catalog in ({}, {target: None}, {target: exact}, {target: ref, "relative": None}):
                self.assertIsNone(gm.lookup(keys, catalog))
        self.assertIsNone(gm.lookup(("an unrelated slot 11",), {target: ref}))

    def test_all_additional_loader_types_require_their_own_selector(self):
        for kind, addr in (("hirom", "F52000"), ("tag", "F5F400"), ("amn", "F6B000"),
                           ("sa1", "F6B000"), ("fixed", "F6B000"), ("untagged", "F6B000")):
            rom = variants._fixture(kind)
            for i in range(4):
                # Keep the inert test payload above the minimum fingerprint length.
                rom[0x80000 + i*256 + 83 + (2 if kind == "amn" else 0)] = 1
            _, layout = gm.read_rom(bytes(rom))
            self.load(layout)
            self.assertEqual(layout.slot_address, addr)
            self.assertEqual(self.worker.music_sa1, kind in ("sa1", "amn"))
            self.assertTrue(self.game.sequence((1, 3, 2)))
            self.assertEqual(layout.select(99, 1, 3, False), 0)

    def test_modified_map_cue_does_not_hide_intact_title_or_inherit_its_stock_name(self):
        songs = AM4Songs("F5C100", 3, 0x21)
        songs.stock_map_slots = gm.OriginalMusic.map_slots - {8}
        layout = LegacyMusic(songs, songs.slot_address, {}, bytes((2, 8)), 1, stock_map=True)
        self.load(layout)
        for mode, submap, name in ((7, 0, "Title"), (tracker.OVERWORLD_MODE, 0, "Overworld"),
                                   (tracker.OVERWORLD_MODE, 1, None)):
            self.assertIsNone(self.poll(mode, music_submap=submap))
            state = self.poll(mode, music_submap=submap)
            if name:
                self.assertEqual(state["song"]["title"], "Super Mario World - " + name)
            else:
                self.assertEqual(state["slot"], 0)
                self.assertIsNone(state["song"])
                self.assertIsNone(layout.stock(8, True))

    def test_edited_title_and_map_only_allow_unnamed_visit(self):
        self.load(EditedTitle(bytes((9, 3)), 0))
        for mode in (7, tracker.OVERWORLD_MODE):
            self.assertIsNone(self.poll(mode))
            state = self.poll(mode)
            self.assertEqual(state["slot"], 0)
            self.assertIsNone(state["song"])
            self.assertTrue(self.game.uses_audio_only(self.worker.current_amk_identity))
        self.poll(tracker.OVERWORLD_MODE, music_submap=1)
        self.assertIn("Yoshi", self.poll(tracker.OVERWORLD_MODE, music_submap=1)["song"]["title"])
        self.connect.assert_not_called()

    def test_relocated_map_reads_active_player_without_extra_request(self):
        self.load(AlternateSubmaps(bytes((2, 3))))
        ram = bytearray(0x2000)
        ram[0x0db3] = ram[0x1fc3] = 1
        calls = []
        def read(ws, address, size):
            calls.append((address, size))
            start = int(address, 16) - 0xf50000
            return bytes(ram[start:start+size])
        self.worker.read_memory = read
        self.assertEqual(self.worker.read_game_state(None)["music_submap"], 1)
        self.assertEqual(len(calls), len(tracker.LIVE_STATE_WINDOWS) + 1)
        self.assertIn(("F51F00", 0xC4), calls)

    def test_video_requires_running_counter_and_has_no_synthetic_catalog_id(self):
        self.load(LegacyMusic({1: ()}, "", embedded=True))
        for frame in (0, 3, 3):
            self.assertIsNone(self.poll(0, stream_volume=127, stream_frame=frame))
        state = self.poll(0, stream_volume=127, stream_frame=4)
        self.assertIn("Rick Astley", _now_playing(state))
        self.assertFalse(_submission_link(state))
        self.assertFalse(self.game.sequence(self.worker.current_amk_identity))
        self.assertIsNone(self.poll(0, stream_volume=0, stream_frame=5))
        self.assertIsNone(self.poll(0, stream_volume=127, stream_frame=0x12d4))
        self.connect.assert_not_called()

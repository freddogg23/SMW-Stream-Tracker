from concurrent.futures import wait
import json
import queue
import threading
import unittest
from unittest import mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class LiveMusicSlotTests(unittest.TestCase):
    def setUp(self):
        self.worker = tracker.TrackerWorker({}, queue.Queue())
        self.raw = {
            "mode": tracker.LEVEL_MODE,
            "level_number": 0x105,
            "translevel": 3,
            "music_track": 0x44,
        }
        self.bridge = mock.Mock()
        self.bridge.recv.return_value = bytes([42])
        patcher = mock.patch.object(
            tracker.websocket, "create_connection", return_value=self.bridge
        )
        self.connect = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.worker._stop_amk_reader)

    def tick(self, **changes):
        # Synchronize the fake replies in the test only. The tracking
        # thread never waits for the optional connection.
        reader = self.worker._amk_reader
        if reader and reader.pending:
            self.assertFalse(wait([reader.pending], timeout=2).not_done)
        self.worker._poll_amk_slot(dict(self.raw, **changes), "Device A")
        return self.worker.current_amk_identity

    def test_disabled_by_default_and_main_snapshot_unchanged(self):
        self.tick()
        self.connect.assert_not_called()
        self.worker.amk_tracking_enabled = True
        self.tick()
        memory = bytearray(tracker.LIVE_STATE_SIZE)
        memory[0x0DDA] = 0x44
        calls = []

        def read(_ws, address, size):
            calls.append((address, size))
            offset = int(address, 16) - 0xF50000
            return bytes(memory[offset:offset + size])

        self.worker.read_memory = read
        self.assertEqual(self.worker.read_game_state(object())["music_track"], 0x44)
        self.assertEqual(calls, [*tracker.LIVE_STATE_WINDOWS, ("F50071", 1)])
        self.tick()
        requests = [json.loads(call.args[0]) for call in self.bridge.send.call_args_list]
        self.assertEqual(requests[1]["Operands"], ["Device A"])
        self.assertEqual(requests[2], {
            "Opcode": "GetAddress", "Space": "SNES", "Operands": ["F6B000", "1"]
        })

    def test_audio_only_holds_through_death_but_rechecks_doors_and_stops_at_goal(self):
        w = self.worker
        w.audio_only_music = w.amk_tracking_enabled = True
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (0, 0x105, 3))
        visit = w.amk_area_generation
        for flags in ({"player_state": 9}, {"mode": 0x10}, {"mode": 0x13},
                      {"player_state": 5, "pipe_timer": 10}, {}, {}):
            self.assertEqual(self.tick(**flags), (0, 0x105, 3))
        self.assertEqual(w.amk_area_generation, visit)
        self.assertEqual(w.amk_death_generation, 1)
        self.assertIsNone(self.tick(player_state=6))
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (0, 0x105, 3))
        self.assertEqual(w.amk_area_generation, visit + 1)
        self.assertIsNone(self.tick(level_number=0x106))
        self.assertEqual(self.tick(level_number=0x106), (0, 0x106, 3))
        self.assertIsNone(self.tick(level_end_timer=1))
        for _ in range(5):
            self.assertIsNone(self.tick())
        self.connect.assert_not_called()

    def test_audio_only_map_and_title_use_separate_visits_and_no_amk_reads(self):
        w = self.worker
        w.audio_only_music = w.amk_tracking_enabled = True
        title = min(tracker.TITLE_MUSIC_MODES)
        self.assertIsNone(self.tick(mode=title))
        self.assertEqual(self.tick(mode=title), (0, *tracker.AMK_TITLE_CONTEXT))
        self.assertTrue(w.amk_title_session)
        self.assertIsNone(self.tick(mode=tracker.OVERWORLD_MODE))
        self.assertEqual(self.tick(mode=tracker.OVERWORLD_MODE), (0, *tracker.AMK_OVERWORLD_CONTEXT))
        session = w.amk_map_session
        self.assertTrue(session)
        self.assertIsNone(self.tick(mode=tracker.OVERWORLD_MODE, music_track=8))
        self.assertEqual(self.tick(mode=tracker.OVERWORLD_MODE, music_track=8),
                         (0, *tracker.AMK_OVERWORLD_CONTEXT))
        self.assertNotEqual(session, w.amk_map_session)
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (0, 0x105, 3))
        self.connect.assert_not_called()

    def test_changed_byte_requires_two_new_samples(self):
        self.worker.amk_tracking_enabled = True
        self.bridge.recv.side_effect = [bytes([n]) for n in (42, 42, 9, 9, 9)]
        self.assertIsNone(self.tick())  # starts the first request
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertIsNone(self.tick())
        self.assertIsNone(self.worker.current_amk_slot)
        self.assertIsNone(self.worker.current_amk_room)
        self.assertIsNone(self.worker.current_amk_level)
        self.tick()
        self.assertEqual(self.worker.current_amk_slot, 9)
        self.assertEqual(self.worker.current_amk_room, 0x105)
        self.assertEqual(self.worker.current_amk_level, 3)

    def test_original_music_keeps_level_and_map_banks_separate(self):
        from smw_game_music import GameMusic, OriginalMusic, _context

        w = self.worker
        w.previous_rom_path = "test.sfc"
        w.current_hack_record = {"title": "Test", "local_rom_path": "C:/Games/test.sfc"}
        game = GameMusic()
        bank = OriginalMusic(bytes([2, 4, 7, 6, 5, 3, 9]))
        game.inbox.put((_context(w), ("f"*64, bank), {"online": True}, ""))
        self.assertIsNone(game.tick(w))
        self.assertIsNone(self.tick(music_track=2))
        self.assertEqual(self.tick(music_track=2), (2, 0x105, 3))
        self.assertEqual(game.tick(w)["song"]["title"], "Super Mario World - Here We Go!")
        self.assertEqual(self.tick(music_track=8), (2, 0x105, 3))
        self.assertIsNone(self.tick(level_end_timer=1))
        self.assertIsNone(game.tick(w))
        for submap, name in ((0, "Overworld"), (1, "Vanilla Dome")):
            flag = dict(mode=tracker.OVERWORLD_MODE, music_submap=submap)
            self.assertIsNone(self.tick(**flag))
            self.tick(**flag)
            state = game.tick(w)
            self.assertTrue(state["overworld"])
            self.assertEqual(state["song"], {"stock": True, "title": "Super Mario World - " + name})
        self.assertIsNone(self.tick(mode=tracker.OVERWORLD_MODE, music_submap=7))
        self.assertIsNone(self.tick(music_track=0xff))
        self.assertIsNone(game.tick(w))
        self.connect.assert_not_called()

    def test_original_music_uses_the_active_players_submap_without_extra_reads(self):
        w = self.worker
        w.original_music_map = bytes([2, 3, 4, 6, 7, 9, 5])
        ram = bytearray(tracker.LIVE_STATE_SIZE)
        ram[0x1f11:0x1f13] = bytes([1, 6])
        calls = []

        def read(_ws, address, size):
            calls.append((address, size))
            start = int(address, 16) - 0xF50000
            return bytes(ram[start:start + size])

        w.read_memory = read
        for player, expect in ((0, 1), (1, 6), (255, -1)):
            ram[0x0db3] = player
            calls.clear()
            self.assertEqual(w.read_game_state(object())["music_submap"], expect)
            self.assertEqual(calls, [*tracker.LIVE_STATE_WINDOWS, ("F50071", 1)])
        self.connect.assert_not_called()

    def test_title_uses_two_amk_samples_then_holds_through_demo_and_file_menus(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({42, 44})
        for mode in range(5):
            self.assertIsNone(self.tick(mode=mode))
        self.connect.assert_not_called()
        self.bridge.recv.side_effect = [bytes([n]) for n in (44, 42, 42, 44, 44)]
        for mode in (5, 6, 7):
            self.assertIsNone(self.tick(mode=mode))
        title = (42, *tracker.AMK_TITLE_CONTEXT)
        self.assertEqual(self.tick(mode=7), title)
        session = w.amk_title_session
        self.assertTrue(session)
        for mode in (7, 8, 9, 10):
            self.assertEqual(self.tick(mode=mode, level_end_timer=1, music_track=44,
                                       level_number=0xc7, translevel=1), title)
            self.assertEqual(w.amk_title_session, session)
            self.assertIsNone(w.current_amk_level)
            self.assertIsNone(w.current_amk_room)
            self.assertIsNone(w._amk_held_level)
        self.assertEqual(self.bridge.recv.call_count, 3)
        self.assertIsNone(w._amk_reader)
        self.assertIsNone(self.tick(mode=0x0b))
        self.assertEqual(w.amk_title_session, "")
        self.assertIsNone(self.tick(mode=tracker.OVERWORLD_MODE))
        self.assertIsNone(self.tick(mode=tracker.OVERWORLD_MODE))
        self.assertEqual(self.tick(mode=tracker.OVERWORLD_MODE), (44, *tracker.AMK_OVERWORLD_CONTEXT))

    def test_title_does_not_reuse_a_previous_level_or_pending_demo_read(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({42, 44})
        w.level_id = 3
        w.streamerbot_level_session_id = "old-level"
        for _ in range(3):
            self.tick()
        self.assertEqual(w.current_amk_slot, 42)
        self.bridge.recv.return_value = bytes([44])
        self.assertIsNone(self.tick(mode=7))
        self.assertIsNone(w.current_amk_identity)
        self.assertIsNone(self.tick(mode=7))
        self.bridge.recv.return_value = bytes([42])
        self.assertIsNone(self.tick())
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertEqual(w.amk_title_session, "")

    def test_title_skips_silence_global_cues_and_fade(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({44})
        for invalid in (0, 5, 255):
            self.bridge.recv.return_value = bytes([invalid])
            for _ in range(3):
                self.assertIsNone(self.tick(mode=7))
            self.assertIsNone(self.tick(mode=2))
        self.bridge.recv.return_value = bytes([44])
        self.assertIsNone(self.tick(mode=7))
        self.assertIsNone(self.tick(mode=7))
        self.assertEqual(self.tick(mode=7), (44, *tracker.AMK_TITLE_CONTEXT))
        self.assertIsNone(self.tick())
        self.assertEqual(w.amk_title_session, "")

    def test_original_title_uses_the_verified_selector_in_the_map_bank(self):
        from smw_game_music import GameMusic, OriginalMusic, _context

        w = self.worker
        w.previous_rom_path = "test.sfc"
        w.current_hack_record = {"title": "Test", "local_rom_path": "C:/Games/test.sfc"}
        for slot, name in ((1, "Title"), (7, "Valley of Bowser"), (0, None)):
            game = GameMusic()
            bank = OriginalMusic(bytes([2, 4, 7, 6, 5, 3, 9]), title_slot=slot)
            game.inbox.put((_context(w), ("f"*64, bank), {"online": True}, ""))
            self.assertIsNone(game.tick(w))
            self.assertIsNone(self.tick(mode=7, music_track=5, music_submap=0))
            identity = self.tick(mode=7, music_track=5, music_submap=0)
            if name:
                self.assertEqual(identity, (slot, *tracker.AMK_TITLE_CONTEXT))
                state = game.tick(w)
                self.assertTrue(state["title_screen"])
                self.assertEqual((state["level"], state["room"]), (0, 0))
                self.assertEqual(state["song"], {"stock": True, "title": "Super Mario World - " + name})
            else:
                self.assertIsNone(identity)
                self.assertIsNone(game.tick(w))
            self.assertIsNone(self.tick(mode=0x0b))
        self.connect.assert_not_called()

    def test_room_holds_through_pauses_and_jingles_then_releases_at_goal(self):
        self.worker.amk_tracking_enabled = True
        self.worker.amk_song_slots = frozenset({42, 44})
        self.tick()
        self.tick()
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertIsNone(self.worker._amk_reader)
        self.bridge.recv.return_value = bytes([44])
        for change in ({"paused": 1}, {"sprite_lock": 1}, {"player_state": 9},
                       {"pipe_action": 1}, {"music_track": 44}):
            self.assertEqual(self.tick(**change), (42, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 2)
        self.assertIsNone(self.tick(level_end_timer=0xff))
        self.assertIsNone(self.tick(level_end_timer=1))
        self.assertIsNone(self.tick(mode=0x15))
        self.assertIsNone(self.tick(mode=0x12))
        self.assertIsNone(self.tick(level_end_timer=0))
        self.assertEqual(self.bridge.recv.call_count, 2)
        self.assertIsNone(self.tick(translevel=4))
        self.assertIsNone(self.tick(translevel=4))
        self.assertEqual(self.tick(translevel=4), (44, 0x105, 4))
        self.assertEqual(self.bridge.recv.call_count, 4)

    def hold_level_song(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({42, 44})
        w.level_id = 3
        w.streamerbot_level_session_id = "active"
        self.tick()
        self.tick()
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.bridge.recv.return_value = bytes([44])
        return w

    def test_death_fades_and_rapid_respawns_keep_song_until_real_door(self):
        w = self.hold_level_song()
        generation = w.amk_area_generation
        for fade in ((), (0x15, 0x10, 0x12, 0x13), (0x12,)):
            for changes in ({"player_state": 9, "sprite_lock": 1}, {"player_state": 9},
                            *({"mode": mode} for mode in fade), {"sprite_lock": 1}):
                self.assertEqual(self.tick(**changes), (42, 0x105, 3))
                self.assertTrue(w.amk_respawning)
            self.assertEqual(self.tick(), (42, 0x105, 3))
            self.assertFalse(w.amk_respawning)
            self.assertEqual(w.amk_area_generation, generation)
            self.assertIsNone(w._amk_reader)
        self.assertEqual(w.amk_death_generation, 3)
        self.assertEqual(self.bridge.recv.call_count, 2)
        self.assertIsNone(self.tick(player_state=6))
        self.tick()
        self.tick()
        self.assertEqual(self.tick(), (44, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 4)

    def test_retry_fade_keeps_verified_song_without_a_new_slot_read(self):
        w = self.hold_level_song()
        visit = w.amk_area_generation
        for _ in range(2):
            for mode in (0x0F, 0x0F, 0x11, 0x12, 0x13):
                self.assertEqual(self.tick(mode=mode, retry_fade=1), (42, 0x105, 3))
                self.assertTrue(w.amk_respawning)
            self.assertEqual(self.tick(), (42, 0x105, 3))
            self.assertFalse(w.amk_respawning)
        self.assertEqual(w.amk_area_generation, visit)
        self.assertEqual(self.bridge.recv.call_count, 2)

    def test_one_clean_sample_before_death_fade_does_not_trigger_a_new_search(self):
        w = self.hold_level_song()
        for flags in ({"player_state": 9}, {}, {"mode": 0x10}, {"mode": 0x12}, {}, {}):
            self.assertEqual(self.tick(**flags), (42, 0x105, 3))
        self.assertEqual(w.amk_death_generation, 1)
        self.assertEqual(self.bridge.recv.call_count, 2)
        self.assertIsNone(self.tick(mode=0x12))
        self.tick()
        self.tick()
        self.assertEqual(self.tick(), (44, 0x105, 3))

    def test_death_to_checkpoint_reuses_only_the_destination_room_song(self):
        w = self.hold_level_song()
        self.tick(pipe_timer=5)
        for _ in range(3):
            self.tick(level_number=0x109)
        self.assertEqual(w.current_amk_identity, (44, 0x109, 3))
        self.tick(level_number=0x109, player_state=9)
        self.tick(mode=0x12)
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 4)
        self.tick(player_state=9)
        self.tick(mode=0x12)
        self.assertIsNone(self.tick(level_number=0x110))
        self.tick(level_number=0x110)
        self.assertEqual(self.tick(level_number=0x110), (44, 0x110, 3))
        self.assertEqual(self.bridge.recv.call_count, 6)

    def test_death_via_overworld_plays_map_and_restores_same_session_only(self):
        w = self.hold_level_song()
        for session in ("active", "fresh"):
            self.tick(player_state=9)
            self.tick(mode=0x0C)
            for _ in range(3):
                self.tick(mode=tracker.OVERWORLD_MODE)
            self.assertEqual(w.current_amk_identity, (44, *tracker.AMK_OVERWORLD_CONTEXT))
            self.assertFalse(w.amk_respawning)
            self.tick(mode=0x12)
            w.streamerbot_level_session_id = session
            reads = self.bridge.recv.call_count
            if session == "active":
                self.assertEqual(self.tick(), (42, 0x105, 3))
                self.assertIsNone(w._amk_reader)
                self.assertEqual(self.bridge.recv.call_count, reads)
            else:
                self.assertIsNone(self.tick())
                self.tick()
                self.assertEqual(self.tick(), (44, 0x105, 3))
                self.assertEqual(self.bridge.recv.call_count, reads + 2)

    def test_direct_map_retry_never_publishes_map_music_in_the_level(self):
        w = self.hold_level_song()
        for _ in range(3):
            self.tick(mode=tracker.OVERWORLD_MODE)
        self.assertEqual(w.current_amk_identity, (44, *tracker.AMK_OVERWORLD_CONTEXT))
        w.death_retry_transition_pending = True
        w.death_retry_origin_level = 3
        w.death_retry_origin_level_number = 0x105
        self.assertIsNone(self.tick())
        self.assertFalse(w.amk_map_session)
        w.death_retry_transition_pending = False
        w._note_amk_death()
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 4)

    def test_goal_or_title_cancels_death_restore(self):
        w = self.hold_level_song()
        self.tick(player_state=9)
        self.assertIsNone(self.tick(level_end_timer=1))
        self.assertFalse(w.amk_respawning)
        self.assertIsNone(self.tick())
        self.tick(mode=0x0C)
        for _ in range(3):
            self.tick()
        self.assertEqual(w.current_amk_slot, 44)
        self.tick(player_state=9)
        self.tick(mode=0x07)
        self.assertFalse(w.amk_respawning)
        self.assertIsNone(self.tick())

    def test_new_room_without_visible_fade_resamples_and_drops_stale_byte(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({42, 44})
        for _ in range(3):
            self.tick()
        self.assertEqual(w.current_amk_slot, 42)
        self.bridge.recv.side_effect = [bytes([n]) for n in (42, 44, 44)]
        for _ in range(3):
            self.assertIsNone(self.tick(level_number=0x107))
        self.assertEqual(self.tick(level_number=0x107), (44, 0x107, 3))
        self.assertIsNone(w._amk_reader)
        for _ in range(100):
            self.tick(level_number=0x107, music_track=5)
        self.assertEqual(self.bridge.recv.call_count, 5)

    def test_pipes_doors_and_loads_recheck_reused_room_once_after_settling(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({42, 44})
        w.level_id = 3
        w.streamerbot_level_session_id = "level"
        for _ in range(3):
            self.tick()
        for change in ({"intentional_transition": 1}, {"pipe_timer": 5},
                       {"player_state": 6}, {"player_state": 0x0D}, {"mode": 0x12}):
            with self.subTest(change=change):
                reads = self.bridge.recv.call_count
                generation = w.amk_area_generation
                new = 44 if w.current_amk_slot == 42 else 42
                self.bridge.recv.return_value = bytes([new])
                for _ in range(4):
                    self.assertIsNone(self.tick(**change))
                for blocked in ({"paused": 1}, {"sprite_lock": 1}, {"player_state": 9}):
                    self.assertIsNone(self.tick(**blocked))
                self.assertEqual(self.bridge.recv.call_count, reads)
                self.assertIsNone(self.tick())
                self.assertIsNone(self.tick())
                self.assertEqual(self.tick(), (new, 0x105, 3))
                self.assertEqual(w.amk_area_generation, generation + 1)
                self.assertEqual(w.streamerbot_level_session_id, "level")
                self.assertEqual(self.bridge.recv.call_count, reads + 2)
                self.assertIsNone(w._amk_reader)

    def test_jingle_after_door_is_never_published_as_level_music(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.amk_song_slots = frozenset({42, 44})
        for _ in range(3):
            self.tick()
        self.tick(intentional_transition=1)
        self.bridge.recv.return_value = bytes([5])
        for _ in range(3):
            self.assertIsNone(self.tick())
        w._amk_next_probe = 0
        self.bridge.recv.return_value = bytes([44])
        for _ in range(3):
            self.tick()
        self.assertEqual(w.current_amk_identity, (44, 0x105, 3))

    def test_original_bank_rechecks_room_without_polling_amk(self):
        w = self.worker
        w.amk_tracking_enabled = True
        w.original_music_map = bytes([2, 3, 4, 6, 7, 9, 5])
        w.amk_song_slots = frozenset({2, 8})
        self.assertIsNone(self.tick(music_track=2))
        self.assertEqual(self.tick(music_track=2), (2, 0x105, 3))
        self.assertIsNone(self.tick(intentional_transition=1))
        self.assertIsNone(self.tick(level_number=0x107, music_track=8))
        self.assertEqual(self.tick(level_number=0x107, music_track=8), (8, 0x107, 3))
        self.connect.assert_not_called()

    def test_map_ignores_stale_level_flags_and_can_change_songs(self):
        self.worker.amk_tracking_enabled = True
        self.worker.amk_song_slots = frozenset({42, 44})
        for _ in range(3):
            self.tick()
        self.tick(level_end_timer=0x80)
        ow = dict(mode=tracker.OVERWORLD_MODE, level_end_timer=1, sprite_lock=1,
                  intentional_transition=1, paused=1, music_track=44)
        self.bridge.recv.return_value = bytes([44])
        self.assertIsNone(self.tick(**ow))
        self.assertIsNone(self.tick(**ow))
        self.assertEqual(self.tick(**ow), (44, *tracker.AMK_OVERWORLD_CONTEXT))
        self.assertIsNone(self.worker.current_amk_room)
        self.assertIsNone(self.worker.current_amk_level)
        for _ in range(20):
            self.tick(**ow)
        self.assertEqual(self.bridge.recv.call_count, 4)
        self.bridge.recv.return_value = bytes([42])
        ow["music_track"] = 42
        self.tick(**ow)
        self.assertIsNone(self.tick(**ow))
        self.assertEqual(self.tick(**ow), (42, *tracker.AMK_OVERWORLD_CONTEXT))
        self.assertIsNone(self.tick())
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 8)

    def test_held_level_never_leaks_into_map_or_direct_level_change(self):
        self.worker.amk_tracking_enabled = True
        self.worker.amk_song_slots = frozenset({42})
        for _ in range(3):
            self.tick()
        self.assertIsNone(self.tick(translevel=4))
        self.tick(translevel=4)
        self.assertEqual(self.tick(translevel=4), (42, 0x105, 4))
        self.assertIsNone(self.tick(mode=tracker.OVERWORLD_MODE))
        self.assertIsNone(self.tick(mode=tracker.PLAYER_SELECT_MODE))
        self.assertIsNone(self.worker.current_amk_identity)

    def test_unfinished_level_rechecks_song_on_map_return_even_in_same_session(self):
        self.worker.amk_tracking_enabled = True
        self.worker.amk_song_slots = frozenset({42, 44})
        self.worker.level_id = 3
        self.worker.streamerbot_level_session_id = "attempt-1"
        for _ in range(3):
            self.tick()
        self.bridge.recv.return_value = bytes([44])
        self.tick(mode=0x0C)
        for _ in range(3):
            self.tick(mode=tracker.OVERWORLD_MODE)
        self.assertEqual(self.worker.current_amk_slot, 44)
        self.assertIsNone(self.tick())
        self.assertIsNone(self.tick())
        self.assertEqual(self.tick(), (44, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 6)
        for _ in range(3):
            self.tick(mode=tracker.OVERWORLD_MODE)
        self.worker.streamerbot_level_session_id = "attempt-2"
        self.bridge.recv.return_value = bytes([42])
        self.assertIsNone(self.tick())
        self.tick()
        self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertEqual(self.bridge.recv.call_count, 10)

    def test_transition_drops_pending_reply_and_clears_all_fields(self):
        self.worker.amk_tracking_enabled = True
        for change in (
            {"level_number": 0x106}, {"translevel": 4},
            {"mode": tracker.OVERWORLD_MODE}, {"paused": 1},
            {"sprite_lock": 1}, {"intentional_transition": 1},
        ):
            with self.subTest(change=change):
                self.assertIsNone(self.tick())
                self.assertIsNone(self.tick())
                self.assertEqual(self.tick(), (42, 0x105, 3))
                self.assertIsNone(self.tick(**change))

    def test_unreadable_bridge_falls_back_until_reconnection(self):
        self.worker.amk_tracking_enabled = True
        for error in (b"", b"ab", "unsupported", TimeoutError()):
            with self.subTest(error=error):
                self.bridge.recv.side_effect = [b"*", b"*", error]
                self.tick()
                self.tick()
                self.assertEqual(self.tick(), (42, 0x105, 3))
                self.assertIsNone(self.tick())
                attempts = self.connect.call_count
                self.assertIsNone(self.tick())
                self.assertEqual(self.connect.call_count, attempts)
                self.worker._stop_amk_reader()

    def test_stalled_response_never_blocks_or_queues_more_reads(self):
        self.worker.amk_tracking_enabled = True
        release = threading.Event()
        self.addCleanup(release.set)
        self.bridge.recv.side_effect = lambda: release.wait(2) and b"*"
        self.tick()
        pending = self.worker._amk_reader.pending
        for _ in range(20):
            self.worker._poll_amk_slot(self.raw, "Device A")
        self.assertIs(pending, self.worker._amk_reader.pending)
        self.assertFalse(pending.done())
        self.worker._stop_amk_reader()
        release.set()
        self.assertEqual(pending.result(timeout=2), 42)
        self.assertIsNone(self.worker.current_amk_identity)

    def test_disable_disconnect_and_rom_reset(self):
        for action in ("disable", "disconnect", "reset"):
            with self.subTest(action=action):
                self.worker.amk_tracking_enabled = True
                self.tick()
                self.tick()
                self.assertEqual(self.tick(), (42, 0x105, 3))
                if action == "disable":
                    self.worker.amk_tracking_enabled = False
                    self.tick()
                elif action == "disconnect":
                    self.worker._stop_amk_reader()
                else:
                    self.worker.reset_both_livesplits = mock.Mock()
                    self.worker.update_death_file = mock.Mock()
                    self.worker.update_timer_files = mock.Mock()
                    self.worker.reset_all_timers_for_new_rom()
                    self.assertFalse(self.worker.amk_tracking_enabled)
                self.assertIsNone(self.worker.current_amk_identity)
                self.assertIsNone(self.worker._amk_reader)

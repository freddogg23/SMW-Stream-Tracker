"""Title music through the tracker, OBS and Streamer.bot with synthetic inputs."""
import queue
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_music as music


class TitleMusicOutputTests(unittest.TestCase):
    def setUp(self):
        self.worker = w = tracker.TrackerWorker({}, queue.Queue())
        self.addCleanup(w._stop_amk_reader)
        w.previous_rom_path = "Example.sfc"
        w.current_hack_record = {"title": "Example", "local_rom_path": "C:/Games/Example.sfc",
                                 "rom_sha256": "a" * 64}
        w.streamerbot_level_session_id = "previous-level"
        self.game = music.GameMusic()
        self.app = app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.worker = w
        app.current_hack_record = w.current_hack_record
        app.live_music = SimpleNamespace(game=self.game)
        app.config = {"streamerbot_enabled": True, "streamerbot_song_reward_enabled": True,
                      "streamerbot_song_scene_name": "SNES Scene"}
        app._dispatch_streamerbot_event = Mock(return_value=True)
        app._start_streamerbot_live_song_lookup = Mock()
        app._set_streamerbot_control_status = Mock()
        for name in ("author_var", "game_var", "exits_var", "death_counter_var",
                     "total_death_counter_var", "game_timer_var", "level_timer_var"):
            setattr(app, name, SimpleNamespace(get=lambda: ""))
        app.obs_widget_state_lock = threading.Lock()
        app.obs_widget_state = {}
        app.obs_widget_server = None
        app.obs_widget_completed_exits = app.obs_widget_total_exits = 0
        app._retroachievements_overview_summary = app.smwcentral_spc_native_state = {}
        app.connection_is_connected = True
        reader = patch.object(tracker, "_LiveMusicSlotReader")
        self.reader = reader.start()
        self.addCleanup(reader.stop)

    def load(self, slots, catalog):
        self.game.inbox.put((music._context(self.worker), ("a" * 64, slots), catalog, ""))
        self.assertIsNone(self.game.tick(self.worker))

    def tick(self, mode, track=1):
        w = self.worker
        w.current_mode = mode
        w._poll_amk_slot({"mode": mode, "level_number": 0xc7, "translevel": 3,
                          "music_track": track, "music_submap": 0}, "Mock")
        state = self.game.tick(w)
        self.app._refresh_obs_widget_state()
        return state

    def assert_title(self, state, slot, song, url=""):
        self.assertIs(state["title_screen"], True)
        self.assertNotIn("overworld", state)
        self.assertEqual((state["level"], state["room"], state["slot"]), (0, 0, slot))
        self.assertEqual(state["song"], song)
        session = self.worker.amk_title_session
        self.assertTrue(session)
        self.assertEqual(self.app._current_tracker_music_context_key(),
                         "sha256:" + "a" * 64 + f"|amk|title|music:{slot}|session:{session}")
        self.assertEqual(self.app.obs_widget_state["music"], "Title screen · " + song["title"])
        self.app._handle_streamerbot_control_command("identify_current_song", {
            "directChatReply": True, "sceneName": "SNES Scene", "userName": "Viewer",
            "rewardName": "What Song Is Playing?",
        })
        self.app._start_streamerbot_live_song_lookup.assert_not_called()
        self.app._dispatch_streamerbot_event.assert_called_once()
        name, reply = self.app._dispatch_streamerbot_event.call_args.args
        self.assertEqual(name, "song_identified")
        self.assertTrue(reply["songFound"])
        self.assertEqual(reply["songTitle"], song["title"])
        self.assertEqual(reply["songListenUrl"], url)

    def test_agreed_title_without_play_link_reaches_obs_and_reward(self):
        catalog = music.SequenceCatalog({"ambiguous": None})
        catalog.agreed["ambiguous"] = "Example - Main Theme"
        self.load({42: ("ambiguous",)}, catalog)
        self.reader.return_value.poll.side_effect = [42, 42]
        self.assertIsNone(self.tick(6))
        self.assert_title(self.tick(7), 42, {"title": "Example - Main Theme", "bank": True})

    def test_original_title_map_and_level_use_the_correct_banks(self):
        self.load(music.OriginalMusic(bytes([2, 4, 7, 6, 5, 3, 9]), title_slot=1), {"ready": True})
        self.assertIsNone(self.tick(7, 5))
        state = self.tick(7, 5)
        self.assert_title(state, 1, {"title": "Super Mario World - Title", "stock": True})
        self.assertEqual(self.tick(8, 2), state)
        self.assertIsNone(self.tick(0x0b))
        self.assertEqual(self.app.obs_widget_state["music"], "")
        self.assertEqual(self.app._current_level_song_result(), {})
        self.assertIsNone(self.tick(tracker.OVERWORLD_MODE))
        state = self.tick(tracker.OVERWORLD_MODE)
        self.assertNotIn("title_screen", state)
        self.assertTrue(state["overworld"])
        self.assertEqual(self.app.obs_widget_state["music"], "Overworld · Super Mario World - Overworld")
        # The original title and level both use slot 1 in different music banks.
        self.assertIsNone(self.tick(tracker.LEVEL_MODE))
        self.assertEqual(self.tick(tracker.LEVEL_MODE)["song"]["title"], "Super Mario World - Piano")
        self.assertEqual(self.app.obs_widget_state["music"], "Super Mario World - Piano")
        self.assertNotIn("|title|", self.app._current_tracker_music_context_key())
        self.reader.assert_not_called()

    def test_custom_title_stays_through_file_select_then_clears_for_an_unknown_level(self):
        url = music.details_url("123")
        song = {"title": "Custom title theme", "submission_id": "123"}
        self.load({42: ("title",), 44: ("unknown",)}, {"title": dict(song, submission_url=url)})
        self.reader.return_value.poll.side_effect = [42, 42, 44, 44]
        self.assertIsNone(self.tick(6))
        with patch.object(music, "lookup", wraps=music.lookup) as lookup:
            state = self.tick(7)
            self.assert_title(state, 42, song, url)
            self.assertEqual(self.tick(tracker.PLAYER_SELECT_MODE, 44), state)
            lookup.assert_called_once()
        self.assertEqual(self.reader.return_value.poll.call_count, 2)
        self.assertIsNone(self.tick(tracker.LEVEL_MODE))
        self.assertEqual(self.app.obs_widget_state["music"], "")
        level = self.tick(tracker.LEVEL_MODE)
        self.assertNotIn("title_screen", level)
        self.assertIsNone(level["song"])
        self.assertEqual(self.app._current_level_song_result(), {})
        self.assertEqual(self.worker.amk_title_session, "")

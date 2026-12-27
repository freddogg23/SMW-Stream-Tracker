"""Drive the actual identifier worker and event poll with fake audio and cloud replies."""
import json
import queue
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_music as gm
from smw_game_audio import GameAudio, ENABLED, MEMORY, SOURCE, strong_match
from smw_music_live_ui import LiveMusicUI


SOURCE_INFO = {"token": "application|game.exe", "capture_type": "process",
               "name": "Game", "is_browser": False}
MATCH = {"title": "Example song", "artist": "Porter", "submission_id": "916",
         "submission_url": gm.details_url(916), "confidence": 94.2,
         "match_strategy": "Cloud landmark fingerprints with time alignment",
         "matching_frames": 44, "audio_distance": 0.06, "_learning_fingerprint": [8, 12]}


class GameAudioTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = Mock()
        app.shutdown_in_progress = False
        app.config = {SOURCE: SOURCE_INFO["token"], "music_identifier_audio_source": "application|chrome.exe"}
        app.worker = self.worker = SimpleNamespace(
            previous_rom_path="game.sfc", stop_event=threading.Event(), config={},
            current_hack_record={"title": "Game", "local_rom_path": "C:/Games/game.sfc", "sha256": "a"*64},
            current_amk_identity=(75, 257, 3), streamerbot_level_session_id="attempt-1",
            amk_map_session="map-1", amk_title_session="title-1", current_mode=tracker.LEVEL_MODE)
        app.current_hack_record = app.worker.current_hack_record
        app.music_index_details = {"cloud_only": True}
        app.music_identifier_widgets = {}
        app.music_identifier_state = "ready"
        app.music_identifier_events = queue.Queue()
        app.music_identifier_cancel_event = threading.Event()
        app.music_identifier_context_results = {}
        app.music_identifier_confirmed_level_songs = {}
        app.music_identifier_thread = app.music_identifier_poll_after_id = None
        app.music_identifier_streamerbot_request = app.music_identifier_queued_streamerbot_request = None
        for field in ("title", "status", "input_status", "confidence", "artist", "detail", "progress", "learning"):
            setattr(app, "music_identifier_" + field + "_var", Mock())
        app._translate_ui_text = str
        app._refresh_obs_widget_state = Mock()
        app._dispatch_streamerbot_song_response = Mock(return_value=True)
        app._set_streamerbot_control_status = Mock()
        app._resolve_streamerbot_song_audio_source = Mock(return_value=dict(SOURCE_INFO))
        ui = app.live_music = LiveMusicUI.__new__(LiveMusicUI)
        ui.app = app
        ui.state = None
        ui.line, ui.sharing = Mock(), Mock()
        ui.sharing.status.return_value = {"enabled": False}
        game = self.game = ui.game = gm.GameMusic()
        self.save = Mock()
        self.audio = app.game_audio = GameAudio(app, game, self.save)
        game.inbox.put((gm._context(app.worker), ("a"*64, {75: ("c"*64,), 80: ("d"*64,)}),
                        {"x"*64: {}}, ""))
        ui.tick()
        self.assertIsNone(ui.state["song"])
        self.record = self.patched(tracker, "record_windows_application_music_sample")
        self.device = self.patched(tracker, "record_windows_music_sample")
        self.cloud = self.patched(tracker.smwc_music_index, "match_wav")
        self.cloud.return_value = [dict(MATCH)]

    def patched(self, obj, name):
        p = patch.object(obj, name)
        self.addCleanup(p.stop)
        return p.start()

    def scan(self):
        self.app.live_music.tick()
        self.audio.since -= 2
        with patch("smw_game_audio.threading.Thread") as factory:
            self.app.live_music.tick()
            factory.assert_called_once()
            job = factory.call_args.kwargs
            job["target"](*job["args"])

    def start(self):
        self.scan()
        self.app.live_music.tick()
        self.assertTrue(self.audio.automatic)
        self.assertIn("Listening", self.app.live_music.line.set.call_args.args[0])

    def finish(self):
        self.app.music_identifier_thread.join(3)
        self.assertFalse(self.app.music_identifier_thread.is_alive())
        self.app._poll_music_identifier_events()
        self.app.live_music.tick()
        self.assertFalse(self.audio.automatic)

    def retry_now(self):
        self.audio.retry = self.audio.retry._replace(due=time.monotonic() - 1)
        with patch("smw_game_audio.threading.Thread") as factory:
            self.app.live_music.tick()
            factory.assert_called_once()
            job = factory.call_args.kwargs
            job["target"](*job["args"])
        self.app.live_music.tick()

    def test_saved_match_survives_restart_without_audio_or_fingerprints(self):
        self.start()
        self.app._close_music_identifier_page()
        self.finish()
        self.record.assert_called_once()
        self.assertFalse(Path(self.record.call_args.args[1]).exists())
        self.assertTrue(self.cloud.call_args.kwargs["cloud_only"])
        self.assertEqual(self.cloud.call_args.kwargs["source_token"], SOURCE_INFO["token"])
        self.assertEqual(self.app.live_music.state["song"], {"title": "Example song", "submission_id": "916"})
        self.assertEqual(self.app.config["music_identifier_audio_source"], "application|chrome.exe")
        self.app._dispatch_streamerbot_song_response.assert_not_called()
        self.save.assert_called_once()
        config = json.loads(json.dumps(self.save.call_args.args[0]))
        self.assertEqual(config[MEMORY], {"a"*64 + ":4b": {
            "submission_id": "916", "title": "Example song", "artist": "Porter"}})
        self.app.config = config
        self.app.game_audio = GameAudio(self.app, self.game, self.save)
        self.worker.current_amk_identity = (75, 111, 2)
        self.worker.streamerbot_level_session_id = "later"
        for _ in range(10):
            self.app.live_music.tick()
        self.assertEqual(self.game.current(self.worker)["submission_url"], gm.details_url(916))
        self.app._resolve_streamerbot_song_audio_source.assert_called_once()
        self.worker.current_amk_identity = (80, 111, 2)
        self.assertFalse(self.game.current(self.worker))
        self.worker.current_amk_identity = (75, 111, 2)
        self.game.digest = "f"*64
        self.assertFalse(self.game.current(self.worker))

    def test_new_rom_match_wins_over_previous_audio(self):
        self.start()
        self.finish()
        self.game.catalog = {"c"*64: {"title": "Catalog update", "submission_id": "321"}}
        self.assertEqual(self.game.current(self.worker)["title"], "Catalog update")
        self.app.live_music.tick()
        self.assertEqual(self.app.live_music.state["song"]["submission_id"], "321")

    def test_real_tracker_settings_round_trip_and_forget(self):
        with TemporaryDirectory() as tmp, patch.object(tracker, "CONFIG_FILE", Path(tmp)/"config.json"):
            self.audio.save = tracker.save_config
            self.start()
            self.finish()
            with patch.object(tracker, "UNINSTALL_OBS_PATH_FILE", Path(tmp)/"uninstall.txt"):
                self.app.config = tracker.load_config()
                self.app.config["output_folder"] = ""
                self.app.game_audio = self.audio = GameAudio(self.app, self.game, tracker.save_config)
                match = self.game.current(self.worker)
                self.assertEqual(match["title"], MATCH["title"])
                self.audio.forget(match)
                self.assertFalse(tracker.load_config()[MEMORY])
                self.assertFalse(self.game.current(self.worker))
                self.app.live_music.tick()
                self.assertIn("removed", self.game.message)
                self.record.assert_called_once()

    def test_stop_before_poll_discards_queued_success(self):
        self.start()
        self.app.music_identifier_thread.join(3)
        self.app._cancel_music_identifier()
        self.finish()
        self.assertFalse(self.audio.matches)
        self.assertEqual(self.app.music_identifier_state, "cancelled")
        self.record.assert_called_once()

    def test_recording_does_not_follow_room_or_rom_transition(self):
        self.start()
        self.worker.current_amk_identity = (75, 258, 3)
        self.finish()
        self.assertFalse(self.audio.matches)
        self.worker.current_amk_identity = (80, 258, 3)
        self.start()
        self.game.digest = "b"*64
        self.finish()
        self.assertFalse(self.audio.matches)

    def test_fast_same_id_door_discards_old_sample_and_reward_then_listens_again(self):
        self.worker.amk_area_generation = 1
        before = self.app._current_tracker_music_context_key()
        self.start()
        self.app.music_identifier_thread.join(3)
        self.app.music_identifier_streamerbot_request = {"_trackerMusicContextKey": before}
        # A complete transition can fit between successive UI polls.
        self.worker.amk_area_generation = 2
        after = self.app._current_tracker_music_context_key()
        self.assertNotEqual(before, after)
        self.assertEqual(self.app._stable_tracker_music_context_key(before),
                         self.app._stable_tracker_music_context_key(after))
        self.finish()
        self.assertFalse(self.audio.matches)
        self.assertFalse(self.app.music_identifier_context_results)
        self.assertFalse(self.app._dispatch_streamerbot_song_response.call_args.kwargs["result"])
        self.save.assert_not_called()
        self.cloud.return_value = [dict(MATCH, title="After door")]
        self.start()
        self.finish()
        self.assertEqual(self.game.current(self.worker)["title"], "After door")
        self.assertEqual(self.record.call_count, 2)

    def test_transition_never_reuses_old_reward_and_new_area_uses_new_match(self):
        self.game.catalog = {"c"*64: {"title":"Before pipe", "submission_id":"321"},
                             "d"*64: {"title":"After pipe", "submission_id":"654"}}
        self.assertEqual(self.app._current_level_song_result()["title"], "Before pipe")
        self.worker.current_amk_identity = None
        self.worker.last_gameplay_level_number = 257
        self.worker.current_music_track = 75
        self.assertEqual(self.app._current_tracker_music_context_key(), "")
        self.assertFalse(self.app._current_level_song_result())
        self.assertFalse(self.app._start_streamerbot_live_song_lookup({}))
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()
        self.worker.current_amk_identity = (80, 258, 3)
        self.app.live_music.tick()
        self.assertEqual(self.app._current_level_song_result()["title"], "After pipe")
        self.assertEqual(self.app.live_music.state["song"]["title"], "After pipe")
        self.record.assert_not_called()

    def test_failed_config_write_does_not_claim_to_have_saved(self):
        self.save.side_effect = OSError("no room")
        self.start()
        self.finish()
        self.assertNotIn(MEMORY, self.app.config)
        self.assertFalse(self.game.current(self.worker))
        self.assertIn("couldn't save", self.game.message)

    def test_known_song_and_unconfigured_source_never_record(self):
        self.app.config[SOURCE] = ""
        self.app.live_music.tick()
        self.assertIn("Use for Game Audio", self.game.message)
        self.app.config[SOURCE] = SOURCE_INFO["token"]
        self.game.catalog = {"c"*64: {"title": "Known", "submission_id": "321"}}
        for _ in range(3):
            self.audio.since -= 2
            self.app.live_music.tick()
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()
        self.record.assert_not_called()

    def test_disabled_offline_busy_and_browser_sources_do_not_start(self):
        self.audio.configure(False)
        self.app.live_music.tick()
        self.assertFalse(self.app.config[ENABLED])
        self.audio.configure(True)
        self.app.music_index_details = {}
        self.app.live_music.tick()
        self.app.music_index_details = {"cloud_only": True}
        self.app.music_identifier_poll_after_id = "pending"
        self.audio.since -= 2
        self.app.live_music.tick()
        self.app.music_identifier_poll_after_id = None
        self.app._resolve_streamerbot_song_audio_source.return_value = dict(SOURCE_INFO, is_browser=True)
        self.audio.reset()
        self.scan()
        self.app.live_music.tick()
        self.assertIsNone(self.app.music_identifier_thread)
        self.record.assert_not_called()
        self.assertFalse(self.audio.matches)

    def test_misses_back_off_then_stop_on_first_verified_match(self):
        self.cloud.side_effect = [[], [dict(MATCH, confidence=65)], [], [], [], [dict(MATCH)]]
        self.start()
        for attempt, delay in enumerate((2, 4, 8, 12, 12), 1):
            self.finish()
            self.assertEqual(self.audio.retry.delay, delay)
            self.assertIn("Listening again in", self.app.live_music.line.set.call_args.args[0])
            for _ in range(5):
                self.app.live_music.tick()
            self.assertEqual(self.record.call_count, attempt)
            self.assertFalse(self.audio.matches)
            self.retry_now()
            self.assertTrue(self.audio.automatic)
        self.finish()
        self.assertIsNone(self.audio.retry)
        for _ in range(6):
            self.app.live_music.tick()
        self.assertEqual(self.record.call_count, 6)
        self.assertEqual(self.game.current(self.worker)["title"], MATCH["title"])
        self.save.assert_called_once()

    def test_stop_during_wait_cancels_automatic_retry_for_this_visit(self):
        self.cloud.return_value = []
        self.start()
        stop = Mock()
        stop.winfo_manager.return_value = "pack"
        self.app.music_identifier_widgets = {"cancel_button": stop, "action_row": Mock()}
        self.finish()
        self.assertIsNotNone(self.audio.retry)
        stop.pack_forget.assert_not_called()
        self.app._cancel_music_identifier()
        stop.pack_forget.assert_called_once()
        self.assertIsNone(self.audio.retry)
        self.assertEqual(self.app.music_identifier_state, "cancelled")
        for _ in range(3):
            self.audio.since -= 10
            self.app.live_music.tick()
        self.record.assert_called_once()
        self.app._resolve_streamerbot_song_audio_source.assert_called_once()
        self.app.music_identifier_widgets = {}
        self.worker.streamerbot_level_session_id = "new"
        self.start()
        self.finish()
        self.assertEqual(self.record.call_count, 2)

    def test_temporary_capture_error_can_recover_and_closing_page_keeps_retry(self):
        self.record.side_effect = [RuntimeError("No usable audio"), None]
        self.start()
        self.finish()
        self.assertEqual(self.audio.retry.delay, 15)
        self.app._close_music_identifier_page()
        self.retry_now()
        self.finish()
        self.assertTrue(self.audio.matches)
        self.assertEqual(self.record.call_count, 2)

    def test_switching_off_listening_and_catalog_matches_cancel_pending_retry(self):
        self.cloud.return_value = []
        self.start()
        self.finish()
        self.audio.configure(False)
        self.assertIsNone(self.audio.retry)
        self.audio.configure(True)
        self.start()
        self.finish()
        self.assertIsNotNone(self.audio.retry)
        self.game.catalog = {"c"*64: {"title": "Now known", "submission_id": "321"}}
        self.app.live_music.tick()
        self.assertIsNone(self.audio.retry)
        self.assertEqual(self.record.call_count, 2)

    def test_manual_listening_does_not_loop(self):
        self.cloud.return_value = []
        self.assertTrue(self.app._start_music_identifier(source=SOURCE_INFO))
        self.finish()
        self.assertIsNone(self.audio.retry)
        for _ in range(5):
            self.audio.since -= 10
            self.app.live_music.tick()
        self.record.assert_called_once()
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()

    def test_audio_only_room_keeps_its_identified_song_during_instant_retries(self):
        self.game.audio_only = True
        self.worker.current_amk_identity = (0, 257, 3)
        self.worker.amk_area_generation = 1
        self.start()
        self.finish()
        for attempt in range(1, 4):
            self.worker.amk_death_generation = attempt
            for respawning in (True, False):
                self.worker.amk_respawning = respawning
                self.app.live_music.tick()
                self.assertEqual(self.app.live_music.state["song"]["title"], "Example song")
                self.assertIsNone(self.audio.candidate)
        self.app._resolve_streamerbot_song_audio_source.assert_called_once()
        self.record.assert_called_once()
        self.cloud.assert_called_once()

    def test_death_between_ui_ticks_discards_recording_without_learning_jingle(self):
        self.start()
        self.worker.amk_death_generation = 1
        self.finish()
        self.save.assert_not_called()
        self.assertFalse(self.game.current(self.worker))
        self.assertFalse(self.app.music_identifier_context_results)
        self.assertIsNone(self.audio.retry)
        self.start()
        self.finish()
        self.assertEqual(self.game.current(self.worker)["title"], MATCH["title"])

    def test_death_suspends_pending_retry_and_uncached_reward_until_play_resumes(self):
        self.cloud.return_value = []
        self.start()
        self.finish()
        self.worker.amk_respawning = True
        self.worker.amk_death_generation = 1
        retry = self.audio.retry = self.audio.retry._replace(due=time.monotonic() - 2)
        with patch("smw_game_audio.threading.Thread") as factory:
            for _ in range(4):
                self.app.live_music.tick()
            self.assertIs(self.audio.retry, retry)
            self.assertFalse(self.app._start_streamerbot_live_song_lookup({}))
            self.worker.amk_respawning = False
            self.app.live_music.tick()
            factory.assert_not_called()
        self.record.assert_called_once()
        self.app._resolve_streamerbot_song_audio_source.assert_called_once()
        self.cloud.return_value = [dict(MATCH)]
        self.start()
        self.finish()
        self.assertEqual(self.record.call_count, 2)
        self.assertEqual(self.game.current(self.worker)["title"], MATCH["title"])

    def test_no_immediate_retry_on_room_transition(self):
        self.cloud.return_value = []
        self.start()
        self.finish()
        for _ in range(6):
            self.worker.current_amk_identity = (75, 266, 3)
            self.audio.since -= 10
            self.app.live_music.tick()
        self.app._resolve_streamerbot_song_audio_source.assert_called_once()
        self.worker.current_amk_identity = None
        self.worker._amk_finished_level = 3
        self.app.live_music.tick()
        self.assertIsNone(self.audio.retry)
        self.worker.current_amk_identity = (75, 266, 4)
        self.worker.streamerbot_level_session_id = "new"
        self.start()
        self.finish()
        self.assertEqual(self.record.call_count, 2)
        self.save.assert_not_called()

    def test_late_source_discovery_cannot_capture_in_next_room(self):
        self.scan()
        self.worker.current_amk_identity = (75, 258, 3)
        self.app.live_music.tick()
        self.record.assert_not_called()

    def test_discard_after_goal_or_source_switch(self):
        self.start()
        self.worker.current_amk_identity = None
        self.finish()
        self.save.assert_not_called()
        self.assertFalse(self.app.music_identifier_context_results)
        self.worker.current_amk_identity = (80, 257, 3)
        self.start()
        self.app.config[SOURCE] = "application|other.exe"
        self.finish()
        self.save.assert_not_called()

    def test_background_reward_joins_one_recording_and_can_forget_it(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.record.side_effect = lambda *a, **kw: release.wait(3)
        self.start()
        self.assertTrue(self.app._start_streamerbot_live_song_lookup({"userName": "Viewer"}))
        release.set()
        self.finish()
        self.record.assert_called_once()
        self.app._dispatch_streamerbot_song_response.assert_called_once()
        response = self.app._dispatch_streamerbot_song_response.call_args.kwargs
        self.assertEqual(response["result"]["submission_id"], "916")
        self.assertEqual(response["error"], "")
        self.app._reject_music_identifier_match()
        self.assertFalse(self.app.config[MEMORY])
        self.assertFalse(self.app._current_level_song_result())

    def test_low_confidence_or_ambiguous_evidence_never_persists(self):
        for bad in (dict(confidence=84), dict(audio_distance=0.2), dict(confidence=float("nan")),
                    dict(matching_frames=39), dict(submission_id="abc"), dict(title=" ")):
            self.assertFalse(strong_match(dict(MATCH, **bad)))
        self.cloud.return_value = [dict(MATCH, confidence=77)]
        self.start()
        self.finish()
        self.assertEqual(self.app.music_identifier_state, "no_match")
        self.save.assert_not_called()
        self.assertFalse(self.app._current_level_song_result())

    def test_title_and_overworld_learn_independent_slots(self):
        self.worker.current_amk_identity = (75, *gm.AMK_TITLE_CONTEXT)
        self.start()
        self.finish()
        self.assertTrue(self.app.live_music.state["title_screen"])
        self.assertIn("Title screen", self.app.live_music.line.set.call_args.args[0])
        self.worker.current_amk_identity = (80, *gm.AMK_OVERWORLD_CONTEXT)
        self.cloud.return_value = [dict(MATCH, title="World", submission_id="888")]
        self.start()
        self.finish()
        self.assertEqual(self.app.live_music.state["song"]["title"], "World")
        self.assertTrue(self.app.live_music.state["overworld"])
        self.assertEqual(len(self.audio.matches), 2)

    def test_capture_card_ignores_weak_early_candidate_and_uses_strong_one(self):
        source = {"token": "input|card", "capture_type": "device"}
        self.app.config[SOURCE] = source["token"]
        self.app._resolve_streamerbot_song_audio_source.return_value = source
        self.cloud.side_effect = [[dict(MATCH, confidence=80)], [dict(MATCH)]]
        def capture(source, path, **kw):
            self.assertFalse(kw["checkpoint_callback"](path, 5))
            self.assertTrue(kw["checkpoint_callback"](path, 8))
        self.device.side_effect = capture
        self.start()
        self.finish()
        self.assertEqual(self.cloud.call_count, 2)
        self.assertEqual(self.game.current(self.worker)["title"], "Example song")

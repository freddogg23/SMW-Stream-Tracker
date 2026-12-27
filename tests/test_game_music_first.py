"""No hardware, network, settings or audio devices. Exercise the real Tk callbacks."""
import time
import unittest
from unittest.mock import Mock, patch

from smw_shared_music import SharedSongs, sequence_key
from smw_stock_music import _STOCK_TITLES
from tests import test_game_audio as audio_tests
from tests import test_live_music_slot as slot_tests


class GameMusicFirstTests(unittest.TestCase):
    patched = audio_tests.GameAudioTests.patched

    def setUp(self):
        audio_tests.GameAudioTests.setUp(self)
        self.app.config.update(streamerbot_enabled=True, streamerbot_song_reward_enabled=True)
        self.app.music_identifier_prefetch_session_id = self.worker.streamerbot_level_session_id
        self.app._start_music_identifier = Mock(return_value=True)

    def polls(self):
        # Simulate several settled half-second UI polls without waiting.
        for _ in range(6):
            self.audio.since -= 5
            with patch("smw_game_audio.threading.Thread") as thread:
                self.app.live_music.tick()
                if thread.called:
                    job = thread.call_args.kwargs
                    job["target"](*job["args"])

    def assert_silent(self):
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()
        self.app._start_music_identifier.assert_not_called()

    def test_reward_prefetch_cannot_race_the_initial_rom_scan(self):
        self.worker.amk_tracking_enabled = False
        self.worker.current_amk_identity = None
        self.game.pending = True
        self.game.digest = None
        self.assertTrue(self.app._current_tracker_music_context_key())
        self.app._prefetch_streamerbot_current_level_song()
        self.assert_silent()

    def test_unavailable_reader_does_not_imply_a_missing_song(self):
        self.worker.current_amk_identity = None
        self.worker._amk_unavailable = True
        self.app._prefetch_streamerbot_current_level_song()
        self.polls()
        self.assert_silent()

    def test_missing_index_is_not_a_negative_match(self):
        self.game.catalog = {}
        self.game.retry_at = time.monotonic() + 60
        self.polls()
        self.assert_silent()
        self.game.catalog = {"c"*64: {"title": "Known", "submission_id": "25"}}
        self.polls()
        self.assertEqual(self.app.live_music.dashboard_song()[0], "Known")
        self.assert_silent()

    def test_original_song_uses_known_signature_when_only_audio_service_is_online(self):
        self.game.catalog = {}
        self.game.slots[75] = ("a"*64, next(iter(_STOCK_TITLES)))
        self.game.retry_at = time.monotonic() + 60
        self.polls()
        self.assertTrue(self.app.live_music.state["song"]["stock"])
        self.assert_silent()

    def test_refresh_and_slow_community_answer_precede_audio(self):
        self.game.pending = True
        self.polls()
        self.assert_silent()
        self.game.pending = False
        shared = self.audio.shared = SharedSongs("https://test.invalid", Mock())
        key = sequence_key(self.game.slots[75])
        shared.pending = (key, time.monotonic() - 2)
        self.polls()
        self.assert_silent()
        shared.inbox.put(("lookup", key, {"title":"Shared", "submission_id":"25", "artist":"Test",
                                         "track_key":"d"*64}, True))
        self.polls()
        self.assertEqual(self.app.live_music.dashboard_song()[0], "Shared")
        self.assert_silent()

    def test_queued_redemption_rechecks_the_live_slot_before_capturing(self):
        self.app.music_identifier_queued_streamerbot_request = {
            "_trackerMusicContextKey": self.app._current_tracker_music_context_key()}
        self.game.catalog = {"c"*64: {"title": "Known", "submission_id": "25"}}
        self.app._start_queued_streamerbot_song_lookup()
        self.assert_silent()
        self.assertEqual(self.app._dispatch_streamerbot_song_response.call_args.kwargs["result"]["title"], "Known")

    def test_stopped_capture_does_not_leave_a_listening_message_on_the_card(self):
        self.audio.begin(audio_tests.SOURCE_INFO, automatic=True)
        self.app.music_identifier_state = "listening"
        self.app.live_music.tick()
        self.assertIn("Listening", self.app.live_music.dashboard_song()[0])
        self.audio.finish()
        self.app.music_identifier_state = "cancelled"
        self.game.catalog = {}
        self.game.retry_at = time.monotonic() + 60
        self.worker.current_amk_identity = None
        self.polls()
        self.assertNotIn("Listening", self.app.live_music.dashboard_song()[0])

    def test_new_area_and_death_reuse_known_and_saved_slots_then_one_real_miss(self):
        self.game.catalog = {"c"*64: {"title": "Known", "submission_id": "25"}}
        self.audio.matches["a"*64+":50"] = {"title": "Saved", "artist":"Test", "submission_id":"26"}
        for slot, room, level, name in [(75, -2, -2, "Known"), (80, -1, -1, "Saved"),
                                        (75, 2, 2, "Known"), (80, 9, 2, "Saved")]:
            self.worker.current_amk_identity = slot, room, level
            self.polls()
            self.assertEqual(self.app.live_music.dashboard_song()[0], name)
            self.worker.amk_death_generation = 1
            self.worker.amk_respawning = True
            self.polls()
            self.worker.amk_respawning = False
        self.assert_silent()
        self.audio.matches.clear()
        self.app._start_music_identifier.side_effect = lambda **kw: self.audio.begin(**kw) or True
        self.polls()
        self.app._start_music_identifier.assert_called_once_with(source=audio_tests.SOURCE_INFO, automatic=True)


class MusicReaderRecoveryTests(unittest.TestCase):
    setUp = slot_tests.LiveMusicSlotTests.setUp
    tick = slot_tests.LiveMusicSlotTests.tick

    def test_transient_slot_timeout_recovers_without_restarting_the_tracker(self):
        self.worker.amk_tracking_enabled = True
        self.worker.amk_song_slots = frozenset({42})
        self.bridge.recv.side_effect = [TimeoutError(), b"*", b"*"]
        self.tick()
        self.tick()
        self.assertTrue(self.worker._amk_unavailable)
        for _ in range(5):
            self.tick()
        self.assertEqual(self.connect.call_count, 1)
        with patch("time.monotonic", return_value=time.monotonic()+30):
            self.tick()
            self.tick()
            self.assertEqual(self.tick(), (42, 0x105, 3))
        self.assertEqual(self.connect.call_count, 2)

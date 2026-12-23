"""Exercise automatic learning and community lookups without using the live service."""
import json
import threading
import time
import unittest
from unittest.mock import Mock

from smw_game_audio import GameAudio, ENABLED, SOURCE
from smw_shared_music import SharedSongs, IGNORED, sequence_key, client_tag
from tests import test_game_audio as support

TRACK = "4" * 64
PROOF = "7" * 64
SECRET = "5" * 64
KEY = sequence_key(("c" * 64,))
SONG = {"title": "Shared Song", "artist": "Porter", "submission_id": "123", "track_key": TRACK}


class SharedMusicTests(unittest.TestCase):
    patched = support.GameAudioTests.patched
    scan = support.GameAudioTests.scan
    start = support.GameAudioTests.start
    finish = support.GameAudioTests.finish

    def setUp(self):
        support.GameAudioTests.setUp(self)
        self.api = Mock(return_value={"ok": True, "song": None})
        self.shared = SharedSongs("https://service.invalid", self.api)
        self.app.config["music_community_learning_client_secret"] = SECRET
        self.audio = self.app.game_audio = GameAudio(self.app, self.game, self.save, self.shared)
        self.cloud.return_value = [{**support.MATCH, "track_key": TRACK, "_game_receipt": PROOF}]

    def drain(self, shared=None):
        shared = shared or self.shared
        deadline = time.monotonic() + 3
        while shared.writer or shared.pending:
            shared.poll()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.005)
        shared.poll()

    def check(self, answer=None):
        self.api.return_value = {"ok": True, "song": answer}
        self.app.live_music.tick()
        self.drain()
        self.assertEqual(self.api.call_args.kwargs["payload"], {"sequence_key": KEY})
        self.app.live_music.tick()

    def test_stable_pointer_normalized_sequence_and_scoped_tags(self):
        first, second = ("a"*64, "c"*64, "d"*64), ("b"*64, "c"*64, "d"*64)
        self.assertEqual(sequence_key(first), sequence_key(second))
        self.assertNotEqual(sequence_key(first), "c"*64)
        self.assertNotEqual(sequence_key(first), sequence_key(("a"*64, "e"*64, "d"*64)))
        self.assertNotEqual(client_tag(SECRET, KEY), client_tag(SECRET, "f"*64))
        self.assertNotEqual(client_tag(SECRET, KEY), client_tag("f"*64, KEY))
        self.assertFalse(sequence_key(()))
        self.assertFalse(sequence_key(("fake",)))

    def test_cloud_match_without_consent_or_source_and_no_repeat_queries(self):
        self.audio.configure_sharing(False)
        self.save.reset_mock()
        self.app.config.pop(SOURCE)
        self.app.config[ENABLED] = False
        self.check({**SONG, "submission_url": "https://other.invalid", "arbitrary": "discard"})
        for _ in range(10):
            self.app.live_music.tick()
        result = self.game.current(self.worker)
        self.assertEqual(result["strategy"], "Community game song")
        self.assertEqual(result["submission_url"], support.gm.details_url(123))
        self.assertNotIn("arbitrary", result)
        self.assertEqual(self.app.live_music.state["song"], {"title": "Shared Song", "submission_id": "123"})
        self.assertEqual(self.app._current_level_song_result()["title"], "Shared Song")
        self.api.assert_called_once()
        self.save.assert_not_called()
        self.record.assert_not_called()
        # A catalog refresh always outranks the community.
        self.game.catalog = {"c"*64: {"title": "Official", "submission_id": "31"}}
        self.assertEqual(self.game.current(self.worker)["title"], "Official")

    def test_default_posts_only_verified_identifiers_then_can_withdraw_after_restart(self):
        self.assertTrue(self.audio.sharing)
        self.assertTrue(self.shared.consent.is_set())
        self.check()
        self.start()
        self.finish()
        self.drain()
        self.assertTrue(self.cloud.call_args.kwargs["want_game_receipt"])
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(self.api.call_args.args[1], "v1/game-music/contribute")
        body = {"sequence_key": KEY, "track_key": TRACK, "client_tag": client_tag(SECRET, KEY)}
        self.assertEqual(self.api.call_args.kwargs["payload"], {**body, "receipt": PROOF})
        self.assertNotIn(PROOF, json.dumps(self.app.config))
        self.assertNotIn(PROOF, json.dumps(self.app.music_identifier_last_result))
        self.assertIn("shared", self.shared.status)
        self.app.config = json.loads(json.dumps(self.app.config))
        new = SharedSongs("https://service.invalid", self.api)
        audio = self.app.game_audio = GameAudio(self.app, self.game, self.save, new)
        self.assertTrue(audio.sharing)
        audio.forget(self.game.current(self.worker))
        self.drain(new)
        self.assertEqual(self.api.call_args.args[1], "v1/game-music/forget")
        self.assertEqual(self.api.call_args.kwargs["payload"], body)
        self.assertFalse(self.game.current(self.worker))
        self.assertEqual(self.app.config[IGNORED], {KEY: TRACK})

    def test_manual_consent_alone_cannot_share_automatic_results(self):
        self.audio.configure_sharing(False)
        self.app.config = json.loads(json.dumps(self.save.call_args.args[0]))
        self.audio = self.app.game_audio = GameAudio(self.app, self.game, self.save, self.shared)
        self.assertFalse(self.audio.sharing)
        self.assertFalse(self.shared.consent.is_set())
        self.app.config["music_community_learning_enabled"] = True
        self.check()
        self.start()
        self.finish()
        self.assertFalse(self.cloud.call_args.kwargs["want_game_receipt"])
        self.assertNotIn("_game_receipt", self.app.music_identifier_last_result)
        self.assertTrue(self.audio.matches)
        self.api.assert_called_once()

    def test_sharing_switched_off_mid_sample_prevents_upload(self):
        self.audio.configure_sharing(True)
        self.check()
        self.start()
        self.audio.configure_sharing(False)
        self.audio.configure_sharing(True)
        self.finish()
        self.assertTrue(self.audio.matches)
        self.api.assert_called_once()

    def test_changed_room_and_weak_match_never_contribute(self):
        self.audio.configure_sharing(True)
        self.check()
        self.start()
        self.worker.current_amk_identity = (75, 258, 3)
        self.finish()
        self.api.assert_called_once()
        self.assertFalse(self.audio.matches)
        self.worker.streamerbot_level_session_id = "fresh-visit"
        self.cloud.return_value[0]["confidence"] = 66
        self.start()
        self.finish()
        self.assertFalse(self.audio.matches)
        self.api.assert_called_once()

    def test_old_server_honors_local_match_without_proof(self):
        self.audio.configure_sharing(True)
        self.api.side_effect = OSError("Offline")
        self.check()
        self.cloud.return_value[0].pop("_game_receipt")
        self.start()
        self.finish()
        self.assertTrue(self.audio.matches)
        self.assertIn("this PC", self.shared.status)
        self.api.assert_called_once()

    def test_retry_uses_only_the_final_strong_match_for_sharing(self):
        verified = self.cloud.return_value[0]
        self.cloud.side_effect = [[dict(verified, confidence=53, _game_receipt="3"*64)], [verified]]
        self.check()
        self.start()
        self.finish()
        self.api.assert_called_once()
        support.GameAudioTests.retry_now(self)
        self.finish()
        self.drain()
        self.assertEqual(self.record.call_count, 2)
        self.assertEqual(self.api.call_count, 2)
        self.assertEqual(self.api.call_args.kwargs["payload"]["receipt"], PROOF)
        self.assertIsNone(self.audio.retry)

    def test_ignore_survives_restart_does_not_withdraw_someone_elses_vote(self):
        self.check(SONG)
        self.audio.forget(self.game.current(self.worker))
        self.assertFalse(self.game.current(self.worker))
        GameAudio(self.app, self.game, self.save, self.shared)
        self.assertFalse(self.game.current(self.worker))
        self.api.assert_called_once()

    def test_delayed_answer_does_not_cross_games(self):
        self.api.return_value = {"ok": True, "song": SONG}
        self.app.live_music.tick()
        self.game.digest = "d"*64
        self.game.slots = {75: ("b"*64,)}
        self.drain()
        self.assertFalse(self.game.current(self.worker))
        self.game.slots = {75: ("c"*64,)}
        self.assertEqual(self.game.current(self.worker)["title"], "Shared Song")

    def test_rejected_track_cannot_return_through_automatic_recognition(self):
        self.audio.configure_sharing(True)
        self.check(SONG)
        self.audio.forget(self.game.current(self.worker))
        self.start()
        self.finish()
        self.api.assert_called_once()
        self.assertFalse(self.audio.matches)
        self.assertFalse(self.app._current_level_song_result())

    def test_sequence_changes_during_capture_discard_the_receipt(self):
        self.audio.configure_sharing(True)
        self.check()
        self.start()
        self.game.slots[75] = ("f"*64,)
        self.app.music_identifier_thread.join(3)
        self.app._poll_music_identifier_events()
        self.assertFalse(self.audio.matches)
        self.api.assert_called_once()

    def test_invalid_response_and_misses_do_not_loop(self):
        self.app.config.pop(SOURCE)
        self.check({**SONG, "submission_id": "12&extra=1"})
        self.shared.cache.clear()
        for _ in range(30):
            self.app.live_music.tick()
        self.api.assert_called_once()
        self.assertFalse(self.game.current(self.worker))

    def test_ordered_retry_with_identical_payload_and_consent_cancellation(self):
        self.shared.set_consent(True)
        entered = threading.Event()
        resume = threading.Event()
        def slow(*args, **kwargs):
            entered.set()
            resume.wait(2)
            raise OSError()
        self.api.side_effect = slow
        self.shared.write("contribute", KEY, TRACK, SECRET, PROOF)
        self.assertTrue(entered.wait(1))
        self.shared.write("contribute", "b"*64, TRACK, SECRET, "e"*64)
        self.shared.set_consent(False)
        self.shared.set_consent(True)
        resume.set()
        self.drain()
        self.api.assert_called_once()
        self.api.reset_mock()
        self.api.side_effect = [OSError(), {"ok": True}, {"ok": True}]
        self.shared.write("contribute", KEY, TRACK, SECRET, PROOF)
        self.shared.write("forget", KEY, TRACK, SECRET)
        self.drain()
        calls = self.api.call_args_list
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[2].args[1], "v1/game-music/forget")

"""Exercise audio-only game visits with synthetic ROM data and fake cloud replies."""
import unittest
from unittest.mock import Mock, patch

import smw_game_music as gm
from smw_game_audio import ENABLED, MEMORY, SOURCE
from tests import test_game_audio as support


class AudioOnlyMusicTests(unittest.TestCase):
    patched = support.GameAudioTests.patched
    scan = support.GameAudioTests.scan
    start = support.GameAudioTests.start
    finish = support.GameAudioTests.finish
    retry_now = support.GameAudioTests.retry_now

    def setUp(self):
        support.GameAudioTests.setUp(self)
        self.ui = self.app.live_music
        self.app._open_smwcentral_music_player = Mock()
        self.app.config["music_community_learning_client_secret"] = "a" * 64
        self.shared = self.audio.shared = Mock(pending=None)
        self.cloud.return_value = [dict(support.MATCH, track_key="d" * 64, _game_receipt="f" * 64)]
        self.game.catalog = {}
        self.worker.current_amk_identity = None
        self.worker.amk_area_generation = 1
        self.worker.amk_death_generation = 0
        rom = bytearray(0x80000)
        rom[0x7FD5] = 0x20
        self.analyze = self.patched(gm, "analyze_file")
        self.analyze.side_effect = lambda *_: gm.read_rom(bytes(rom))
        self.download = self.patched(self.game, "_download")
        self.game._scan(gm._context(self.worker), True)
        self.ui.tick()
        self.worker.current_amk_identity = (0, 257, 3)

    def quiet_polls(self):
        with patch("smw_game_audio.threading.Thread") as thread:
            for _ in range(3):
                self.audio.since -= 5
                self.ui.tick()
            thread.assert_not_called()

    def test_no_sequence_scan_and_strong_match_is_for_this_visit_only(self):
        self.assertTrue(self.game.audio_only)
        self.assertTrue(self.worker.audio_only_music)
        self.assertFalse(self.game.catalog)
        self.assertFalse(self.game.valid_slots)
        self.game.refresh_at = self.game.retry_at = 0
        self.start()
        self.assertFalse(self.audio.wants_receipt())
        self.finish()
        self.quiet_polls()
        self.analyze.assert_called_once()
        self.download.assert_not_called()
        self.shared.check.assert_not_called()
        self.shared.write.assert_not_called()
        self.record.assert_called_once()
        self.assertEqual(self.cloud.call_args.kwargs["source_token"], support.SOURCE_INFO["token"])
        self.assertTrue(self.cloud.call_args.kwargs["cloud_only"])
        self.assertFalse(self.audio.matches)
        self.assertNotIn(MEMORY, self.app.config)
        self.save.assert_not_called()
        self.assertEqual(self.ui.dashboard_song(), (support.MATCH["title"], gm.details_url(916)))
        self.assertEqual(self.game.current(self.worker)["title"], support.MATCH["title"])
        self.assertEqual(self.app._current_level_song_result()["title"], support.MATCH["title"])
        self.ui.play_current_song()
        self.app._open_smwcentral_music_player.assert_called_once_with(gm.details_url(916))

        # A same-number door can finish before the UI gets another tick.
        self.worker.amk_area_generation += 1
        self.assertFalse(self.game.current(self.worker))
        self.assertFalse(self.app._current_level_song_result())
        self.ui.play_current_song()
        self.app._open_smwcentral_music_player.assert_called_once()
        self.ui.tick()
        self.assertFalse(self.ui.dashboard_song()[1])
        self.cloud.return_value = [dict(support.MATCH, title="Next area")]
        self.start()
        self.finish()
        self.assertEqual(self.ui.dashboard_song()[0], "Next area")

    def test_wrong_match_also_clears_chat_and_playback(self):
        self.start()
        self.finish()
        self.app._reject_music_identifier_match()
        self.ui.tick()
        self.assertFalse(self.game.current(self.worker))
        self.assertFalse(self.app._current_level_song_result())
        self.assertFalse(self.ui.dashboard_song()[1])
        self.shared.write.assert_not_called()

    def test_original_bank_only_listens_on_unrecognized_submaps(self):
        self.worker.current_amk_identity = None
        bank = gm.OriginalMusic(bytes([2, 3, 25, 6, 7, 9, 26]))
        self.analyze.side_effect = None
        self.analyze.return_value = ("b" * 64, bank)
        self.game._scan(gm._context(self.worker), True)
        self.ui.tick()
        self.assertFalse(self.game.audio_only)
        self.worker.current_amk_identity = (6, 0x11A, 0x3E)
        self.quiet_polls()
        self.assertEqual(self.ui.dashboard_song(), ("Super Mario World - Cave", ""))
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()
        self.download.assert_not_called()
        self.worker.current_amk_identity = (0, *gm.AMK_OVERWORLD_CONTEXT)
        self.start()
        self.finish()
        self.assertEqual(self.ui.dashboard_song()[0], support.MATCH["title"])
        self.assertIn("|audio|overworld|", self.app._current_tracker_music_context_key())
        self.ui.sharing.update.assert_called_with(None)
        self.assertFalse(self.audio.matches)
        self.worker.amk_map_session = "next-map"
        self.assertFalse(self.app._current_level_song_result())
        self.worker.current_amk_identity = (6, *gm.AMK_OVERWORLD_CONTEXT)
        self.quiet_polls()
        self.assertEqual(self.ui.dashboard_song(), ("Super Mario World - Forest of Illusion", ""))
        self.record.assert_called_once()
        self.download.assert_not_called()
        self.shared.write.assert_not_called()

    def test_manual_confirmation_cannot_pin_unknown_slot_across_visits(self):
        self.patched(support.tracker, "save_config")
        self.app._share_confirmed_music_learning = Mock()
        self.start()
        self.finish()
        self.app._teach_music_identifier_match()
        self.assertTrue(self.app._current_level_song_result())
        self.worker.amk_area_generation += 1
        self.assertFalse(self.app._current_level_song_result())
        self.assertFalse(self.app.music_identifier_confirmed_level_songs)

    def test_overworld_and_title_use_their_own_session(self):
        for context, field in ((gm.AMK_OVERWORLD_CONTEXT, "amk_map_session"),
                               (gm.AMK_TITLE_CONTEXT, "amk_title_session")):
            with self.subTest(context=context):
                self.worker.current_amk_identity = (0, *context)
                self.assertFalse(self.app._current_level_song_result())
                self.start()
                self.finish()
                self.assertEqual(self.ui.dashboard_song()[0], support.MATCH["title"])
                self.assertEqual(self.app._current_level_song_result()["title"], support.MATCH["title"])
                setattr(self.worker, field, "another-visit")
                self.assertFalse(self.app._current_level_song_result())

    def test_wrong_rom_revision_is_not_an_audio_only_driver(self):
        self.analyze.side_effect = ValueError("This file differs from the mapped ROM revision.")
        self.worker.current_amk_identity = None
        self.game._scan(gm._context(self.worker), True)
        self.quiet_polls()
        self.assertFalse(self.game.audio_only)
        self.assertFalse(self.worker.audio_only_music)
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()

    def test_area_change_and_death_reject_inflight_results(self):
        for field in ("amk_area_generation", "amk_death_generation"):
            with self.subTest(field=field):
                self.start()
                setattr(self.worker, field, getattr(self.worker, field) + 1)
                self.finish()
                self.assertFalse(self.game.current(self.worker))
                self.assertFalse(self.app.music_identifier_context_results)
                self.assertFalse(self.ui.dashboard_song()[1])

    def test_temporary_misses_retry_and_stop_is_respected(self):
        self.cloud.return_value = []
        self.start()
        self.finish()
        self.assertIsNotNone(self.audio.retry)
        self.retry_now()
        self.finish()
        self.app._cancel_music_identifier()
        self.assertIsNone(self.audio.retry)
        self.quiet_polls()
        self.assertEqual(self.record.call_count, 2)

    def test_disabled_offline_and_unconfigured_sources_do_not_start_capture(self):
        self.app.config[ENABLED] = False
        self.quiet_polls()
        self.app.config[ENABLED] = True
        self.app.music_index_details = {}
        self.quiet_polls()
        self.app.music_index_details = {"cloud_only": True}
        self.app.config[SOURCE] = ""
        self.quiet_polls()
        self.assertIn("Use for Game Audio", self.ui.dashboard_song()[0])
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()
        self.record.assert_not_called()

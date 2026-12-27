"""Stock level and map music need no SMW Central submission or audio capture."""
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_game_music import AMK_OVERWORLD_CONTEXT, details_url
from smw_music_live_ui import _label, _now_playing, _submission_link


TITLE = "Super Mario World - Star Road"
MATCH = {"title": TITLE, "author": "Koji Kondo", "strategy": "Stock SMW"}


class StockMusicOutputTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {
            "streamerbot_enabled": True, "streamerbot_song_reward_enabled": True,
            "streamerbot_song_scene_name": "SNES Scene",
        }
        app.current_hack_record = {"title": "Example"}
        app.worker = SimpleNamespace(current_amk_identity=(26, *AMK_OVERWORLD_CONTEXT),
                                     amk_map_session="map", amk_tracking_enabled=True)
        app.live_music = SimpleNamespace(game=Mock())
        app.live_music.game.current.return_value = MATCH
        app._dispatch_streamerbot_event = Mock(return_value=True)
        app._start_streamerbot_live_song_lookup = Mock()
        app._set_streamerbot_control_status = Mock()

    def test_dialog_shows_composer_and_links_only_valid_submissions(self):
        state = {"hack": "Example", "slot": 26, "room": 0, "level": 0,
                 "song": {"title": TITLE, "stock": True}}
        for current in (state, dict(state, overworld=True)):
            self.assertIn("Original SMW · Koji Kondo", _label(current))
            self.assertIn(TITLE, _now_playing(current))
            self.assertEqual(_submission_link(current), "")
        for song in (None, {"submission_id": "0"}, {"title": TITLE},
                     {"stock": True, "submission_id": "123"}):
            self.assertEqual(_submission_link({"song": song}), "")
        state["song"] = {"title": "Other", "submission_id": "123"}
        self.assertEqual(_submission_link(state), details_url("123"))
        self.assertNotIn("Original SMW", _label(state))

    def test_redemption_uses_stock_title_and_composer_without_capture_or_link(self):
        for identity in ((26, *AMK_OVERWORLD_CONTEXT), (26, 257, 1)):
            self.app.worker.current_amk_identity = identity
            self.app._dispatch_streamerbot_event.reset_mock()
            self.app._handle_streamerbot_control_command("identify_current_song", {
                "directChatReply": True, "sceneName": "SNES Scene", "userName": "Viewer",
                "rewardName": "What Song Is Playing?",
            })
            self.app._start_streamerbot_live_song_lookup.assert_not_called()
            self.app._dispatch_streamerbot_event.assert_called_once()
            name, reply = self.app._dispatch_streamerbot_event.call_args.args
            self.assertEqual(name, "song_identified")
            self.assertTrue(reply["songFound"])
            self.assertEqual(reply["songTitle"], TITLE)
            self.assertEqual(reply["songArtist"], "Koji Kondo")
            for field in ("songListenUrl", "songUrl", "songDownloadUrl"):
                self.assertEqual(reply[field], "")
            self.assertIn(TITLE, reply["chatMessage"])
            self.assertIn("Koji Kondo", reply["chatMessage"])
            self.assertNotIn("SMW Central", reply["chatMessage"])

    def test_incomplete_or_mislabelled_results_cannot_claim_a_match(self):
        for result, error in (({"title": TITLE}, ""), (MATCH, "failed"),
                              (dict(MATCH, title="Super Mario World - Unknown"), ""),
                              (dict(MATCH, author="Unknown"), ""),
                              (dict(MATCH, submission_url=details_url("123")), "")):
            self.app._dispatch_streamerbot_song_response({}, result=result, error=error)
            reply = self.app._dispatch_streamerbot_event.call_args.args[1]
            self.assertFalse(reply["songFound"])
            self.assertNotIn(TITLE, reply["chatMessage"])

    def test_bank_title_requires_live_fingerprint_and_never_invents_a_link(self):
        from smw_bank_titles import BankTitles
        bank = self.app.live_music.game.bank_titles = BankTitles()
        bank.entries = {"a"*64: "Example - Castle"}
        match = bank.resolve(("a"*64,))
        self.app.live_music.game.current.return_value = match
        self.app._handle_streamerbot_control_command("identify_current_song", {
            "directChatReply": True, "sceneName": "SNES Scene", "userName": "Viewer",
            "rewardName": "What Song Is Playing?",
        })
        self.app._start_streamerbot_live_song_lookup.assert_not_called()
        reply = self.app._dispatch_streamerbot_event.call_args.args[1]
        self.assertTrue(reply["songFound"])
        self.assertIn(match["title"], reply["chatMessage"])
        self.assertFalse(reply["songListenUrl"])
        self.assertNotIn("SMW Central", reply["chatMessage"])
        for forged in (dict(match, title=TITLE), dict(match, _bank_key="b"*64)):
            self.app._dispatch_streamerbot_song_response({}, result=forged)
            self.assertFalse(self.app._dispatch_streamerbot_event.call_args.args[1]["songFound"])

    @patch.object(tracker, "build_obs_widget_state", side_effect=dict)
    def test_obs_shows_stock_overworld_title_and_clears_on_disconnect(self, build):
        app = self.app
        for name in ("author_var", "game_var", "exits_var", "death_counter_var",
                     "total_death_counter_var", "game_timer_var", "level_timer_var"):
            setattr(app, name, Mock(get=Mock(return_value="")))
        app.obs_widget_state_lock = threading.Lock()
        app.obs_widget_state = {}
        app.obs_widget_server = None
        app.obs_widget_completed_exits = app.obs_widget_total_exits = 0
        app._retroachievements_overview_summary = app.smwcentral_spc_native_state = {}
        app.connection_is_connected = True
        app._refresh_obs_widget_state()
        self.assertEqual(app.obs_widget_state["music"], "Overworld · " + TITLE)
        app.connection_is_connected = False
        app._refresh_obs_widget_state()
        self.assertEqual(app.obs_widget_state["music"], "")

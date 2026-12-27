"""Offline tests for the desktop shared music catalog controls."""

import inspect
import queue
import unittest
from unittest import mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smwc_music_index as music


CATALOG = {
    "ok": True, "catalog": "smwcentral", "track_count": 12345,
    "cloud_updated_at": "2026-08-29T21:31:04Z",
}
STATUS = {
    **CATALOG, "refresh_state": "idle", "last_checked_at": "2026-08-31T16:00:00Z",
    "next_check_at": "2026-09-01T16:00:00Z", "manual_available_at": "2026-08-31T22:00:00Z",
}


class SharedCatalogRefreshTests(unittest.TestCase):
    def setUp(self):
        self.api = self.enterContext(mock.patch.object(music, "_community_api_json", return_value=STATUS))
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = mock.Mock()
        app.music_index_events = queue.Queue()
        app.music_index_manual_pending = app.music_index_manual_active = False
        app.music_index_next_check_after_id = app.music_index_poll_after_id = None
        app.music_index_update_thread = app.music_identifier_thread = None
        app.music_index_details = {}
        app.music_index_status_var = mock.Mock()
        app.music_index_last_update_var = mock.Mock()
        app.music_index_next_update_var = mock.Mock()
        app.music_identifier_status_var = mock.Mock()
        app.music_identifier_detail_var = mock.Mock()
        app._translate_ui_text = str
        app._music_identifier_page_is_open = lambda: True

    def finish(self):
        self.app.music_index_update_thread.join(2)
        self.assertFalse(self.app.music_index_update_thread.is_alive())
        self.app._poll_music_index_events()

    def routes(self):
        return [(call.args[1], call.kwargs.get("payload")) for call in self.api.call_args_list]

    def test_identification_and_background_status_are_read_only(self):
        self.assertFalse(self.app._start_music_identifier(automatic=True))
        self.finish()
        self.app._start_music_index_update_check()
        self.finish()
        self.assertEqual(self.routes(), [("v1/music/catalog", None)] * 2)
        self.assertEqual(self.app.music_index_details["next_check_at"], STATUS["next_check_at"])
        self.assertEqual(self.app.music_index_details["manual_available_at"], STATUS["manual_available_at"])
        text = self.app.music_index_last_update_var.set.call_args.args[0]
        self.assertIn("Aug 29, 2026 at 9:31 PM UTC", text)
        self.assertIn("Last successful shared check: Aug 31, 2026 at 4:00 PM UTC", text)

    def test_click_during_get_and_double_click_request_only_one_refresh_then_poll_get(self):
        self.assertIn("command=lambda: self._start_music_index_update_check(manual=True)",
                      inspect.getsource(tracker.TrackerApp._build_music_identifier_panel))
        self.api.side_effect = [STATUS, dict(STATUS, refresh_state="queued"),
                                dict(STATUS, refresh_state="running"), STATUS]
        self.app._start_music_index_update_check()
        self.app._start_music_index_update_check(manual=True)
        self.app._start_music_index_update_check(manual=True)
        self.finish()
        self.app._start_music_index_update_check(manual=True)
        self.finish()
        for state in ("queued", "running"):
            self.assertEqual(self.app.music_index_details["refresh_state"], state)
            self.assertTrue(self.app.music_index_details["cloud_only"])
            delay, callback = self.app.root.after.call_args.args
            self.assertEqual(delay, 60_000)
            callback()
            self.finish()
        self.assertEqual(self.routes(), [
            ("v1/music/catalog", None), ("v1/music/catalog/refresh", {}),
            ("v1/music/catalog", None), ("v1/music/catalog", None),
        ])

    def test_legacy_server_falls_back_to_read_only_status_without_faking_a_scan(self):
        self.api.side_effect = [music.MusicIndexError("unavailable"), CATALOG]
        self.app._start_music_index_update_check(manual=True)
        self.finish()
        self.assertEqual(self.routes(), [("v1/music/catalog/refresh", {}), ("v1/music/catalog", None)])
        self.assertTrue(self.app.music_index_details["cloud_only"])
        self.assertNotIn("Last successful", self.app._music_index_last_update_text())
        self.assertIn("unconfirmed", self.app.music_index_status_var.set.call_args.args[0])

    def test_failed_scan_or_status_outage_does_not_disable_existing_music_lookup(self):
        self.api.side_effect = [dict(STATUS, refresh_state="failed"), music.MusicIndexError("offline")]
        self.app._start_music_index_update_check()
        self.finish()
        self.assertIn("failed", self.app._music_index_ready_text())
        self.app._start_music_index_update_check()
        self.finish()
        self.assertTrue(self.app.music_index_details["cloud_only"])
        self.assertIn("unavailable", self.app.music_index_next_update_var.set.call_args.args[0])

"""No live requests or Tk windows are needed to exercise the startup queue."""

from datetime import datetime, timezone
import json
import queue
import sqlite3
import threading
import unittest
from unittest import mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class StartupWaitingCatalogTests(unittest.TestCase):
    def setUp(self):
        self.metadata = {}
        self.db = mock.Mock()
        self.db.metadata.side_effect = self.metadata.copy
        self.db.set_metadata.side_effect = self.metadata.__setitem__
        self.db.load_catalog.return_value = [{"smwc_id": "1", "is_waiting": True}]
        self.db.catalog_status_counts.return_value = {"moderated": 10}
        self.fetch = self.enterContext(mock.patch.object(
            tracker, "fetch_smwcentral_catalog",
            return_value={"complete": True, "games": [{"smwc_id": "1"}, {"smwc_id": "2"}]},
        ))
        self.enterContext(mock.patch.object(tracker, "github_catalog_get_json",
                                            return_value={"hack_count": 12}))
        self.enterContext(mock.patch.object(tracker, "save_config"))
        self.now = datetime.now(timezone.utc)
        self.clock = self.enterContext(mock.patch.object(tracker.time, "time",
                                                          return_value=self.now.timestamp()))

    def app(self, **settings):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {"last_smwcentral_automatic_refresh": self.now.isoformat(), **settings}
        app.stats_db = self.db
        app.event_queue = queue.Queue()
        return app

    def check(self, app, force=False):
        app._catalog_freshness_worker(1, threading.Event(), force=force)
        event = app.event_queue.get_nowait()
        self.assertEqual(event["available"], 2)
        return event["waiting_available"]

    def test_due_refresh_reads_queue_once_and_surfaces_new_entries(self):
        app = self.app(last_smwcentral_automatic_refresh="")
        self.assertIsNone(self.check(app))
        self.fetch.assert_not_called()
        app.automatic_catalog_refresh_cancel_event = threading.Event()
        app.root = mock.Mock()
        app.worker = app.game_library_dialog = None
        app.catalog_freshness_state = "ready"
        app.catalog_new_moderated_count = 0
        app.catalog_new_hacks_label = mock.Mock()
        app.catalog_new_hacks_var = mock.Mock()
        app.status_var = mock.Mock()
        app._format_ui_text = lambda text, **values: text.format(**values)
        app._refresh_catalog_notification_badges = mock.Mock()
        app._refresh_database_status = mock.Mock()
        self.db.refresh_waiting_from_smwcentral.return_value = {"new": 1}
        with mock.patch.object(tracker, "refresh_catalog_from_smwcentral_site", return_value={}):
            app._automatic_catalog_refresh_worker()
        self.fetch.assert_called_once_with(app.automatic_catalog_refresh_cancel_event, None, waiting=True)
        self.db.refresh_waiting_from_smwcentral.assert_called_once()
        self.metadata["Waiting New Since Last Refresh"] = "1"
        app.root.after.call_args.args[1]()
        self.assertTrue(app._catalog_notification_flags()[1])
        self.assertIn("1 new waiting", app.catalog_new_hacks_var.set.call_args.args[0])
        app.catalog_new_hacks_label.configure.assert_called_once_with(fg=tracker.THEME["bad"])

    def test_check_remains_enabled_and_preserves_alert_on_rapid_reopen(self):
        self.assertEqual(self.check(self.app()), 1)
        self.assertEqual(self.check(self.app(smwc_automatic_refresh_enabled=False)), 1)
        self.fetch.assert_called_once()
        self.clock.return_value += 300
        self.fetch.return_value["games"] = []
        self.assertEqual(self.check(self.app()), 0)
        self.assertEqual(self.fetch.call_count, 2)

    def test_forced_check_bypasses_cache_and_import_supersedes_it(self):
        self.assertEqual(self.check(self.app()), 1)
        self.assertEqual(self.check(self.app(last_smwcentral_automatic_refresh=""), force=True), 1)
        self.metadata["Waiting Last Refresh"] = self.now.isoformat()
        self.assertEqual(self.check(self.app(), force=True), 0)
        self.assertEqual(self.check(self.app()), 0)
        self.assertEqual(self.fetch.call_count, 2)

    def test_unusable_cache_never_blocks_a_live_alert(self):
        self.db.set_metadata.side_effect = sqlite3.OperationalError("locked")
        for value in ("bad json", "null", json.dumps(
                {"count": 9, "last_refresh": "", "checked_at": self.now.timestamp() + 2})):
            with self.subTest(value=value):
                self.metadata["Waiting Availability Check"] = value
                self.assertEqual(self.check(self.app()), 1)

    def test_failed_and_cancelled_checks_are_not_cached(self):
        self.fetch.side_effect = OSError("offline")
        self.assertIsNone(self.check(self.app()))
        self.fetch.side_effect = None
        cancelled = threading.Event()
        cancelled.set()
        self.app()._waiting_catalog_availability(self.metadata, cancelled, force=False)
        self.db.set_metadata.assert_not_called()
        self.assertEqual(self.check(self.app()), 1)
        self.assertEqual(self.fetch.call_count, 3)

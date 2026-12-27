"""Network-free checks of SMW Central request counts and server backoff."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import formatdate
import inspect
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import zipfile

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smwc_public as traffic


IMAGE = "https://dl.smwcentral.net/image/3.png"
ARCHIVE = "https://dl.smwcentral.net/example.zip"
PNG = b"\x89PNG\r\n\x1a\nfixture"


def response(data, headers=None):
    body = io.BytesIO(data)
    body.headers = headers or {}
    return body


class TrafficTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", self.folder))
        self.enterContext(patch.object(traffic, "_deadlines", {}))
        self.enterContext(patch.object(traffic, "_next_archive", 0))
        self.enterContext(patch.object(tracker, "smwc_throttle_request"))
        self.open = self.enterContext(patch.object(tracker, "urlopen"))
        self.cancel = threading.Event()

    def app(self):
        return tracker.TrackerApp.__new__(tracker.TrackerApp)

    def test_section_definitions_shared_across_threads_and_reopens(self):
        data = {"fields": [{"id": "test", "options": [{"id": "one", "name": "First"}]}]}
        self.open.return_value = response(json.dumps(data).encode())
        with ThreadPoolExecutor(max_workers=2) as pool:
            for result in pool.map(tracker.smwc_section_lookups, [self.cancel] * 2):
                self.assertEqual(result["test"]["one"], "First")
        self.assertEqual(tracker.smwc_section_lookups(self.cancel)["test"]["one"], "First")
        self.open.assert_called_once()
        self.open.return_value = response(json.dumps(data).encode())
        with patch.object(time, "time", return_value=time.time() + 86401):
            tracker.smwc_section_lookups(self.cancel)
        self.assertEqual(self.open.call_count, 2)

    def test_catalog_block_stops_all_other_pages_without_retrying(self):
        for result in (HTTPError(tracker.SMWC_API_URL, 403, "Denied", {}, None),
                       response(b" <html>Human verification</html>"),
                       HTTPError(tracker.SMWC_API_URL, 429, "Busy", {"Retry-After": "999"}, None)):
            self.open.reset_mock()
            self.open.side_effect = [result]
            with patch.dict(traffic._deadlines, {}, clear=True):
                with self.assertRaises(RuntimeError):
                    tracker.fetch_smwcentral_catalog(self.cancel)
                with self.assertRaises(RuntimeError):
                    tracker.smwc_api_json({"a": "different-page"})
                self.open.assert_called_once()
                if isinstance(result, HTTPError) and result.code == 429:
                    self.assertGreater(traffic.remaining(tracker.SMWC_API_URL), 990)

    def test_catalog_rate_limit_waits_then_gets_a_real_page(self):
        now = time.time()
        date = formatdate(now + 30, usegmt=True)
        self.open.side_effect = [
            HTTPError(tracker.SMWC_API_URL, 429, "Busy", {"Retry-After": date}, None),
            response(b'{"data":[1]}'),
        ]
        with patch.object(time, "time", return_value=now), patch.object(time, "monotonic", return_value=1) as clock:
            def advance(seconds, *_):
                self.assertGreaterEqual(seconds, 30)
                clock.return_value += seconds

            with patch.object(tracker, "smwc_cancelable_wait", side_effect=advance):
                self.assertEqual(tracker.smwc_api_json({"a": "getsectionlist"}), {"data": [1]})
        self.assertEqual(self.open.call_count, 2)

    def test_public_images_reused_after_restart_and_revalidated(self):
        self.open.side_effect = [
            response(PNG, {"ETag": '"v1"', "Cache-Control": "max-age=15"}),
            HTTPError(IMAGE, 304, "Unchanged", {"Cache-Control": "max-age=60"}, None),
            response(PNG + b"changed"),
        ]
        with patch.object(time, "time", return_value=10) as clock:
            for _ in range(3):
                self.assertEqual(self.app()._load_smwcentral_home_image_bytes(IMAGE), PNG)
            self.open.assert_called_once()
            clock.return_value += 16
            self.assertEqual(self.app()._load_smwcentral_home_image_bytes(IMAGE), PNG)
            self.assertEqual(self.open.call_args.args[0].get_header("If-none-match"), '"v1"')
            clock.return_value += 61
            self.assertEqual(self.app()._load_smwcentral_home_image_bytes(IMAGE), PNG + b"changed")
        self.assertEqual(self.open.call_count, 3)

    def test_cache_budget_private_responses_and_bad_previews(self):
        def fetch(index, data=PNG, headers=None):
            self.open.return_value = response(data, headers)
            return self.app()._load_smwcentral_home_image_bytes(IMAGE + str(index))
        with patch.object(traffic, "CACHE_LIMIT", len(PNG) * 2):
            for index in (1, 2, 3, 2, 3, 1):
                self.assertEqual(fetch(index), PNG)
            self.assertEqual(self.open.call_count, 4)
        for _ in range(2):
            self.assertEqual(fetch(4, headers={"Cache-Control": "no-store"}), PNG)
            self.assertFalse(fetch(5, b"<html>verification</html>"))
        self.assertEqual(self.open.call_count, 8)

    def test_no_queued_image_requests_after_a_rate_limit(self):
        self.open.side_effect = HTTPError(IMAGE, 429, "Busy", {"Retry-After": "300"}, None)
        app = self.app()
        for i in range(10):
            self.assertFalse(app._load_smwcentral_home_image_bytes(IMAGE + str(i)))
        self.open.assert_called_once()

    def test_manual_zip_hits_cache_and_does_not_retry_missing_or_blocked_files(self):
        file = self.folder / "game.zip"
        with zipfile.ZipFile(file, "w") as archive:
            archive.writestr("example.bps", b"BPS1-demo")
        tracker.rom_builder_download_file(ARCHIVE, file, self.cancel)
        self.open.assert_not_called()
        for result in (HTTPError(ARCHIVE, 404, "Missing", {}, None),
                       HTTPError(ARCHIVE, 403, "Forbidden", {}, None),
                       response(b"<html>Human verification required</html>")):
            self.open.reset_mock()
            self.open.side_effect = [result]
            with patch.object(traffic, "_next_archive", 0), self.assertRaises(RuntimeError):
                tracker.rom_builder_download_file(ARCHIVE, self.folder / "new.zip", self.cancel)
            self.open.assert_called_once()
            self.assertFalse((self.folder / "new.zip.part").exists())
        self.assertFalse(self.open.call_args.args[0].has_header("Cookie"))

    def test_home_feed_freshness_and_manual_refresh_coalescing(self):
        feed = {"events": [1], "fetched_at": datetime.now(timezone.utc).isoformat()}
        self.assertTrue(tracker._recent_smwcentral_home_feed_time(feed))
        with patch.object(time, "time", return_value=time.time() + 310):
            self.assertFalse(tracker._recent_smwcentral_home_feed_time(feed))
        app = self.app()
        app.smwcentral_home_feed_process = Mock()
        app.smwcentral_home_feed_process.poll.return_value = None
        with patch.object(tracker.subprocess, "Popen") as spawn:
            app._refresh_smwcentral_home_feed(None, None, Mock())
            spawn.assert_not_called()

    def test_music_identifier_does_not_load_radio_before_play(self):
        page = (inspect.getsource(tracker.TrackerApp._build_music_identifier_panel)
                + inspect.getsource(tracker.TrackerApp._activate_music_identifier_panel))
        self.assertNotIn("_preload_smwcentral_radio_player", page)
        self.assertNotIn("_open_smwcentral_webview(", page)
        app = self.app()
        app.smwcentral_webview_process = None
        app._open_smwcentral_webview = Mock()
        app._open_smwcentral_radio()
        app._open_smwcentral_webview.assert_called_once_with(
            "https://www.smwcentral.net/?p=section&s=smwmusic", mode="radio")

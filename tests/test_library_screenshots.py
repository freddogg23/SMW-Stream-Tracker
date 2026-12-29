"""Exercise the shared library and popup image queue without a window or network."""
from collections import deque
import gc
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


@unittest.skipIf(tracker.Image is None, "Pillow is optional")
class LibraryScreenshotsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Finalize any Tk variables from earlier UI tests on the main thread.
        # Otherwise a screenshot worker can run their destructors and block
        # waiting for an event loop that the previous test has already closed.
        gc.collect()

    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", folder))
        self.enterContext(patch.object(tracker.smwc_public, "_deadlines", {}))
        self.open = self.enterContext(patch.object(tracker, "urlopen", side_effect=self.response))
        self.callbacks = deque()
        self.app = self.new_app()
        self.urls = [f"https://dl.smwcentral.net/image/{n}.png" for n in range(7)]
        self.game = dict(smwc_id="42", catalog_key="SMWC:42", added_date="2026-01-01",
                         download_url="https://dl.smwcentral.net/42/test.zip", screenshots=self.urls)
        self.png = self.picture("red")

    @staticmethod
    def picture(color):
        buffer = io.BytesIO()
        tracker.Image.new("RGB", (2, 2), color).save(buffer, "PNG")
        return buffer.getvalue()

    def response(self, request, **kwargs):
        result = io.BytesIO(self.png)
        result.headers = {"Cache-Control": "public, max-age=60"}
        return result

    def new_app(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = Mock()
        app.root.after.side_effect = lambda ms, callback: self.callbacks.append(callback)

        def shutdown():
            if hasattr(app, "_hack_screenshot_pool"):
                app._hack_screenshot_pool.shutdown(wait=True, cancel_futures=True)

        self.addCleanup(shutdown)
        return app

    def drain(self):
        deadline = time.monotonic() + 3
        while self.callbacks:
            self.assertLess(time.monotonic(), deadline)
            self.callbacks.popleft()()
            time.sleep(0.002)

    def load(self, app, game):
        show = Mock()
        app._queue_hack_screenshots(game["screenshots"], lambda: True, show, game=game)
        self.drain()
        show.assert_called_once_with([(url, self.png) for url in game["screenshots"]], 0)

    def test_submission_preview_and_gallery_share_images_after_reopening(self):
        preview, gallery = Mock(), Mock()
        self.app._queue_hack_screenshots(self.urls[:4], lambda: True, preview, game=self.game)
        self.app._queue_hack_screenshots(self.urls, lambda: True, gallery, game=self.game)
        self.drain()
        preview.assert_called_once_with([(url, self.png) for url in self.urls[:4]], 0)
        gallery.assert_called_once_with([(url, self.png) for url in self.urls], 0)
        self.assertCountEqual([c.args[0].full_url for c in self.open.call_args_list], self.urls)
        self.open.reset_mock()
        # Recreate all per-window/in-memory state well beyond the carousel's TTL.
        updated = dict(self.game, rating=4.3, smwc_rating=4.3, status="Playing",
                       game_deaths=111, last_played="2027-01-01")
        with patch.object(time, "time", return_value=time.time() + 366 * 86400):
            self.load(self.new_app(), updated)
        self.open.assert_not_called()

    def test_old_queue_snapshot_uses_current_submission_and_ignores_duplicate_titles(self):
        self.app.stats_db = Mock()
        self.app.stats_db.get_catalog_game.return_value = dict(self.game)
        self.app.hack_catalog = [dict(catalog_key="SMWC:1", smwc_id="1", title="Test"),
                                 dict(self.game, title="Test")]
        stale = dict(smwc_id="42", title="Test", screenshots=[self.urls[2]], added_date="1999-12-31")
        record = self.app._resolved_hack_details_record(stale)
        self.app.stats_db.get_catalog_game.assert_called_once_with("SMWC:42")
        self.assertEqual(record["screenshots"], self.urls)
        self.assertEqual(record["added_date"], self.game["added_date"])
        wrong = {"id": 1, "name": "Test", "images": self.urls}
        with patch.object(tracker, "smwc_api_json", return_value={"data": [wrong]}):
            self.assertIsNone(tracker.fetch_smwcentral_hack_feature_metadata(stale))

    def test_changed_submission_invalidates_memory_and_disk_even_for_same_image_url(self):
        original = dict(self.game, screenshots=self.urls[:1])
        self.load(self.app, original)
        revised = dict(original, added_date="2026-02-01")
        self.png = self.picture("blue")
        self.load(self.app, revised)
        self.load(self.new_app(), revised)
        self.assertEqual(self.open.call_count, 2)

        replaced = dict(revised, download_url="https://dl.smwcentral.net/42/replacement.zip")
        self.png = self.picture("green")
        self.load(self.new_app(), replaced)
        self.assertEqual(self.open.call_count, 3)
        self.png = self.picture("yellow")
        new_screenshot = dict(replaced, screenshots=self.urls[1:2])
        self.load(self.new_app(), new_screenshot)
        self.load(self.new_app(), new_screenshot)
        self.assertEqual(self.open.call_count, 4)
        self.assertEqual(self.open.call_args.args[0].full_url, self.urls[1])

    def test_revised_submission_does_not_join_or_get_replaced_by_previous_download(self):
        original = dict(self.game, screenshots=self.urls[:1])
        revised = dict(original, added_date="2026-02-01")
        started, release = threading.Event(), threading.Event()
        old = Mock()
        current = True

        def delayed(request, **kwargs):
            response = self.response(request)
            if not started.is_set():
                started.set()
                release.wait(timeout=5)
            return response

        self.open.side_effect = delayed
        self.app._queue_hack_screenshots(original["screenshots"], lambda: current, old, game=original)
        try:
            self.assertTrue(started.wait(timeout=2))
            current = False
            self.png = self.picture("blue")
            self.load(self.app, revised)
        finally:
            release.set()
        self.app._hack_screenshot_pool.shutdown(wait=True)
        old.assert_not_called()
        self.load(self.new_app(), revised)
        self.assertEqual(self.open.call_count, 2)

    def test_preview_and_popup_share_requests_and_keep_order(self):
        preview = Mock()
        gallery = Mock()
        main = threading.get_ident()
        checks = []

        def is_current():
            checks.append(threading.get_ident())
            return True

        with patch.object(
            tracker.smwc_public, "fetch_preview", return_value=(self.png, time.time() + 60)
        ) as fetch:
            self.app._queue_hack_screenshots(self.urls[:4], is_current, preview)
            self.app._queue_hack_screenshots(self.urls, is_current, gallery)
            self.drain()

        self.assertEqual(set(checks), {main})
        self.assertCountEqual([call.args[0] for call in fetch.call_args_list], self.urls)
        preview.assert_called_once_with([(url, self.png) for url in self.urls[:4]], 0)
        gallery.assert_called_once_with([(url, self.png) for url in self.urls], 0)

    def test_stale_selection_drops_remaining_downloads_and_callback(self):
        show = Mock()
        active = True
        self.app._load_smwcentral_home_image_bytes = Mock(return_value=self.png)
        self.app._queue_hack_screenshots(self.urls, lambda: active, show)
        active = False
        self.drain()
        self.assertLessEqual(self.app._load_smwcentral_home_image_bytes.call_count, 2)
        show.assert_not_called()

    def test_error_page_and_empty_response_do_not_hide_valid_images(self):
        show = Mock()
        data = dict(zip(self.urls, [b"", self.png, b"<html>Verify</html>", self.png]))
        self.app._load_smwcentral_home_image_bytes = data.__getitem__
        self.app._queue_hack_screenshots(self.urls[:4], lambda: True, show)
        self.drain()
        show.assert_called_once_with([(self.urls[1], self.png), (self.urls[3], self.png)], 2)

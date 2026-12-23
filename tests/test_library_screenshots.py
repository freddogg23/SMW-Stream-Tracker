"""Exercise the shared library and popup image queue without a window or network."""
from collections import deque
import io
import threading
import time
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


@unittest.skipIf(tracker.Image is None, "Pillow is optional")
class LibraryScreenshotsTests(unittest.TestCase):
    def setUp(self):
        self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        self.callbacks = deque()
        self.app.root = Mock()
        self.app.root.after.side_effect = lambda ms, callback: self.callbacks.append(callback)
        self.urls = [f"https://dl.smwcentral.net/image/{n}.png" for n in range(7)]
        buffer = io.BytesIO()
        tracker.Image.new("RGB", (2, 2)).save(buffer, "PNG")
        self.png = buffer.getvalue()

    def tearDown(self):
        if hasattr(self.app, "_hack_screenshot_pool"):
            self.app._hack_screenshot_pool.shutdown(wait=True, cancel_futures=True)

    def drain(self):
        deadline = time.monotonic() + 3
        while self.callbacks:
            self.assertLess(time.monotonic(), deadline)
            self.callbacks.popleft()()
            time.sleep(0.002)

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

"""Exercise permanent gallery storage with synthetic image responses and a temporary cache."""
import io
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from PIL import Image

import smwc_public as cache


URL = "https://dl.smwcentral.net/screens/42.png"


def image_bytes(color):
    out = io.BytesIO()
    Image.new("RGB", (48, 32), color).save(out, "PNG")
    return out.getvalue()


def response(data, **headers):
    result = io.BytesIO(data)
    result.headers = headers
    return result


class ScreenshotCacheTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.app_urlopen = Mock()
        self.red, self.blue = image_bytes("red"), image_bytes("blue")
        self.v1 = cache.screenshot_revision({"smwc_id": 5}, [URL])
        self.v2 = cache.screenshot_revision({"smwc_id": "5"}, [URL, URL+"?second"])

    def load(self, revision=None, url=URL):
        return cache.fetch_preview(url, self.folder, self.app_urlopen, revision=revision)[0]

    def test_old_expired_images_are_adopted_and_survive_carousel_eviction(self):
        self.app_urlopen.return_value = response(self.red, **{"Cache-Control": "max-age=0"})
        self.assertEqual(self.load(), self.red)
        self.assertEqual(self.load(self.v1), self.red)
        self.app_urlopen.assert_called_once()
        with patch.object(cache, "CACHE_LIMIT", len(self.blue)):
            self.app_urlopen.return_value = response(self.blue)
            self.load(url=URL+"?carousel")
        self.assertEqual(self.load(self.v1), self.red)
        self.assertEqual(cache.cached_preview(URL, self.folder), self.red)
        self.assertEqual(self.app_urlopen.call_count, 2)

    def test_only_a_changed_submission_uses_conditional_requests(self):
        self.app_urlopen.side_effect = [
            response(self.red, ETag='"a"'),
            HTTPError(URL, 304, "Unchanged", {}, None),
            response(self.blue),
        ]
        self.assertEqual(self.load(self.v1), self.red)
        self.assertEqual(self.load(self.v2), self.red)
        self.assertEqual(self.load(self.v2), self.red)
        self.assertEqual(self.app_urlopen.call_count, 2)
        self.assertEqual(self.app_urlopen.call_args.args[0].get_header("If-none-match"), '"a"')
        v3 = cache.screenshot_revision({"smwc_id": 5, "added_date": "2026-08-05"}, [URL])
        self.assertEqual(self.load(v3), self.blue)
        self.assertEqual(cache.cached_preview(URL, self.folder), self.blue)

    def test_malformed_replacement_retains_last_good_image_and_corruption_is_repairable(self):
        self.app_urlopen.side_effect = [response(data) for data in (
            self.red, self.blue[:15], self.blue, self.red)]
        self.assertEqual(self.load(self.v1), self.red)
        self.assertFalse(self.load(self.v2))
        self.assertEqual(cache.cached_preview(URL, self.folder), self.red)
        self.assertEqual(self.load(self.v2), self.blue)
        db = sqlite3.connect(self.folder / "SMWCentralPreviews.sqlite3")
        try:
            with db:
                db.execute("UPDATE screenshots SET data=?", (self.blue[:15],))
        finally:
            db.close()
        self.assertEqual(self.load(self.v2), self.red)
        self.assertEqual(self.app_urlopen.call_count, 4)

    def test_private_and_unrelated_images_are_not_saved(self):
        for flags, url in (("no-store", URL), ("private", URL), ("", "https://example.org/pic.png")):
            for _ in range(2):
                self.app_urlopen.return_value = response(self.red, **{"Cache-Control": flags})
                self.assertEqual(self.load(self.v1, url), self.red)
                self.assertFalse(cache.cached_preview(url, self.folder))
        self.assertEqual(self.app_urlopen.call_count, 6)

"""The queue uses the right game's local gallery, without any web requests."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import smwc_public
from smw_dashboard_previews import DashboardPreviews, _load_thumbnail, _sources
from smw_star_road_art import game_thumbnail


RED = "https://dl.smwcentral.net/screens/1.png"
BLUE = "https://dl.smwcentral.net/screens/2.png"


def fixture(folder, url, color):
    response = io.BytesIO()
    Image.new("RGB", (256, 224), color).save(response, "PNG")
    response.seek(0)
    response.headers = {}
    smwc_public.fetch_preview(url, folder, Mock(return_value=response))


class PreviewTests(unittest.TestCase):
    def test_already_loaded_gallery_image_works_without_a_disk_cache(self):
        image = io.BytesIO()
        Image.new("RGB", (256, 224), "red").save(image, "PNG")
        with patch.object(smwc_public, "cached_preview") as disk, patch.object(smwc_public, "fetch_preview") as web:
            result = _load_thumbnail(None, (RED,), {RED: image.getvalue()})
            self.assertEqual(result.getpixel((0, 0)), (255, 0, 0))
            disk.assert_not_called()
            web.assert_not_called()

    def test_snapshot_uses_catalog_identity_instead_of_ambiguous_title(self):
        catalog = [
            {"title": "Same Title", "smwc_id": 1, "screenshots": [RED]},
            {"title": "Same Title", "smwc_id": 2, "screenshots": [BLUE]},
        ]
        rows = [{"title": "Same Title", "catalog_key": "SMWC:2"},
                {"title": "Same Title"}, {"screenshots": [RED]}, {}]
        self.assertEqual(_sources(rows, catalog), [(BLUE,), (), (RED,), ()])

    def test_cached_art_uses_first_valid_screenshot_and_handles_unavailable_images(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        fixture(folder, BLUE, "blue")
        invalid = io.BytesIO(b"\x89PNG\r\n\x1a\nbroken")
        invalid.headers = {}
        smwc_public.fetch_preview(RED, folder, Mock(return_value=invalid))
        with patch.object(smwc_public, "fetch_preview") as fetch:
            self.assertIsNone(_load_thumbnail(folder, (RED,)))
            image = _load_thumbnail(folder, (RED, BLUE))
            self.assertEqual(game_thumbnail(image, 40, 30).getpixel((20, 15)), (0, 0, 255, 255))
            self.assertEqual(game_thumbnail(None, 40, 30).size, (40, 30))
            fetch.assert_not_called()

    def test_new_gallery_image_refreshes_both_dashboards_and_follows_queue_changes(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        errors = []
        root.report_callback_exception = lambda _, exc, tb: errors.append(exc)
        folder = Path(self.enterContext(TemporaryDirectory()))
        app = SimpleNamespace(root=root, _ui_px=round, _star_road=Mock(),
                              stream_dashboard_queue_games=[{"smwc_id": "42"}], hack_catalog=[])
        controller = app._dashboard_previews = DashboardPreviews(app, folder)
        label = tk.Label(root, text="01")
        title = tk.StringVar(master=root, value="Same Title")
        controller.attach(label, title, "queue", 0)
        row = ("queue", 0)

        def drain():
            deadline = time.monotonic() + 3
            while controller.update_job or controller.poll_job:
                root.update()
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.003)
            self.assertFalse(errors)

        drain()
        self.assertFalse(label.cget("image"))
        fixture(folder, RED, "red")
        fixture(folder, BLUE, "blue")
        app.hack_catalog = [{"smwc_id": 42, "screenshots": [RED]}]
        with patch.object(smwc_public, "fetch_preview") as fetch:
            controller.refresh([(RED, b"")])
            drain()
            self.addCleanup(app._hack_screenshot_pool.shutdown)
            self.assertEqual(controller.images[row].getpixel((0, 0)), (255, 0, 0))
            self.assertTrue(label.cget("image"))
            app._star_road.refresh.assert_called()
            with patch("smw_dashboard_previews._sources") as resolve:
                title.set(title.get())
                drain()
                resolve.assert_not_called()
            app.stream_dashboard_queue_games = [{"screenshots": [BLUE]}]
            title.set(title.get())
            drain()
            self.assertEqual(controller.images[row].getpixel((0, 0)), (0, 0, 255))
            app.stream_dashboard_queue_games = [{}]
            title.set("Choose from Game Library")
            drain()
            self.assertFalse(label.cget("image"))
            self.assertNotIn(row, controller.images)
            fetch.assert_not_called()

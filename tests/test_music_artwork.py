import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request

from PIL import Image

import smw_music_artwork as art


def picture(size=(250, 240)):
    stream = io.BytesIO()
    Image.new("RGB", size, "green").save(stream, "JPEG")
    return stream.getvalue()


class Artwork(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "covers"

    def test_only_original_source_prefix_is_used(self):
        for title, expected in (
            ("SMW - Cave", "Super Mario World"),
            ("Shin Megami Tensei (SNES) - Law", "Shin Megami Tensei"),
            ("Black/Matrix 00 - Brute Force", "Black Matrix 00"),
            ("Seiken Densetsu 2 - Theme", "Secret of Mana"),
            ("Final Fantasy 7 - Theme", "Final Fantasy VII"),
            ("Mario Bros. (GBA) - Theme", "Mario Bros."),
            ("Donkey Kong Country 2 - Song — SMW - Other", "Donkey Kong Country 2: Diddy's Kong Quest"),
            ("Yoshi’s Island Soundtrack — Flower Garden", "Super Mario World 2: Yoshi's Island"),
            ("Super Mario World 2: Yoshi's Island OST", "Super Mario World 2: Yoshi's Island"),
            ("DELTARUNE – Black Knife", "Deltarune"),
            ("Mega Man X - Intro", "Mega Man X"),
            ("Kirby &amp; Friends - Song", "Kirby & Friends"),
            ("Original - Theme", ""), ("Unknown - Song", ""),
            ("Water", ""), ("Super Mario World", ""), ("", ""),
        ):
            with self.subTest(title=title):
                self.assertEqual(art.original_game({"title": title, "game": "Hack"}), expected)
        self.assertEqual(art.original_game({"stock": True, "title": "Castle"}), "Super Mario World")
        self.assertEqual(art.original_game({"hack": "SMW"}), "")

    @patch.object(art, "_get")
    def test_known_cover_bypasses_search_and_is_cached(self, download):
        download.return_value = picture()
        image = art.load_cover(self.folder, "SMRPG")
        self.assertEqual(image.size, (250, 240))
        self.assertEqual(image.mode, "RGBA")
        path = art.COVERS["Super Mario RPG: Legend of the Seven Stars"]
        self.assertEqual(download.call_args.args[0], f"https://coverartarchive.org/{path}/front-250")
        again = art.load_cover(self.folder, "Super Mario RPG")
        self.assertEqual(again.size, image.size)
        download.assert_called_once()

    @patch.object(art, "_next_search", 0)
    @patch.object(art, "_get")
    def test_search_accepts_only_exact_soundtrack(self, download):
        target = "aa5255f1-b1d4-4bdc-b55e-28eeff101729"
        good = {"title": "My Game: Original Soundtrack", "id": target, "secondary-types": ["Soundtrack"]}
        other = dict(good, id="be142529-b1b2-48a0-9513-613c7916ca12")
        groups = [dict(other, title="My Game II OST"), dict(other, title="My Game Covers"),
                  dict(other, **{"secondary-types": []}), dict(other, id="../bad"), good]
        download.side_effect = [json.dumps({"release-groups": groups}), picture()]
        self.assertIsNotNone(art.load_cover(self.folder, "My Game"))
        self.assertIn("status%3Aofficial", download.call_args_list[0].args[0])
        self.assertEqual(download.call_args.args[0], f"https://coverartarchive.org/release-group/{target}/front-250")

    @patch.object(art, "_alternate_cover", return_value=None)
    @patch.object(art, "_search", return_value=None)
    def test_miss_expires(self, search, alternate):
        self.assertIsNone(art.load_cover(self.folder, "No Cover"))
        self.assertIsNone(art.load_cover(self.folder, "No Cover"))
        search.assert_called_once()
        os.utime(next(self.folder.glob("*.miss")), (0, 0))
        art.load_cover(self.folder, "No Cover")
        self.assertEqual(search.call_count, 2)
        self.assertEqual(alternate.call_count, 2)

    @patch.object(art, "_alternate_cover", return_value=None)
    @patch.object(art, "_get")
    def test_invalid_or_oversized_images_and_timeouts(self, download, alternate):
        download.side_effect = [b"html", picture((1000, 1000)), TimeoutError()]
        for game in ["SMW", "Super Mario 64", "Donkey Kong"]:
            self.assertIsNone(art.load_cover(self.folder, game))
            self.assertIsNone(art.load_cover(self.folder, game))
        self.assertEqual(download.call_count, 3)
        self.assertFalse(list(self.folder.glob("*.png")))

    @patch.object(art, "_get")
    def test_direct_soundtrack_covers_ignore_old_failure_markers(self, download):
        download.return_value = picture()
        self.folder.mkdir()
        for game in ("Shin Megami Tensei", "Secret of Mana", "Final Fantasy VII", "Mega Man X3"):
            ref = art.COVERS[game]
            for key in (art._key(game), ref):
                token = art.hashlib.sha256(key.encode()).hexdigest()
                (self.folder/(token + ".retry")).touch()
            self.assertIsNotNone(art.load_cover(self.folder, game))
            self.assertEqual(download.call_args.args[0], f"https://coverartarchive.org/{ref}/front-250")
        self.assertEqual(download.call_count, 4)

    @patch.object(art, "_search", side_effect=art.HTTPError("url", 503, "Busy", {}, None))
    @patch.object(art, "_get")
    def test_second_catalog_only_accepts_the_matching_soundtrack(self, download, search):
        url = "https://cdn-images.dzcdn.net/images/cover/" + "b"*32 + "/250x250-000000-80-0-0.jpg"
        album = dict(title="Chrono Cross Original Soundtrack", record_type="album", cover_medium=url)
        wrong = [dict(album, title="Chrono Cross II Original Soundtrack"),
                 dict(album, title="Chrono Cross (Piano Game Soundtrack)"),
                 dict(album, record_type="single"),
                 dict(album, cover_medium="https://example.com/art.jpg")]
        download.side_effect = [json.dumps({"data": wrong + [album]}), picture()]
        self.assertIsNotNone(art.load_cover(self.folder, "Chrono Cross"))
        self.assertIn("search/album?", download.call_args_list[0].args[0])
        self.assertEqual(download.call_args.args[0], url)
        self.assertIsNotNone(art.load_cover(self.folder, "Chrono Cross"))
        self.assertEqual(download.call_count, 2)
        self.assertEqual(search.call_count, 1)

    @patch.object(art, "_search", side_effect=TimeoutError())
    @patch.object(art, "_alternate_cover", side_effect=[None, Image.new("RGB", (120, 120))])
    def test_unavailable_service_does_not_hide_the_cover_for_a_day(self, backup, search):
        self.assertIsNone(art.load_cover(self.folder, "Example"))
        self.assertIsNone(art.load_cover(self.folder, "Example"))
        self.assertEqual(backup.call_count, 1)
        os.utime(next(self.folder.glob("*.retry")), (0, 0))
        self.assertIsNotNone(art.load_cover(self.folder, "Example"))
        self.assertEqual(backup.call_count, 2)

    def test_redirect_hosts(self):
        req = Request("https://coverartarchive.org/example")
        redirect = art._CoverRedirect()
        for url in ("http://archive.org/x", "https://archive.org.evil.org/x", "https://foo@archive.org/x",
                    "https://archive.org:81/x", "https://fakearchive.org/x"):
            with self.assertRaises(ValueError):
                redirect.redirect_request(req, None, 307, "", {}, url)
        url = "https://ia123.archive.org/cover-250.jpg"
        self.assertEqual(redirect.redirect_request(req, None, 307, "", {}, url).full_url, url)

    @patch.object(art, "_next_search", 0)
    @patch.object(art, "_get", return_value=b"{}")
    @patch("smw_music_artwork.time.sleep")
    @patch("smw_music_artwork.time.monotonic", return_value=100)
    def test_searches_throttled(self, clock, sleep, download):
        art._search("Name One")
        art._search("Name Two")
        sleep.assert_called_once()
        self.assertGreaterEqual(sleep.call_args.args[0], 1)


if __name__ == "__main__":
    unittest.main()

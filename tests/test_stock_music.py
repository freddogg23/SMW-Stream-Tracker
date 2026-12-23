"""Original-song lookup tests, with no ROMs, samples or network requests."""

import struct
import unittest

from smw_game_music import song_keys
from smw_stock_music import _STOCK_TITLES, stock_song


class StockMusicTests(unittest.TestCase):
    def test_overworld_and_submap_are_distinct_without_submission_links(self):
        for digest, title in (
            ("4b489957a778ce5eefa38e047ec711aa838a49fb02413127c7d591e28673d9ff", "Overworld"),
            ("c5f398617df2d0772f91ddf21f4c08171f82cd45d2d39750e59dbc02abc79f09", "Yoshi's Island"),
            ("67cdf6c98c074eeacb674df97ae82f5911e5204b795debaf89309d9b64c36390", "Special World"),
        ):
            with self.subTest(title=title):
                result = stock_song(("0" * 64, digest))
                self.assertEqual(result, {
                    "title": f"Super Mario World - {title}",
                    "author": "Koji Kondo",
                    "strategy": "Stock SMW",
                })
                result.clear()
                self.assertEqual(stock_song(("1" * 64, digest))["author"], "Koji Kondo")

    def test_similar_bowser_scenes_must_not_merge(self):
        scene2 = "4fc2416b84a76eee1402b1612e4463a986733b16f83b169bb4083f337388f382"
        scene3 = "09d4818009080bba0497ccd7f4387dfbecd49d6bde4c4e14f5a0c6acd832ba40"
        self.assertEqual(stock_song(("a" * 64, scene2))["title"], "Super Mario World - Bowser Scene 2")
        self.assertEqual(stock_song(("b" * 64, scene3))["title"], "Super Mario World - Bowser Scene 3")

    def test_only_a_full_relative_key_can_match(self):
        digest = "9532cffa5259a01ddac6ed01b9997411f0d3d445fb82c37ccd6cfcdfc9ae4e19"
        for keys in ((), (digest,), ("0" * 64, digest[:-1]), (digest, "f" * 64, digest)):
            self.assertEqual(stock_song(keys), {})
        self.assertEqual(len(_STOCK_TITLES), 30)
        self.assertEqual(len(set(_STOCK_TITLES.values())), 30)
        for key in _STOCK_TITLES:
            self.assertRegex(key, r"^[a-f0-9]{64}$")

    def test_reference_format_still_matches_the_sequence_normalizer(self):
        # Synthetic phrase and channel. A change to the relative format
        # requires revalidating the stock table before shipping it.
        for loop, expected in (
            (False, "2efb8133cd46786c8e39fc46f2dc53ed9e8de9ceea8af74fc34669f4974fde0a"),
            (True, "6362c10ebe5841a4c50fdbc25258bfe967ee5ea93e5200017ccc15495a6b17a3"),
        ):
            for base in (0x2941, 0x3120):
                data = bytearray(128)
                offset = 6 if loop else 4
                struct.pack_into("<HH", data, 0, base + offset, 255 if loop else 0)
                if loop:
                    struct.pack_into("<H", data, 4, base)
                struct.pack_into("<H", data, offset, base + offset + 16)
                data[offset+16:offset+96] = bytes(range(1, 81))
                keys = song_keys(bytes(data), base)
                self.assertEqual(keys[1], expected)
                self.assertEqual(stock_song(keys), {})

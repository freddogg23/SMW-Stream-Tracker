"""Synthetic short-cue checks. No audio, game data or service access."""
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from release_tools.build_short_music import tables
from smw_game_music import details_url, read_rom
from smw_music_candidates import candidates
import smw_music_short as short
from smw_stock_music import _STOCK_TITLES, verified_stock_title
from tests.test_game_music import rom_data


FIRST, KEY, OTHER = ("a" * 64, "b" * 64, "c" * 64)
CATALOG = {KEY: {"title": "A distinctive cue", "submission_id": "9", "spc_filename": "fixture.spc"}}


def opaque(seed):
    # Opaque, deterministic bytes satisfying the parser's event and duration ranges.
    return bytes((value % 37) + (128 if i % 2 == 0 else 1)
                 for i, value in enumerate(sha256(seed).digest()[:24]))


LEFT, RIGHT = opaque(b"left"), opaque(b"right")
PARTS = (LEFT, RIGHT) + (b"",) * 6
DIGEST = short.fingerprint(PARTS)


class ShortTests(unittest.TestCase):
    def test_requires_two_independent_channels_with_substantial_pitched_material(self):
        self.assertIsNotNone(DIGEST)
        duplicate = bytes(n + 8 if i % 2 == 0 else n for i, n in enumerate(LEFT))
        for bad in ((), (LEFT,), (LEFT, LEFT), (LEFT, duplicate), (LEFT, RIGHT[:8]),
                    (LEFT, RIGHT[:-1]), (LEFT, bytes([200, 3]) * 20),
                    (LEFT,) + (b"",) * 7 + (RIGHT,), (LEFT, RIGHT + b"\x80\x00"),
                    (LEFT, RIGHT + b"\xff\x01"), (bytes([142, 7]) * 30, RIGHT)):
            self.assertIsNone(short.fingerprint(bad))

    def test_exact_boundaries_duration_and_other_voices_all_matter(self):
        changed = bytearray(LEFT)
        changed[1] += 1
        for other in ((RIGHT, LEFT), (bytes(changed), RIGHT), (LEFT, RIGHT, b"\xc9\x10"),
                      (LEFT, b"", RIGHT), PARTS + (b"",) * 8):
            self.assertNotEqual(short.fingerprint(other), DIGEST)

    def test_scanner_uses_same_verified_rows_and_never_upgrades_short_to_full(self):
        with patch("smw_music_score._voices", return_value=PARTS):
            rom = rom_data()
            _, layout = read_rom(rom)
            key = layout[10][0]
            self.assertNotIn(DIGEST, layout[10])
            check = short.ShortChecks({key})
            self.assertFalse(list(candidates(rom, layout, {key}, short=check)))
        with patch.object(short, "bundled_short", return_value={DIGEST: (KEY, "9")}):
            self.assertEqual(check.matches(CATALOG)[key]["submission_url"], details_url("9"))
            self.assertFalse(check.matches({}))
            self.assertFalse(check.matches({KEY: None}))
            self.assertFalse(check.matches(dict(CATALOG, **{key: None})))
            self.assertFalse(check.matches({KEY: dict(CATALOG[KEY], submission_id="99")}))
            check(key, (RIGHT, LEFT))
            self.assertFalse(check.matches(CATALOG))

    def test_known_stock_only_and_no_asset_work_for_unrequested_or_tiny_cues(self):
        name = next(iter(_STOCK_TITLES.values()))
        check = short.ShortChecks({FIRST})
        check(OTHER, PARTS)
        with patch.object(short, "bundled_short", side_effect=AssertionError):
            self.assertFalse(check.matches(CATALOG))
            check(FIRST, (LEFT,))
            self.assertFalse(check.matches(CATALOG))
        check = short.ShortChecks({FIRST})
        check(FIRST, PARTS)
        with patch.object(short, "bundled_short", return_value={DIGEST: ("", name)}):
            self.assertEqual(check.matches(CATALOG), {FIRST: verified_stock_title(name)})

    def test_reference_builder_refuses_unknown_competitors_and_conflicting_interpretations(self):
        ref = (DIGEST, (KEY,), "9", "fixture.spc")
        query = ((FIRST, OTHER), DIGEST)
        rows = tables(CATALOG, [[ref]], [[query]])[1]["matches"]
        self.assertEqual(rows, [[FIRST, KEY, "9"]])
        for competitor in ((DIGEST, (OTHER,), "9", "fixture.spc"),
                           (DIGEST, (KEY,), "10", "fixture.spc"),
                           (DIGEST, (KEY,), "9", "unknown.spc")):
            result, review = tables(CATALOG, [[ref, competitor]], [[query]])
            self.assertFalse(result["references"])
            self.assertFalse(review["matches"])
        for conflict in (None, OTHER):
            self.assertFalse(tables(CATALOG, [[ref]], [[query, (query[0], conflict)]])[1]["matches"])
        stock = ((OTHER, next(iter(_STOCK_TITLES))), DIGEST)
        self.assertFalse(tables(CATALOG, [[ref]], [[query, stock]])[0]["references"])
        self.assertEqual(len(tables(CATALOG, [], [[query, stock]])[1]["matches"]), 1)

    def test_invalid_or_missing_assets_fall_back(self):
        row = [DIGEST, KEY, "9"]
        for bad in ([row, row], [[FIRST, "", "Unknown"]], [[KEY, OTHER, 0]], [[OTHER, "bad", "9"]]):
            with self.assertRaises(ValueError):
                short.decode({"schema": 1, "references": bad})
        with TemporaryDirectory() as folder, patch.object(sys, "_MEIPASS", folder, create=True):
            self.addCleanup(short.bundled_short.cache_clear)
            short.bundled_short.cache_clear()
            self.assertFalse(short.bundled_short())
            asset = Path(folder) / "music_index" / short.ASSET
            asset.parent.mkdir()
            asset.write_bytes(b"bad gzip")
            short.bundled_short.cache_clear()
            self.assertFalse(short.bundled_short())

    def test_packaged_index_contains_both_stock_and_published_targets(self):
        index = short.bundled_short()
        self.assertTrue(any(k for k, _ in index.values()))
        self.assertTrue(any(not k for k, _ in index.values()))

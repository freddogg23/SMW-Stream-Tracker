"""No game files or audio required. Synthetic, unordered fingerprint IDs only."""
import unittest
from unittest.mock import ANY, patch

import smw_music_arrangements as arr


def channels(*groups):
    return tuple(set(c) for c in groups) + (set(),) * (8 - len(groups))


KEY = "ab" * 32
SECOND = "cd" * 32
CATALOG = {KEY: {"submission_id": "55", "title": "First", "spc_filename": "unused.spc", "author": "other"},
           SECOND: {"submission_id": "56", "title": "Second"}}
LEFT, RIGHT = range(32), range(300, 332)
SCORE = channels(LEFT, RIGHT)
REF = KEY, "55", SCORE


def make_index(*refs):
    return arr.Index(arr.pack_index(refs or [REF]))


class ArrangementTest(unittest.TestCase):
    def test_packaged_index_contains_required_references_and_valid_postings(self):
        table = arr.bundled_index()
        self.assertIsNotNone(table)
        # The last two have very similar alternatives under other IDs.
        self.assertTrue({"25958", "42849", "42327"}.issubset(sid for _, sid, _ in table.refs))
        previous = -1
        for value in table.postings:
            if value <= previous or (value & 0xffffffff) >= len(table.refs) * 8:
                self.fail("Invalid arrangement posting")
            previous = value

    def test_reordered_edited_channels_return_online_title_and_link_only(self):
        query = channels(range(305, 336), range(500, 532), range(21))
        match = make_index().match(query, CATALOG)
        self.assertEqual(match, {"title": "First", "submission_id": "55",
                                 "submission_url": "https://www.smwcentral.net/?p=section&a=details&id=55",
                                 "strategy": "Alternate ROM arrangement"})

    def test_refuses_one_part_echoes_short_and_dissimilar_passages(self):
        for query in (channels(LEFT), channels(LEFT, LEFT), channels(range(11), range(300, 310)),
                      channels(range(100, 200), range(450, 500)), channels(range(256), range(300, 556))):
            self.assertIsNone(make_index().match(query, CATALOG))
        echo = channels(LEFT, LEFT)
        self.assertIsNone(make_index((KEY, "55", echo)).match(echo, CATALOG))
        # The two candidate channels cannot share a single reference channel.
        self.assertIsNone(make_index().match(channels(range(16), range(16, 32)), CATALOG))

    def test_close_competitor_rejected_but_same_port_variants_grouped(self):
        near = channels(range(3, 35), RIGHT)
        self.assertIsNone(make_index(REF, (SECOND, "56", near)).match(SCORE, CATALOG))
        self.assertIsNone(make_index(REF, (SECOND, "56", SCORE)).match(SCORE, CATALOG))
        self.assertEqual(make_index(REF, (SECOND, "55", near)).match(SCORE, CATALOG)["title"], "First")

    def test_no_downgrade_or_stale_metadata_if_reference_removed(self):
        index = make_index()
        for catalog in ({}, {KEY: None}, {KEY: CATALOG[SECOND]}):
            self.assertIsNone(index.match(SCORE, catalog))
        updated = {KEY: dict(CATALOG[KEY], title="Latest title")}
        self.assertEqual(index.match(SCORE, updated)["title"], "Latest title")

    def test_partial_or_damaged_asset_rejected(self):
        raw = arr.pack_index([REF])
        for bad in (b"", raw[:-1], raw + b"x", raw[:20] + bytes(8) + raw[28:], raw[::-1]):
            with self.assertRaises(ValueError):
                arr.Index(bad)

    def test_missing_table_or_catalog_does_not_reparse(self):
        with patch("smw_music_candidates.candidates", side_effect=AssertionError), \
                patch.object(arr, "bundled_index", return_value=None) as get_index:
            layout = {1: ("one", "two", "three")}
            self.assertFalse(arr.find_arrangements(b"", layout, {}))
            get_index.assert_not_called()
            self.assertFalse(arr.find_arrangements(b"", layout, CATALOG))
            get_index.assert_called_once()

    def test_exact_ambiguous_and_incomplete_keys_never_replaced(self):
        from smw_music_amk_variants import STOCK_BY_DIGEST
        layout = {1: ("known", "partial", KEY), 2: ("short",),
                  3: ("tied", "competing", "full"), 4: ("other", "p", "f"),
                  5: (next(iter(STOCK_BY_DIGEST)), "x", "f")}
        with patch("smw_music_candidates.candidates", return_value=[("other", ())]) as scanner, \
                patch.object(arr, "features", return_value=SCORE), \
                patch.object(arr, "bundled_index", return_value=make_index()):
            results = arr.find_arrangements(b"rom", layout, dict(CATALOG, competing=None))
        scanner.assert_called_once_with(b"rom", layout, {"other"}, short=ANY)
        self.assertEqual(list(results), ["other"])
        self.assertEqual(results["other"]["title"], "First")

    def test_repeated_nonmelodic_input_has_no_evidence(self):
        self.assertFalse(any(arr.features((bytes([128, 3]) * 600, bytes([200, 4]) * 600))))

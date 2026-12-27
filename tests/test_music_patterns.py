"""Synthetic identifiers, complete score comparison and tie handling."""
import gzip
import json
import random
import unittest
from unittest.mock import patch

import smw_game_music as gm
import smw_music_arrangements as arr
import smw_music_patterns as pat
from release_tools.build_music_patterns import make_tables
from smw_stock_music import _STOCK_TITLES

A, B, C, D = (c * 64 for c in "abcd")
CAT = {A: dict(title="Test game - Sky", submission_id="51"),
       B: dict(title="Test game - Shore", submission_id="52")}


def parts(seed=17, shift=0, speed=0):
    # Unstructured inputs solely for testing the fingerprint comparison.
    rng = random.Random(seed)
    return tuple(bytes(y for _ in range(68) for y in (rng.randrange(136, 166) + shift,
                                                       rng.randrange(1, 49) + speed))
                 for i in range(2))


def table(*entries):
    rhythm, loose = pat.patterns(parts())
    return pat.Patterns(dict(schema=1, references=[[rhythm, loose, k, sid] for k, sid in entries],
                             stock=[[D, "Piano"]]))


class PatternTests(unittest.TestCase):
    def test_reordered_shifted_and_retimed(self):
        a = pat.patterns(parts())
        self.assertEqual(a, pat.patterns(parts(shift=7)[::-1]))
        b = pat.patterns(parts(speed=7))
        self.assertNotEqual(a[0], b[0])
        self.assertEqual(a[1], b[1])
        ref = table((A, "51"))
        for voices in (parts(shift=4), parts(speed=1), parts()[::-1]):
            match = ref.identify((), voices, CAT)
            self.assertEqual(match["title"], CAT[A]["title"])
            self.assertEqual(match["submission_url"], gm.details_url("51"))
        self.assertIsNone(ref.identify((), parts(seed=89), CAT))
        self.assertFalse(pat.patterns(parts()[:1] * 3))
        self.assertFalse(pat.patterns(tuple(v[:18] for v in parts())))

    def test_stock_and_ambiguous_disagreements(self):
        ref = table((A, "51"), (B, "52"))
        self.assertFalse(ref.identify((), parts(), CAT, {"51"}))
        self.assertFalse(ref.identify((), parts(), {A: CAT[A]}))
        self.assertFalse(ref.identify((), parts(), {}))
        self.assertEqual(ref.identify(D, parts(), CAT)["strategy"], "Stock SMW")
        stock = table(("", "Piano"))
        self.assertEqual(stock.identify((), parts(), CAT)["title"], "Super Mario World - Piano")
        self.assertFalse(table(("", "Piano"), ("", "Castle")).identify((), parts(), CAT))

    def test_consensus_must_be_unanimous_and_live(self):
        ranking = [(2, A, "51"), (1.95, B, "52")]
        cat = {A: CAT[A], B: dict(CAT[B], title="TEST game - sky")}
        name = {"title": "Test game - Sky", "strategy": pat.TITLE_ONLY}
        self.assertEqual(arr.tied_title(ranking, cat), name)
        self.assertEqual(table((A, "51"), (B, "52")).identify((), parts(), cat), name)
        self.assertFalse(arr.tied_title(ranking, {A: CAT[A]}))
        self.assertFalse(arr.tied_title(ranking, CAT))
        self.assertFalse(arr.tied_title([(.95, A, "51"), (.91, B, "52")], cat))
        self.assertFalse(arr.tied_title(ranking, {A: CAT[A], B: CAT[A]}))
        self.assertFalse(pat.title_only("Demo soundtrack"))
        self.assertFalse(pat.title_only("https://invalid.test/"))

    def test_same_title_has_no_link_unless_one_candidate_is_credited(self):
        ref = table((A, "51"), (B, "52"))
        cat = {A: CAT[A], B: dict(CAT[B], title=CAT[A]["title"])}
        self.assertNotIn("submission_id", ref.identify((), parts(), cat, {"51", "52"}))
        self.assertEqual(ref.identify((), parts(), cat, {"51"})["submission_id"], "51")
        with patch("smw_music_candidates.candidates", return_value=[(D, parts())]), \
                patch("smw_music_credits.credit_ids", return_value={"51"}), \
                patch.object(arr, "bundled_index") as primary, \
                patch.object(pat, "bundled_patterns", return_value=ref):
            primary.return_value.rankings.return_value = [(2, A, "51"), (1.95, B, "52")]
            self.assertEqual(arr.find_arrangements(b"", {1: (D, C)}, cat)[D]["submission_id"], "51")

    def test_unique_and_ambiguous_primary_fingerprints(self):
        rows = [[[C], s, "Test game - Sky", "author", "file"] for s in ("1", "2")]
        def live():
            return gm.load_catalog(gzip.compress(json.dumps(dict(schema=1, tracks=rows)).encode()))
        self.assertEqual(gm.lookup((C,), live()), dict(title="Test game - Sky", strategy=pat.TITLE_ONLY))
        rows.append([[C], "3", "Another track", "author", "file"])
        self.assertIsNone(gm.lookup((C,), live()))
        rows.append([[A], "4", "Direct", "author", "file"])
        self.assertEqual(gm.lookup((A, C), live())["submission_id"], "4")

    def test_generated_candidates_exclude_conflicting_instances(self):
        stock_key, name = next(iter(_STOCK_TITLES.items()))
        original = ((B, stock_key, D), D, pat.patterns(parts()))
        related = ((C, "other", D), D, pat.patterns(parts()))
        extended = (("e"*64, "second"), A, ())
        _, data = make_tables(CAT, [], [[original, related, extended]])
        self.assertIn([C, "Super Mario World - " + name], data["matches"])
        self.assertIn(["e"*64, A, "51"], data["matches"])
        _, data = make_tables(CAT, [], [[original, related, ((C, "other"), None, ())]])
        self.assertFalse(data["matches"])

    def test_real_index_is_present(self):
        obj = pat.bundled_patterns()
        self.assertTrue(obj.stock)
        self.assertTrue(obj.refs)

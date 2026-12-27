"""Synthetic byte inputs only. Exercise the same digests on both sides."""
import gzip
import json
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import smw_game_music as gm
import smw_music_variants as variants
from smw_music_score import full_digest
from release_tools.build_music_variant_preview import preview

A, B, OTHER = ("a" * 64, "b" * 64, "c" * 64)
TRACK = {"submission_id": "12", "title": "Test Game - Intro"}
SECOND = {"submission_id": "13", "title": "Test Game - End"}


def fixture(seed=19):
    r = Random(seed)
    return tuple(bytes(r.randrange(128, 192) if n % 2 == 0 else r.randrange(1, 100)
                       for n in range(156)) for _ in range(4)) + (b"",) * 4


def catalog(rows, revision=3):
    doc = {"schema": 1, "tracks": [[keys, sid, name, "", sid + ".spc"]
                                  for keys, sid, name in rows],
           "sources": {sid: [revision, 1] for _, sid, _ in rows}}
    return gzip.compress(json.dumps(doc).encode())


class VariantTests(unittest.TestCase):
    def test_complete_channel_reordering_and_phrase_boundaries(self):
        v, w = fixture(), fixture(501)
        x = v + w
        strict = variants.reference_keys(x)[0]
        self.assertNotEqual(strict, full_digest(x))
        cat = {strict: TRACK}
        hit = variants.identify(v[::-1] + w[1:] + w[:1], cat)
        self.assertEqual(hit["submission_url"], gm.details_url("12"))
        self.assertNotIn("author", hit)
        for bad in (w + v, x[8:], (v[0],) + v[:-1] + w,
                    (v[0][:-1] + b"\x7e",) + x[1:]):
            self.assertFalse(variants.identify(bad, cat))

    def test_short_unison_and_invalid_rows_cannot_match(self):
        v = fixture()
        for bad in ((), v[:7], v[:1] * 8, (b"",) * 8, (v[0][:-1],) + v[1:],
                    tuple(p[:8] for p in v), (b"\x88\x00",) + v[1:]):
            self.assertFalse(variants.reference_keys(bad))

    def test_changed_articulation_requires_credit_and_matching_timing(self):
        v = fixture()
        a = (b"\xc6\x06" + v[0],) + v[1:]
        b = (b"\xc7\x06" + v[0],) + v[1:]
        c = (b"\xc7\x07" + v[0],) + v[1:]
        keys = variants.reference_keys(a)
        cat = dict.fromkeys(keys, TRACK)
        self.assertFalse(variants.identify(b, cat))
        self.assertFalse(variants.identify(b, cat, {"13"}))
        self.assertEqual(variants.identify(b, cat, {"12"})["title"], TRACK["title"])
        self.assertFalse(variants.identify(c, cat, {"12"}))
        cat[keys[-1]] = None
        self.assertFalse(variants.identify(b, cat, {"12"}))

    def test_no_link_on_conflict_or_generic_collection(self):
        with patch.object(variants, "_keys", return_value=((A, B), OTHER)):
            for bad in (None, SECOND, dict(TRACK, title="Game Soundtrack")):
                self.assertFalse(variants.identify((), {A: TRACK, B: bad, OTHER: TRACK}, {"12"}))

    def test_preview_requires_an_unchanged_unique_live_submission(self):
        v = fixture()
        key = variants.reference_keys(v)[0]
        current = catalog([([A], "12", TRACK["title"])])
        staged = catalog([([A, key], "12", TRACK["title"])])
        with TemporaryDirectory() as folder, patch.object(sys, "_MEIPASS", folder, create=True):
            variants._preview_refs.cache_clear()
            self.addCleanup(variants._preview_refs.cache_clear)
            target = Path(folder) / "music_preview"
            target.mkdir()
            (target / "variants-v1.json.gz").write_bytes(preview(current, staged))
            (target / "verified_music.json").write_text('{"schema":1,"matches":[]}')
            live = gm.load_catalog(current, allow_preview=True)
            self.assertFalse(variants.identify(v, gm.load_catalog(current)))
            self.assertEqual(variants.identify(v, live)["submission_id"], "12")
            self.assertEqual(variants.identify(v, gm.load_catalog(staged))["submission_id"], "12")
            live.published = True
            self.assertFalse(variants.identify(v, live))
            live.published = False
            for value in (None, SECOND):
                live[A] = value
                self.assertFalse(variants.identify(v, live))
            del live[A]
            self.assertFalse(variants.identify(v, live))

    def test_preview_generation_rejects_new_revisions_and_disputed_ids(self):
        rows = [([A], "12", TRACK["title"]), ([B], "13", SECOND["title"])]
        current = catalog(rows)
        for revised in (catalog([([A, OTHER], "12", TRACK["title"])], revision=4),
                        catalog([([A, OTHER], "12", TRACK["title"]),
                                 ([B, OTHER], "13", SECOND["title"])])):
            with self.assertRaises(ValueError):
                preview(current, revised)

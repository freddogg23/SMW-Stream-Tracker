"""Reviewed music metadata from local fixtures, including the old online format."""
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from release_tools import prepare_game_music_catalog as publish
from release_tools import stage_verified_music as stage
import smw_game_music as gm
import smw_music_verified as verified


A, B, C, D = (k * 64 for k in "abcd")
ROWS = {"schema": 1, "matches": [[A, "Verified title"], [B, C, "10"]]}
EMPTY = {"schema": 1, "matches": []}


def asset(*titles, **fields):
    tracks = [[[C], str(i), name, "Porter", "file.spc"]
              for i, name in enumerate(titles or ("Reference",), 10)]
    data = dict(schema=1, tracks=tracks, algorithm="fixture", sources={"10": [11, 1]})
    return gzip.compress(json.dumps(dict(data, **fields)).encode())


class VerifiedMusicTests(unittest.TestCase):
    def test_transposed_match_preserves_timing_boundaries_and_relative_channels(self):
        # Synthetic byte fixtures, deliberately non-musical.
        import random
        source = random.Random(817)
        parts = [bytes(source.randrange(128, 184) if i % 2 == 0 else source.randrange(1, 100)
                       for i in range(140)) for _ in range(2)]
        key = verified.transposed_key(parts)
        self.assertIsNotNone(key)
        self.assertIsNone(verified.transposed_key(parts[:1]))
        self.assertIsNone(verified.transposed_key([p[:12] for p in parts]))
        shifted = [bytes(n + (i % 2 == 0) for i, n in enumerate(v)) for v in parts]
        self.assertEqual(key, verified.transposed_key(shifted))
        for changed in ([parts[0], shifted[1]], parts[::-1],
                        [parts[0][:-1]+b"\x7f", parts[1]], [*parts, b""]):
            self.assertNotEqual(key, verified.transposed_key(changed))

    def test_whole_score_match_requires_current_catalog_and_yields_to_conflict(self):
        import smw_music_arrangements as arr
        from unittest.mock import Mock
        index = Mock()
        index.rankings.return_value = []
        catalog = gm.load_catalog(asset(verified=ROWS))
        with patch.object(arr, "bundled_index", return_value=index), \
                patch("smw_music_patterns.bundled_patterns", return_value=None), \
                patch("smw_music_candidates.candidates", return_value=[(D, ())]), \
                patch.object(verified, "transposed_key", return_value=B):
            def check():
                return arr.find_arrangements(b"", {1: (D, D)}, catalog)
            self.assertEqual(check()[D]["submission_id"], "10")
            index.rankings.return_value = [(1.2, C, "10"), (1.15, "absent", "11")]
            self.assertFalse(check())
            index.rankings.return_value = []
            catalog.verified.clear()
            self.assertFalse(check())

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))

    def test_reviewed_results_use_only_first_key_and_match_live_reference(self):
        catalog = gm.load_catalog(asset(verified=ROWS))
        self.assertEqual(verified.resolve((A, D), catalog),
                         {"title": "Verified title", "strategy": verified.STRATEGY})
        self.assertEqual(verified.resolve((B,), catalog),
                         {"title": "Reference", "strategy": verified.STRATEGY,
                          "submission_url": gm.details_url("10"), "submission_id": "10"})
        for keys in ((), (D, A), (A, C), (B, C)):
            self.assertFalse(verified.resolve(keys, catalog))
        for stale in (None, dict(catalog[C], submission_id="11")):
            catalog[C] = stale
            self.assertFalse(verified.resolve((B,), catalog))
            self.assertFalse(verified.resolve((A, C), catalog))
        del catalog[C]
        self.assertFalse(verified.resolve((A,), catalog))

    def test_consensus_is_title_only_and_all_submissions_must_agree(self):
        catalog = gm.load_catalog(asset("  Ice   Palace", "ice palace", "ICE PALACE"))
        self.assertIsNone(catalog[C])
        self.assertEqual(catalog.agreed, {C: "Ice Palace"})
        self.assertEqual(gm.PreviewCatalog(catalog).agreed, catalog.agreed)
        for names in (("Ice Palace", "Other", "Ice Palace"),
                      ("A" * 160 + "X", "A" * 160 + "Y"),
                      ("Ice Palace", "Ice Palace", "Other", "Ice Palace")):
            revised = gm.load_catalog(asset(*names))
            self.assertIsNone(revised[C])
            self.assertFalse(revised.agreed)
            self.assertNotEqual(catalog, revised)
        for name in ("Title", "Sample", "Unknown", "Untitled", "Various Artists",
                     "Sample Soundtrack", "A Game OST", "Songs Collection", "Track 12", "Music Pack", "Medley"):
            with self.subTest(name=name):
                self.assertFalse(gm.load_catalog(asset(name, name)).agreed)

    def test_malformed_or_conflicting_metadata_does_not_break_ordinary_keys(self):
        for rows in ([[A, "Title"], [A, "Conflict"]], [[D, "X"], [B, "Y"]], [[A.upper(), "Title"]],
                     [[A, C, "0"]], [[B, B, "1"]], [[B, C, 1]], [[B, "https://invalid.example"]],
                     [[A, "Two\nlines"]], [[A, ""]]):
            with self.subTest(rows=rows):
                doc = {"schema": 1, "matches": rows}
                with self.assertRaises(ValueError):
                    stage.pack(asset(), doc)
                result = gm.load_catalog(asset(verified=doc))
                self.assertEqual(result[C]["submission_id"], "10")
                self.assertFalse(result.verified)

    def test_bundle_requires_valid_online_catalog_and_yields_to_published_withdrawals(self):
        bundle = self.root / "music_preview"
        bundle.mkdir()
        (bundle / "verified_music.json").write_text(json.dumps(ROWS))
        game = gm.GameMusic()
        with patch.object(sys, "_MEIPASS", str(self.root), create=True), \
                patch.object(gm, "urlopen", side_effect=[io.BytesIO(asset()), io.BytesIO(asset(verified=EMPTY)),
                                                         io.BytesIO(asset())]) as request:
            self.assertFalse(gm.load_catalog(asset()).verified)
            with self.assertRaises(ValueError):
                gm.load_catalog(gzip.compress(b'{"schema":1,"tracks":[]}'), allow_preview=True)
            game.catalog, _ = game._download()
            self.assertEqual(game.catalog.verified, verified.decode(ROWS))
            self.assertFalse(gm.load_catalog(asset(verified={"schema": 9}), allow_preview=True).verified)
            prior = game.catalog
            game.catalog, _ = game._download()
            self.assertNotEqual(game.catalog, prior)
            self.assertFalse(game.catalog.verified)
            rollback, _ = game._download()
            self.assertFalse(rollback.verified)
            self.assertEqual(request.call_count, 3)

    def test_withdrawal_invalidates_a_cached_song_even_when_direct_keys_stay_equal(self):
        worker = SimpleNamespace(stop_event=threading.Event(), previous_rom_path="demo.sfc", config={},
                                 current_hack_record={"title": "Demo", "local_rom_path": "C:/demo.sfc"},
                                 current_amk_identity=(7, 1, 2))
        game = gm.GameMusic()
        context = gm._context(worker)
        parsed = (D, {7: (B,)})
        with patch.object(gm, "fetch_catalog", side_effect=[
                gm.load_catalog(asset(verified=ROWS)), gm.load_catalog(asset(verified=EMPTY))]):
            game._scan(context, True, parsed)
            self.assertEqual(game.tick(worker)["song"]["submission_id"], "10")
            self.assertEqual(game.current(worker)["title"], "Reference")
            game._scan(context, True, parsed)
            self.assertIsNone(game.tick(worker)["song"])
            self.assertFalse(game.current(worker))

    def test_offline_stage_preserves_ordinary_data_and_removes_stale_links(self):
        before = self.root / "previous.gz"
        source = self.root / "reviewed.json"
        after = self.root / "stage" / "new.gz"
        original = asset("First", "Second", verified={"schema": 1, "matches": [[D, "Old title"]]})
        before.write_bytes(original)
        source.write_text(json.dumps({"schema": 1, "matches": ROWS["matches"] + [[C, "Collision"]]}))
        stage.stage(source, before, after)
        expected = dict(json.loads(gzip.decompress(original)),
                        verified={"schema": 1, "matches": [[A, "Verified title"]]})
        self.assertEqual(json.loads(gzip.decompress(after.read_bytes())), expected)
        self.assertEqual(before.read_bytes(), original)
        self.assertEqual(stage.pack(after.read_bytes(), ROWS), after.read_bytes())
        with self.assertRaises(ValueError):
            stage.stage(source, before, before)
        with patch.object(stage, "MAX_COMPRESSED", 5):
            with self.assertRaises(ValueError):
                stage.pack(original, ROWS)

    def test_shared_refresh_notices_approval_or_removal_without_rebuilding_archives(self):
        cache = self.root / "cache"
        cache.mkdir()
        row = {"id": 10, "time": 11, "name": "Reference"}
        (cache / "catalog.json").write_text(json.dumps({"submissions": {"10": row}, "complete": True}))
        output = self.root / "SMWCentralSequences.json.gz"
        prior = self.root / "previous" / output.name
        prior.parent.mkdir()
        prior.write_bytes(asset())
        with patch.object(publish.audio.music_index, "indexed_submission_versions", return_value={"10": "11"}), \
                patch.object(publish.sequences, "algorithm_fingerprint", return_value="fixture"), \
                patch.object(publish.verified, "read_source", return_value=ROWS) as approved, \
                patch.object(publish.audio, "_download_archive", side_effect=AssertionError) as download:
            self.assertTrue(publish.prepare(cache, output))
            self.assertEqual(gm.load_catalog(output.read_bytes()).verified, verified.decode(ROWS))
            prior.write_bytes(output.read_bytes())
            self.assertFalse(publish.prepare(cache, output))
            approved.return_value = EMPTY
            self.assertTrue(publish.prepare(cache, output))
            updated = gm.load_catalog(output.read_bytes())
            self.assertTrue(updated.published)
            self.assertFalse(updated.verified)
            download.assert_not_called()

    def test_metadata_only_refresh_can_use_previous_complete_snapshot_during_cold_start(self):
        row = {"id": 10, "time": 11, "name": "Reference"}
        (self.root / "catalog.json").write_text(json.dumps({"submissions": {"10": row}, "complete": True}))
        output = self.root / "work" / "songs.gz"
        prior = output.parent / "previous" / output.name
        prior.parent.mkdir(parents=True)
        prior.write_bytes(asset())
        with patch.object(publish.audio.music_index, "indexed_submission_versions", return_value={"10": "11"}), \
                patch.object(publish.verified, "read_source", return_value=ROWS) as approved, \
                patch.object(publish, "restore", side_effect=AssertionError) as refill:
            self.assertTrue(publish.prepare(self.root, output))
            self.assertEqual(output.read_bytes(), stage.pack(prior.read_bytes(), ROWS))
            prior.write_bytes(output.read_bytes())
            self.assertFalse(publish.prepare(self.root, output, allow_refill=False))
            approved.return_value = EMPTY
            self.assertTrue(publish.prepare(self.root, output))
            self.assertEqual(gm.load_catalog(output.read_bytes()).verified, {})
            prior.write_bytes(asset(sources={"10": [11, 2]}))
            self.assertFalse(publish.prepare(self.root, output, allow_refill=False))
            refill.assert_not_called()

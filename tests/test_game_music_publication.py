import gzip
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import zipfile

from release_tools import prepare_game_music_catalog as publish
from smw_game_music import load_catalog


class GameMusicPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name) / "cache"
        self.cache.mkdir()
        self.output = Path(temp.name) / "work" / "SMWCentralSequences.json.gz"
        self.previous = self.output.parent / "previous" / self.output.name
        self.previous.parent.mkdir(parents=True)
        self.catalog = self.cache / "catalog.json"
        self.data = {"complete": True, "submissions": {
            "1": {"id": 1, "time": 42, "name": "Sample", "download_url": "https://dl.smwcentral.net/test.zip"}
        }}
        self.catalog.write_text(json.dumps(self.data))
        versions = patch.object(publish.audio.music_index, "indexed_submission_versions", return_value={"1": "42"})
        self.versions = versions.start()
        self.addCleanup(versions.stop)
        self.archive = self.cache / "archives" / "1-42.zip"
        self.archive.parent.mkdir()
        spc = bytearray(0x10180)
        header = b"SNES-SPC700 Sound File Data"
        spc[:len(header)] = header
        spc[65792 + 0x5d] = 0x12
        struct.pack_into("<10H", spc, 256 + 0x1000, *range(0x1014, 0x101e))
        spc[256 + 0x1100] = 1
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("sample.spc", spc)
        self.payload = payload.getvalue()
        self.archive.write_bytes(self.payload)

    def test_first_publish_retry_unchanged_and_changed_metadata(self):
        self.assertTrue(publish.prepare(self.cache, self.output))
        # An upload failure must not turn into a permanent skip.
        self.assertTrue(publish.prepare(self.cache, self.output))
        self.previous.write_bytes(self.output.read_bytes())
        self.data["checked_at"] = "new hour"
        self.catalog.write_text(json.dumps(self.data))
        with patch.object(publish.sequences, "build") as build:
            self.assertFalse(publish.prepare(self.cache, self.output))
            build.assert_not_called()
        self.data["submissions"]["1"]["name"] = "Revised"
        self.catalog.write_text(json.dumps(self.data))
        self.assertTrue(publish.prepare(self.cache, self.output))

    def test_missing_archive_keeps_previous_until_recovered(self):
        self.archive.write_bytes(b"")
        legacy = gzip.compress(b'{"schema":1,"tracks":[[[], "1", "Sample", "", "sample.spc"]]}')
        self.previous.write_bytes(legacy)
        with patch.object(publish.audio, "_request_bytes", side_effect=OSError) as download, patch.object(publish.time, "sleep"):
            self.assertFalse(publish.prepare(self.cache, self.output))
            download.assert_called_once()
        self.assertFalse(self.output.exists())
        self.assertEqual(self.previous.read_bytes(), legacy)
        self.previous.unlink()
        with patch.object(publish.audio, "_request_bytes", return_value=self.payload), patch.object(publish.time, "sleep"):
            self.assertTrue(publish.prepare(self.cache, self.output))

    def test_truncated_catalog_cannot_replace_published_asset(self):
        self.versions.return_value = {"1": "42", "2": "43"}
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            publish.prepare(self.cache, self.output)
        self.assertFalse(self.output.exists())

    def test_no_second_download_for_changed_or_new_failures(self):
        self.archive.unlink()
        self.data["submissions"]["2"] = dict(self.data["submissions"]["1"], id=2)
        self.catalog.write_text(json.dumps(self.data))
        self.versions.return_value = {"1": "41"}
        with patch.object(publish.audio, "_request_bytes") as download:
            self.assertFalse(publish.prepare(self.cache, self.output))
            download.assert_not_called()

    def test_missing_archive_deferral_is_exact_and_a_local_zip_wins(self):
        row = self.data["submissions"]["1"]
        self.archive.unlink()
        gone = HTTPError(row["download_url"], 410, "Gone", {}, None)
        with patch.object(publish.audio, "urlopen", side_effect=gone) as network, \
                patch.object(publish.time, "sleep"), patch.object(publish.time, "time", return_value=100) as now:
            with self.assertRaises(HTTPError):
                publish.audio._download_archive(self.cache, row)
            now.return_value = 100 + 86399
            with self.assertRaisesRegex(RuntimeError, "deferred"):
                publish.audio._download_archive(self.cache, dict(row, name="Other"))
            network.assert_called_once()
            for change in ({"id": 2}, {"time": 43}, {"download_url": row["download_url"] + "?new"}):
                self.assertFalse(publish.audio._archive_deferred(self.cache, dict(row, **change)))
            self.archive.write_bytes(self.payload)
            self.assertFalse(publish.audio._archive_deferred(self.cache, row))
            self.assertEqual(publish.audio._download_archive(self.cache, row), self.archive)
            network.assert_called_once()
            self.archive.unlink()
            now.return_value += 1
            with self.assertRaises(HTTPError):
                publish.audio._download_archive(self.cache, row)
            self.assertEqual(network.call_count, 2)

    def test_missing_unindexed_zip_allows_initial_and_later_publish_then_recovery(self):
        row = dict(self.data["submissions"]["1"], id=2)
        self.data["submissions"]["2"] = row
        self.catalog.write_text(json.dumps(self.data))
        gone = HTTPError(row["download_url"], 404, "Missing", {}, None)
        with patch.object(publish.audio, "_request_bytes", side_effect=gone) as download, \
                patch.object(publish.time, "sleep"):
            with self.assertRaises(HTTPError):
                publish.audio._download_archive(self.cache, row)
            self.assertTrue(publish.prepare(self.cache, self.output))
            self.previous.write_bytes(self.output.read_bytes())
            self.assertNotIn("2", json.loads(gzip.decompress(self.output.read_bytes()))["sources"])
            self.assertFalse(publish.prepare(self.cache, self.output))
            self.data["submissions"]["1"]["name"] = "New title"
            self.catalog.write_text(json.dumps(self.data))
            self.assertTrue(publish.prepare(self.cache, self.output))
            self.previous.write_bytes(self.output.read_bytes())
            self.assertEqual(json.loads(gzip.decompress(self.output.read_bytes()))["tracks"][0][2], "New title")
            publish.audio._archive_path(self.cache, row).write_bytes(self.payload)
            self.assertTrue(publish.prepare(self.cache, self.output))
            self.assertIn("2", json.loads(gzip.decompress(self.output.read_bytes()))["sources"])
            download.assert_called_once()

    def test_404_on_changed_zip_retains_prior_variants_during_other_updates(self):
        rows = self.data["submissions"]
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.writestr("variant.spc", archive.read("sample.spc"))
        self.assertTrue(publish.prepare(self.cache, self.output))
        self.previous.write_bytes(self.output.read_bytes())
        prior = json.loads(gzip.decompress(self.previous.read_bytes()))
        rows["1"].update(time=43, name="Unverified new title")
        rows["2"] = dict(rows["1"], id=2, name="New song")
        self.catalog.write_text(json.dumps(self.data))
        publish.audio._archive_path(self.cache, rows["2"]).write_bytes(self.payload)
        gone = HTTPError(rows["1"]["download_url"], 404, "Missing", {}, None)
        with patch.object(publish.audio, "_request_bytes", side_effect=gone) as download, \
                patch.object(publish.time, "sleep"):
            with self.assertRaises(HTTPError):
                publish.audio._download_archive(self.cache, rows["1"])
            self.assertTrue(publish.prepare(self.cache, self.output))
            updated = json.loads(gzip.decompress(self.output.read_bytes()))
            self.assertEqual(updated["tracks"][:2], prior["tracks"])
            self.assertEqual(updated["sources"], {"1": [0, 2], "2": [43, 1]})
            self.previous.write_bytes(self.output.read_bytes())
            self.assertFalse(publish.prepare(self.cache, self.output))
            download.assert_called_once()

    def test_confirmed_404_does_not_mask_transient_failure(self):
        rows = self.data["submissions"]
        rows["2"] = dict(rows["1"], id=2)
        rows["3"] = dict(rows["1"], id=3)
        self.catalog.write_text(json.dumps(self.data))
        self.versions.return_value = {"1": "42", "2": "42", "3": "42"}
        gone = HTTPError(rows["2"]["download_url"], 404, "Missing", {}, None)
        with patch.object(publish.audio, "_request_bytes", side_effect=[gone, OSError()]), \
                patch.object(publish.time, "sleep"):
            self.assertFalse(publish.prepare(self.cache, self.output))
            self.assertFalse(self.output.exists())

    def test_refill_stops_on_rate_limit_and_respects_retry_after(self):
        rows = [dict(self.data["submissions"]["1"], id=i) for i in (2, 3)]
        limited = HTTPError(rows[0]["download_url"], 429, "Busy", {"Retry-After": "7200"}, None)
        with patch.object(publish.audio, "urlopen", side_effect=limited) as download, \
                patch.object(publish.time, "sleep"), patch.object(publish.time, "time", return_value=100) as now:
            self.assertEqual(publish.restore(self.cache, rows), 0)
            now.return_value = 3700
            self.assertEqual(publish.restore(self.cache, rows), 0)
            self.assertEqual(download.call_count, 1)
            now.return_value = 7301
            self.assertEqual(publish.restore(self.cache, rows), 0)
            self.assertEqual(download.call_count, 2)

    def test_refill_has_a_budget_and_reuses_verified_zips(self):
        rows = [dict(self.data["submissions"]["1"], id=i) for i in range(2, 7)]
        with patch.object(publish, "MAX_REFILL_ARCHIVES", 2), \
                patch.object(publish.audio, "_request_bytes", return_value=self.payload) as download, \
                patch.object(publish.time, "sleep") as sleep:
            self.assertEqual(publish.restore(self.cache, rows), 2)
            self.assertEqual(publish.restore(self.cache, rows[:2]), 2)
            self.assertEqual(download.call_count, 2)
            self.assertEqual(sleep.call_count, 2)

    def test_html_verification_page_is_not_cached_or_retried(self):
        rows = [dict(self.data["submissions"]["1"], id=i) for i in (2, 3)]
        with patch.object(publish.audio, "_request_bytes", return_value=b"<html>Verify</html>") as download, \
                patch.object(publish.time, "sleep"):
            self.assertEqual(publish.restore(self.cache, rows), 0)
            self.assertEqual(download.call_count, 1)
            self.assertFalse(publish.audio._archive_path(self.cache, rows[0]).exists())

    def test_previous_release_guards_against_truncated_audio_and_cache(self):
        self.previous.write_bytes(gzip.compress(b'{"tracks":[[[], "2"]]}'))
        with self.assertRaisesRegex(ValueError, "Published sequence submissions"):
            publish.prepare(self.cache, self.output)
        self.assertFalse(self.output.exists())

    def test_no_reupload_after_cache_marker_loss(self):
        self.assertTrue(publish.prepare(self.cache, self.output))
        self.previous.write_bytes(gzip.compress(gzip.decompress(self.output.read_bytes()), mtime=1))
        (self.cache / "sequence-build.json").unlink()
        self.archive.unlink()
        with patch.object(publish.audio, "_request_bytes") as download:
            self.assertFalse(publish.prepare(self.cache, self.output))
            download.assert_not_called()

    def test_reuse_after_eviction_and_only_parse_changed_zip(self):
        rows = self.data["submissions"]
        rows["2"] = dict(rows["1"], id=2)
        rows["3"] = dict(rows["1"], id=3)
        self.catalog.write_text(json.dumps(self.data))
        other = self.archive.with_name("2-42.zip")
        other.write_bytes(self.payload)
        empty = self.archive.with_name("3-42.zip")
        with zipfile.ZipFile(empty, "w") as archive:
            archive.writestr("unsupported.spc", b"no usable keys")
        self.assertTrue(publish.prepare(self.cache, self.output))
        self.previous.write_bytes(self.output.read_bytes())
        old = json.loads(gzip.decompress(self.previous.read_bytes()))
        for path in (self.archive, other, empty, self.cache / "sequence-build.json"):
            path.unlink()

        rows["1"].update(name="Revised", authors=[{"name": "Porter"}])
        rows["2"].update(time=43, name="Changed")
        self.catalog.write_text(json.dumps(self.data))
        self.versions.return_value = {"1": "42", "2": "43", "3": "42"}
        self.archive.with_name("2-43.zip").write_bytes(self.payload)
        with patch.object(publish.audio, "_request_bytes") as download, \
                patch.object(publish.sequences, "spc_keys", return_value=("f"*64,)) as parse:
            self.assertTrue(publish.prepare(self.cache, self.output))
            download.assert_not_called()
            parse.assert_called_once()
        result = json.loads(gzip.decompress(self.output.read_bytes()))
        self.assertEqual(result["sources"], {"1": [42, 1], "2": [43, 1], "3": [42, 0]})
        self.assertEqual(result["tracks"][0][0], old["tracks"][0][0])
        desktop = load_catalog(self.output.read_bytes())
        reused = desktop[old["tracks"][0][0][0]]
        self.assertEqual((reused["title"], reused["author"]), ("Revised", "Porter"))
        self.assertEqual(desktop["f"*64]["title"], "Changed")

    def test_cache_only_run_skips_historical_downloads_when_zip_is_missing(self):
        self.archive.unlink()
        with patch.object(publish.audio, "_request_bytes") as download:
            self.assertFalse(publish.prepare(self.cache, self.output, allow_refill=False))
            download.assert_not_called()
            self.assertFalse(self.output.exists())

    def test_unproven_results_must_wait_for_archive(self):
        self.assertTrue(publish.prepare(self.cache, self.output))
        doc = json.loads(gzip.decompress(self.output.read_bytes()))
        self.archive.unlink()
        self.output.unlink()
        for changed in ({"algorithm": "older"}, {"tracks": []}, {"sources": {"1": [41, 1]}}):
            with self.subTest(changed=changed), \
                    patch.object(publish.audio, "_request_bytes", side_effect=OSError) as download, \
                    patch.object(publish.time, "sleep"):
                self.previous.write_bytes(gzip.compress(json.dumps({**doc, **changed}).encode()))
                self.assertFalse(publish.prepare(self.cache, self.output))
                download.assert_called_once()
                self.assertFalse(self.output.exists())

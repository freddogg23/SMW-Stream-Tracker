import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError
import zipfile

from release_tools import build_smwc_music_index as builder


def _page(page, last_page):
    return {
        "last_page": last_page,
        "data": [
            {
                "id": str(page),
                "name": f"Song {page}",
                "time": str(1000 + page),
            }
        ],
    }


class SmwcMusicIndexBuilderTests(unittest.TestCase):
    def test_compressed_catalog_revalidates_only_the_same_page(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "list.json"
            url = builder.SMWC_API_URL + "?n=1"
            page = _page(1, 2)
            response = io.BytesIO(gzip.compress(json.dumps(page).encode()))
            response.headers = {"Content-Encoding": "gzip", "ETag": '"music-1"',
                                "Last-Modified": "Tue, 01 Dec 2026 00:00:00 GMT"}
            other = io.BytesIO(json.dumps(_page(2, 2)).encode())
            other.headers = {}
            with mock.patch.object(builder, "urlopen", side_effect=[
                response, HTTPError(url, 304, "Not Modified", {}, None), other,
            ]) as get:
                self.assertEqual(builder._request_json(url, page_cache=path), page)
                self.assertEqual(builder._request_json(url, page_cache=path), page)
                self.assertEqual(builder._request_json(url + "0", page_cache=path), _page(2, 2))
            first, second, third = (call.args[0] for call in get.call_args_list)
            self.assertEqual(first.get_header("Accept-encoding"), "gzip")
            self.assertIsNone(first.get_header("If-none-match"))
            self.assertEqual(second.get_header("If-none-match"), '"music-1"')
            self.assertEqual(second.get_header("If-modified-since"), response.headers["Last-Modified"])
            self.assertIsNone(third.get_header("If-none-match"))
            self.assertFalse(path.exists())

    def test_revalidation_respects_no_store_and_no_uncached_304(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "list.json"
            url = builder.SMWC_API_URL
            response = io.BytesIO(json.dumps(_page(1, 2)).encode())
            response.headers = {"ETag": "v1", "Cache-Control": "no-store"}
            with mock.patch.object(builder, "urlopen", side_effect=[
                response, HTTPError(url, 304, "Not Modified", {}, None),
            ]):
                self.assertEqual(builder._request_json(url, page_cache=path), _page(1, 2))
                self.assertFalse(path.exists())
                with self.assertRaises(HTTPError):
                    builder._request_json(url, page_cache=path)

    def test_compressed_response_still_has_a_size_limit(self):
        response = io.BytesIO(gzip.compress(b"a" * 4096))
        response.headers = {"Content-Encoding": "gzip"}
        with mock.patch.object(builder, "MAX_DOWNLOAD_BYTES", 100), \
                mock.patch.object(builder, "urlopen", return_value=response), \
                self.assertRaisesRegex(RuntimeError, "size limit"):
            builder._request_json(builder.SMWC_API_URL)

    def test_retry_after_http_date_and_fallback(self):
        error = HTTPError("https://example.invalid", 429, "Busy",
                          {"Retry-After": "Thu, 01 Jan 1970 01:00:00 GMT"}, None)
        with mock.patch.object(builder.time, "time", return_value=120):
            self.assertEqual(builder._retry_delay(error, 30), 3480)
        error.headers["Retry-After"] = "invalid"
        self.assertEqual(builder._retry_delay(error, 30), 30)

    def test_amk_previews_supersede_legacy_copies_but_keep_variants(self):
        with tempfile.TemporaryDirectory() as temp_folder:
            archive_path = Path(temp_folder) / "music.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("Song.spc", b"legacy")
                archive.writestr("Song.amk.spc", b"amk")
                archive.writestr("Song-Fluted.amk.spc", b"variant")
                archive.writestr("readme.txt", b"notes")

            members = builder._spc_members(archive_path)

            self.assertEqual(
                [member.filename for member in members],
                ["Song.amk.spc", "Song-Fluted.amk.spc"],
            )

    def test_quiet_hour_reads_only_first_page_and_keeps_older_songs(self):
        with tempfile.TemporaryDirectory() as temp_folder:
            catalog_path = Path(temp_folder) / "catalog.json"
            catalog_path.write_text(
                json.dumps(
                    {
                        "complete": True,
                        "submissions": {
                            str(page): _page(page, 3)["data"][0]
                            for page in range(1, 4)
                        },
                    }
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.object(
                    builder,
                    "_request_json",
                    side_effect=[_page(1, 3)],
                ) as request,
                mock.patch.object(builder.time, "sleep"),
            ):
                submissions, complete = builder.fetch_catalog(catalog_path)

            self.assertTrue(complete)
            self.assertEqual(len(submissions), 3)
            self.assertEqual(request.call_count, 1)

    def test_only_music_changes_trigger_deeper_checks(self):
        cases = (
            ({"downloads": 456, "rating": 5}, 1),
            ({"id": "99"}, 3),
            ({"time": "2000"}, 3),
            ({"download_url": "https://dl.smwcentral.net/changed.zip"}, 3),
        )
        for change, expected_calls in cases:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "catalog.json"
                rows = {str(i): _page(i, 5)["data"][0] for i in range(1, 6)}
                builder._save_catalog(path, rows, complete=True)
                first = _page(1, 5)
                first["data"][0].update(change)
                with mock.patch.object(builder, "_request_json", side_effect=[
                        first, _page(2, 5), _page(3, 5), first,
                ]) as get, mock.patch.object(builder.time, "sleep"):
                    result, complete = builder.fetch_catalog(path)
                    self.assertTrue(complete)
                    self.assertIn(first["data"][0], result)
                    self.assertIn(rows["5"], result)
                    self.assertEqual(get.call_count, expected_calls)
                with mock.patch.object(builder, "_request_json", return_value=first) as get:
                    builder.fetch_catalog(path)
                    self.assertEqual(get.call_count, 1)

    def test_burst_continues_until_two_unchanged_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "catalog.json"
            rows = {str(i): _page(i, 7)["data"][0] for i in range(1, 8)}
            builder._save_catalog(path, rows, complete=True)
            updates = [_page(i, 7) for i in (9, 8, 1, 2, 3, 4)]
            updates[3]["data"][0]["time"] = "9999"
            with mock.patch.object(builder, "_request_json", side_effect=updates) as get, \
                    mock.patch.object(builder.time, "sleep"):
                result, complete = builder.fetch_catalog(path)
            self.assertTrue(complete)
            self.assertEqual(get.call_count, 6)
            self.assertEqual(len(result), 9)
            self.assertIn(updates[3]["data"][0], result)

    def test_explicit_scans_do_not_stop_at_unchanged_first_page(self):
        for options, count in (({"full": True}, 4), ({"maximum_submissions": 3}, 3)):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "catalog.json"
                rows = {str(i): _page(i, 4)["data"][0] for i in range(1, 5)}
                builder._save_catalog(path, rows, complete=True)
                with mock.patch.object(builder, "_request_json", side_effect=[
                    _page(i, 4) for i in range(1, 5)
                ]) as get, mock.patch.object(builder.time, "sleep"):
                    builder.fetch_catalog(path, **options)
                self.assertEqual(get.call_count, count)

    def test_invalid_listing_never_overwrites_a_good_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "catalog.json"
            builder._save_catalog(path, {"1": _page(1, 3)["data"][0]}, complete=True)
            previous = path.read_bytes()
            for invalid in ([], [None], [{"name": "No ID"}]):
                with mock.patch.object(builder, "_request_json", return_value={"data": invalid}), \
                        self.assertRaises(RuntimeError):
                    builder.fetch_catalog(path)
                self.assertEqual(path.read_bytes(), previous)

    def test_partial_cache_must_finish_every_catalog_page(self):
        with tempfile.TemporaryDirectory() as temp_folder:
            catalog_path = Path(temp_folder) / "catalog.json"
            catalog_path.write_text(
                json.dumps(
                    {
                        "complete": False,
                        "submissions": {
                            "1": _page(1, 3)["data"][0],
                            "2": _page(2, 3)["data"][0],
                        },
                    }
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.object(
                    builder,
                    "_request_json",
                    side_effect=[_page(1, 3), _page(2, 3), _page(3, 3)],
                ) as request,
                mock.patch.object(builder.time, "sleep"),
            ):
                submissions, complete = builder.fetch_catalog(catalog_path)

            self.assertTrue(complete)
            self.assertEqual(len(submissions), 3)
            self.assertEqual(request.call_count, 3)


if __name__ == "__main__":
    unittest.main()

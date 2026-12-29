"""Exercise the local playlist library with synthetic metadata only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from smw_music_playlists import PlaylistStore, normalize_track, unique_tracks


class PlaylistTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "profile"
        self.store = PlaylistStore(self.folder)
        self.first = dict(submission_id="301", title="Clouds", author="Tester", spc_filename="day.spc")
        self.second = dict(self.first, submission_id="302", title="Stars", spc_filename="night.spc")

    def test_metadata_only(self):
        raw = dict(self.first, submission_id=301, title=" Clouds  ", submission_url="https://example.invalid",
                   raw_audio=b"discard", username="private")
        self.assertEqual(normalize_track(raw), self.first)
        self.assertEqual(normalize_track({"submission_id": 1, "title": "Song"}),
                         dict(submission_id="1", title="Song", author="", spc_filename=""))
        self.store.save("Today", [raw])
        self.assertEqual(self.store.load("Today"), [self.first])
        self.assertNotIn("private", self.store.path.read_text(encoding="utf-8"))

    def test_unique_tracks_normalizes_ids_and_keeps_first_submission_metadata(self):
        variant = dict(self.first, submission_id=301, title="Alternate", spc_filename="alternate.spc")
        other = dict(self.first, submission_id="303")
        tracks = [self.first, variant, self.second, self.first, other]
        self.assertEqual(unique_tracks(iter(tracks)), [self.first, self.second, other])
        self.assertEqual(unique_tracks([variant, self.first]), [dict(variant, submission_id="301")])
        self.assertEqual(unique_tracks([]), [])
        self.assertRaises(ValueError, unique_tracks, [self.first, dict(variant, submission_id="0301")])

    def test_saved_playlist_retains_distinct_submissions_in_order_across_restart(self):
        self.assertEqual(self.store.names(), [])
        tracks = [self.second, self.first, self.second]
        self.assertEqual(self.store.save("  Late    night ", tracks), "Late night")
        saved = json.loads(self.store.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["playlists"]["Late night"], [self.second, self.first])
        reopened = PlaylistStore(self.folder)
        loaded = reopened.load("LATE NIGHT")
        self.assertEqual(loaded, [self.second, self.first])
        loaded[0]["title"] = "Changed"
        loaded.pop()
        self.assertEqual(reopened.load("Late night"), [self.second, self.first])

    def test_loading_a_legacy_playlist_deduplicates_only_in_memory(self):
        legacy = [self.first, self.second, dict(self.first, spc_filename="other.spc"), self.second]
        original = json.dumps({"schema": 1, "playlists": {"Old": legacy}}).encode("utf-8")
        self.folder.mkdir()
        self.store.path.write_bytes(original)
        self.assertEqual(self.store.names(), ["Old"])
        self.assertEqual(self.store.load("old"), [self.first, self.second])
        self.assertEqual(self.store.path.read_bytes(), original)
        self.store.save("New", [self.first])
        self.assertEqual(json.loads(self.store.path.read_bytes())["playlists"]["Old"], legacy)
        self.store.save("Old", self.store.load("Old"), overwrite=True)
        self.assertEqual(json.loads(self.store.path.read_bytes())["playlists"]["Old"], legacy[:2])

    def test_overwrite_requires_confirmation_and_delete_preserves_other_playlists(self):
        self.store.save("Winter", [self.first])
        self.store.save("café", [self.second])
        self.assertEqual(self.store.names(), ["café", "Winter"])
        self.assertRaises(FileExistsError, self.store.save, " CAFE\u0301 ", [self.first])
        self.assertEqual(self.store.load("Café"), [self.second])
        self.assertEqual(self.store.save("CAFÉ", [self.first], overwrite=True), "café")
        self.assertEqual(self.store.load("café"), [self.first])
        self.store.delete(" CAFÉ ")
        self.assertEqual(self.store.names(), ["Winter"])
        self.assertRaises(FileNotFoundError, self.store.delete, "Café")
        self.assertRaises(FileNotFoundError, self.store.load, "café")

    def test_invalid_input_preserves_the_previous_playlist(self):
        self.store.save("Mix", [self.first])
        for sid in (None, 0, -1, True, "00", "1&x=2", "1\n", "12345678901"):
            with self.subTest(sid=sid):
                self.assertRaises(ValueError, normalize_track, dict(self.first, submission_id=sid))
        for name in (None, "", "  ", "\x00"):
            self.assertRaises(ValueError, self.store.save, name, [self.second])
        for tracks in ([], None, "test", [None], [self.second, {}], [dict(self.second, title=" ")],
                       [dict(self.first, author={})], [dict(self.first, spc_filename=b"invalid")]):
            self.assertRaises(ValueError, self.store.save, "Mix", tracks, overwrite=True)
        self.assertEqual(self.store.load("Mix"), [self.first])

    def test_invalid_or_newer_library_is_never_overwritten(self):
        self.store.save("Mix", [self.first])
        track = json.dumps([self.first])
        for text in ("{", "[]", '{"schema":2,"playlists":{}}',
                     '{"schema":1,"playlists":{"Mix":[{}]}}',
                     '{"schema":1,"playlists":{"Mix":%s,"Mix":%s}}' % (track, track),
                     '{"schema":1,"playlists":{"Mix":%s,"MIX":%s}}' % (track, track)):
            with self.subTest(text=text):
                self.store.path.write_text(text, encoding="utf-8")
                self.assertRaises(ValueError, self.store.names)
                self.assertRaises(ValueError, self.store.save, "Mix", [self.first], overwrite=True)
                self.assertRaises(ValueError, self.store.delete, "Mix")
                self.assertEqual(self.store.path.read_text(encoding="utf-8"), text)

    def test_interrupted_replace_preserves_old_data_and_cleans_up_temp_file(self):
        self.store.save("Mix", [self.first])
        with mock.patch("smw_music_playlists.os.replace", side_effect=OSError("busy")):
            self.assertRaises(OSError, self.store.save, "Mix", [self.second], overwrite=True)
            self.assertRaises(OSError, self.store.delete, "Mix")
        self.assertEqual(list(self.folder.iterdir()), [self.store.path])
        self.assertEqual(self.store.load("Mix"), [self.first])

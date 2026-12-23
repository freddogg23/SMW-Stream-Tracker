"""Synthetic LoROM and SPC fixtures. No copyrighted game or audio is needed."""
import gzip
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from release_tools.build_game_music_catalog import spc_keys
import smw_game_music as music
from smw_music_live_ui import ChannelView, _label, _now_playing


def payload(base, note=12):
    data = bytearray(112)
    struct.pack_into("<4H", data, 0, base + 8, base + 24, 255, base + 2)
    struct.pack_into("<H", data, 8, base + 40)
    struct.pack_into("<H", data, 24, base + 56)
    data[40:96] = bytes(range(1, 57))
    data[65] = note
    data[69:71] = b"\xfc\xe9"
    struct.pack_into("<H", data, 71, base + 82)
    return bytes(data)


def rom_data():
    rom = bytearray(0x80000)
    rom[0x7fd5] = 0x30
    rom[0x70000:0x70005] = b"@AMK\0"
    rom[0x70008:0x7000b] = bytes.fromhex("00848e")
    rom[0x70060:0x70068] = bytes.fromhex("8f00b07fcf00b07f")
    rom[0x70400+30:0x70400+36] = bytes.fromhex("00908effffff")
    block = payload(0x2b34)
    struct.pack_into("<4s4H", rom, 0x70ff8, b"STAR", len(block)+3,
                     (len(block)+3)^65535, len(block), 0x2b34)
    rom[0x71004:0x71004+len(block)] = block
    return bytes(rom)


def reference(count=10):
    spc = bytearray(0x10200)
    spc[:27] = b"SNES-SPC700 Sound File Data"
    spc[65792+93] = 0x30
    table = 0x2380
    start = 0x2b60
    values = [table + count * 2 + 10 * i for i in range(count - 1)] + [start]
    struct.pack_into(f"<{count}H", spc, 256 + table, *values)
    block = payload(start)
    spc[256+start:256+start+len(block)] = block
    return spc_keys(spc)


def catalog(*ids):
    doc = {"schema": 1, "tracks": [[reference(), sid, "Test music", "Porter", "track.spc"]
                                    for sid in ids]}
    return music.load_catalog(gzip.compress(json.dumps(doc).encode()))


class GameMusicTests(unittest.TestCase):
    def test_compact_overworld_label_preserves_song_and_full_result(self):
        name = "A Long Video Game Name and Subtitle - A Village Theme (Day Version)"
        state = {"overworld": True, "slot": 95, "song": {"title": name}}
        self.assertEqual(_now_playing(state), "♪  Overworld · A Village Theme (Day Version)")
        self.assertEqual(state["song"]["title"], name)
        state["song"] = None
        self.assertIn("Unidentified track 5F", _now_playing(state))
        self.assertEqual(_now_playing(None), "")

    def test_preview_requires_online_service_and_yields_to_published_index(self):
        game = music.GameMusic(preview_service="https://example.test")
        missing = music.HTTPError(music.CATALOG_URL, 404, "Missing", {}, None)
        with tempfile.TemporaryDirectory() as bundle, patch.dict(os.environ), \
                patch.object(sys, "_MEIPASS", bundle, create=True), \
                patch.object(music, "fetch_catalog", side_effect=missing) as download, \
                patch("smwc_music_index.fetch_cloud_music_catalog_status") as online:
            os.environ.pop("SMW_STREAM_TRACKER_SEQUENCES_URL", None)
            data, message = game._download()
            self.assertIsNone(data)
            self.assertIn("published", message)
            online.assert_not_called()
            folder = Path(bundle) / "music_preview"
            folder.mkdir()
            doc = {"schema": 1, "tracks": [[reference(), "123", "Song", "Porter", "track.spc"]]}
            (folder / "SMWCentralSequences.json.gz").write_bytes(gzip.compress(json.dumps(doc).encode()))
            online.side_effect = OSError("offline")
            with self.assertRaises(OSError):
                game._download()
            online.side_effect = None
            data, message = game._download()
            self.assertIsInstance(data, music.PreviewCatalog)
            self.assertEqual(music.lookup(reference(), data)["submission_id"], "123")
            self.assertFalse(message)
            game.catalog = data
            online.reset_mock()
            download.side_effect = None
            download.return_value = catalog("456")
            data, message = game._download()
            self.assertNotIsInstance(data, music.PreviewCatalog)
            self.assertEqual(music.lookup(reference(), data)["submission_id"], "456")
            game.catalog = data
            download.side_effect = missing
            self.assertIsNone(game._download()[0])
            online.assert_not_called()

    def test_connection_failure_never_activates_packaged_preview(self):
        game = music.GameMusic(preview_service="https://example.test")
        error = music.HTTPError(music.CATALOG_URL, 503, "Unavailable", {}, None)
        with patch.object(music, "fetch_catalog", side_effect=error), \
                patch.object(music, "_preview_catalog") as fallback:
            data, message = game._download()
            self.assertIsNone(data)
            self.assertIn("503", message)
            fallback.assert_not_called()

    def test_normalized_key_uses_all_significant_bytes(self):
        for size in (10, 11):
            expected = reference(size)
            self.assertEqual(len(expected), 2)
            for header in (b"", bytes(512)):
                _, slots = music.read_rom(header + rom_data())
                self.assertNotEqual(slots[10][0], expected[0])
                self.assertEqual(slots[10][1], expected[1])
                self.assertEqual(music.lookup(slots[10], catalog("123"))["title"], "Test music")
                self.assertIsNone(music.lookup(slots[10], catalog("123", "456")))
                self.assertIsNone(music.lookup(music.song_keys(payload(0x2b34, 15), 0x2b34),
                                               catalog("123")))

    def test_unverified_driver_or_malformed_table_is_rejected(self):
        for offset in [0x7fd5, 0x70000, 0x70060, 0x70ff8, 0x70fff]:
            data = bytearray(rom_data())
            data[offset] ^= 1
            with self.assertRaises(ValueError):
                music.read_rom(bytes(data))

    def test_changed_opening_volume_matches_after_relocation_but_notes_must_agree(self):
        def sample(base, volume, note=12):
            block = bytearray(payload(base, note))
            # Fixed setup commands precede global volume. Include an E0
            # parameter in the echo command to test command boundaries.
            block[40:56] = bytes.fromhex("fa 04 04 fa 06 01 ef e0 23 23 f4 02 e7 b4 e0 00")
            block[55] = volume
            return music.song_keys(block, base)

        game = sample(0x2b1d, 215)
        reference_keys = sample(0x2e24, 255)
        self.assertEqual(len(game), 3)
        self.assertNotEqual(game[0], reference_keys[0])
        self.assertNotEqual(game[1], reference_keys[1])
        self.assertEqual(game[2], reference_keys[2])
        tracks = [[reference_keys, "100", "Original", "Example", "original.spc"]]

        def read():
            return music.load_catalog(gzip.compress(json.dumps({"schema":1, "tracks":tracks}).encode()))

        self.assertEqual(music.lookup(game, read())["submission_id"], "100")
        self.assertIsNone(music.lookup(sample(0x2b1d, 215, 13), read()))
        # A second submission differing only in volume makes the fallback
        # ambiguous. An exact or relocation-only match still wins.
        tracks.append([sample(0x2a00, 180), "200", "Other", "Example", "other.spc"])
        self.assertIsNone(music.lookup(game, read()))
        self.assertEqual(music.lookup(reference_keys, read())["submission_id"], "100")
        self.assertEqual(music.lookup(sample(0x2b1d, 180), read())["submission_id"], "200")

    def test_volume_operand_is_never_guessed_from_note_or_command_data(self):
        for prefix in ("e7 e0 80", "10 e0 80", "e9 e0 80", "fa 06 81 e0 80", "80 e0 40"):
            block = bytearray(payload(0x2800))
            data = bytes.fromhex(prefix)
            block[40:40+len(data)] = data
            self.assertEqual(len(music.song_keys(block, 0x2800)), 2, prefix)

    def test_wrong_local_rom_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.sfc"
            path.write_bytes(rom_data())
            with self.assertRaises(ValueError):
                music.analyze_file(path, "a"*64)

    def test_shared_fields_and_live_transition(self):
        w = SimpleNamespace(previous_rom_path="test.sfc", config={}, current_amk_identity=(10,257,3),
                            stop_event=threading.Event(), current_hack_record={
                                "title": "Test", "local_rom_path": "C:/Games/test.sfc",
                                "private_note": "never share this"})
        g = music.GameMusic()
        context = music._context(w)
        self.assertIsNotNone(context)
        g.inbox.put((context, music.read_rom(rom_data()), catalog("123"), ""))
        state = g.tick(w)
        self.assertEqual(set(state), {"hack","rom","slot","level","room","song"})
        self.assertEqual(state["song"], {"title":"Test music","submission_id":"123"})
        self.assertNotIn("Games", str(state))
        self.assertEqual(g.current(w)["submission_url"], music.details_url("123"))
        w.current_amk_identity = (11,257,3)
        self.assertEqual(g.current(w), {})
        self.assertIsNone(g.tick(w)["song"])
        w.current_amk_identity = None
        self.assertIsNone(g.tick(w))
        w.current_amk_identity = (10,258,3)
        self.assertEqual(g.tick(w)["room"], 258)
        w.previous_rom_path = "new.sfc"
        self.assertEqual(g.current(w), {})
        g.inbox.put((context, music.read_rom(rom_data()), catalog("123"), ""))
        self.assertIsNone(g.tick(w))
        self.assertFalse(w.amk_tracking_enabled)
        self.assertIsNone(g.tick(None))

    def test_changing_channel_ignores_late_replies(self):
        view = ChannelView()
        view.watch("first", 0)
        first = view.generation
        view.watch("second", 5)
        view.inbox.put((first, ({"hack": "old"}, "")))
        with patch("smw_music_live_ui.threading.Thread"):
            view.tick()
        self.assertIsNone(view.state)
        view.inbox.put((view.generation, ({"hack":"new"}, "")))
        view.tick()
        self.assertEqual(view.state["hack"], "new")
        view.stop()
        self.assertIsNone(view.state)

    def test_reuses_match_through_rooms_and_recognizes_overworld_separately(self):
        w = SimpleNamespace(previous_rom_path="test.sfc", config={}, current_amk_identity=(10,257,3),
                            stop_event=threading.Event(), current_hack_record={
                                "title": "Test", "local_rom_path": "C:/Games/test.sfc"})
        game = music.GameMusic()
        context = music._context(w)
        parsed = music.read_rom(rom_data())
        index = catalog("123")
        game.inbox.put((context, parsed, index, ""))
        with patch.object(music, "lookup", wraps=music.lookup) as resolve:
            self.assertEqual(game.tick(w)["song"]["title"], "Test music")
            self.assertIn(10, w.amk_song_slots)
            for room in (257, 257, 258, 259):
                w.current_amk_identity = (10,room,3)
                self.assertEqual(game.tick(w)["room"], room)
                self.assertEqual(game.current(w)["title"], "Test music")
            self.assertEqual(resolve.call_count, 1)
            game.refresh_at = 0
            w._amk_held_level = 3
            with patch("smw_game_music.threading.Thread") as thread:
                game.tick(w)
                thread.assert_not_called()
            game.refresh_at = float("inf")
            w._amk_held_level = None
            w.current_amk_identity = None
            w._amk_finished_level = 3
            self.assertIsNone(game.tick(w))
            self.assertEqual(game.current(w), {})
            w._amk_finished_level = None
            w.current_amk_identity = (10, *music.AMK_OVERWORLD_CONTEXT)
            state = game.tick(w)
            self.assertTrue(state["overworld"])
            self.assertEqual((state["level"], state["room"]), (0, 0))
            self.assertIn("Overworld", _label(state))
            self.assertNotIn("Room", _label(state))
            self.assertEqual(state["song"]["submission_id"], "123")
            self.assertEqual(resolve.call_count, 2)
            w.current_amk_identity = (11, *music.AMK_OVERWORLD_CONTEXT)
            self.assertIsNone(game.tick(w)["song"])
            self.assertEqual(game.current(w), {})
            self.assertEqual(resolve.call_count, 3)
        with patch.object(music, "analyze_file") as analyze, \
                patch.object(music, "fetch_catalog", return_value=index):
            game._scan(context, True, parsed)
            analyze.assert_not_called()

    def test_reward_prefers_live_match_even_without_audio_source(self):
        from tests.test_connection_services import load_tracker_module
        t = load_tracker_module()
        app = t.TrackerApp.__new__(t.TrackerApp)
        app.config = {}
        app.worker = SimpleNamespace(current_amk_identity=(10,1,1), amk_tracking_enabled=True)
        expected = {"title":"Test music","submission_url":music.details_url("123")}
        game = SimpleNamespace(current=lambda worker: expected if worker.current_amk_identity else {})
        app.live_music = SimpleNamespace(game=game)
        self.assertEqual(app._current_level_song_result(), expected)
        app.worker.current_amk_identity = None
        self.assertEqual(app._current_level_song_result(), {})

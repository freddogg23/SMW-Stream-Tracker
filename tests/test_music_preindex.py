"""The downloader and live reader share only verified local song metadata."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_music as music
import smw_music_preindex as cache
from tests import test_game_music, test_music_am4, test_music_amm, test_music_banks


class PreindexTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root)))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("unexpected network access")))
        self.rom = test_game_music.rom_data()
        self.digest = hashlib.sha256(self.rom).hexdigest()
        self.entry = cache._path(self.digest)

    def download(self):
        app = Mock()
        app.downloader_cancel_event = threading.Event()
        app._distinct_library_game = lambda game: game
        app.root.after = lambda _, callback: callback()
        base = self.root / "base.sfc"
        base.write_bytes(b"placeholder")
        row = {"title": "Synthetic test", "smwc_id": "123", "download_url": "mock.zip"}
        with patch.object(tracker, "rom_builder_download_file"), \
                patch.object(tracker, "rom_builder_extract_patches", return_value=[Path("test.bps")]), \
                patch.object(tracker, "rom_builder_apply_patch_with_variants", return_value=(self.rom, "raw")):
            tracker.TrackerApp._filtered_hack_download_worker(
                app, [row], base, self.root / "library", None, "", "", "")
        results, paths, cancelled, error = app._finish_filtered_hack_download.call_args.args[:4]
        self.assertFalse(cancelled or error, (results, error))
        path = Path(paths["123"])
        self.assertEqual(path.read_bytes(), self.rom)
        return path

    def test_unseen_hack_gets_live_title_without_download_history_sram_or_listening(self):
        from concurrent.futures import wait
        import queue
        from types import SimpleNamespace
        from smw_music_live_ui import LiveMusicUI

        # No game or save has ever been indexed. Move the fixture's known
        # song to a different slot in each new ROM and read it at runtime.
        catalog = test_game_music.catalog("345")

        def immediate(*, target, args, **kwargs):
            return SimpleNamespace(start=lambda: target(*args))

        self.enterContext(patch.object(music, "threading", SimpleNamespace(Thread=immediate)))
        self.enterContext(patch.object(music, "fetch_catalog", return_value=catalog))
        bridge = self.enterContext(patch.object(tracker.websocket, "create_connection")).return_value
        for slot, platform in enumerate(("MiSTer", "FXPAK Pro", "RetroArch"), 20):
            with self.subTest(platform=platform):
                rom = bytearray(self.rom)
                dst = 0x70400 + slot * 3
                rom[dst:dst + 6] = rom[0x70400 + 30:0x70400 + 36]
                rom[0x70400 + 30:0x70400 + 36] = bytes(6)
                path = self.root / f"New hack {slot}.sfc"
                path.write_bytes(rom)
                self.assertIsNone(cache.preindexed(rom))
                worker = tracker.TrackerWorker({"selected_platform": platform}, queue.Queue())
                self.addCleanup(worker._stop_amk_reader)
                worker.previous_rom_path = str(path) if platform == "RetroArch" else "/Games/" + path.name
                worker.current_hack_record = {"title": path.stem, "local_rom_path": str(path)}
                game = music.GameMusic()
                game.audio = Mock()
                game.audio.recalled.side_effect = AssertionError("unexpected audio lookup")
                game.tick(worker)
                game.tick(worker)
                self.assertTrue(worker.amk_tracking_enabled)
                bridge.recv.return_value = bytes([slot])
                raw = dict(mode=tracker.LEVEL_MODE, level_number=257, translevel=3, music_track=1)
                for _ in range(5):
                    reader = worker._amk_reader
                    if reader and reader.pending:
                        self.assertFalse(wait([reader.pending], timeout=2).not_done)
                    worker._poll_amk_slot(raw, platform)
                state = game.tick(worker)
                self.assertEqual(state["slot"], slot)
                self.assertEqual(LiveMusicUI.dashboard_song(SimpleNamespace(state=state)),
                                 ("Test music", music.details_url("345")))
                self.assertEqual(path.read_bytes(), rom)

    def test_new_download_reuses_index_and_current_catalog(self):
        path = self.download()
        self.assertTrue(self.entry.is_file())
        self.assertNotIn(path.name.encode(), self.entry.read_bytes())
        with patch.object(music, "read_rom", side_effect=AssertionError("reparsed")):
            digest, layout = music.analyze_file(path, self.digest)
        self.assertEqual(digest, self.digest)
        for current in ("345", "555"):
            self.assertEqual(music.lookup(layout[10], test_game_music.catalog(current))["submission_id"], current)
        with self.assertRaisesRegex(ValueError, "mapped ROM"):
            music.analyze_file(path, "f" * 64)

    def test_copier_header_preserves_normalized_identity_but_invalidates_exact_cache(self):
        prefixed = bytes(512) + self.rom
        cache.preindex(prefixed)
        self.assertEqual(cache.preindexed(prefixed), music.read_rom(self.rom))
        self.assertIsNone(cache.preindexed(self.rom))
        self.assertIsNone(cache.preindexed(b"!" + prefixed[1:]))

    def test_stale_corrupt_or_different_revisions_fall_back_to_live_parse(self):
        path = self.download()
        record = self.entry.read_bytes()
        for value in (record[:-1], b"?" * (cache._LIMIT + 100), b"no metadata"):
            self.entry.write_bytes(value)
            self.assertIsNone(cache.preindexed(self.rom))
            self.assertEqual(music.analyze_file(path), music.read_rom(self.rom))
        self.entry.write_bytes(record)
        with patch.object(cache, "_REVISION", 99):
            self.assertIsNone(cache.preindexed(self.rom))
        changed = self.rom[:-1] + b"x"
        cache._path(hashlib.sha256(changed).hexdigest()).write_bytes(record)
        self.assertIsNone(cache.preindexed(changed))

    def test_index_failure_never_breaks_download(self):
        with patch.object(cache.tempfile, "NamedTemporaryFile", side_effect=OSError("unwritable")):
            path = self.download()
        self.assertFalse(self.entry.exists())
        self.assertEqual(music.analyze_file(path), music.read_rom(self.rom))
        cache.preindex(b"unsupported")
        self.assertIsNone(cache.preindexed(b"unsupported"))

    def test_fixed_bank_title_aliases_survive_reload(self):
        for call in (0x48, 0x0e, 0x59):
            raw = test_music_banks._rom()
            raw[0x16C4] = call
            rom = bytes(raw)
            with patch("smw_legacy_music.read_fixed", return_value=test_music_banks._read(raw)):
                cache.preindex(rom)
                digest, original = music.read_rom(rom)
            match, layout = cache.preindexed(rom)
            self.assertEqual((match, layout), (digest, original))
            self.assertEqual(layout.title_songs is layout.songs, call == 0x48)
            self.assertEqual(layout.title_songs is layout.map_songs, call == 0x0e)
            self.assertEqual(layout.select(1, 1, 3, False), 1)

    def test_fixed_room_selectors_keep_none_empty_and_per_room_fingerprints_distinct(self):
        rom = bytes(test_music_banks._rom())
        for overrides in (None, {}, {0: (1, ("a" * 64,)), 511: (1, ("b" * 64,))}):
            bank = test_music_banks._read(rom)
            bank.room_overrides = overrides
            with patch("smw_legacy_music.read_fixed", return_value=bank):
                cache.preindex(rom)
            _, restored = cache.preindexed(rom)
            self.assertEqual(restored.songs.room_overrides, overrides)

    def test_invalid_room_entries_and_pre_override_schema_are_rejected(self):
        rom = bytes(test_music_banks._rom())
        with patch("smw_legacy_music.read_fixed", return_value=test_music_banks._read(rom)):
            cache.preindex(rom)
        path = cache._path(hashlib.sha256(rom).hexdigest())
        doc = json.loads(path.read_bytes().split(b"\n", 1)[1])

        def verify_miss():
            payload = json.dumps(doc, separators=(",", ":")).encode()
            path.write_bytes(hashlib.sha256(payload).hexdigest().encode() + b"\n" + payload)
            self.assertIsNone(cache.preindexed(rom))

        for key, slot, keys in (("512", 1, ["a" * 64]), ("-1", 1, ["a" * 64]), ("01", 1, ["a" * 64]),
                                ("1", 0, ["a" * 64]), ("1", 2, ["a" * 64]), ("1", 255, ["a" * 64]),
                                ("1", True, ["a" * 64]),
                                ("1", 1, []), ("1", 1, ["x" * 64]), ("1", 1, ["a" * 64] * 9)):
            doc[2]["room_overrides"] = {key: [slot, keys]}
            verify_miss()
        del doc[2]["room_overrides"]
        verify_miss()
        doc[0] = 1
        verify_miss()

    def test_old_banks_keep_their_selectors_and_only_valid_addresses(self):
        for raw in (test_music_am4.image(False), test_music_am4.image(True), test_music_am4.older_image(),
                    test_music_amm.amm_rom()):
            rom = bytes(raw)
            cache.preindex(rom)
            digest, layout = cache.preindexed(rom)
            self.assertEqual((digest, layout), music.read_rom(rom))
            self.assertEqual(type(layout.songs), type(music.read_rom(rom)[1].songs))
            path = cache._path(digest)
            doc = json.loads(path.read_bytes().split(b"\n", 1)[1])
            doc[2]["address"] = "123456"
            payload = json.dumps(doc, separators=(",", ":")).encode()
            path.write_bytes(hashlib.sha256(payload).hexdigest().encode() + b"\n" + payload)
            self.assertIsNone(cache.preindexed(rom))

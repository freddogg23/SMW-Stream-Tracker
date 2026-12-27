"""Desktop routing with only synthetic ROMs, match results and online indexes."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import smw_game_music as gm
from smw_music_live_ui import LiveMusicUI
import smw_music_preindex as cache
from smw_stock_music import _STOCK_TITLES
from tests.test_game_music import rom_data


def track(title, sid="33"):
    return dict(title=title, submission_id=sid, submission_url=gm.details_url(sid),
                strategy="Alternate ROM arrangement")


class ArrangementRoutingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(root)))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("network")))
        self.enterContext(patch("smw_music_score._voices",
                                return_value=(b"hello world " * 5, b"test-case!! " * 5)))
        self.rom = bytes(512) + rom_data()
        self.path = root / "demo.smc"
        self.path.write_bytes(self.rom)
        self.worker = SimpleNamespace(previous_rom_path=self.path.name, config={},
                                      stop_event=threading.Event(), current_amk_identity=(10, 1, 3),
                                      current_hack_record={"title": "Demo", "local_rom_path": str(self.path)})
        self.context = gm._context(self.worker)
        self.game = gm.GameMusic()
        self.audio = self.game.audio = Mock(online=True)
        self.audio.recalled.return_value = track("Audio", "11")
        self.pool = self.enterContext(ThreadPoolExecutor(max_workers=1))
        self.digest, self.layout = gm.read_rom(self.rom)
        self.first, self.second, self.score = self.layout[10]
        self.exact = track("Exact", "77")
        self.alt = track("Alternate")
        self.catalog = {"c" * 64: self.alt}
        self.fetch = self.enterContext(patch.object(gm, "fetch_catalog", return_value=self.catalog))
        self.matcher = Mock(return_value={self.first: self.alt})
        self.enterContext(patch.dict(sys.modules,
                                    smw_music_arrangements=SimpleNamespace(find_arrangements=self.matcher)))

    def scan(self, refresh_only=False):
        parsed = (self.game.digest, self.game.slots) if refresh_only else None
        self.pool.submit(self.game._scan, self.context, True, parsed).result(timeout=5)
        return self.game.tick(self.worker)

    def test_preindex_keeps_header_routes_to_dashboard_and_does_not_read_twice(self):
        cache.preindex(self.rom)
        self.assertEqual(cache.preindexed(self.rom), (self.digest, self.layout))
        self.matcher.assert_not_called()
        with patch.object(gm, "read_rom", side_effect=AssertionError), \
                patch.object(gm, "_read_file", wraps=gm._read_file) as read:
            state = self.scan()
            ui = SimpleNamespace(state=state, game=self.game)
            self.assertEqual(LiveMusicUI.dashboard_song(ui), ("Alternate", gm.details_url("33")))
            for context in (gm.AMK_TITLE_CONTEXT, gm.AMK_OVERWORLD_CONTEXT, (5, 8)):
                identity = self.worker.current_amk_identity = (10, *context)
                self.assertEqual(self.game._direct(identity), self.alt)
                self.assertEqual(self.game._song(identity), self.alt)
                self.assertEqual(self.game.current(self.worker), self.alt)
                self.assertEqual(self.game.tick(self.worker)["song"]["title"], "Alternate")
            read.assert_called_once()
            self.matcher.assert_called_once_with(self.rom, self.layout, self.catalog)
            self.fetch.assert_called_once()
            self.audio.recalled.assert_not_called()

    def start_pending(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def delayed(*args):
            started.set()
            release.wait(5)
            return {self.first: self.alt}
        self.matcher.side_effect = delayed
        self.layout[11] = ("e" * 64,)
        self.catalog["e" * 64] = self.exact
        with patch.object(gm, "read_rom", return_value=(self.digest, self.layout)):
            task = self.pool.submit(self.game._scan, self.context, True)
            self.assertTrue(started.wait(5))
        return task, release

    def test_exact_hit_available_before_matcher_finishes_no_premature_audio_or_rescan(self):
        task, release = self.start_pending()
        self.worker.current_amk_identity = (11, 1, 3)
        self.assertEqual(self.game.tick(self.worker)["song"]["title"], "Exact")
        self.assertTrue(self.game.pending)
        self.worker.current_amk_identity = (10, 1, 3)
        self.assertFalse(self.game.tick(self.worker)["song"])
        self.assertFalse(self.game.current(self.worker))
        release.set()
        task.result(timeout=5)
        self.assertEqual(self.game.tick(self.worker)["song"]["title"], "Alternate")
        self.assertFalse(self.game.pending)
        self.audio.recalled.assert_not_called()
        self.matcher.assert_called_once()

    def test_late_answer_cannot_replace_a_new_game_or_catalog(self):
        for switch in ("game", "catalog"):
            with self.subTest(switch=switch):
                self.game = gm.GameMusic()
                task, release = self.start_pending()
                self.assertFalse(self.game.tick(self.worker)["song"])
                if switch == "game":
                    self.assertIsNone(self.game.tick(None))
                    self.game.inbox.put((self.context, ("b" * 64, self.layout), self.catalog, ""))
                else:
                    self.game.catalog = {"b" * 64: self.exact}
                release.set()
                task.result(timeout=5)
                self.assertFalse(self.game.tick(self.worker)["song"])
                self.assertFalse(self.game.pending)
                self.assertFalse(self.game.current(self.worker))

    def test_refresh_only_reopens_on_changed_index_and_rechecks_normalized_rom(self):
        with patch.object(gm, "_read_file", wraps=gm._read_file) as read:
            self.assertEqual(self.scan()["song"]["title"], "Alternate")
            self.fetch.return_value = dict(self.catalog)
            self.scan(True)
            read.assert_called_once()
            self.matcher.assert_called_once()
            revised = track("Revised")
            self.fetch.return_value = {"c" * 64: revised}
            self.matcher.return_value = {self.first: revised}
            self.assertEqual(self.scan(True)["song"]["title"], "Revised")
            self.assertEqual(self.matcher.call_count, 2)
            self.path.write_bytes(self.rom[:-1] + b"X")
            self.fetch.return_value = {"b" * 64: self.exact}
            self.assertEqual(self.scan(True)["song"]["title"], "Audio")
            self.assertEqual(self.matcher.call_count, 2)
            self.assertEqual(read.call_count, 3)
            self.fetch.return_value = {self.score: self.exact}
            self.assertEqual(self.scan(True)["song"]["title"], "Exact")
            self.assertEqual(read.call_count, 3)

    def test_exact_stock_aliases_and_ambiguous_keys_always_take_precedence(self):
        self.layout.update({11: ("e" * 64, self.second, self.score),
                            12: ("d" * 64, next(iter(_STOCK_TITLES)), "f" * 64),
                            13: ("b" * 64, "1" * 64, "2" * 64)})
        self.catalog.update({"e" * 64: self.exact, "2" * 64: None})
        for i, (score, (reference, sid)) in enumerate(gm._ALTERNATE_SCORES.items(), 14):
            self.layout[i] = (str(i) * 32, self.second, score)
            self.catalog[reference] = track("Earlier alias", sid)
        self.matcher.return_value = {keys[0]: self.alt for keys in self.layout.values()}
        with patch.object(gm, "read_rom", return_value=(self.digest, self.layout)):
            self.scan()
        self.assertEqual(self.game._direct((10, 1, 3)), self.alt)
        self.assertEqual(self.game._direct((11, 1, 3)), self.exact)
        self.assertEqual(self.game._direct((12, 1, 3))["strategy"], "Stock SMW")
        self.assertFalse(self.game._direct((13, 1, 3)))
        for slot in (14, 15):
            self.assertEqual(self.game._direct((slot, 1, 3))["title"], "Earlier alias")
        self.catalog[self.score] = None
        self.assertFalse(self.game._direct((10, 1, 3)))

    def test_optional_failure_falls_back_and_does_not_spin(self):
        self.matcher.side_effect = OSError("missing optional resource")
        self.assertEqual(self.scan()["song"]["title"], "Audio")
        self.assertFalse(self.game.pending)
        for _ in range(4):
            self.assertEqual(self.game.tick(self.worker)["song"]["title"], "Audio")
        self.scan(True)
        self.matcher.assert_called_once()
        self.assertEqual(self.fetch.call_count, 2)

    def test_no_matcher_for_ambiguous_or_already_identified_sequences(self):
        duplicate = {10: self.layout[10], 11: (self.first, "a" * 64, "b" * 64)}
        self.assertFalse(gm._unmatched(duplicate, {"b" * 64: None}))
        self.fetch.return_value = {self.second: None}
        self.assertEqual(self.scan()["song"]["title"], "Audio")
        self.fetch.return_value = {self.first: self.exact}
        self.assertEqual(self.scan(True)["song"]["title"], "Exact")
        self.matcher.assert_not_called()

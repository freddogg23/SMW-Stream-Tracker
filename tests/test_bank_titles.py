"""Fixed-bank names use a separate online catalog, never a guessed port ID."""
import gzip
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from release_tools.build_fixed_bank_titles import package
import smw_bank_titles as titles
import smw_game_music as gm
from smw_game_audio import GameAudio
from smw_music_banks import FixedBanks
from smw_music_live_ui import LiveMusicUI, _submission_link


A, B, C = (c * 64 for c in "abc")
NAME = "Example - First"
OTHER = "Example - Second"


def payload(tracks, **options):
    data = dict(schema=1, key="SMW-fixed-bank-v1", tracks=tracks)
    data.update(options)
    return gzip.compress(json.dumps(data).encode())


def layout():
    return gm.LegacyMusic(FixedBanks({1: (A,)}), "", {1: (B,)}, title_slot=1, title_songs={1: (C,)})


class BankCatalogTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("SMW_STREAM_TRACKER_SEQUENCES_URL", None)
        self.fetch = self.enterContext(patch.object(titles, "fetch", return_value={A: NAME, B: OTHER}))

    def test_reviewed_asset_builds_deterministically(self):
        data, records = package()
        self.assertEqual(data, package()[0])
        self.assertEqual(titles.decode(data), records)
        self.assertGreaterEqual(len(records), 342)
        self.assertIn("Super Mario Bros. 3 - Title Screen", records.values())

    def test_incomplete_duplicate_spoofed_or_oversized_inputs_fail(self):
        good = [[NAME, [A, B]]]
        self.assertEqual(titles.decode(payload(good)), {A: NAME, B: NAME})
        for bad in (payload(good, schema=True), payload(good, key="other"), payload(good, raw="no"),
                    payload([]), payload(good + [[OTHER, [B]]]), payload([[NAME, ["1"]]]),
                    payload([["Example - example.org", [A]]]), payload([["Example - line\nnext", [A]]]),
                    payload([[NAME, []]]), b"X" * (titles._LIMIT + 1), gzip.compress(b" " * (4*titles._LIMIT+1))):
            with self.assertRaises(ValueError):
                titles.decode(bad)

    def test_download_is_scoped_throttled_and_recovers_without_losing_titles(self):
        bank = layout()
        catalog = titles.BankTitles()
        self.assertFalse(catalog.refresh({}))
        with patch.dict(os.environ, SMW_STREAM_TRACKER_SEQUENCES_URL="https://example.invalid"):
            self.assertFalse(catalog.refresh(bank))
        self.fetch.assert_not_called()
        with patch.object(titles.time, "monotonic", return_value=100) as clock:
            self.assertTrue(catalog.refresh(bank))
            self.assertFalse(catalog.refresh(bank))
            clock.return_value += 3600
            self.fetch.side_effect = OSError()
            self.assertFalse(catalog.refresh(bank))
            self.assertEqual(catalog.resolve((A,))["title"], NAME)
            clock.return_value += 59
            self.assertFalse(catalog.due(bank))
            clock.return_value += 1
            self.fetch.side_effect = None
            self.fetch.return_value = {B: OTHER}
            self.assertTrue(catalog.refresh(bank))
            self.assertIsNone(catalog.resolve((A,)))

    def test_scan_returns_bank_first_without_waiting_for_general_catalog(self):
        game = gm.GameMusic()
        bank = layout()
        context = (1, "ROM", ("local.sfc", ""))
        with patch.object(gm, "analyze_file", return_value=(A, bank)), \
                patch.object(game, "_download", return_value=({C: None}, "")) as download:
            game._scan(context, True)
            download.assert_not_called()
            self.assertEqual(game.inbox.get_nowait(), (context, (A, bank), None, ""))
            self.assertEqual(game.bank_titles.resolve((A,))["title"], NAME)
            game._scan(context, True, (A, bank))
            self.fetch.assert_called_once()
            download.assert_called_once()
            self.assertEqual(game.inbox.get_nowait()[2], {C: None})

    def test_title_map_and_room_reuse_a_number_but_not_a_name(self):
        game = gm.GameMusic()
        bank = layout()
        bank.songs.room_overrides = {1: (1, (A,)), 2: (1, (B,))}
        worker = SimpleNamespace(current_hack_record={"title": "Example"}, current_amk_identity=None)
        app = SimpleNamespace(config={}, worker=worker, music_index_details={})
        audio = game.audio = GameAudio(app, game, lambda: None)
        game.bank_titles.entries = {A: NAME, B: OTHER, C: "Example - Title"}
        game.inbox.put(("context", (A, bank), {"test": None}, ""))
        with patch.object(gm, "_context", return_value="context"), patch.object(audio, "recalled") as recalled:
            for identity, expected in (((1, *gm.AMK_TITLE_CONTEXT), "Example - Title"),
                                       ((1, *gm.AMK_OVERWORLD_CONTEXT), OTHER),
                                       ((1, 1, 2), NAME), ((1, 2, 2), OTHER)):
                worker.current_amk_identity = identity
                state = game.tick(worker)
                self.assertEqual(state["song"], {"bank": True, "title": expected})
                self.assertEqual(LiveMusicUI.dashboard_song(SimpleNamespace(state=state)), (expected, ""))
                self.assertEqual(_submission_link(state), "")
                self.assertEqual(audio.tick(state), "")
                self.assertTrue(game.bank_titles.verified(game.current(worker)))
            recalled.assert_not_called()
            self.assertNotEqual(audio.key((1, 1, 2)), audio.key((1, 2, 2)))
            worker.current_amk_identity = (1, 3, 2)
            self.assertIsNone(game.tick(worker))
            self.assertEqual(game.current(worker), {})

    def test_new_labels_replace_misses_and_exact_submission_takes_priority(self):
        game = gm.GameMusic()
        game.slots = layout()
        game.catalog = {C: None}
        game.audio = Mock()
        game.audio.recalled.return_value = {"title": "Audio"}
        identity = (1, 3, 2)
        self.assertEqual(game._song(identity)["title"], "Audio")
        game.bank_titles.entries = {A: NAME}
        self.assertEqual(game._song(identity)["title"], NAME)
        game.catalog = {A: {"title": OTHER, "submission_id": "123"}}
        self.assertEqual(game._song(identity), game.catalog[A])
        game.catalog = {C: None}
        game.bank_titles.entries = {}
        self.assertEqual(game._song(identity)["title"], "Audio")

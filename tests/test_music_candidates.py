"""Exercise ROM routing and scoped observers with synthetic, non-musical data."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import struct
from threading import Barrier
import unittest
from unittest.mock import patch

from smw_game_music import read_rom
from smw_legacy_music import LegacyMusic
from smw_music_banks import FixedBanks
from smw_music_candidates import candidates, rows
from smw_music_score import _voices, collect_scores, full_digest, score_keys
from tests import test_game_music, test_music_am4, test_music_amk_variants, test_music_amm, test_music_carol


# Opaque stand-ins for the reader output. No actual score data is required.
_CHANNELS = (b"hello world " * 5, b"test-case!! " * 5)


def _score():
    return score_keys(b"", 0, ())


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.voices = self.enterContext(patch("smw_music_score._voices", return_value=_CHANNELS))

    def test_only_valid_full_scores_notify_and_keys_are_unchanged(self):
        normal = _score()
        self.assertEqual(len(normal), 1)
        self.assertEqual(normal, (full_digest(_CHANNELS),))
        seen = []
        with collect_scores(lambda *item: seen.append(item)):
            self.assertEqual(_score(), normal)
            self.voices.return_value = (b"short",)
            self.assertEqual(_score(), ())
        self.assertEqual(seen, [(normal[0], _CHANNELS)])

    def test_nested_exception_restores_previous_observer_and_threads_are_separate(self):
        barrier = Barrier(2)

        def worker():
            seen = []
            with collect_scores(lambda *_: seen.append("outer")):
                barrier.wait(timeout=5)
                with self.assertRaises(ValueError):
                    with collect_scores(lambda *_: seen.append("inner")):
                        _score()
                        raise ValueError
                _score()
                barrier.wait(timeout=5)
            _score()
            return seen

        with ThreadPoolExecutor(max_workers=2) as pool:
            workers = [pool.submit(worker) for _ in range(2)]
            for result in workers:
                self.assertEqual(result.result(), ["inner", "outer"])

    def test_level_map_title_and_room_rows(self):
        bank = FixedBanks({1: ("level",)})
        bank.room_overrides = {10: (1, ("room",))}
        layout = LegacyMusic(bank, "", {2: ("map",)}, title_songs={3: ("title",)})
        self.assertEqual(list(rows(layout)), [("level",), ("map",), ("title",), ("room",)])
        self.assertEqual(list(rows({1: ()})), [])

    def test_readers_round_trip_requested_rows_without_duplicate_candidates(self):
        # Add nonzero end markers so the synthetic empty streams in these
        # fixtures survive the real readers' directory-padding checks.
        carol = test_music_carol.fixture()
        carol[0xa400c + 0x40 + 79] = ord("L")
        carol[0xf000c + 0x29cd - 0x1360 + 79] = ord("M")
        variant = test_music_amk_variants._fixture("sa1")
        for offset in range(0x80000, 0x80400, 256):
            variant[offset + 83] = ord("X")
        for driver, image, count in (
            ("AMK", test_game_music.rom_data(), 1), ("SA1", variant, 1),
            ("AM4", test_music_am4.image(False), 5), ("HFD", test_music_am4.image(True), 3),
            ("early", test_music_am4.older_image(), 2), ("AMM", test_music_amm.amm_rom(), 1),
            ("Carol", carol, 2),
        ):
            with self.subTest(driver=driver):
                rom = bytes(image)
                _, layout = read_rom(rom)
                wanted = {row[0] for row in rows(layout)}
                self.assertEqual(len(wanted), count)
                with patch("smw_game_music.read_rom", wraps=read_rom) as reader:
                    found = list(candidates(rom, layout, wanted))
                    reader.assert_called_once()
                self.assertCountEqual(found, [(key, _CHANNELS) for key in wanted])
                last = list(rows(layout))[-1][0]
                self.assertEqual(list(candidates(rom, layout, {last})), [(last, _CHANNELS)])

    def test_skips_empty_unrequested_and_raw_only_with_no_rom_read(self):
        with patch("smw_game_music.read_rom") as reader:
            layout = {1: ("first",), 2: ("second", "relative", "score")}
            for wanted in (set(), {"first"}, {"score"}, {"relative"}):
                self.assertEqual(list(candidates(b"", layout, wanted)), [])
            reader.assert_not_called()

    def test_two_key_row_can_collect_verified_extensions_without_changing_the_row(self):
        # Parse real control bytes, then stand in for the unrelated score data.
        def checked(*args, **kwargs):
            list(_voices(*args, **kwargs))
            return _CHANNELS

        self.voices.side_effect = checked
        data = struct.pack("<8H", 0x2010, *([0] * 7)) + bytes.fromhex("fa 7f 04 fa fe 80 01")
        first = hashlib.sha256(data).hexdigest()
        layout = {1: (first, "relative")}

        def verify(rom):
            self.assertEqual(score_keys(data, 0x2000, [0]), ())
            return "", layout

        with collect_scores(lambda *_: self.fail("ordinary read emitted a new score")):
            verify(b"")
        with patch("smw_game_music.read_rom", side_effect=verify):
            expected = [(first, _CHANNELS)]
            self.assertEqual(list(candidates(b"", layout, {first}, allow_arpeggios=False)), expected)
            self.assertEqual(list(candidates(b"", {1: (first, "stale")}, {first})), [])
        with collect_scores(lambda *_: self.fail("wrong driver"), extended=True) as extra:
            self.assertEqual(score_keys(data, 0x2000, [0], data_start=16), ())
            self.assertFalse(extra)

    def test_extended_commands_obey_stream_boundaries_and_arpeggio_policy(self):
        header = struct.pack("<8H", 0x2010, *([0] * 7))

        def read(payload, **kwargs):
            return tuple(_voices(header + bytes.fromhex(payload), 0x2000, [0], extended=True, **kwargs))

        for setup in ("fa 7f 01", "fa 7f 02", "fa 7f 04", "fa 7f 05", "fa fe 03", "fa fe 80 01"):
            self.assertEqual(read(setup, allow_arpeggios=False), (b"",) * 8)
        for arp in ("fb 00 01", "fb 02 01 02 03", "fb 80 01 02", "fb 81 01 02"):
            self.assertEqual(read(arp), (b"",) * 8)
            with self.assertRaises(ValueError):
                read("fa 7f 04 " + arp, allow_arpeggios=False)
        for bad in ("fa 7f", "fa 7f ff", "fa fe", "fa fe 80", "fa fe 80 80 01", "fa 06 80",
                    "fa 10 01", "fb", "fb 03 01 02 03", "fb 80 01", "fb 82 01 02"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                read(bad)
        split = struct.pack("<8H", 0x2010, 0x2012, *([0] * 6))
        with self.assertRaises(ValueError):
            list(_voices(split + bytes.fromhex("fa 7f 04"), 0x2000, [0], extended=True))

    def test_requires_verified_row_and_full_score_and_restores_context_before_yield(self):
        full, = _score()
        layout = {1: ("first", "second", "adjusted", full, "weaker"),
                  2: ("no-score", "second", "adjusted")}

        def verify(rom):
            _score()
            return "", layout

        with patch("smw_game_music.read_rom", side_effect=verify):
            seen = []
            with collect_scores(lambda *_: seen.append(True)):
                items = candidates(b"", layout, {"first", "no-score"})
                self.assertEqual(next(items), ("first", _CHANNELS))
                _score()
                self.assertEqual(seen, [True])
                self.assertEqual(list(items), [])
            stale = {1: ("stale", "second", "adjusted", full, "weaker")}
            self.assertEqual(list(candidates(b"", stale, {"stale"})), [])

    def test_conflicting_full_scores_for_the_same_exact_key_are_skipped(self):
        first, = _score()
        self.voices.return_value = _CHANNELS[::-1]
        second, = _score()
        layout = {1: ("exact", "second", first), 2: ("exact", "other", second)}

        def verify(rom):
            for channels in (_CHANNELS, _CHANNELS[::-1]):
                self.voices.return_value = channels
                _score()
            return "", layout

        with patch("smw_game_music.read_rom", side_effect=verify):
            self.assertEqual(list(candidates(b"", layout, {"exact"})), [])

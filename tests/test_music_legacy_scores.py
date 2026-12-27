"""Synthetic control records exercise driver selection and secondary fingerprints."""
import hashlib
import struct
import unittest
from unittest.mock import patch

import smw_music_am4 as am4
import smw_music_score as scoring
from smw_game_music import read_rom
from smw_music_candidates import candidates, rows
from tests import test_music_am4, test_music_amm


def control_stream(hex_bytes):
    commands = bytes.fromhex(hex_bytes)
    return commands + struct.pack("<8H", 0x2000, *([0] * 7)), len(commands)


def parse(hex_bytes, dialect):
    data, end = control_stream(hex_bytes)
    return tuple(scoring._voices(data, 0x2000, [end], data_start=0, data_end=end, dialect=dialect))


class LegacyScoreTests(unittest.TestCase):
    def test_hfd_consumes_only_verified_operand_lengths(self):
        for controls in ("e6 00", "e5 80 01 e6 00", "ed 80 00 ff 00", "ed 81 01 00"):
            self.assertEqual(parse(controls, "HFD"), (b"",) * 8)
        for bad in ("ed 80 00", "ed 82 ff ff 00", "ed 83 01 02 00", "e5 80", "ff 00"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad, "HFD")
        with self.assertRaises(ValueError):
            parse("ed 80 00 ff 00", "Romi")

    def test_zero_count_romi_call_ends_phrase_without_reading_return_site(self):
        # Offset six is a terminated duration control, no audible notes.
        tail = "e9 06 20 00 ff 00 08 01 00"
        self.assertEqual(parse(tail, "Romi"), (b"",) * 8)
        for dialect in (None, "HFD"):
            with self.assertRaises(ValueError):
                parse(tail, dialect)
        for bad in ("e9 06 20 01 ff 00 08 01 00",  # returns to an unsupported opcode
                    "e9 06 20 00 00 01 08 01 00",  # not a block boundary
                    "e9 06 20 00 00 00 08 01",     # no terminator
                    "e9 06 20 00 00 00 e9 06 20 02 00",
                    "e9 00 20 00 00", "e9 20 20 00 00"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad, "Romi")

    def test_only_opt_in_recovers_failed_legacy_rows_under_member_id(self):
        # Material used to exercise threshold routing is opaque test data.
        channels = (b"hello world " * 5, b"test-case!! " * 5)
        data, end = control_stream("e6 01 00")
        real = scoring._voices

        def checked(*args, **kwargs):
            list(real(*args, **kwargs))
            return channels

        with patch.object(scoring, "_voices", side_effect=checked), scoring.legacy_score_key("HFD", "member"):
            def run():
                return scoring.score_keys(data, 0x2000, [end], data_start=0, data_end=end)
            self.assertEqual(run(), ())
            seen = []
            with scoring.collect_scores(lambda key, _: seen.append(key)):
                self.assertEqual(run(), ())
            self.assertEqual(seen, [])
            with scoring.collect_scores(lambda key, _: seen.append(key), extended=True) as extra:
                self.assertEqual(run(), ())
                self.assertEqual(extra, {"member": scoring.full_digest(channels)})
            self.assertEqual(seen, [scoring.full_digest(channels)])

    def test_short_hook_uses_verified_member_not_group_digest(self):
        short_data = (b"tiny",)
        for image in (test_music_am4.image(False), test_music_am4.image(True), test_music_amm.amm_rom()):
            rom = bytes(image)
            with patch.object(scoring, "_voices", return_value=short_data):
                _, layout = read_rom(rom)
                keys = [row[0] for row in rows(layout)]
                seen = []
                self.assertFalse(list(candidates(rom, layout, {keys[-1]},
                                                 short=lambda k, v: seen.append((k, v)))))
                self.assertEqual(seen, [(keys[-1], short_data)])
                stale = {1: (keys[-1], "stale")}
                self.assertFalse(list(candidates(rom, stale, {keys[-1]},
                                                 short=lambda *_: self.fail("stale row"))))

    def test_hfd_requires_active_intact_patch_and_complete_preceding_transfer(self):
        # Mock the two trusted code digests with inert fixture blocks.
        rom = bytearray(0x10000)
        rom[0x52:0x59] = bytes.fromhex("20 e8 80 5c 00 80 01")
        rom[0xe8:0xf7] = bytes.fromhex("a9 00 8d 00 00 a9 90 8d 01 00 a9 00 8d 02 00")
        struct.pack_into("<HH", rom, 0x1000, 3646, 0x500)
        hook = 0x8000
        test_music_am4.tag(rom, hook, 35 + 5 + 759)
        rom[hook:hook+35] = bytes.fromhex(
            "9c 00 01 9c 09 01 c2 10 a2 00 00 ca d0 fd e2 10 a9 23 85 00 a9 80 85 01 "
            "a9 01 85 02 f4 5a 80 5c 1d 81 80")
        struct.pack_into("<HH", rom, hook+35, 1, 0x7000)
        with patch.object(am4, "_HFD_CORE", hashlib.sha256(bytes(3646)).hexdigest()), \
                patch.object(am4, "_HFD_PATCH", hashlib.sha256(bytes(759)).hexdigest()):
            self.assertEqual(am4._dialect(rom, hfd=True), "HFD")
            for bad in (0x52, 0x56, 0x1005, hook - 1, hook + 17, hook + 35, hook + 45):
                altered = bytearray(rom)
                altered[bad] ^= 1
                self.assertEqual(am4._dialect(altered, hfd=True), "AM4")
            struct.pack_into("<HH", rom, hook+35, 1, 0x500)
            self.assertEqual(am4._dialect(rom, hfd=True), "AM4")

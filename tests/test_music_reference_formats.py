"""Synthetic driver layouts and catalog upgrades, without external data."""
import gzip
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from release_tools import build_game_music_catalog as builder
from tests.test_game_music_score import tune


TABLE = 0x1800
SONG = 0x2200
END = 0x3000


def add_bank(dump, table, local, count=12, command=b""):
    addresses = [table + count*2 + 48*i for i in range(count-1)] + [local]
    struct.pack_into(f"<{count}H", dump, 256 + table, *addresses)
    for base in addresses[:-1]:
        struct.pack_into("<3H", dump, 256 + base, base + 4, 0, base + 20)
    # Reserve room for setup bytes between the header and the first table.
    first = local + 30
    second = first + len(command) + len(tune(0)) + 1
    struct.pack_into("<3H", dump, 256 + local, local+14, 255, local)
    struct.pack_into("<2H", dump, 256 + local+14, first, second)
    data = command + tune(0) + b"\0" + tune(1)
    dump[256+first:256+first+len(data)] = data
    return addresses


def synthetic(count=12, command=b""):
    dump = bytearray(0x10180)
    header = b"SNES-SPC700 Sound File Data"
    dump[:len(header)] = header
    dump[65792+0x5d] = END >> 8
    add_bank(dump, TABLE, SONG, count, command)
    return dump


class MusicReferenceFormats(unittest.TestCase):
    def test_old_layout_recovers_same_ordinary_keys(self):
        original = builder.spc_keys(synthetic(10))
        self.assertEqual(len(original), 3)
        for count in (10, 11, 12):
            keys, digest, voices, extended = builder.spc_reference(synthetic(count))
            self.assertEqual(keys, original)
            self.assertIn(digest, keys)
            self.assertEqual(len(voices), 8)
            self.assertFalse(extended)

    def test_local_and_global_members_must_be_self_contained(self):
        first = TABLE + 24
        for address, invalid in ((TABLE + 14, first), (TABLE + 22, END),
                                 (first, first+2), (first+4, first+48),
                                 (SONG+4, SONG+1), (SONG+14, SONG+12),
                                 (SONG+16, END)):
            with self.subTest(address=address):
                dump = synthetic()
                struct.pack_into("<H", dump, 256 + address, invalid)
                self.assertFalse(builder.spc_keys(dump))
        self.assertFalse(builder.spc_keys(synthetic(13)))
        self.assertFalse(builder.spc_keys(synthetic()[:0x10000]))

    def test_competing_old_tables_rejected_and_ordinary_layout_has_priority(self):
        dump = synthetic()
        add_bank(dump, 0x2300, 0x2900)
        self.assertFalse(builder.spc_keys(dump))
        for count in (10, 11):
            standard = synthetic()
            add_bank(standard, 0x2300, 0x2900, count)
            expected = builder.song_keys(bytes(standard[256+0x2900:256+END]), 0x2900)
            self.assertEqual(builder.spc_keys(standard), expected)

    def test_arpeggio_digest_is_comparison_only(self):
        data = synthetic(command=b"\xfb\x01\x02\x03")
        keys, digest, voices, secondary = builder.spc_reference(data)
        self.assertTrue(secondary)
        self.assertTrue(voices)
        self.assertTrue(digest)
        self.assertNotIn(digest, keys)
        self.assertEqual(keys, builder.spc_keys(data))
        self.assertEqual(builder.spc_reference(data, allow_arpeggios=False), (keys, "", (), False))
        damaged = synthetic(command=b"\xfb\x7f")
        self.assertEqual(builder.spc_reference(damaged)[1:], ("", (), False))

    def test_extended_reference_is_bound_to_exact_bytes(self):
        parsed = builder.spc_keys
        def replace_first(data):
            return ("1"*64,) + parsed(data)[1:]
        with patch.object(builder, "spc_keys", side_effect=replace_first):
            read = builder.spc_reference(synthetic(command=b"\xfb\x01\x02\x03"))
            self.assertEqual(read[1:], ("", (), False))

    def test_future_archive_only_appends_dedicated_variant_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            output = cache / "catalog.gz"
            (cache / "archives").mkdir()
            data = synthetic(command=b"\xfb\x01\x02\x03")
            original, digest, voices, extra = builder.spc_reference(data)
            self.assertTrue(extra)
            with zipfile.ZipFile(cache / "archives/23-12.zip", "w") as z:
                z.writestr("test.spc", data)
            tags = ("a"*64, "b"*64)
            with patch("smw_music_variants.reference_keys", return_value=tags) as variants:
                builder.build(cache, output, rows={"23": {"name": "Test", "time": 12}})
            variants.assert_called_once_with(voices)
            doc = json.loads(gzip.decompress(output.read_bytes()))
            keys = doc["tracks"][0][0]
            self.assertEqual(tuple(keys), original + tags)
            self.assertNotIn(digest, keys)
            self.assertIn("23", builder.reusable_tracks(doc, {"23": {"time": 12}}))

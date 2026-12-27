"""Read-only Carol fixed-bank tests with synthetic headers and empty streams."""
import struct
import unittest
from unittest.mock import Mock

from smw_music_carol import CarolSongs, read_carol


def put(rom, offset, pattern):
    data = bytes.fromhex(pattern)
    rom[offset:offset+len(data)] = data


def member(rom, block, base, header, start, intro=False):
    # Only offsets and channel tables are needed by the fake fingerprinter.
    first = start + 80
    second = first + 16 if intro else first
    struct.pack_into("<4H", rom, block+header-base, first, second, 0xff, header+2)
    struct.pack_into("<H", rom, block+first-base, start)
    if intro:
        struct.pack_into("<H", rom, block+second-base, start + 20)


def room_record(rom, objects):
    put(rom, 0x28605, "85 0a c8 b7 65 85 0b c8 b7 65 85 59")
    put(rom, 0x6a4c4, "30 f1 0d")
    put(rom, 0x6f130, "a5 57 f0 04 3a 8d da 0d a5 59 f0 04 3a 8d da 0d 60")
    put(rom, 0x2e000 + 3*0x105, "08 80 10")
    data = bytes(5) + bytes.fromhex(objects) + b"\xff"
    size = len(data) - 1
    struct.pack_into("<4sHH", rom, 0x80000, b"STAR", size, size ^ 65535)
    rom[0x80008:0x80008+len(data)] = data


def fixture():
    rom = bytearray(0x100000)
    rom[0x7fd5] = 0x20
    put(rom, 0x10e, "a9 08 8d 00 00 a9 80 8d 01 00 a9 1e 8d 02 00")
    put(rom, 0x148, "a9 d6 8d 00 00 a9 ae 8d 01 00 a9 0e 8d 02 00")
    put(rom, 0x1702, "20 34 81")
    put(rom, 0x20b3, "20 0e 81")
    put(rom, 0x20e38, "e230aeb30dbd111faabd8a8d8dfb1dab6b")
    put(rom, 0x25bf3, "b9111faabfc8db048dfb1d9c9e1b60")
    put(rom, 0x173b, "29 bf 8d da 0d 22 00 80 06")
    put(rom, 0x30000, "9c ae 0d 9c af 0d ad da 0d c9 20 b0 01 6b 18 29 0c 0a 0a 0a "
        "09 80 85 01 38 ad da 0d 29 70 e9 20 4a 4a 4a 4a 69 14 85 02 a9 08 85 00")
    put(rom, 0x300a0, "58 ad fb 1d 29 03 1a 09 20 8d fb 1d 9c da 0d 6b")
    put(rom, 0x72ed6, "0d 42 60 13")
    struct.pack_into("<4H", rom, 0x72f1a, *range(0x6800, 0x6820, 8))
    put(rom, 0xa4000, "53544152 0018ffe7 f0170068")
    member(rom, 0xa400c, 0x6800, 0x6810, 0x6840)
    put(rom, 0xf0000, "53544152 0442fbbd fd416013")
    struct.pack_into("<8H", rom, 0xf002c, *range(0x298d, 0x29cd, 8))
    member(rom, 0xf000c, 0x1360, 0x2995, 0x29cd, intro=True)
    room_record(rom, "40 60 2b")
    return rom


class CarolTests(unittest.TestCase):
    def test_active_banks_and_canonical_channel_offsets(self):
        rom = fixture()
        original = bytes(rom)
        callback = Mock(side_effect=[("level",), ("map",)])
        bank = read_carol(rom, callback)
        self.assertEqual(bank, {0x2a: ("level",)})
        self.assertEqual(bank.map_songs, {0x12: ("map",)})
        self.assertFalse(bank.stock_map)
        self.assertFalse(bank.stock_level)
        self.assertEqual(bank.resolve_level(0, 0, 0x105), 0x2a)
        self.assertEqual(bank.resolve_level(0, 0, 0x106), 0)
        data, origin = callback.call_args_list[0].args
        self.assertEqual(origin, 0x6840 - 22)
        self.assertEqual(struct.unpack_from("<4H", data), (origin+6, 255, origin, 0x6840))
        data, origin = callback.call_args_list[1].args
        self.assertEqual(origin, 0x29cd - 40)
        self.assertEqual(struct.unpack_from("<4H", data), (origin+8, origin+24, 255, origin+2))
        self.assertEqual(bytes(rom), original)

    def test_folded_player_number_requires_a_matching_full_slot(self):
        rom = fixture()
        rom[0x300ac] = 0x8d
        bank = read_carol(rom, lambda *_: ("test",))
        self.assertEqual(bank.resolve_level(0x23, 0x23, 0x105), 0x2a)
        self.assertEqual(bank.resolve_level(0x23, 0x23, 0x106), 0)
        self.assertEqual(bank.resolve_level(0x22, 0x22, 0x105), 0)
        for register in ("F50660", "F506A5"):
            bank = CarolSongs(register, False)
            bank[0x2a] = ("test",)
            self.assertEqual(bank.resolve_level(0x2a, 0x23, 0), 0x2a)
            self.assertEqual(bank.resolve_level(0x2a, 0x21, 0), 0)
            self.assertEqual(bank.resolve_level(0x26, 0x23, 0), 0)
            self.assertEqual(bank.resolve_level(0x2a, 6, 0), 0)
            bank.stock_level = True
            self.assertEqual(bank.resolve_level(0x2a, 6, 0), 6)

    def test_damaged_or_inactive_uploads_and_overlapping_members(self):
        for pos in (0x1740, 0x30025, 0x1702, 0x148, 0x72f1a, 0xa4004,
                    0xa400a, 0xa4020, 0xf0004, 0x20e38):
            with self.subTest(offset=hex(pos)):
                rom = fixture()
                rom[pos] ^= 1
                self.assertIsNone(read_carol(rom, lambda *_: ("test",)))
        rom = fixture()
        member(rom, 0xa400c, 0x6800, 0x6818, 0x6848)
        self.assertIsNone(read_carol(rom, lambda *_: ("test",)))
        # A bad channel pointer cannot read through the end of the upload.
        rom = fixture()
        put(rom, 0xa400c+0x90, "ff ff")
        self.assertIsNone(read_carol(rom, lambda *_: ("test",)))
        self.assertIsNone(read_carol(rom[:0xf4200], lambda *_: ("test",)))

    def test_ambiguous_or_incomplete_room_object_never_selects_a_song(self):
        for obj in ("40 60 2b 40 60 2b", "40 60 2b 01", "40 60 2b ff 00 00",
                    "40 70 00 40 60 2b", "40 60 41", "41 60 2b"):
            with self.subTest(objects=obj):
                rom = fixture()
                room_record(rom, obj)
                self.assertEqual(read_carol(rom, lambda *_: ("test",)).room_slots, {})
        for pos in (0x6f130, 0x28605, 0x6a4c4, 0x80004):
            rom = fixture()
            rom[pos] ^= 1
            self.assertEqual(read_carol(rom, lambda *_: ("test",)).room_slots, {})

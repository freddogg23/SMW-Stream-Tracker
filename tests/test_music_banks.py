"""Synthetic control, directory and transfer records for the fixed-bank reader."""
import hashlib
import struct
import unittest
from unittest.mock import Mock, patch

import smw_music_banks as banks


def _block(address, data):
    return struct.pack("<HH", len(data), address) + data


_END = _block(0x500, b"")
_PROGRAM = b"synthetic sound driver"
_CONTROL_HASH = "c6dd5679267f52f39b840d95c4f60fc3415cb381207839f8b1218202fea28ebc"


def _put(rom, offset, data):
    rom[offset:offset+len(data)] = data


def _inline(marker=1):
    # Slots 1 and 3 intentionally alias one phrase list. Slot 2 is empty.
    record = struct.pack("<3H", 0xC006, 0, 0xC006)
    record += struct.pack("<3H", 0xC00C, 0xFF, 0xC006)
    record += struct.pack("<8H", 0xC01C, 0, 0, 0, 0, 0, 0, 0)
    return _block(0xC000, record + bytes([marker])) + _END


def _rom(extended=False):
    high = 0x400000 if extended else 0
    rom = bytearray(0x800000 if extended else 0x80000)
    rom[0x7FD5] = rom[high+0x7FD5] = 0x20
    rom[0x7FD7] = 13 if extended else 9
    _put(rom, high+0x1702, bytes.fromhex("203481"))
    _put(rom, high+0x20B3, bytes.fromhex("200e81"))
    _put(rom, high+0x20E38, bytes.fromhex("e230aeb30dbd111faabd8a8d8dfb1dab6b"))
    _put(rom, high+0x25BF3, bytes.fromhex("b9111faabfc8db048dfb1d9c9e1b60"))
    _put(rom, high+0x1728, bytes.fromhex("adda0dc940b00cac9b0dc0c1d002a9 16 8dfb1d29bf8dda0d9cae0d9c"))
    _put(rom, high+0x16C3, bytes.fromhex("205981 a901 8dfb1d"))
    for pos in (0x20D8A, 0x25BC8):
        _put(rom, high+pos, bytes((1, 3, 3, 1, 1, 1, 3)))
    # Only the three immediate operand bytes change in each upload routine.
    for offset, bank in ((0xE9, 6), (0xFE, 7), (0x10F, 8), (0x149, 9), (0x15A, 10)):
        rom[high+offset:high+offset+11:5] = bytes((0, 0x80, bank))
    _put(rom, high+0x30000, _block(0x500, _PROGRAM))
    for i in (8, 9, 10):
        _put(rom, high+i*0x8000, _inline(i))
    return rom


def _read(rom):
    # Accept just our inert, all-zero control fixture with pointers masked.
    # Directory and transfer fingerprints use the real hashing implementation.
    def digest(data):
        if data == bytes(0x16A-0xE8):
            return Mock(hexdigest=lambda: _CONTROL_HASH)
        return hashlib.sha256(data)

    reference = {hashlib.sha256(_PROGRAM).hexdigest(): 0xC000}
    with patch.dict(banks._PROGRAMS, reference), patch.object(banks, "hashlib", sha256=digest):
        return banks.read_fixed(bytes(rom))


class FixedBankTests(unittest.TestCase):
    def test_sparse_one_based_selectors_and_aliases(self):
        bank = _read(_rom())
        self.assertIsNone(bank.room_overrides)
        self.assertEqual(bank.room_keys(0x1ff, 1), bank[1])
        self.assertEqual(set(bank), {1, 3})
        self.assertEqual(bank[1], bank[3])
        self.assertRegex(bank[1][0], r"^[0-9a-f]{64}$")
        self.assertEqual(bank.resolve_level(2, 3, 7), 3)
        for track in (0, 2, 4, 255):
            self.assertEqual(bank.resolve_level(1, track, 7), 0)

    def test_switching_rooms_keep_real_slot_and_distinct_fingerprints(self):
        rom = _rom() + bytearray(0x80000)
        _put(rom, 0x25EE, bytes.fromhex("5c d1 b8 94"))
        _put(rom, 0xA38D4, bytes.fromhex("ad 0b 01 0a aa bd f9 bc"))
        _put(rom, 11 * 0x8000, _inline(11))
        _put(rom, 12 * 0x8000, _inline(12))
        for i, (room, source, slot) in enumerate(((0x103, 11, 1), (0x105, 12, 1),
                                                   (0x026, 11, 2), (0x02B, 13, 1))):
            start = 0xA4200 + 32 * i
            struct.pack_into("<H", rom, 0xA3CF9 + 2 * room, start & 0xFFFF | 0x8000)
            rom[start+7], rom[start+22] = source, slot
        with patch.object(banks, "_LUIGI_QUEST", hashlib.sha256(rom).hexdigest()):
            bank = _read(rom)
            self.assertEqual(set(bank.room_overrides), {0x103, 0x105})
            self.assertEqual(bank.resolve_level(3, 3, 0x103), 1)
            self.assertEqual(bank.resolve_level(0, 0, 0x105), 1)
            self.assertEqual(len({bank[1], bank.room_keys(0x103, 1), bank.room_keys(0x105, 1)}), 3)
            self.assertEqual(bank.room_keys(0x103, 3), ())
            for room in (0x026, 0x02B, 0x0BA, 0x100, 0x101, 0x180):
                self.assertEqual(bank.resolve_level(1, 1, room), 0)
                self.assertEqual(bank.room_keys(room, 1), ())
            for pos in (0x25EE, 0xA38D4, 0xA4207, 0x7FC0):
                altered = rom.copy()
                altered[pos] ^= 1
                unverified = _read(altered)
                self.assertEqual(unverified.room_overrides, {})
                self.assertEqual(unverified.resolve_level(1, 1, 0x103), 0)
                self.assertEqual(unverified.room_keys(0x103, 1), ())
                self.assertEqual(unverified.map_songs, bank.map_songs)
                self.assertEqual(unverified.title_songs, bank.title_songs)

    def test_same_slot_in_level_map_and_dedicated_title_banks(self):
        bank = _read(_rom())
        self.assertEqual(bank.title_slot, 1)
        self.assertEqual(bank.submaps[1], 3)
        self.assertEqual(len({bank[1], bank.map_songs[1], bank.title_songs[1]}), 3)
        rom = _rom()
        rom[0x16C4] = 0x48
        other = _read(rom)
        self.assertEqual(other.title_songs[1], bank[1])
        self.assertEqual(other.map_songs[1], bank.map_songs[1])
        rom[0x16C4] = 0x0E
        from_map = _read(rom)
        self.assertEqual(from_map.title_slot, 1)
        self.assertEqual(from_map.title_songs[1], bank.map_songs[1])

    def test_unknown_title_or_conflicting_submap_does_not_invent_a_match(self):
        for offset, value in ((0x16C4, 0xFF), (0x16C7, 2), (0x16C9, 0)):
            with self.subTest(offset=offset):
                rom = _rom()
                rom[offset] = value
                rom[0x25BC8] = 3
                bank = _read(rom)
                self.assertEqual(bank.submaps, b"")
                self.assertEqual(bank.title_slot, 0)
                self.assertIn(1, bank)

    def test_inactive_or_corrupt_loaders_are_ignored(self):
        self.assertIsNone(_read(b""))
        for offset in (0x7FD5, 0xE8, 0x1702, 0x20B3, 0x20E38, 0x25BF3, 0x1728, 0x173B,
                       0x30002, 0x30004):
            with self.subTest(offset=offset):
                rom = _rom()
                rom[offset] ^= 1
                self.assertIsNone(_read(rom))
        for bank in (0x10, 0x7E, 0x7F):
            rom = _rom()
            rom[0x149+10] = bank
            self.assertIsNone(_read(rom))

    def test_map_upload_failure_preserves_level_and_dedicated_title(self):
        rom = _rom()
        rom[0x10F+5] = 0  # Not a valid LoROM address.
        bank = _read(rom)
        self.assertFalse(bank.map_songs)
        self.assertIn(1, bank)
        self.assertIn(1, bank.title_songs)

    def test_extended_lorom_uses_the_upper_active_bank(self):
        rom = _rom(extended=True)
        _put(rom, 0x48000, _inline(99))
        self.assertEqual(_read(rom)[1], _read(_rom())[1])
        rom[0x7FD7] = 12
        self.assertIsNone(_read(rom))

    def test_split_directory_phrase_and_voice_transfers(self):
        stream = (_block(0xBFC0, struct.pack("<HH", 0xC000, 0xFFFF))
                  + _block(0xC000, struct.pack("<HH", 0xC100, 0))
                  + _block(0xC100, struct.pack("<8H", 0, 0xC200, 0, 0, 0, 0, 0, 0))
                  + _block(0xC200, b"\0") + _END)
        self.assertEqual(set(banks._songs(stream, 0, 0xBFC0)), {1})
        self.assertFalse(banks._songs(stream, 0, 0xC000))

    def test_low_transfer_is_usable_and_part_of_the_bank_fingerprint(self):
        def read(marker):
            stream = (_block(0xC000, struct.pack("<2H", 0x260F, 0xC004)
                             + struct.pack("<2H", 0x2700, 0))
                      + _block(0x260F, struct.pack("<2H", 0x2700, 0))
                      + _block(0x2700, struct.pack("<8H", 0x2800, 0, 0, 0, 0, 0, 0, 0))
                      + _block(0x2800, bytes([marker])) + _END)
            return banks._songs(stream, 0, 0xC000)
        first = read(1)
        self.assertEqual(set(first), {1, 2})
        self.assertNotEqual(first[1], first[2])
        self.assertNotEqual(first[2], read(2)[2])

    def test_low_pointer_must_be_in_a_verified_upload_and_outside_headers(self):
        def read(first=0x260F, table=0x2700, channel=0x2800, padding=b""):
            stream = (_block(0xBFC0, struct.pack("<2H", first, 0) + padding)
                      + _block(0x260F, struct.pack("<2H", table, 0))
                      + _block(0x2700, struct.pack("<8H", channel, 0, 0, 0, 0, 0, 0, 0))
                      + _block(0x2800, b"\0") + _END)
            return banks._songs(stream, 0, 0xBFC0)
        self.assertEqual(set(read()), {1})
        for first in (0x260E, 0x2612, 0xBFC0):
            self.assertFalse(read(first=first))
        for table in (0x26FF, 0x2701, 0xBFC0):
            self.assertFalse(read(table=table))
        for channel in (0x260F, 0x2612, 0x270F, 0x27FF, 0x2801, 0xBFC0, 0xBFC3):
            self.assertFalse(read(channel=channel))
        self.assertFalse(read(padding=b"x"))
        self.assertFalse(read(padding=bytes(126)))

    def test_table_before_first_phrase_is_not_mistaken_for_additional_slots(self):
        data = bytearray(0x4000)
        struct.pack_into("<H", data, 38, 0xFB80)
        struct.pack_into("<H", data, 74, 0xC161)
        struct.pack_into("<HH", data, 0x3B80, 0xC04A, 0)
        def read():
            stream = _block(0xC000, data) + _block(0x260F, bytes(5873)) + _END
            return banks._songs(stream, 0, 0xC000)
        self.assertEqual(set(read()), {20})
        data[74] ^= 1
        self.assertFalse(read())
        data[74] ^= 1
        struct.pack_into("<H", data, 0x3B80, 0xC048)
        self.assertFalse(read())

    def test_partial_table_overlaps_rejected_but_exact_repeats_allowed(self):
        def read(second):
            stream = (_block(0xBFC0, struct.pack("<H", 0x2600))
                      + _block(0x2600, struct.pack("<3H", 0x2700, second, 0))
                      + _block(0x2700, struct.pack("<9H", *([0x2800] * 9)))
                      + _block(0x2800, b"\0") + _END)
            return banks._songs(stream, 0, 0xBFC0)
        self.assertEqual(set(read(0x2700)), {1})
        self.assertFalse(read(0x2702))

    def test_reject_truncated_overlapping_and_out_of_bounds_transfers(self):
        for stream in (_inline()[:-1], _inline()[:-4]+_block(0, b""),
                       _block(0x600, b"bad")+_END, _block(0xFFFF, b"xx")+_END,
                       _block(0x800, b"xy")+_block(0x801, b"z")+_END,
                       _inline()[:-4]+struct.pack("<HH", 2000, 0xD000)):
            self.assertFalse(banks._transfers(stream, 0))
        self.assertFalse(banks._transfers(_inline(), -1))
        self.assertFalse(banks._transfers(bytes(0x7FF0)+_inline(), 0x7FF0))

    def test_bad_phrase_tables_channels_and_loop_targets(self):
        for offset, value in ((6, 0), (6, 0xC01C), (10, 0xC007), (10, 0xC008),
                              (10, 0xC004), (12, 0), (12, 0xC000), (12, 0xC01D),
                              (14, 0xFFFF)):
            with self.subTest(offset=offset, value=value):
                stream = bytearray(_inline())
                struct.pack_into("<H", stream, 4+offset, value)
                self.assertFalse(banks._songs(stream, 0, 0xC000))

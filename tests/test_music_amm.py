"""Synthetic AddmusicM control data. No ROM or music assets are needed."""
import struct
import unittest
from unittest.mock import Mock, patch

from smw_music_amm import read_amm


def amm_rom(register=0x7EC100, intro=False):
    rom = bytearray(0x100000)
    rom[0x7FD5] = 0x30
    rom[0x78000:0x78008] = b"STAR\x00\x70\xff\x8f"
    rom[0x179:0x180] = bytes.fromhex("adfb1d 5c74c08f")
    rom[0x7C074:0x7C076] = b"\xd0\x5a"
    rom[0x7C2E9:0x7C2F7] = bytes.fromhex("a9008504 a9e08505 a90f8506 c230")
    rom[0x7C2FB:0x7C305] = bytes.fromhex("29ff00 8508 0a 18 6508 a8")
    for pos, opcode in ((0x7C063, 0x8F), (0x7C0D0, 0xCF), (0x7C0EE, 0x8F), (0x7C2F7, 0xAF)):
        rom[pos] = opcode
        rom[pos+1:pos+4] = register.to_bytes(3, "little")
    slot = 0x2C
    rom[0x7E000+3*slot:0x7E003+3*slot] = bytes.fromhex("10 80 08")
    n = 0xA0
    first = 0x5480 if intro else 0x5490
    struct.pack_into("<4s8H", rom, 0x80000, b"STAR", n+19, 0xFFFF-(n+19),
                     n, 0x5400, first, 0x5490, 0xFF, 0x5402)
    struct.pack_into("<H", rom, 0x8000C+first-0x5400, 0x5460)
    if intro:
        struct.pack_into("<H", rom, 0x8009C, 0x5470)
    struct.pack_into("<HH", rom, 0x8000C+n, 8, 0x17C9)
    return rom


class AddmusicMTests(unittest.TestCase):
    @patch("smw_music_amm.score_keys", return_value=("score",))
    def test_live_register_and_tail_table_boundaries(self, scores):
        for register, sni in ((0x7EC100, "F5C100"), (0x7E0F5E, "F50F5E"), (0x7FA000, "F6A000")):
            for intro in (False, True):
                with self.subTest(register=register, intro=intro):
                    rom = bytes(amm_rom(register, intro))
                    keys = Mock(return_value=("exact", "invalid-relocation"))
                    slots = read_amm(rom, keys)
                    self.assertEqual(slots.slot_address, sni)
                    self.assertEqual(slots, {0x2C: ("exact", "exact", "score")})
                    data = rom[0x8000C:0x800AC]
                    keys.assert_called_once_with(data, 0x5400)
                    tables = [0x80, 0x90] if intro else [0x90]
                    scores.assert_called_with(data, 0x5400, tables,
                                              data_start=0x60, data_end=tables[0])

    def test_unrecognized_or_inactive_driver_never_requests_a_slot(self):
        keys = Mock()
        for addr in (0x7DFFFF, 0x800000):
            self.assertIsNone(read_amm(amm_rom(addr), keys))
        for pos in (0x7FD5, 0x78006, 0x179, 0x17F, 0x7C075, 0x7C064, 0x7C0D1,
                    0x7C0EF, 0x7C2EE, 0x7C2F8, 0x7C300):
            with self.subTest(pos=hex(pos)):
                rom = amm_rom()
                rom[pos] ^= 1
                self.assertIsNone(read_amm(rom, keys))
        keys.assert_not_called()

    def test_invalid_transfer_or_channel_table_does_not_get_fingerprinted(self):
        keys = Mock()
        self.assertIsNone(read_amm(b"", keys))
        self.assertIsNone(read_amm(amm_rom()[:0x800BB], keys))
        for pos in (0x80000, 0x80004, 0x80006, 0x80008, 0x8000A, 0x8000C, 0x8000E,
                    0x80010, 0x80012, 0x8009C, 0x800AC, 0x800AE, 0x800B8):
            with self.subTest(pos=hex(pos)):
                rom = amm_rom()
                rom[pos] ^= 1
                self.assertIsNone(read_amm(rom, keys))
        keys.assert_not_called()

    def test_bad_neighbors_do_not_hide_a_valid_slot(self):
        rom = amm_rom()
        for slot, address in enumerate((0x108008, 0x100008, 0x7E8008, 0xFFFFFF, 0x088010)):
            rom[0x7E000+slot*3:0x7E003+slot*3] = address.to_bytes(3, "big")
        keys = Mock(return_value=("digest",))
        self.assertEqual(read_amm(rom, keys), {0x2C: ("digest", "digest")})
        keys.assert_called_once()

"""Check the AddmusicK bank mapping with synthetic ROMs only."""
import hashlib
import struct
import unittest

import smw_game_music as music


def put_song(rom, offset, note):
    song = bytes([note]) * 96
    size = len(song) + 3
    struct.pack_into("<4s4H", rom, offset - 8, b"STAR", size, size ^ 65535, len(song), 0x2800)
    rom[offset+4:offset+4+len(song)] = song
    return hashlib.sha256(song).hexdigest()


def fixture(size=0x400000):
    rom = bytearray(size)
    rom[0x7fd5] = 0x23
    rom[0x70000:0x70005] = b"@AMK\0"
    rom[0x70008:0x7000b] = bytes.fromhex("00 84 0e")
    rom[0x70060:0x70068] = bytes.fromhex("8f 00 b0 7f cf 00 b0 7f")
    # Two slots differ only by the high bank bit, and both have valid tags.
    rom[0x7041e:0x70427] = bytes.fromhex("00 90 0e 00 90 8e ff ff ff")
    low = put_song(rom, 0x71000, 12)
    high = put_song(rom, 0x271000, 16)
    return rom, low, high


class SA1MusicTests(unittest.TestCase):
    def test_bank_windows_and_lorom_mirrors(self):
        for address, offset in ((0x008000, 0), (0x3fffff, 0x1fffff),
                                (0x808000, 0x200000), (0xbfffff, 0x3fffff)):
            self.assertEqual(music._pc(address, sa1=True), offset)
        rom, low, high = fixture()
        _, slots = music.read_rom(rom)
        self.assertEqual((slots[10][0], slots[11][0]), (low, high))
        for mode in (0x20, 0x30):
            rom[0x7fd5] = mode
            _, slots = music.read_rom(rom)
            self.assertEqual((slots[10][0], slots[11][0]), (low, low))

    def test_expanded_rom_and_header_use_same_songs_and_full_rom_fingerprint(self):
        for size in (0x600000, 0x800000):
            rom, low, high = fixture(size)
            rom[-1] = 1
            fingerprint, slots = music.read_rom(bytes(512) + rom)
            self.assertEqual(fingerprint, hashlib.sha256(rom).hexdigest())
            self.assertEqual((slots[10][0], slots[11][0]), (low, high))
            rom[0x7fd5] = 0x30
            with self.assertRaises(ValueError):
                music.read_rom(rom)
        with self.assertRaises(ValueError):
            music.read_rom(fixture(0x808000)[0])

    def test_unmapped_pointers_and_wrong_music_register_are_rejected(self):
        for address in (0x007fff, 0x408000, 0x7f8000, 0x800010, 0xc08000):
            with self.subTest(address=address), self.assertRaises(ValueError):
                music._pc(address, sa1=True)
        rom, _, _ = fixture()
        rom[0x70061] = 1
        with self.assertRaises(ValueError):
            music.read_rom(rom)

    def test_high_bank_table_pointer_uses_the_same_mapping(self):
        rom, low, high = fixture()
        rom[0x7000a] = 0x8e
        rom[0x270400:0x270427] = rom[0x70400:0x70427]
        rom[0x70400:0x70403] = b"\xff\xff\xff"
        _, slots = music.read_rom(rom)
        self.assertEqual((slots[10][0], slots[11][0]), (low, high))

    def test_missing_high_bank_never_uses_low_bank_song(self):
        rom, low, _ = fixture()
        _, slots = music.read_rom(rom[:0x200000])
        self.assertEqual(set(slots), {10})
        self.assertEqual(slots[10][0], low)
        rom[0x270ff8] = 0
        self.assertEqual(set(music.read_rom(rom)[1]), {10})

    def test_invalid_data_past_the_song_area_is_ignored(self):
        rom, _, _ = fixture(0x600000)
        rom[0x70421:0x70424] = bytes.fromhex("e0 ff bf")
        put_song(rom, 0x3fffe0, 24)
        self.assertEqual(set(music.read_rom(rom)[1]), {10})

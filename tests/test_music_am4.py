"""Synthetic metadata and silent buffers only. No ROM or song assets."""
import struct
import unittest
from unittest.mock import patch

from smw_music_am4 import read_am4


HOOK = 0x80200
BANK = 0x88000
MAP = 0x98000


def pointer(pc):
    return ((pc // 0x8000 << 16) | 0x8000 | (pc & 0x7fff)).to_bytes(3, "little")


def tag(rom, start, size):
    struct.pack_into("<4sHH", rom, start - 8, b"STAR", size - 1, (size - 1) ^ 65535)


def upload(rom, start, indexes, *, overworld=False):
    count, base = (16, 0x1392) if overworld else (4, 0x13a8)
    pointers = [0] * count
    data = bytearray()
    for index in indexes:
        addr = base + len(data)
        # A silent stream and one channel table followed by a loop header.
        data.extend(bytes(80))
        data.extend(struct.pack("<8H", addr, *([0] * 7)))
        pointers[index] = addr + 96
        data.extend(struct.pack("<HHH", addr + 80, 255, pointers[index]))
    transfer = (struct.pack("<HH", len(data), base) + data
                + struct.pack(f"<HH{count}H", count * 2, base - count * 2, *pointers)
                + bytes.fromhex("00 00 00 05"))
    tag(rom, start, len(transfer))
    rom[start:start+len(transfer)] = transfer


def image(hfd):
    rom = bytearray(0x100000)
    rom[0x7fd5] = 0x20
    rom[0x1740:0x1744] = b"\x22" + pointer(HOOK)
    table = HOOK - (384 if hfd else 96)
    start = table - (5 if hfd else 1)
    tag(rom, start, HOOK - start + (372 if hfd else 357))
    if hfd:
        rom[start:table] = b"@HFD\x05"
    table_index = 7 if hfd else 1
    rom[table+3*table_index:table+3*table_index+3] = pointer(BANK)
    def put(at, value):
        rom[HOOK+at:HOOK+at+len(value)] = value
    put(0, bytes.fromhex("9c ae 0d 9c af 0d ad 00 01 c9 11 d0 7d ae da 0d"))
    shadow = bytes.fromhex("00 a2 7f") if hfd else bytes.fromhex("00 c1 7e")
    put(30, b"\xcf" + shadow)
    put(38, b"\x8f" + shadow + b"\xc9\x20")
    if hfd:
        put(51, b"\x20" + pointer(HOOK+357)[:2])
        put(357, bytes.fromhex("38 e9 20 00 85 00 0a 18 65 00 18 69 18 00 60"))
    else:
        put(51, bytes.fromhex("4a 4a 85 00 0a 65 00 aa"))
    put(59, b"\xbf" + pointer(table-24))
    put(123, bytes((0x29, 0 if hfd else 3)) + bytes.fromhex("1a 09 20 8d da 0d"))
    upload(rom, BANK, [0] if hfd else [0, 2, 3])
    rom[0x16c3:0x16cb] = bytes.fromhex("a9 0b c9 0a 22") + pointer(HOOK + 232)
    rom[0x20d8a:0x20d91] = rom[0x25bc8:0x25bcf] = bytes(range(9, 16))
    rom[0x20e38:0x20e49] = bytes.fromhex("e2 30 ae b3 0d bd 11 1f aa bd 8a 8d 8d fb 1d ab 6b")
    rom[0x25bf3:0x25c02] = bytes.fromhex("b9 11 1f aa bf c8 db 04 8d fb 1d 9c 9e 1b 60")
    put(334, bytes.fromhex("f4 4c 80 b0 04 5c 0e 81 80 a9 00 85 00 a9 00 85 01 a9 00 5c 1a 81 80"))
    rom[HOOK+344:HOOK+353:4] = pointer(MAP)
    upload(rom, MAP, [1, 5], overworld=True)
    return rom


def older_image():
    """A fixed loader with one grouped bank, a hole and two silent slots."""
    rom = bytearray(0x100000)
    rom[0x7fd5] = 0x20
    rom[0x173b:0x1746] = bytes.fromhex("29 ff 8d da 0d 22 ab 83 06 ea ea")
    rom[0x1702:0x1705] = b"\x20\x34\x81"
    rom[0x148:0x159] = bytes.fromhex("a9 d6 8d 00 00 a9 ae 8d 01 00 a9 0e 8d 02 00 80 c4")
    struct.pack_into("<HH", rom, 0x72ed6, 0x420d, 0x1360)
    struct.pack_into("<4H", rom, 0x72f1a, 0x6000, 0x6008, 0x6010, 0x6018)
    address = pointer(HOOK)
    code = (bytes.fromhex("9c ae 0d 9c af 0d ad da 0d c9 20 90 43 cf 00 c1 7e "
                          "18 f0 29 8f 00 c1 7e 29 fc da aa bf")
            + address + bytes.fromhex("85 02 e8 bf")
            + address + bytes.fromhex("85 01 e8 bf")
            + address + bytes.fromhex("85 00 fa 4b 62 06 00 f4 4c 80 5c 1d 81 80 38 ad da 0d "
                                      "29 03 1a 09 20 8d da 0d b0 02 a9 00 8d fb 1d 6b "
                                      "cf 00 c1 7e f0 f4 8f 00 c1 7e 6b"))
    rom[0x303ab:0x303ab+len(code)] = code
    tag(rom, HOOK+8, 256)
    rom[HOOK+0x80:HOOK+0x83] = pointer(BANK)[::-1]
    data = bytearray(96)
    for index in (0, 2):
        start = 0x6000 + len(data)
        struct.pack_into("<4H", data, index*8, start+80, start+80, 255, 0x6002 + index*8)
        data.extend(bytes(80))
        data.extend(struct.pack("<8H", start, *([0]*7)))
    data.extend(bytes.fromhex("00 00 00 05"))
    tag(rom, BANK, len(data) + 6)
    struct.pack_into("<HH", rom, BANK, len(data), 0x6000)
    rom[BANK+4:BANK+4+len(data)] = data
    return rom


class AM4Tests(unittest.TestCase):
    def test_older_big_endian_group_uses_full_live_slot(self):
        bank = read_am4(bytes(older_image()), None)
        self.assertEqual(set(bank), {0x80, 0x82})
        self.assertEqual(bank.slot_address, "F5C100")
        self.assertEqual(bank.resolve_level(0x82, 0x23, 1), 0x82)
        self.assertEqual(bank.resolve_level(0x82, 0x21, 1), 0)
        self.assertEqual(bank.resolve_level(0x81, 0x22, 1), 0)
        self.assertFalse(bank.stock_level)

    def test_older_loader_redirects_and_damaged_banks_do_not_match(self):
        for offset in (0x149, 0x303ab+14, 0x303ab+36, 0x303ab+65, 0x72f1a,
                       HOOK+5, HOOK+0x80, BANK-1, BANK+2, BANK+10, BANK+4+177):
            with self.subTest(pos=offset):
                rom = older_image()
                rom[offset] ^= 1
                self.assertIsNone(read_am4(bytes(rom), None))

    def test_older_map_bank_and_title_require_independent_validation(self):
        rom = older_image()
        rom[0x10e:0x11d] = bytes.fromhex("a9 00 8d 00 00 a9 00 8d 01 00 a9 00 8d 02 00")
        rom[0x10f:0x11a:5] = pointer(MAP)
        rom[0x16c3:0x16cb] = bytes.fromhex("20 0e 81 a9 11 8d fb 1d")
        tag(rom, MAP, 0x4205)
        struct.pack_into("<HH", rom, MAP, 0x41fd, 0x1360)
        struct.pack_into("<15H", rom, MAP+4+32, *(0x299d + j*8 for j in range(15)))
        struct.pack_into("<4H", rom, MAP+4+5693, 0x2b00, 0x2b00, 255, 0x299f)
        struct.pack_into("<H", rom, MAP+4+0x2b00-0x1360, 0x2a80)
        bank = read_am4(bytes(rom), None)
        self.assertEqual(bank.title_slot, 0x11)
        self.assertEqual(set(bank.map_songs), {0x11})
        self.assertFalse(bank.stock_map)
        rom[MAP-1] ^= 1
        bank = read_am4(bytes(rom), None)
        self.assertFalse(bank.map_songs)
        self.assertEqual(bank.title_slot, 0)
        self.assertEqual(set(bank), {0x80, 0x82})

    def test_room_proof_requires_remap_and_a_matching_bank(self):
        rom = image(False)
        rom[HOOK+31:HOOK+34] = rom[HOOK+39:HOOK+42] = bytes.fromhex("e0 f8 18")
        self.assertIsNone(read_am4(bytes(rom), None))
        with patch("smw_music_am4._room_slots", return_value={17: 0x24, 18: 0x20}):
            bank = read_am4(bytes(rom), None)
        self.assertEqual(bank.slot_address, "")
        self.assertEqual(bank.room_slots, {17: 0x24})
        self.assertEqual(bank.resolve_level(0x21, 0x21, 17), 0x24)
        self.assertEqual(bank.resolve_level(0x21, 0x22, 17), 0)
        self.assertEqual(bank.resolve_level(0x21, 0x21, 18), 0)

    def test_hfd_uses_patched_shadow_and_single_upload(self):
        bank = read_am4(bytes(image(True)), None)
        self.assertEqual(bank.slot_address, "F6A200")
        self.assertEqual(set(bank), {0x27})
        self.assertEqual(bank.resolve_level(0x27, 0x21, 7), 0x27)
        self.assertEqual(bank.resolve_level(0x27, 0x24, 7), 0)
        self.assertEqual(bank.resolve_level(0x24, 0x21, 7), 0)
        self.assertFalse(bank.stock_level)
        self.assertFalse(bank.stock_map)
        self.assertEqual(bank.resolve_level(6, 6, 7), 0)
        bank.stock_level = True
        self.assertEqual(bank.resolve_level(6, 6, 7), 6)
        self.assertEqual(bank.resolve_level(6, 3, 7), 0)

    def test_grouped_upload_respects_holes_and_stream_bounds(self):
        with patch("smw_music_am4.score_keys", return_value=("score",)) as score:
            bank = read_am4(bytes(image(False)), None)
        self.assertEqual(bank.slot_address, "F5C100")
        self.assertEqual(set(bank), {0x24, 0x26, 0x27})
        self.assertEqual(bank[0x26][2:], ("score",))
        self.assertEqual(bank.resolve_level(0x26, 0x23, 0), 0x26)
        self.assertEqual(bank.resolve_level(0x25, 0x22, 0), 0)
        self.assertEqual(bank.resolve_level(0x26, 0x21, 0), 0)
        self.assertEqual(score.call_args_list[1].kwargs, dict(data_start=102, data_end=182))

    def test_maps_and_title_are_verified_independently(self):
        rom = image(False)
        bank = read_am4(bytes(rom), None)
        self.assertEqual(set(bank.map_songs), {11, 15})
        self.assertEqual(bank.title_slot, 11)
        self.assertEqual(bank.submaps, bytes(range(9, 16)))
        rom[0x25bc8] = 5
        rom[0x16c8] ^= 1
        rom[MAP-1] ^= 1
        bank = read_am4(bytes(rom), None)
        self.assertEqual(bank.submaps, b"")
        self.assertEqual(bank.title_slot, 0)
        self.assertFalse(bank.map_songs)
        self.assertTrue(bank)

    def test_empty_level_table_still_allows_verified_custom_maps(self):
        rom = image(False)
        rom[HOOK-96:HOOK] = bytes(96)
        bank = read_am4(bytes(rom), None)
        self.assertFalse(bank)
        self.assertEqual(set(bank.map_songs), {11, 15})
        rom[MAP-1] ^= 1
        self.assertIsNone(read_am4(bytes(rom), None))

    def test_rejects_untrusted_hook_and_out_of_bounds_pointers(self):
        for offset in (HOOK-385, HOOK+31, HOOK+60, HOOK+124, HOOK+357,
                       BANK-2, BANK+1, BANK+85, BANK+101, BANK+107):
            with self.subTest(pos=offset):
                rom = image(True)
                rom[offset] ^= 1
                self.assertIsNone(read_am4(bytes(rom), None))
        for target in (0x187800, 0x700001, 0x008000):
            rom = image(True)
            rom[HOOK+31:HOOK+34] = rom[HOOK+39:HOOK+42] = target.to_bytes(3, "little")
            self.assertIsNone(read_am4(bytes(rom), None))

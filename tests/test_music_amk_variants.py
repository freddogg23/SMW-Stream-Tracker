"""Synthetic driver/transfer headers and non-musical test payloads."""
import struct
import unittest

from smw_music_amk_variants import _unpack, read_variant


def _put(rom, pos, data):
    rom[pos:pos+len(data)] = data


def _fixture(kind):
    rom = bytearray(0x100000)
    hirom = kind == "hirom"
    compressed = kind == "amn"
    sa1 = kind in ("sa1", "amn")
    header = 0x3F000 if hirom else 0x70000
    reloc = 0x83F000 if hirom else 0x0E8000
    table = 0x1000 if compressed else 0x300
    marker = 0x33 if compressed else 0x20
    rom[0xFFD5 if hirom else 0x7FD5] = 0x31 if hirom else 0x23 if sa1 else 0x30
    _put(rom, 0x8088 if hirom else 0x75, b"\x5c" + (reloc+marker).to_bytes(3, "little"))
    if compressed:
        _put(rom, header, b"@AMN" + (reloc+table).to_bytes(3, "little"))
        _put(rom, 0x70039, bytes.fromhex("acfb7d"))
        _put(rom, 0x70062, bytes.fromhex("98 f006 cf00b07f"))
        _put(rom, 0x7009D, bytes.fromhex("8f00b07f 8ded0f"))
        _put(rom, 0x700E8, bytes.fromhex(
            "aded0f 29ff00 8500 0a 18 6500 aa bdfd8f 8500 e220 bdff8f 8502 22f8810e"))
    else:
        _put(rom, header, b"@AMK\0")
        _put(rom, header+8, (reloc+table).to_bytes(3, "little"))
        cmd = bytes.fromhex("adfb7d" if sa1 else "adfb1d")
        reg = bytes.fromhex("00207e" if hirom else "00f47e" if kind == "tag" else "00b07f")
        _put(rom, header+0x40, cmd + b"\xf0\x14\xcf" + reg)
        _put(rom, header+0x60, b"\x8d\x42\x21\x8f" + reg)
        _put(rom, header+0x80, cmd + b"\x8f" + reg)
        ld = b"\xbd" + struct.pack("<H", (reloc+table) & 0xFFFF) + b"\x85"
        _put(rom, header+0x100, cmd + bytes.fromhex("29ff00 8500 0a 18 6500 aa e220")
             + ld + b"\0\xe8" + ld + b"\x01\xe8" + ld + b"\x02")
    first = header + table + (0 if compressed else 3)
    for i in range(4):
        pos = 0x80000 + i*256
        pointer = (0xC80000 if hirom else 0x108000) + i*256
        _put(rom, first+i*3, pointer.to_bytes(3, "little"))
        packet = bytearray(84)
        struct.pack_into("<5H", packet, 0, 80, 0x2500, 0x2504, 0, 0x2514)
        if kind in ("fixed", "tag"):
            struct.pack_into("<4sHH", rom, pos-8, b"STAR", 83, 83 ^ 0xFFFF)
            if kind == "fixed":
                struct.pack_into("<H", packet, 0, 0x2100)
        if compressed:
            packet = b"\xe0\x53" + packet + b"\xff"
        _put(rom, pos, packet)
    _put(rom, first+12, b"\xff\xff\xff")
    return rom


def _keys(data, base):
    return (len(data), base)


class VariantTests(unittest.TestCase):
    def test_verified_layouts_and_addresses(self):
        for kind, addr in (("tag", "F5F400"), ("fixed", "F6B000"), ("untagged", "F6B000"),
                           ("hirom", "F52000"), ("sa1", "F6B000"), ("amn", "F6B000")):
            with self.subTest(kind=kind):
                slots = read_variant(bytes(_fixture(kind)), _keys)
                self.assertEqual(slots.slot_address, addr)
                self.assertEqual(slots, dict.fromkeys(range(1, 5), (80, 0x2500)))

    def test_stale_hooks_registers_and_pointers_are_rejected(self):
        cases = {
            "hirom": [0x8088, 0xFFD5, 0x3F008],
            "untagged": [0x75, 0x70004, 0x70046, 0x70064, 0x70084, 0x7010E, 0x7030F],
            "amn": [0x76, 0x70039, 0x70065, 0x7009E, 0x700F6, 0x71000, 0x80000],
            "sa1": [0x7FD5, 0x70042],
            "tag": [0x7FFFA, 0x7FFFE, 0x80000],
            "fixed": [0x80001, 0x7FFFC],
        }
        for kind, offsets in cases.items():
            for offset in offsets:
                with self.subTest(kind=kind, offset=hex(offset)):
                    rom = _fixture(kind)
                    # Versions 0 and 1 are both valid.
                    rom[offset] ^= 2 if offset == 0x70004 else 1
                    self.assertIsNone(read_variant(rom, _keys))

    def test_no_partial_answers_for_corrupt_untagged_banks(self):
        for offset, value in ((0x80000, 0x400), (0x80002, 0x2510), (0x80004, 0xFFFF),
                              (0x80006, 1), (0x80008, 0x2508), (0x8000A, 0x2550)):
            with self.subTest(offset=hex(offset)):
                rom = _fixture("untagged")
                struct.pack_into("<H", rom, offset, value)
                self.assertIsNone(read_variant(rom, _keys))

    def test_compression_commands_and_overlapping_references(self):
        self.assertEqual(_unpack(b"\x21a\x42bc\x61\xff"), b"aabcb\0\0")
        self.assertEqual(_unpack(b"\x01ab\x83\x81\xff"), b"ababab")
        self.assertEqual(_unpack(b"\x02abc\xc2\0\2\xff"), b"abccba")
        self.assertEqual(_unpack(b"\0\x04\xa0\x80\xff"), b"\x04\x20")

    def test_malformed_or_oversized_compression(self):
        for data in (b"\x80\x80\xff", b"\x80\0\0\xff", b"\x1f\xff", b"\xfc\0\xff",
                     b"\xef\xff"*33 + b"\xff"):
            with self.assertRaises(ValueError):
                _unpack(data)

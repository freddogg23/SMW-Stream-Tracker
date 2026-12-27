"""Synthetic transfer layouts. No ROMs or original song data in fixtures."""
import hashlib
import unittest
from unittest.mock import patch

import smw_music_stock_variants as variants


def fixture(mode=0x20, *, title=1, size=0x200000):
    rom = bytearray(size)
    if mode == 0x25:
        rom[0xffd5] = rom[0x40ffd5] = mode
        zero, four = 0x408000, 0x448000
    else:
        rom[0x7fd5] = mode
        zero, four = 0, 0x20000
    rom[zero+0x16c3:zero+0x16cb] = bytes((0x20, 0x0e, 0x81, 0xa9, title,
                                           0x8d, 0xfb, 0x7d if mode == 0x23 else 0x1d))
    rom[four+0xd8a:four+0xd91] = rom[four+0x5bc8:four+0x5bcf] = bytes((2, 3, 4, 6, 7, 9, 5))
    return rom


class StockVariantTests(unittest.TestCase):
    def setUp(self):
        # Give each unmodified synthetic region a known digest. The reader
        # still has to select the active addresses and verify all bounds.
        self.signatures = {}
        self.enterContext(patch.object(
            variants, "_digest", side_effect=lambda data: self.signatures.get(
                hashlib.sha256(data).digest(), "unknown")))

    def verify(self, data, digest):
        self.signatures[hashlib.sha256(data).digest()] = digest

    def register_hooks(self, rom, digest, exhirom=False):
        zero, four = (0x408000, 0x448000) if exhirom else (0, 0x20000)
        joined = b""
        for offset, start, end in (
                (zero, 0x52, 0x55), (zero, 0xe8, 0x159), (zero, 0x1702, 0x1705),
                (zero, 0x1728, 0x1740), (zero, 0x20b3, 0x20b6),
                (four, 0xe38, 0xe49), (four, 0x5bf3, 0x5c02)):
            rom[offset+start] = start & 255
            joined += rom[offset+start:offset+end]
        self.verify(joined, digest)

    def test_edited_map_entry_never_inherits_special_world_label(self):
        rom = fixture(title=9)
        self.register_hooks(rom, variants._US_HOOKS)
        self.verify(rom[0x70e42:0x718b1],
                    "fbe5a7b350662c3210e0d899e777056cc9d74555981e74b70af3fe6808e56cef")
        self.verify(rom[0x70000:0x70e42] + rom[0x718b1:0x718c5] + rom[0x718c7:0x770db],
                    "cc17e688cb22984317d586eb72838b9bc34a7da88ef87f36304547b93ea46057")
        for pointer in (0x156e, 0x1574, 0x1576):
            rom[0x718c5:0x718c7] = pointer.to_bytes(2, "little")
            layout = variants.read_stock_variant(rom)
            self.assertEqual(layout.title_slot, 0)
            self.assertNotIn(9, layout.map_slots)
            self.assertIsNone(layout.resolve(9, True))
            self.assertEqual(layout.resolve(6, False)["title"], "Super Mario World - Cave")
            self.assertEqual(layout.resolve(6, True)["title"], "Super Mario World - Forest of Illusion")
        for offset in (0x70e42, 0x718c6, 0x72ed6, 0x770da):
            changed = rom.copy()
            changed[offset] ^= 1
            self.assertIsNone(variants.read_stock_variant(changed))

    def test_sa1_requires_its_own_mapping_and_title_store(self):
        rom = fixture(0x23)
        self.register_hooks(rom, variants._SA1_HOOKS)
        self.verify(rom[0x70000:0x770db], variants._STOCK)
        layout = variants.read_stock_variant(rom)
        self.assertTrue(layout.sa1)
        self.assertEqual(layout.title_slot, 1)
        rom[0x16ca] = 0x1d
        self.assertEqual(variants.read_stock_variant(rom).title_slot, 0)
        rom[0x7fd5] = 0x20
        self.assertIsNone(variants.read_stock_variant(rom))

    def test_alternate_submaps_require_matching_tables_and_intact_hooks(self):
        rom = fixture(0x30)
        self.register_hooks(rom, variants._SUBMAP_HOOKS)
        self.verify(rom[0x70000:0x770db], variants._STOCK)
        self.assertEqual(variants.read_stock_variant(rom).submap_offset, 0x1fc2)
        for offset in (0x20d8a, 0x25bc8, 0x20e38, 0x25bf3, 0x1702, 0x70000):
            changed = rom.copy()
            changed[offset] ^= 1
            self.assertIsNone(variants.read_stock_variant(changed))

    def test_bus_requires_relocated_driver_as_well_as_stock_copies(self):
        rom = fixture(title=0)
        self.register_hooks(rom, variants._BUS_HOOKS)
        self.verify(rom[0x70000:0x770db], variants._STOCK)
        self.assertIsNone(variants.read_stock_variant(rom))
        self.verify(rom[0x1fe555:0x1fe555+0x1aab],
                    "2e769b2b5d7d9f5dacd4944f2b4cb659e3cffd2a6e2bc70eaf2035bf012ae19e")
        self.assertEqual(variants.read_stock_variant(rom).title_slot, 0)
        rom[0x1fe555] ^= 1
        self.assertIsNone(variants.read_stock_variant(rom))

    def test_vip_checks_both_active_transfers(self):
        rom = fixture()
        self.register_hooks(rom, variants._VIP_HOOKS)
        self.verify(rom[0x70000:0x770a9] + rom[0x1f8008:0x1fc21d],
                    "ab5e6cea01aa9f007333d52033da6238ec1efa03440d33cc417d0c0c6244a1c0")
        rom[0x20d8a] = rom[0x25bc8] = 0x12
        layout = variants.read_stock_variant(rom)
        self.assertIsNone(layout.resolve(0x12, True))
        self.assertEqual(layout.resolve(0x12, False)["title"], "Super Mario World - Switch Palace")
        for offset in (0x738a5, 0x1f8008):
            changed = rom.copy()
            changed[offset] ^= 1
            self.assertIsNone(variants.read_stock_variant(changed))

    def test_exhirom_uses_active_banks_and_discards_truncated_images(self):
        rom = fixture(0x25, size=0x600000)
        self.register_hooks(rom, variants._US_HOOKS, exhirom=True)
        self.verify(rom[0x4e8000:0x4ef0db], variants._STOCK)
        self.assertEqual(variants.read_stock_variant(rom).submaps[0], 2)
        for offset in (0xffd5, 0x40ffd5, 0x4080e8, 0x448e38, 0x4e8000, 0x4ef0da):
            changed = rom.copy()
            changed[offset] ^= 1
            self.assertIsNone(variants.read_stock_variant(changed))
        self.assertIsNone(variants.read_stock_variant(rom[:0x4e8000]))
        self.assertIsNone(variants.read_stock_variant(b""))

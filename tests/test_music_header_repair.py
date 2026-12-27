"""Exercise IPS offset handling entirely in memory with synthetic data."""
import hashlib
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


def ips(offset, data):
    return b"PATCH" + offset.to_bytes(3, "big") + len(data).to_bytes(2, "big") + data + b"EOF"


class MusicHeaderRepairTests(unittest.TestCase):
    def setUp(self):
        self.base = bytes(range(256)) * 4
        self.patched = self.base[:40] + b"TEST" + self.base[44:]
        self.header_patch = ips(512 + 40, b"TEST")
        self.enterContext(patch.object(
            tracker, "_TREASURE_HUNT_IPS_SHA256", hashlib.sha256(self.header_patch).hexdigest()))
        self.enterContext(patch.object(
            tracker, "_TREASURE_HUNT_ROM_SHA256", hashlib.sha256(self.patched).hexdigest()))

    def apply(self, base, data, name="renamed.IPS"):
        path = Mock(name=name, suffix=name[-4:])
        path.read_bytes.return_value = data
        return tracker.rom_builder_apply_patch_with_variants(base, path)

    def test_exact_patch_handles_both_bases_and_removes_one_header(self):
        for base in (self.base, b"x"*512 + self.base):
            with self.subTest(size=len(base)):
                self.assertEqual(self.apply(base, self.header_patch), (self.patched, "headered_ips"))

    def test_wrong_base_rejected_instead_of_retrying_misaligned_offsets(self):
        with self.assertRaisesRegex(tracker.RomBuilderPatchError, "base ROM"):
            self.apply(b"X" + self.base[1:], self.header_patch)

    def test_same_filename_different_revision_uses_normal_offsets(self):
        result = self.apply(b"x"*512 + self.base, ips(40, b"TEST"), "Mario's Treasure Hunt.ips")
        self.assertEqual(result, (self.patched, "unheadered"))
        result = self.apply(self.base, ips(40, b"TEST"))
        self.assertEqual(result, (self.patched, "as_uploaded"))

    def test_other_patch_formats_follow_existing_parser(self):
        with patch.object(tracker, "rom_builder_apply_bps_patch", return_value=self.patched) as bps:
            result = self.apply(self.base, self.header_patch, "unrelated.bps")
        self.assertEqual(result, (self.patched, "as_uploaded"))
        bps.assert_called_once_with(self.base, self.header_patch)

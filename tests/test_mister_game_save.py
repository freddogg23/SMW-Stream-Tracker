"""Synthetic cartridge and filesystem tests. No ROM or save is distributed."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import smw_mister_game_save as gs


class LevelSaveCopy(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.original = "/games/Lurn 2 Shell [SMWC 33600].sfc"
        self.copy = "/games/Tracker Autosave/Lurn 2 Shell [SMWC 33600].sfc"
        self.sftp = mock.Mock()
        self.sftp.lstat.side_effect = lambda name: self.local(name).lstat()
        self.sftp.mkdir.side_effect = lambda name: self.local(name).mkdir()
        self.sftp.open.side_effect = lambda name, mode: self.local(name).open(
            "xb" if mode == "wx" else mode)
        self.sftp.rename.side_effect = lambda a, b: self.local(a).rename(self.local(b))
        self.local(self.original).parent.mkdir()
        self.sample = bytearray([255]) * gs.LURN_SIZE
        self.sample[0x7fdc:0x7fe0] = bytes.fromhex("ff ff 00 00")
        self.local(self.original).write_bytes(self.sample)
        self.allow = mock.Mock(return_value=True)

    def local(self, name):
        return Path(self.folder.name) / name.lstrip("/")

    def digest(self, name):
        return sha256(self.local(name).read_bytes()).hexdigest()

    def launch(self, name=None):
        return gs.prepare_level_save_launch(
            self.sftp, name or self.original, checksum=self.digest, allow_install=self.allow)

    def accept_test_revision(self):
        self.enterContext(mock.patch.object(gs, "LURN_SHA256", self.digest(self.original)))

    def test_filename_size_or_wrong_revision_cannot_authorize_code(self):
        self.assertEqual(self.launch(), self.original)
        with self.assertRaises(ValueError):
            gs.make_level_save_copy(self.sample)
        self.allow.assert_not_called()
        self.sftp.open.assert_not_called()
        self.sftp.mkdir.assert_not_called()

    def test_declining_opens_unmodified_game(self):
        self.accept_test_revision()
        self.allow.return_value = False
        self.assertEqual(self.launch(), self.original)
        self.sftp.open.assert_not_called()
        self.sftp.mkdir.assert_not_called()

    def test_corrupt_or_unrelated_sibling_never_overwritten(self):
        self.accept_test_revision()
        self.local(self.copy).parent.mkdir()
        self.local(self.copy).write_bytes(self.sample)
        with self.assertRaisesRegex(RuntimeError, "could not be verified"):
            self.launch()
        self.allow.assert_not_called()
        self.sftp.open.assert_not_called()
        self.sftp.rename.assert_not_called()

    def test_install_then_reuse_only_a_verified_distinct_copy(self):
        self.accept_test_revision()
        with mock.patch.object(gs, "LEVEL_SAVE_SHA256", mock.ANY):
            variant = gs.make_level_save_copy(self.sample)
        self.assertEqual(len(variant), gs.LURN_SIZE)
        self.assertEqual(sum(variant) & 65535, int.from_bytes(variant[0x7fde:0x7fe0], "little"))
        self.assertEqual(variant[0x20f8a:0x20f8e], bytes.fromhex("22 c0 a1 04"))
        self.assertEqual(variant[0x273fa:0x273fe], bytes.fromhex("22 40 a2 04"))
        self.assertEqual(variant[0x221b8:0x221bc], b"STAR")
        self.assertEqual(variant[0x221c0:0x221c0 + len(gs._on_map_return())], gs._on_map_return())
        with mock.patch.object(gs, "LEVEL_SAVE_SHA256", sha256(variant).hexdigest()):
            for _ in range(2):
                self.assertEqual(self.launch(), self.copy)
            self.assertEqual(self.launch(self.copy), self.copy)
        self.allow.assert_called_once()
        self.sftp.rename.assert_called_once()
        self.assertEqual(self.local(self.copy).read_bytes(), variant)
        self.assertEqual(self.local(self.original).read_bytes(), self.sample)
        self.assertEqual(list(self.local(self.copy).parent.iterdir()), [self.local(self.copy)])

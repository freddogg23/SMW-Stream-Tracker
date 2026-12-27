import hashlib
import io
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import smw_mister_core as core


def file(name, size=5000, mode=stat.S_IFREG):
    return SimpleNamespace(filename=name, st_size=size, st_mode=mode)


class Sftp:
    def __init__(self, *entries, folder="/media/fat/_Console"):
        self.directories = {folder: entries}
        self.files = {}
        self.reads = []

    def open(self, path, mode):
        assert mode == "rb"
        self.reads.append(path)
        if path not in self.files:
            raise FileNotFoundError(path)
        return io.BytesIO(self.files[path])

    def listdir_attr(self, path):
        if path not in self.directories:
            raise FileNotFoundError(path)
        return self.directories[path]


class CoreTests(unittest.TestCase):
    def test_dated_cores(self):
        for date, slot in (("20181129", 0), ("20250605", 0), ("20260325", 1), ("20260603", 1)):
            with self.subTest(date=date):
                name = f"SNES_{date}.rbf"
                result = core.detect_snes_core(Sftp(file(name)))
                self.assertEqual((result.rbf, result.slot, result.filename), ("_Console/SNES", slot, name))

    def test_matches_main_prefix_and_bytewise_order(self):
        entries = [
            file("SNES_20250605.rbf"), file("SNES.rbf"), file("SNES_20260603.rbf"),
            file("snes_20241228.RBF"), file("snesplus.rbf"), file("snes-test.rbf"),
            file("snes_20260603.rbf.bak"), file("snes_zzz.rbf", mode=stat.S_IFDIR),
        ]
        for listing in (entries, reversed(entries)):
            selected = core.detect_snes_core(Sftp(*listing))
            self.assertEqual((selected.filename, selected.slot), ("snes_20241228.RBF", 0))
        self.assertEqual(core.detect_snes_core(Sftp(*entries[:3])).slot, 1)

    def test_unknown_builds_require_confirmation(self):
        for name in ("SNES.rbf", "SNES.beta.rbf", "SNES_20250901.rbf",
                     "SNES_20260231.rbf", "SNES_20250605_mod.rbf"):
            with self.subTest(name=name):
                selected = core.detect_snes_core(Sftp(file("NES.rbf"), file(name)))
                self.assertEqual(selected.filename, name)
                self.assertIsNone(selected.slot)

    def test_only_samples_core_main_would_load(self):
        device = Sftp(file("SNES.rbf", 4362172), file("SNES_20260603.rbf", 4440268),
                      file("Super Famicom.rbf", 4434968))
        winner = "/media/fat/_Console/SNES_20260603.rbf"
        device.files[winner] = bytes(4096)
        selected = core.detect_snes_core(device)
        self.assertEqual(selected.slot, 1)
        self.assertEqual(device.reads, ["/media/fat/config/device.bin", winner])

    def test_empty_winner_or_absent_core(self):
        with self.assertRaisesRegex(RuntimeError, "empty"):
            core.detect_snes_core(Sftp(file("SNES.rbf"), file("SNES_20260603.rbf", 0)))
        for device in (Sftp(file("NES.rbf")), Sftp(folder="/other")):
            with self.assertRaisesRegex(RuntimeError, "No SNES core"):
                core.detect_snes_core(device)
        with self.assertRaisesRegex(RuntimeError, "RetroAchievements"):
            core.detect_snes_core(Sftp(file("SNES.rbf")), retroachievements=True)

    def test_ra_has_its_own_directory_and_supports_dated_cores(self):
        sftp = Sftp(file("SNES_20250605.rbf"))
        folder = "/media/fat/_RA_Cores/Cores"
        sftp.directories[folder] = [file("SNES.rbf")]
        ra = core.detect_snes_core(sftp, retroachievements=True)
        self.assertEqual((ra.rbf, ra.slot), ("_RA_Cores/Cores/SNES", 1))
        self.assertEqual(core.detect_snes_core(sftp).slot, 0)
        sftp.directories[folder].append(file("SNES_20250605.rbf"))
        self.assertEqual(core.detect_snes_core(sftp, retroachievements=True).slot, 0)

    def test_usb_storage_follows_main_order(self):
        device = Sftp(file("SNES_20250605.rbf"))
        device.directories["/media/usb1/_Console"] = [file("SNES_20260603.rbf")]
        device.files["/media/fat/config/device.bin"] = bytes(4)
        self.assertEqual(core.detect_snes_core(device).slot, 0)
        device.files["/media/fat/config/device.bin"] = (1).to_bytes(4, "little")
        device.files["/proc/mounts"] = b"sda1 /media/usb0 ext4 rw 0 0\n"
        with self.assertRaisesRegex(RuntimeError, "USB"):
            core.detect_snes_core(device)
        device.files["/proc/mounts"] += b"sda3 /media/usb2 vfat rw 0 0\nsda2 /media/usb1 exfat rw 0 0\n"
        selected = core.detect_snes_core(device)
        self.assertEqual((selected.slot, selected.storage_root), (1, "/media/usb1"))
        self.assertEqual(core.mister_rom_search_roots("/media/fat/games/SNES/My Hacks", selected.storage_root),
                         ("/media/usb1/games/SNES/My Hacks", "/media/fat/games/SNES/My Hacks"))

    def test_storage_rejects_unreadable_or_unsafe_roots(self):
        device = Sftp()
        device.files["/media/fat/config/device.bin"] = bytes(2)
        with self.assertRaisesRegex(RuntimeError, "storage selection"):
            core.mister_storage_root(device)
        for path, root in (("/media/fat/config", "/media/usb0"),
                           ("/media/fat/games/SNES/../wrong", "/media/fat"),
                           ("/media/fat/games/SNES", "/media/usb9")):
            with self.subTest(path=path, root=root), self.assertRaises(ValueError):
                core.mister_rom_search_roots(path, root)

    def test_signature_beats_name_but_size_alone_does_not(self):
        sample = b"A" * 4096
        signature = hashlib.sha256(sample).hexdigest()[:16]
        with patch.dict(core._RELEASES, {5000: (signature, "20250605")}):
            for name, prefix in (("SNES_20260603.rbf", "SNES"), ("SNES.rbf", "SNES"),
                                 ("Super Famicom.rbf", "Super Famicom")):
                with self.subTest(name=name):
                    device = Sftp(file(name))
                    device.files[f"/media/fat/_Console/{name}"] = sample + bytes(904)
                    selected = core.detect_snes_core(device)
                    self.assertEqual((selected.rbf, selected.slot), ("_Console/" + prefix, 0))
            device = Sftp(file("SNES.rbf"))
            device.files["/media/fat/_Console/SNES.rbf"] = bytes(5000)
            self.assertIsNone(core.detect_snes_core(device).slot)

    def test_ambiguous_or_shadowed_alias_is_not_used(self):
        sample = bytes(4096)
        signature = hashlib.sha256(sample).hexdigest()[:16]
        with patch.dict(core._RELEASES, {5000: (signature, "20260603")}):
            device = Sftp(file("SFC.rbf"), file("Other.rbf"))
            device.files["/media/fat/_Console/SFC.rbf"] = bytes(5000)
            device.files["/media/fat/_Console/Other.rbf"] = bytes(5000)
            with self.assertRaisesRegex(RuntimeError, "Multiple"):
                core.detect_snes_core(device)
            device.directories["/media/fat/_Console"] = [file("SFC.rbf"), file("SFC_alt.rbf", 6000)]
            with self.assertRaisesRegex(RuntimeError, "uniquely"):
                core.detect_snes_core(device)


if __name__ == "__main__":
    unittest.main()

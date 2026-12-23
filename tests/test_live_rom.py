from types import SimpleNamespace
import unittest
from unittest.mock import patch

from smw_live_rom import local_candidate


class LiveRomTests(unittest.TestCase):
    def setUp(self):
        self.path = r"C:\ROMs\B\Blue World.sfc"
        self.game = {
            "smwc_id": "982", "title": "Blue World", "local_rom_path": self.path,
            "rom_path": "/games/Blue World.sfc"
        }
        self.config = {"selected_platform": "FXPAK Pro"}
        self.worker = SimpleNamespace(
            current_hack_record=self.game,
            previous_rom_path="/games/Blue World.sfc",
            config=self.config,
        )

    def test_fxpak_uses_catalog_local_path_and_consistent_digest(self):
        self.game.update(rom_sha256="A" * 64, file_sha256="a" * 64)
        with patch("builtins.open", side_effect=AssertionError), patch(
            "os.stat", side_effect=AssertionError
        ):
            self.assertEqual(local_candidate(self.worker), (self.path, "a" * 64))

    def test_conflicting_or_malformed_digests(self):
        self.game.update(sha256="a" * 64, file_sha256="b" * 64)
        self.assertIsNone(local_candidate(self.worker))
        self.game.update(sha256="", file_sha256="x" * 64)
        self.assertIsNone(local_candidate(self.worker))

    def test_mister_path_is_never_opened_as_a_local_rom(self):
        self.config["selected_platform"] = "MiSTer"
        self.worker.previous_rom_path = "/media/fat/games/SNES/Blue World.sfc"
        self.game.pop("local_rom_path")
        self.assertIsNone(local_candidate(self.worker))
        self.config["platform_rom_mappings"] = {
            "MiSTer": {"smwc:982": self.worker.previous_rom_path},
            "RetroArch": {"smwc:982": self.path},
        }
        self.assertEqual(local_candidate(self.worker), (self.path, ""))
        self.worker.previous_rom_path = "/media/fat/Other/Blue World.sfc"
        self.assertIsNone(local_candidate(self.worker))
        self.worker.previous_rom_path = "Blue World.sfc"
        self.config["platform_rom_mappings"]["MiSTer"]["smwc:982"] = "/media/fat/Other.sfc"
        self.assertIsNone(local_candidate(self.worker))

    def test_retroarch_basename_and_full_path(self):
        self.config["selected_platform"] = "RetroArch"
        self.game.pop("smwc_id")
        self.game.pop("local_rom_path")
        self.worker.previous_rom_path = self.path
        self.assertEqual(local_candidate(self.worker), (self.path, ""))
        self.worker.previous_rom_path = "Blue World"
        self.config["platform_rom_mappings"] = {
            "RetroArch": {"title:blueworld": self.path}
        }
        self.assertEqual(local_candidate(self.worker), (self.path, ""))
        self.worker.previous_rom_path = r"D:\Other\Blue World.sfc"
        self.assertIsNone(local_candidate(self.worker))

    def test_conflicting_record_and_mapping(self):
        self.config["platform_rom_mappings"] = {
            "RetroArch": {"smwc:982": r"D:\Other\Blue World.sfc"}
        }
        self.assertIsNone(local_candidate(self.worker))

    def test_unverified_identity_is_not_guessed(self):
        for active in ("", "memory://Blue World.sfc", "/different/Blue World.sfc",
                       "/games/Blue World v2.sfc", "Red World.sfc"):
            with self.subTest(active=active):
                self.worker.previous_rom_path = active
                self.assertIsNone(local_candidate(self.worker))
        self.worker.previous_rom_path = "/games/Blue World.sfc"
        self.worker.generic_game_active = True
        self.assertIsNone(local_candidate(self.worker))

    def test_rejects_remote_relative_and_unexpected_local_paths(self):
        for path in (r"\\server\share\Blue World.sfc", "Blue World.sfc",
                     "/media/fat/Blue World.sfc", "https://example.org/Blue World.sfc",
                     r"D:\..\Blue World.sfc", r"C:\Blue World.zip", r"C:\Blue World v2.sfc"):
            with self.subTest(path=path):
                self.game["local_rom_path"] = path
                self.assertIsNone(local_candidate(self.worker))

    def test_library_layout_uses_only_exact_filename(self):
        self.game.pop("local_rom_path")
        self.config["rom_builder_library_folder"] = r"C:\ROMs"
        self.assertEqual(local_candidate(self.worker), (self.path, ""))
        self.game["title"] = "Blue World v2"
        self.assertIsNone(local_candidate(self.worker))

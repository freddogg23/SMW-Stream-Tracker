from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from smw_live_rom import local_candidate, platform_mapping_key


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


class TaggedMisterMusicTests(unittest.TestCase):
    def setUp(self):
        self.config = {"selected_platform": "MiSTer", "active_mister_profile": "Test",
                       "mister_host": "test.invalid", "platform_rom_library_folder": r"C:\ROMs"}
        self.console = platform_mapping_key(self.config, "MiSTer")
        self.mappings = {}
        self.config["platform_rom_mappings"] = {self.console: self.mappings}
        self.worker = SimpleNamespace(config=self.config)
        self.select("Chicanery", "33810")

    def select(self, title, number):
        self.game = dict(title=title, smwc_id=number, catalog_key="SMWC:" + number)
        self.worker.current_hack_record = self.game
        self.path = f"/media/fat/games/SNES/SMW Stream Tracker/{title} [SMWC {number}].sfc"
        self.worker.previous_rom_path = self.mappings["smwc:" + number] = self.path

    def test_tagged_hacks_resolve_to_their_local_library_files_without_io(self):
        with patch("builtins.open", side_effect=AssertionError), patch("os.stat", side_effect=AssertionError):
            self.assertEqual(local_candidate(self.worker), (r"C:\ROMs\C\Chicanery.sfc", ""))
            self.select("A Christmas Gift", "28957")
            self.assertEqual(local_candidate(self.worker), (r"C:\ROMs\A\A Christmas Gift.sfc", ""))

    def test_confirmed_launch_before_mapping_arrives_is_limited_to_the_active_console(self):
        self.mappings.clear()
        self.assertIsNone(local_candidate(self.worker))
        launch = SimpleNamespace(console=self.console, path=self.path, observed=False)
        self.worker._mister_launch = launch
        self.assertIsNone(local_candidate(self.worker))
        launch.observed = True
        self.assertEqual(local_candidate(self.worker), (r"C:\ROMs\C\Chicanery.sfc", ""))
        self.config["active_mister_profile"] = "Other"
        self.assertIsNone(local_candidate(self.worker))

    def test_version_extension_id_directory_and_console_are_significant(self):
        for name in ("Chicanery v2 [SMWC 33810].sfc", "Chicanery [SMWC 33810].smc",
                     "Chicanery [SMWC 123].sfc", "Other [SMWC 33810].sfc"):
            with self.subTest(name=name):
                self.worker.previous_rom_path = self.mappings["smwc:33810"] = "/media/usb1/games/SNES/" + name
                self.assertIsNone(local_candidate(self.worker))
        self.worker.previous_rom_path = self.path
        self.assertIsNone(local_candidate(self.worker))
        self.mappings["smwc:33810"] = self.path
        self.config["active_mister_profile"] = "Other"
        self.assertIsNone(local_candidate(self.worker))

    def test_shared_untagged_name_requires_a_specific_local_path(self):
        self.worker.database = {"chicanery": [self.game, dict(self.game, smwc_id="99")]}
        self.assertIsNone(local_candidate(self.worker))
        self.game.update(local_rom_path=r"D:\33810\Chicanery.sfc", rom_sha256="b" * 64)
        self.assertEqual(local_candidate(self.worker), (self.game["local_rom_path"], "b" * 64))
        self.config["platform_rom_mappings"]["RetroArch"] = {"smwc:33810": r"D:\Other\Chicanery.sfc"}
        self.assertIsNone(local_candidate(self.worker))


class FxpakAndRetroArchMusicTests(unittest.TestCase):
    card = "/All_Hacks/L/Lucky [SMWC 32513].sfc"
    local = r"C:\ROMs\L\Lucky.sfc"
    digest = "6e" * 32

    def setUp(self):
        self.game = dict(title="Lucky", smwc_id="32513", catalog_key="SMWC:32513")
        self.config = dict(selected_platform="FXPAK Pro", platform_rom_library_folder=r"C:\ROMs")
        self.worker = SimpleNamespace(config=self.config, previous_rom_path=self.card,
                                      current_hack_record=self.game, stop_event=Event())

    def test_mapped_card_tags_use_exact_untagged_local_copy_without_io(self):
        with patch("builtins.open", side_effect=AssertionError), patch("os.stat", side_effect=AssertionError):
            self.worker.fxpak_path_map = {"smwc:32513": self.card}
            self.assertEqual(local_candidate(self.worker), (self.local, ""))
            self.worker.fxpak_path_map.clear()
            self.config["fxpak_rom_mappings"] = {"smwc:32513": self.card}
            self.assertEqual(local_candidate(self.worker), (self.local, ""))
            self.config["fxpak_rom_mappings"].clear()
            self.game["rom_path"] = self.card
            self.assertEqual(local_candidate(self.worker), (self.local, ""))

    def test_card_tag_never_strips_a_version_uses_a_different_id_or_conflicting_mapping(self):
        self.game["local_rom_path"] = self.local
        self.assertIsNone(local_candidate(self.worker))
        for name in ("Lucky v2 [SMWC 32513].sfc", "Lucky [SMWC 32513].smc", "Lucky [SMWC 982].sfc"):
            self.worker.previous_rom_path = self.game["rom_path"] = "/All_Hacks/L/" + name
            self.assertIsNone(local_candidate(self.worker))
        self.worker.previous_rom_path = self.game["rom_path"] = self.card
        self.config["fxpak_rom_mappings"] = {"smwc:32513": "/other/Lucky [SMWC 32513].sfc"}
        self.assertIsNone(local_candidate(self.worker))

    def test_distinct_games_keep_exact_tagged_library_names(self):
        self.worker.database = {"lucky": [self.game, {"smwc_id": "982"}]}
        self.game["rom_path"] = self.card
        tagged = r"C:\ROMs\L\Lucky [SMWC 32513].sfc"
        self.assertEqual(local_candidate(self.worker), (tagged, ""))
        self.config["selected_platform"] = "RetroArch"
        for active in ("Lucky [SMWC 32513]", "Lucky [SMWC 32513].sfc", tagged):
            self.worker.previous_rom_path = active
            self.assertEqual(local_candidate(self.worker), (tagged, ""))
        self.worker.previous_rom_path = "Lucky [SMWC 982]"
        self.assertIsNone(local_candidate(self.worker))
        self.worker.previous_rom_path = "Lucky v2 [SMWC 32513]"
        self.assertIsNone(local_candidate(self.worker))

    def test_retroarch_basename_supports_mapped_local_and_builder_names(self):
        self.config["selected_platform"] = "RetroArch"
        self.game["title"] = "Lucky?"
        self.worker.previous_rom_path = "Lucky_"
        self.assertEqual(local_candidate(self.worker), (r"C:\ROMs\L\Lucky_.sfc", ""))
        self.config["platform_rom_mappings"] = {"RetroArch": {"smwc:32513": self.local}}
        self.assertIsNone(local_candidate(self.worker))
        self.worker.previous_rom_path = "Lucky"
        self.assertEqual(local_candidate(self.worker), (self.local, ""))

    def test_live_verification_beats_stale_paths_but_must_match_the_active_game(self):
        self.game.update(rom_path="/old/Other.sfc", local_rom_path=r"D:\Other.sfc")
        for platform, active in (("RetroArch", "Lucky"), ("FXPAK Pro", self.card)):
            self.config["selected_platform"] = platform
            self.worker.previous_rom_path = active
            self.worker.verified_live_rom = (platform, active, self.local, self.digest.upper())
            self.assertEqual(local_candidate(self.worker), (self.local, self.digest))
            self.game["rom_sha256"] = "0" * 64
            self.assertIsNone(local_candidate(self.worker))
            del self.game["rom_sha256"]
            self.worker.previous_rom_path = "Other"
            self.assertIsNone(local_candidate(self.worker))

    def test_stale_or_malformed_verification_does_not_fall_back_to_an_alias(self):
        self.game.update(rom_path=self.card, local_rom_path=self.local)
        for invalid in [("RetroArch", self.card, self.local, self.digest),
                        ("FXPAK Pro", self.card, self.local, ""),
                        ("FXPAK Pro", self.card, self.local, "g" * 64),
                        ("FXPAK Pro", self.card, r"\\host\share\Lucky.sfc", self.digest),
                        ("FXPAK Pro", self.card, "Lucky.sfc", self.digest),
                        ("FXPAK Pro", self.card, self.local + ".zip", self.digest), ()]:
            self.worker.verified_live_rom = invalid
            self.assertIsNone(local_candidate(self.worker))

    def test_pending_lookup_or_crc_mismatch_blocks_previous_verified_music(self):
        self.worker.verified_live_rom = ("FXPAK Pro", self.card, self.local, self.digest)
        self.worker.live_rom_music_blocked = True
        self.assertIsNone(local_candidate(self.worker))
        self.worker.live_rom_music_blocked = False
        self.assertEqual(local_candidate(self.worker), (self.local, self.digest))
        self.worker.live_rom_music_blocked = object()
        self.assertEqual(local_candidate(self.worker), (self.local, self.digest))

    def test_verified_rom_enables_live_slot_music_and_switch_clears_it(self):
        from smw_game_music import GameMusic, _context

        for platform, active in (("FXPAK Pro", self.card), ("RetroArch", "Lucky")):
            self.worker.previous_rom_path = active
            self.config["selected_platform"] = platform
            self.worker.verified_live_rom = (platform, active, self.local, self.digest)
            self.worker.current_amk_identity = (41, 22, 4)
            music = GameMusic()
            song = {"title": "Test track", "submission_id": "7", "strategy": "ROM sequence"}
            with patch("smw_game_music.analyze_file", return_value=(self.digest, {41: ("a" * 64,)})) as analyze, \
                    patch.object(music, "_download", return_value=({"a" * 64: song}, "")):
                music._scan(_context(self.worker), True)
                analyze.assert_called_once_with(self.local, self.digest)
                self.assertEqual(music.tick(self.worker)["song"]["title"], "Test track")
                self.assertTrue(self.worker.amk_tracking_enabled)
                self.worker.previous_rom_path = "/Other.sfc"
                self.assertFalse(music.current(self.worker))
                self.assertIsNone(music.tick(self.worker))
                self.assertFalse(self.worker.amk_tracking_enabled)

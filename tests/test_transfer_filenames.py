"""Exercise the real inventory, transfer and Play paths against disposable storage."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class TransferFilenameTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.library = self.folder / "library"
        self.library.mkdir()
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {"selected_platform": "MiSTer", "mister_host": "console.invalid",
                      "platform_rom_library_folder": str(self.library)}
        app.platform_var = SimpleNamespace(get=lambda: app.config["selected_platform"])
        app.hack_catalog = [
            {"title": "Kaizo World", "smwc_id": "33"},
            {"title": "Kaizo World!", "smwc_id": "44"},
            {"title": "KaizoWorld", "smwc_id": "55"},
        ]

    def test_random_and_bulk_upload_only_offer_the_installed_title(self):
        app = self.app
        rom = self.library / "Kaizo World!.sfc"
        rom.write_bytes(b"only the punctuated game")
        selected = app.hack_catalog[1]
        self.assertEqual(app._random_main_hack_candidates("Any", "Any", "Any"), [selected])
        with self.assertRaises(FileNotFoundError):
            app._resolve_local_rom_path(app.hack_catalog[0], "MiSTer")
        self.assertEqual(app._resolve_local_rom_path(selected, "MiSTer")[0], rom)

        base = self.folder / "base.sfc"
        base.write_bytes(b"base")
        app.root = SimpleNamespace(after=lambda _, callback: callback())
        app.downloader_cancel_event = Event()
        app._post_downloader_progress = Mock()
        app._translate_ui_text = lambda text: text
        app._finish_filtered_hack_download = Mock()
        app._open_mister_ssh_client = Mock()
        app._verified_mister_peer = Mock()
        root = tracker.MISTER_DEFAULT_ROM_ROOT
        app._upload_rom_to_mister_sd = Mock(return_value=(root + "/" + rom.name, "uploaded"))
        app._filtered_hack_download_worker(
            app.hack_catalog, base, self.library, None, "", "", "", root, app._mister_launch_target()
        )
        results, _, cancelled, error = app._finish_filtered_hack_download.call_args.args[:4]
        self.assertFalse(error or cancelled)
        self.assertEqual([r["status"] for r in results], ["skipped", "already_exists", "skipped"])
        app._upload_rom_to_mister_sd.assert_called_once()
        self.assertEqual(app._upload_rom_to_mister_sd.call_args.args[2:], (rom, root, selected))

    def transfer_duplicate(self, *, indexed):
        app = self.app
        game = app.hack_catalog[0]
        base = self.folder / "base.sfc"
        base.write_bytes(b"base")
        card = self.folder / "card"
        card.mkdir()
        current = self.library / "Current" / "Kaizo World.sfc"
        archive = self.library / "Archive" / "Kaizo World.sfc"
        for path, contents in ((archive, b"archived"), (current, b"current")):
            path.parent.mkdir()
            path.write_bytes(contents)
        index = self.library / "_library_index.json"
        if indexed:
            index.write_text(json.dumps({"entries": {"33": {"output_path": str(current)}}}))
        app.root = SimpleNamespace(after=lambda _, callback: callback())
        app.downloader_cancel_event = Event()
        app._post_downloader_progress = Mock()
        app._translate_ui_text = str
        app._finish_filtered_hack_download = Mock()
        app._filtered_hack_download_worker([game], base, self.library, card, "", "", "")
        rows, _, cancelled, error = app._finish_filtered_hack_download.call_args.args[:4]
        self.assertFalse(error or cancelled)
        self.assertEqual(archive.read_bytes(), b"archived")
        self.assertEqual(current.read_bytes(), b"current")
        return rows[0], current, card

    def test_duplicate_stem_preserves_index_and_transfers_selected_bytes(self):
        row, current, _ = self.transfer_duplicate(indexed=True)
        self.assertEqual(Path(row["sd_output_path"]).read_bytes(), b"current")
        self.assertEqual(tracker.rom_builder_load_existing_index(self.library)["33"], current)
        self.assertEqual(self.app._resolve_local_rom_path(self.app.hack_catalog[0], "MiSTer")[0], current)

    def test_duplicate_stem_without_index_never_transfers_or_offers_a_guess(self):
        row, _, card = self.transfer_duplicate(indexed=False)
        self.assertEqual(row["status"], "failed")
        self.assertIn("Multiple ROMs", row["message"])
        self.assertEqual(list(card.rglob("*.sfc")), [])
        self.assertEqual(self.app._random_main_hack_candidates("Any", "Any", "Any"), [])

    def test_index_and_scan_preserve_exact_names_and_legacy_id_tags(self):
        plain, marked, squeezed = self.app.hack_catalog
        for stem in ("Kaizo World!", "Kaizo World! [SMWC 44]", "Kaizo World! [SMWC #44]"):
            with self.subTest(stem=stem):
                rom = self.library / (stem + ".smc")
                rom.write_bytes(b"marked game")
                (self.library / "_library_index.json").write_text(json.dumps({"44": rom.name}))
                fast, ids, paths = tracker.rom_builder_load_index_inventory_fast(self.library)
                for inventory in (fast, tracker.rom_builder_scan_existing_roms(self.library)):
                    for game in (plain, marked, squeezed):
                        exists, _, path = tracker.rom_builder_existing_game(
                            game, self.library, inventory, {}, existing_paths=paths, probe_filesystem=False
                        )
                        self.assertEqual(exists, game == marked)
                        if exists:
                            self.assertEqual(Path(path), rom)
                self.assertEqual(ids["44"], rom)
                rom.unlink()

    def test_unmapped_fxpak_launch_uses_same_name_as_card_browser(self):
        app = self.app
        app.config["selected_platform"] = "FXPAK Pro"
        app._fxpak_request = Mock()
        ws = Mock()
        for title in ("1UP", "1 Life", "0 Lives", "F World", "10 Lives"):
            with self.subTest(title=title):
                folder = "/All_Hacks/" + tracker.rom_builder_alpha_folder(title)
                filename = title + ".sfc"
                def reply():
                    items = ["0", "Directory.sfc", "1", filename, "1", "readme.txt"]
                    return json.dumps({"Results": items if app._fxpak_request.call_args.args[2] == [folder] else []})
                ws.recv.side_effect = reply
                self.assertIn((filename, False), app._fxpak_directory_entries(ws, folder))
                self.assertEqual(app._list_fxpak_folder(ws, folder), [filename])
                path, _ = app._resolve_fxpak_rom_path(ws, {"title": title}, "/All_Hacks")
                self.assertEqual(path, folder + "/" + filename)

    def test_fxpak_structured_listing_and_empty_folder(self):
        app = self.app
        app._fxpak_request = Mock()
        ws = Mock()
        ws.recv.side_effect = [
            json.dumps({"Results": [{"Name": "F World.smc"}, {"Name": "1UP.sfc"},
                                    {"Name": "Hidden.sfc", "IsDir": True}]}),
            json.dumps({"Results": None}),
        ]
        self.assertEqual(app._list_fxpak_folder(ws, "/All_Hacks"), ["F World.smc", "1UP.sfc"])
        self.assertEqual(app._list_fxpak_folder(ws, "/All_Hacks"), [])

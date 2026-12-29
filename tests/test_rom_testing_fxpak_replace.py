"""Replace a test build on a simulated USB2SNES card without touching real devices."""
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom
from tests.test_rom_testing_fxpak_rename import RenameCard


class FxpakTestRomReplaceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", self.root))
        self.enterContext(patch.object(tracker.time, "sleep"))
        self.enterContext(patch.object(tracker.websocket, "create_connection",
                                       side_effect=AssertionError("unexpected real connection")))
        self.library = rom.TestLibrary(self.root)
        self.source = self.root / "My hack.smc"
        self.update = self.root / "My hack revision 2.smc"
        self.original = b"A" * 32768
        self.updated = b"B" * 65536
        self.source.write_bytes(self.original)
        self.update.write_bytes(self.updated)
        self.game = self.library.add(self.source)
        self.folder = "/Dev builds/ROM Tests"
        self.path = self.folder + "/" + self.game["filename"]
        self.sram = "/sd2snes/saves/" + PurePosixPath(self.path).stem + ".srm"
        self.progress = bytes(range(256)) * 8
        card = self.card = RenameCard()
        card.folders.update({"/Dev builds", self.folder, "/sd2snes", "/sd2snes/saves"})
        card.files.update({self.path: self.original, self.sram: self.progress})
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {"selected_platform": "FXPAK Pro", "rom_builder_usb_folder": "/Dev builds"}
        app.platform_var = Mock()
        app.platform_var.get.return_value = "FXPAK Pro"
        app.fxpak_settings = {}
        app.worker = None
        app._ensure_qusb2snes_running = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(card, "FXPAK Pro"))
        self.target = app._test_rom_target("FXPAK Pro")

    def replace(self):
        self.app._replace_console_test_rom(self.game, "FXPAK Pro", self.target, self.update)

    def assert_local(self, payload):
        library = rom.TestLibrary(self.root)
        game, = library.entries()
        for key in ("id", "filename", "title"):
            self.assertEqual(game[key], self.game[key])
        self.assertEqual(library.verified_path(game["id"]).read_bytes(), payload)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(self.update.read_bytes(), self.updated)
        return game

    def backups(self):
        return [p.read_bytes() for p in (self.root / "ROM Test Backups").rglob("*") if p.is_file()]

    def assert_refused(self):
        previous = self.card.files.copy()
        with self.assertRaises((OSError, ValueError, RuntimeError)):
            self.replace()
        for path, payload in previous.items():
            self.assertEqual(self.card.files[path], payload, path)
        self.assert_local(self.original)

    def test_replacement_backs_up_prior_rom_sram_and_states_without_writing_saves(self):
        self.card.active = "/sd2snes/menu.bin"
        self.card.folders.add("/sd2snes/states")
        stem = "/sd2snes/states/" + PurePosixPath(self.path).stem
        state = b"S" * 0x50000
        self.card.files.update({stem + "01.state": state, stem + "03.state": b"slot three",
                                stem + "other01.state": b"unrelated"})
        before = self.card.files.copy()
        self.replace()
        self.assert_local(self.updated)
        self.assertEqual(self.card.files[self.path], self.updated)
        for name, payload in before.items():
            if name != self.path:
                self.assertEqual(self.card.files[name], payload)
        saved = self.backups()
        for payload in (self.original, self.progress, state, b"slot three"):
            self.assertIn(payload, saved)
        self.assertNotIn(b"unrelated", saved)
        writes = [p for op, p in self.card.requests if op in {"PutFile", "Rename", "Remove"}]
        self.assertFalse(any(p.endswith((".srm", ".state")) for p in writes))
        self.assertNotIn(("PutFile", self.path), self.card.requests)
        self.assertTrue(self.app._connect_fxpak_for_launch.call_args.kwargs["require_unique"])
        self.assertTrue(self.card.closed)

    def test_renamed_copy_can_be_replaced_replayed_and_deleted_with_current_checksum(self):
        name = self.app._rename_console_test_rom(self.game, "FXPAK Pro", self.target, "New Name")
        self.library.rename(self.game["id"], "New Name")
        self.game, = self.library.entries()
        path = self.folder + "/" + name
        save = "/sd2snes/saves/" + PurePosixPath(path).stem + ".srm"
        latest = self.card.files[save] = b"L" * len(self.progress)
        self.replace()
        game = self.assert_local(self.updated)
        self.assertEqual(self.card.files[path], self.updated)
        self.assertNotIn(self.path, self.card.files)
        self.assertIn(latest, self.backups())
        self.card.requests.clear()
        self.assertEqual(self.app._run_fxpak_game_launch(game, "FXPAK Pro")["path"], path)
        self.assertIn(("Boot", path), self.card.requests)
        self.assertFalse(any(op == "PutFile" for op, _ in self.card.requests))
        self.assertTrue(self.app._remove_console_test_rom(game, "FXPAK Pro", self.target))
        self.assertNotIn(path, self.card.files)
        self.assertEqual(self.card.files[save], latest)
        self.assertEqual(self.card.files[self.sram], self.progress)

    def test_legacy_sram_beside_rom_is_backed_up_and_left_in_place(self):
        legacy = str(PurePosixPath(self.path).with_suffix(".srm"))
        self.card.files[legacy] = self.card.files.pop(self.sram)
        self.replace()
        self.assertEqual(self.card.files[legacy], self.progress)
        self.assertIn(self.progress, self.backups())
        self.assertEqual(self.card.files[self.path], self.updated)

    def test_second_replacement_uses_last_revision_and_latest_save(self):
        self.replace()
        self.game = self.assert_local(self.updated)
        previous = self.updated
        latest = self.card.files[self.sram] = b"L" * len(self.progress)
        self.updated = b"C" * len(previous)
        self.update.write_bytes(self.updated)
        self.replace()
        self.assert_local(self.updated)
        self.assertEqual(self.card.files[self.path], self.updated)
        self.assertEqual(self.card.files[self.sram], latest)
        backups = self.backups()
        self.assertIn(previous, backups)
        self.assertIn(latest, backups)

    def test_wrong_build_and_unconfirmed_menu_are_rejected_before_writing(self):
        for active in (self.path, "another.sfc", "No Info"):
            with self.subTest(active=active):
                self.card.active = active
                self.assert_refused()
        self.card.active = "menu.bin"
        self.card.files[self.path] = b"C" * len(self.original)
        self.assert_refused()
        self.assertFalse(any(op in {"PutFile", "Rename", "Remove"} for op, _ in self.card.requests))

    def test_changed_target_cannot_select_another_card(self):
        self.app.config["rom_builder_usb_folder"] = "/Elsewhere"
        self.assert_refused()
        self.app._connect_fxpak_for_launch.assert_not_called()

    def test_unreadable_save_folder_protects_original(self):
        self.card.replies["/sd2snes/saves"] = {"Error": "busy", "Results": []}
        self.assert_refused()

    def test_corrupt_staged_upload_keeps_original_rom_and_progress(self):
        self.card.corrupt_upload = True
        self.assert_refused()
        self.assertTrue(any(op == "PutFile" for op, _ in self.card.requests))
        self.assertNotIn(("Rename", self.path), self.card.requests)

    def test_ignored_upload_cannot_displace_original(self):
        self.card.send_binary = Mock()
        self.assert_refused()
        self.card.send_binary.assert_called()
        self.assertNotIn(("Rename", self.path), self.card.requests)

    def test_ignored_old_rom_rename_keeps_original(self):
        self.card.ignore_rom_rename = True
        self.assert_refused()
        self.assertIn(("Rename", self.path), self.card.requests)

    def test_ignored_promotion_restores_original_and_allows_retry(self):
        send = self.card.send
        ignored = []

        def ignore_first_promotion(payload):
            request = json.loads(payload)
            if request["Opcode"] == "Rename":
                src, basename = request["Operands"]
                if not ignored and basename == PurePosixPath(self.path).name and self.card.files[src] == self.updated:
                    ignored.append(src)
                    self.card.requests.append(("Rename", src))
                    return
            send(payload)

        self.card.send = ignore_first_promotion
        self.assert_refused()
        self.assertEqual(len(ignored), 1)
        self.assertIn(self.original, self.backups())
        self.replace()
        self.assert_local(self.updated)
        self.assertEqual(self.card.files[self.path], self.updated)
        self.assertEqual(self.card.files[self.sram], self.progress)

    def test_failed_promotion_and_failed_rollback_still_leave_recoverable_progress(self):
        send = self.card.send
        ignored = []

        def refuse_destination(payload):
            request = json.loads(payload)
            if request["Opcode"] == "Rename":
                src, basename = request["Operands"]
                if basename == PurePosixPath(self.path).name:
                    ignored.append(self.card.files[src])
                    self.card.requests.append(("Rename", src))
                    return
            send(payload)

        self.card.send = refuse_destination
        with self.assertRaises((OSError, RuntimeError)):
            self.replace()
        self.assertIn(self.updated, ignored)
        self.assertIn(self.original, ignored)
        self.assert_local(self.original)
        self.assertEqual(self.card.files[self.sram], self.progress)
        self.assertIn(self.original, self.backups())
        self.assertIn(self.progress, self.backups())
        # Reconnecting and choosing the same file must recover the position
        # between the two card renames instead of creating a second game.
        self.card.send = send
        self.replace()
        self.assertEqual(self.card.files[self.path], self.updated)
        self.assertEqual(self.card.files[self.sram], self.progress)
        self.assert_local(self.updated)

    def test_card_with_older_known_revision_can_be_updated_independently(self):
        self.replace()
        self.game = self.assert_local(self.updated)
        self.card.files[self.path] = self.original
        self.card.files[self.sram] = b"another card"
        self.replace()
        self.assertEqual(self.card.files[self.path], self.updated)
        self.assertEqual(self.card.files[self.sram], b"another card")
        self.assertIn(b"another card", self.backups())

    def test_creator_survives_replace_and_rename_and_old_reimport_is_separate(self):
        self.library.set_creator(self.game["id"], "  Tester   One ")
        self.game, = self.library.entries()
        self.replace()
        game = self.assert_local(self.updated)
        self.assertEqual(game["creator"], "Tester One")
        self.assertEqual(self.library.add(self.update), game)
        self.app._rename_console_test_rom(game, "FXPAK Pro", self.target, "After update")
        self.library.rename(game["id"], "After update")
        current = self.assert_local_after_rename(game["id"])
        original = self.library.add(self.source, creator="Original creator")
        self.assertNotEqual(original["id"], current["id"])
        self.assertEqual(self.library.verified_path(original["id"]).read_bytes(), self.original)
        self.assertEqual(self.library.verified_path(current["id"]).read_bytes(), self.updated)
        self.library.delete(original["id"])
        self.assertEqual(self.library.entries(), [current])

    def assert_local_after_rename(self, slot):
        game, = self.library.entries()
        self.assertEqual(game["title"], "After update")
        self.assertEqual(game["creator"], "Tester One")
        self.assertEqual(self.library.verified_path(slot).read_bytes(), self.updated)
        return game

    def test_failed_local_commit_rolls_back_console_copy(self):
        with patch.object(rom.TestLibrary, "_write_info", side_effect=OSError("disk full")):
            self.assert_refused()
        self.assertEqual(self.card.files[self.path], self.original)
        self.assertEqual(self.card.files[self.sram], self.progress)
        self.replace()
        self.assert_local(self.updated)

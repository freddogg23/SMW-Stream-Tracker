"""Exercise test ROM renames on a simulated FXPAK card, including SRAM and states."""
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom
from tests.test_rom_testing_fxpak_delete import RemovableCard


class RenameCard(RemovableCard):
    """Model USB2SNES file transfers and same-directory Rename with no reply."""

    def __init__(self):
        super().__init__()
        self.ignore_rom_rename = False
        self.corrupt_upload = False

    def send(self, payload):
        request = json.loads(payload)
        op, args = request["Opcode"], request.get("Operands", [])
        if op == "PutFile":
            path, size = args
            assert path.casefold() not in {key.casefold() for key in self.files}
            self.upload_size = int(size, 16)
        super().send(payload)
        if op == "GetFile":
            data = self.files[args[0]]
            header = json.dumps({"Results": [format(len(data), "x")]})
            self.readback = iter([header] + [data[i:i + 1024] for i in range(0, len(data), 1024)])
        elif op == "Rename":
            path, basename = args
            assert "/" not in basename and "\\" not in basename
            target = str(PurePosixPath(path).with_name(basename))
            assert target.casefold() not in {key.casefold() for key in self.files}
            if not (self.ignore_rom_rename and path.endswith(".smc")):
                self.files[target] = self.files.pop(path)

    def send_binary(self, chunk):
        assert 0 < len(chunk) <= 1024
        super().send_binary(bytes(len(chunk)) if self.corrupt_upload else chunk)
        assert len(self.files[self.requests[-1][1]]) <= self.upload_size


class FxpakTestRomRenameTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", root))
        self.enterContext(patch.object(tracker.time, "sleep"))
        self.enterContext(patch.object(tracker.websocket, "create_connection",
                                       side_effect=AssertionError("unexpected real connection")))
        self.library = rom.TestLibrary(root)
        self.source = root / "Test build.smc"
        self.data = b"A" * 32768
        self.source.write_bytes(self.data)
        self.game = self.library.add(self.source)
        self.folder = "/Dev builds/ROM Tests"
        self.old = self.folder + "/" + self.game["filename"]
        self.suffix = f" [T-{self.game['id'][:10]}].smc"
        self.new = self.folder + "/New Name" + self.suffix
        self.old_save = "/sd2snes/saves/" + Path(self.old).stem + ".srm"
        self.new_save = "/sd2snes/saves/" + Path(self.new).stem + ".srm"
        self.save = bytes(range(256)) * 8
        card = self.card = RenameCard()
        card.folders.update({"/Dev builds", self.folder, "/sd2snes", "/sd2snes/saves"})
        card.files.update({self.old: self.data, self.old_save: self.save})
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {"selected_platform": "FXPAK Pro", "rom_builder_usb_folder": "/Dev builds"}
        app.platform_var = Mock()
        app.platform_var.get.return_value = "FXPAK Pro"
        app.fxpak_settings = {}
        app.worker = None
        app._ensure_qusb2snes_running = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(card, "FXPAK Pro"))
        self.target = app._test_rom_target("FXPAK Pro")

    def rename(self, title="New Name"):
        return self.app._rename_console_test_rom(self.game, "FXPAK Pro", self.target, title)

    def assert_refused(self):
        before = self.card.files.copy()
        with self.assertRaises(RuntimeError):
            self.rename()
        self.assertEqual(self.card.files, before)

    def test_verifies_sram_and_numbered_states_before_renaming_rom(self):
        self.card.folders.add("/sd2snes/states")
        old = "/sd2snes/states/" + Path(self.old).stem
        new = "/sd2snes/states/" + Path(self.new).stem
        states = {"01.state": b"S" * 0x50000, "03.state": b"slot three"}
        self.card.files.update({old + name: data for name, data in states.items()})
        self.card.files[old + "other01.state"] = b"another game"
        expected = self.card.files.copy()
        expected[self.new] = expected.pop(self.old)
        expected[self.new_save] = self.save
        expected.update({new + name: data for name, data in states.items()})
        self.assertEqual(self.rename(), Path(self.new).name)
        self.assertEqual(self.card.files, expected)
        self.assertTrue(self.app._connect_fxpak_for_launch.call_args.kwargs["require_unique"])
        self.assertTrue(self.card.closed)
        ops = self.card.requests
        before = ops[:ops.index(("Rename", self.old))]
        self.assertIn(("List", "/sd2snes"), before)
        for path in (self.old, self.new_save, new + "01.state", new + "03.state"):
            self.assertIn(("GetFile", path), before)
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(self.library.verified_path(self.game["id"]).read_bytes(), self.data)

    def test_no_save_yet_does_not_require_a_states_folder(self):
        del self.card.files[self.old_save]
        self.assertEqual(self.rename(), Path(self.new).name)
        self.assertEqual(self.card.files[self.new], self.data)
        self.assertNotIn(self.new_save, self.card.files)

    def test_legacy_sram_next_to_rom_survives_rename(self):
        old = str(PurePosixPath(self.old).with_suffix(".srm"))
        new = str(PurePosixPath(self.new).with_suffix(".srm"))
        self.card.files[old] = self.card.files.pop(self.old_save)
        self.assertEqual(self.rename(), Path(self.new).name)
        self.assertEqual(self.card.files[old], self.save)
        self.assertEqual(self.card.files.get(self.new_save, self.card.files.get(new)), self.save)

    def test_failure_to_make_pc_backup_stops_before_card_writes(self):
        with patch.object(self.app, "_write_verified_save_copy", side_effect=RuntimeError("no space")):
            self.assert_refused()
        self.assertFalse(any(op in {"PutFile", "Rename"} for op, _ in self.card.requests))

    def test_rejects_missing_rom_and_oversize_utf8_path_without_writing(self):
        with self.assertRaises(ValueError):
            self.rename("界" * 100)
        del self.card.files[self.old]
        self.assert_refused()
        self.assertFalse(any(op in {"PutFile", "Rename"} for op, _ in self.card.requests))

    def test_second_rename_uses_latest_save_and_play_and_delete_follow_the_name(self):
        self.assertEqual(self.rename(), Path(self.new).name)
        self.library.rename(self.game["id"], "New Name")
        self.game = self.library.entries()[0]
        latest = b"B" * len(self.save)
        self.card.files[self.new_save] = latest
        final = self.folder + "/Final Name" + self.suffix
        final_save = "/sd2snes/saves/" + Path(final).stem + ".srm"
        self.assertEqual(self.rename("Final Name"), Path(final).name)
        self.library.rename(self.game["id"], "Final Name")
        self.game = self.library.entries()[0]
        self.assertNotIn(self.old, self.card.files)
        self.assertNotIn(self.new, self.card.files)
        self.assertEqual(self.card.files[final_save], latest)
        self.card.requests.clear()
        self.assertEqual(self.app._run_fxpak_game_launch(self.game, "FXPAK Pro")["path"], final)
        self.assertIn(("Boot", final), self.card.requests)
        self.assertFalse(any(op == "PutFile" for op, _ in self.card.requests))
        self.assertTrue(self.app._remove_console_test_rom(self.game, "FXPAK Pro", self.target))
        self.assertNotIn(final, self.card.files)
        self.assertEqual(self.card.files[final_save], latest)
        self.assertEqual(self.card.files[self.new_save], latest)
        self.assertEqual(self.card.files[self.old_save], self.save)

    def test_loaded_game_or_wrong_build_refuses_rename(self):
        for active in (self.old, self.game["filename"].upper(), "No Info", "another.sfc"):
            with self.subTest(active=active):
                self.card.active = active
                self.assert_refused()
        self.card.active = "menu.bin"
        self.card.files[self.old] = b"B" * len(self.data)
        self.assert_refused()

    def test_full_menu_path_is_recognized(self):
        self.card.active = "/sd2snes/menu.bin"
        self.assertEqual(self.rename(), Path(self.new).name)
        self.assertEqual(self.card.files[self.new_save], self.save)

    def test_late_save_during_transfer_keeps_latest_progress_with_old_rom(self):
        send = self.card.send
        def save_during_copy(request):
            send(request)
            if self.card.requests[-1][0] == "Rename" and self.new_save in self.card.files:
                self.card.files[self.old_save] = b"latest"
        self.card.send = save_during_copy
        with self.assertRaisesRegex(RuntimeError, "original save changed"):
            self.rename()
        self.assertEqual(self.card.files[self.old_save], b"latest")
        self.assertEqual(self.card.files[self.old], self.data)
        self.assertNotIn(self.new, self.card.files)

    def test_conflicting_rom_or_save_is_never_replaced(self):
        for path in (self.new, self.new_save):
            with self.subTest(path=path):
                self.card.files[path] = b"someone else's data"
                self.assert_refused()
                del self.card.files[path]

    def test_changed_target_or_failed_save_listing_stops_rename(self):
        self.app.config["rom_builder_usb_folder"] = "/Other"
        self.assert_refused()
        self.app._connect_fxpak_for_launch.assert_not_called()
        self.app.config["rom_builder_usb_folder"] = "/Dev builds"
        self.card.replies["/sd2snes/saves"] = {"Error": "busy", "Results": []}
        self.assert_refused()

    def test_corrupt_transfer_cannot_orphan_original_save(self):
        self.card.corrupt_upload = True
        with self.assertRaises(RuntimeError):
            self.rename()
        self.assertEqual(self.card.files[self.old], self.data)
        self.assertEqual(self.card.files[self.old_save], self.save)
        self.assertNotIn(self.new, self.card.files)

    def test_unconfirmed_rename_keeps_original_and_retry_reuses_verified_save(self):
        self.card.ignore_rom_rename = True
        with self.assertRaises(RuntimeError):
            self.rename()
        self.assertEqual(self.card.files[self.old], self.data)
        self.assertEqual(self.card.files[self.old_save], self.save)
        self.card.ignore_rom_rename = False
        self.assertEqual(self.rename(), Path(self.new).name)
        self.assertEqual(self.card.files[self.new_save], self.save)

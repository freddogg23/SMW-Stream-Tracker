"""Check test-build removal with a simulated FXPAK Pro and no external connections."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom
from tests.test_rom_testing import ReadableCard


class RemovableCard(ReadableCard):
    def __init__(self):
        super().__init__()
        self.active = "menu.bin"
        self.ignore_remove = False
        self.closed = False

    def send(self, payload):
        super().send(payload)
        op, path = self.requests[-1]
        if op == "Remove" and not self.ignore_remove:
            del self.files[path]

    def recv(self):
        if self.requests[-1][0] == "Info":
            return json.dumps({"Results": ["FXPAK Pro", self.active]})
        return super().recv()

    def close(self):
        self.closed = True


class FxpakTestRomDeletionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", root))
        self.enterContext(patch.object(tracker.websocket, "create_connection",
                                       side_effect=AssertionError("unexpected real connection")))
        self.library = rom.TestLibrary(root)
        self.source = root / "My Hack.smc"
        self.data = b"A" * 32768
        self.source.write_bytes(self.data)
        self.game = self.library.add(self.source)
        self.folder = "/Dev builds/ROM Tests"
        self.path = self.folder + "/" + self.game["filename"]
        card = self.card = RemovableCard()
        card.folders.update({"/Dev builds", self.folder, "/sd2snes", "/sd2snes/saves"})
        card.files.update({
            self.folder + "/SMWTest-00000000000000000000.smc": b"other build",
            "/Dev builds/" + self.game["filename"]: self.data,
            "/sd2snes/saves/" + Path(self.game["filename"]).stem + ".srm": b"save",
        })
        self.protected = card.files.copy()
        card.files[self.path] = self.data
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = {"selected_platform": "FXPAK Pro", "rom_builder_usb_folder": "/Dev builds"}
        app.platform_var = Mock()
        app.platform_var.get.return_value = "FXPAK Pro"
        app.fxpak_settings = {}
        app.worker = None
        app._ensure_qusb2snes_running = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(card, "FXPAK Pro"))
        self.target = app._test_rom_target("FXPAK Pro")

    def remove(self):
        return self.app._remove_console_test_rom(self.game, "FXPAK Pro", self.target)

    def tearDown(self):
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(self.library.verified_path(self.game["id"]).read_bytes(), self.data)
        self.assertEqual({p: v for p, v in self.card.files.items() if p != self.path}, self.protected)
        for op, path in self.card.requests:
            self.assertIn(op, {"List", "GetFile", "Info", "Remove"})
            if op in {"GetFile", "Remove"}:
                self.assertEqual(path, self.path)

    def assert_no_remove(self):
        self.assertNotIn("Remove", [op for op, _ in self.card.requests])

    def test_removes_only_matching_copy_and_verifies_absence(self):
        self.assertIs(self.remove(), True)
        self.assertNotIn(self.path, self.card.files)
        self.assertTrue(self.card.closed)
        self.assertTrue(self.app._connect_fxpak_for_launch.call_args.kwargs["require_unique"])
        requests = self.card.requests
        self.assertEqual(requests.count(("Remove", self.path)), 1)
        index = requests.index(("Remove", self.path))
        self.assertIn(("GetFile", self.path), requests[:index])
        self.assertIn(("Info", ""), requests[index + 1:])
        self.assertIn(("List", self.folder), requests[index + 1:])

    def test_already_absent_does_not_delete_same_file_in_another_folder(self):
        del self.card.files[self.path]
        self.assertIs(self.remove(), False)
        self.assert_no_remove()
        self.assertIn(("List", self.folder), self.card.requests)

    def test_loaded_rom_is_protected_even_when_info_only_reports_basename(self):
        for active in (self.path, self.game["filename"].upper()):
            with self.subTest(active=active):
                self.card.active = active
                with self.assertRaises(RuntimeError):
                    self.remove()
                self.assert_no_remove()
                self.assertTrue(self.card.closed)

    def test_same_name_and_size_with_different_bytes_are_protected(self):
        self.card.files[self.path] = b"B" * len(self.data)
        with self.assertRaises(RuntimeError):
            self.remove()
        self.assert_no_remove()
        self.assertTrue(self.card.closed)

    def test_selection_change_after_confirmation_blocks_removal(self):
        self.app.config["rom_builder_usb_folder"] = "/Other"
        with self.assertRaises(RuntimeError):
            self.remove()
        self.assert_no_remove()

    def test_ambiguous_connection_cannot_fall_back_to_first_device(self):
        self.app._connect_fxpak_for_launch.side_effect = RuntimeError("ambiguous device")
        with self.assertRaises(RuntimeError):
            self.remove()
        self.assertTrue(self.app._connect_fxpak_for_launch.call_args.kwargs["require_unique"])
        self.assertEqual(self.card.requests, [])

    def test_listing_failure_is_not_proof_of_absence(self):
        self.card.replies[self.folder] = {"Error": "card busy", "Results": []}
        with self.assertRaises(RuntimeError):
            self.remove()
        self.assert_no_remove()

    def test_ignored_remove_is_an_error_even_if_info_succeeds(self):
        self.card.ignore_remove = True
        with self.assertRaises(RuntimeError):
            self.remove()
        self.assertIn(self.path, self.card.files)
        self.assertEqual(self.card.requests.count(("Remove", self.path)), 1)
        self.assertTrue(self.card.closed)

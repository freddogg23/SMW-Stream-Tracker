"""FXPAK missing-only uploads and Play against a disposable QUsb2Snes bridge."""
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


ROM = "/All_Hacks/M/My Hack.sfc"
OLD = "/All_Hacks/Other/Old Name.smc"


class Card:
    def __init__(self):
        self.requests = []
        self.files = {ROM: b"original"}
        self.folders = {"/All_Hacks", "/All_Hacks/M"}
        self.replies = {}

    def close(self):
        pass

    def send(self, payload):
        request = json.loads(payload)
        op, path = request["Opcode"], request.get("Operands", [""])[0]
        self.requests.append((op, path))
        if op == "MakeDir":
            self.folders.add(path)
        elif op == "PutFile":
            self.files[path] = b""

    def send_binary(self, chunk):
        op, path = self.requests[-1]
        assert op == "PutFile"
        self.files[path] += chunk

    def recv(self):
        op, folder = self.requests[-1]
        if op == "Info":
            return json.dumps({"Results": ["FXPAK Pro"]})
        assert op == "List"
        if folder in self.replies:
            return json.dumps(self.replies[folder])
        results = []
        for kind, paths in (("0", self.folders), ("1", self.files)):
            for path in paths:
                name = PurePosixPath(path)
                if str(name.parent) == folder:
                    results.extend((kind, name.name))
        return json.dumps({"Results": results or None})


class FxpakUsbInventoryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tracker.time, "sleep"))
        self.source = Path(self.enterContext(TemporaryDirectory())) / "My Hack.sfc"
        self.source.write_bytes(b"new")
        self.card = Card()
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        self.game = {"title": "My Hack", "smwc_id": "11"}
        app.hack_catalog = [self.game]
        app.config = {"fxpak_rom_mappings": {"smwc:11": OLD}}
        app.fxpak_settings = {}
        app._ensure_qusb2snes_running = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(self.card, "FXPAK Pro"))

    def play(self):
        return self.app._run_fxpak_game_launch(self.game, "FXPAK Pro")["path"]

    def test_bad_listing_never_permits_a_write_or_caches_absence(self):
        for reply in ({}, {"Error": "busy"}, {"Error": "busy", "Results": []},
                      {"Results": ["1"]}, {"Results": ["1", None]}, {"Results": [{}]}):
            with self.subTest(reply=reply):
                card = Card()
                card.replies["/All_Hacks/M"] = reply
                with self.assertRaises(RuntimeError):
                    self.app._upload_rom_to_fxpak_usb(card, self.source, ROM)
                self.assertTrue(all(op == "List" for op, path in card.requests))
                card.replies.clear()
                self.assertEqual(self.app._upload_rom_to_fxpak_usb(card, self.source, ROM), "already_on_usb")
                self.assertEqual(card.files, {ROM: b"original"})

    def test_bad_parent_listing_does_not_create_folders(self):
        self.card.replies["/"] = {"Error": "card unavailable"}
        with self.assertRaises(RuntimeError):
            self.app._upload_rom_to_fxpak_usb(self.card, self.source, ROM)
        self.assertEqual(self.card.requests, [("List", "/")])

    def test_new_folder_must_be_listed_before_put(self):
        self.card.folders.remove("/All_Hacks/M")
        self.card.files.clear()
        self.card.replies["/All_Hacks/M"] = {"Error": "cannot open"}
        with self.assertRaises(RuntimeError):
            self.app._upload_rom_to_fxpak_usb(self.card, self.source, ROM)
        self.assertEqual(self.card.requests[-2:], [("MakeDir", "/All_Hacks/M"), ("List", "/All_Hacks/M")])
        self.assertFalse(self.card.files)

    def test_confirmed_empty_new_folder_accepts_upload_once(self):
        self.card.files.clear()
        self.card.folders.clear()
        for expected in ("uploaded", "already_on_usb"):
            self.assertEqual(self.app._upload_rom_to_fxpak_usb(self.card, self.source, ROM), expected)
        self.assertEqual(self.card.files, {ROM: b"new"})
        self.assertEqual(self.card.requests.count(("PutFile", ROM)), 1)

    def test_stale_mapping_boots_only_verified_new_filename(self):
        self.assertEqual(self.play(), ROM)
        self.assertEqual(self.card.requests, [
            ("List", "/All_Hacks/Other"), ("List", "/All_Hacks/M"), ("Boot", ROM)
        ])

    def test_existing_custom_mapping_uses_actual_case_and_takes_priority(self):
        custom = "/All_Hacks/Other/Old Name.SMC"
        self.card.files[custom] = b"custom"
        self.app.fxpak_settings = {"PythonPath": __file__, "LauncherScriptPath": __file__}
        self.app._run_installed_fxpak_launcher = Mock(side_effect=AssertionError("unchecked Boot"))
        self.assertEqual(self.play(), custom)
        self.assertEqual(self.card.requests, [("List", "/All_Hacks/Other"), ("Boot", custom)])

    def test_missing_mapped_file_and_similar_title_do_not_boot(self):
        self.card.files = {"/All_Hacks/M/My Hack 2.sfc": b"sequel"}
        with self.assertRaises(FileNotFoundError):
            self.play()
        self.assertTrue(all(op == "List" for op, _ in self.card.requests))

    def test_failed_lookup_is_not_permission_to_upload_an_alias(self):
        self.game.update(title="My Hack 🎮", local_rom_path=str(self.source))
        self.card.replies["/All_Hacks/M"] = {"Error": "busy"}
        with self.assertRaises(RuntimeError):
            self.play()
        self.assertTrue(all(op == "List" for op, _ in self.card.requests))
        self.assertEqual(self.card.files, {ROM: b"original"})

    def test_missing_alias_still_repairs_and_boots_after_successful_list(self):
        self.game.update(title="My Hack 🎮", local_rom_path=str(self.source))
        alias = "/All_Hacks/M/My Hack Video Game.sfc"
        self.assertEqual(self.play(), alias)
        self.assertEqual(self.card.files, {ROM: b"original", alias: b"new"})
        self.assertEqual(self.card.requests[-1], ("Boot", alias))

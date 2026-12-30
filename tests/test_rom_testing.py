"""Exercise the test library and all three launchers without touching real games or hardware."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_rom_testing as rom
from tests import test_mister_launch_safety as mister
from tests.test_fxpak_usb_inventory import Card


class ReadableCard(Card):
    def send(self, payload):
        super().send(payload)
        op, path = self.requests[-1]
        if op == "GetFile":
            data = self.files[path]
            self.readback = iter([json.dumps({"Results": [format(len(data), "x")]}),
                                  data[:91], data[91:]])

    def recv(self):
        return next(self.readback) if self.requests[-1][0] == "GetFile" else super().recv()


class RomTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", self.root))
        self.library = rom.TestLibrary(self.root)
        self.source = self.root / "My Game.SMC"
        self.data = b"X" * 32768
        self.source.write_bytes(self.data)
        self.game = self.library.add(self.source)
        self.local = Path(self.game["local_rom_path"])
        self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        self.app.fxpak_settings = {}
        self.app.config = {}
        self.app.hack_catalog = []

    def test_reimport_reuses_same_build_but_isolates_revisions(self):
        second = self.root / "Different.sfc"
        second.write_bytes(self.data)
        self.assertEqual(self.library.add(second), self.game)
        self.source.write_bytes(b"Y" * len(self.data))
        new = self.library.add(self.source)
        self.assertNotEqual(new["filename"], self.game["filename"])
        self.assertEqual(self.local.read_bytes(), self.data)
        self.assertEqual(len(self.library.entries()), 2)
        self.assertEqual(self.library.verified_path(new["id"]).read_bytes(), self.source.read_bytes())

    def test_rename_survives_reopen_and_delete_preserves_saves_and_original(self):
        save = self.local.with_suffix(".srm")
        save.write_bytes(b"save")
        self.library.rename(self.game["id"], "Demo 2")
        library = rom.TestLibrary(self.root)
        for observed in (self.local.stem, "/console/" + self.local.name.upper()):
            self.assertEqual(library.find(observed)["title"], "Demo 2")
        self.assertIsNone(library.find("Demo 2.smc"))
        self.assertEqual(library.add(self.source)["title"], "Demo 2")
        library.delete(self.game["id"])
        self.assertFalse(self.local.exists())
        self.assertEqual(library.entries(), [])
        self.assertEqual(save.read_bytes(), b"save")
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_rejects_bad_input_and_changed_or_missing_managed_copy(self):
        for name, data in (("empty.smc", b""), ("patch.bps", b"patch")):
            path = self.root / name
            path.write_bytes(data)
            with self.assertRaises(ValueError):
                self.library.add(path)
        with self.assertRaises(ValueError):
            self.library.rename(self.game["id"], "   ")
        self.local.write_bytes(b"Y" * len(self.data))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.app._resolve_local_rom_path(self.game, "RetroArch")
        self.local.unlink()
        self.assertIsNone(self.library.find(self.local))
        self.assertEqual(self.library.add(self.source)["id"], self.game["id"])

    def test_console_alias_requires_a_unique_build_tag_and_safe_filename(self):
        name = rom.console_filename(self.local.name, "Stage 2.smc")
        expected = f'Stage 2 [T-{self.game["id"][:10]}].smc'
        self.assertEqual(name, expected)
        self.library.rename(self.game["id"], "Stage 2")
        for observed in ("/All/ROM Tests/" + name.upper(), Path(name).stem):
            self.assertEqual(self.library.find(observed)["title"], "Stage 2")
        self.assertIsNone(self.library.find("Stage 2.smc"))
        self.assertEqual(rom.resolve_console_path(self.local, [name]), self.local.with_name(name))
        with self.assertRaises(RuntimeError):
            rom.resolve_console_path(self.local, [name, self.local.name])
        for unsafe in ("../stage", "Stage/2", "Stage:2", r"..\Stage", "?", "file."):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                rom.console_filename(self.local.name, unsafe)
        extra = self.local.with_name(self.local.stem[:-10] + "0123456789.json")
        extra.write_text("{}")
        self.assertIsNone(self.library.find(name))

    def test_malformed_record_cannot_hide_the_other_build(self):
        path = self.local.with_suffix(".json")
        info = json.loads(path.read_text(encoding="utf-8"))
        info["added_at"] = "not a date"
        path.write_text(json.dumps(info), encoding="utf-8")
        self.source.write_bytes(b"another")
        new = self.library.add(self.source)
        self.assertEqual(self.library.entries(), [new])

    def test_retroarch_uses_exact_build_in_existing_window(self):
        exe, core = self.root / "retroarch.exe", self.root / "cores" / "bsnes_mercury_performance_libretro.dll"
        core.parent.mkdir()
        exe.write_bytes(b"fixture")
        core.write_bytes(b"fixture")
        app = self.app
        app.config.update(retroarch_executable_path=str(exe), retroarch_core_path=str(core))
        app._load_retroarch_content_in_place = Mock(return_value=(True, True))
        app._retroarch_normal_speed_process = Mock()
        app._retroarch_normal_speed_process.poll.return_value = None
        app._retroarch_normal_speed_process.args = [str(exe), "--config=temp.cfg", "-L", str(core), "Old.sfc"]
        with patch.object(tracker.subprocess, "Popen") as popen:
            result = app._run_fxpak_game_launch(self.game, "RetroArch")
        popen.assert_not_called()
        self.assertEqual(Path(result["path"]), self.local)

    @patch.object(tracker.time, "sleep")
    def test_fxpak_upload_once_verify_replay_and_stop_on_mismatch(self, _sleep):
        card = ReadableCard()
        app = self.app
        app._ensure_qusb2snes_running = Mock()
        app._connect_fxpak_for_launch = Mock(return_value=(card, "FXPAK Pro"))
        path = "/All_Hacks/ROM Tests/" + self.local.name
        for _ in range(2):
            self.assertEqual(app._run_fxpak_game_launch(self.game, "FXPAK Pro")["path"], path)
        self.assertEqual(card.files[path], self.data)
        self.assertEqual(card.requests.count(("PutFile", path)), 1)
        self.assertIn(("GetFile", path), card.requests)
        card.files[path] = b"Y" * len(self.data)
        with self.assertRaisesRegex(RuntimeError, "differs"):
            app._run_fxpak_game_launch(self.game, "FXPAK Pro")
        self.assertEqual(card.requests.count(("Boot", path)), 2)

    @patch.object(tracker.time, "sleep")
    def test_fxpak_refuses_ambiguous_or_missing_target(self, _sleep):
        with patch.object(tracker.websocket, "create_connection") as connect:
            for devices, preferred, expected in (
                (["FXPAK Pro A", "FXPAK Pro B"], "", None),
                (["FXPAK Pro", "FXPAK Pro"], "FXPAK Pro", None),
                (["FXPAK Pro B"], "FXPAK Pro A", None),
                (["RetroArch"], "", None),
                (["COM3"], "", "COM3"),
                (["FXPAK Pro A", "FXPAK Pro B"], "FXPAK Pro A", "FXPAK Pro A"),
            ):
                sock = connect.return_value = Mock()
                sock.recv.side_effect = [json.dumps({"Results": devices}), '{"Results":["FXPAK"]}']
                def attach():
                    return self.app._connect_fxpak_for_launch("local", preferred, "FXPAK Pro", require_unique=True)
                if expected:
                    self.assertEqual(attach()[1], expected)
                else:
                    with self.assertRaises(RuntimeError):
                        attach()
                    sock.close.assert_called_once()
                    self.assertNotIn("Attach", str(sock.send.call_args_list))

    def test_mister_dedicated_upload_verify_repeat_and_refuse_different_bytes(self):
        fixture = mister.MisterLaunchSafetyTests()
        fixture.setUp()
        app = fixture.app
        del app._resolve_local_rom_path, app._upload_rom_to_mister_sd
        app.config["mister_rom_root"] = "/media/fat/games/SNES/Tracker"
        app._mister_rom_on_card = Mock(side_effect=AssertionError("unexpected title lookup"))
        inventory = {}
        app._mister_sftp_rom_inventory = Mock(return_value=inventory)
        fixture.sftp.stat.return_value.st_size = len(self.data)
        app._mister_remote_file_sha256 = Mock(return_value=self.game["id"])
        path = "/media/fat/games/SNES/Tracker/ROM Tests/" + self.local.name
        self.assertEqual(app._run_mister_game_launch(self.game)["path"], path)
        self.assertEqual(fixture.sftp.rename.call_args.args[1], path)
        app._mister_remote_file_sha256.side_effect = OSError("older MiSTer")
        app._mister_sftp_read = Mock(return_value=self.data)
        self.assertEqual(app._run_mister_game_launch(self.game)["path"], path)
        app._mister_sftp_read.return_value = b"Y" * len(self.data)
        with self.assertRaisesRegex(RuntimeError, "differs"):
            app._run_mister_game_launch(self.game)
        fixture.sftp.put.assert_called_once()
        self.assertEqual(fixture.client.exec_command.call_count, 2)

    def test_test_launch_reports_failure_and_never_replaces_regular_mappings(self):
        app = self.app
        app.game_library_dialog = None
        app.status_var = Mock()
        app.worker = Mock()
        app.root = Mock()
        app.platform_var = Mock()
        app.platform_var.get.return_value = "RetroArch"
        app._show_localized_info = Mock()
        app._finish_hot_potato_launch = Mock()
        app._remember_last_launched_hack = Mock()
        app._finish_catalog_game_launch(self.game, None, "device unavailable")
        self.assertFalse(app.game_library_launching)
        self.assertIn("device unavailable", app.status_var.set.call_args.args[0])
        app.worker.notify_catalog_launch.assert_not_called()
        result = dict(device="RetroArch", path=str(self.local))
        app._finish_catalog_game_launch(self.game, result, None)
        app.worker.notify_catalog_launch.assert_called_once_with(self.game, str(self.local))
        app._remember_last_launched_hack.assert_not_called()
        self.assertEqual(app.config, {})


class TestTabChangeTests(unittest.TestCase):
    """Run the confirmation and completion handlers without connecting to a console."""

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        library = rom.TestLibrary(root)
        self.source = root / "Test.sfc"
        self.source.write_bytes(b"fixture")
        self.game = library.add(self.source)
        self.error = self.enterContext(patch.object(rom.messagebox, "showerror"))
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(selected_platform="MiSTer", active_mister_profile="Nano", mister_host="device.invalid")
        app.root = Mock()
        app.status_var = Mock()
        app.game_library_launching = False
        app.mister_session_credentials_confirmed = True
        app.platform_var = Mock()
        app.platform_var.get.side_effect = lambda: app.config["selected_platform"]
        app._ask_localized_yes_no = Mock(return_value=True)
        app._ask_stream_desk_string = Mock(return_value="New Name")
        self.filename = f'New Name [T-{self.game["id"][:10]}].sfc'
        app._rename_console_test_rom = Mock(return_value=self.filename)
        self.update = root / "Test revision 2.SMC"
        self.update.write_bytes(b"next fixture")
        self.choose = self.enterContext(patch.object(rom.filedialog, "askopenfilename", return_value=str(self.update)))
        app._replace_console_test_rom = Mock(return_value=dict(self.game, file_size=self.update.stat().st_size))
        app._remove_console_test_rom = Mock(return_value=True)
        tab = self.tab = rom.TestTab.__new__(rom.TestTab)
        tab.app, tab.library, tab.platform = app, library, app.platform_var
        tab.parent = Mock()
        tab.tr = str
        tab.status = Mock()
        tab.records = {self.game["id"]: self.game}
        tab.sort_column, tab.descending = "creator", False
        tab.sort_labels = {"creator": "Creator", "added": "Date Added", "title": "Display name"}
        tab.selected = Mock(return_value=self.game)
        tab.update_buttons = Mock()
        tab.refresh = Mock()
        self.jobs = []
        app.root.after.side_effect = lambda ms, fn: self.jobs.append(fn)

    def finish(self):
        # Run scheduled completions on the test thread, as Tk would.
        for _ in range(200):
            if not self.jobs:
                break
            threading.Event().wait(0.005)
            self.jobs.pop(0)()
        self.assertFalse(self.app.game_library_launching)
        self.assertFalse(self.app.test_rom_removing)
        self.assertTrue(self.source.exists())

    def test_cancel_names_the_console_and_keeps_both_copies(self):
        self.app._ask_localized_yes_no.return_value = False
        self.tab.delete()
        prompt = self.app._ask_localized_yes_no.call_args.args[1]
        self.assertIn("Nano", prompt)
        self.assertIn("device.invalid", prompt)
        self.assertIn(self.game["id"][:10], prompt)
        self.app._remove_console_test_rom.assert_not_called()
        self.assertEqual(self.tab.library.entries(), [self.game])

    def test_connection_error_retains_copy_and_retry_finishes_after_tab_closed(self):
        self.app._remove_console_test_rom.side_effect = [TimeoutError("offline"), True]
        self.tab.delete()
        self.finish()
        self.error.assert_called_once()
        self.assertEqual(self.tab.library.entries(), [self.game])
        self.tab.parent.winfo_exists.return_value = False
        self.tab._change_with_console(self.game, "MiSTer", self.app._test_rom_target("MiSTer"), "Nano", None)
        self.finish()
        self.assertFalse(self.tab.library.entries())

    def test_awaits_fxpak_verification_before_local_delete_and_blocks_repeat(self):
        ready = threading.Event()
        self.app.config["selected_platform"] = "FXPAK Pro"
        def verify(*_args):
            if not ready.wait(2):
                raise TimeoutError()
            return False  # Verified that this build was already absent.
        self.app._remove_console_test_rom.side_effect = verify
        self.tab.delete()
        self.tab.delete()
        self.assertEqual(self.tab.library.entries(), [self.game])
        ready.set()
        self.finish()
        self.app._remove_console_test_rom.assert_called_once()
        self.assertFalse(self.tab.library.entries())
        self.assertIn("No test copy", self.app.status_var.set.call_args.args[0])

    def test_retroarch_does_not_contact_hardware(self):
        self.app.config["selected_platform"] = "RetroArch"
        self.tab.delete()
        self.app._remove_console_test_rom.assert_not_called()
        self.assertEqual(self.tab.library.entries(), [])
        self.assertTrue(self.source.exists())

    def test_rename_confirmation_shows_exact_device_filename_and_save_instructions(self):
        self.app._ask_localized_yes_no.return_value = False
        self.tab.rename()
        prompt = self.app._ask_localized_yes_no.call_args.args[1]
        for value in ("Nano", "device.invalid", self.filename, "console menu", "backed up"):
            self.assertIn(value, prompt)
        self.app._rename_console_test_rom.assert_not_called()
        self.assertEqual(self.tab.library.entries(), [self.game])

    def test_cancelled_or_invalid_name_never_reaches_device(self):
        self.app._ask_stream_desk_string.side_effect = [None, "    "]
        self.tab.rename()
        self.tab.rename()
        self.app._ask_localized_yes_no.assert_not_called()
        self.app._rename_console_test_rom.assert_not_called()
        self.error.assert_called_once()
        self.assertEqual(self.tab.library.entries(), [self.game])

    def test_rename_requires_confirmed_credentials_and_same_target(self):
        self.app.mister_session_credentials_confirmed = False
        self.app._prompt_mister_password = Mock(return_value=False)
        self.tab.rename()
        self.app._prompt_mister_password.assert_called_once()
        self.app.mister_session_credentials_confirmed = True

        def switch_console(*args, **kwargs):
            self.app.config["active_mister_profile"] = "Other"
            return True

        self.app._ask_localized_yes_no.side_effect = switch_console
        self.tab.rename()
        self.error.assert_called_once()
        self.app._rename_console_test_rom.assert_not_called()
        self.assertEqual(self.tab.library.entries(), [self.game])

    def test_rename_failure_preserves_name_and_can_retry(self):
        target = self.app._test_rom_target("MiSTer")
        self.app._rename_console_test_rom.side_effect = [TimeoutError("offline"), self.filename]
        self.tab.rename()
        self.finish()
        self.error.assert_called_once()
        self.assertIn("offline", self.app.status_var.set.call_args.args[0])
        self.assertEqual(self.tab.library.entries(), [self.game])
        self.tab.rename()
        self.finish()
        self.app._rename_console_test_rom.assert_called_with(self.game, "MiSTer", target, "New Name")
        self.assertEqual(self.tab.library.entries()[0]["title"], "New Name")
        self.assertIn(self.filename, self.tab.status.set.call_args.args[0])

    def test_fxpak_rename_waits_for_verified_console_result_and_blocks_other_actions(self):
        self.app.config["selected_platform"] = "FXPAK Pro"
        ready = threading.Event()

        def verify(*_args):
            if not ready.wait(2):
                raise TimeoutError()
            return self.filename

        self.app._rename_console_test_rom.side_effect = verify
        self.tab.rename()
        self.tab.delete()
        self.tab.rename()
        self.assertEqual(self.tab.library.entries(), [self.game])
        self.tab.parent.winfo_exists.return_value = False
        ready.set()
        self.finish()
        self.app._rename_console_test_rom.assert_called_once()
        self.app._remove_console_test_rom.assert_not_called()
        self.assertEqual(self.tab.library.entries()[0]["title"], "New Name")

    def test_retroarch_rename_changes_only_the_local_title(self):
        self.app.config["selected_platform"] = "RetroArch"
        self.tab.rename()
        self.app._ask_localized_yes_no.assert_not_called()
        self.app._rename_console_test_rom.assert_not_called()
        self.assertEqual(self.tab.library.entries(), [dict(self.game, title="New Name")])

    def test_replace_requires_hardware_and_an_idle_selected_build(self):
        self.tab.buttons = {label: Mock() for label in ("Import & Play", "Play", "Rename", "Replace", "Edit Creator", "Delete")}
        self.tab.combo = Mock()
        for platform, busy, selected, state in (
            ("MiSTer", False, True, "normal"),
            ("MiSTer", False, False, "disabled"),
            ("FXPAK Pro", False, True, "normal"),
            ("FXPAK Pro", True, True, "disabled"),
            ("RetroArch", False, True, "disabled"),
        ):
            self.app.config["selected_platform"] = platform
            self.app.test_rom_removing = busy
            self.tab.selected.return_value = self.game if selected else None
            rom.TestTab.update_buttons(self.tab)
            self.tab.buttons["Replace"].configure.assert_called_with(state=state)
            if state == "disabled":
                self.tab.replace()
        self.choose.assert_not_called()
        self.app._replace_console_test_rom.assert_not_called()

    def test_replace_confirmation_includes_console_and_save_compatibility(self):
        self.app._ask_localized_yes_no.return_value = False
        self.tab.replace()
        prompt = self.app._ask_localized_yes_no.call_args.args[1]
        for value in ("Nano", "device.invalid", self.game["title"], self.game["id"][:10],
                      self.update.name, "console menu", "back up", "may not support older saves"):
            self.assertIn(value, prompt)
        self.app._replace_console_test_rom.assert_not_called()

    def test_cancel_or_invalid_replacement_never_prompts_for_console(self):
        self.choose.side_effect = ["", str(self.update.with_suffix(".bps"))]
        self.tab.replace()
        self.tab.replace()
        self.error.assert_called_once()
        self.app._ask_localized_yes_no.assert_not_called()
        self.app._replace_console_test_rom.assert_not_called()

    def test_replace_cannot_switch_console_after_confirmation(self):
        def switch(*args, **kwargs):
            self.app.config["mister_host"] = "other.invalid"
            return True
        self.app._ask_localized_yes_no.side_effect = switch
        self.tab.replace()
        self.app._replace_console_test_rom.assert_not_called()
        self.error.assert_called_once()

    def test_failed_replacement_retains_entry_and_can_retry(self):
        target = self.app._test_rom_target("MiSTer")
        self.app._replace_console_test_rom.side_effect = [TimeoutError("device offline"), self.game]
        self.tab.replace()
        self.finish()
        self.error.assert_called_once()
        self.assertIn("device offline", self.tab.status.set.call_args.args[0])
        with patch.object(self.tab.library, "rename") as rename, patch.object(self.tab.library, "delete") as delete:
            self.tab.replace()
            self.finish()
            rename.assert_not_called()
            delete.assert_not_called()
        self.app._replace_console_test_rom.assert_called_with(self.game, "MiSTer", target, self.update)
        self.assertIn("Saves kept.", self.tab.status.set.call_args.args[0])
        self.assertEqual(self.tab.library.entries(), [self.game])

    def test_fxpak_replace_blocks_other_actions_and_finishes_after_tab_closes(self):
        self.app.config["selected_platform"] = "FXPAK Pro"
        target = self.app._test_rom_target("FXPAK Pro")
        ready = threading.Event()
        def change(*args):
            if not ready.wait(2):
                raise TimeoutError()
            return self.game
        self.app._replace_console_test_rom.side_effect = change
        self.tab.replace()
        self.assertTrue(self.app.game_library_launching)
        self.tab.replace()
        self.tab.rename()
        self.tab.delete()
        self.tab.parent.winfo_exists.return_value = False
        ready.set()
        self.finish()
        self.choose.assert_called_once()
        self.app._replace_console_test_rom.assert_called_once_with(self.game, "FXPAK Pro", target, self.update)
        self.app._rename_console_test_rom.assert_not_called()
        self.app._remove_console_test_rom.assert_not_called()
        self.assertIn("Saves kept.", self.app.status_var.set.call_args.args[0])
        self.tab.refresh.assert_not_called()

    def test_creator_prompt_cancel_skips_import_and_launch(self):
        self.tab.play = Mock()
        self.app._ask_stream_desk_string.return_value = None
        self.tab.import_rom()
        self.tab.play.assert_not_called()
        self.tab.refresh.assert_not_called()
        self.assertEqual(self.tab.library.entries(), [self.game])

    def test_creator_prompt_reuses_names_and_tracks_new_import(self):
        self.tab.play = Mock()
        self.tab.records = {i: dict(creator=creator) for i, creator in enumerate(("Bob", "Ada", "", "BOB"))}
        self.app._ask_stream_desk_string.return_value = "Cal"
        self.tab.import_rom()
        self.assertEqual(self.app._ask_stream_desk_string.call_args.kwargs["choices"], ("Ada", "Bob"))
        imported = next(g for g in self.tab.library.entries() if g["id"] != self.game["id"])
        self.assertEqual(imported["creator"], "Cal")
        self.tab.refresh.assert_called_once_with(imported["id"])
        self.tab.play.assert_called_once()

    def test_edit_or_clear_creator_does_not_change_filename_or_touch_hardware(self):
        self.app._ask_stream_desk_string.side_effect = ["Bob", None, ""]
        for expected in ("Bob", "Bob", ""):
            self.tab.edit_creator()
            updated = self.tab.library.entries()[0]
            self.assertEqual(updated["creator"], expected)
            self.assertEqual(updated["filename"], self.game["filename"])
            self.tab.selected.return_value = updated
        self.assertEqual(self.app._ask_stream_desk_string.call_args.kwargs["initialvalue"], "Bob")
        self.app._rename_console_test_rom.assert_not_called()
        self.app._replace_console_test_rom.assert_not_called()

    def test_sort_by_creator_and_date_preserves_selection_and_displays_current_checksum(self):
        tab = self.tab
        tab.records = {title: dict(self.game, title=title, id=title, creator=name, added_at=date, sha256="a" * 64)
                       for title, name, date in (("C", "Ada", "2"), ("A", "ada", "1"), ("X", "", "4"), ("B", "Bob", "3"))}
        tab.selected.return_value = tab.records["B"]
        tab.tree = Mock()
        tab.tree.get_children.return_value = ()
        tab._show_records()
        self.assertEqual([call.kwargs["iid"] for call in tab.tree.insert.call_args_list], ["A", "C", "B", "X"])
        self.assertEqual(tab.tree.insert.call_args.kwargs["values"][1:3], ("Unassigned", "a" * 10))
        for column, order in (("creator", "BACX"), ("added", "XBCA"), ("added", "ACBX"), ("title", "ABCX")):
            tab.tree.reset_mock()
            tab.sort_by(column)
            self.assertEqual([call.kwargs["iid"] for call in tab.tree.insert.call_args_list], list(order))
            tab.tree.selection_set.assert_called_once_with("B")

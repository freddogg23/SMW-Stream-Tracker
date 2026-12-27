import importlib.util
import inspect
import io
from pathlib import Path
import shlex
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
)


def load_tracker_module():
    spec = importlib.util.spec_from_file_location(
        "smw_tracker_save_import_test",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeMenu:
    def __init__(self):
        self.commands = []

    def add_command(self, **values):
        self.commands.append(values)


class SaveFileImportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = load_tracker_module()

    def make_app(self, config=None):
        app = self.tracker.TrackerApp.__new__(self.tracker.TrackerApp)
        app.config = dict(config or {})
        return app

    def test_local_import_renames_source_and_backs_up_existing_save(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "downloaded-save-with-another-name.sav"
            destination = root / "saves" / "Actual Hack Name.srm"
            source.write_bytes(b"new-save" * 256)
            destination.parent.mkdir()
            destination.write_bytes(b"old-save" * 256)

            backup = self.tracker.TrackerApp._install_local_save_file(
                source,
                destination,
            )

            self.assertEqual(destination.read_bytes(), b"new-save" * 256)
            self.assertIsNotNone(backup)
            self.assertEqual(backup.read_bytes(), b"old-save" * 256)
            self.assertIn(".backup-", backup.name)
            self.assertTrue(source.is_file())

    def test_retroarch_destination_uses_real_rom_name_and_configured_folder(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            executable = root / "RetroArch" / "retroarch.exe"
            executable.parent.mkdir()
            executable.write_bytes(b"exe")
            rom = root / "library" / "Actual Patched Filename.sfc"
            rom.parent.mkdir()
            rom.write_bytes(b"rom")
            save_root = root / "custom saves"
            nested = save_root / "bsnes-mercury Performance"
            nested.mkdir(parents=True)
            existing = nested / "Actual Patched Filename.srm"
            existing.write_bytes(b"old")
            (executable.parent / "retroarch.cfg").write_text(
                f'savefile_directory = "{save_root}"\n'
                'sort_savefiles_enable = "true"\n',
                encoding="utf-8",
            )
            app = self.make_app(
                {
                    "retroarch_executable_path": str(executable),
                    "retroarch_core_path": str(
                        executable.parent
                        / "cores"
                        / "bsnes_mercury_performance_libretro.dll"
                    ),
                }
            )
            app._resolve_local_rom_path = mock.Mock(
                return_value=(rom, "saved local ROM mapping")
            )

            destination, method = app._retroarch_save_destination(
                {"title": "Catalog Title Can Be Different"}
            )

            self.assertEqual(destination, existing)
            self.assertEqual(method, "saved local ROM mapping")

    def test_mister_destination_uses_mister_rom_basename(self):
        app = self.make_app()
        destination = app._mister_save_destination(
            {
                "title": "Catalog Name",
                "rom_path": (
                    "/media/fat/games/SNES/SMW Stream Tracker/A/"
                    "Actual MiSTer Name.sfc"
                ),
            }
        )

        self.assertEqual(
            destination,
            "/media/fat/saves/SNES/Actual MiSTer Name.sav",
        )

    def test_mister_default_rom_root_uses_basename_save_destination(self):
        app = self.make_app(
            {"mister_rom_root": "/media/fat/games/SNES/SMW Stream Tracker"}
        )
        app._resolve_local_rom_path = mock.Mock(
            return_value=(Path("Tortured Souls 3.sfc"), "test")
        )

        destination = app._mister_save_destination(
            {"title": "Tortured Souls 3"}
        )

        self.assertEqual(
            destination,
            "/media/fat/saves/SNES/Tortured Souls 3.sav",
        )

    def test_raw_snes_save_payload_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory) / "Mario A B C.sav"
            payload = bytes(range(256)) * 8
            source.write_bytes(payload)

            normalized, header_removed = (
                self.tracker.TrackerApp._normalized_snes_save_payload(source)
            )

            self.assertEqual(normalized, payload)
            self.assertFalse(header_removed)

    def test_512_byte_copier_header_is_removed_from_snes_save(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory) / "headered.srm"
            payload = bytes(range(256)) * 8
            source.write_bytes((b"header" + bytes(506)) + payload)

            normalized, header_removed = (
                self.tracker.TrackerApp._normalized_snes_save_payload(source)
            )

            self.assertEqual(normalized, payload)
            self.assertTrue(header_removed)

    def test_non_sram_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            source = Path(temporary_directory) / "save-state.sav"
            source.write_bytes(b"not a raw SRAM file")

            with self.assertRaisesRegex(ValueError, "Save states"):
                self.tracker.TrackerApp._normalized_snes_save_payload(source)

    def make_mister_import(self):
        app = self.make_app()
        app.mister_session_password = ""
        client, card = mock.Mock(), mock.Mock()
        card.open.side_effect = FileNotFoundError()
        client.open_sftp.return_value = card
        app._open_mister_ssh_client = mock.Mock(return_value=client)
        app._verified_mister_peer = mock.Mock()
        app._run_mister_game_launch = mock.Mock(return_value={"confirmation": "game"})
        app._normalized_snes_save_payload = mock.Mock(return_value=(b"N" * 2048, False))
        app._mister_sftp_makedirs = mock.Mock()
        card.rom = "/media/fat/games/SNES/On Card/Hack's Name.sfc"
        app._mister_rom_on_card = mock.Mock(return_value=card.rom)
        card.save = "/media/fat/saves/SNES/Hack's Name.sav"
        card.files = {card.save: b"O" * 2048}
        card.core = "MENU"
        app._mister_launch_marker = lambda sftp, path: (0, sftp.core)

        def entry(path):
            if path not in card.files:
                raise FileNotFoundError(path)
            return SimpleNamespace(st_mode=stat.S_IFREG)

        def move(src, dst):
            card.files[dst] = card.files.pop(src)

        def command(_client, cmd, _message):
            if "load_core menu.rbf" in cmd:
                card.core = "MENU"
            elif cmd.startswith("mv -f "):
                move(*shlex.split(cmd)[2:])
            else:
                self.assertEqual(cmd, "sync")

        card.lstat.side_effect = entry
        card.rename.side_effect = card.posix_rename.side_effect = move
        card.remove.side_effect = card.files.pop
        app._mister_run_checked = mock.Mock(side_effect=command)
        app._mister_sftp_write = mock.Mock(side_effect=lambda s, p, b: s.files.update({p: b}))
        app._mister_sftp_read = mock.Mock(side_effect=lambda s, p, **_: s.files[p])
        return app, card

    def test_mister_import_releases_core_verifies_bytes_and_relaunches(self):
        app, card = self.make_mister_import()
        card.core = "SNES"
        game = {"title": "Different local name"}
        result = app._perform_mister_save_import(game, Path("test.sav"))
        commands = [call.args[1] for call in app._mister_run_checked.call_args_list]
        self.assertIn("load_core menu.rbf", commands[0])
        self.assertEqual(commands[1:], ["sync"] * 3)
        self.assertEqual(result["destination"], card.save)
        self.assertEqual(card.files, {card.save: b"N" * 2048, result["backup"]: b"O" * 2048})
        card.posix_rename.assert_called_once()
        card.remove.assert_not_called()
        self.assertNotIn("rom_path", game)
        app._run_mister_game_launch.assert_called_once_with(
            {**game, "rom_path": card.rom}, expected_target=app._mister_launch_target(),
            expected_storage_root="/media/fat",
        )
        self.assertEqual(result["launch"], app._run_mister_game_launch.return_value)

    def test_mister_usb_primary_import_and_backup_leave_sd_copy_alone(self):
        for rom_drive in ("/media/fat", "/media/usb2"):
            with self.subTest(rom_drive=rom_drive):
                app, card = self.make_mister_import()
                card.open.side_effect = lambda path, _: io.BytesIO(
                    (1).to_bytes(4, "little") if path.endswith("device.bin")
                    else b"/dev/sda1 /media/usb2 exfat rw 0 0\n"
                )
                app._mister_rom_on_card.return_value = card.rom.replace("/media/fat", rom_drive)
                usb_save = card.save.replace("/media/fat", "/media/usb2")
                card.files[usb_save] = b"U" * 2048
                result = app._perform_mister_save_import({}, Path("test.sav"))
                self.assertEqual(result["destination"], usb_save)
                self.assertTrue(result["backup"].startswith(usb_save + ".backup-"))
                self.assertEqual(card.files[result["backup"]], b"U" * 2048)
                self.assertEqual(card.files[usb_save], b"N" * 2048)
                self.assertEqual(card.files[card.save], b"O" * 2048)
                self.assertEqual(app._run_mister_game_launch.call_args.kwargs["expected_storage_root"],
                                 "/media/usb2")

    def test_mister_storage_switch_during_import_never_commits(self):
        app, card = self.make_mister_import()
        with mock.patch.object(self.tracker, "mister_storage_root",
                               side_effect=["/media/fat", "/media/fat", "/media/usb1"]):
            with self.assertRaisesRegex(RuntimeError, "storage changed"):
                app._perform_mister_save_import({}, Path("test.sav"))
        self.assertEqual(card.files[card.save], b"O" * 2048)
        card.posix_rename.assert_not_called()
        app._run_mister_game_launch.assert_not_called()

    def test_mister_first_save_uses_non_replacing_rename(self):
        app, card = self.make_mister_import()
        card.files.clear()
        result = app._perform_mister_save_import({}, Path("test.sav"))
        self.assertEqual(result["backup"], "")
        self.assertEqual(card.files, {card.save: b"N" * 2048})
        card.rename.assert_called_once()
        card.posix_rename.assert_not_called()

    def test_mister_fingerprint_mismatch_prevents_unload_and_transfer(self):
        app, card = self.make_mister_import()
        app.config["mister_ssh_fingerprint"] = "expected"
        app._mister_host_key_fingerprint = mock.Mock(return_value="unexpected")
        requested = app._mister_launch_target()
        with self.assertRaisesRegex(RuntimeError, "saved console"):
            app._perform_mister_save_import({}, Path("test.sav"), expected_target=requested)
        app._mister_run_checked.assert_not_called()
        app._mister_sftp_write.assert_not_called()
        app._run_mister_game_launch.assert_not_called()
        self.assertEqual(card.files, {card.save: b"O" * 2048})

    def test_mister_queued_import_never_connects_after_profile_switch(self):
        app, _card = self.make_mister_import()
        requested = app._mister_launch_target()
        app.config["active_mister_profile"] = "Other console"
        with self.assertRaisesRegex(RuntimeError, "changed"):
            app._perform_mister_save_import({}, Path("test.sav"), expected_target=requested)
        app._open_mister_ssh_client.assert_not_called()

    def test_mister_missing_menu_or_mounted_session_prevents_import(self):
        for core in ("SNES", "MENU"):
            with self.subTest(core=core):
                app, card = self.make_mister_import()
                card.core = core
                if core == "MENU":
                    card.files["/tmp/smw_sram_session"] = b"still mounted"
                app._mister_run_checked.side_effect = None
                with mock.patch.object(self.tracker.time, "monotonic", side_effect=[0, 11]):
                    with self.assertRaisesRegex(RuntimeError, "returned to the menu"):
                        app._perform_mister_save_import({}, Path("test.sav"))
                app._mister_sftp_write.assert_not_called()
                app._run_mister_game_launch.assert_not_called()

    def test_mister_read_failures_never_treated_as_first_save(self):
        for error in (PermissionError("denied"), OSError("lost link"), FileNotFoundError("race")):
            with self.subTest(error=error):
                app, card = self.make_mister_import()
                app._mister_sftp_read.side_effect = error
                with self.assertRaises(type(error)):
                    app._perform_mister_save_import({}, Path("test.sav"))
                app._mister_sftp_write.assert_not_called()
                app._run_mister_game_launch.assert_not_called()
                self.assertEqual(card.files[card.save], b"O" * 2048)

    def test_mister_corrupt_backup_or_staged_upload_does_not_touch_original(self):
        for fragment in (".backup-", ".tmp"):
            with self.subTest(fragment=fragment):
                app, card = self.make_mister_import()
                def write(s, path, payload):
                    s.files[path] = b"corrupted" if fragment in path else payload
                app._mister_sftp_write.side_effect = write
                with self.assertRaisesRegex(RuntimeError, "verify"):
                    app._perform_mister_save_import({}, Path("test.sav"))
                self.assertEqual(card.files[card.save], b"O" * 2048)
                self.assertFalse(any(p.endswith((".tmp", ".part")) for p in card.files))
                self.assertNotIn(b"corrupted", card.files.values())
                card.posix_rename.assert_not_called()
                app._run_mister_game_launch.assert_not_called()

    def test_mister_post_commit_failure_reports_backup_and_skips_relaunch(self):
        app, card = self.make_mister_import()
        def corrupt_move(staged, destination):
            card.files.pop(staged)
            card.files[destination] = b"corrupted"
        card.posix_rename.side_effect = corrupt_move
        with self.assertRaisesRegex(RuntimeError, "did not store") as caught:
            app._perform_mister_save_import({}, Path("test.sav"))
        backup = next(path for path in card.files if ".backup-" in path)
        self.assertIn(backup, str(caught.exception))
        self.assertEqual(card.files[backup], b"O" * 2048)
        app._run_mister_game_launch.assert_not_called()

    def test_mister_rename_error_does_not_delete_original_or_retry_ambiguous_failure(self):
        app, card = self.make_mister_import()
        card.posix_rename.side_effect = PermissionError("denied")
        with self.assertRaisesRegex(RuntimeError, "denied.*backup-"):
            app._perform_mister_save_import({}, Path("test.sav"))
        self.assertEqual(card.files[card.save], b"O" * 2048)
        self.assertFalse(any(p.endswith(".tmp") for p in card.files))
        app._run_mister_game_launch.assert_not_called()

    def test_mister_old_sftp_falls_back_to_quoted_same_directory_move(self):
        app, card = self.make_mister_import()
        card.posix_rename.side_effect = OSError("Operation unsupported")
        result = app._perform_mister_save_import({}, Path("test.sav"))
        self.assertEqual(card.files, {card.save: b"N" * 2048, result["backup"]: b"O" * 2048})
        card.remove.assert_not_called()

    def test_mister_concurrent_save_or_core_change_aborts_before_replacement(self):
        for change in ("save", "core", "target"):
            with self.subTest(change=change):
                app, card = self.make_mister_import()
                def write(s, path, payload):
                    s.files[path] = payload
                    if path.endswith(".tmp"):
                        if change == "save":
                            s.files[s.save] = b"newer"
                        elif change == "core":
                            s.core = "SNES"
                        else:
                            app.config["active_mister_profile"] = "Other console"
                app._mister_sftp_write.side_effect = write
                with self.assertRaises(RuntimeError):
                    app._perform_mister_save_import({}, Path("test.sav"))
                self.assertEqual(card.files[card.save], b"newer" if change == "save" else b"O" * 2048)
                card.posix_rename.assert_not_called()
                app._run_mister_game_launch.assert_not_called()

    def test_mister_switch_after_commit_skips_relaunch(self):
        app, card = self.make_mister_import()
        def switch_target():
            app.config["active_mister_profile"] = "Other console"
        card.close.side_effect = switch_target
        result = app._perform_mister_save_import({}, Path("test.sav"))
        self.assertIn("changed", result["launch_error"])
        self.assertFalse(result["relaunched"])
        app._run_mister_game_launch.assert_not_called()

    def test_fxpak_mounted_destination_uses_firmware_save_folder(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            card_root = Path(temporary_directory) / "FXPAK"
            hacks = card_root / "All_Hacks"
            (card_root / "sd2snes").mkdir(parents=True)
            hacks.mkdir()
            app = self.make_app({"rom_builder_sd_folder": str(hacks)})

            destination = app._fxpak_mounted_save_destination(
                "Actual FXPAK Name.srm"
            )

            self.assertEqual(
                destination,
                card_root / "sd2snes" / "saves" / "Actual FXPAK Name.srm",
            )

    def test_shared_hack_menu_exposes_import_action(self):
        app = self.make_app()
        app._translate_ui_text = lambda text: text
        app.open_hack_details = mock.Mock()
        app._import_save_file_for_game = mock.Mock()
        menu = FakeMenu()

        added = app._add_hack_context_actions(
            menu,
            {"title": "Test Hack", "smwc_id": "1"},
        )

        self.assertTrue(added)
        self.assertEqual(
            [command["label"] for command in menu.commands],
            ["View Hack Details", "Import Save File"],
        )
        menu.commands[1]["command"]()
        app._import_save_file_for_game.assert_called_once_with(
            {"title": "Test Hack", "smwc_id": "1"}
        )

    def test_game_library_row_resolves_directly_to_import_capable_menu(self):
        class FakeTree:
            def __init__(self):
                self.selected = ""
                self.focused = ""

            def identify_row(self, _y):
                return "game::4"

            def selection_set(self, iid):
                self.selected = iid

            def focus(self, iid):
                self.focused = iid

        app = self.make_app()
        tree = FakeTree()
        game = {"title": "Library Hack", "smwc_id": "44"}
        app.game_library_widgets = {"tree": tree}
        app.game_library_games_by_iid = {"game::4": game}
        app._update_game_library_selection = mock.Mock()
        app._show_hack_details_context_menu = mock.Mock(return_value="break")
        event = SimpleNamespace(y=12)

        result = app._show_game_library_row_context_menu(event)

        self.assertEqual(result, "break")
        self.assertEqual(tree.selected, "game::4")
        self.assertEqual(tree.focused, "game::4")
        app._show_hack_details_context_menu.assert_called_once_with(
            event,
            game,
        )

    def test_game_library_has_visible_import_button_and_direct_binding(self):
        source = inspect.getsource(
            self.tracker.TrackerApp._build_stream_desk_game_library
        )
        self.assertIn("self._show_game_library_row_context_menu", source)
        self.assertIn("self._import_selected_library_save_file", source)
        self.assertIn('text=self._translate_ui_text("Import Save File")', source)

    def test_game_library_platform_is_centered_selector_that_refreshes_rows(self):
        source = inspect.getsource(
            self.tracker.TrackerApp._build_stream_desk_game_library
        )
        self.assertIn("values=PLATFORM_OPTIONS", source)
        self.assertIn('justify="center"', source)
        self.assertIn('"<<ComboboxSelected>>"', source)
        self.assertIn("self.platform_var.set(selected_platform)", source)
        self.assertIn(
            "ready_games[:] = games_ready_for_platform(selected_platform)",
            source,
        )

    def test_confirmation_explicitly_warns_about_backup_and_closing_game(self):
        source = inspect.getsource(
            self.tracker.TrackerApp._import_save_file_for_game
        )
        self.assertIn("Make sure you have a backup", source)
        self.assertIn("Close the game/emulator", source)
        self.assertIn("renamed to match this hack", source)


if __name__ == "__main__":
    unittest.main()

"""Windows RetroArch recovery tests, with simulated exits and isolated settings."""
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import Mock, patch
import zipfile

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.exe = self.folder / "RetroArch" / "retroarch.exe"
        self.core = self.exe.parent / "custom" / tracker.RETROARCH_BALANCED_CORE
        self.performance = self.core.with_name("bsnes_mercury_performance_libretro.dll")
        self.rom = self.folder / "Test Game.sfc"
        self.cfg = self.folder / "Normal Speed.cfg"
        self.core.parent.mkdir(parents=True)
        for path in (self.exe, self.core, self.performance, self.rom, self.cfg):
            path.write_bytes(b"test")
        self.enterContext(patch.object(tracker, "IS_WINDOWS", True))
        self.enterContext(patch.object(tracker, "IS_MACOS", False))
        self.enterContext(patch.object(tracker, "APP_DATA_DIR", self.folder / "data"))
        self.enterContext(patch.object(tracker, "application_directory", return_value=self.folder))
        self.enterContext(patch.object(tracker, "write_retroarch_normal_speed_config", return_value=self.cfg))
        self.save = self.enterContext(patch.object(tracker, "save_config"))
        self.game = {"title": "Test Game"}
        self.app = app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(selected_platform="RetroArch", retroarch_executable_path=str(self.exe),
                          retroarch_core_path=str(self.core), retroarch_force_performance=False)
        self.events = Queue()
        app.root = Mock()
        app.root.after.side_effect = lambda ms, action: self.events.put(action)
        app.worker = Mock(config=app.config.copy())
        app.status_var = Mock()
        app._apply_catalog_game_launch = Mock()
        app._show_localized_info = Mock()
        app._ask_localized_yes_no = Mock(return_value=False)
        app._retroarch_status = Mock(return_value=None)
        app._find_windows_for_executable = Mock(return_value=[])
        app._prepare_retroarch_game_switch = Mock(return_value="")
        app._resolve_local_rom_path = Mock(return_value=(self.rom, "local"))
        self.process = Mock()
        self.process.poll.return_value = None
        self.retry = Mock()
        self.retry.wait.side_effect = subprocess.TimeoutExpired("RetroArch", 8)
        self.popen = self.enterContext(patch.object(tracker.subprocess, "Popen", side_effect=self.spawn))

    def spawn(self, args, **kwargs):
        process = self.process if self.popen.call_count == 1 else self.retry
        process.args = list(args)
        return process

    def launch(self):
        self.app.game_library_launching = True
        result = self.app._run_local_emulator_launcher(dict(self.game), "RetroArch")
        self.app._finish_catalog_game_launch(self.game, result, None)

    def step(self):
        self.events.get(timeout=4)()

    def crash(self):
        self.launch()
        self.process.poll.return_value = 0xC0000005
        self.step()

    def test_windows_crash_codes(self):
        for code in (-1073741819, 0xC0000005, 0xC0000409, 0xC0000374):
            self.assertTrue(tracker.retroarch_crash_exit(code))
        for code in (None, 0, 1, 2, 0xC000013A, -1):
            self.assertFalse(tracker.retroarch_crash_exit(code))

    def test_old_settings_force_performance_even_with_another_valid_core(self):
        self.assertTrue(tracker.DEFAULT_CONFIG["retroarch_force_performance"])
        del self.app.config["retroarch_force_performance"]
        manual = self.core.with_name("snes9x_libretro.dll")
        manual.write_bytes(b"old")
        self.app.config["retroarch_core_path"] = str(manual)
        self.launch()
        self.assertEqual(self.process.args[2:], ["-L", str(self.performance), str(self.rom)])
        self.assertEqual(self.app.config["retroarch_core_path"], str(manual))
        self.assertTrue(self.events.empty())
        self.save.assert_not_called()

    def test_override_avoids_handoff_to_wrong_or_unknown_core(self):
        self.app.config["retroarch_force_performance"] = True
        self.app._load_retroarch_content_in_place = Mock()
        for args in (None, [str(self.exe), "--config=X", "-L", str(self.core), "old.sfc"]):
            with self.subTest(args=args):
                current = Mock(args=args)
                current.poll.return_value = None
                self.app._retroarch_normal_speed_process = current
                self.app._run_local_emulator_launcher(dict(self.game), "RetroArch")
                self.assertEqual(self.popen.call_args.args[0][3], str(self.performance))
        self.app._load_retroarch_content_in_place.assert_not_called()

    def test_no_configured_core_uses_portable_install(self):
        self.app.config.update(retroarch_force_performance=True, retroarch_core_path="")
        cores = self.exe.parent / "cores"
        cores.mkdir()
        core = self.performance.rename(cores / self.performance.name)
        self.launch()
        self.assertEqual(self.process.args[3], str(core))

    def start_missing(self, accept):
        self.app.config["retroarch_force_performance"] = True
        self.performance.unlink()
        self.app._ask_localized_yes_no.return_value = accept
        self.app.game_library_launching = True
        self.app._launch_catalog_game_thread(dict(self.game), "RetroArch")
        self.app._prepare_retroarch_game_switch.assert_not_called()
        self.popen.assert_not_called()
        self.step()
        self.app._ask_localized_yes_no.assert_called_once()

    def test_declining_performance_never_closes_current_game(self):
        self.app._download_dependency_file = Mock()
        self.start_missing(False)
        self.app._download_dependency_file.assert_not_called()
        self.app._prepare_retroarch_game_switch.assert_not_called()
        self.popen.assert_not_called()
        self.assertFalse(self.app.game_library_launching)

    def test_approved_performance_install_resumes_only_this_game(self):
        def download(url, destination, **kwargs):
            self.assertEqual(url, tracker.RETROARCH_CORE_DOWNLOAD_URL)
            with zipfile.ZipFile(destination, "w") as package:
                package.writestr(self.performance.name, b"MZ example")
        self.app._download_dependency_file = download
        self.start_missing(True)
        self.step()
        self.popen.assert_called_once()
        core = tracker.APP_DATA_DIR / "RetroArch" / "cores" / self.performance.name
        self.assertEqual(self.process.args[2:], ["-L", str(core), str(self.rom)])
        self.assertEqual(tracker.retroarch_launch_core(self.app.config), core)
        self.assertFalse(self.app.game_library_launching)

    def test_platform_switch_during_install_never_closes_current_game(self):
        def changed():
            self.app.config["selected_platform"] = "MiSTer"
        self.app._download_retroarch_performance_core = changed
        self.start_missing(True)
        self.step()
        self.app._prepare_retroarch_game_switch.assert_not_called()
        self.popen.assert_not_called()
        self.assertFalse(self.app.game_library_launching)

    def test_failed_install_never_starts_manual_core(self):
        self.app._download_dependency_file = Mock(side_effect=OSError("offline"))
        self.start_missing(True)
        self.step()
        self.app._prepare_retroarch_game_switch.assert_not_called()
        self.popen.assert_not_called()
        self.assertIn("offline", self.app._apply_catalog_game_launch.call_args.args[2])
        self.assertFalse(self.app.game_library_launching)

    def test_crash_restarts_once_with_same_rom_and_config_and_remembers_core(self):
        self.crash()
        self.step()
        self.assertEqual(self.popen.call_count, 2)
        self.assertEqual(self.retry.args, [str(self.exe), f"--config={self.cfg}", "-L",
                                          str(self.performance), str(self.rom)])
        self.assertEqual(self.popen.call_args.kwargs, self.popen.call_args_list[0].kwargs)
        self.assertEqual(self.app.config["retroarch_core_path"], str(self.performance))
        self.assertEqual(self.app.worker.config, self.app.config)
        self.save.assert_called_once_with(self.app.config)
        self.app._apply_catalog_game_launch.assert_called_once()
        self.app._prepare_retroarch_game_switch.assert_called_once()
        self.assertIs(self.app._retroarch_normal_speed_process, self.retry)
        self.assertFalse(self.app.game_library_launching)
        self.assertTrue(self.events.empty())

    def test_early_crash_defers_success_until_retry(self):
        self.process.poll.return_value = -1073741819
        self.launch()
        self.app._apply_catalog_game_launch.assert_not_called()
        self.step()
        self.app._apply_catalog_game_launch.assert_called_once()
        self.assertIsNone(self.app._apply_catalog_game_launch.call_args.args[2])
        self.assertEqual(self.popen.call_count, 2)
        self.assertTrue(self.events.empty())

    def test_normal_exit_does_not_replace_balanced(self):
        self.launch()
        self.process.poll.return_value = 0
        self.step()
        self.popen.assert_called_once()
        self.save.assert_not_called()
        self.assertTrue(self.events.empty())

    def test_other_core_is_not_monitored(self):
        self.app.config["retroarch_core_path"] = str(self.performance)
        self.process.poll.return_value = 0xC0000005
        self.launch()
        self.popen.assert_called_once()
        self.assertTrue(self.events.empty())

    def test_second_crash_is_reported_and_never_retried(self):
        self.retry.wait.side_effect = None
        self.retry.wait.return_value = 0xC0000005
        self.crash()
        self.step()
        self.assertEqual(self.popen.call_count, 2)
        self.assertEqual(self.app.config["retroarch_core_path"], str(self.core))
        self.app._show_localized_info.assert_called_once()
        self.assertFalse(self.app.game_library_launching)
        self.save.assert_not_called()
        self.assertTrue(self.events.empty())

    def test_recent_handoff_replaces_the_original_retry_target(self):
        self.launch()
        next_rom = self.folder / "Next.smc"
        next_rom.touch()
        self.app._resolve_local_rom_path.return_value = (next_rom, "local")
        self.app._load_retroarch_content_in_place = Mock(return_value=(True, True))
        self.launch()
        self.process.poll.return_value = 0xC0000005
        self.step()  # stale observer
        self.step()  # new observer
        self.step()  # recovered
        self.assertEqual(self.popen.call_count, 2)
        self.assertEqual(self.retry.args[-1], str(next_rom))
        self.assertTrue(self.events.empty())

    def test_fault_during_window_handoff_does_not_relaunch_balanced(self):
        self.launch()
        next_rom = self.folder / "Next.smc"
        next_rom.touch()
        self.app._resolve_local_rom_path.return_value = (next_rom, "local")
        self.app._retroarch_status.side_effect = ["GET_STATUS CONTENTLESS", None]
        def handoff(*args):
            self.process.poll.return_value = 0xC0000005
            return True
        self.app._post_retroarch_file_drop = handoff
        self.launch()
        self.step()
        self.step()
        self.assertEqual(self.retry.args[-2:], [str(self.performance), str(next_rom)])
        self.assertEqual(self.popen.call_count, 2)
        self.app._prepare_retroarch_game_switch.assert_called_once()

    def test_late_fault_switches_next_launch_without_reopening_old_rom(self):
        with patch.object(tracker, "RETROARCH_RETRY_WINDOW_SECONDS", -1):
            self.crash()
            self.step()
        self.popen.assert_called_once()
        self.assertEqual(self.app.config["retroarch_core_path"], str(self.performance))

    def test_existing_emulator_window_is_left_alone(self):
        self.app._find_windows_for_executable.return_value = [123]
        self.crash()
        self.step()
        self.popen.assert_called_once()
        self.assertEqual(self.app.config["retroarch_core_path"], str(self.performance))

    def test_changed_platform_cancels_stale_watch(self):
        self.launch()
        self.app.config["selected_platform"] = "MiSTer"
        self.process.poll.return_value = 0xC0000005
        self.step()
        self.popen.assert_called_once()
        self.save.assert_not_called()
        self.assertTrue(self.events.empty())

    def test_save_import_defers_retry(self):
        self.app.save_file_import_thread = object()
        self.crash()
        self.popen.assert_called_once()
        self.app.save_file_import_thread = None
        self.step()
        self.step()
        self.assertEqual(self.popen.call_count, 2)

    def test_late_download_does_not_launch_an_old_rom(self):
        with patch.object(tracker, "find_retroarch_performance_core", side_effect=[None, self.performance]):
            clock = Mock(monotonic=Mock(return_value=0))
            with patch.object(tracker, "time", clock):
                self.crash()
                self.app._ask_localized_yes_no.return_value = True
                clock.monotonic.return_value = 65
                self.step()
                self.step()
        self.popen.assert_called_once()
        self.assertEqual(self.app.config["retroarch_core_path"], str(self.performance))

    def test_open_settings_tracks_the_core_change(self):
        draft = self.app.active_in_app_page = Mock()
        draft.retroarch_core_draft.get.return_value = str(self.core)
        self.crash()
        self.step()
        draft.retroarch_core_draft.set.assert_called_once_with(str(self.performance))

    def test_unsaved_manual_choice_is_preserved(self):
        draft = self.app.active_in_app_page = Mock()
        draft.retroarch_core_draft.get.return_value = str(self.folder / "different.dll")
        self.crash()
        self.step()
        draft.retroarch_core_draft.set.assert_not_called()

    def test_shutdown_cancels_the_watch(self):
        self.launch()
        self.process.poll.return_value = 0xC0000005
        self.app.shutdown_in_progress = True
        self.step()
        self.popen.assert_called_once()
        self.save.assert_not_called()
        self.assertTrue(self.events.empty())

    def test_failed_download_does_not_launch_or_change_the_core(self):
        self.performance.unlink()
        self.app._ask_localized_yes_no.return_value = True
        self.app._download_dependency_file = Mock(side_effect=OSError("offline"))
        self.crash()
        self.step()
        self.step()
        self.popen.assert_called_once()
        self.save.assert_not_called()
        self.assertFalse(self.app.game_library_launching)
        self.assertIn("offline", self.app._show_localized_info.call_args.args[1])

    def test_missing_core_decline_keeps_settings(self):
        self.performance.unlink()
        self.crash()
        self.step()
        self.app._ask_localized_yes_no.assert_called_once()
        self.save.assert_not_called()
        self.popen.assert_called_once()
        self.assertFalse(self.app.game_library_launching)

    def test_approved_download_installs_only_expected_core(self):
        self.performance.unlink()
        self.app._ask_localized_yes_no.return_value = True
        def download(url, destination, **kwargs):
            self.assertEqual(url, tracker.RETROARCH_CORE_DOWNLOAD_URL)
            with zipfile.ZipFile(destination, "w") as package:
                package.writestr(self.performance.name, b"MZ example")
                package.writestr("../unexpected.txt", "no")
        self.app._download_dependency_file = download
        self.crash()
        self.step()
        self.step()
        recovered = tracker.APP_DATA_DIR / "RetroArch" / "cores" / self.performance.name
        self.assertEqual(recovered.read_bytes(), b"MZ example")
        self.assertEqual(self.retry.args[-2], str(recovered))
        self.assertFalse(list(self.folder.rglob("unexpected.txt")))

    def test_lookup_respects_custom_config_and_standard_core_folder(self):
        folder = self.exe.parent / "other cores"
        folder.mkdir()
        custom = self.performance.rename(folder / self.performance.name)
        cfg = self.exe.with_suffix(".cfg")
        cfg.write_text('libretro_directory = ":\\other cores"\n', encoding="utf-8")
        self.assertEqual(tracker.find_retroarch_performance_core(self.exe, self.core), custom)
        standard = self.exe.parent / "cores"
        standard.mkdir()
        path = custom.rename(standard / custom.name)
        self.assertEqual(tracker.find_retroarch_performance_core(self.exe, self.core), path)

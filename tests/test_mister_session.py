"""MiSTer session, UI and updater checks using fake devices and an in-memory UI."""
from concurrent.futures import Future
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as t
from smw_dashboard_widgets import sram_badge


class SessionTests(unittest.TestCase):
    def setUp(self):
        app = self.app = t.TrackerApp.__new__(t.TrackerApp)
        app.config = dict(selected_platform="MiSTer", active_mister_profile="Nano",
                          mister_host="nano.invalid", mister_ssh_fingerprint="unit-a")
        app.worker = Mock(config=app.config.copy(), previous_rom_path="/media/fat/games/SNES/A.sfc")
        app.worker.thread.is_alive.return_value = True
        app.root = Mock()
        app.status_var = Mock()
        app.mister_sram_dashboard_prompt = object()
        app.mister_sram_dashboard_status_var = Mock()
        app.startup_check = False
        app.mister_sram_save_thread = app.mister_sram_save_after_id = None
        app.main_mousewheel_bind_ids = {}
        app.tray_icon = app.streamerbot_dispatcher = app.streamerbot_control_listener = None
        app._ask_localized_yes_no = Mock(return_value=False)
        app._show_localized_info = Mock()
        for name in ("_dismiss_main_hack_selector_popup", "catalog_freshness_cancel_event",
                     "automatic_catalog_refresh_cancel_event", "fxpak_sd_cancel_event",
                     "music_identifier_cancel_event", "_write_post_stream_summary",
                     "_create_recovery_backup", "_stop_feedback_webview_process",
                     "_stop_smwcentral_home_feed_process", "_stop_smwcentral_webview_process",
                     "_stop_obs_widget_server"):
            setattr(app, name, Mock())
        self.enterContext(patch.object(t, "save_config"))
        self.target = dict(profile="Nano", host="nano.invalid", fingerprint="unit-a",
                           reason="checkpoint", rom_path=app.worker.previous_rom_path)

    def status(self):
        self.app._refresh_mister_sram_dashboard_prompt()
        return self.app.mister_sram_dashboard_status_var.set.call_args.args[0]

    def test_last_save_history_survives_reopening_the_app(self):
        app = self.app
        app._record_mister_sram_save_success(self.target)
        app._record_mister_sram_save_success(dict(self.target, rom_path="/media/fat/games/SNES/B.sfc"))
        with patch.object(t, "CONFIG_FILE") as config_file:
            config_file.read_text.return_value = json.dumps(app.config)
            reloaded = t.load_config()
        self.assertEqual(reloaded["mister_sram_history"], app.config["mister_sram_history"])
        app.config = reloaded
        self.assertIn(" · A · ", self.status())

    def test_last_save_follows_console_and_cartridge(self):
        a = self.app
        a._record_mister_sram_save_success(self.target)
        self.assertIn("Nano", self.status())
        self.assertIn(" · A · ", self.status())
        a.worker.previous_rom_path = "/media/fat/games/SNES/B.sfc"
        self.assertNotIn("Last saved", self.status())
        a._record_mister_sram_save_success(dict(self.target, rom_path=a.worker.previous_rom_path))
        self.assertIn(" · B · ", self.status())
        a.config.update(active_mister_profile="Other", mister_ssh_fingerprint="unit-b")
        a.worker.config = a.config.copy()
        self.assertNotIn("Nano", self.status())
        a._record_mister_sram_save_failure("old error", "wrong profile", target=self.target)
        self.assertNotIn("wrong profile", self.status())
        a.config.update(active_mister_profile="Nano", mister_ssh_fingerprint="unit-a")
        a.worker.config = a.config.copy()
        a.worker.previous_rom_path = self.target["rom_path"]
        self.assertIn(" · A · ", self.status())

    def test_dashboard_does_not_claim_full_verification_or_discard_error_on_refresh(self):
        a = self.app
        a._record_mister_sram_save_success(dict(self.target, verified_bytes=8192, live_verified_bytes=2048))
        self.assertIn("2,048 of 8,192", self.status())
        self.assertNotIn("saved and verified", a.status_var.set.call_args.args[0])
        a._record_mister_sram_save_failure("check failed", "Last attempt failed.", target=self.target)
        self.assertIn("Last attempt failed.", self.status())
        a._record_mister_sram_already_saved(target=self.target)
        self.assertIn("already on disk", self.status())
        self.assertNotIn("Last attempt failed", self.status())

    def test_save_status_distinguishes_failures_and_matching_disk_data(self):
        a = self.app
        a.mister_sram_dashboard_title = Mock()
        a._record_mister_sram_save_failure("check failed", "Not verified.", target=self.target)
        self.assertEqual(self.status(), "Save manually. Not verified.")
        a.mister_sram_dashboard_title.configure.assert_called_with(fg=t.STREAM_DESK["red"])
        a._record_mister_sram_already_saved(target=self.target)
        self.assertEqual(self.status(), "Current SRAM is already on disk.")
        a.mister_sram_dashboard_title.configure.assert_called_with(fg=t.STREAM_DESK["green"])

    def test_unchanged_checkpoint_shows_check_time_without_changing_save_time(self):
        app = self.app
        target = dict(self.target, verified_bytes=2048, live_verified_bytes=2048)
        app._record_mister_sram_save_success(target)
        saved_at = app.config["mister_last_sram_saved_at"]
        app._record_mister_sram_already_saved(target=target)
        self.assertIn("Checked at", self.status())
        self.assertIn("checkpoint", self.status())
        self.assertEqual(app.config["mister_last_sram_saved_at"], saved_at)
        app._schedule_mister_sram_save_after_level(dict(target, mister_slot=1, mister_exits=26))
        self.assertEqual(app.mister_sram_save_target["mister_slot"], 1)
        self.assertEqual(app.mister_sram_save_target["mister_exits"], 26)

    def test_save_badge_tracks_verified_writes_and_never_reuses_old_success(self):
        app = self.app
        app._translate_ui_text = str
        self.status()
        self.assertEqual(sram_badge(app)[0], "muted")
        app._record_mister_sram_save_success(dict(self.target, verified_bytes=2048, live_verified_bytes=2048))
        tone, label, clock = sram_badge(app)
        self.assertEqual((tone, label), ("green", "✓ Saved"))
        self.assertTrue(clock)
        self.assertIn(clock, self.status())
        app._mister_sram_notice(self.target, "SRAM save pending…", color="yellow")
        self.assertEqual(sram_badge(app)[0], "yellow")
        app._record_mister_sram_save_failure("Failed", target=self.target)
        self.assertEqual(sram_badge(app)[:2], ("red", "Save manually"))
        self.assertIn(clock, self.status())
        app._record_mister_sram_save_failure(
            "Blank", "The live SRAM buffer is blank.", target=self.target)
        self.assertEqual(sram_badge(app)[:2], ("red", "Save manually"))
        app._record_mister_sram_already_saved(target=self.target)
        self.assertEqual(sram_badge(app), ("green", "✓ Saved", ""))
        app._record_mister_sram_save_success(dict(self.target, verified_bytes=8192, live_verified_bytes=2048))
        self.assertEqual(sram_badge(app)[:2], ("red", "Save manually"))
        app.worker.previous_rom_path = "/media/fat/games/SNES/B.sfc"
        self.status()
        self.assertEqual(sram_badge(app)[0], "muted")
        app.config["mister_save_sram_after_level"] = False
        self.status()
        self.assertEqual(sram_badge(app)[:2], ("muted", "Disabled"))

    def test_save_warning_survives_retry_switch_and_restart_until_verified(self):
        app = self.app
        app._translate_ui_text = str
        app._record_mister_sram_save_failure("Blank", "The live SRAM buffer is blank.", target=self.target)
        warning = "Save manually. The live SRAM buffer is blank."
        self.assertIn(warning, self.status())
        for pending in ("SRAM save pending…", "Saving MiSTer SRAM…"):
            app._mister_sram_notice(self.target, pending, color="yellow")
            self.assertIn(warning, self.status())
            self.assertEqual(sram_badge(app)[:2], ("red", "Save manually"))
        app.worker.previous_rom_path = "/media/fat/games/SNES/B.sfc"
        self.assertNotIn(warning, self.status())
        self.assertEqual(sram_badge(app)[0], "muted")
        app.worker.previous_rom_path = self.target["rom_path"]
        self.assertIn(warning, self.status())
        app._mister_dashboard_notice = (None, "", "green")
        with patch.object(t, "CONFIG_FILE") as config_file:
            config_file.read_text.return_value = json.dumps(app.config)
            app.config = t.load_config()
        self.assertIn(warning, self.status())
        self.assertEqual(sram_badge(app)[0], "red")
        app._record_mister_sram_save_success(dict(self.target, verified_bytes=2048, live_verified_bytes=2048))
        self.assertNotIn(warning, self.status())
        self.assertEqual(sram_badge(app)[0], "green")
        app.worker.previous_rom_path = "/media/fat/games/SNES/B.sfc"
        self.status()
        app.worker.previous_rom_path = self.target["rom_path"]
        self.assertNotIn(warning, self.status())

    def test_later_capture_failure_survives_earlier_flush(self):
        app = self.app
        app._report_mister_sram_capture_failure(dict(target=self.target, source_worker=id(app.worker)))
        older = dict(self.target, queued_at=0, verified_bytes=2048, live_verified_bytes=2048)
        app._record_mister_sram_save_success(older)
        app._record_mister_sram_already_saved(target=older)
        self.assertIn("could not read live memory", self.status())
        app._record_mister_sram_already_saved(target=dict(older, queued_at=t.time.monotonic_ns()))
        self.assertIn("already on disk", self.status())

    def test_close_boundaries_are_serialized_and_no_receipt_is_stranded(self):
        app = self.app
        timers, jobs, flushed = [], [], []
        def after(delay, fn):
            timers.append(fn)
            return f"pending-{len(timers)}"
        app.root.after.side_effect = after
        def thread(**kwargs):
            return SimpleNamespace(start=lambda: jobs.append(kwargs["target"]))
        def verify(target):
            flushed.append((target["reason"], target["sram_payload"][0]))
            return target["reason"] != "level cleared"
        app._flush_mister_sram_in_background = verify
        reasons = ["midpoint or checkpoint reached", "level cleared",
                   "five-minute interval", "returned to the overworld"]
        receipts = [Future() for _ in reasons]
        with patch.object(t.threading, "Thread", side_effect=thread):
            for i, reason in enumerate(reasons):
                app._schedule_mister_sram_save_after_level(dict(
                    receipt=receipts[i], mister_profile="Nano", mister_host="nano.invalid",
                    mister_ssh_fingerprint="unit-a", rom_path=app.worker.previous_rom_path,
                    reason=reason, sram_payload=bytes([i])*2048))
            self.assertEqual(app._mister_save_receipts(), set(receipts))
            self.assertEqual(len(timers), 1)
            app.root.after_cancel.assert_not_called()
            for i, receipt in enumerate(receipts):
                timers.pop(0)()
                if i == 0:
                    timers.pop(0)()  # The next deadline arrives during an active flush.
                self.assertEqual(len(jobs), 1)
                self.assertFalse(receipt.done())
                jobs.pop(0)()
                self.assertTrue(receipt.done())
        self.assertFalse(timers)
        self.assertEqual([r.result() for r in receipts], [True, False, True, True])
        self.assertEqual(flushed, list(zip(reasons, range(4))))
        self.assertFalse(app._mister_operation_busy())

    def test_delayed_checkpoint_flushes_before_x_closes_the_window(self):
        a = self.app
        delayed, order = [], []
        def after(delay, callback):
            if delay:
                delayed.append(callback)
                return "queued"
            callback()
        a.root.after.side_effect = after
        a.root.destroy.side_effect = lambda: order.append("destroy")
        a._flush_mister_sram_in_background = lambda target: order.append("save") or True
        a._pause_tracker_bridge_for_fxpak_files = lambda: order.append("pause") or a.worker
        a.worker.stop.side_effect = lambda **kw: order.append("stop")
        def run_thread(**kwargs):
            return SimpleNamespace(start=lambda: kwargs["target"](*kwargs.get("args", ())))
        def tick(_):
            a.root.destroy.assert_not_called()
            a.worker.stop.assert_not_called()
            delayed.pop()()
        with patch.object(t.threading, "Thread", side_effect=run_thread), patch.object(t.time, "sleep", side_effect=tick):
            a._schedule_mister_sram_save_after_level(dict(mister_profile="Nano", mister_host="nano.invalid",
                mister_ssh_fingerprint="unit-a", rom_path=a.worker.previous_rom_path, sram_payload=b"x"*2048))
            a.shutdown()
        self.assertEqual(order, ["save", "pause", "stop", "destroy"])
        self.assertTrue(a.mister_sram_receipt.result())
        a.root.after_cancel.assert_not_called()

    def test_failed_checkpoint_keeps_window_open_and_does_not_run_updater(self):
        a = self.app
        a.root.after.side_effect = lambda _, fn: fn()
        a._pause_for_mister_switch = Mock(side_effect=RuntimeError("Unconfirmed checkpoint"))
        with patch.object(t.threading, "Thread", side_effect=lambda **kw: SimpleNamespace(start=kw["target"])), \
                patch.object(t.subprocess, "Popen") as spawn:
            a.shutdown()
            a._ask_localized_yes_no.assert_called_once()
            self.assertFalse(a._mister_exit_pending)
            a._launch_update_package(Path("test-updater.exe"))
            a._run_verified_rollback(Path("rollback.ps1"), Path("previous.exe"), "unused")
            spawn.assert_not_called()
        a.worker.stop.assert_not_called()
        a.root.destroy.assert_not_called()

    def test_repeated_close_does_not_start_two_waiters(self):
        self.app.worker.mister_sram_receipt = Future()
        with patch.object(t.threading, "Thread") as thread:
            self.app.shutdown()
            self.app.shutdown()
            thread.assert_called_once()
            self.app.root.destroy.assert_not_called()

    def test_profile_switch_reconnects_before_using_new_credentials(self):
        a = self.app
        a.refresh_tracker = Mock()
        a.config.update(active_mister_profile="Other", mister_host="other.invalid")
        a._sync_mister_tracking_profile()
        a.refresh_tracker.assert_called_once()
        self.assertEqual(a.worker.config["active_mister_profile"], "Nano")
        self.assertEqual(a.worker.config["mister_host"], "nano.invalid")

    def test_setup_does_not_follow_another_console(self):
        worker = t.TrackerWorker.__new__(t.TrackerWorker)
        worker.config = self.app.config.copy()
        worker.mister_profile_pinned = True
        with patch.object(t, "online_mister_profile") as probe:
            worker.auto_select_mister_connection()
            probe.assert_not_called()
        ui = inspect.getsource(t.TrackerApp.open_mister_setup)
        self.assertIn('profile_box.configure(state="disabled" if busy else "readonly")', ui)
        self.assertIn("or profile_var.get() != loaded_profile_name", ui)
        self.assertIn("persist_mister_profile_fields(\n                            loaded_profile_name,", ui)

    def test_missing_path_uses_new_cartridge_header_and_never_stale_mister_hint(self):
        worker = t.TrackerWorker.__new__(t.TrackerWorker)
        worker.config = self.app.config.copy()
        key = t.platform_mapping_key(worker.config, "MiSTer")
        worker.config["platform_last_roms"] = {key: {"path": "/media/fat/games/SNES/Old.sfc"}}
        worker.send_request = Mock()
        worker.read_memory = Mock(return_value=b"\x14")
        worker.read_loaded_rom_header_title = Mock(return_value="New game")
        def get(*info):
            return worker.get_loaded_rom_path(SimpleNamespace(recv=lambda: json.dumps({"Results":list(info)})))
        self.assertEqual(get("MiSTer"), "memory://New game.sfc")
        self.assertEqual(get("NO_ROM_READ"), "")
        self.assertEqual(get("NO_ROM_READ", "/media/fat/games/SNES/New.sfc"), "/media/fat/games/SNES/New.sfc")

    def test_updater_is_self_contained_and_verifies_rollback_before_claiming_success(self):
        src = (Path(__file__).resolve().parents[1] / "installer/SMWStreamTrackerUpdater.iss").read_text(encoding="utf-8")
        self.assertNotIn("buildbot.libretro.com", src)
        self.assertIn("GetSHA256OfFile(PreviousExecutable) <> PreviousAppHash", src)
        self.assertIn("GetSHA256OfFile(AppExecutable) = PreviousAppHash", src)
        self.assertIn("if RestorePreviousApp(PreviousExecutable, AppExecutable) then", src)
        self.assertIn("{cm:RestoreFailed}", src)


if __name__ == "__main__":
    unittest.main()

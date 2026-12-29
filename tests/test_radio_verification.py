"""Drive the radio helper with a fake WebView and its actual file bridge."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class Event:
    def __iadd__(self, fn):
        self.handler = fn
        return self

    def fire(self):
        self.handler()


class RadioVerificationTests(unittest.TestCase):
    def test_private_forms_do_not_share_or_clean_up_player_storage(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            webview = Mock()
            window = webview.create_window.return_value
            window.events = SimpleNamespace(before_load=Event(), closed=Event(), loaded=Event(),
                                            before_show=Event(), shown=Event())
            with patch.dict(sys.modules, webview=webview), patch.dict(tracker.os.environ), patch.object(
                tracker, "SMWC_WEBVIEW_STORAGE_DIR", folder
            ), patch.object(tracker, "_configure_windows_spc_player_identity"), patch.object(
                tracker, "_enable_windows_dpi_awareness"
            ):
                for mode, auto in (("login", False), ("review", False), ("login", True),
                                   ("browse", False), ("spc_player", False), ("radio", True)):
                    with self.subTest(mode=mode, auto=auto):
                        webview.start.reset_mock()
                        self.assertEqual(tracker._run_smwcentral_webview(
                            "https://www.smwcentral.net/?p=section&s=smwmusic",
                            mode=mode, payload={"automatic_login": auto}), 0)
                        webview.start.assert_called_once()
                        options = webview.start.call_args.kwargs
                        private = mode in ("login", "review") and not auto
                        self.assertEqual(options["private_mode"], private)
                        if private:
                            self.assertNotIn("storage_path", options)
                        else:
                            expected = folder / "SPCPlayerCache" if mode in ("radio", "spc_player") else folder
                            self.assertEqual(Path(options["storage_path"]), expected)

    def test_preload_waits_for_play_and_resumes_after_user_verification(self):
        self.run_verification(preload=True)

    def test_direct_play_opens_verification_once_and_resumes_without_another_click(self):
        self.run_verification(preload=False)

    def test_queued_preview_waits_for_user_verification_before_continuing(self):
        self.run_verification(preload=False, mode="spc_player")

    def run_verification(self, *, preload, mode="radio"):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            state = folder / "smw_tracker_spc_trial_state.json"
            command = folder / "smw_tracker_spc_trial_command.json"
            window = Mock()
            window.events = SimpleNamespace(before_load=Event(), closed=Event(), loaded=Event())
            verifying = threading.Event()
            verifying.set()
            activated = threading.Event()
            injected_during_verification = []
            attempts = []

            def evaluate(script):
                if script == tracker._smwcentral_verification_javascript():
                    attempts.append(1)
                    if len(attempts) == 1:
                        raise RuntimeError("page still loading")
                    return verifying.is_set()
                if verifying.is_set():
                    injected_during_verification.append(script[:60])
                if script == tracker._smwcentral_radio_javascript() or (
                        mode == "spc_player" and script == tracker._smwcentral_spc_player_javascript(
                            "en", "#0F1B2D", True)):
                    activated.set()
                if script == tracker._smwcentral_native_spc_state_javascript():
                    return {"ready": activated.is_set(), "title": "Test track"}
                return True

            def wait_for(condition):
                limit = time.monotonic() + 3
                while time.monotonic() < limit:
                    if condition():
                        return True
                    time.sleep(0.025)
                return False

            def current():
                try:
                    return json.loads(state.read_bytes())
                except (OSError, ValueError):
                    return {}

            window.evaluate_js.side_effect = evaluate
            webview = Mock()
            webview.create_window.return_value = window
            observed = []

            def start(**kwargs):
                window.events.loaded.fire()
                try:
                    observed.append(wait_for(lambda: current().get("verification_required")))
                    observed.append(not activated.is_set() and (not preload or not window.show.called))
                    if preload:
                        command.write_text(json.dumps({"id": "1", "action": "start_radio"}))
                    observed.append(wait_for(lambda: window.show.call_count == 1))
                    observed.append(not activated.is_set() and not injected_during_verification)
                    window.events.before_load.fire()
                    verifying.clear()
                    window.events.loaded.fire()
                    observed.append(wait_for(lambda: current().get("ready")))
                    observed.append(current().get("title") == "Test track")
                    observed.append(not current().get("verification_required"))
                finally:
                    window.events.closed.fire()

            webview.start.side_effect = start
            with patch.dict(sys.modules, webview=webview), patch.object(
                tracker, "SMWC_WEBVIEW_STORAGE_DIR", folder
            ), patch.object(tempfile, "gettempdir", return_value=temp), patch.object(
                tracker, "_configure_windows_spc_player_identity"
            ), patch.object(tracker, "_enable_windows_dpi_awareness"):
                status = tracker._run_smwcentral_webview(
                    "https://www.smwcentral.net/?p=section&s=smwmusic", mode=mode,
                    payload={"preload": preload, "native_panel": True, "queued": mode == "spc_player",
                             "player_state_path": str(state), "player_command_path": str(command)},
                )
            self.assertEqual(status, 0)
            self.assertEqual(observed, [True] * 7)
            self.assertFalse(webview.create_window.call_args.kwargs["frameless"])
            self.assertTrue(webview.create_window.call_args.kwargs["hidden"])
            window.show.assert_called_once()

    def test_active_verification_extends_timeout_without_publishing_a_fake_song(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.smwcentral_webview_process = Mock()
        app.smwcentral_webview_process.poll.return_value = None
        app.smwcentral_spc_launch_monotonic = time.monotonic() - 90
        app.smwcentral_spc_native_state = {"title": "Old song"}
        app.smwcentral_spc_native_widgets = {"canvas": Mock()}
        app.smwcentral_spc_overlay_host = Mock()
        app.smwcentral_spc_native_drag_origin = None
        app.smwcentral_spc_preloaded = False
        app.smwcentral_spc_ready_signal_path = app.smwcentral_spc_state_path = None
        app._read_smwcentral_spc_state = Mock(return_value={
            "verification_required": True, "updated_at": time.time(), "ready": False,
        })
        app.root = Mock()
        app._draw_smwcentral_native_spc_player = Mock()
        app._stop_smwcentral_webview_process = Mock()
        app._watch_smwcentral_spc_player_process()
        app._stop_smwcentral_webview_process.assert_not_called()
        self.assertNotIn("title", app.smwcentral_spc_native_state)
        self.assertTrue(app.smwcentral_spc_native_state["verification_required"])
        app._read_smwcentral_spc_state.return_value = {"ready": True, "title": "New song"}
        app._watch_smwcentral_spc_player_process()
        self.assertFalse(app.smwcentral_spc_native_state.get("verification_required"))
        self.assertEqual(app.smwcentral_spc_native_state["title"], "New song")
        self.assertEqual(app.smwcentral_spc_launch_monotonic, 0)

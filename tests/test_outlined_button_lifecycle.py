import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest import mock


MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
)


def load_tracker_module():
    spec = importlib.util.spec_from_file_location(
        "smw_tracker_outlined_button_lifecycle_test",
        MODULE_PATH,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class OutlinedButtonLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = load_tracker_module()

    def test_delayed_work_skips_closed_pages_and_runs_on_live_pages(self):
        root = self.tracker.tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        old = self.tracker.tk.Frame(root)
        live = self.tracker.tk.Frame(root)
        calls = []
        for delay in (0, "idle"):
            self.tracker._while_open(old, delay, lambda: calls.append("old"))
            self.tracker._while_open(live, delay, lambda: calls.append("live"))
        old.destroy()
        root.update()
        self.assertEqual(calls, ["live", "live"])

    def test_pause_button_targets_worker_timer_action(self):
        worker = mock.Mock(spec=self.tracker.TrackerWorker)
        self.tracker.TrackerApp.toggle_pause_timers(types.SimpleNamespace(worker=worker))
        worker.toggle_both_timers.assert_called_once_with()

    def test_child_unmap_does_not_reenter_selector_during_dashboard_teardown(self):
        tracker = self.tracker
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = tracker.tk.Tk()
        app.root.withdraw()
        self.addCleanup(app.root.destroy)
        combo = app.main_hack_selector_combo = tracker.ttk.Combobox(app.root)
        app.main_hack_selector_var = tracker.tk.StringVar(app.root, value="Demo")
        app.main_hack_selector_selected_label = "Demo"
        app._ui_px = int
        event = types.SimpleNamespace(type=tracker.tk.EventType.Unmap, widget=tracker.tk.Frame(app.root))
        with mock.patch.object(combo, "update_idletasks") as flush, mock.patch.object(
                combo, "configure", wraps=combo.configure) as configure:
            app._dismiss_main_hack_selector_popup(event)
            configure.assert_not_called()
            event.widget = app.root
            app._dismiss_main_hack_selector_popup(event)
            configure.assert_called_once()
            flush.assert_not_called()

    def test_redraw_stops_when_button_is_already_destroyed(self):
        button = types.SimpleNamespace(
            winfo_exists=lambda: False,
            _redraw_existing=lambda _event=None: self.fail(
                "A destroyed button must not be redrawn"
            ),
        )

        self.tracker.OutlinedButton._redraw(button)

    def test_redraw_ignores_destroy_race_after_existence_check(self):
        button = types.SimpleNamespace()
        button.winfo_exists = lambda: True
        button.delete = lambda _tag: (_ for _ in ()).throw(
            self.tracker.tk.TclError(
                'invalid command name ".!toplevel.!outlinedbutton"'
            )
        )
        button._redraw_existing = types.MethodType(
            self.tracker.OutlinedButton._redraw_existing,
            button,
        )

        self.tracker.OutlinedButton._redraw(button)


if __name__ == "__main__":
    unittest.main()

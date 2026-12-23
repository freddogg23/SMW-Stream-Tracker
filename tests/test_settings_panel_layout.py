"""Exercise the Settings geometry helpers without launching the tracker."""

import inspect
import re
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class SettingsPanelLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Tk display unavailable: {error}") from error
        cls.root.withdraw()
        cls.addClassCleanup(cls.root.destroy)
        cls.app = object.__new__(tracker.TrackerApp)
        cls.app.main_ui_scale = 1.0

    def setUp(self):
        self.form = tk.Frame(self.root)
        self.form.place(x=0, y=0, width=480)
        self.form.columnconfigure(1, weight=1)
        self.addCleanup(self.form.destroy)

    def configure_callback(self, widget, binder, *args, **kwargs):
        # A withdrawn root does not deliver Configure events consistently.
        with patch.object(widget, "bind") as bind:
            binder(widget, *args, **kwargs)
        self.assertEqual(bind.call_args.args[0], "<Configure>")
        return bind.call_args.args[1]

    def test_settings_grid_reflows_without_losing_entry_or_padding(self):
        original_scale = self.root.tk.call("tk", "scaling")
        self.addCleanup(self.root.tk.call, "tk", "scaling", original_scale)
        title = tk.Label(self.form, text="Connection")
        title.grid(row=0, column=0, columnspan=2, sticky="ew")
        label = tk.Label(self.form, text="Song reward scene")
        label.grid(row=1, column=0, sticky="w", padx=(0, 12))
        entry = tk.Entry(self.form)
        entry.insert(0, "SNES Scene")
        entry.grid(row=1, column=1, sticky="ew", pady=(3, 2))
        cells = (title, label, entry)
        original = [widget.grid_info() for widget in cells]
        arrange = self.configure_callback(self.form, self.app._stack_settings_rows, 520)
        for scale in (1.333, 2.0, 2.667):
            with self.subTest(scale=scale):
                self.root.tk.call("tk", "scaling", scale)
                arrange(SimpleNamespace(width=round(460 * scale / 1.333)))
                self.assertEqual([widget.grid_info()["row"] for widget in cells], [0, 1, 2])
                self.assertTrue(all(widget.grid_info()["columnspan"] == 2 for widget in cells))
                arrange(SimpleNamespace(width=1600))
                self.assertEqual([widget.grid_info() for widget in cells], original)
                self.assertEqual(entry.get(), "SNES Scene")

    def test_streamerbot_title_and_icon_stay_together_above_both_buttons(self):
        items = [tk.Frame(self.form) for _ in range(4)]
        for col, item in enumerate(items):
            item.grid(row=0, column=col, sticky="e")
        arrange = self.configure_callback(
            self.form, self.app._stack_settings_rows, 730, keep_title=True
        )
        arrange(SimpleNamespace(width=410))
        self.assertEqual([item.grid_info()["row"] for item in items], [0, 1, 2, 0])
        self.assertEqual(items[0].grid_info()["columnspan"], 3)
        self.assertEqual(items[3].grid_info()["column"], 3)
        arrange(SimpleNamespace(width=2000))
        self.assertEqual([item.grid_info()["column"] for item in items], [0, 1, 2, 3])

    def test_compound_checkbox_wraps_beside_indicator_and_recovers(self):
        check = tracker.MarioCheckbutton(
            self.form, text="Allow Streamer.bot to control the tracker", anchor="w",
            font=("Segoe UI", 10, "bold"),
        )
        check.grid(row=0, column=1, sticky="ew")
        fit = self.configure_callback(check, self.app._wrap_settings_text)
        natural = check.winfo_reqheight()
        fit(SimpleNamespace(width=165))
        self.assertLessEqual(check.winfo_reqwidth(), 165)
        self.assertGreater(check.winfo_reqheight(), natural)
        fit(SimpleNamespace(width=1300))
        self.assertEqual(check.winfo_reqheight(), natural)

    def test_checked_rows_keep_the_theme_background_and_readable_hover_text(self):
        dark = tracker.STREAM_DESK_DARK
        light = tracker.STREAM_DESK_LIGHT
        for options in ({}, {"selectcolor": "#FFFFFF"}):
            with self.subTest(options=options):
                value = tk.BooleanVar(self.form, True)
                check = tracker.MarioCheckbutton(
                    self.form, text="Show dashboard banner", variable=value,
                    bg=dark["surface_alt"], fg=dark["text_strong"], **options,
                )
                for palette in (dark, light, dark):
                    self.app._apply_widget_appearance(check, dark=palette is dark)
                    # Empty selectcolor tells Tk to paint the row with its own
                    # background. Only the custom indicator should change.
                    self.assertEqual(str(check["selectcolor"]), "")
                    self.assertEqual(check["background"], palette["surface_alt"])
                    self.assertEqual(check["activebackground"], check["background"])
                    self.assertEqual(check["foreground"], palette["text_strong"])
                    self.assertEqual(check["activeforeground"], check["foreground"])
                    self.assertNotEqual(check["image"], check["selectimage"])
                    self.assertTrue(value.get())
                    check.invoke()
                    self.assertFalse(value.get())
                    check.invoke()

    def test_platform_setup_options_and_automation_use_distinct_rows(self):
        source = inspect.getsource(tracker.TrackerApp._open_settings_dialog)
        rows = [
            re.findall(rf"{name}\.grid_configure\(row=(\d+)\)", source)
            for name in ("platform_setup_section", "options_frame", "automation_card")
        ]
        self.assertEqual(list(zip(*rows)), [("4", "5", "6"), ("2", "3", "4")])

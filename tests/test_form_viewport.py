"""Check real Tk geometry when forms expand or move to a smaller monitor."""

import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class FormViewportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Tk display unavailable: {error}") from error
        cls.addClassCleanup(cls.root.destroy)
        cls.root.overrideredirect(True)
        cls.root.attributes("-alpha", 0)
        cls.root.geometry("650x490+0+0")
        cls.root.update_idletasks()

    def viewport(self, **options):
        view = tracker._FormViewport(self.root, bg="#202020", step=18, **options)
        self.addCleanup(view.destroy)
        view.place(x=0, y=0, width=480, height=240)
        form = tk.Frame(view.canvas)
        view.attach(form)
        return view, form

    def test_expanding_and_hiding_options_updates_the_scroll_range(self):
        view, form = self.viewport(max_width=320)
        tk.Frame(form, height=160).pack(fill="x")
        self.root.update_idletasks()
        self.assertFalse(view.bar.winfo_ismapped())
        self.assertEqual(form.winfo_width(), 320)
        self.assertEqual(form.winfo_x(), 80)
        extra = tk.Frame(form, height=250)
        extra.pack(fill="x")
        self.root.update_idletasks()
        self.assertTrue(view.bar.winfo_ismapped())
        view.canvas.yview_moveto(1)
        self.root.update_idletasks()
        self.assertEqual(extra.winfo_rooty() + extra.winfo_height(),
                         view.canvas.winfo_rooty() + view.canvas.winfo_height())
        extra.pack_forget()
        self.root.update_idletasks()
        self.assertFalse(view.bar.winfo_ismapped())
        self.assertEqual(view.canvas.yview(), (0.0, 1.0))

    def test_shrinking_preserves_input_and_reveals_keyboard_focus(self):
        view, form = self.viewport(min_width=600, min_height=400)
        entry = ttk.Combobox(form)
        entry.set("SNES Scene")
        entry.place(x=480, y=345, width=110, height=32)
        self.root.update_idletasks()
        self.assertTrue(view.horizontal.winfo_ismapped())
        self.assertTrue(view.bar.winfo_ismapped())
        self.assertFalse(view._contains(entry, wheel=True))
        view._focus(SimpleNamespace(widget=entry))
        self.root.update_idletasks()
        self.assertLessEqual(entry.winfo_rootx() + entry.winfo_width(),
                             view.canvas.winfo_rootx() + view.canvas.winfo_width())
        self.assertLessEqual(entry.winfo_rooty() + entry.winfo_height(),
                             view.canvas.winfo_rooty() + view.canvas.winfo_height())
        view.place_configure(width=600, height=400)
        self.root.update_idletasks()
        self.assertFalse(view.horizontal.winfo_ismapped())
        self.assertFalse(view.bar.winfo_ismapped())
        self.assertEqual(entry.get(), "SNES Scene")

    def test_wheel_over_native_dropdown_does_not_scroll_the_form(self):
        view, _ = self.viewport(min_height=600)
        self.root.update_idletasks()
        self.assertTrue(view.bar.winfo_ismapped())
        before = view.canvas.yview()
        with patch.object(view, "winfo_containing", side_effect=KeyError("popdown")):
            self.assertIsNone(view._wheel(SimpleNamespace(x_root=5, y_root=10, delta=-120)))
        self.assertEqual(view.canvas.yview(), before)

    def test_long_explanation_rewraps_and_still_reaches_final_action(self):
        view, form = self.viewport()
        label = tk.Label(form, text="This is a longer description. " * 40, padx=12)
        tracker.TrackerApp._wrap_to_label_width(label)
        label.pack(fill="x")
        button = ttk.Button(form, text="Recheck")
        button.pack()
        self.root.update_idletasks()
        original_height = label.winfo_height()
        view.place_configure(width=290)
        self.root.update_idletasks()
        self.assertGreater(label.winfo_height(), original_height)
        self.assertLessEqual(label.winfo_reqwidth(), label.winfo_width())
        self.assertTrue(button.winfo_ismapped())
        self.assertEqual(button.winfo_height(), button.winfo_reqheight())
        view.canvas.yview_moveto(1)
        self.root.update_idletasks()
        self.assertEqual(button.winfo_rooty() + button.winfo_height(),
                         view.canvas.winfo_rooty() + view.canvas.winfo_height())

    def test_destroy_removes_only_its_own_hooks(self):
        before = self.root.bind("<MouseWheel>")
        view, _ = self.viewport()
        self.assertNotEqual(before, self.root.bind("<MouseWheel>"))
        view.destroy()
        self.assertEqual(before.strip(), self.root.bind("<MouseWheel>").strip())


class DialogBoundsTests(unittest.TestCase):
    def test_caption_and_buttons_stay_in_secondary_monitor_work_area(self):
        app = object.__new__(tracker.TrackerApp)
        app._monitor_work_area_for_widget = lambda owner: (-1280, -120, 0, 600)
        app._ui_px = lambda px: px * 2
        owner = SimpleNamespace(
            winfo_rootx=lambda: -340, winfo_rooty=lambda: 300,
            winfo_width=lambda: 1600, winfo_height=lambda: 900,
        )
        width, height, x, y = app._dialog_bounds(owner, 1700, 1480)
        self.assertGreaterEqual(x, -1280)
        self.assertGreaterEqual(y, -120)
        self.assertLessEqual(x + width, 0)
        self.assertLessEqual(y + height + 72, 600)

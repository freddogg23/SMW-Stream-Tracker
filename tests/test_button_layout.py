"""Measure the actual canvas items, including changes after construction."""

import tkinter as tk
import unittest

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class ButtonLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            root = cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Tk display unavailable: {error}") from error
        root.withdraw()
        root.geometry("1024x512")
        cls.addClassCleanup(root.destroy)

    def button(self, text, **options):
        button = tracker.OutlinedButton(self.root, text, None, **options)
        self.addCleanup(button.destroy)
        button.place(x=0, y=0)
        return button

    def render(self, button, **geometry):
        button.place_configure(**geometry)
        # Withdrawn windows do not receive every Configure event. Settle the
        # requested row height, then paint at the actual allocated size.
        for _ in range(2):
            self.root.update_idletasks()
            button._redraw_existing()
        for item in button.find_all():
            if button.type(item) == "text":
                x1, y1, x2, y2 = button.bbox(item)
                self.assertGreaterEqual(min(x1, y1), 2)
                self.assertLessEqual(x2, button.winfo_width() - 2)
                self.assertLessEqual(y2, button.winfo_height() - 2)
        return [item for item in button.find_all() if button.type(item) == "text"]

    def test_padding_icon_and_caption_stay_aligned_at_different_scalings(self):
        original = self.root.tk.call("tk", "scaling")
        self.addCleanup(self.root.tk.call, "tk", "scaling", original)
        for scale in (1.333, 2.0, 2.667):
            self.root.tk.call("tk", "scaling", scale)
            icon = tk.PhotoImage(master=self.root, width=20, height=22)
            button = self.button("Übernehmen", image=icon, stream_style=True)
            for side in ("left", "right"):
                with self.subTest(scale=scale, side=side):
                    button.configure(compound=side)
                    text = self.render(button, width=371)[0]
                    image = next(i for i in button.find_all() if button.type(i) == "image"
                                 and button.itemcget(i, "image") == str(icon))
                    first, second = ((image, text) if side == "left" else (text, image))
                    left, right = button.bbox(first), button.bbox(second)
                    self.assertGreaterEqual(right[0] - left[2], 3)
                    self.assertAlmostEqual((left[0] + right[2]) / 2, 371 / 2, delta=1.5)
                    self.assertAlmostEqual(sum(left[1::2]) / 2, sum(right[1::2]) / 2, delta=1.5)

    def test_narrow_button_wraps_then_restores_font_and_icon(self):
        title = "Check Cloud Catalog"
        icon = tk.PhotoImage(master=self.root, width=16, height=16)
        button = self.button(title, image=icon, stream_style=True)
        natural_height = button.winfo_reqheight()
        narrow = button._font.measure("Check Cloud") + 20
        text = self.render(button, width=narrow)[0]
        self.assertEqual(button.itemcget(text, "text"), title)
        self.assertGreater(button.winfo_height(), natural_height)
        self.assertGreaterEqual(button._layout[1].actual("size"), 9)
        wide = button.winfo_reqwidth() + 40
        text = self.render(button, width=wide)[0]
        self.assertEqual(button.winfo_height(), natural_height)
        self.assertEqual(button.itemcget(text, "font"), str(button._font))
        self.assertIsNotNone(button._layout[-1])

    def test_font_translation_and_image_changes_respect_fixed_width(self):
        button = self.button("OK", fixed_pixel_width=180, width=13)
        button.config(text="Enregistrer les paramètres", font=("Segoe UI", 11, "bold"),
                      padx=5, pady=3, background="#17465e", foreground="#ffffff")
        text = self.render(button)[-1]
        self.assertEqual(button.itemcget(text, "text"), button.cget("text"))
        self.assertEqual(button.winfo_reqwidth(), 180)
        self.assertEqual(button.cget("width"), 13)
        self.assertEqual(button.cget("padx"), 5)
        self.assertEqual(button.cget("bg"), "#17465e")
        self.assertEqual(button.cget("fg"), "#ffffff")
        icon = tk.PhotoImage(master=self.root, width=27, height=64)
        button.configure(text="OK", image=icon)
        self.render(button)
        self.assertGreaterEqual(button.winfo_height(), 64 + 6)
        self.assertEqual(button.winfo_reqwidth(), 180)

    def test_multiline_caption_and_notification_badge_do_not_collide(self):
        button = self.button("Refresh\nWaiting Hacks", stream_style=True, width=1)
        button.set_notification_badge(True)
        text = self.render(button)[0]
        self.assertEqual(button.itemcget(text, "justify"), "center")
        self.assertGreaterEqual(button.winfo_height(), 2 * button._font.metrics("linespace"))
        self.assertLess(button.bbox(text)[2], button.bbox("notification_badge")[0])

    def test_small_transitional_geometry_never_mutates_the_full_caption(self):
        button = self.button("Install or Configure RetroArch", stream_style=True)
        for width in (1, 3, 12, 55):
            self.render(button, width=width, height=34)
        text = self.render(button, width=500, height=64)[0]
        self.assertEqual(button.itemcget(text, "text"), "Install or Configure RetroArch")

    def test_short_fixed_toolbar_at_high_dpi_keeps_the_label_visible(self):
        original = self.root.tk.call("tk", "scaling")
        self.addCleanup(self.root.tk.call, "tk", "scaling", original)
        self.root.tk.call("tk", "scaling", 2.667)
        icon = tk.PhotoImage(master=self.root, width=18, height=18)
        button = self.button("Check Cloud Catalog", image=icon, stream_style=True)
        for height in (24, 30, 32, 36, 48, 64):
            with self.subTest(height=height):
                text = self.render(button, width=360, height=height)[0]
                self.assertEqual(button.itemcget(text, "text"), button.cget("text"))

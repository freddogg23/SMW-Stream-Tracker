"""Check the actual Tk button surface and pointer bindings without running the app."""
from types import SimpleNamespace
import tkinter as tk
from unittest import TestCase, mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class ButtonHoverTests(TestCase):
    def setUp(self):
        root = self.root = tk.Tk()
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        root.geometry("260x128+0+0")
        self.errors = []
        root.report_callback_exception = lambda *args: self.errors.append(args[1])

    def button(self, *, stream=True, **kwargs):
        kwargs.setdefault("bg", tracker.STREAM_DESK["action"])
        kwargs.setdefault("activebackground", tracker.STREAM_DESK["selected"])
        self.command = mock.Mock()
        button = tracker.OutlinedButton(self.root, "Test", self.command, corner_radius=16,
                                        stream_style=stream, **kwargs)
        button.place(x=40, y=20, width=180, height=60)
        self.root.update()
        self.assertFalse(self.errors)
        return button

    def sidebar(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = self.root
        app.main_ui_scale = 1.
        app.update_available_version = "test"
        app._translate_ui_text = str
        self.root.geometry("320x540+0+0")
        app._build_navigation_rail()
        self.root.update()
        self.addCleanup(app._hide_pointer_tooltip)
        return app

    def test_sidebar_hover_keeps_icons_badges_selection_and_focus(self):
        app = self.sidebar()
        button = app.navigation_rail_buttons["settings"]
        home = app.navigation_rail_buttons["home"]
        items = button.find_all()
        self.assertTrue(button.find_withtag("update_badge"))
        with mock.patch.object(app, "_draw_stream_desk_icon") as draw:
            for _ in range(3):
                button.event_generate("<Enter>")
                self.assertEqual(button.itemcget("rail_highlight", "state"), "normal")
                button.event_generate("<Leave>")
                self.assertEqual(button.itemcget("rail_highlight", "state"), "hidden")
            home.event_generate("<Enter>")
            home.event_generate("<Leave>")
            self.assertNotEqual(home.itemcget("rail_highlight", "state"), "hidden")
            self.assertTrue(home.find_withtag("rail_selection"))
            self.assertEqual(button.find_all(), items)
            draw.assert_not_called()
        button.event_generate("<FocusIn>")
        button.event_generate("<Enter>")
        button.event_generate("<Leave>")
        self.assertNotEqual(button.itemcget("rail_highlight", "state"), "hidden")
        button.event_generate("<FocusOut>")
        self.assertEqual(button.itemcget("rail_highlight", "state"), "hidden")
        self.assertFalse(self.errors)

    def test_sidebar_tooltip_tracks_pointer_without_flushing_idle_tasks(self):
        app = self.sidebar()
        button = app.navigation_rail_buttons["library"]
        with mock.patch.object(self.root, "after") as delay:
            button.event_generate("<Enter>", x=3, y=4)
        _, show = delay.call_args.args
        with mock.patch.object(tk.Label, "update_idletasks") as flush:
            show()
            tooltip = app._pointer_tooltip_window
            self.assertEqual(tooltip.cget("text"), "Game Library")
            x = int(tooltip.place_info()["x"])
            button.event_generate("<Motion>", x=14, y=8)
            self.assertEqual(int(tooltip.place_info()["x"]), x+11)
            flush.assert_not_called()
        button.event_generate("<Leave>")
        self.assertFalse(tooltip.winfo_exists())
        self.assertFalse(self.errors)

    def test_motion_crossing_rounded_corners_updates_hover_without_extra_redraws(self):
        button = self.button()
        button.event_generate("<Enter>", x=2, y=2)
        self.assertFalse(button._hovered)
        self.assertEqual(str(button.cget("cursor")), "arrow")
        button.event_generate("<Motion>", x=20, y=2)
        self.assertTrue(button._hovered)
        self.assertEqual(str(button.cget("cursor")), "hand2")
        with mock.patch.object(button, "_redraw") as redraw:
            button.event_generate("<Motion>", x=21, y=3)
            button.event_generate("<Motion>", x=22, y=4)
            redraw.assert_not_called()
        button.event_generate("<Motion>", x=177, y=57)
        self.assertFalse(button._hovered)
        self.assertFalse(self.errors)

    def test_click_must_start_and_finish_on_the_painted_face(self):
        button = self.button()
        for x, y in ((2, 2), (177, 2), (2, 57), (177, 57), (0, 30), (90, 59), (180, 30)):
            with self.subTest(x=x, y=y):
                button.event_generate("<ButtonPress-1>", x=x, y=y)
                button.event_generate("<ButtonRelease-1>", x=90, y=30)
                button.event_generate("<ButtonPress-1>", x=90, y=30)
                button.event_generate("<ButtonRelease-1>", x=x, y=y)
                self.command.assert_not_called()
        button.event_generate("<ButtonPress-1>", x=90, y=30)
        button.event_generate("<ButtonRelease-1>", x=90, y=30)
        self.command.assert_called_once_with()
        self.assertFalse(self.errors)

    def test_disabled_and_unmapped_buttons_cancel_pending_presses(self):
        button = self.button(state="disabled")
        center = SimpleNamespace(x=90, y=30)
        self.assertEqual(str(button.cget("cursor")), "arrow")
        button._on_press(center)
        button._on_keyboard_activate()
        self.assertFalse(button._hovered)
        button.configure(state="normal")
        self.assertTrue(button._hovered)
        button._on_press(center)
        button.configure(state="disabled")
        self.assertFalse(button._hovered)
        button._on_enter(SimpleNamespace(x=2, y=2))
        button.configure(state="normal")
        self.assertFalse(button._hovered)
        self.assertEqual(str(button.cget("cursor")), "arrow")
        button._on_release(center)
        button._on_press(center)
        button.place_forget()
        self.root.update()
        self.assertFalse(button._hovered)
        self.assertFalse(button._pressed)
        self.command.assert_not_called()
        self.assertEqual(button._on_keyboard_activate(), "break")
        self.command.assert_called_once_with()
        self.assertFalse(self.errors)

    def test_neutral_and_selected_buttons_use_flat_readable_fills_and_keep_badges(self):
        for palette in (tracker.STREAM_DESK_DARK, tracker.STREAM_DESK_LIGHT):
            with mock.patch.dict(tracker.STREAM_DESK, palette):
                for role in ("action", "selected"):
                    with self.subTest(palette=palette["window"], role=role):
                        button = self.button(bg=palette[role])
                        button.set_notification_badge(True)
                        button._on_leave()
                        idle = button._current_background()
                        for hovered in (False, True):
                            if hovered:
                                button._on_enter(SimpleNamespace(x=90, y=30))
                                self.assertNotEqual(idle, button._current_background())
                            fill = button._current_background()
                            text = next(i for i in button.find_all() if button.type(i) == "text")
                            self.assertEqual(button.itemcget(text, "fill"), tracker.star_theme.button_ink(fill))
                            self.assertTrue(button.find_withtag("notification_badge"))
                            if button._shape_photo is not None:
                                image = tracker.ImageTk.getimage(button._shape_photo)
                                edge = image.getpixel((1, 30))
                                center = image.getpixel((90, 30))
                                self.assertTrue(all(abs(a-b) <= 3 for a, b in zip(edge[:3], center[:3])))
                        button.destroy()
        self.assertFalse(self.errors)

    def test_menu_and_fallback_surfaces_have_no_button_outline(self):
        with mock.patch.object(tracker, "ImageDraw", None):
            fallback = self.button()
            menu = tracker.RoundedMenuButton(self.root, text="Menu", width=6)
            menu.pack()
            self.root.update()
            for button in (fallback, menu):
                shape, = (i for i in button.find_all() if button.type(i) == "polygon")
                self.assertEqual(button.itemcget(shape, "outline"), "")
        self.assertFalse(self.errors)

"""First-run and modal UI tests without a live tracker, network or profile."""

import tkinter as tk
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as m
import smw_star_dialogs as dialogs


def descendants(parent):
    for child in parent.winfo_children():
        yield child
        yield from descendants(child)


class StarDialogsTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.attributes("-alpha", 0)
        self.root.geometry("1000x720+0+0")
        self.palette = dict(m.STREAM_DESK)
        self.errors = []
        self.root.report_callback_exception = lambda _, error, tb: self.errors.append(error)
        self.root.update_idletasks()
        app = self.app = m.TrackerApp.__new__(m.TrackerApp)
        app.root = self.root
        app.config = {"obs_capture_mode": True}
        app.main_ui_scale = 1
        app.appearance_var = tk.StringVar(self.root, "dark")
        app.app_language = "en"
        app._on_platform_selected = Mock()
        app._close_first_launch_welcome = Mock()
        app.welcome_setup_dialog = None
        app.platform_var = tk.StringVar(self.root, "MiSTer")
        app.platform_icon_photos = {
            key: tk.PhotoImage(master=self.root, width=108, height=72) for key in m.PLATFORM_OPTIONS
        }

    def tearDown(self):
        self.root.destroy()
        m.STREAM_DESK.update(self.palette)
        self.assertFalse(self.errors)

    def test_platform_selection_waits_for_acceptance_and_survives_resize(self):
        app = self.app
        app._offer_first_launch_welcome()
        self.root.update()
        dialog = app.welcome_setup_dialog
        buttons = [b for b in descendants(dialog) if isinstance(b, m.OutlinedButton)]
        names = {w.cget("text"): w for w in descendants(dialog)
                 if isinstance(w, tk.Label) and w.cget("text") in m.PLATFORM_OPTIONS}
        self.assertEqual(set(names), set(m.PLATFORM_OPTIONS))
        self.assertEqual(names["MiSTer"].cget("bg"), m.STREAM_DESK["selected"])
        names["RetroArch"].event_generate("<Button-1>")
        self.assertEqual(names["RetroArch"].cget("bg"), m.STREAM_DESK["selected"])
        self.assertEqual(app.platform_var.get(), "MiSTer")
        app._on_platform_selected.assert_not_called()
        for size in ("440x350", "1000x720"):
            self.root.geometry(size)
            self.root.update()
            self.assertTrue(all(button.winfo_ismapped() for button in buttons))
            self.assertEqual(names["RetroArch"].cget("bg"), m.STREAM_DESK["selected"])
        buttons[-1].invoke()
        app._close_first_launch_welcome.assert_not_called()
        args = app._on_platform_selected.call_args.kwargs
        self.assertEqual(args["requested_platform"], "RetroArch")
        args["on_selected"]("RetroArch")
        app._close_first_launch_welcome.assert_called_once_with(True)

    def test_postponing_setup_leaves_installer_choice_alone(self):
        self.app._offer_first_launch_welcome()
        self.root.update()
        children = list(descendants(self.app.welcome_setup_dialog))
        next(w for w in children if isinstance(w, tk.Label) and
             w.cget("text") == "FXPAK Pro").event_generate("<Button-1>")
        next(w for w in children if isinstance(w, m.OutlinedButton)).invoke()
        self.app._on_platform_selected.assert_not_called()
        self.app._close_first_launch_welcome.assert_called_once_with(False)

    def test_response_buttons_reflow_and_use_current_heading_colors(self):
        for mode in ("dark", "light"):
            self.app._activate_stream_desk_palette(mode)
            c = m.STREAM_DESK
            panel = tk.Frame(self.root)
            panel.pack(fill="both", expand=True)
            dialogs.heading(self.app, panel, c, name=m.APP_NAME, title="Error",
                            accent=c["red"], symbol="×")
            footer = tk.Frame(panel)
            footer.pack(fill="x")
            buttons = [tk.Frame(footer, width=w, height=42) for w in (180, 225, 210)]
            dialogs.actions(footer, buttons, int)
            for width in (660, 425, 350, 700):
                self.root.geometry(f"{width}x410")
                self.root.update()
                for button in buttons:
                    self.assertGreaterEqual(button.winfo_x(), 0)
                    self.assertLessEqual(button.winfo_x() + button.winfo_width(), width)
                    self.assertLessEqual(button.winfo_y() + button.winfo_height(), footer.winfo_height())
            label = next(w for w in descendants(panel) if isinstance(w, tk.Label))
            self.assertEqual(label.cget("fg"), c["red"])
            self.assertEqual(label.cget("bg"), c["surface_deep"])
            panel.destroy()

"""Offline regression checks for the small live dashboard."""

import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
import unittest

from smw_compact import CompactDashboard, dashboard_shortcut_allowed


class CompactModeTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        root.minsize(900, 640)
        root.geometry("1060x720+60+35")
        tk.Frame(root).pack(fill="x")
        tk.Frame(root).pack(side="left", fill="both", expand=True)
        root.update_idletasks()
        self.app = SimpleNamespace(
            root=root, _translate_ui_text=str, _ui_scale_percent=lambda: 100,
            _monitor_work_area_for_widget=lambda widget: (0, 0, 1920, 1032),
            _make_action_button=lambda host, **kw: tk.Button(
                host, text=kw["text"], command=kw["command"]),
            _exit_compact_mode=lambda: None,
            live_music=SimpleNamespace(line=tk.StringVar(root)),
        )
        for name in ("game", "game_timer", "level_timer", "total_death_counter", "death_counter",
                     "stream_dashboard_current_progress_label", "stream_dashboard_current_exit",
                     "mister_sram_dashboard_status", "platform"):
            setattr(self.app, name + "_var", tk.StringVar(root))
        self.colors = dict.fromkeys(("text", "text_strong", "green", "muted"), "white")
        self.colors.update(dict.fromkeys(("window", "surface_alt", "selected"), "black"))

    def test_toggle_preserves_layout_live_data_and_trace_count(self):
        root, app = self.root, self.app
        layout = [(widget, widget.pack_info()) for widget in root.pack_slaves()]
        original = (root.minsize(), root.geometry())
        for _ in range(2):
            view = CompactDashboard(app, self.colors)
            view.show()
            root.update_idletasks()
            self.assertEqual(root.pack_slaves(), [view.frame])
            self.assertLess(root.minsize()[0], 900)
            self.assertFalse(view.sram.winfo_manager())
            initial_height = root.minsize()[1]
            app.platform_var.set("MiSTer")
            root.update_idletasks()
            self.assertEqual(view.sram.winfo_manager(), "grid")
            self.assertGreater(root.minsize()[1], initial_height)
            app.platform_var.set("RetroArch")
            root.update_idletasks()
            self.assertEqual(root.minsize()[1], initial_height)
            app.total_death_counter_var.set("123")
            app.stream_dashboard_current_progress_label_var.set("Room number")
            app.stream_dashboard_current_exit_var.set("45")
            app.game_timer_var.set("02:17:42")
            app.live_music.line.set("Song title")
            root.update_idletasks()

            def labels(parent):
                for child in parent.winfo_children():
                    if isinstance(child, tk.Label):
                        yield child["text"]
                    yield from labels(child)

            self.assertTrue({"123", "Room number", "45", "02:17:42"} <= set(labels(view.frame)))
            view.restore()
            root.update_idletasks()
            self.assertEqual([(w, w.pack_info()) for w in root.pack_slaves()], layout)
            self.assertEqual((root.minsize(), root.geometry()), original)
            for variable in (app.game_var, app.live_music.line, app.platform_var,
                             app.mister_sram_dashboard_status_var):
                self.assertFalse(variable.trace_info())

    def test_shortcuts_ignore_text_controls_grabs_and_secondary_windows(self):
        root = self.root
        event = SimpleNamespace(widget=root)
        self.assertTrue(dashboard_shortcut_allowed(root, event))
        popup = tk.Toplevel(root)
        popup.withdraw()
        for widget in (tk.Entry(root), ttk.Combobox(root), tk.Text(root), tk.Spinbox(root), popup):
            self.assertFalse(dashboard_shortcut_allowed(root, SimpleNamespace(widget=widget)))
        root.grab_current = lambda: popup
        self.assertFalse(dashboard_shortcut_allowed(root, event))

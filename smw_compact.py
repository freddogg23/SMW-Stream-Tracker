"""Small live dashboard sharing the main tracker's data and window."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

from smw_dashboard_widgets import sram_badge


def dashboard_shortcut_allowed(root, event):
    """Leave editing, popup and dialog shortcuts alone."""
    try:
        if root.grab_current() is not None:
            return False
        for widget in (event.widget, root.focus_get()):
            if widget is None:
                continue
            if widget.winfo_toplevel() != root or widget.winfo_class() in {
                "Entry", "TEntry", "Text", "Spinbox", "TSpinbox", "TCombobox", "Listbox"
            }:
                return False
    except (KeyError, AttributeError, tk.TclError):
        return False
    return True


class CompactDashboard:
    """Temporarily replace the packed dashboard without rebuilding the tracker."""

    def __init__(self, app, colors):
        self.app = app
        self.root = app.root
        self.colors = colors
        self.bounds = app._monitor_work_area_for_widget(self.root)
        left, top, right, bottom = self.bounds
        display_scale = min((right - left) / 1920, (bottom - top) / 1032)
        self.scale = max(0.9, min(2, display_scale)) * app._ui_scale_percent() / 100
        self.traces = []
        self.frame = tk.Frame(self.root, bg=colors["window"], padx=self.px(12), pady=self.px(10))
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        self._build()

    def px(self, size):
        return max(1, round(size * self.scale))

    def _watch(self, variable, callback):
        self.traces.append((variable, variable.trace_add("write", callback)))
        callback()

    def _line(self, parent, variable, size, color, *, fallback="", bold=False):
        """Fit a game, song or save message and reveal its full text on hover."""
        colors = self.colors
        font = tkfont.Font(root=parent, family="Segoe UI", size=-self.px(size),
                           weight="bold" if bold else "normal")
        label = tk.Label(parent, width=1, font=font, fg=colors[color], bg=parent["bg"],
                         anchor="w", bd=0, padx=0, pady=0)
        tip = tk.Label(self.frame, textvariable=variable, bg=colors["selected"], fg=colors["text"],
                       justify="left", font=("Segoe UI", -self.px(14)), padx=self.px(8), pady=self.px(6))

        def fit(*_):
            text = " ".join(variable.get().split()) or fallback
            width = label.winfo_width()
            if font.measure(text) > width:
                low, high = 0, len(text)
                while low < high:
                    mid = (low + high + 1) // 2
                    if font.measure(text[:mid] + "…") <= width:
                        low = mid
                    else:
                        high = mid - 1
                text = text[:low].rstrip() + "…"
            label.configure(text=text)

        def reveal(_event):
            if label["text"].endswith("…") and variable.get():
                tip.configure(wraplength=max(1, self.frame.winfo_width() - self.px(52)))
                tip.place(relx=0.5, rely=0.5, anchor="center")
                tip.lift()

        label.bind("<Configure>", fit)
        label.bind("<Enter>", reveal)
        label.bind("<Leave>", lambda _event: tip.place_forget())
        self._watch(variable, fit)
        return label

    def _build(self):
        app, colors, px = self.app, self.colors, self.px
        tr = app._translate_ui_text
        header = tk.Frame(self.frame, bg=colors["window"])
        header.grid(row=0, column=0, sticky="ew", pady=(0, px(10)))
        header.columnconfigure(0, weight=1)
        self._line(header, app.game_var, 19, "text_strong", bold=True).grid(
            row=0, column=0, sticky="ew", padx=(0, px(10)))
        app._make_action_button(
            header, text=tr("Full dashboard"), command=app._exit_compact_mode,
            bg=colors["surface_alt"], active_bg=colors["selected"], width=0, font_size=9, pad_y=4,
        ).grid(row=0, column=1, sticky="e")

        stats = tk.Frame(self.frame, bg=colors["window"])
        stats.grid(row=1, column=0, sticky="nsew")
        for column in range(3):
            stats.columnconfigure(column, weight=1, uniform="compact_stats")
        for row in range(2):
            stats.rowconfigure(row, weight=1, uniform="compact_stats")
        for row, col, title, value in (
            (0, 0, "Game Time", app.game_timer_var),
            (1, 0, "Level Time", app.level_timer_var),
            (0, 1, "Game Deaths", app.total_death_counter_var),
            (1, 1, "Level Deaths", app.death_counter_var),
            (0, 2, app.stream_dashboard_current_progress_label_var, app.stream_dashboard_current_exit_var),
        ):
            tile = tk.Frame(stats, bg=colors["surface_alt"], pady=px(5))
            tile.grid(row=row, column=col, sticky="nsew", rowspan=2 if col == 2 else 1,
                      padx=(px(6) if col else 0, 0), pady=(px(6) if row else 0, 0))
            detail = tk.Frame(tile, bg=tile["bg"])
            detail.pack(expand=True)
            caption = {"text": tr(title)} if isinstance(title, str) else {"textvariable": title}
            tk.Label(detail, **caption, fg=colors["muted"], bg=tile["bg"],
                     font=("Segoe UI", -px(13), "bold"), pady=0).pack()
            tk.Label(detail, textvariable=value, fg=colors["text_strong" if col == 1 else "green"],
                     bg=tile["bg"], font=("Segoe UI", -px(23 if col == 2 else 20), "bold"), pady=0).pack()

        self._line(self.frame, app.live_music.line, 14, "text",
                   fallback=tr("Waiting for game music")).grid(row=2, column=0, sticky="ew", pady=(px(9), 0))
        self.sram = tk.Frame(self.frame, bg=colors["window"])
        self.sram.grid(row=3, column=0, sticky="ew", pady=(px(5), 0))
        self.sram.columnconfigure(1, weight=1)
        self.sram_label = tk.Label(self.sram, text="MiSTer SRAM", bg=self.sram["bg"], fg=colors["muted"],
                                   font=("Segoe UI", -px(13), "bold"), padx=px(6), pady=px(2))
        self.sram_label.grid(row=0, column=0)
        # Match the badge height so a failure doesn't resize the compact window.
        self.sram_save = tk.Button(
            self.sram, command=lambda: app._manual_mister_sram_save(),
            font=("Segoe UI", -px(13), "bold"), padx=px(8), pady=0, relief="flat", bd=0,
            bg=colors["selected"], fg=colors["text_strong"], activebackground=colors["surface_alt"],
            activeforeground=colors["text_strong"], disabledforeground=colors["muted"],
            highlightthickness=1, highlightbackground=colors["selected"], highlightcolor=colors["text"],
        )
        self._watch(app.mister_sram_dashboard_status_var, self._sync_sram)
        self._line(self.sram, app.mister_sram_dashboard_status_var, 13, "text").grid(
            row=0, column=1, sticky="ew", padx=(px(8), 0))
        self._watch(app.platform_var, self._sync_platform)

    def _sync_sram(self, *_):
        badge = sram_badge(self.app)
        if badge:
            tone, label, _ = badge
            self.sram_label.configure(text="MiSTer SRAM   " + label, bg=self.colors[tone],
                                      fg=self.colors["window"])
        if badge and badge[0] == "red" and self.app.platform_var.get() == "MiSTer":
            pending = getattr(self.app, "_mister_manual_save_pending", False)
            self.sram_save.configure(
                text=self.app._translate_ui_text("Saving…" if pending else "Save now"),
                state="disabled" if pending else "normal", cursor="arrow" if pending else "hand2",
            )
            self.sram_save.grid(row=0, column=2, padx=(self.px(8), 0))
        else:
            self.sram_save.grid_remove()

    def _sync_platform(self, *_):
        self._sync_sram()
        visible = self.app.platform_var.get() == "MiSTer"
        if visible == bool(self.sram.winfo_manager()):
            return
        if visible:
            self.sram.grid()
        else:
            self.sram.grid_remove()
        if self.frame.winfo_manager():
            # A platform change can arrive from an external action while the
            # dashboard is compact. Keep any extra height the user has added.
            root = self.root
            width, height = root.minsize()
            delta = (self.sram.winfo_reqheight() + self.px(5)) * (1 if visible else -1)
            was_at_minimum = root.state() == "normal" and root.winfo_height() == height
            root.minsize(width, height + delta)
            if was_at_minimum:
                root.geometry(f"{root.winfo_width()}x{height + delta}")

    def show(self, startup=False):
        root = self.root
        self.previous_minimum = root.minsize()
        self.was_zoomed = startup or root.state() == "zoomed"
        self.packed = [(widget, widget.pack_info()) for widget in root.pack_slaves()]
        if root.state() == "zoomed":
            root.state("normal")
        root.update_idletasks()
        self.previous_geometry = root.geometry()
        for widget, _ in self.packed:
            widget.pack_forget()
        self.frame.pack(fill="both", expand=True)
        self.frame.lift()
        width = max(self.px(480), self.frame.winfo_reqwidth())
        height = self.frame.winfo_reqheight()
        left, top, right, bottom = self.bounds
        x = max(left, min(right - width - 16, root.winfo_x()))
        y = max(top, min(bottom - height - 48, root.winfo_y()))
        root.minsize(width, height)
        root.geometry(f"{width}x{height}+{x}+{y}")
        self.frame.focus_set()

    def restore(self):
        root = self.root
        for variable, trace in self.traces:
            variable.trace_remove("write", trace)
        self.frame.destroy()
        if root.state() == "zoomed":
            root.state("normal")
        for widget, options in self.packed:
            widget.pack(**options)
        root.minsize(*self.previous_minimum)
        root.geometry(self.previous_geometry)
        if self.was_zoomed:
            root.state("zoomed")
        root.focus_set()

"""Live dashboard grid editing. Only Done or Save as writes layout preferences."""

from __future__ import annotations

from collections import deque
from copy import deepcopy
import tkinter as tk
import time

import smw_dashboard_layouts as layouts
from smw_dashboard_modes import MODE_TITLES
from smw_motion import FRAME_SECONDS, cancel_scroll, frame_delay
from smw_star_theme import button_ink
from smw_dashboard import (COLUMNS, MAX_TOP, ROW_HEIGHT, PANEL_TITLES, RUN_PARTS, RUN_STATS,
                           default_panel, minimum_span, normalize_panels)

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    Image = None


def bind_title_hold(title, edit):
    """Enter edit mode by holding a widget title. Short clicks are harmless."""
    pending = None

    def stop(_event):
        nonlocal pending
        if pending is not None:
            title.after_cancel(pending)
            pending = None

    def activate():
        nonlocal pending
        pending = None
        if title.winfo_ismapped():
            edit()

    def start(event):
        nonlocal pending
        stop(event)
        pending = title.after(475, activate)

    title.bind("<ButtonPress-1>", start, add="+")
    for sequence in ("<ButtonRelease-1>", "<Leave>", "<Unmap>", "<Destroy>"):
        title.bind(sequence, stop, add="+")


class DashboardDraft:
    """Keep gameplay and background settings saves independent of unsaved edits."""

    def __init__(self, config):
        self.panels = normalize_panels(config.get("dashboard_panels"), config.get("dashboard_show_banner", True))
        self.unavailable = set()

    @property
    def show_banner(self):
        return self.item("banner")["visible"]

    @show_banner.setter
    def show_banner(self, visible):
        self.item("banner")["visible"] = visible

    def visible(self):
        return [p for p in self.panels if p["visible"] and p["id"] not in self.unavailable]

    def item(self, key):
        return next(row for row in self.panels if row["id"] == key)

    def set_visible(self, key, visible):
        self.item(key)["visible"] = visible
        if visible and all(self.item(part)["visible"] for part in RUN_PARTS):
            # An empty Current run has nothing left to show. Explicitly adding
            # it again reunites its parts, keeping their sizes for next time.
            for part in (RUN_PARTS if key == "run" else ("run",)):
                self.item(part)["visible"] = False

    def split_run(self):
        """Move only the remaining grouped items, keeping custom cards in place."""
        parts = [self.item(key) for key in RUN_PARTS if not self.item(key)["visible"]]
        for item in parts:
            self.panels.remove(item)
            item["visible"] = True
        run = self.item("run")
        run["visible"] = False
        where = self.panels.index(run) + 1
        self.panels[where:where] = parts
        return parts

    def move(self, key, target):
        """Reorder the visible widgets, leaving hidden widgets in their old slots."""
        visible = self.visible()
        source = self.item(key)
        if source not in visible or not 0 <= target < len(visible) or visible[target] is source:
            return False
        visible.remove(source)
        visible.insert(target, source)
        ordered = iter(visible)
        self.panels[:] = [next(ordered) if row in visible else row for row in self.panels]
        return True

    def values(self):
        return {"dashboard_panels": normalize_panels(self.panels),
                "dashboard_show_banner": self.show_banner}


class EditorToolbar:
    """Common controls for the live grid and illustrated dashboard."""
    star_road = False
    widget_caption = "Add widget"
    instructions = "Drag a widget to a grid space. Drag a corner to resize."

    def _init_motion(self):
        self.motion_job = self.motion_deadline = None
        self._edge_direction = 0

    def _queue_motion(self):
        if self.motion_job is None:
            self.motion_deadline, delay = frame_delay(self.motion_deadline)
            self.motion_job = self.root.after(delay, self._motion_frame)

    def _cancel_motion(self):
        if self.motion_job is not None:
            self.root.after_cancel(self.motion_job)
        self._init_motion()

    def _edge_scroll(self, speed, dwell=0.):
        """Advance a one-pixel canvas at the original drag speed, including late frames."""
        direction = self._scroll_direction()
        if not direction:
            self._edge_direction = 0
            return
        now = time.monotonic()
        if direction != self._edge_direction:
            self._edge_direction = direction
            self._edge_time = now + dwell if dwell else now - FRAME_SECONDS
            self._edge_remainder = 0.
        if now >= self._edge_time:
            distance = self._edge_remainder + speed * min(.05, now - self._edge_time)
            step = round(distance)
            self._edge_remainder, self._edge_time = distance - step, now
            if step:
                self.canvas.yview_scroll(direction * step, "units")
        # A held pointer keeps scrolling, even when no new motion events arrive.
        self._queue_motion()

    def _init_history(self):
        # Store only this editor's geometry. Never roll back a game session,
        # a background settings change, or another named layout.
        self._undo, self._redo = deque(maxlen=64), deque(maxlen=64)
        self._shortcuts = {}
        self._editor_buttons = []

    def _snapshot(self):
        return deepcopy(self.draft if self.star_road else self.panels)

    def _edited(self, before):
        if before != (self.draft if self.star_road else self.panels):
            self._undo.append(before)
            self._redo.clear()
            self._history_state()
        self._refresh()

    def _history_state(self):
        if hasattr(self, "undo_button"):
            self.undo_button.configure(state="normal" if self._undo else "disabled")
            self.redo_button.configure(state="normal" if self._redo else "disabled")

    def _history_step(self, redo):
        source, target = (self._redo, self._undo) if redo else (self._undo, self._redo)
        if not source or self.press or getattr(self, "sizing", None) or getattr(self, "removing", None):
            return "break"
        target.append(self._snapshot())
        if self.star_road:
            self.draft = source.pop()
            if self.selection not in self.layout["order"] or self.selection in self.layout["hidden"]:
                self.selection = None
            self.reveal_on_draw = self.selection
        else:
            self._close_gallery()
            self.panels = source.pop()
        self._history_state()
        self._refresh()
        return "break"

    def undo(self):
        return self._history_step(False)

    def redo(self):
        return self._history_step(True)

    def _history_key(self, event):
        if event.widget.winfo_toplevel() is not self.root or event.widget.winfo_class() in (
                "Entry", "TEntry", "TCombobox", "Text", "Spinbox", "TSpinbox"):
            return
        return self._history_step(event.keysym.lower() == "y" or bool(event.state & 1))

    def _unbind_shortcuts(self):
        for event, binding in self._shortcuts.items():
            self.root.unbind(event, binding)
        self._shortcuts.clear()

    def layout_name(self):
        return self.app.config.get("dashboard_active_layout", "Default")

    def _toolbar(self):
        px, c = self.px, self.colors
        self.bar = tk.Frame(self.app.main_shell, bg=c["surface"], padx=px(16), pady=px(9),
                            highlightbackground=c["border"], highlightthickness=1)
        self.bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.bar.columnconfigure(0, weight=1)
        self._button_rows = []
        self._bar_signature = None
        self.add_button = self._action(self.bar, self.widget_caption, self._gallery)
        self.undo_button = self._action(self.bar, "Undo", self.undo)
        self.redo_button = self._action(self.bar, "Redo", self.redo)
        self._history_state()
        for key in ("z", "y", "Z", "Y"):
            event = f"<Control-{key}>"
            self._shortcuts[event] = self.root.bind(event, self._history_key, add="+")
        self.app._bind_pointer_tooltip(self.undo_button, self.tr("Undo") + "   Ctrl+Z")
        self.app._bind_pointer_tooltip(self.redo_button, self.tr("Redo") + "   Ctrl+Y")
        self.hint = tk.Label(self.bar, anchor="w", justify="left", font=("Segoe UI", 10),
                             text=self.tr(self.instructions),
                             fg=c["text"], bg=c["surface"], width=1)
        self.app._wrap_to_label_width(self.hint)
        self.reset_button = self._action(self.bar, "Reset layout", self.reset)
        self.save_as_button = self._action(self.bar, "Save as…", self.save_as, icon="Save")
        self.cancel_button = self._action(self.bar, "Cancel", self.cancel)
        self.done_button = self._action(self.bar, "Done", self.done, primary=True, icon="Save")
        self.bar.bind("<Configure>", self._fit_toolbar)

    def _action(self, parent, text, command, *, primary=False, icon=None):
        c = self.colors
        bg = c["green" if primary else "action"]
        button = self.app._make_action_button(
            parent, text=self.tr(text), command=command, width=0, font_size=10, pad_y=4,
            bg=bg, active_bg=c["green_dark" if primary else "selected"],
            image=self._editor_icon(parent, icon or text, button_ink(bg)),
        )
        self._editor_buttons.append((button, primary, icon or text))
        return button

    def _editor_icon(self, parent, text, ink):
        if text in ("Undo", "Redo") and Image is not None:
            art = Image.new("RGBA", (64, 64))
            pen = ImageDraw.Draw(art)
            pen.line([(12, 23), (32, 23)], fill=ink, width=7)
            pen.arc((10, 20, 59, 72), start=270, end=385, fill=ink, width=7)
            pen.polygon([(4, 23), (24, 6), (24, 40)], fill=ink)
            if text == "Redo":
                art = art.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            size = max(14, self.px(16))
            return ImageTk.PhotoImage(art.resize((size, size), Image.Resampling.LANCZOS), master=parent)
        return self.app._stream_action_button_icon(text, ink)

    def _refresh_toolbar(self):
        c = self.colors
        self.bar.configure(bg=c["surface"], highlightbackground=c["border"])
        self.hint.configure(bg=c["surface"], fg=c["text"])
        for row in self._button_rows:
            row.configure(bg=c["surface"])
        # Fixed-image buttons need a matching glyph as well as a new label
        # color. Repaint in place so theme changes preserve keyboard focus.
        for button, primary, icon in self._editor_buttons:
            bg = c["green" if primary else "action"]
            hover = c["green_dark" if primary else "selected"]
            ink = button_ink(bg)
            button.configure(bg=bg, fg=ink, activebackground=hover, activeforeground=button_ink(hover),
                             disabledforeground=c["muted_dim"], image=self._editor_icon(button, icon, ink))

    def _fit_toolbar(self, event):
        name = layouts.fit_name(self.app.stream_top_title_label,
                                self.layout_name(),
                                max(0, event.width - self.px(580)))
        self.app.stream_top_title_var.set(self.tr("Customize dashboard") + ("   ·   " + name if name else ""))
        # Measure translated button labels at the user's actual display scale.
        # Use independent rows so one wide caption can't enlarge its neighbors.
        groups = ((self.add_button, self.undo_button, self.redo_button),
                  (self.reset_button, self.cancel_button, self.save_as_button, self.done_button))
        gap, available = self.px(8), event.width - self.px(16)*2 - 2
        rows, used = [[]], 0
        for group in groups:
            if used and used + sum(b.winfo_reqwidth()+gap for b in group) > available:
                rows.append([])
                used = 0
            for button in group:
                if used and used+gap+button.winfo_reqwidth() > available:
                    rows.append([])
                    used = 0
                rows[-1].append(button)
                used += button.winfo_reqwidth() + (gap if used else 0)
        inline = len(rows) == 1 and available-used >= self.px(330)
        signature = tuple(map(len, rows)), inline
        if signature == self._bar_signature:
            return
        self._bar_signature = signature
        self.hint.grid_forget()
        for row in self._button_rows:
            row.destroy()
        self._button_rows.clear()
        for i, buttons in enumerate(rows):
            row = tk.Frame(self.bar, bg=self.colors["surface"])
            self._button_rows.append(row)
            row.lower()
            row.grid(row=i, column=0, sticky="ew", pady=(gap if i else 0, 0))
            spacer = min(len(groups[0]), len(buttons)) if i == 0 else 0
            row.columnconfigure(spacer, weight=1)
            for j, button in enumerate(buttons):
                button.grid(in_=row, row=0, column=j+(j >= spacer), padx=(gap if j else 0, 0))
        if inline:
            self.hint.grid(in_=row, row=0, column=spacer, sticky="ew", padx=gap)
        else:
            self.hint.grid(row=len(rows), column=0, sticky="ew", pady=(self.px(6), 0))


class DashboardEditor(DashboardDraft, EditorToolbar):
    """Add temporary controls to the original cards without recreating their data."""

    def __init__(self, app, colors, save):
        super().__init__(app.config)
        self.app, self.root, self.colors = app, app.root, colors
        self.save, self.px, self.tr = save, app._ui_px, app._translate_ui_text
        self.canvas, self.cards = app.main_canvas, app._dashboard_cards
        self.body = self.cards["timeline"].master
        self.settings_shell = app.in_app_page_shell if app.active_in_app_page else None
        self.old_scroll = self.canvas.yview()[0]
        self.handles, self.strips, self.grips = {}, {}, {}
        self._pending_header_sizes = {}
        self.corners, self.remove_buttons, self.add_buttons = {}, {}, {}
        self.size_labels = {}
        self.sizing = None
        self.resize_key = None
        self.positions, self.layout_width = {}, 1
        self.boxes, self.gap = {}, 0
        self.grid = self.grid_canvas = None
        self.slots = {}
        self.outline = []
        self.target = None
        self._init_motion()
        self.grid_signature = None
        self.badge = None
        self.saved_bindings = {}
        self.drag_key = self.press = None
        self.gallery = None
        self._init_history()

    def open(self):
        app = self.app
        if self.settings_shell:
            self.settings_shell.pack_forget()
            app.main_shell.pack(side="left", fill="both", expand=True)
        self.old_title = app.stream_top_title_var.get()
        app.stream_top_title_var.set(self.tr("Customize dashboard"))
        app._dashboard_tools.grid_remove()
        self._toolbar()
        for key, card in self.cards.items():
            self._edit_header(key, card)
        self.grid_canvas = tk.Canvas(self.body, bd=0, highlightthickness=0)
        tk.Misc.lower(self.grid_canvas)
        self.outline = [tk.Frame(self.body, bd=0) for _ in range(4)]
        self.badge = tk.Label(self.body, bd=0, padx=self.px(12), pady=self.px(6),
                              font=("Segoe UI", 10, "bold"), cursor="fleur")
        # The real run buttons can be packed into either of two different
        # cards. Intercept clicks even as the controls change parents.
        controls = tk.Frame(self.bar)
        controls.bind("<ButtonPress-1>", lambda e: self._press(
            e, "controls" if "controls" in self.positions else "run"))
        controls.bind("<B1-Motion>", self._motion)
        controls.bind("<ButtonRelease-1>", self._release)
        for event in ("<Button-3>", "<Return>", "<space>"):
            controls.bind(event, lambda e: "break")
        for w in self._descendants(app.stream_dashboard_actions_host):
            self._bind_gestures(w, controls)
        self.escape_binding = self.root.bind("<Escape>", self._escape, add="+")
        self.refresh_theme()
        self._refresh()
        self.bar.focus_set()

    def _close_gallery(self):
        if self.gallery:
            self.gallery.destroy()
            self.gallery = None
            self.add_buttons.clear()

    def _gallery(self):
        if self.gallery:
            self._close_gallery()
            return
        c, px = self.colors, self.px
        gallery = self.gallery = self.app._form_viewport(self.bar, bg=c["surface"], step=px(18))
        gallery.grid(row=8, column=0, columnspan=6, sticky="ew", pady=(px(8), 0))
        gallery.pack_propagate(False)
        gallery.fit_contents = True
        panel = tk.Frame(gallery.canvas, bg=c["surface"])
        gallery.attach(panel)
        top = self.bar.winfo_toplevel()

        def fit(_event=None):
            # Reserve room for the editor toolbar and part of the live board.
            available = top.winfo_height() // 2
            height = max(px(30), min(panel.winfo_reqheight(), available))
            if int(gallery.cget("height")) != height:
                gallery.configure(height=height)

        panel.bind("<Configure>", fit, add="+")
        resized = top.bind("<Configure>", lambda e: fit() if e.widget is top else None, add="+")
        gallery.bind("<Destroy>", lambda e: top.unbind("<Configure>", resized), add="+")
        hidden = {p["id"] for p in self.panels if not p["visible"]} - self.unavailable
        if not hidden:
            tk.Label(panel, text=self.tr("All widgets are visible."),
                     bg=self.colors["surface"], fg=self.colors["text"],
                     font=("Segoe UI", 10)).pack(anchor="w")
            fit()
            return
        groups = {
            "Widgets": ("banner", "game", "sram", "timeline", "run", "queue", "recent"),
            "Stats": (*RUN_STATS, "progress"),
            "Shortcuts": ("song", "controls", "library", "modes", "radio", "identify"),
            "Game Modes": tuple(MODE_TITLES),
        }
        for col, (heading, keys) in enumerate(groups.items()):
            if not hidden.intersection(keys):
                continue
            group = tk.Frame(panel, bg=c["surface"])
            group.grid(row=0, column=col, sticky="new", padx=px(4))
            panel.columnconfigure(col, weight=1, uniform="gallery")
            tk.Label(group, text=self.tr(heading), fg=c["muted"], bg=c["surface"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, px(3)))
            for key in keys:
                if key not in hidden:
                    continue
                title = self.tr("All Game Modes") if key == "modes" else self._title(key)
                button = tk.Button(
                    group, text="+   " + title, command=lambda k=key: self._visible(k, True),
                    anchor="w", justify="left", padx=px(10), pady=px(5), relief="flat",
                    bg=c["surface_alt"], fg=c["text_strong"], activeforeground=c["text_strong"],
                    activebackground=c["selected"], cursor="hand2", bd=0, font=("Segoe UI", 10, "bold"),
                    highlightthickness=1, highlightbackground=c["surface_alt"], highlightcolor=c["green"],
                )
                button.pack(fill="x", pady=px(2))
                self.app._wrap_to_label_width(button)
                self.add_buttons[key] = button
        fit()

    def _title(self, key):
        if key == "current_exit":
            return self.app.stream_dashboard_current_progress_label_var.get()
        return self.tr(PANEL_TITLES[key])

    def _edit_header(self, key, card):
        px, c = self.px, self.colors
        # Route gestures on the entire widget to its handle while editing.
        # This also guards game launches and timer buttons against accidental clicks.
        original = self.app._dashboard_heads.get(key)
        existing = list(self._descendants(card))
        timeline = key == "timeline"
        strip = tk.Frame(original if timeline else card, bg=card["bg"],
                         padx=0 if timeline else px(14), pady=0 if timeline else px(10))
        self.strips[key] = strip
        if timeline:
            # Leave the live song visible below the editing controls.
            self.timeline_labels = (original.grid_slaves(row=0, column=0)
                                    + original.grid_slaves(row=0, column=2))
            for label in self.timeline_labels:
                label.grid_remove()
            strip.grid(row=0, column=0, columnspan=3, sticky="ew")
        elif key == "banner":
            strip.place(x=px(14), y=px(14))
        else:
            if original:
                original.pack_forget()
            strip.pack(fill="x", before=card.pack_slaves()[0])

        self._remove_control(strip, key).pack(side="left", padx=(0, px(10)))
        grip = tk.Canvas(strip, width=px(16), height=px(26), bd=0,
                         highlightthickness=0, bg=card["bg"], cursor="fleur")
        grip.pack(side="left", padx=(0, px(6)))
        self.grips[key] = grip
        size = tk.Label(strip, font=("Segoe UI", 9, "bold"), fg=c["muted"], bg=card["bg"])
        if key != "banner":
            size.pack(side="right", padx=(px(5), px(4)))
        self.size_labels[key] = size
        if key == "run":
            self.split_button = self._action(strip, "Split", self._split, icon="Widgets")
            self.split_button.pack(side="right", padx=px(6))
            self.app._bind_pointer_tooltip(self.split_button, "Separate stats and controls into widgets")
        handle = tk.Label(strip, text=self._title(key), font=("Segoe UI", 11, "bold"),
                          anchor="w", justify="left", cursor="fleur", takefocus=True,
                          bg=card["bg"], fg=c["text_strong"], highlightthickness=1,
                          highlightbackground=card["bg"], highlightcolor=c["green"])
        handle.pack(side="left", fill="x", expand=True)
        if key != "banner":
            self.app._wrap_to_label_width(handle)
        self.handles[key] = handle
        if key in self._pending_header_sizes:
            self.fit_header(key, *self._pending_header_sizes.pop(key))
        # Use an unmounted widget as a private event tag, so geometry and
        # focus events still go to the real widget, never to another label.
        gestures = tk.Frame(strip)
        gestures.bind("<ButtonPress-1>", lambda e: self._press(e, key))
        gestures.bind("<B1-Motion>", self._motion)
        gestures.bind("<ButtonRelease-1>", self._release)
        for event in ("<Button-3>", "<Return>", "<space>"):
            gestures.bind(event, lambda e: "break")
        for event in ("<Left>", "<Up>", "<Right>", "<Down>"):
            handle.bind(event, lambda e: self._nudge(key, e.keysym, 1))
            handle.bind("<Control-" + event[1:], lambda e: self._nudge(key, e.keysym, 3))
            handle.bind("<Shift-" + event[1:], lambda e: self._size_key(key, e.keysym))
        handle.bind("<Delete>", lambda e: self._visible(key, False))
        handle.bind("<Home>", lambda e: self._default_size(key))
        for w in [*existing, strip, grip, handle, size]:
            self._bind_gestures(w, gestures)
        for corner in ("nw", "ne", "sw", "se"):
            self._make_corner(key, corner, card)

    def _bind_gestures(self, widget, gestures):
        self.saved_bindings[widget] = widget.bindtags(), widget.cget("cursor")
        widget.bindtags((str(gestures), *widget.bindtags()))
        widget.configure(cursor="fleur")

    def _descendants(self, widget):
        yield widget
        for child in widget.winfo_children():
            yield from self._descendants(child)

    def _control(self, parent, width, command):
        c, px = self.colors, self.px
        control = tk.Canvas(parent, width=width, height=px(30), bd=0,
                            highlightthickness=1, highlightbackground=parent["bg"],
                            highlightcolor=c["green"], takefocus=True,
                            bg=parent["bg"], cursor="hand2")

        def invoke(event):
            self.app._hide_pointer_tooltip()
            command()
            return "break"
        for event in ("<Button-1>", "<Return>", "<space>"):
            control.bind(event, invoke)
        return control

    def _remove_control(self, parent, key):
        button = self._control(parent, self.px(30), lambda: self._visible(key, False))
        self.remove_buttons[key] = button
        self.app._bind_pointer_tooltip(button, "Hide widget")
        return button

    def refresh_theme(self):
        c, px = self.colors, self.px
        self._refresh_toolbar()
        accent = c["purple"]
        for line in self.outline:
            line.configure(bg=accent)
        self.badge.configure(bg=accent, fg=button_ink(accent))
        self.grid_canvas.configure(bg=c["window"])
        self.grid_signature = None
        if self.grid:
            self._draw_grid()
        for key, grip in self.grips.items():
            self.cards[key].configure(highlightbackground=c["green"])
            surface = self.cards[key]["bg"]
            self.strips[key].configure(bg=surface)
            self.handles[key].configure(bg=surface, fg=c["text_strong"], highlightbackground=surface,
                                        highlightcolor=c["green"])
            self.size_labels[key].configure(bg=surface, fg=c["muted"])
            self.remove_buttons[key].configure(bg=surface, highlightbackground=surface, highlightcolor=c["green"])
            grip.configure(bg=surface)
            grip.delete("all")
            for x in (4, 10):
                for y in (6, 13, 20):
                    grip.create_oval(px(x-1), px(y-1), px(x+1), px(y+1),
                                     fill=c["muted"], outline=c["muted"])
        fill, ink = c["alert"], button_ink(c["alert"])
        for button in self.remove_buttons.values():
            button.delete("all")
            extent = px(30)
            if Image is not None:
                n = extent * 4
                icon = Image.new("RGBA", (n, n))
                pen = ImageDraw.Draw(icon)
                inset = n // 12
                pen.ellipse((inset, inset, n-inset-1, n-inset-1), fill=fill)
                low, high = round(n * .33), round(n * .67)
                for start, end in ((low, high), (high, low)):
                    pen.line((low, start, high, end), width=max(2, round(n*.085)), fill=ink)
                button.icon = ImageTk.PhotoImage(icon.resize((extent, extent), Image.Resampling.LANCZOS),
                                                master=button)
                button.create_image(1, 1, anchor="nw", image=button.icon)
            else:
                button.create_oval(2, 2, extent, extent, fill=fill, outline="")
                button.create_text(extent//2+1, extent//2+1, text="×", fill=ink,
                                   font=("Segoe UI", -px(20), "bold"))
        for (key, corner), handle in self.corners.items():
            handle.delete("all")
            handle.configure(bg=self.cards[key]["bg"])
            size, inset = self.px(17), self.px(2)
            x = inset if "w" in corner else size - inset
            y = inset if "n" in corner else size - inset
            # Two broad strokes are easy to spot and leave the content unobstructed.
            handle.create_line(size - x, y, x, y, x, size - y, fill=c["green"],
                               width=self.px(4), capstyle="round", joinstyle="round")
        self._paint_sizes()

    def _make_corner(self, key, corner, card):
        size = self.px(17)
        handle = tk.Canvas(card, width=size, height=size, bd=0, highlightthickness=0,
                           bg=card["bg"])
        try:
            handle.configure(cursor="size_nw_se" if corner in ("nw", "se") else "size_ne_sw")
        except tk.TclError:
            handle.configure(cursor={"nw":"top_left_corner", "ne":"top_right_corner",
                                     "sw":"bottom_left_corner", "se":"bottom_right_corner"}[corner])
        handle.place(relx=int("e" in corner), rely=int("s" in corner),
                     anchor=corner, bordermode="outside")
        tk.Misc.lift(handle)
        self.app._bind_pointer_tooltip(handle, "Drag a corner to resize. Double-click to reset the size.")
        handle.bind("<ButtonPress-1>", lambda e: self._start_size(e, key, corner))
        handle.bind("<B1-Motion>", self._resize)
        handle.bind("<ButtonRelease-1>", self._release)
        handle.bind("<Double-Button-1>", lambda e: self._default_size(key))
        self.corners[key, corner] = handle

    def _paint_sizes(self):
        for key, label in self.size_labels.items():
            cell = self.slots.get(key)
            text = f"{cell.cols} × {cell.rows}" if cell else ""
            if label.cget("text") != text:
                label.configure(text=text)

    def fit_header(self, key, width, height):
        """Free space for the title and × on short or narrow cards."""
        if key == "banner":
            return
        # Tk may deliver Configure while open() is still creating the
        # controls. The dashboard caches this geometry, so apply the most
        # recent size once the header is ready even if no resize follows.
        if key not in self.handles:
            self._pending_header_sizes[key] = width, height
            return
        px, strip = self.px, self.strips[key]
        narrow = width < px(350 if key == "run" else 245)
        compact = narrow or 0 < height < 155
        strip.configure(padx=0 if key == "timeline" else px(6 if compact else 14),
                        pady=0 if compact or key == "timeline" else px(10))
        handle = self.handles[key]
        handle.configure(font=("Segoe UI", -px(13) if compact else 11, "bold"))
        if key == "run":
            # Keep Split usable without squeezing the title into a few letters.
            self.split_button.pack_configure(side="bottom" if width < px(290) else "right")
        self.remove_buttons[key].pack_configure(padx=(0, px(3 if narrow else 10)))
        grip, size = self.grips[key], self.size_labels[key]
        if narrow:
            grip.pack_forget()
            size.pack_forget()
        elif not grip.winfo_manager():
            grip.pack(side="left", before=handle, padx=(0, px(6)))
            size.pack(side="right", before=handle, padx=(px(5), px(4)))

    def content_height(self, key):
        # Reserve room for the regular header if it is taller than the
        # temporary edit controls. It returns as soon as Done is pressed.
        height = self.cards[key].winfo_reqheight()
        if key in self.strips and key != "timeline":
            header = self.app._dashboard_heads.get(key)
            if header:
                height += max(0, header.winfo_reqheight() - self.strips[key].winfo_reqheight())
        return height

    def _default_size(self, key):
        self._release()
        self.app._hide_pointer_tooltip()
        before = self._snapshot()
        self.item(key).update(width=default_panel(key)["width"], height=0)
        self._edited(before)
        self._reveal(self.cards[key])
        return "break"

    def set_board(self, grid, slots, boxes, board_height):
        self.grid, self.slots, self.boxes = grid, slots, boxes
        self.gap = grid.gap
        # Keep a few empty rows available below the cards, even on a full board.
        self.board_height = max(board_height + grid.step * 3,
                                self.canvas.winfo_height() - 2 * int(self.body.cget("pady")))
        self._draw_grid()
        self._paint_sizes()
        return self.board_height

    def _draw_grid(self):
        canvas = self.grid_canvas
        if canvas is None:
            return
        grid = self.grid
        signature = grid.width, grid.step, grid.gap, self.board_height
        if signature == self.grid_signature:
            return
        self.grid_signature = signature
        canvas.place(x=0, y=0, width=grid.width, height=self.board_height)
        canvas.delete("all")
        canvas.create_rectangle(0, 0, 0, 0, outline="", tags="drop",
                                fill=self.colors["selected"])
        # Draw only a background lattice. Tk clips it behind the real cards.
        border = self.colors["border_strong"]
        for col in range(COLUMNS + 1):
            x = round(col * grid.pitch - grid.gap / 2)
            canvas.create_line(x, 0, x, self.board_height, fill=border, dash=(3, 5))
        for y in range(grid.step, self.board_height + 1, grid.step):
            y -= grid.gap // 2
            canvas.create_line(0, y, grid.width, y, fill=border, dash=(3, 5))

    def _start_size(self, event, key, corner):
        if self.press or key not in self.slots:
            return "break"
        self._close_gallery()
        self.app._hide_pointer_tooltip()
        self.handles[key].focus_set()
        self.sizing = key, corner, event.x_root, event.y_root
        self.corners[key, corner].grab_set()
        return "break"

    def _resize(self, event):
        if self.sizing:
            self._schedule_motion(event, self.sizing)
        return "break"

    def _size_key(self, key, direction):
        if self.press or self.sizing or key not in self.slots:
            return "break"
        dx, dy = self._direction(direction)
        cell = self.slots[key]
        # At a board boundary, grow towards free space on the other side.
        west = cell.col + cell.cols == COLUMNS and dx > 0
        corner = "sw" if west else "se"
        self._commit(key, self._resized(key, cell, corner, -dx if west else dx, dy))
        self._reveal(self.strips[key])
        return "break"

    def _resized(self, key, cell, corner, dx, dy):
        minimum = minimum_span(key, self.layout_width, self.px, steps=COLUMNS)
        # Don't clamp a resize to the previous layout's requested height.
        # Once the contents reflow, arrange() measures the new minimum.
        min_rows = 1 if key in MODE_TITLES or key in RUN_STATS or key == "progress" else 2
        return self.grid.resize(cell, corner, dx, dy, minimum, min_rows, key == "banner")

    def _refresh(self):
        self.app.stream_dashboard_resize_callback()
        self.app._queue_main_canvas_layout()

    def _reveal(self, widget):
        self.root.update_idletasks()
        if not widget.winfo_ismapped():
            return
        top = widget.winfo_rooty() - self.canvas.winfo_rooty()
        bottom = top + widget.winfo_height()
        viewport = self.canvas.winfo_height()
        margin = self.px(10)
        if top < margin or bottom > viewport - margin:
            delta = top-margin if top < margin or widget.winfo_height() > viewport else bottom-viewport+margin
            height = int(self.canvas.cget("scrollregion").split()[-1])
            self.canvas.yview_moveto((self.canvas.canvasy(0) + delta) / max(1, height))

    def _visible(self, key, visible):
        self._close_gallery()
        before = self._snapshot()
        self.set_visible(key, visible)
        self._edited(before)
        if visible:
            self._reveal(self.cards[key])
        elif not self.visible():
            self._gallery()
        return "break"

    def _split(self):
        self._close_gallery()
        self.app._hide_pointer_tooltip()
        before = self._snapshot()
        parts = self.split_run()
        self._edited(before)
        if parts:
            first = parts[0]["id"]
            self.handles[first].focus_set()
            self._reveal(self.cards[first])

    @staticmethod
    def _direction(direction):
        return {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}[direction]

    def _nudge(self, key, direction, distance):
        if self.press or self.sizing or key not in self.slots:
            return "break"
        dx, dy = self._direction(direction)
        target = self.grid.move(self.slots[key], dx * distance, dy * distance, self._last_row())
        self._commit(key, target)
        self._reveal(self.strips[key])
        return "break"

    def _last_row(self):
        return min(MAX_TOP // ROW_HEIGHT, (self.board_height - 1) // self.grid.step)

    def _commit(self, key, target):
        if key not in self.slots or target is None or target == self.slots[key]:
            return
        before = self._snapshot()
        start = self.slots[key]
        resolved = self.grid.resolve(self.slots, key, target)
        gaps = self.grid.empty_rows(resolved)
        for other, slot in resolved.items():
            item = self.item(other)
            # Preserve unaffected preferences when a narrow viewport stacks cards.
            previous = self.slots[other]
            if "cell" not in item or slot != previous:
                item.pop("x", None)
                item.pop("y", None)
                saved = item.get("cell", slot)
                item["cell"] = [
                    saved[0] if slot.col == previous.col and slot.cols == previous.cols else slot.col,
                    saved[1] if slot.row == previous.row and slot.rows == previous.rows else slot.row,
                ]
                if slot.row != previous.row:
                    item.pop("space_above", None)
                    if other == key and gaps[slot.row]:
                        item["space_above"] = gaps[slot.row]
            if other == key and start.cols != slot.cols:
                item["width"] = slot.cols * 100 / COLUMNS
            if other == key and start.rows != slot.rows:
                item["height"] = slot.rows * ROW_HEIGHT - 9
        self._edited(before)

    def _press(self, event, key):
        if self.sizing or key not in self.slots:
            return "break"
        self._close_gallery()
        self.app._hide_pointer_tooltip()
        self.handles[key].focus_set()
        self.press = key, "", event.x_root, event.y_root
        return "break"

    def _motion(self, event):
        if self.press:
            self._schedule_motion(event, self.press)
        return "break"

    def _schedule_motion(self, event, gesture):
        key, corner, x, y = gesture
        if not (self.drag_key or self.resize_key):
            if max(abs(event.x_root - x), abs(event.y_root - y)) < self.px(4):
                return
            if corner:
                self.resize_key = key
            else:
                self.drag_key = key
                self.handles[key].grab_set()
            cancel_scroll(self.canvas)
            self.origin = self.body.winfo_rootx(), self.canvas.canvasy(0)
        self.pointer = event.x_root, event.y_root
        # Consume only the newest pointer sample once per frame. The real
        # widgets stay put until release, including when crossing other cards.
        self._queue_motion()

    def _motion_frame(self):
        self.motion_job = None
        if self.drag_key or self.resize_key:
            self._edge_scroll(self.px(14) / .024)
            self._preview()

    def _destination(self):
        key, corner, x, y = self.sizing or self.press
        if key not in self.slots:
            return None
        left = self.pointer[0] - x + self.origin[0] - self.body.winfo_rootx()
        # The embedded frame's root position can lag until Tk goes idle.
        top = self.pointer[1] - y + self.canvas.canvasy(0) - self.origin[1]
        dx, dy = round(left / self.grid.pitch), round(top / self.grid.step)
        cell = self.slots[key]
        if corner:
            return self._resized(key, cell, corner, dx, dy)
        return self.grid.move(cell, dx, dy, self._last_row())

    def _preview(self):
        key = self.drag_key or self.resize_key
        if key is None:
            return
        target = self._destination()
        if target is None:
            return self._release()
        if target != self.target:
            self.target = target
            x, y, w, h = self.grid.box(target)
            if self.grid_canvas is not None:
                self.grid_canvas.coords("drop", x, y, x + w, y + h)
            t = self.px(3)
            bounds = ((x, y, w, t), (x, y+h-t, w, t), (x, y, t, h), (x+w-t, y, t, h))
            for frame, (left, top, width, height) in zip(self.outline, bounds):
                frame.place(x=left, y=top, width=width, height=height)
                frame.lift()
            if self.badge:
                self.badge.configure(text=f"{self._title(key)}    {target.cols} × {target.rows}")
                self.badge.lift()
        if self.badge:
            x = self.pointer[0] - self.body.winfo_rootx() - int(self.body.cget("padx"))
            y = self.pointer[1] - self.body.winfo_rooty() - int(self.body.cget("pady"))
            w = min(self.layout_width, self.badge.winfo_reqwidth())
            h = self.badge.winfo_reqheight()
            self.badge.place(x=max(0, min(x+self.px(12), self.layout_width-w)),
                             y=max(0, min(y+self.px(12), self.board_height-h)), width=w)

    def _scroll_direction(self):
        y = self.pointer[1] - self.canvas.winfo_rooty()
        first, last = self.canvas.yview()
        if y < self.px(36) and first > 0:
            return -1
        if y > self.canvas.winfo_height() - self.px(36) and last < 1:
            return 1
        return 0

    def _release(self, event=None):
        self._cancel_motion()
        active = self.drag_key or self.resize_key
        if active and event is not None:
            # Even a flick that ends before the first paint gets its final slot.
            self.pointer = event.x_root, event.y_root
            self.target = self._destination()
        if self.sizing:
            self.corners[self.sizing[:2]].grab_release()
        if self.drag_key:
            self.handles[self.drag_key].grab_release()
        self.sizing = self.press = self.drag_key = self.resize_key = None
        for frame in self.outline:
            frame.place_forget()
        if self.badge:
            self.badge.place_forget()
        if self.grid_canvas is not None:
            self.grid_canvas.coords("drop", 0, 0, 0, 0)
        target, self.target = self.target, None
        if active:
            self._commit(active, target)
        return "break"

    def reset(self):
        self._release()
        self._close_gallery()
        before = self._snapshot()
        self.panels = normalize_panels()
        self._edited(before)
        self.canvas.yview_moveto(0)

    def _grid_values(self):
        # Convert legacy pixel positions only in the copy being saved. Cancel,
        # a failed save, or editing a second layout must leave them intact.
        values = self.values()
        gaps = self.grid.empty_rows(self.slots)
        for item in values["dashboard_panels"]:
            slot = self.slots.get(item["id"])
            if slot and "cell" not in item:
                item.pop("x", None)
                item.pop("y", None)
                item["cell"] = [slot.col, slot.row]
            # Another card may have since filled a deliberately blank row.
            if slot and "space_above" in item and item["cell"] == [slot.col, slot.row]:
                space = min(gaps[slot.row], item.pop("space_above"))
                if space:
                    item["space_above"] = space
        return values

    def save_as(self):
        self._release()
        name = layouts.ask_layout_name(self.app, self.colors)
        if name and self.save(layouts.save_layout(self.app.config, self._grid_values(), name, overwrite=True)):
            self._close()

    def done(self):
        self._release()
        if self.save(self._grid_values()):
            self._close()

    def _escape(self, event):
        if event.widget.winfo_toplevel() is not self.root:
            return
        self.cancel()
        return "break"

    def cancel(self):
        self._release()
        self._close()
        self.canvas.yview_moveto(self.old_scroll)

    def _close(self):
        app = self.app
        app._hide_pointer_tooltip()
        self._unbind_shortcuts()
        self.root.unbind("<Escape>", self.escape_binding)
        for w, (tags, cursor) in self.saved_bindings.items():
            if w.winfo_exists():
                w.bindtags(tags)
                w.configure(cursor=cursor)
        for corner in self.corners.values():
            corner.destroy()
        for widget in [self.grid_canvas, self.badge, *self.outline]:
            widget.destroy()
        for key, strip in self.strips.items():
            strip.destroy()
            card = self.cards[key]
            card.configure(highlightbackground=self.colors["border"])
            if key != "timeline" and key in app._dashboard_heads:
                app._dashboard_heads[key].pack(fill="x", before=card.pack_slaves()[0])
        for label in self.timeline_labels:
            label.grid()
        self.bar.destroy()
        self.saved_bindings.clear()
        app._dashboard_tools.grid()
        app.stream_top_title_var.set(self.old_title)
        app.dashboard_editor = None
        app.stream_dashboard_resize_callback()
        app._queue_main_canvas_layout()
        if self.settings_shell and self.settings_shell.winfo_exists():
            app.main_shell.pack_forget()
            self.settings_shell.pack(side="left", fill="both", expand=True)
        else:
            self.canvas.focus_set()
        app._queue_responsive_ui_scale()

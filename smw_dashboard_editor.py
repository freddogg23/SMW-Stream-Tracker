"""Live dashboard grid editing. Only Done or Save as writes layout preferences."""

from __future__ import annotations

import tkinter as tk
from math import ceil
import smw_dashboard_layouts as layouts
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


class DashboardEditor(DashboardDraft):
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
        self.corners, self.remove_buttons, self.add_buttons = {}, {}, {}
        self.size_labels = {}
        self.sizing = None
        self.resize_key = None
        self.positions, self.layout_width = {}, 1
        self.boxes, self.gap = {}, 0
        self.grid = self.grid_canvas = None
        self.slots = {}
        self.outline = []
        self.target = self.motion_job = None
        self.grid_signature = None
        self.badge = None
        self.saved_bindings = {}
        self.drag_key = self.press = self.scroll_job = None
        self.gallery = None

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

    def _toolbar(self):
        px, c = self.px, self.colors
        self.bar = tk.Frame(self.app.main_shell, bg=c["surface"], padx=px(16), pady=px(9),
                            highlightbackground=c["border"], highlightthickness=1)
        self.bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.bar.columnconfigure(1, weight=1)
        self.add_button = self._action(self.bar, "Add widget", self._gallery)
        self.add_button.grid(row=0, column=0, sticky="w")
        self.hint = tk.Label(self.bar, anchor="w", justify="left", font=("Segoe UI", 10),
                             text=self.tr("Drag a widget to a grid space. Drag a corner to resize."),
                             fg=c["text"], bg=c["surface"], width=1)
        self.hint.grid(row=0, column=1, sticky="ew", padx=px(14))
        self.app._wrap_to_label_width(self.hint)
        self.reset_button = self._action(self.bar, "Reset layout", self.reset)
        self.save_as_button = self._action(self.bar, "Save as…", self.save_as, icon="Save")
        self.cancel_button = self._action(self.bar, "Cancel", self.cancel)
        self.done_button = self._action(self.bar, "Done", self.done, primary=True, icon="Save")
        for col, button in enumerate((self.reset_button, self.cancel_button, self.save_as_button, self.done_button), 2):
            button.grid(row=0, column=col, padx=(px(8), 0))
        self.bar.bind("<Configure>", self._fit_toolbar)

    def _action(self, parent, text, command, *, primary=False, icon=None):
        c = self.colors
        return self.app._make_action_button(
            parent, text=self.tr(text), command=command, width=0, font_size=10, pad_y=4,
            bg=c["green" if primary else "surface_alt"],
            active_bg=c["green_dark" if primary else "selected"],
            image=self.app._stream_action_button_icon(icon or text, c["window" if primary else "text_strong"]),
        )

    def _fit_toolbar(self, event):
        name = layouts.fit_name(self.app.stream_top_title_label,
                                self.app.config.get("dashboard_active_layout", "Default"),
                                max(0, event.width - self.px(580)))
        self.app.stream_top_title_var.set(self.tr("Customize dashboard") + ("   ·   " + name if name else ""))
        buttons = (self.add_button, self.reset_button, self.cancel_button, self.save_as_button, self.done_button)
        if event.width - sum(b.winfo_reqwidth() for b in buttons) < self.px(355):
            self.hint.grid_configure(row=1, column=0, columnspan=6, padx=0, pady=(self.px(6), 0))
        else:
            self.hint.grid_configure(row=0, column=1, columnspan=1, padx=self.px(14), pady=0)

    def _close_gallery(self):
        if self.gallery:
            self.gallery.destroy()
            self.gallery = None
            self.add_buttons.clear()

    def _gallery(self):
        if self.gallery:
            self._close_gallery()
            return
        self.gallery = tk.Frame(self.bar, bg=self.colors["surface"])
        self.gallery.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(self.px(8), 0))
        hidden = {p["id"] for p in self.panels if not p["visible"]} - self.unavailable
        if not hidden:
            tk.Label(self.gallery, text=self.tr("All widgets are visible."),
                     bg=self.colors["surface"], fg=self.colors["text"],
                     font=("Segoe UI", 10)).pack(anchor="w")
            return
        groups = {
            "Widgets": ("banner", "game", "sram", "timeline", "run", "queue", "recent"),
            "Stats": (*RUN_STATS, "progress"),
            "Shortcuts": ("song", "controls", "library", "radio", "identify"),
        }
        c, px = self.colors, self.px
        for col, (heading, keys) in enumerate(groups.items()):
            if not hidden.intersection(keys):
                continue
            group = tk.Frame(self.gallery, bg=c["surface"])
            group.grid(row=0, column=col, sticky="new", padx=px(4))
            self.gallery.columnconfigure(col, weight=1, uniform="gallery")
            tk.Label(group, text=self.tr(heading), fg=c["muted"], bg=c["surface"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, px(3)))
            for key in keys:
                if key not in hidden:
                    continue
                button = tk.Button(
                    group, text="+   " + self._title(key), command=lambda k=key: self._visible(k, True),
                    anchor="w", justify="left", padx=px(10), pady=px(5), relief="flat",
                    bg=c["surface_alt"], fg=c["text_strong"], activeforeground=c["text_strong"],
                    activebackground=c["selected"], cursor="hand2", bd=0, font=("Segoe UI", 10, "bold"),
                    highlightthickness=1, highlightbackground=c["surface_alt"], highlightcolor=c["green"],
                )
                button.pack(fill="x", pady=px(2))
                self.app._wrap_to_label_width(button)
                self.add_buttons[key] = button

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
        accent = "#006BBC" if self.app.appearance_var.get() == "light" else "#60DBFF"
        for line in self.outline:
            line.configure(bg=accent)
        self.badge.configure(bg=accent, fg=c["window"])
        self.grid_canvas.configure(bg=c["window"])
        self.grid_signature = None
        if self.grid:
            self._draw_grid()
        for key, grip in self.grips.items():
            self.cards[key].configure(highlightbackground=c["green"])
            grip.delete("all")
            for x in (4, 10):
                for y in (6, 13, 20):
                    grip.create_oval(px(x-1), px(y-1), px(x+1), px(y+1),
                                     fill=c["muted"], outline=c["muted"])
        for button in self.remove_buttons.values():
            button.delete("all")
            extent = px(30)
            if Image is not None:
                n = extent * 4
                icon = Image.new("RGBA", (n, n))
                pen = ImageDraw.Draw(icon)
                inset = n // 12
                pen.ellipse((inset, inset, n-inset-1, n-inset-1), fill="#E5EAF0")
                pen.rounded_rectangle((n*.27, n*.45, n*.73, n*.55), radius=n*.05, fill="#19232B")
                button.icon = ImageTk.PhotoImage(icon.resize((extent, extent), Image.Resampling.LANCZOS),
                                                master=button)
                button.create_image(1, 1, anchor="nw", image=button.icon)
            else:
                button.create_oval(2, 2, extent, extent, fill="#E5EAF0", outline="")
                button.create_text(extent//2+1, extent//2+1, text="−", fill="#19232B")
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
        self.item(key).update(width=default_panel(key)["width"], height=0)
        self._refresh()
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
                                fill="#D7EEFF" if self.app.appearance_var.get() == "light" else "#123748")
        # Draw only a background lattice. Tk clips it behind the real cards.
        border = self.colors["border"]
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
        minimum = ceil(minimum_span(key, self.layout_width, self.px) * COLUMNS / 100)
        min_rows = 2 if key == "banner" else self.grid.rows_for(self.content_height(key))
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
        self.set_visible(key, visible)
        self._refresh()
        if visible:
            self._reveal(self.cards[key])
        elif not self.visible():
            self._gallery()
        return "break"

    def _split(self):
        self._close_gallery()
        self.app._hide_pointer_tooltip()
        parts = self.split_run()
        self._refresh()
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
        self._refresh()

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
            self.origin = self.body.winfo_rootx(), self.body.winfo_rooty()
        self.pointer = event.x_root, event.y_root
        # Consume only the newest pointer sample once per frame. The real
        # widgets stay put until release, including when crossing other cards.
        if self.motion_job is None:
            self.motion_job = self.root.after(12, self._preview)

    def _destination(self):
        key, corner, x, y = self.sizing or self.press
        if key not in self.slots:
            return None
        left = self.pointer[0] - x + self.origin[0] - self.body.winfo_rootx()
        top = self.pointer[1] - y + self.origin[1] - self.body.winfo_rooty()
        dx, dy = round(left / self.grid.pitch), round(top / self.grid.step)
        cell = self.slots[key]
        if corner:
            return self._resized(key, cell, corner, dx, dy)
        return self.grid.move(cell, dx, dy, self._last_row())

    def _preview(self):
        self.motion_job = None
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
        if self.scroll_job is None and self._scroll_direction():
            self.scroll_job = self.root.after(24, self._edge_scroll)

    def _scroll_direction(self):
        y = self.pointer[1] - self.canvas.winfo_rooty()
        first, last = self.canvas.yview()
        if y < self.px(36) and first > 0:
            return -1
        if y > self.canvas.winfo_height() - self.px(36) and last < 1:
            return 1
        return 0

    def _edge_scroll(self):
        self.scroll_job = None
        direction = self._scroll_direction()
        if direction and (self.drag_key or self.resize_key):
            first, last = self.canvas.yview()
            step = self.px(14) * (last - first) / max(1, self.canvas.winfo_height())
            self.canvas.yview_moveto(first + direction * step)
            if self.motion_job is None:
                self.motion_job = self.root.after_idle(self._preview)

    def _release(self, event=None):
        for job in (self.motion_job, self.scroll_job):
            if job is not None:
                self.root.after_cancel(job)
        self.motion_job = self.scroll_job = None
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
        self.panels = normalize_panels()
        self._refresh()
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

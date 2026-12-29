"""Queue editor and local playlists for the dashboard music search window."""

import tkinter as tk
from tkinter import ttk
import unicodedata

from smw_star_dialogs import actions


class QueuePage:
    def __init__(self, parent, app, colors, queue, store, on_play):
        self.app, self.queue, self.store, self.on_play = app, queue, store, on_play
        self.tr, self.colors = app._translate_ui_text, colors
        px = app._ui_px
        frame = self.frame = tk.Frame(parent, bg=colors["window"])
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        def button(host, text, command, tone="surface_alt", arrow=False):
            hover = {"green": "green_dark", "blue": "blue_dark"}.get(tone, "selected")
            control = app._make_action_button(
                host, text if arrow else self.tr(text), command, colors[tone], colors[hover],
                width=0, pad_y=3, font_size=-px(19 if arrow else 14),
                fixed_pixel_width=px(42) if arrow else None)
            if arrow:
                control.configure(image=None)
            return control

        playlists = tk.Frame(frame, bg=colors["window"])
        playlists.grid(row=0, column=0, sticky="ew")
        playlists.columnconfigure(0, weight=1)
        field = tk.Frame(playlists, bg=colors["window"])
        field.columnconfigure(1, weight=1)
        tk.Label(field, bg=colors["window"], fg=colors["text_strong"], text=self.tr("Playlist"),
                 font=("Segoe UI", -px(14), "bold")).grid(row=0, column=0, padx=(0, px(9)))
        self.name = tk.StringVar(master=frame)
        self.picker = ttk.Combobox(field, textvariable=self.name, style="MyTracker.TCombobox",
                                   width=12, height=9, font=("Segoe UI", -px(15)))
        self.picker.grid(row=0, column=1, sticky="ew", ipady=px(4))
        tools = tk.Frame(playlists, bg=colors["window"])
        self.save_button = button(tools, "Save", self._save, "blue")
        self.load_button = button(tools, "Load", self._load)
        self.delete_button = button(tools, "Delete", self._delete)
        for control in (self.save_button, self.load_button, self.delete_button):
            control.pack(side="left", padx=(px(6), 0))

        def fit(event):
            stacked = event.width < field.winfo_reqwidth() + tools.winfo_reqwidth()
            field.grid(row=0, column=0, columnspan=2 if stacked else 1, sticky="ew")
            tools.grid(row=int(stacked), column=1, sticky="e", pady=(px(5) if stacked else 0, 0))

        playlists.bind("<Configure>", fit)
        self.message = tk.Label(frame, width=1, anchor="w", justify="left", bg=colors["window"],
                                fg=colors["muted"], font=("Segoe UI", -px(13)))
        self.message.grid(row=1, column=0, sticky="ew", pady=px(6))
        app._wrap_to_label_width(self.message)
        self._build_table()
        hint = tk.Label(frame, text="  ".join(self.tr(s) for s in (
            "Double-click a song to start there.", "Plays each submission’s SMW Central preview in the widget.")),
            width=1, anchor="w", justify="left", bg=colors["window"], fg=colors["muted"],
            font=("Segoe UI", -px(13)))
        hint.grid(row=3, column=0, sticky="ew", pady=px(6))
        app._wrap_to_label_width(hint)
        footer = tk.Frame(frame, bg=colors["window"])
        footer.grid(row=4, column=0, sticky="ew")
        self.up_button = button(footer, "↑", lambda: self._move(-1), arrow=True)
        self.down_button = button(footer, "↓", lambda: self._move(1), arrow=True)
        self.remove_button = button(footer, "Remove", self._remove)
        self.clear_button = button(footer, "Clear", self._clear)
        self.play_button = button(footer, "Play All", lambda: on_play(None), "green")
        actions(footer, (self.up_button, self.down_button, self.remove_button,
                         self.clear_button, self.play_button), px)
        self._known_names = set()
        self.name.trace_add("write", self._buttons)

    def _build_table(self):
        px, colors = self.app._ui_px, self.colors
        table = tk.Frame(self.frame, bg=colors["surface"])
        table.grid(row=2, column=0, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        columns = (("#", 48), ("Status", 120), ("Song", 235), ("Porter", 145), ("SPC file", 145))
        tree = self.tree = ttk.Treeview(table, columns=[col for col, _ in columns], show="headings",
                                        selectmode="browse", style="MusicSearch.Treeview", height=3)
        self.app._bind_fast_vertical_scroll(tree, rows_per_notch=1)
        for col, width in columns:
            tree.heading(col, text=self.tr(col) if col != "#" else col, anchor="w")
            tree.column(col, width=px(width), minwidth=px(width), anchor="w", stretch=col != "#")
        tree.tag_configure("current", foreground=colors["green"])
        tree.tag_configure("failed", foreground=colors["red"])
        tree.tag_configure("next", foreground=colors["purple"])
        tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(table, orient="horizontal", command=tree.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.bind("<<TreeviewSelect>>", self._buttons)
        tree.bind("<Double-1>", lambda e: self._play(tree.identify_row(e.y)))
        tree.bind("<Return>", lambda e: self._play(tree.focus()))
        tree.bind("<Delete>", lambda e: self._remove())
        tree.bind("<Control-Up>", lambda e: self._move(-1))
        tree.bind("<Control-Down>", lambda e: self._move(1))

    def _play(self, row):
        if row and self.tree.exists(row):
            self.on_play(int(row))
        return "break"

    def _selected(self):
        selection = self.tree.selection()
        return int(selection[0]) if selection else None

    def _select(self, index):
        if self.queue.tracks:
            row = str(min(index, len(self.queue.tracks) - 1))
            self.tree.selection_set(row)
            self.tree.focus(row)
            self.tree.see(row)
        self._buttons()

    def _buttons(self, *_):
        index = self._selected()
        count = len(self.queue.tracks)
        name = unicodedata.normalize("NFC", " ".join(self.name.get().split())).casefold()
        known = name in self._known_names
        for control, enabled in (
            (self.up_button, index is not None and index > 0),
            (self.down_button, index is not None and index + 1 < count),
            (self.remove_button, index is not None), (self.clear_button, count),
            (self.play_button, count), (self.save_button, name and count),
            (self.load_button, known), (self.delete_button, known),
        ):
            control.configure(state="normal" if enabled else "disabled")

    def refresh(self):
        queue = self.queue
        selected = self._selected()
        # The player owns shuffle and repeat. Keep this view in the editable playlist order.
        next_index = queue.next_index
        self.tree.delete(*self.tree.get_children())
        for index, track in enumerate(queue.tracks):
            tag, status = "", ""
            if index == queue.position and queue.failed:
                tag, status = "failed", "Failed"
            elif index == queue.current:
                tag, status = "current", "Current"
            elif index == queue.position:
                status = "Last played"
            elif index == next_index:
                tag, status = "next", "Up next"
            self.tree.insert("", "end", iid=str(index), tags=(tag,) if tag else (), values=(
                index + 1, self.tr(status) if status else "", track["title"], track["author"], track["spc_filename"]))
        self._select(selected if selected is not None else queue.position or 0)
        self._message("Load a playlist to edit it. Choose a name and save your changes."
                      if queue.tracks else "Add songs from Search or load a saved playlist.")

    def enter(self):
        self.refresh()
        self._reload_names()

    def _message(self, text, tone="muted"):
        self.message.configure(text=self.tr(text), fg=self.colors[tone])

    def _reload_names(self):
        try:
            names = self.store.names()
        except (OSError, ValueError):
            names = []
            self._message("Could not read the saved playlists.", "red")
        self.picker.configure(values=names)
        self._known_names = {name.casefold() for name in names}
        self._buttons()

    def _confirm(self, question, name=""):
        return self.app._ask_localized_yes_no(self.tr("Playlist"), self.tr(question).format(name=name),
                                               parent=self.frame.winfo_toplevel())

    def _move(self, step):
        index = self._selected()
        if index is not None and 0 <= index + step < len(self.queue.tracks):
            self.queue.move(index, index + step)
            self._select(index + step)
        return "break"

    def _remove(self):
        index = self._selected()
        if index is not None:
            self.queue.remove(index)
            self._select(index)

    def _clear(self):
        if self.queue.tracks and self._confirm("Clear the current playlist? Saved playlists will stay on this PC."):
            self.queue.clear()
            self.name.set("")

    def _save(self):
        name = self.name.get()
        try:
            try:
                saved = self.store.save(name, self.queue.tracks)
            except FileExistsError:
                if not self._confirm("Overwrite the saved playlist “{name}”?", name):
                    return
                saved = self.store.save(name, self.queue.tracks, overwrite=True)
        except (OSError, ValueError):
            self._message("Could not save the playlist.", "red")
            return
        self.name.set(saved)
        self._message("Playlist saved.", "green")
        self._reload_names()

    def _load(self):
        name = self.name.get()
        try:
            tracks = self.store.load(name)
            if self.queue.tracks and tracks != self.queue.tracks and not self._confirm(
                    "Replace the current playlist with “{name}”?", name):
                return
            if tracks != self.queue.tracks:
                self.queue.replace(tracks)
            self._select(0)
        except (OSError, ValueError):
            self._message("Could not load the playlist.", "red")
            return
        self._message("Playlist loaded. Add songs from Search, then save your changes.", "green")

    def _delete(self):
        name = self.name.get()
        if not self._confirm("Delete the saved playlist “{name}”?", name):
            return
        try:
            self.store.delete(name)
        except (OSError, ValueError):
            self._message("Could not delete the playlist.", "red")
            return
        self.name.set("")
        self._message("Playlist deleted.", "green")
        self._reload_names()

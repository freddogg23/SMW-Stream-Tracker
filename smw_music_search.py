"""Search SMW Central metadata and arrange songs for the existing player."""

from concurrent.futures import Future
import re
import threading
import time
import tkinter as tk
from tkinter import ttk
from typing import NamedTuple
import unicodedata

from smw_game_music import details_url
from smw_star_theme import button_ink
import smw_star_dialogs as dialogs


class Track(NamedTuple):
    title: str
    author: str
    filename: str
    sid: str
    terms: str


def _normalize(text):
    folded = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in folded if not unicodedata.combining(c))
    return " ".join(re.split(r"[\W_]+", plain)).strip()


def build_index(catalog):
    tracks = []
    seen = set()
    for row in getattr(catalog, "search_tracks", None) or catalog.values():
        if not isinstance(row, dict) or not isinstance(row.get("title"), str):
            continue
        sid = str(row.get("submission_id", "")).strip()
        title = " ".join(row["title"].split())
        if not details_url(sid) or not title:
            continue
        author = " ".join(str(row.get("author") or "").split())
        filename = str(row.get("spc_filename") or "").strip()
        fields = title, author, filename, sid
        if fields not in seen:
            seen.add(fields)
            tracks.append(Track(*fields, _normalize(" ".join(fields))))
    return sorted(tracks, key=lambda t: (t.title.casefold(), t.author.casefold(), t.sid))


def search(index, query, limit=150):
    """Keep exact ID hits visible even for numbers that occur in many titles."""
    terms = _normalize(query[:256]).split()
    if not terms:
        return index[:limit], len(index)
    exact_id = terms[0] if len(terms) == 1 and terms[0].isdigit() else ""
    exact, matches, total = [], [], 0
    for track in index:
        if all(term in track.terms for term in terms):
            total += 1
            group = exact if exact_id == track.sid else matches
            if len(group) < limit:
                group.append(track)
    return (exact + matches)[:limit], total


def _load_index(game, source, result):
    try:
        if not source:
            source, _ = game._download()
        index = build_index(source) if source else []
        if not index:
            raise ValueError("No usable catalog entries")
        result.set_result(index)
    except Exception as exc:
        result.set_exception(exc)


def _request_index(app):
    """Reuse an in-flight request across closes. Never touch the live recognizer's state."""
    game = app.live_music.game
    source = game.catalog or None
    now = time.monotonic()
    cached = getattr(app, "_music_search_index", None)
    if cached:
        previous, expiry, result = cached
        if source is previous and (not result.done() or (now < expiry and not result.exception())):
            return result
    result = Future()
    app._music_search_index = (source, now + 3600, result)
    threading.Thread(target=_load_index, args=(game, source, result),
                     name="Music search metadata", daemon=True).start()
    return result


def show(app, colors, *, inline=False, show_queue=False):
    existing = getattr(app, "_music_search", None)
    if existing and existing.window.winfo_exists():
        # Reopening from the widget should keep the query and change where Play goes.
        existing.inline = inline
        existing.window.lift()
        existing.switch(show_queue)
        return
    app._music_search = MusicSearch(app, colors, inline=inline, show_queue=show_queue)


class MusicSearch:
    def __init__(self, app, colors, *, inline=False, show_queue=False):
        self.app = app
        self.inline = inline
        self.colors = colors
        self.queue = app._get_music_queue()
        self.queue_page = None
        self.viewing_queue = False
        self.tr = app._translate_ui_text
        self.index = None
        self.pending = None
        self.rows = []
        px = app._ui_px
        window = self.window = app._create_tracker_dialog(app.root)
        window.configure(bg=colors["window"])
        app._size_dialog_for_ui(window, 980, 660, 555, 450)
        window.transient(app.root)
        window.bind("<Escape>", lambda _: window.destroy())
        window.bind("<Destroy>", self._destroy, add="+")
        nav = tk.Frame(window, bg=colors["surface_deep"], padx=px(14), pady=px(10))
        nav.pack(fill="x")
        def tab(caption, command):
            return app._make_action_button(nav, caption, command, colors["surface_alt"],
                                           colors["selected"], width=0, pad_y=3, font_size=-px(14))
        self.search_tab = tab(self.tr("Search Music"), lambda: self.switch(False))
        self.queue_tab = tab(self.tr("Playlists"), lambda: self.switch(True))
        self.close = tab(self.tr("Close"), window.destroy)
        self.close.pack(side="right")
        self.search_tab.pack(side="left")
        self.queue_tab.pack(side="left", padx=px(8))
        nav.bind("<Configure>", self._fit_tabs)
        self.container = tk.Frame(window, bg=colors["window"], padx=px(16), pady=px(12))
        self.container.pack(fill="both", expand=True)
        self.results = body = tk.Frame(self.container, bg=colors["window"])
        hint = tk.Label(body, text=self.tr("Search by game, song, porter, SPC filename or submission ID"),
                        bg=colors["window"], fg=colors["text"], font=("Segoe UI", 10),
                        justify="left", anchor="w")
        hint.pack(fill="x")
        app._wrap_to_label_width(hint)
        self.query = tk.StringVar(window)
        self.entry = tk.Entry(body, textvariable=self.query, bg=colors["surface"],
                              fg=colors["text_strong"], insertbackground=colors["text_strong"],
                              selectbackground=colors["selected"], selectforeground=colors["text_strong"],
                              relief="flat", highlightthickness=1, highlightbackground=colors["border"],
                              highlightcolor=colors["purple"], font=("Segoe UI", 11))
        self.entry.pack(fill="x", ipady=px(5), pady=(px(5), px(10)))
        self.query.trace_add("write", self._schedule)
        self.entry.bind("<Return>", lambda _: self._activate("play"))
        self.entry.bind("<Down>", lambda _: self.tree.focus_set())

        footer = tk.Frame(body, bg=colors["window"])
        footer.pack(side="bottom", fill="x")
        info = tk.Frame(body, bg=colors["window"])
        info.pack(side="bottom", fill="x", pady=px(8))
        self.status = tk.Label(info, anchor="w", justify="left", fg=colors["muted"],
                               bg=colors["window"], font=("Segoe UI", 9))
        app._wrap_to_label_width(self.status)
        self.status.pack(side="left", fill="x", expand=True)
        self.retry = app._make_action_button(info, "Retry", self._load,
                                              colors["surface_alt"], colors["selected"], width=9)
        self.enqueue = app._make_action_button(
            footer, self.tr("Add to Playlist"), lambda: self._activate("queue"),
            colors["blue"], colors["blue_dark"], width=0, font_size=-px(14))
        self.actions = [
            app._make_action_button(footer, self.tr(caption), lambda a=action: self._activate(a),
                                    colors["green"] if action == "play" else colors["surface_alt"],
                                    colors["green_dark"] if action == "play" else colors["selected"],
                                    width=0, font_size=-px(14))
            for caption, action in (("Copy Link", "copy"), ("View Submission", "view"), ("Play", "play"))
        ]
        dialogs.actions(footer, [*self.actions[:2], self.enqueue, self.actions[2]], px)
        self._build_results(body, colors)
        self._fit_tabs()
        self.switch(show_queue)

    def _fit_tabs(self, event=None):
        narrow = self.window.winfo_width() < self.app._ui_px(645)
        self.search_tab.configure(text=self.tr("Search" if narrow else "Search Music"))
        caption = self.tr("Playlists")
        self.queue_tab.configure(text=f"{caption} ({len(self.queue.tracks)})")

    def switch(self, queue):
        self.viewing_queue = queue
        self.window.title(self.tr("Playlists" if queue else "Search Music"))
        for button, active in ((self.search_tab, not queue), (self.queue_tab, queue)):
            bg = self.colors["blue" if active else "surface_alt"]
            button.configure(bg=bg, fg=button_ink(bg))
        if queue:
            from smw_music_queue_ui import QueuePage
            self.results.pack_forget()
            if self.queue_page is None:
                self.queue_page = QueuePage(self.container, self.app, self.colors,
                                            self.queue, self.queue.store, self._play_queue)
            self.queue_page.frame.pack(fill="both", expand=True)
            self.queue_page.enter()
            self.queue_page.tree.focus_set()
        else:
            if self.queue_page:
                self.queue_page.frame.pack_forget()
            self.results.pack(fill="both", expand=True)
            if not hasattr(self, "request"):
                self._load()
            self.entry.focus_set()

    def queue_changed(self):
        self._fit_tabs()
        if self.viewing_queue:
            self.queue_page.refresh()

    def _play_queue(self, index):
        if self.queue.tracks and (index is None or 0 <= index < len(self.queue.tracks)):
            self.window.destroy()
            self.queue.play(index)

    def _build_results(self, body, colors):
        px = self.app._ui_px
        frame = tk.Frame(body, bg=colors["surface"])
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        style = ttk.Style(frame)
        name = "MusicSearch.Treeview"
        style.configure(name, background=colors["surface"], fieldbackground=colors["surface"],
                        foreground=colors["text"], borderwidth=0, rowheight=px(32), font=("Segoe UI", 9))
        style.map(name, background=[("selected", colors["selected"])],
                  foreground=[("selected", colors["text_strong"])])
        style.configure(name + ".Heading", background=colors["surface_alt"], foreground=colors["text_strong"],
                        font=("Segoe UI", 9, "bold"), padding=px(6))
        style.map(name + ".Heading", background=[("active", colors["selected"])])
        cols = ("Song", "Porter", "SPC file", "Submission ID")
        tree = self.tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="extended",
                                        style=name, height=5)
        self.app._bind_fast_vertical_scroll(tree, rows_per_notch=1)
        for column, width in zip(cols, (395, 170, 180, 126)):
            tree.heading(column, text=self.tr(column), anchor="w")
            tree.column(column, width=px(width), minwidth=px(int(width * .8)), anchor="w")
        tree.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.bind("<<TreeviewSelect>>", self._enable_actions)
        tree.bind("<Return>", lambda _: self._activate("play"))
        tree.bind("<Control-Return>", lambda _: self._activate("queue"))
        tree.bind("<Double-1>", self._double_click)

    def _destroy(self, event):
        if event.widget is self.window:
            if self.pending:
                self.window.after_cancel(self.pending)
            self.app._music_search = None

    def _load(self):
        self.retry.pack_forget()
        self.status.configure(text=self.tr("Loading music catalog…"))
        self._enable_actions()
        self.request = _request_index(self.app)
        self._poll()

    def _poll(self):
        self.pending = None
        if not self.request.done():
            self.pending = self.window.after(60, self._poll)
        elif self.request.exception():
            self.status.configure(text=self.tr("Music catalog unavailable. Try again."))
            self.retry.pack(side="right")
        else:
            self.index = self.request.result()
            self._render()

    def _schedule(self, *_):
        if self.index is None:
            return
        if self.pending:
            self.window.after_cancel(self.pending)
        self.pending = self.window.after(140, self._render)
        self._enable_actions()

    def _render(self):
        self.pending = None
        self.rows, count = search(self.index, self.query.get())
        self.tree.delete(*self.tree.get_children())
        for i, track in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(i), values=track[:4])
        if self.rows:
            self.tree.selection_set("0")
            self.tree.focus("0")
            self.tree.see("0")
            message = self.tr("Showing {shown} of {count} tracks").format(shown=len(self.rows), count=count)
        else:
            message = self.tr("No songs found.")
        self.status.configure(text=message)
        self._enable_actions()

    def _enable_actions(self, *_):
        selected = self.tree.selection() if not self.pending else ()
        self.enqueue.configure(state="normal" if selected else "disabled")
        for button in self.actions:
            button.configure(state="normal" if len(selected) == 1 else "disabled")

    def _double_click(self, event):
        if self.tree.identify_row(event.y):
            self._activate("play")

    def _activate(self, action):
        if self.pending and self.index is not None:
            self.window.after_cancel(self.pending)
            self._render()
        selection = self.tree.selection()
        if not selection:
            return
        if action == "queue":
            tracks = [self.rows[int(i)] for i in selection]
            try:
                added = self.queue.append([dict(submission_id=t.sid, title=t.title, author=t.author,
                                                spc_filename=t.filename) for t in tracks])
            except ValueError:
                self.status.configure(text=self.tr("Could not add the selected songs to the playlist."))
                return
            if not added:
                message = self.tr("Already in the playlist. Nothing added.")
            elif added < len(tracks):
                message = self.tr(
                    "Added {count}. Skipped {skipped} already in the playlist. Open Playlists to play or save."
                ).format(count=added, skipped=len(tracks) - added)
            else:
                message = self.tr("Added {count}. Open Playlists to play or save.").format(count=added)
            self.status.configure(text=message)
            return
        if len(selection) != 1:
            return
        url = details_url(self.rows[int(selection[0])].sid)
        if not url:
            return
        if action == "copy":
            self.window.clipboard_clear()
            self.window.clipboard_append(url)
            self.status.configure(text=self.tr("Link copied."))
        elif action == "view":
            self.window.destroy()
            self.app._open_smwcentral_webview(url, mode="browse")
        elif action == "play":
            self.window.destroy()
            self.app._open_smwcentral_music_player(url, inline=self.inline)

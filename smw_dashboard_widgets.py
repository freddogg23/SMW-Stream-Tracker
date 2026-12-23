"""Optional dashboard cards backed by the same live values as Current run."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont


WIDGET_TITLES = {
    "game_deaths": "Game Deaths",
    "level_deaths": "Level Deaths",
    "current_exit": "Current exit",
    "game_time": "Game Time",
    "level_time": "Level Time",
    "progress": "Run progress",
    "song": "Now playing",
    "library": "Game Library",
    "radio": "SMW Central Radio",
    "identify": "Music Identifier",
}


def _watch(owner, variable, update):
    """A dashboard rebuild must detach observers from long-lived tracker state."""
    trace = variable.trace_add("write", update)
    owner.bind("<Destroy>", lambda _e: variable.trace_remove("write", trace), add="+")
    update()


def _stat(body, variable, px, colors, *, progress=False):
    if progress:
        track = tk.Frame(body, height=px(6), bg=colors["border"])
        track.pack(side="bottom", fill="x", pady=(px(6), 0))
        fill = tk.Frame(track, bg=colors["green"])

        def display_progress(*_):
            try:
                ratio = float(variable.get().rstrip("%")) / 100
            except ValueError:
                ratio = 0
            fill.place(relwidth=max(0, min(1, ratio)), relheight=1)

        _watch(track, variable, display_progress)

    # Isolate the label's requested size from the card so larger digits
    # never prevent a user from dragging the card back to its minimum.
    slot = tk.Frame(body, height=px(38), bg=body["bg"])
    slot.pack(fill="both", expand=True)
    font = tkfont.Font(root=slot, family="Segoe UI", size=-px(24), weight="bold")
    label = tk.Label(slot, textvariable=variable, font=font, bd=0, padx=0, pady=0,
                     bg=body["bg"], fg=colors["text_strong"])
    label.place(relwidth=1, relheight=1)
    previous = None

    def fit(*_):
        nonlocal previous
        if not slot.winfo_ismapped():
            return
        width, height = slot.winfo_width(), slot.winfo_height()
        # Segoe UI digits have equal advances. Remeasure on a change in
        # format (e.g. 59:59 to 1:00:00), not on every clock update.
        sample = "".join("8" if c.isdigit() else c for c in variable.get())
        if previous == (width, height, sample):
            return
        previous = width, height, sample
        size = min(px(60), max(1, round(height * .68)))
        font.configure(size=-size)
        measured = font.measure(sample)
        if measured > width - 2:
            font.configure(size=-max(1, int(size * (width - 2) / measured)))

    slot.bind("<Configure>", fit)
    slot.bind("<Map>", fit)
    _watch(slot, variable, fit)


def _song(app, body, colors, checkbox):
    line = app.live_music.line
    shown = tk.StringVar(master=body)
    song = tk.Label(body, textvariable=shown, width=1, justify="left", anchor="w",
                    bg=body["bg"], fg=colors["text_strong"], font=("Segoe UI", 12, "bold"),
                    cursor="hand2", takefocus=True, highlightthickness=1,
                    highlightbackground=body["bg"], highlightcolor=colors["green"])
    song.pack(fill="both", expand=True)
    app._wrap_to_label_width(song)

    def show(*_):
        shown.set(line.get() or app._translate_ui_text("Waiting for game music"))

    _watch(song, line, show)
    for event in ("<Button-1>", "<Return>", "<space>"):
        song.bind(event, lambda _e: app.live_music.open(checkbox))


def build_widgets(app, body, colors, edit, checkbox):
    """Return card and header pairs using the standard dashboard editor contract."""
    from smw_dashboard_editor import bind_title_hold

    stats = {
        "game_deaths": app.total_death_counter_var,
        "level_deaths": app.death_counter_var,
        "current_exit": app.stream_dashboard_current_exit_var,
        "game_time": app.game_timer_var,
        "level_time": app.level_timer_var,
        "progress": app.stream_dashboard_progress_var,
    }
    shortcuts = {
        "library": ("Open", "Library", app.open_game_library),
        "radio": ("Listen", "Play", app._open_smwcentral_radio),
        "identify": ("Open", "Search", app._open_music_identifier_page),
    }
    cards = {}
    for key, title in WIDGET_TITLES.items():
        content = app._stream_desk_card(
            body, app._translate_ui_text(title), title_font_size=11, header_pad_y=9, body_pad=12,
        )
        heading = content.stream_title_label
        if key == "current_exit":
            heading.configure(textvariable=app.stream_dashboard_current_progress_label_var)
        heading.configure(width=1, anchor="w", justify="left")
        heading.pack_configure(fill="x", expand=True)
        app._wrap_to_label_width(heading)
        bind_title_hold(heading, edit)
        if key in stats:
            _stat(content, stats[key], app._ui_px, colors, progress=key == "progress")
        elif key == "song":
            _song(app, content, colors, checkbox)
        else:
            caption, icon, command = shortcuts[key]
            button = app._make_action_button(
                content, text=app._translate_ui_text(caption), command=command, width=0,
                bg=colors["surface_alt"], active_bg=colors["selected"],
                image=app._stream_action_button_icon(icon, colors["text_strong"]),
            )
            button.pack(fill="x", expand=True)
        cards[key] = content.stream_card, content.stream_header
    return cards

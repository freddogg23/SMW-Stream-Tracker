"""Optional dashboard cards backed by the same live values as Current run."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import font as tkfont

from smw_dashboard_modes import MODE_TITLES


WIDGET_TITLES = {
    "game_deaths": "Game Deaths",
    "level_deaths": "Level Deaths",
    "current_exit": "Current exit",
    "game_time": "Game Time",
    "level_time": "Level Time",
    "progress": "Run progress",
    "song": "Now playing",
    "library": "Game Library",
    "modes": "Game Modes",
    "radio": "SMW Central Radio",
    "identify": "Music Identifier",
    **MODE_TITLES,
}


def sram_badge(app):
    """Return an accent, short label and optional time for the active MiSTer game."""
    if not hasattr(app, "_mister_sram_saved_record"):
        return None  # Standalone dashboard previews only have a status string.
    tr = app._translate_ui_text
    if not app.config.get("mister_save_sram_after_level", True):
        return "muted", tr("Disabled"), ""
    # The tracker scopes this notice to the active console and ROM before
    # notifying either dashboard. It takes priority over a previous good save.
    context, notice, tone = getattr(app, "_mister_dashboard_notice", (None, "", "muted"))
    if tone == "red":
        return "red", tr("Save manually"), ""
    if tone == "yellow":
        return "yellow", tr("Saving…"), ""
    if notice == "Current SRAM is already on disk.":
        return "green", "✓ " + tr("Saved"), ""
    record = app._mister_sram_saved_record()
    size = record.get("verified_bytes") or 0
    live = record.get("live_verified_bytes") or 0
    if notice:
        return "red", tr("Save manually"), ""
    if not record.get("saved_at"):
        return "muted", tr("Waiting"), ""
    try:
        stamp = datetime.fromisoformat(record["saved_at"])
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        local = stamp.astimezone()
        clock = (local.strftime("%I:%M:%S %p").lstrip("0") if local.date() == datetime.now().date()
                 else local.strftime("%b %d, %Y"))
    except (ValueError, TypeError, OverflowError):
        clock = ""
    # Retained history should not look like a new save on startup.
    if not context or not live or live != size:
        return "muted", tr("Last save"), clock
    return "green", "✓ " + tr("Saved"), clock


def _watch(owner, variable, update):
    """A dashboard rebuild must detach observers from long-lived tracker state."""
    trace = variable.trace_add("write", update)
    owner.bind("<Destroy>", lambda _e: variable.trace_remove("write", trace), add="+")
    update()


def _stat(body, variable, px, colors, *, progress=False):
    if progress:
        track = tk.Frame(body, height=px(6), bg=colors["border"])
        track.pack(side="bottom", fill="x", pady=(px(6), 0))
        body.progress_track = track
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
    return slot


def _song(app, body, colors, open_details):
    """Both saved music cards follow the existing game detector."""
    live, px = app.live_music, app._ui_px
    search = app._make_action_button(
        body.stream_header, text=app._translate_ui_text("Search"),
        command=lambda: app._open_music_search(inline=True),
        width=0, pad_y=2, font_size=-px(13), bg=colors["surface_alt"], active_bg=colors["selected"],
        image=app._stream_action_button_icon("Search", colors["text_strong"]),
    )
    search.pack(side="right", before=body.stream_title_label, padx=(px(5), 0))
    body.columnconfigure(0, weight=1)
    body.rowconfigure(0, weight=1)
    song = tk.Label(body, width=1, justify="left", anchor="w", padx=0, pady=0,
                    bg=body["bg"], fg=colors["text_strong"], font=("Segoe UI", 11, "bold"),
                    cursor="hand2", takefocus=True, highlightthickness=1,
                    highlightbackground=body["bg"], highlightcolor=colors["green"])
    song.grid(row=0, column=0, sticky="nsew")
    app._wrap_to_label_width(song)
    for event in ("<Button-1>", "<Return>", "<space>"):
        song.bind(event, lambda _e: open_details())

    def active():
        return getattr(app, "smwcentral_spc_inline", False) and app.smwcentral_spc_overlay_mode == "spc_player"

    def play_or_stop():
        if active():
            app._stop_smwcentral_webview_process()
        else:
            live.play_current_song(inline=True)

    play = app._make_action_button(
        body, text=app._translate_ui_text("Play"), command=play_or_stop,
        width=0, bg=colors["surface_alt"], active_bg=colors["selected"],
        image=app._stream_action_button_icon("Play", colors["green"]),
    )

    def remeasure():
        if song.winfo_ismapped() and (resize := getattr(app, "stream_dashboard_resize_callback", None)):
            resize()

    def arrange(event):
        available = event.width - 2 * int(body["padx"])
        if available < play.winfo_reqwidth() + px(190):
            play.grid(row=1, column=0, sticky="ew", padx=0, pady=(px(8), 0))
        else:
            play.grid(row=0, column=1, sticky="e", padx=(px(12), 0), pady=0)
        song.after_idle(remeasure)

    def show(*_):
        text, url = live.dashboard_song()
        if active():
            state = app.smwcentral_spc_native_state
            text = state.get("title") or (text if url == app.smwcentral_spc_overlay_target_url
                                          else app._translate_ui_text("Loading SPC Player…"))
        text = text or app._translate_ui_text("Waiting for game music")
        if song.cget("text") != text:
            song.configure(text=text)
            song.after_idle(remeasure)
        play.configure(text=app._translate_ui_text("Stop" if active() else "Play"),
                       state="normal" if active() or url else "disabled")

    play.grid(row=0, column=1, sticky="e", padx=(px(12), 0))
    body.bind("<Configure>", arrange, add="+")
    _watch(song, live.line, show)
    _watch(song, app.smwcentral_spc_widget_status, show)


def _radio(app, body, colors):
    def active():
        return getattr(app, "smwcentral_spc_inline", False) and app.smwcentral_spc_overlay_mode == "radio"

    def listen_or_stop():
        if active():
            app._stop_smwcentral_webview_process()
        else:
            app._open_smwcentral_radio(inline=True)

    button = app._make_action_button(
        body, text=app._translate_ui_text("Listen"), command=listen_or_stop, width=0,
        bg=colors["surface_alt"], active_bg=colors["selected"],
    )
    button.pack(fill="x", expand=True)
    _watch(button, app.smwcentral_spc_widget_status, lambda *_: button.configure(
        text=app._translate_ui_text("Stop" if active() else "Listen")))


def _modes(app, body, colors, *, single=None):
    """Use the menu's guarded launchers, even when a game is already running."""
    px = app._ui_px
    modes = (single,) if single is not None else app._dashboard_game_modes()
    size = px(24)
    placeholder = tk.PhotoImage(master=body, width=size, height=size)
    buttons = []

    def launch(command):
        if getattr(app, "dashboard_editor", None) is None:
            command()

    for _, title, _, command in modes:
        caption = "Start Mode" if single is not None else title
        buttons.append(app._make_action_button(
            body, text=app._translate_ui_text(caption), command=lambda fn=command: launch(fn),
            width=0, fixed_pixel_width=px(120), font_size=-px(14), image=placeholder,
            bg=colors["surface_alt"], active_bg=colors["selected"],
        ))

    # Hidden cards are built at startup. Decode artwork only for visible cards.
    def load_icons(_event):
        body.unbind("<Map>", on_map)
        try:
            from PIL import ImageTk
            from smw_star_road_art import mode_icon
        except ImportError:
            return
        base = Path(__file__).resolve().parent
        for button, (_, _, filename, _) in zip(buttons, modes):
            try:
                image = mode_icon(base, filename, size)
            except OSError:
                button.configure(image=None)
            else:
                button.configure(image=ImageTk.PhotoImage(image, master=body))

    on_map = body.bind("<Map>", load_icons, add="+")
    if single is not None:
        buttons[0].pack(fill="both", expand=True)
        return buttons[0]

    # Twelve tracks divide evenly into two, three or four buttons. Spread a
    # short final row across the full width, too.
    for index in range(12):
        body.columnconfigure(index, weight=1, uniform="modes")
    columns = 0

    def remeasure():
        if body.winfo_ismapped() and (resize := getattr(app, "stream_dashboard_resize_callback", None)):
            resize()

    def arrange(event=None):
        nonlocal columns
        available = (event.width if event else 0) - 2 * int(body["padx"])
        count = 1 if available < px(340) else max(2, min(4, available // px(225)))
        if count == columns:
            return
        columns = count
        for row in range(len(buttons)):
            body.rowconfigure(row, weight=int(row * count < len(buttons)))
        for index, button in enumerate(buttons):
            row, col = divmod(index, count)
            span = 12 // min(count, len(buttons) - row * count)
            button.grid(row=row, column=col * span, columnspan=span,
                        sticky="nsew", padx=px(3), pady=px(3))
        if event:
            body.after_idle(remeasure)

    arrange()
    body.bind("<Configure>", arrange, add="+")


def _fit_card(app, body, key, stat_slot, mode_button):
    """Keep the same live controls while an optional widget changes size."""
    px, header, label = app._ui_px, body.stream_header, body.stream_title_label
    title = label.cget("text")
    previous = None

    def fit(width, height, editing):
        nonlocal previous
        one_row = 0 < height < 100
        compact = one_row or 0 < height < 160 or width < px(215)
        state = compact, one_row, editing
        if state == previous:
            return
        previous = state
        header.configure(padx=px(6 if compact else 18), pady=0 if one_row else px(3 if compact else 9))
        label.configure(font=("Segoe UI", -px(13) if compact else 11, "bold"))
        body.configure(padx=px(4 if compact else 12), pady=0 if one_row else px(4 if compact else 12))
        if stat_slot is not None:
            stat_slot.configure(height=px(18 if one_row else 38))
            if key == "progress":
                body.progress_track.configure(height=px(3 if one_row else 6))
                body.progress_track.pack_configure(pady=(px(2 if one_row else 6), 0))
        if mode_button is not None:
            # One row holds a single named launch button. Its edit handle
            # replaces it during customization so dragging never starts a game.
            mode_button.configure(text=title if one_row else app._translate_ui_text("Start Mode"),
                                  pady=0 if one_row else px(6))
            if one_row and editing:
                body.pack_forget()
            elif not body.winfo_manager():
                body.pack(fill="both", expand=True)
            if not editing:
                if one_row:
                    header.pack_forget()
                elif not header.winfo_manager():
                    header.pack(fill="x", before=body.stream_card.pack_slaves()[0])

    return fit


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
    }
    modes = {"mode_" + mode[0]: mode for mode in app._dashboard_game_modes()}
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
        stat_slot = mode_button = None
        if key in stats:
            stat_slot = _stat(content, stats[key], app._ui_px, colors, progress=key == "progress")
        elif key in ("song", "identify"):
            details = app._open_music_identifier_page if key == "identify" else lambda: app.live_music.open(checkbox)
            _song(app, content, colors, details)
        elif key == "radio":
            _radio(app, content, colors)
        elif key == "modes" or key in MODE_TITLES:
            mode_button = _modes(app, content, colors, single=None if key == "modes" else modes[key])
        else:
            caption, icon, command = shortcuts[key]
            button = app._make_action_button(
                content, text=app._translate_ui_text(caption), command=command, width=0,
                bg=colors["surface_alt"], active_bg=colors["selected"],
                image=app._stream_action_button_icon(icon, colors["text_strong"]),
            )
            button.pack(fill="x", expand=True)
        content.stream_card.fit_dashboard = _fit_card(app, content, key, stat_slot, mode_button)
        cards[key] = content.stream_card, content.stream_header
    return cards

"""Opt-in Twitch sharing and viewer controls for SMW Stream Tracker."""
import queue
import re
import sys
import threading
import time
import tkinter as tk
import webbrowser

from smw_game_music import AUDIO_ONLY_SLOT, GameMusic, PreviewCatalog, details_url
from smw_live_share import LiveSharing, fetch_channel

# Twitch user credentials are only sent to the production service, never
# to the override used by development audio recognition.
LIVE_ORIGIN = "https://smw-stream-tracker-community-learning.smw-stream-tracker-community-learning.workers.dev"


def wrap_music_text(widget):
    """Wrap to the actual grid cell, including room for a custom checkbox."""
    image = widget.cget("image")
    margin = 2 * sum(widget.winfo_pixels(widget.cget(key))
                     for key in ("padx", "bd", "highlightthickness")) + 2
    if image:
        margin += int(widget.tk.call("image", "width", image)) + widget.winfo_pixels(widget["padx"])
    else:
        # A long song title must not determine the width of the whole column.
        widget.configure(width=1)
    widget.configure(justify="left", anchor="w")

    def wrap(event):
        width = max(1, event.width - margin)
        if widget.winfo_pixels(widget["wraplength"]) != width:
            widget.configure(wraplength=width)
    widget.bind("<Configure>", wrap, add="+")


def fit_music_buttons(parent, gap):
    """Move a pair of actions onto separate lines before either button clips."""
    visible = parent.pack_slaves()
    if not visible or parent.winfo_width() <= 1:
        return
    required = sum(child.winfo_reqwidth() for child in visible) + gap * (len(visible) - 1)
    stacked = required > parent.winfo_width()
    side = "top" if stacked else "left"
    for index, child in enumerate(visible):
        if child.pack_info()["side"] != side:
            inset = gap if index else 0
            child.pack_configure(side=side, fill="x" if stacked else "none",
                                 padx=0 if stacked else (inset, 0), pady=(inset, 0) if stacked else 0)


def _screen_name(state):
    if (state.get("song") or {}).get("embedded"):
        return "Video"
    if state.get("title_screen"):
        return "Title screen"
    if state.get("overworld"):
        return "Overworld"
    return ""


def _label(state):
    if (state.get("song") or {}).get("embedded"):
        return state["hack"] + "   ·   Embedded soundtrack"
    location = _screen_name(state)
    if not location:
        location = f"Level {state['level']:02X}   ·   Room {state['room']:03X}"
    music = f"Music {state['slot']:02X}" if state["slot"] else "Game audio"
    label = f"{state['hack']}   ·   {location}   ·   {music}"
    if (state.get("song") or {}).get("stock") is True:
        label += "   ·   Original SMW · Koji Kondo"
    elif (state.get("song") or {}).get("bank"):
        label += "   ·   Identified from ROM"
    return label


def _submission_link(state):
    song = (state or {}).get("song")
    if not song or song.get("stock") is True:
        return ""
    return details_url(song.get("submission_id"))


def _now_playing(state):
    if not state:
        return ""
    song = state["song"]
    screen = _screen_name(state)
    if not song and not screen:
        return ""
    prefix = f"♪  {screen} · " if screen else "♪  "
    title = song["title"] if song else (f"Unidentified track {state['slot']:02X}" if state["slot"] else "Game audio")
    if len(prefix + title) > 65:
        # SMW Central often uses "Game - Song". Keep the song visible in
        # compact labels. The details dialog, rewards and OBS use the full title.
        track = title.partition(" - ")[2].strip()
        if track:
            title = track
    text = prefix + title
    return text if len(text) <= 65 else text[:64].rstrip() + "…"


class ChannelView:
    """Only one network request at a time. Discard replies after channel changes."""

    def __init__(self):
        self.generation = 0
        self.pending = False
        self.inbox = queue.SimpleQueue()
        self.stop()

    def stop(self):
        self.generation += 1
        self.channel = ""
        self.message = "Enter a Twitch channel that has sharing enabled."
        self.state = None

    def watch(self, channel, delay):
        self.stop()
        self.delay = delay
        self.channel = channel
        self.message = "Checking channel…"
        self.due = 0

    def _read(self, generation, name, delay):
        try:
            response = fetch_channel(LIVE_ORIGIN, name, delay)
            answer = (response["state"], "" if response["state"] else
                      f"No shared game available for @{response['channel']}. Checking again…")
        except ValueError:
            answer = None, "Check the channel name and delay."
        except Exception:
            answer = None, "The sharing service is unavailable. Retrying…"
        self.inbox.put((generation, answer))

    def tick(self):
        if not self.inbox.empty():
            generation, answer = self.inbox.get()
            self.pending = False
            if generation == self.generation:
                self.state, self.message = answer
                self.due = time.monotonic() + (4 if self.state else 10)
        if self.channel and not self.pending and time.monotonic() >= self.due:
            self.pending = True
            threading.Thread(target=self._read, args=(self.generation, self.channel, self.delay),
                             name="Read shared music", daemon=True).start()


class LiveMusicUI:
    def __init__(self, app):
        self.app = app
        self.game = GameMusic(preview_service=LIVE_ORIGIN)
        credentials = None
        if sys.platform == "win32":
            import smw_twitch_credentials as credentials
        self.sharing = LiveSharing(LIVE_ORIGIN, credentials=credentials)
        self.line = tk.StringVar(master=app.root, value="")
        self.activity = ""
        self.state = self.dialog = self.after = None

    def tick(self):
        if self.app.shutdown_in_progress:
            return
        try:
            previous = self.state
            previous_message = self.dashboard_song()[0]
            self.state = self.game.tick(self.app.worker)
            audio = getattr(self.app, "game_audio", None)
            activity = audio.tick(self.state) if audio else ""
            # Transient recording status must not replace a durable song
            # lookup error or survive the end of a recording.
            self.activity = activity if activity != "Choose game audio" else ""
            # The public feed requires a verified track number on the map
            # and title screen. Never invent one for an audio-only match.
            local_only = self.state and ((not self.state["slot"] and _screen_name(self.state))
                                         or (self.state.get("song") or {}).get("embedded"))
            public = None if local_only else self.state
            if public and (public.get("song") or {}).get("bank"):
                # The live feed currently accepts only stock songs and
                # catalog IDs. Keep the game and area without inventing a link.
                public = dict(public, song=None)
            self.sharing.update(public)
            if previous != self.state:
                self.app._refresh_obs_widget_state()
            text = _now_playing(self.state)
            if activity:
                screen = _screen_name(self.state)
                text = "♪  " + (screen + " · " if screen else "") + activity
            if self.sharing.status()["enabled"]:
                text = ("● Twitch   " if self.sharing.status()["channel"] else "● Signing in   ") + text
            # Dashboard cards use the full title and submission ID. Two songs
            # can have identical abbreviated timeline text, even when empty.
            if self.line.get() != text or previous != self.state or previous_message != self.dashboard_song()[0]:
                self.line.set(text)
        finally:
            self.after = self.app.root.after(500, self.tick)

    def dashboard_song(self):
        """Use the live game only. A manual lookup can be from a different app."""
        song = (self.state or {}).get("song")
        if song:
            return song["title"], _submission_link(self.state)
        return getattr(self, "activity", "") or self.game.message, ""

    def current_song_link(self):
        """Validate both Play and Copy link against any intervening level change."""
        url = _submission_link(self.state)
        if url and self.app.worker is not None:
            current = self.game.current(self.app.worker)
            if _submission_link({"song": current}) == url:
                return url
        return ""

    def play_current_song(self, *, inline=False):
        if url := self.current_song_link():
            if inline:
                self.app._open_smwcentral_music_player(url, inline=True)
            else:
                self.app._open_smwcentral_music_player(url)

    def close(self):
        if self.after:
            self.app.root.after_cancel(self.after)
            self.after = None
        self.sharing.close()

    def open(self, checkbox, owner=None):
        if self.dialog is not None and self.dialog.winfo_exists():
            self.dialog.lift()
            self.dialog.focus_set()
            return
        app = self.app
        # Keep the one-time Twitch activation code out of the OBS in-app overlay.
        window = app._create_tracker_dialog(owner or app.root, force_native=True)
        self.dialog = window
        window.title("Game Music & Twitch Sharing")
        window._uses_stream_desk_palette = True
        colors = app._library_palette()
        px = app._ui_px
        window.configure(bg=colors["window"])
        window.transient(owner or app.root)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(0, weight=1)
        import smw_motion
        canvas = tk.Canvas(window, bg=colors["window"], bd=0, highlightthickness=0, yscrollincrement=1)
        canvas.grid(row=0, column=0, sticky="nsew")
        from smw_star_theme import Card, constellation
        bar = getattr(app, "_themed_scrollbar", tk.Scrollbar)(window, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        frame = tk.Frame(canvas, bg=colors["window"], padx=px(16), pady=px(12))
        surface = canvas.create_window(0, 0, window=frame, anchor="nw")
        frame.columnconfigure(0, weight=1)
        def resize(event=None):
            canvas.itemconfigure(surface, width=max(1, canvas.winfo_width()))
            height = frame.winfo_reqheight()
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), height))
            if height > canvas.winfo_height():
                bar.grid(row=0, column=1, sticky="ns")
            else:
                bar.grid_remove()
                canvas.yview_moveto(0)
        canvas.bind("<Configure>", resize)
        frame.bind("<Configure>", resize)
        window.bind("<MouseWheel>", lambda e: smw_motion.scroll_units(
            canvas, smw_motion.wheel_units(e, max(1, canvas.winfo_height()//10))))
        viewer = ChannelView()
        enabled = tk.BooleanVar(window, self.sharing.status()["enabled"])
        login = tk.StringVar(window)
        delay = tk.StringVar(window, "0")
        wrap = min(px(625), int(window.winfo_screenwidth() * 0.79))

        def panel(row, heading):
            box = Card(frame, bg=colors["panel"], padx=px(15), pady=px(10),
                           highlightbackground=colors["border"], highlightthickness=1)
            box.grid(row=row, column=0, sticky="ew", pady=px(4))
            box.columnconfigure(0, weight=1)
            head = tk.Frame(box, bg=colors["panel"])
            head.grid(row=0, column=0, columnspan=2, sticky="ew")
            head.columnconfigure(0, weight=1)
            caption = label(head, heading, 0, bold=True, size=13)
            constellation(app, head, [caption])
            return box

        def label(parent, value, row, bold=False, size=10):
            widget = tk.Label(parent, text=value, bg=parent["bg"], anchor="w",
                              font=("Segoe UI", size, "bold" if bold else "normal"),
                              fg=colors["text_strong" if bold else "muted"], justify="left",
                              wraplength=wrap)
            widget.grid(row=row, column=0, sticky="ew", pady=px(2))
            wrap_music_text(widget)
            return widget

        def button(parent, title, command, width=15):
            return app._make_action_button(parent, title, command, colors["panel_alt"],
                                           colors["selected"], width=width, pad_y=5, font_size=10)

        def result(box, row, get_state):
            title = label(box, "", row, True, 11)
            context = label(box, "", row+1)
            context.grid_configure(columnspan=2)
            def listen():
                url = _submission_link(get_state())
                if url:
                    webbrowser.open(url)
            link = button(box, "SMW Central", listen, 14)
            def render(message, extra=""):
                state = get_state()
                song = state and state["song"]
                text = song["title"] if song else message
                if title.cget("text") != text:
                    title.configure(text=text)
                detail = (_label(state) + extra) if state else ""
                if context.cget("text") != detail:
                    context.configure(text=detail)
                if _submission_link(state):
                    link.grid(row=row, column=1, sticky="e", padx=(px(10), 0))
                else:
                    link.grid_remove()
            return render

        mine = panel(0, "My game")
        render_mine = result(mine, 1, lambda: self.state)
        audio = app.game_audio
        automatic = tk.BooleanVar(window, audio.enabled)
        contribute = tk.BooleanVar(window, audio.sharing)
        sound_help = label(mine, "", 5)
        cloud_status = label(mine, "", 6, True)
        sound_help.grid_configure(columnspan=2)
        cloud_status.grid_configure(columnspan=2)
        def change_sharing():
            try:
                audio.configure_sharing(contribute.get())
            except OSError:
                contribute.set(audio.sharing)
                sound_help.configure(text="Couldn't save the sharing setting.")

        def change_auto():
            try:
                audio.configure(automatic.get())
            except OSError:
                automatic.set(audio.enabled)
                sound_help.configure(text="Couldn't save the game audio setting.")

        def forget():
            try:
                audio.forget(self.game.current(app.worker))
            except OSError:
                sound_help.configure(text="Couldn't remove the saved song.")

        def option(parent, text, variable, command):
            # The checkbox has its own tick image. Tk otherwise paints the
            # whole label in the native selection color when it is checked.
            widget = checkbox(parent, text=text, variable=variable, command=command,
                              font=("Segoe UI", 11, "bold"), anchor="w", fg=colors["text"],
                              activeforeground=colors["text"], bg=parent["bg"],
                              activebackground=parent["bg"], selectcolor=parent["bg"])
            wrap_music_text(widget)
            return widget

        auto = option(mine, "Listen automatically for unknown songs", automatic, change_auto)
        auto.grid(row=3, column=0, sticky="ew", pady=(px(6), 0))
        option(mine, "Share new game matches", contribute, change_sharing).grid(
            row=4, column=0, columnspan=2, sticky="ew")
        forget_button = button(mine, "Forget Match", forget, 14)
        sound_help.configure(text="Select Use for Game Audio in Settings → Music. Listening retries until "
                             "a match or until you stop it. Sharing sends verified matches with a per-song ID. "
                             "Uncheck sharing to keep new matches on this PC. No ROM or recording is uploaded.")
        share = panel(1, "Twitch sharing")
        toggle = option(share, "Share Current Game and Music With Viewers", enabled,
                        lambda: self.sharing.start() if enabled.get() else self.sharing.stop())
        toggle.grid(row=1, column=0, sticky="ew")
        label(share, "Anyone with your Twitch name can see your hack, ROM fingerprint, level, "
              "room, music slot and matched song, even when you’re off stream. "
              "Sharing resumes when you reopen the tracker. Uncheck to stop and keep it off. "
              "No ROM, saves or audio are uploaded.", 2)
        status = label(share, "", 3, True)
        account = tk.Frame(share, bg=share["bg"])
        account.grid(row=5, column=0, sticky="ew", pady=(px(4), 0))
        account.columnconfigure(0, weight=1)
        account_label = label(account, "", 0)
        forget_login = button(account, "Forget Twitch Login", self.sharing.forget, 20)
        def fit_login(event=None):
            if event is not None and not forget_login.winfo_manager():
                return
            if account.winfo_width() < forget_login.winfo_reqwidth() + px(220):
                forget_login.grid(row=1, column=0, sticky="w", padx=0)
            else:
                forget_login.grid(row=0, column=1, sticky="e", padx=(px(8), 0))
        account.bind("<Configure>", fit_login)
        activation = tk.Frame(share, bg=share["bg"])
        code = tk.Label(activation, font=("Segoe UI", 11, "bold"), fg=colors["text"], bg=share["bg"])
        code.pack(side="left", padx=(0, px(12)))
        def activate():
            uri = self.sharing.status()["verification_uri"]
            if uri:
                webbrowser.open(uri)
        button(activation, "Open Twitch", activate).pack(side="left")
        activation.bind("<Configure>", lambda _: fit_music_buttons(activation, px(8)))

        watch = panel(2, "Watch a streamer")
        fields = tk.Frame(watch, bg=watch["bg"])
        fields.grid(row=1, column=0, columnspan=2, sticky="ew", pady=px(6))
        fields.columnconfigure(0, weight=1)
        for column, text, var, width in ((0, "Twitch channel", login, 18), (1, "Delay (0–120 s)", delay, 10)):
            tk.Label(fields, text=text, bg=fields["bg"], fg=colors["muted"],
                     font=("Segoe UI", 9, "bold")).grid(row=0, column=column, sticky="w")
            entry = tk.Entry(fields, textvariable=var, font=("Segoe UI", 11), width=width,
                             bg=colors["entry"], fg=colors["text"], insertbackground=colors["text"],
                             relief="flat", highlightbackground=colors["border"], highlightthickness=1)
            entry.grid(row=1, column=column, sticky="nsew", padx=(0, px(12)), ipady=px(3))
            entry.bind("<Return>", lambda e: start())
            var.trace_add("write", lambda *_: viewer.stop())

        def start():
            name = login.get().strip().removeprefix("@")
            seconds = delay.get().strip() or "0"
            if (not re.fullmatch(r"[A-Za-z0-9_]{1,25}", name) or
                    not re.fullmatch(r"[0-9]{1,3}", seconds) or int(seconds) > 120):
                viewer.stop()
                viewer.message = "Use a channel name and a delay between 0 and 120 seconds."
                return
            viewer.watch(name.lower(), int(seconds))
        actions = tk.Frame(fields, bg=fields["bg"])
        button(actions, "Watch", start, 10).pack(side="left", padx=(0, px(8)))
        button(actions, "Stop", viewer.stop, 9).pack(side="left")
        inline_width = (sum(child.winfo_reqwidth() for child in actions.pack_slaves()) + px(8)
                        + sum(widget.winfo_reqwidth() for widget in fields.grid_slaves(row=1)))
        def fit_fields(event):
            # Measure the uncompressed fields so moving the buttons to the
            # next row cannot make them immediately jump back again.
            if event.width < inline_width + px(24):
                actions.grid(row=2, column=0, columnspan=2, sticky="e", pady=(px(6), 0))
            else:
                actions.grid(row=1, column=2, columnspan=1, sticky="e", pady=0)
        fields.bind("<Configure>", fit_fields)
        render_view = result(watch, 2, lambda: viewer.state)
        close_button = button(window, "Close", window.destroy, 11)
        close_button.grid(
            row=1, column=0, columnspan=2, sticky="e", padx=px(16), pady=(px(4), px(10)))

        refresh_job = None

        def cancel_refresh(event):
            if event.widget is window and refresh_job is not None:
                window.after_cancel(refresh_job)

        window.bind("<Destroy>", cancel_refresh, add="+")

        def refresh():
            nonlocal refresh_job
            refresh_job = None
            viewer.tick()
            current = self.sharing.status()
            if enabled.get() != current["enabled"]:
                enabled.set(current["enabled"])
            prefix = f"@{current['channel']}   ·   " if current["channel"] else ""
            status.configure(text=prefix + current["message"])
            if "saved_login" in current:
                saved = current["saved_login"]
                notice = current["login_notice"]
                account_label.configure(text=notice or (
                    f"@{saved} is saved on this PC."
                    if saved else "Windows will remember your Twitch login on this PC."))
                if saved or notice:
                    if not forget_login.winfo_manager():
                        fit_login()
                else:
                    forget_login.grid_remove()
            else:
                account.grid_remove()
            if current["user_code"]:
                code.configure(text="Private code   " + current["user_code"])
                activation.grid(row=4, column=0, sticky="ew")
            else:
                activation.grid_remove()
            match = self.game.current(app.worker)
            cloud_status.configure(text=audio.shared.status if audio.shared else "")
            # Label the displayed snapshot, even if the worker is already
            # sampling the next area or the panel opens before the first poll.
            audio_only = (self.state or {}).get("slot") == AUDIO_ONLY_SLOT
            extra = ""
            if match.get("_game_audio_key") or match.get("_community_sequence"):
                community = bool(match.get("_community_sequence"))
                forget_button.configure(text="Ignore Match" if community else "Forget Match")
                forget_button.grid(row=3, column=1, sticky="e", padx=(px(10), 0))
                if audio_only:
                    extra = "   ·   Matched for this visit"
                else:
                    extra = "   ·   Community match" if community else "   ·   Saved audio match"
            else:
                forget_button.grid_remove()
            if not ((self.state or {}).get("song") or {}).get("stock"):
                if match.get("strategy") == "Alternate ROM arrangement":
                    extra = "   ·   Play opens another arrangement of this song"
                elif match.get("strategy") == "ROM song title":
                    extra = "   ·   Matching title across multiple ports"
                if not extra and match.get("submission_id") and match.get("author"):
                    extra = "   ·   Port by " + match["author"]
                if not audio_only and isinstance(self.game.catalog, PreviewCatalog):
                    extra += "   ·   Preview index"
            render_mine(self.dashboard_song()[0], extra)
            render_view(viewer.message or "No verified match for this music slot.")
            refresh_job = window.after(500, refresh)
        refresh()
        window.update_idletasks()
        width = min(max(frame.winfo_reqwidth(), wrap + px(82), inline_width + px(110)),
                    window.winfo_screenwidth() - px(56))
        height = min(frame.winfo_reqheight() + close_button.winfo_reqheight() + px(14),
                     window.winfo_screenheight() - px(110))
        window.geometry(f"{width}x{height}")
        window.minsize(min(width, max(px(420), forget_login.winfo_reqwidth() + px(220))),
                       min(height, px(320)))
        window.resizable(True, True)
        if owner and str(owner.tk.call("grab", "current", owner)) == str(owner):
            window.grab_set()
            window.bind("<Destroy>", lambda event: owner.grab_set()
                        if event.widget is window and owner.winfo_exists() else None, add="+")

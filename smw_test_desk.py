"""Star Road playtesting dialogs. Console work runs on a worker, Tk stays on its own thread."""
from __future__ import annotations

from concurrent.futures import Future
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import smw_playtesting as play
import smw_star_dialogs as dialogs
import smw_test_session as tracking


def _frame(parent, colors):
    return tk.Frame(parent, bg=colors["window"], bd=0)


def _button(app, owner, colors, label, command, tone="action", width=12):
    hover = {"green": "green_dark", "blue": "blue_dark", "alert": "alert_hover"}.get(tone, "selected")
    return app._make_action_button(owner, app._translate_ui_text(label), command, colors[tone],
                                   colors[hover], width=width, pad_y=5)


def _line(app, owner, colors, text="", ink="muted", **options):
    label = tk.Label(owner, text=text, anchor="w", justify="left", bg=owner.cget("bg"), fg=colors[ink],
                     font=("Segoe UI", 10), **options)
    label.pack(fill="x", pady=(app._ui_px(3), app._ui_px(6)))
    app._wrap_to_label_width(label)
    return label


def _text(owner, colors, height=6):
    host = _frame(owner, colors)
    host.pack(fill="both", expand=True)
    field = tk.Text(host, bg=colors["surface_deep"], fg=colors["text"], insertbackground=colors["text"],
                    selectbackground=colors["selected"], selectforeground=colors["text_strong"],
                    relief="flat", highlightthickness=1, highlightbackground=colors["border"],
                    highlightcolor=colors["green"], width=1, height=height, padx=10, pady=8,
                    font=("Segoe UI", 11), wrap="word", undo=True)
    scroll = ttk.Scrollbar(host, orient="vertical", command=field.yview)
    scroll.pack(side="right", fill="y")
    field.configure(yscrollcommand=scroll.set)
    field.pack(fill="both", expand=True)
    return field


def _show(field, value):
    field.configure(state="normal")
    field.delete("1.0", "end")
    field.insert("1.0", value)
    field.configure(state="disabled")


def _table(app, parent, colors, columns, rows=6):
    host = _frame(parent, colors)
    host.pack(fill="both", expand=True, pady=app._ui_px(5))
    host.columnconfigure(0, weight=1)
    host.rowconfigure(0, weight=1)
    table = ttk.Treeview(host, columns=tuple(key for key, _, _ in columns), height=rows,
                         style="StreamDeskLibrary.Treeview", selectmode="browse", show="headings")
    app._bind_fast_vertical_scroll(table, rows_per_notch=1)
    for key, title, width in columns:
        width = app._ui_px(width)
        table.heading(key, text=app._translate_ui_text(title), anchor="w")
        table.column(key, width=width, minwidth=width, stretch=True, anchor="w")
    x = ttk.Scrollbar(host, orient="horizontal", command=table.xview)
    y = ttk.Scrollbar(host, orient="vertical", command=table.yview)
    table.configure(xscrollcommand=x.set, yscrollcommand=y.set)
    table.grid(row=0, column=0, sticky="nsew")
    y.grid(row=0, column=1, sticky="ns")
    x.grid(row=1, column=0, sticky="ew")
    return table


def _dialog(app, owner, colors, title, game, size):
    dialog = app._create_tracker_dialog(owner)
    dialog._uses_stream_desk_palette = True
    dialog.title(title)
    dialog.configure(bg=colors["window"])
    dialog.transient(owner)
    dialog.resizable(True, True)
    app._size_dialog_for_ui(dialog, *size, 540, 450)
    creator = game.get("creator") or app._translate_ui_text("Unassigned")
    dialogs.heading(app, dialog, colors, name=f'{title}   /   {creator}   /   {game["sha256"][:10]}',
                    title=game["title"], accent=colors["green"], symbol="★")
    return dialog


def edit_entry(app, colors, journal, game, kind, *, parent=None, existing=None, saved=None):
    """Capture the context before the form can obscure the game window."""
    from PIL import Image, ImageTk
    tr, px = app._translate_ui_text, app._ui_px
    owner = parent or app.root
    old_grab = app.root.grab_current()
    context = dict(existing) if existing else tracking.context(app, game)
    image = None
    try:
        if existing:
            image = journal.image(game, existing)
        elif kind == "Issue" and context.get("active"):
            image = tracking.capture(app)
    except (OSError, ValueError):
        image = None
    dialog = _dialog(app, owner, colors, tr("Report Issue" if kind == "Issue" else "Testing Notes"),
                     dict(game, sha256=context["sha256"]), (805, 685 if kind == "Issue" else 540))
    preview_file = None
    changed = False
    bar = _frame(dialog, colors)
    bar.pack(side="bottom", fill="x", padx=px(18), pady=px(12))
    body = _frame(dialog, colors)
    body.pack(fill="both", expand=True, padx=px(18), pady=(px(9), 0))
    info = play.entry_info(context) if context.get("active") else (
        play.stamp(context["timestamp"]) + "  ·  " + tr("No live game data. Enter a level or room if known."))
    _line(app, body, colors, info)
    fields = _frame(body, colors)
    fields.pack(fill="x")
    inputs = {}
    for i, (key, title) in enumerate((("level", "Level"), ("room", "Room"))):
        tk.Label(fields, text=tr(title), bg=colors["window"], fg=colors["text"],
                 font=("Segoe UI", 10, "bold")).grid(row=0, column=i*2, padx=(px(10) if i else 0, px(7)))
        fields.columnconfigure(i*2+1, weight=1)
        box = tk.Entry(fields, bg=colors["surface_alt"], fg=colors["text_strong"], relief="flat",
                       insertbackground=colors["text"], font=("Segoe UI", 11), width=8)
        box.grid(row=0, column=i*2+1, sticky="ew", ipady=px(5))
        box.insert(0, context.get(key, ""))
        inputs[key] = box
    if kind == "Issue":
        attachment = _frame(body, colors)
        attachment.pack(side="bottom", fill="x", pady=(px(9), 0))
        thumb = tk.Label(attachment, bg=colors["surface_deep"], fg=colors["muted"],
                         font=("Segoe UI", 10), wraplength=px(220))
        thumb.pack(side="left", padx=(0, px(12)))
        controls = _frame(attachment, colors)
        controls.pack(side="left", fill="both", expand=True)

        def draw():
            nonlocal preview_file
            if image is None:
                thumb.configure(image="", text=tr("No screenshot"))
                preview_file = None
            else:
                small = image.copy()
                small.thumbnail((px(195), px(112)))
                preview_file = ImageTk.PhotoImage(small, master=thumb)
                thumb.configure(image=preview_file, text="")
            remove.configure(state="normal" if image is not None else "disabled")

        def attach():
            nonlocal image, changed
            path = filedialog.askopenfilename(parent=dialog, title=tr("Attach screenshot"),
                                               filetypes=[(tr("Image"), "*.png *.jpg *.jpeg *.webp")])
            if not path:
                return
            try:
                with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as picture:
                    if picture.width * picture.height > 32_000_000:
                        raise ValueError(tr("Choose an image under 32 megapixels."))
                    image = picture.convert("RGB")
                changed = True
                draw()
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                messagebox.showerror(tr("Report Issue"), str(exc), parent=dialog)

        def clear():
            nonlocal image, changed
            image, changed = None, True
            draw()

        _line(app, controls, colors, tr("Review the image before saving. Screenshots stay on this PC."))
        buttons = _frame(controls, colors)
        buttons.pack(fill="x")
        remove = _button(app, buttons, colors, "Remove", clear, width=10)
        dialogs.actions(buttons, (_button(app, buttons, colors, "Attach screenshot", attach, width=18), remove), px)
        draw()
    _line(app, body, colors, tr("What happened? Include steps to reproduce it." if kind == "Issue"
                                else "Notes for this level and build"), "text_strong")
    text = _text(body, colors)
    if existing:
        text.insert("1.0", existing["text"])

    def close():
        dialog.destroy()
        if old_grab and old_grab.winfo_exists():
            old_grab.grab_set()

    def submit():
        context.update({key: box.get() for key, box in inputs.items()})
        try:
            result = journal.save(game, kind, text.get("1.0", "end-1c"), context,
                                  image if changed or not existing else None,
                                  editing=existing["id"] if existing else None,
                                  keep_image=not changed or image is not None)
        except (OSError, ValueError) as exc:
            messagebox.showerror(tr("ROM Testing"), tr(str(exc)) if isinstance(exc, ValueError) else str(exc), parent=dialog)
            return
        close()
        app.status_var.set(tr("Saved to the playtesting journal."))
        if saved:
            saved(result["id"])

    dialogs.actions(bar, (_button(app, bar, colors, "Cancel", close),
                          _button(app, bar, colors, "Save", submit, "green")), px)
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda event: close())
    dialog.bind("<Control-Return>", lambda event: submit())
    dialog.grab_set()
    dialog.lift()
    text.focus_set()
    return dialog


class TestDesk:
    SECTIONS = ("Notes & Issues", "Compare Builds", "Versions & Saves", "Creator Profile", "Export Feedback")
    __test__ = False

    def __init__(self, tab, game):
        self.tab, self.game = tab, game
        self.app, self.journal, self.c = tab.app, tab.journal, tab.colors
        self.tr, self.px = tab.tr, tab.app._ui_px
        self.data_dir = tab.library.root.parent
        self.dialog = d = _dialog(self.app, self.app.root, self.c, self.tr("Test Details"), game, (1030, 705))
        self.busy = False
        foot = _frame(d, self.c)
        foot.pack(side="bottom", fill="x", padx=self.px(16), pady=self.px(10))
        self.close_button = self.button(foot, "Close", self.close, width=10)
        self.close_button.pack(side="right", padx=(self.px(10), 0))
        self.message = _line(self.app, foot, self.c, "", "green", width=1)
        nav = _frame(d, self.c)
        nav.pack(fill="x", padx=self.px(16), pady=self.px(12))
        self.nav = []
        for index, label in enumerate(self.SECTIONS):
            button = self.button(nav, label, lambda i=index: self.show(i), width=16)
            button.grid(row=0, column=index, sticky="ew", padx=self.px(2))
            nav.columnconfigure(index, weight=1, uniform="tabs")
            self.nav.append(button)
        self.picker = ttk.Combobox(nav, state="readonly", style="MyTracker.TCombobox",
                                   values=[self.tr(s) for s in self.SECTIONS])
        self.picker.bind("<<ComboboxSelected>>", lambda _: self.show(self.picker.current()))
        def fit(event):
            narrow = event.width < sum(b.winfo_reqwidth() + self.px(5) for b in self.nav)
            if narrow == bool(self.picker.winfo_manager()):
                return
            if narrow:
                for button in self.nav:
                    button.grid_remove()
                self.picker.grid(row=0, column=0, columnspan=len(self.nav), sticky="ew", ipady=self.px(5))
            else:
                self.picker.grid_remove()
                for button in self.nav:
                    button.grid()
        nav.bind("<Configure>", fit)
        self.body = _frame(d, self.c)
        self.body.pack(fill="both", expand=True, padx=self.px(16))
        d.protocol("WM_DELETE_WINDOW", self.close)
        d.bind("<Escape>", lambda _: self.close())
        d.grab_set()
        self.show(0)

    def button(self, owner, label, command, tone="action", width=13):
        return _button(self.app, owner, self.c, label, command, tone, width)

    def line(self, text, ink="muted"):
        return _line(self.app, self.body, self.c, text, ink)

    def table(self, columns, rows=6):
        return _table(self.app, self.body, self.c, columns, rows)

    def bar(self):
        host = _frame(self.body, self.c)
        host.pack(side="bottom", fill="x", pady=self.px(5))
        return host

    def close(self):
        if not self.busy:
            self.dialog.destroy()

    def error(self, exc):
        message = self.tr(str(exc)) if isinstance(exc, ValueError) else str(exc)
        messagebox.showerror(self.tr("ROM Testing"), message, parent=self.dialog)

    def show(self, index):
        if self.busy:
            return
        for child in self.body.winfo_children():
            child.destroy()
        self.message.configure(text="")
        self.picker.current(index)
        for i, button in enumerate(self.nav):
            button.configure(bg=self.c["blue" if i == index else "action"])
        try:
            self.items = self.journal.entries(self.game)
            self.snapshots = self.tab.library.snapshots(self.game)
            self.rows = play.builds(self.game, tracking.stats(self.data_dir, self.game), self.items, self.snapshots)
            (self.notes, self.compare, self.versions, self.profile, self.export)[index]()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.error(exc)

    def notes(self):
        self.line(self.tr("Log a bug during a tracked test with {key}. For console screenshots, open one OBS projector.").format(
            key=tracking.HOTKEY_LABEL))
        bar = self.bar()
        self.log = tree = self.table((("type", "Type", 85), ("level", "Level", 72), ("room", "Room", 75),
                                      ("summary", "Description", 215), ("build", "Build", 119), ("date", "Date", 175)), 5)
        summary = _text(self.body, self.c, 4)
        def entry():
            return next((e for e in self.items if e["id"] in tree.selection()), None)
        def select(event=None):
            item = entry()
            edit.configure(state="normal" if item else "disabled")
            delete.configure(state="normal" if item else "disabled")
            _show(summary, (play.entry_info(item) + "\n\n" + item["text"] if item else
                            self.tr("No notes yet. Add a note or report an issue for this build.")))
        def compose(kind="Note", existing=None):
            edit_entry(self.app, self.c, self.journal, self.game, kind, parent=self.dialog,
                       existing=existing, saved=self.refresh_notes)
        def modify():
            if item := entry():
                compose(item["kind"], item)
        def erase():
            if (item := entry()) and self.app._ask_localized_yes_no(
                    self.tr("Delete"), self.tr("Delete this entry and its saved screenshot?"), parent=self.dialog):
                try:
                    self.journal.delete(self.game, item["id"])
                    self.refresh_notes()
                except (OSError, ValueError) as exc:
                    self.error(exc)
            self.dialog.grab_set()
        edit = self.button(bar, "View / Edit", modify)
        delete = self.button(bar, "Delete", erase, "alert", 10)
        dialogs.actions(bar, (delete, edit, self.button(bar, "Report Issue", lambda: compose("Issue"), "blue"),
                              self.button(bar, "Add Note", compose, "green")), self.px)
        tree.bind("<<TreeviewSelect>>", select)
        tree.bind("<Double-1>", lambda _: modify())
        self.refresh_notes()
        select()

    def refresh_notes(self, selected=None):
        self.items = self.journal.entries(self.game)
        self.log.delete(*self.log.get_children())
        for item in self.items:
            self.log.insert("", "end", iid=item["id"], values=(
                self.tr(item["kind"]) + (" +" if item.get("image") else ""),
                item.get("level") or "—", item.get("room") or "—",
                " ".join(item["text"].split())[:140], item["sha256"][:10], play.stamp(item["timestamp"])))
        if self.items:
            key = selected or self.items[0]["id"]
            self.log.selection_set(key)
            self.log.see(key)

    def compare(self):
        self.line(self.tr("Each row shows a ROM version. Exits are the highest count reached. Best finish uses the finished game timer."))
        tree = self.table((("build", "Build", 145), ("sessions", "Sessions", 85), ("deaths", "Deaths", 78),
                           ("exits", "Exits", 70), ("time", "Play time", 110), ("best", "Best finish", 110),
                           ("issues", "Issues", 78), ("notes", "Notes", 78)), 4)
        for row in self.rows:
            tree.insert("", "end", iid=row["sha256"], values=(
                row["sha256"][:10] + (" ★" if row["sha256"] == self.game["sha256"] else ""),
                row["sessions"], row["deaths"], row["exits"], play.duration(row["elapsed"]),
                play.duration(row["best_time"]), row["issues"], row["notes"]))
        self.line(self.tr("Level breakdown for the selected version"), "text_strong")
        levels = self.table((("level", "Level", 100), ("deaths", "Deaths", 100),
                             ("clear", "Clears", 100), ("time", "Play time", 140)), 4)
        def detail(event=None):
            levels.delete(*levels.get_children())
            row = next((r for r in self.rows if r["sha256"] in tree.selection()), {})
            for label, info in sorted(row.get("levels", {}).items()):
                levels.insert("", "end", values=(label, info["deaths"], info["clears"], play.duration(info["elapsed"])))
            self.message.configure(text=self.tr("★ Current build"))
        tree.bind("<<TreeviewSelect>>", detail)
        tree.selection_set(self.game["sha256"])

    def profile(self):
        name = self.game["creator"]
        matches = [g for g in self.tab.records.values() if g["creator"].casefold() == name.casefold()]
        self.line((name or self.tr("Unassigned")) + "  ·  " + self.tr("{count} test ROMs").format(count=len(matches)), "text_strong")
        tree = self.table((("game", "Display name", 205), ("status", "Status", 146),
                           ("count", "Builds", 80), ("time", "Play time", 118),
                           ("deaths", "Deaths", 90), ("issues", "Issues", 86), ("notes", "Notes", 80)))
        seconds = deaths = complete = 0
        for game in sorted(matches, key=lambda g: g["title"].casefold()):
            notes = self.journal.entries(game)
            rows = play.builds(game, tracking.stats(self.data_dir, game), notes, [])
            elapsed = sum(row["elapsed"] for row in rows)
            count = sum(row["deaths"] for row in rows)
            seconds += elapsed
            deaths += count
            complete += int(game["status"] == "Completed")
            tree.insert("", "end", iid=game["id"], values=(
                game["title"], self.tr(game["status"]), len(rows), play.duration(elapsed), count,
                sum(row["issues"] for row in rows), sum(row["notes"] for row in rows)))
        tree.selection_set(self.game["id"])
        tree.see(self.game["id"])
        self.message.configure(text=f"{self.tr('Completed')} {complete}/{len(matches)}   ·   "
                                    f"{self.tr('Play time')} {play.duration(seconds)}   ·   {self.tr('Deaths')} {deaths}")

    def export(self):
        self.line(self.tr("Review your feedback below. HTML can include screenshots. Text exports contain no images."))
        bar = self.bar()
        content = self.journal, self.game, self.items, self.rows
        preview = _text(self.body, self.c)
        _show(preview, play.feedback(*content))
        def save(ext, pictures=False):
            name = re.sub(r'[<>:"/\\|?*]', "_", self.game["title"])
            file = filedialog.asksaveasfilename(parent=self.dialog, title=self.tr("Export Feedback"),
                    initialfile=f"{name} - {self.game['sha256'][:10]} - Feedback{ext}",
                    defaultextension=ext, filetypes=[(ext[1:].upper(), "*" + ext)])
            if not file:
                return
            try:
                play.export(file, *content, screenshots=pictures)
                self.message.configure(text=self.tr("Feedback saved on this PC."))
            except (OSError, ValueError) as exc:
                self.error(exc)
        buttons = [self.button(bar, "Save Text", lambda: save(".txt"), width=12)]
        if any(item.get("image") for item in self.items):
            buttons.append(self.button(bar, "HTML + Screenshots", lambda: save(".html", True), "blue", 20))
        buttons.append(self.button(bar, "Save HTML", lambda: save(".html"), "green", 12))
        dialogs.actions(bar, buttons, self.px)

    def versions(self):
        platform = self.tab.platform.get()
        hardware = platform in ("MiSTer", "FXPAK Pro")
        self.line(self.tr("Save in game, then return to the console menu. Backups include the ROM, SRAM and save states.")
                  if hardware else self.tr("Select MiSTer or FXPAK Pro in ROM Testing to manage console saves."))
        bar = self.bar()
        tree = self.table((("date", "Date", 186), ("version", "Build", 120), ("reason", "Action", 108),
                           ("platform", "Platform", 110), ("device", "Device", 138), ("saves", "Save files", 90)))
        def selected():
            return next((s for s in self.snapshots if s["id"] in tree.selection()), None)
        labels = {"backup": "Back Up Now", "fresh": "Start Fresh", "restore": "Restore Saves", "rollback": "Roll Back"}
        for item in self.snapshots:
            tree.insert("", "end", iid=item["id"], values=(
                item["date"], item["sha256"][:10], self.tr(item["reason"].capitalize()),
                item["platform"], item["device"], item["saves"]))
        actions = {}
        for name in ("fresh", "restore", "rollback", "backup"):
            actions[name] = self.button(bar, labels[name], lambda key=name: self.manage(key, selected()),
                                        {"fresh": "alert", "backup": "green"}.get(name, "action"), 15)
        dialogs.actions(bar, list(actions.values()), self.px)
        def enable(event=None):
            snap = selected()
            for name, button in actions.items():
                allowed = hardware and not self.busy
                if name in ("rollback", "restore"):
                    allowed = allowed and snap and snap["platform"] == platform and (
                        name == "rollback" or snap["sha256"] == self.game["sha256"])
                button.configure(state="normal" if allowed else "disabled")
        tree.bind("<<TreeviewSelect>>", enable)
        self.save_controls = enable
        if self.snapshots:
            tree.selection_set(self.snapshots[0]["id"])
        else:
            self.message.configure(text=self.tr("No indexed backups yet. Use Back Up Now to create one."))
        enable()

    def manage(self, action, snapshot):
        if self.busy or self.tab.busy():
            return
        app, platform = self.app, self.tab.platform.get()
        if platform not in ("MiSTer", "FXPAK Pro"):
            return
        restore = action in ("rollback", "restore")
        if restore and not snapshot:
            return
        try:
            target = app._test_rom_target(platform)
            device = (f"MiSTer · {app.config.get('active_mister_profile') or 'MiSTer'} ({target[1]})"
                      if platform == "MiSTer" else f"FXPAK Pro · {target[2]}" if target[2] else platform)
            question = self.tr({
                "backup": "Back up this ROM and its saves on this PC?",
                "fresh": "Start fresh? All current SRAM and save states for this test on this console will be backed up and cleared.",
                "restore": "Restore this backup? All current SRAM and save states for this test will be backed up and replaced.",
                "rollback": "Roll back this ROM and its saves? The current ROM, SRAM and save states will be backed up and replaced on this console. The PC test version will change too.",
            }[action])
            msg = f'{self.game["title"]} · {self.game["sha256"][:10]}\n{device}\n\n{question}'
            if restore:
                msg += f'\n\n{snapshot["label"]} · {snapshot["device"]} · {snapshot["saves"]} {self.tr("Save files")}'
                if snapshot["saves"] == 0:
                    msg += "\n" + self.tr("This backup has no save files. Your game will start fresh.")
            msg += "\n\n" + self.tr("Save your game and return to the console menu first.")
            if not app._ask_localized_yes_no(self.tr("Versions & Saves"), msg, parent=self.dialog):
                return
            if (platform == "MiSTer" and not app.mister_session_credentials_confirmed
                    and not app._prompt_mister_password(parent=self.dialog)):
                return
            if self.tab.platform.get() != platform or app.platform_var.get() != platform or app._test_rom_target(platform) != target:
                raise RuntimeError("The selected device or folder changed. Check your settings and retry.")
            if (self.tab.busy() or app._mister_operation_busy() or getattr(app, "_mister_setup_busy", False)
                    or any(getattr(app, key, None) and getattr(app, key).is_alive()
                           for key in ("fxpak_sd_scan_thread", "downloader_thread"))):
                raise RuntimeError("Wait for the current save or transfer to finish, then try again.")
        except (RuntimeError, OSError, ValueError) as exc:
            self.error(exc)
            return
        finally:
            if self.dialog.winfo_exists():
                self.dialog.grab_set()

        game = dict(self.game)
        result = Future()
        def work():
            try:
                result.set_result(app._manage_test_saves(
                    game, platform, target, action, snapshot["id"] if restore else None))
            except Exception as exc:
                result.set_exception(exc)

        def lock(value):
            self.busy = app.game_library_launching = app.test_rom_removing = value
            if self.tab.parent.winfo_exists():
                self.tab.update_buttons()
            if self.dialog.winfo_exists():
                for button in [*self.nav, self.close_button]:
                    button.configure(state="disabled" if value else "normal")
                self.picker.configure(state="disabled" if value else "readonly")
                self.save_controls()

        def finish():
            if not result.done():
                app.root.after(100, finish)
                return
            lock(False)
            error = result.exception()
            message = str(error) if error else result.result()
            app.status_var.set(message)
            if self.tab.parent.winfo_exists():
                self.tab.refresh(game["id"])
                self.tab.status.set(message)
            app._refresh_test_widget()
            if self.dialog.winfo_exists():
                if not error and action == "rollback":
                    self.close()  # The version in the dialog's header is now obsolete.
                else:
                    self.show(2)
                    self.message.configure(text=message, fg=self.c["red" if error else "green"])
                    if error:
                        self.error(error)

        lock(True)
        self.message.configure(text=self.tr("Checking the console and backing up progress…"))
        try:
            threading.Thread(target=work, name="Test ROM saves", daemon=True).start()
        except RuntimeError as exc:
            result.set_exception(exc)
        finish()

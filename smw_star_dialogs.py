"""Responsive Star Road controls for first launch and tracker-owned dialogs."""

import tkinter as tk

from smw_star_shell import mode_emblem
from smw_star_theme import Card, constellation


def heading(app, parent, colors, *, name, title, accent, symbol):
    """Keep the status symbol and the title together, leaving the full body for text."""
    px = app._ui_px
    bg = colors["surface_deep"]
    header = tk.Frame(parent, bg=bg, padx=px(19), pady=px(12), bd=0,
                      highlightbackground=colors["border"], highlightthickness=1)
    header.pack(fill="x")
    size = px(60)
    badge = tk.Canvas(header, bg=bg, width=size, height=size, bd=0,
                      highlightthickness=0, takefocus=False)
    badge.pack(side="left", padx=(0, px(14)))
    mode_emblem(badge, size, dict(colors, purple=accent, border_strong=accent))
    badge.create_text(size / 2, size / 2, text=symbol, fill=accent,
                      font=("Segoe UI", -px(26), "bold"))
    labels = tk.Frame(header, bg=bg)
    labels.pack(side="left", fill="x", expand=True)
    for text, font, ink in ((name.upper(), 9, accent), (title, 17, colors["text_strong"])):
        item = tk.Label(labels, text=text, bg=bg, fg=ink, font=("Segoe UI", font, "bold"),
                        bd=0, anchor="w", justify="left")
        item.pack(fill="x")
        app._wrap_to_label_width(item)
    constellation(app, labels, labels.winfo_children())


def actions(parent, buttons, px):
    """Keep natural translated button widths, moving overflow onto a new line."""
    gap = px(8)
    last = None

    def layout(_event=None):
        nonlocal last
        available = parent.winfo_width()
        if available <= 1:
            return
        sizes = tuple((min(available, b.winfo_reqwidth()), b.winfo_reqheight()) for b in buttons)
        if last == (available, sizes):
            return
        last = (available, sizes)
        # Lay out from the primary button back so it stays at the bottom right.
        groups = [[]]
        used = 0
        for index in reversed(range(len(buttons))):
            width, height = sizes[index]
            if used and used + width > available:
                groups.append([])
                used = 0
            groups[-1].append((buttons[index], available-used-width, width, height))
            used += width + gap
        top = 0
        for group in reversed(groups):
            height = max(item[-1] for item in group)
            for button, left, width, _ in group:
                button.place(x=left, y=top, width=width, height=height)
            top += height + gap
        parent.configure(height=top-gap)

    parent.bind("<Configure>", layout, add="+")
    for button in buttons:
        button.bind("<Configure>", layout, add="+")
    parent.after_idle(layout)


def _masthead(app, host, colors):
    try:
        from PIL import ImageTk
    except ImportError:
        return
    px = app._ui_px
    canvas = tk.Canvas(host, bg=colors["window"], width=1, height=px(136),
                       bd=0, highlightthickness=0, takefocus=False)
    canvas.pack(fill="x")
    size = None

    def paint(event):
        nonlocal size
        if event.width < px(80):
            return
        height = max(px(72), min(px(174), round(event.width / 5.7)))
        if size == (event.width, height):
            return
        size = event.width, height
        image = app._build_cropped_stream_desk_banner(*size)
        if image is None:
            canvas.pack_forget()
            return
        canvas.configure(height=height)
        canvas.photo = ImageTk.PhotoImage(image, master=canvas)
        canvas.delete("all")
        canvas.create_image(0, 0, anchor="nw", image=canvas.photo)

    canvas.bind("<Configure>", paint, add="+")
    canvas.bind("<Destroy>", lambda event: setattr(canvas, "photo", None), add="+")


def welcome(app, form, colors, platforms, choice):
    """Preview a platform without switching connections until setup is accepted."""
    px = app._ui_px
    _masthead(app, form, colors)
    card = Card(form, bg=colors["surface"], padx=px(19), pady=px(15),
                highlightthickness=1, highlightbackground=colors["border_strong"])
    card.pack(fill="both", expand=True, padx=px(18), pady=(0, px(12)))
    def copy(key, font, ink):
        label = tk.Label(card, text=app._setup_guide_text(key), bg=colors["surface"],
                         fg=colors[ink], font=font,
                         anchor="w", justify="left", bd=0, wraplength=px(710))
        label.pack(fill="x", pady=(0, px(8)))
        app._wrap_to_label_width(label)
        return label

    copy("welcome_title", ("Segoe UI", 18, "bold"), "text_strong")
    note = copy("welcome_message", ("Segoe UI", 11), "muted")
    separator = tk.Frame(card, bg=colors["border"], height=1)
    separator.pack(fill="x", pady=px(6))
    tk.Label(card, text=app._translate_ui_text("Select Platform"), bg=colors["surface"],
             fg=colors["purple"], anchor="w", font=("Segoe UI", 11, "bold")).pack(
                 fill="x", pady=(px(3), px(9)))
    row = tk.Frame(card, bg=colors["surface"])
    row.pack(fill="x", expand=True)
    tiles = {}
    compact = None

    def fit_note(event):
        # Keep the platform choices ahead of the personal note on short screens.
        nonlocal compact
        short = event.height < px(525) or event.width < px(640)
        if short != compact:
            compact = short
            note.pack_forget()
            if short:
                note.pack(after=row, fill="x", pady=(px(12), 0))
            else:
                note.pack(before=separator, fill="x", pady=(0, px(8)))

    form.master.bind("<Configure>", fit_note, add="+")

    def select(name, focus=True):
        choice.set(name)
        for key, (tile, label, check, plate) in tiles.items():
            selected = key == name
            bg = colors["selected" if selected else "surface_alt"]
            line = colors["green" if selected else "border_strong"]
            tile.configure(bg=bg, highlightbackground=line)
            tile.finish_edges()
            if plate is not None:
                plate.finish_edges()
            label.configure(bg=bg, fg=colors["text_strong"])
            check.configure(bg=bg, text="✓" if selected else "")
        if focus:
            tiles[name][0].focus_set()
        return "break"

    for i, name in enumerate(platforms):
        tile = Card(row, bg=colors["surface_alt"], bd=0, padx=px(10), pady=px(10),
                    highlightthickness=1, highlightcolor=colors["purple"],
                    cursor="hand2", takefocus=True)
        # The RetroArch logo is black on transparency. Use the same light
        # backing for every logo to preserve contrast when the tile is selected.
        plate = None
        logo = app.platform_icon_photos.get(name)
        if logo is not None:
            plate = Card(tile, bg="#E7DFFF", bd=0, highlightthickness=0, padx=px(4))
            plate.pack(pady=(0, px(5)))
            tk.Label(plate, image=logo, bg="#E7DFFF", bd=0, padx=0, pady=0).pack()
        label = tk.Label(tile, text=name, font=("Segoe UI", 11, "bold"), bd=0)
        label.pack(fill="both", expand=True)
        check = tk.Label(tile, fg=colors["green"], font=("Segoe UI", 11, "bold"), bd=0)
        check.place(relx=1, x=px(5), y=0, anchor="ne")
        tiles[name] = (tile, label, check, plate)
        targets = [tile, label, check]
        if plate is not None:
            targets.extend((plate, *plate.winfo_children()))
        for widget in targets:
            widget.bind("<Button-1>", lambda event, key=name: select(key))
        for key in ("<Return>", "<space>"):
            tile.bind(key, lambda event, key=name: select(key))
        for key, delta in (("<Left>", -1), ("<Right>", 1), ("<Up>", -1), ("<Down>", 1)):
            tile.bind(key, lambda event, j=(i+delta) % len(platforms): select(platforms[j]))
    select(choice.get(), focus=False)

    columns = 0
    # The three 108-pixel logos share a scale. Measure once independently of
    # Tk's initial 1-pixel placeholder and the stacked layout's hidden images.
    logo_width = max((logo.width() for logo in app.platform_icon_photos.values()), default=0)
    tile_width = max(px(112), logo_width) + px(50)

    def place_tiles(event):
        nonlocal columns
        gap = px(10)
        count = len(tiles) if event.width >= tile_width * len(tiles) else 1
        if columns == count:
            return
        columns = count
        for index, (tile, label, _, plate) in enumerate(tiles.values()):
            if plate is not None:
                if count == 1:
                    plate.pack_forget()
                else:
                    plate.pack(before=label, pady=(0, px(5)))
            row.columnconfigure(index, weight=int(index < count),
                                uniform="platform" if index < count else "")
            tile.grid(row=index // count, column=index % count, sticky="nsew",
                      padx=(gap if index % count else 0, 0),
                      pady=(gap if index // count else 0, 0))
    row.bind("<Configure>", place_tiles, add="+")

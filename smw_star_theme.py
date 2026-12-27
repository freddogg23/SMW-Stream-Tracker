"""Shared desktop controls for the Star Road interface."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk


def install(root, c, px):
    """Use the same colors for lazy-created controls and widgets already shown."""
    style = ttk.Style(root)
    entry = c["surface_deep"]
    ink = c["text_strong"]
    selected = c["selected"]
    edge = c["border_strong"]
    for control in ("*TCombobox*Listbox", "*Listbox", "*Entry", "*Spinbox", "*Text"):
        for option, value in (
            ("background", entry), ("foreground", ink), ("selectBackground", selected),
            ("selectForeground", ink), ("insertBackground", ink),
            ("disabledForeground", c["muted_dim"]), ("disabledBackground", c["surface_alt"]),
            ("highlightColor", c["purple"]), ("highlightBackground", edge),
        ):
            root.option_add(control + "." + option, value)
    for control in ("*Frame", "*Toplevel", "*Label", "*Checkbutton", "*Radiobutton"):
        root.option_add(control + ".background", c["surface"])
        root.option_add(control + ".foreground", ink)
        root.option_add(control + ".activeBackground", selected)
        root.option_add(control + ".activeForeground", ink)
    for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar",
                 "Mario.Vertical.TScrollbar", "Mario.Horizontal.TScrollbar"):
        style.configure(name, troughcolor=entry, background=c["scroll"], bordercolor=entry,
                        lightcolor=c["scroll"], darkcolor=c["scroll"], arrowcolor=entry)
        style.map(name, background=[("active", c["purple"]), ("!active", c["scroll"])])
    style.configure("TSeparator", background=c["border"])
    style.configure("TFrame", background=c["surface"])
    style.configure("TLabel", foreground=c["text"], background=c["surface"])
    style.configure("TProgressbar", troughcolor=entry, background=c["green"],
                    lightcolor=c["green"], darkcolor=c["green"], bordercolor=c["border"])
    for name in ("TCombobox", "Mario.TCombobox", "HackPicker.TCombobox",
                 "MyTracker.TCombobox", "Downloader.TCombobox", "TEntry", "TSpinbox"):
        style.configure(name, fieldbackground=entry, background=c["action"], foreground=ink,
                        arrowcolor=c["purple"], insertcolor=ink, arrowsize=px(21),
                        bordercolor=edge, lightcolor=edge, darkcolor=edge)
        style.map(name, fieldbackground=[("disabled", c["surface_alt"]), ("!disabled", entry)],
                  foreground=[("disabled", c["muted_dim"]), ("!disabled", ink)],
                  background=[("active", selected), ("!active", c["action"])],
                  bordercolor=[("focus", c["purple"]), ("!focus", edge)],
                  selectbackground=[("!disabled", selected)], selectforeground=[("!disabled", ink)])
    style.configure("HackPicker.TCombobox", padding=3, font=("Segoe UI", 10))
    style.configure("Treeview", background=entry, fieldbackground=entry, foreground=c["text"],
                    bordercolor=c["border"], lightcolor=c["border"], darkcolor=c["border"])
    style.map("Treeview", background=[("selected", selected)], foreground=[("selected", ink)])
    style.configure("Treeview.Heading", background=c["surface_alt"], foreground=c["text"],
                    bordercolor=c["border"], lightcolor=c["border"], darkcolor=c["border"])
    style.map("Treeview.Heading", background=[("active", selected)], foreground=[("active", ink)])
    style.configure("TNotebook", background=c["window"], bordercolor=c["border"])
    style.configure("TNotebook.Tab", background=c["surface_alt"], foreground=c["text"])
    style.map("TNotebook.Tab", background=[("selected", selected), ("active", c["action"])],
              foreground=[("selected", ink), ("active", ink)])


def dropdown(tkapp, path, c):
    # The popdown belongs to Tcl and can survive repeated appearance changes.
    try:
        tkapp.call(path, "configure", "-background", c["surface_deep"],
                   "-foreground", c["text"], "-selectbackground", c["selected"],
                   "-selectforeground", c["text_strong"], "-selectborderwidth", 0,
                   "-highlightbackground", c["border_strong"], "-relief", "flat")
    except tk.TclError:
        pass


def action_colors(color, hover, c, dark, light, old):
    """Resolve semantic button colors, including older page builders."""
    key = str(color).lower()
    def matches(*names):
        return any(p[name].lower() == key for p in (dark, light) for name in names)
    def legacy(*names):
        return any(old[name].lower() == key for name in names)
    if matches("green", "green_dark") or legacy("green", "green_dark", "good"):
        return c["green"], c["green_dark"]
    if matches("red", "alert") or legacy("red", "bad") or key in ("#e53935", "#e43a35"):
        return c["alert"], c["alert_hover"]
    if matches("purple", "blue", "blue_dark") or legacy("blue", "navy", "purple", "orange"):
        return c["purple"], "#BFA4FC" if c["window"] == dark["window"] else c["blue_dark"]
    if matches("yellow", "orange") or legacy("yellow", "warning"):
        return c["yellow"], c["orange"]
    if matches("action", "surface", "surface_alt", "surface_deep", "selected", "window", "topbar"):
        return c["action"], c["selected"]
    return color, hover


def button_ink(bg, default="#FFFFFF"):
    """Choose readable type on mint, lavender, amber and custom action fills."""
    value = str(bg)
    if len(value) != 7 or value[0] != "#":
        return default
    try:
        rgb = [int(value[i:i+2], 16) / 255 for i in (1, 3, 5)]
    except ValueError:
        return default
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    luminance = sum(a*b for a, b in zip(linear, (.2126, .7152, .0722)))
    return "#100F20" if luminance >= .198 else "#FFFFFF"


def constellation(app, host, labels):
    """Decorate unused header space, giving translated titles and controls priority."""
    from smw_star_shell import star_strip
    px = app._ui_px
    panel = star_strip(host, bg=host.cget("bg"), width=px(245), height=px(60), fade_right=True)
    def resize(event=None):
        room = host.winfo_width() - max((w.winfo_reqwidth() for w in labels), default=0) - px(45)
        if room < px(110):
            panel.place_forget()
        else:
            panel.place(relx=1, x=-px(8), rely=.5, anchor="e",
                        height=min(host.winfo_height(), px(82)), width=min(room, px(360)))
    host.bind("<Configure>", resize, add="+")
    for child in labels:
        child.bind("<Configure>", resize, add="+")


class Card(tk.Frame):
    """Give padded native panels the same edges as the dashboard.

    The four small corner tiles are outside the geometry manager, so controls
    and scroll regions keep exactly the same measurements as in a plain Frame.
    """
    def __init__(self, parent, **options):
        super().__init__(parent, **options)
        self._tiles = []
        self._last_style = None
        self.bind("<Map>", self.finish_edges, add="+")
        self.bind("<Destroy>", self._clear, add="+")

    def _clear(self, event):
        if event.widget is self:
            self._tiles.clear()

    def finish_edges(self, event=None):
        if not self.winfo_ismapped():
            return
        try:
            from PIL import Image, ImageDraw, ImageTk
            outer = self.master.cget("bg")
            inner = self.cget("bg")
            edge = self.cget("highlightbackground") if int(self.cget("highlightthickness")) else inner
            radius = min(20, max(8, round(8 * float(self.tk.call("tk", "scaling")))))
            style = outer, inner, edge, radius
            if style == self._last_style:
                return
            if not all(str(color).startswith("#") for color in (outer, inner, edge)):
                return
            self._last_style = style
            n = radius * 4
            tile = Image.new("RGB", (n, n), outer)
            draw = ImageDraw.Draw(tile)
            draw.ellipse((0, 0, 2*n-1, 2*n-1), fill=inner, outline=edge, width=4)
            tile = tile.resize((radius, radius), Image.Resampling.LANCZOS)
            if not self._tiles:
                for x, y, anchor in ((0, 0, "nw"), (0, 1, "sw"), (1, 1, "se"), (1, 0, "ne")):
                    corner = tk.Label(self, bg=outer, bd=0, padx=0, pady=0, takefocus=False,
                                      highlightthickness=0)
                    corner.place(relx=x, rely=y, anchor=anchor, bordermode="outside")
                    self._tiles.append(corner)
            for corner in self._tiles:
                corner.photo = ImageTk.PhotoImage(tile, master=corner)
                corner.configure(image=corner.photo)
                corner.lift()
                tile = tile.transpose(Image.Transpose.ROTATE_90)
        except (ImportError, AttributeError, tk.TclError, ValueError):
            return



def illustrated_action(parent, app, base, colors, label, command, scene):
    """Use local library thumbnails, without starting any download on page open."""
    px = app._ui_px
    tile = Card(parent, bg=colors["surface_alt"], highlightthickness=1,
                highlightbackground=colors["border"], padx=px(12), pady=px(12))
    tile.columnconfigure(0, weight=1)
    button = app._make_action_button(tile, text=label, command=command, bg=colors["action"],
                                     active_bg=colors["selected"], width=20, pad_y=9, font_size=11)
    button.grid(row=1, column=0, sticky="ew")
    try:
        from smw_star_road import _thumbnail
        from PIL import ImageTk
        scene_path = base / "game_mode_assets" / ("stage_scene_" + scene + ".png")
        if not scene_path.exists():
            return tile
        preview = tk.Canvas(tile, bg=tile["bg"], height=px(144), width=1,
                            highlightthickness=0, bd=0, cursor="hand2")
        preview.grid(row=0, column=0, sticky="ew", pady=(0, px(10)))
        def paint(event):
            if event.width < 4 or event.height < 4:
                return
            try:
                preview.photo = ImageTk.PhotoImage(_thumbnail(base, scene, event.width, event.height), master=preview)
            except (ValueError, OSError):
                preview.grid_remove()
                return
            preview.delete("all")
            preview.create_image(0, 0, anchor="nw", image=preview.photo)
        preview.bind("<Configure>", paint)
        preview.bind("<ButtonRelease-1>", lambda e: button.invoke() if
                     0 <= e.x < preview.winfo_width() and 0 <= e.y < preview.winfo_height() else None)
        preview.bind("<Destroy>", lambda e: setattr(preview, "photo", None))
    except ImportError:
        pass
    return tile

"""Illustrated masthead and section titles shared by the Star Road pages."""

from functools import lru_cache
from pathlib import Path
import threading
import tkinter as tk
from tkinter import font as tkfont
from smw_star_theme import button_ink

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:  # Keep the navigation and headings usable without artwork.
    Image = ImageDraw = ImageTk = None


# Only these root pages replace the shared masthead. Child pages keep theirs.
MENU_SCENES = {
    "overview": ("overview", "Overview"),
    "my_tracker": ("tracker", "My Tracker"),
    "platform_game_library": ("library", "Game Library"),
    "game_modes": ("modes", "Game Modes"),
    "smwcentral": ("smwcentral", "SMW Central"),
    "language": ("language", "Language"),
    "music_identifier": ("music", "Music Identifier & Radio"),
    "settings": ("settings", "Settings"),
}


def top_bar_wordmark(bar, title, status, source, px):
    """Keep the original banner lettering centered across the whole window."""
    if source is None or ImageTk is None:
        return None
    logo = source.crop(source.getbbox())
    height = px(44)
    width = max(1, round(height * logo.width / logo.height))
    photo = ImageTk.PhotoImage(
        logo.resize((width, height), Image.Resampling.LANCZOS), master=bar)
    label = tk.Label(bar, image=photo, bg=bar.cget("bg"), bd=0,
                     highlightthickness=0, padx=0, pady=0)
    label.image = photo
    margin = px(10)

    def position(_event):
        # A queued resize can run while Tk dismantles the bar for a rebuild.
        if not (title.winfo_exists() and status.winfo_exists() and label.winfo_exists()):
            return
        # Localized page names and live connection text can change width
        # without resizing the window. Give both controls priority.
        left = title.winfo_x() + title.winfo_width() + margin
        right = status.winfo_x() - margin
        if right - left < width:
            label.place_forget()
            return
        x = max(left, min((bar.winfo_width() - width) // 2, right - width))
        label.place(x=x, rely=.5, anchor="w", bordermode="ignore")

    for widget in (bar, title, status):
        widget.bind("<Configure>", position, add="+")
    label.bind("<Destroy>", lambda event: setattr(event.widget, "image", None), add="+")
    return label


@lru_cache(maxsize=1)
def _menu_master(base, scene):
    # Keep the current full-resolution illustration for resize events. The
    # dashboard's general asset cache would retain all eight 4x canvases.
    with Image.open(Path(base) / "app_assets" / "menu_banners" / (scene + ".png")) as image:
        return image.convert("RGBA")


def _on_window(art, background):
    # Windows otherwise has to alpha-blend the full banner during *every*
    # expose. Blend the rounded corners once against the actual canvas color.
    if background is None:
        return art
    opaque = Image.new("RGB", art.size, background)
    opaque.paste(art, mask=art.getchannel("A"))
    return opaque


def _render_menu_scene(base, scene, width, height, sky, background=None):
    """Render once at the final pixel size. Captions remain native Tk text."""
    from smw_star_road_art import _corners
    source = _menu_master(base, scene)
    # Anchor the complete illustration to the right on ultrawide displays.
    # Only extend the solid title area, never crop a character.
    span = min(width, round(source.width * height / source.height))
    art = source.resize((span, height), Image.Resampling.LANCZOS)
    if sky != "#102a44":
        mask = Image.new("L", (span, 1))
        mask.putdata([round(255*min(1, max(0, (.58-i/span)/.14))) for i in range(span)])
        art.paste(sky, (0, 0, span, height), mask.resize((span, height)))
        _corners(art, height * .09)
    if span < width:
        backdrop = Image.new("RGBA", (width, height), sky)
        backdrop.alpha_composite(art, (width - span, 0))
        _corners(backdrop, height * .09)
        art = backdrop
    return _on_window(art, background)


# One display-sized image per root page, with a 64 MiB upper bound for the
# RGBA pixels. Larger windows still render from the full-resolution master.
_MAX_BANNER_PIXELS = (64 * 1024 * 1024) // (4 * len(MENU_SCENES))
_menu_scene = lru_cache(maxsize=len(MENU_SCENES))(_render_menu_scene)


def _scene_height(width, limit):
    return max(1, min(limit, round(width * 168 / 1350)))


class _BannerPreparation:
    """A single Pillow worker for the latest display size and theme."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pending = []
        self.current = None
        self.worker = None

    def start(self, base, width, height, sky, background):
        with self.lock:
            self.pending = [(base, scene, width, height, sky, background)
                            for scene, _ in MENU_SCENES.values()]
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._prepare, name="Menu artwork", daemon=True)
                self.worker.start()

    def preparing(self, key):
        with self.lock:
            # Never keep an open page polling if the background thread exited.
            if self.worker is None or not self.worker.is_alive():
                return False
            if key == self.current:
                return True
            if key in self.pending:
                # A click takes priority over the remaining background work.
                self.pending.remove(key)
                self.pending.insert(0, key)
                return True
            return False

    def _prepare(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.current = self.worker = None
                    return
                self.current = self.pending.pop(0)
            try:
                _menu_scene(*self.current)
            except (ImportError, OSError, ValueError):
                # The regular menu can still display its caption without art.
                pass


_banners = _BannerPreparation()


def prewarm_menu_banners(base, page_width, px, colors):
    """Prepare likely illustrations after startup. All Tk calls stay on the caller."""
    if ImageTk is None or page_width < 2:
        return
    width = max(page_width, px(830)) - 2 * max(20, px(20))
    height = _scene_height(width, max(190, px(190)))
    if width * height <= _MAX_BANNER_PIXELS:
        _banners.start(base, width, height, MenuBanner._sky_color(colors), colors["window"])


class MenuBanner(tk.Canvas):
    """The selected menu artwork with live, localized text and keyboard-accessible actions."""

    def __init__(self, parent, app, base, colors, page_key, subtitle, *, platform=None):
        self._app = app
        px = self._px
        super().__init__(parent, width=1, height=px(168), bg=colors["window"],
                         bd=0, highlightthickness=0, takefocus=False)
        self.pack(fill="x", padx=px(20), pady=px(11))
        self._base = base
        self._colors = colors
        self._sky = self._sky_color(colors)
        self._scene, title = MENU_SCENES[page_key]
        self._title = app._translate_ui_text(title)
        self._subtitle = subtitle if isinstance(subtitle, tk.Variable) else app._translate_ui_text(subtitle)
        self._platform = platform
        self._actions = tk.Frame(self, bg=self._sky, bd=0)
        self._actions.bind("<Configure>", self._queue_layout)
        self._limit = None
        self._pending = None
        self._art_pending = None
        self._art_size = None
        self._photo = None
        self._traces = [(v, v.trace_add("write", self._queue_layout))
                        for v in (self._subtitle, platform) if isinstance(v, tk.Variable)]
        self.bind("<Configure>", self._queue_layout)
        self.bind("<Destroy>", self._clear)

    def _px(self, value):
        # Keep the preview's pixel sizes at normal desktop widths, including
        # displays where the table controls use the compact 75% scale.
        return max(value, self._app._ui_px(value))

    def add_action(self, label, command, *, primary=False, destructive=False):
        c = self._colors
        if destructive:
            colors = (c["alert"], c["alert_hover"])
        elif primary:
            colors = (c["green"], c["green_dark"])
        else:
            colors = (c["action"], c["selected"])
        return self.add_control(self._app._make_action_button, label, command, *colors,
                                width=0, font_size=-self._px(15), pad_y=5)

    def add_control(self, factory, *args, **kwargs):
        """Keep both buttons and the Settings search field in the responsive row."""
        control = factory(self._actions, *args, **kwargs)
        column = len(self._actions.grid_slaves())
        self._actions.columnconfigure(column, weight=control.winfo_reqwidth())
        control.grid(row=0, column=column, sticky="ew", padx=(self._px(10) if column else 0, 0))
        self._queue_layout()
        return control

    def limit_height(self, height):
        if self._limit != height:
            self._limit = height
            self._queue_layout()

    def set_page(self, page_key, subtitle):
        """Change the Settings illustration while retaining the live search controls."""
        scene, title = MENU_SCENES[page_key]
        if self._scene != scene:
            self._scene = scene
            self._art_size = None
            self._title = self._app._translate_ui_text(title)
            self._subtitle = self._app._translate_ui_text(subtitle)
            self._queue_layout()

    @staticmethod
    def _sky_color(colors):
        return "#e1edff" if button_ink(colors["window"]) != "#FFFFFF" else "#102a44"

    def set_surround(self, colors):
        self._colors = colors
        self._sky = self._sky_color(colors)
        self.configure(bg=colors["window"])
        self._queue_layout()

    def _clear(self, _event):
        if self._pending:
            self.after_cancel(self._pending)
        if self._art_pending:
            self.after_cancel(self._art_pending)
        for variable, token in self._traces:
            variable.trace_remove("write", token)
        self._traces.clear()
        self._photo = None

    def _queue_layout(self, *_):
        if not self._pending:
            self._pending = self.after_idle(self._layout)

    def _background(self, width, height):
        background = self.cget("bg")
        if self._art_size == (width, height, self._sky, background):
            return
        if self._art_pending:
            self.after_cancel(self._art_pending)
            self._art_pending = None
        self._art_size = width, height, self._sky, background
        self.delete("scene")
        key = self._base, self._scene, *self._art_size
        if ImageTk and _banners.preparing(key):
            # Let the text and controls appear immediately during a very early
            # click. A pending resize, section change or close cancels the retry.
            self.create_rectangle(0, 0, width, height, fill=self._sky, outline="", tags="scene")
            self._art_pending = self.after(16, self._finish_background, key)
            return
        self._show_background(key)

    def _finish_background(self, key):
        self._art_pending = None
        if self._art_size != key[2:] or self._scene != key[1]:
            return
        if _banners.preparing(key):
            self._art_pending = self.after(16, self._finish_background, key)
            return
        self.delete("scene")
        self._show_background(key)
        self.tag_lower("scene")

    def _show_background(self, key):
        width, height = key[2:4]
        if ImageTk:
            try:
                render = _menu_scene if width * height <= _MAX_BANNER_PIXELS else _render_menu_scene
                art = render(*key)
                self._photo = ImageTk.PhotoImage(art, master=self)
                self.create_image(0, 0, image=self._photo, anchor="nw", tags="scene")
                return
            except (ImportError, OSError, ValueError):
                pass
        self.create_rectangle(0, 0, width, height, fill=self._sky, outline="", tags="scene")

    def _fit_font(self, text, size, room, weight):
        font = tkfont.Font(root=self, family="Segoe UI", size=-size, weight=weight)
        measured = font.measure(text)
        if measured > room:
            font.configure(size=-max(self._px(12), int(size * room / measured)))
        return font

    def _layout(self):
        self._pending = None
        px, w = self._px, self.winfo_width()
        if w < 2:
            return
        h = _scene_height(w, self._limit or px(190))
        span = min(w, round(1350 * h / 168))
        x = round(.16 * h)
        self.delete("copy")
        room = max(1, w - round(.59 * span) - x)
        title_size = max(px(22), min(px(38), round(h * .23)))
        self._heading = self._fit_font(self._title, title_size, room, "bold")
        title = self.create_text(x, 0, anchor="nw", font=self._heading, fill=self._colors["text_strong"],
                                 text=self._title, tags="copy")
        # Measure the actual Tk lines before positioning the group. Localized
        # progress totals can wrap to two or three lines on compact displays.
        title_h = self.bbox(title)[3]
        caption_id = None
        text_h = title_h
        if h >= px(72):
            caption = self._subtitle.get() if isinstance(self._subtitle, tk.Variable) else self._subtitle
            if self._platform is not None:
                caption = f"{self._platform.get()}   ·   {caption}"
            r = px(4)
            self._caption = self._fit_font(caption, min(px(16), max(px(14), round(h * .10))),
                                           max(1, room - 5*r), "normal")
            if self._caption.measure(caption) > room - 4*r:
                caption = caption.replace("   ·   ", " · ")
            caption_id = self.create_text(x+4*r, 0, anchor="nw", width=max(1, room-4*r),
                                          font=self._caption, fill=self._colors["text"], text=caption,
                                          tags=("copy", "caption"))
            caption_h = self.bbox(caption_id)[3]
            gap = max(px(2), round(.26*h - (title_h + caption_h)/2))
            text_h += gap + caption_h
        h = max(h, text_h + px(6))
        has_actions = bool(self._actions.grid_slaves())
        # On narrow windows the action row goes below the scene, clear of the artwork.
        below = has_actions and (self._actions.winfo_reqwidth() + x > w - .54 * span
                                 or self._actions.winfo_reqheight() > h * .31
                                 or text_h + px(10) > h * .66)
        inline = has_actions and not below
        top = round(((.66 if inline else 1) * h - text_h)/2)
        self.coords(title, x, top)
        if caption_id:
            cy = top + title_h + gap
            self.coords(caption_id, x+4*r, cy)
            dot = cy + self._caption.metrics("linespace") // 2
            self.create_oval(x, dot-r, x+2*r, dot+r, fill=self._colors["green"], outline="", tags="copy")
        height = h
        if has_actions:
            row_bg = self.cget("bg") if below else self._sky
            if self._actions.cget("bg") != row_bg:
                self._actions.configure(bg=row_bg)
                for control in self._actions.grid_slaves():
                    if isinstance(control, tk.Canvas):
                        tk.Canvas.configure(control, bg=row_bg)
            self._actions.place(x=0 if below else x, y=h + px(8) if below else round(h * .66),
                                width=min(w, self._actions.winfo_reqwidth()))
            if below:
                height += px(8) + self._actions.winfo_reqheight()
        if int(self.cget("height")) != height:
            self.configure(height=height)
        self._background(w, h)
        self.tag_lower("scene")


@lru_cache(maxsize=8)
def _stars(width, height, fade_right):
    """Transparent edges allow a live theme switch without repainting artwork."""
    # A soft violet glow behind the constellation, rendered at low resolution.
    glow = Image.new("RGBA", (48, 16), "#8B60F0")
    center = .5 if fade_right else .76
    alpha = Image.new("L", glow.size)
    for x in range(48):
        for y in range(16):
            radius = ((x/47-center)/center) ** 2 + ((y/15-.5)*2) ** 2
            alpha.putpixel((x, y), round(76 * max(0, 1-radius)**2))
    glow.putalpha(alpha)
    band = glow.resize((width, height), Image.Resampling.BILINEAR)
    draw = ImageDraw.Draw(band)
    for i in range(min(55, width // 10)):
        x, y = round(width*(.08+.86*(i*.618 % 1))), round(height*(.12+.76*(i*.413 % 1)))
        r = max(1, height // 64)
        draw.ellipse((x, y, x+r, y+r), fill="#B09CDFAC")
    for sx, sy, size, color in (
        (.27, .66, .055, "#A283ED"), (.46, .37, .094, "#AD99F6"),
        (.63, .58, .14, "#ADDDFF"), (.82, .29, .055, "#A283ED"),
    ):
        x, y = width*sx, height*sy
        r = min(height, width/3) * size
        draw.polygon([(x, y-r), (x+.19*r, y-.19*r), (x+.78*r, y), (x+.19*r, y+.19*r),
                      (x, y+r), (x-.19*r, y+.19*r), (x-.78*r, y), (x-.19*r, y-.19*r)],
                     fill=color)
    return band


def star_strip(parent, *, bg, width, height, fade_right=False):
    """Fit a decorative constellation inside space left free by the controls."""
    canvas = tk.Canvas(parent, width=width, height=height, bg=bg, bd=0,
                       highlightthickness=0, takefocus=False)
    if ImageTk is not None:
        def draw(event):
            canvas.delete("all")
            canvas.photo = ImageTk.PhotoImage(
                _stars(max(1, event.width), max(1, event.height), fade_right), master=canvas)
            canvas.create_image(0, 0, anchor="nw", image=canvas.photo)

        canvas.bind("<Configure>", draw, add="+")
        canvas.bind("<Destroy>", lambda event: setattr(event.widget, "photo", None), add="+")
    return canvas


@lru_cache(maxsize=6)
def _medallion(size, surface, color, accent):
    """Antialiased halo behind the existing game-mode icon."""
    n = size * 2
    image = Image.new("RGBA", (n, n))
    draw = ImageDraw.Draw(image)
    for inset, fill, outline in ((.05, None, color), (.105, surface, color)):
        margin = round(n * inset)
        draw.ellipse((margin, margin, n - margin, n - margin),
                     fill=fill, outline=outline, width=2)
    for sx, sy, scale in ((.13, .24, .046), (.84, .79, .056), (.85, .22, .03)):
        x, y, r = sx*n, sy*n, scale*n
        draw.polygon([(x, y-r), (x+.22*r, y-.22*r), (x+.78*r, y), (x+.22*r, y+.22*r),
                      (x, y+r), (x-.22*r, y+.22*r), (x-.78*r, y), (x-.22*r, y-.22*r)],
                     fill=accent)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def mode_emblem(canvas, size, colors):
    if ImageTk is None:
        return
    if not hasattr(canvas, "_halo"):
        canvas.bind("<Destroy>", lambda event: setattr(event.widget, "_halo", None), add="+")
    image = _medallion(size, colors["surface_alt"], colors["border_strong"], colors["purple"])
    canvas._halo = ImageTk.PhotoImage(image, master=canvas)
    canvas.create_image(0, 0, anchor="nw", image=canvas._halo)


def heading(app, parent, colors, *, kicker, title, subtitle="", sidebar=False):
    """Keep translated text native and let it claim space before decoration."""
    px = app._ui_px
    bg = colors["surface"]
    panel = tk.Frame(parent, bg=bg, padx=px(26), pady=px(15), bd=0,
                     highlightbackground=colors["border"], highlightthickness=1)
    panel.pack(fill="x")
    row = tk.Frame(panel, bg=bg, bd=0)
    row.pack(fill="x")
    kicker_text = app._translate_ui_text(kicker)
    title_text = app._translate_ui_text(title)
    if kicker_text.casefold() == title_text.casefold():
        kicker_text = "SMW Stream Tracker"
    kicker_label = tk.Label(row, text=kicker_text.upper(), font=("Segoe UI", 9, "bold"),
                            fg=colors["green"], bg=bg, anchor="w", justify="left")
    kicker_label.pack(fill="x")
    app._wrap_to_label_width(kicker_label)
    title_label = tk.Label(row, text=title_text, font=("Segoe UI", 25 if sidebar else 23, "bold"),
                           fg=colors["text_strong"], bg=bg, anchor="w", justify="left")
    title_label.pack(fill="x", pady=(px(2), 0))
    app._wrap_to_label_width(title_label)
    if subtitle:
        subtitle_label = tk.Label(panel, text=app._translate_ui_text(subtitle),
                                  font=("Segoe UI", 10), fg=colors["muted"], bg=bg,
                                  anchor="w", justify="left")
        subtitle_label.pack(fill="x", pady=(px(5), 0))
        app._wrap_to_label_width(subtitle_label)

    from smw_star_theme import constellation
    constellation(app, row, [kicker_label, title_label])
    return panel


@lru_cache(maxsize=3)
def masthead(base, width, height, *, light=False, background=None):
    """Match the dashboard skyline and add the tracker's existing wordmark."""
    from smw_star_road_art import banner, _asset, _corners

    padding = max(1, round(height * .09))
    w, h = max(1, width - 4*padding), max(1, height - 2*padding)
    # Cap the sky's aspect ratio on short windows to preserve the artwork.
    # Fill the remaining space with the constellation on the left.
    scene = banner(base, min(w, 11*h), h, light=light)
    sky = Image.new("RGBA", (w, h))
    sky.alpha_composite(scene, (w - scene.width, 0))
    left = max(1, w - scene.width + round(.40*scene.width))
    gradient = Image.new("RGBA", (3, 1))
    gradient.putdata([(220, 208, 255, 255), (230, 225, 255, 255), (225, 237, 255, 255)]
                     if light else [(61, 42, 113, 255), (43, 38, 86, 255), (16, 42, 68, 255)])
    sky.alpha_composite(gradient.resize((left, h)))
    logo = _asset(base, "banner_title_assets", "smw_stream_tracker_logo")
    logo = logo.crop(logo.getbbox())
    factor = min(.77*h/logo.height, .62*left/logo.width)
    logo = logo.resize((max(1, round(logo.width*factor)), max(1, round(logo.height*factor))),
                       Image.Resampling.LANCZOS)
    flank = (left - logo.width)//2
    if flank > h//2:
        stars = _stars(flank, h, True)
        sky.alpha_composite(stars.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
        sky.alpha_composite(stars, (left-flank, 0))
    sky.alpha_composite(logo, (flank, (h - logo.height)//2))
    _corners(sky, h * .14)
    image = Image.new("RGBA", (width, height))
    image.alpha_composite(sky, ((width-w)//2, (height-h)//2))
    return _on_window(image, background)

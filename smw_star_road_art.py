"""Static artwork for the Star Road dashboard, independent of Tk and game state.

All sizes are display pixels. The returned RGBA images are shared by the
dashboard, so live text and controls should be drawn on a separate layer.
"""

from functools import lru_cache
from math import exp
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps


_CAST = "banner_character_assets_user"
_SCENES = "banner_background_assets"
_BLOCKS = "banner_element_assets"
_BLUE = "#102a44"
DAY_SKY = "#e1edff"
_FILTER = Image.Resampling.LANCZOS


@lru_cache(maxsize=18)
def corner_plates(size, style):
    """Four beveled corner guards. Keep the light on the upper left of each screw."""
    rim, face, shade, steel = {
        "rest": ("#928bb6", "#534d74", "#312c4e", "#c1bbda"),
        "edit": ("#c6b5ec", "#8071af", "#504477", "#f0eaff"),
        "selected": ("#baffef", "#4ad8b7", "#227c76", "#e2fff8"),
        "day_rest": ("#f9f7ff", "#cdc4e5", "#9d90bf", "#fbfaff"),
        "day_edit": ("#faf6ff", "#c1b1ea", "#7760a4", "#faf9ff"),
        "day_selected": ("#cffff4", "#51cdb7", "#11695e", "#f0fffb"),
    }[style]
    # Draw at four times nominal size before reducing to the display scale.
    plate = Image.new("RGBA", (80, 80))
    d = ImageDraw.Draw(plate)
    d.polygon(((0, 79), (0, 19), (4, 9), (10, 3), (19, 0), (79, 0),
               (79, 11), (69, 11), (11, 69), (11, 79)), fill=shade)
    d.polygon(((0, 79), (0, 18), (4, 9), (10, 3), (18, 0), (79, 0),
               (79, 7), (67, 7), (7, 67), (7, 79)), fill=face)
    d.line(((1, 79), (1, 18), (6, 10), (12, 5), (19, 1), (79, 1)), fill=rim, width=3)
    d.line(((8, 66), (66, 8)), fill=rim, width=2)
    screw = Image.new("RGBA", (50, 50))
    d = ImageDraw.Draw(screw)
    d.ellipse((0, 0, 49, 49), fill="#211e38")
    d.ellipse((4, 4, 45, 45), fill=shade)
    d.ellipse((4, 4, 44, 41), fill=steel)
    d.arc((6, 6, 42, 40), 185, 285, fill="#ffffff", width=4)
    d.line((14, 37, 37, 14), fill="#ffffff", width=7)
    d.line((13, 35, 36, 12), fill="#272338", width=7)
    plates = []
    for x, y in ((5, 5), (25, 5), (25, 25), (5, 25)):
        cap = plate.copy()
        cap.alpha_composite(screw, (x, y))
        plates.append(cap.resize((size, size), _FILTER))
        plate = plate.transpose(Image.Transpose.ROTATE_270)
    return tuple(plates)


def frame_edges(size, style, width, height):
    """Extend the plate's bevel across each straight run at the same pixel scale."""
    cap = corner_plates(size, style)[0]
    profile = cap.crop((size-1, 0, size, (size+4)//5))
    top = profile.resize((width-2*size, profile.height), Image.Resampling.NEAREST)
    left = profile.transpose(Image.Transpose.TRANSPOSE).resize(
        (profile.height, height-2*size), Image.Resampling.NEAREST)
    return top, ImageOps.mirror(left), ImageOps.flip(top), left


def game_thumbnail(source, width, height, *, light=False):
    """A matching gallery screenshot, or a neutral cartridge if none is cached."""
    if source is not None:
        image = ImageOps.fit(source, (width, height), method=_FILTER).convert("RGBA")
    else:
        image = Image.new("RGBA", (128, 96), "#ebe5fa" if light else "#32304b")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((24, 20, 104, 74), radius=6, fill="#b7afd9",
                               outline="#8678b0" if light else None, width=3)
        draw.rectangle((37, 20, 91, 55), fill="#62598a")
        draw.polygon(((58, 63), (70, 63), (64, 69)), fill="#62598a")
        for left in (26, 94):
            for y in (31, 38, 45):
                draw.rectangle((left, y, left+8, y+2), fill="#837aa6")
        image = image.resize((width, height), _FILTER)
    _corners(image, height*.15)
    return image


@lru_cache(maxsize=8)
def _mode_master(base, filename):
    with Image.open(Path(base) / "game_mode_assets" / filename) as source:
        icon = source.convert("RGBA")
        icon = icon.crop(icon.getchannel("A").getbbox())
        icon.thumbnail((192, 192), _FILTER)
        return icon


@lru_cache(maxsize=32)
def mode_icon(base, filename, size):
    """Cache small, transparent thumbnails independently of the live canvas."""
    return ImageOps.pad(_mode_master(base, filename), (size, size), method=_FILTER,
                        color=(0, 0, 0, 0))


@lru_cache(maxsize=8)
def _asset(base, folder, name):
    with Image.open(Path(base) / folder / (name + ".png")) as source:
        if folder in (_CAST, _BLOCKS):
            # A few character originals are over 2000 px tall. Keep a small
            # master for smooth interactive resizing instead of decoding again.
            source.thumbnail((768, 768), _FILTER)
        # Keep opaque backgrounds RGB. Resizing a large RGBA source would
        # otherwise premultiply its full alpha channel for every small crop.
        return source.copy() if source.mode == "RGB" else source.convert("RGBA")


def _scaled(image, height):
    h = max(1, round(height))
    return image.resize((max(1, round(h * image.width / image.height)), h), _FILTER)


def _place(canvas, sprite, cx, bottom, shadow=True):
    x = round(cx - sprite.width / 2)
    y = round(bottom - sprite.height)
    if shadow:
        pad = max(2, round(sprite.height * .05))
        mask = ImageOps.expand(sprite.getchannel("A"), pad)
        mask = mask.filter(ImageFilter.GaussianBlur(pad * .52))
        canvas.paste((9, 12, 45, 255), (x - pad, y), mask.point(lambda a: a * .27))
    canvas.alpha_composite(sprite, (x, y))


def _corners(canvas, radius):
    """Antialias just the four corners of an opaque panel."""
    r = min(round(radius), min(canvas.size) // 2)
    if r < 1:
        return
    corner = Image.new("L", (4 * r, 4 * r))
    ImageDraw.Draw(corner).ellipse((0, 0, 8 * r - 1, 8 * r - 1), fill=255)
    corner = corner.resize((r, r), _FILTER)
    alpha = Image.new("L", canvas.size, 255)
    for xy in ((0, 0), (0, canvas.height - r), (canvas.width - r, canvas.height - r),
               (canvas.width - r, 0)):
        alpha.paste(corner, xy)
        corner = corner.transpose(Image.Transpose.ROTATE_90)
    canvas.putalpha(alpha)


# Tile positions in the 1983 x 793 Mushroom Kingdom stage.
_RIGHT_QUESTIONS_X = 1645


@lru_cache(maxsize=1)
def _banner_stage(base):
    """Lay out both ledges with the same question and brick sprites."""
    path = Path(base) / _SCENES / "mushroom_kingdom_character_stage_supplied_question_blocks.png"
    with Image.open(path) as source:
        stage = source.convert("RGB")
    # Take the complete left tiles, including the bevels and bottom shadows.
    # Clip the corners so the left hill doesn't follow them to the right.
    question = stage.crop((360, 493, 425, 554))
    brick = stage.crop((425, 495, 471, 554))
    x = _RIGHT_QUESTIONS_X - brick.width
    for tile in (brick, question, question, brick):
        mask = Image.new("L", tile.size)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, tile.width - 1, tile.height - 1), radius=5, fill=255)
        stage.paste(tile, (x, 554 - tile.height), mask)
        x += tile.width
    return stage


@lru_cache(maxsize=2)
def banner(base, width, height, *, narrow=False, light=False):
    """Game header with the left 40% reserved for the live title and actions."""
    width, height = max(1, round(width)), max(1, round(height))
    sky = DAY_SKY if light else _BLUE
    result = Image.new("RGBA", (width, height), sky)
    scene = _banner_stage(base)
    start = round(width * .4)
    span = width - start
    # Anchor the castle at the right and keep the grass under the characters
    # when the available width changes. Limit vertical cropping on ultrawides.
    crop_h = min(.97 * scene.height, max(.65 * scene.height, scene.width * height / span))
    crop_w = min(scene.width, crop_h * span / height)
    lower = .97 * scene.height
    land = scene.resize((span, height), _FILTER,
                        box=(scene.width - crop_w, lower - crop_h, scene.width, lower))
    fade = Image.new("L", (span, 1))
    fade.putdata([round(255 * min(1, x / (.34 * span))) for x in range(span)])
    result.paste(land, (start, 0), fade.resize((span, height)))

    unit = min(height, width * .23)
    ground = height * (1 - .15 * scene.height / crop_h)
    luigi = _scaled(_asset(base, _CAST, "luigi"), .54 * unit)
    mario = _scaled(_asset(base, _CAST, "mario"), .65 * unit)
    mario = mario.rotate(6, resample=Image.Resampling.BICUBIC, expand=True)
    green = _scaled(_asset(base, _CAST, "yoshi"), .60 * unit)
    # The question blocks are part of the right ledge in the stage. Keep
    # both marks visible as the right-anchored crop changes with window size.
    question_left = width - (scene.width - _RIGHT_QUESTIONS_X) * span / crop_w
    yoshi_x = max(.83 * width, min(.89 * width, question_left - green.width / 2))
    _place(result, luigi, .554 * width, ground + .02 * unit)
    _place(result, mario, .69 * width, ground - .05 * unit)
    _place(result, green, yoshi_x, ground + .04 * unit)
    if narrow:
        # The title extends farther over the landscape in a single narrow column.
        shade = Image.new("L", (width, 1))
        shade.putdata([round(200 * min(1, max(0, (.91 - x/width) / .22))) for x in range(width)])
        result.paste(sky, (0, 0, width, height), shade.resize((width, height)))
    _corners(result, height * .08)
    return result


@lru_cache(maxsize=1)
def _vinyl_highlights():
    """The angle of the reflected light stays the same at every widget size."""
    shine = Image.new("L", (256, 256))
    brush = ImageDraw.Draw(shine)
    for axis in (46, 226):
        for angle in range(-38, 39):
            strength = (.53*exp(-(angle/18)**2) + .44*exp(-(angle/5)**2)
                        + .25*exp(-((angle+17)/3)**2))
            brush.pieslice((-64, -64, 319, 319), axis+angle, axis+angle+1, fill=round(255*strength))
    return shine


@lru_cache(maxsize=8)
def _disc_parts(size):
    """Keep the highlights fixed under the light while the printed label turns."""
    scale = 3
    n = size * scale

    def ring(inset):
        return (inset, inset, n-1-inset, n-1-inset)

    # Give small cards a little more label area so the cover stays legible.
    edge = max(3, round(size * min(.21, .15 + .001*max(0, size-60))))
    label_edge = edge*scale
    pitch = max(7, round(n*.012))
    dark = Image.new("RGBA", (n, n))
    lit = Image.new("RGBA", (n, n))
    for surface, base, groove, bevel in (
            (dark, "#090910", "#35343f", "#75758e"),
            (lit, "#575765", "#dadce9", "#eeedfc")):
        d = ImageDraw.Draw(surface)
        d.ellipse(ring(0), fill=base, outline=bevel, width=2)
        d.ellipse(ring(scale*2), outline=groove, width=scale)
        # Leave a smooth lead-out band and a thin lip around the printed label.
        for i in range(scale*4, label_edge-pitch*2, pitch):
            d.ellipse(ring(i), outline=groove, width=max(2, pitch//3))
        if label_edge > pitch*3:
            d.ellipse(ring(label_edge-pitch), outline=groove, width=2)
        d.ellipse(ring(label_edge-2), outline=bevel, width=2)

    shine = _vinyl_highlights().resize((n, n), Image.Resampling.BILINEAR)
    vinyl = Image.composite(lit, dark, shine)
    diameter = size - 2*edge
    mask = Image.new("L", (diameter*scale,)*2)
    ImageDraw.Draw(mask).ellipse((0, 0, mask.width-1, mask.height-1), fill=255)
    mask = mask.resize((diameter, diameter), _FILTER)

    # The spindle hides only a few pixels at the centre of the artwork.
    radius = max(2, round(.026*size))
    pin = Image.new("RGBA", (2*scale*radius,)*2)
    pen = ImageDraw.Draw(pin)
    r = radius*scale
    pen.ellipse((0, 0, 2*r-1, 2*r-1), fill="#101019")
    pen.ellipse((r//3, r//3, 5*r//3, 5*r//3), fill="#9293a5")
    pen.ellipse((r//2, r//2, r, r), fill="#ffffff")
    return vinyl.resize((size, size), _FILTER), mask, pin.resize((2*radius,)*2, _FILTER)


class PictureDisc:
    """One reusable image of the label at display resolution for each widget."""

    def __init__(self, base, size, cover=None):
        self.size = max(12, round(size))
        self.vinyl, self.mask, self.pin = _disc_parts(self.size)
        if cover is None:
            cover = _asset(base, "app_assets", "music_sleeve")
        self.label = ImageOps.fit(cover.convert("RGB"), self.mask.size, method=_FILTER)
        self.edge = (self.size - self.label.width)//2
        end = self.size-self.edge
        self.center = self.vinyl.crop((self.edge, self.edge, end, end))

    def frame(self, angle, *, label_only=False):
        # Always rotate the pristine label, never the previous frame. Clip
        # afterward so the circular edge stays perfectly still and antialiased.
        resampling = Image.Resampling.BILINEAR if self.label.width >= 160 else Image.Resampling.BICUBIC
        label = self.label.rotate(-angle, resample=resampling)
        result = (self.center if label_only else self.vinyl).copy()
        edge = 0 if label_only else self.edge
        result.paste(label, (edge, edge), self.mask)
        inset = (result.width-self.pin.width)//2
        result.alpha_composite(self.pin, (inset, inset))
        return result


@lru_cache(maxsize=32)
def stat_icon(kind, size):
    """Draw the four run symbols at high resolution so they stay crisp at any UI scale."""
    image = Image.new("RGBA", (160, 160))
    d = ImageDraw.Draw(image)
    ink = "#17142e"
    if kind in ("clock", "stopwatch"):
        watch = kind == "stopwatch"
        rim, edge, glow = (("#67b6ff", "#4366d2", "#c1eeff") if watch else
                           ("#47e4c0", "#118683", "#b6ffef"))
        if watch:
            d.rounded_rectangle((70, 11, 90, 39), 4, fill=edge)
            d.rounded_rectangle((57, 3, 103, 21), 7, fill=rim)
            d.line((65, 7, 95, 7), fill=glow, width=4)
            d.line((118, 51, 134, 30), fill=rim, width=16)
            d.line((124, 22, 144, 37), fill=glow, width=10)
        cy, r = (88, 64) if watch else (77, 72)
        d.ellipse((80-r, cy-r+5, 80+r, cy+r+5), fill=edge)
        d.ellipse((80-r, cy-r, 80+r, cy+r), fill=rim)
        d.arc((84-r, cy-r+4, 76+r, cy+r-4), 188, 312, fill=glow, width=5)
        r -= 15
        d.ellipse((80-r, cy-r, 80+r, cy+r), fill=ink)
        if watch:
            d.pieslice((37, cy-43, 123, cy+43), -90, -39, fill=edge)
            d.line((80, cy, 107, cy-23), fill="#ffffff", width=11)
        else:
            d.line((80, cy-37, 80, cy, 107, cy+17), fill="#f2fffb", width=11, joint="curve")
        d.ellipse((71, cy-9, 89, cy+9), fill=glow)
    elif kind == "skull":
        for dy, fill in ((7, "#bc496a"), (0, "#ff918e")):
            d.rounded_rectangle((42, 83+dy, 118, 142+dy), 14, fill=fill)
            d.rounded_rectangle((12, 10+dy, 148, 116+dy), 50, fill=fill)
        d.arc((22, 18, 116, 102), 200, 283, fill="#ffd5bf", width=7)
        for x in (52, 108):
            d.ellipse((x-19, 55, x+19, 95), fill=ink)
        d.polygon(((80, 90), (69, 109), (91, 109)), fill=ink)
        for x in (67, 93):
            d.rounded_rectangle((x-4, 124, x+4, 150), 4, fill=ink)
    elif kind == "heart":
        for dy, fill in ((7, "#e17a35"), (0, "#ffca5c")):
            d.ellipse((6, 15+dy, 88, 97+dy), fill=fill)
            d.ellipse((72, 15+dy, 154, 97+dy), fill=fill)
            d.polygon(((16, 83+dy), (80, 144+dy), (144, 83+dy), (80, 52+dy)), fill=fill)
        d.arc((17, 26, 77, 84), 180, 269, fill="#fff0ae", width=9)
        d.polygon(((76, 28), (89, 28), (75, 64), (99, 61), (64, 121),
                   (78, 80), (56, 84)), fill=ink)
    else:
        raise ValueError(kind)
    return image.resize((size, size), _FILTER)

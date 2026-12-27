"""Render the Star Road desktop mark and the shared app / setup masthead."""
from __future__ import annotations

from math import sin, cos, pi
from pathlib import Path

from PIL import Image, ImageDraw, ImageColor

from smw_star_shell import masthead


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "app_assets"
SETUP = ROOT / "installer"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def mark(active=False):
    # Use a 256-unit drawing grid, then antialias all the curves and bevels.
    s = 4
    size = (256*s,)*2
    im = Image.new("RGBA", size)
    d = ImageDraw.Draw(im)
    def box(*bounds):
        return tuple(round(x*s) for x in bounds)

    def gradient(mask, *colors):
        strip = Image.new("RGB", (1, len(colors)))
        strip.putdata([ImageColor.getrgb(c) for c in colors])
        im.paste(strip.resize(size, Image.Resampling.BILINEAR), (0, 0), mask)

    for margin, tone in ((3, "#221942"), (6, "#B4A2FF"), (10, "#352362")):
        d.rounded_rectangle(box(margin, margin, 256-margin, 256-margin), (62-margin)*s, tone)
    face = Image.new("L", size)
    ImageDraw.Draw(face).rounded_rectangle(box(12, 12, 244, 243), 49*s, 255)
    gradient(face, "#6C4AC1", "#392B70", "#191731", "#18152F")
    for x, y, r, tint in ((49, 54, 13, "#71EDD0"), (196, 45, 9, "#F1DAFF"),
                           (34, 177, 7, "#B995FF"), (225, 155, 6, "#71EDD0")):
        d.polygon([box(x+dx*r, y+dy*r) for dx, dy in
                   ((0,-1), (.25,-.22), (.89,0), (.25,.22), (0,1),
                    (-.25,.22), (-.89,0), (-.25,-.22))], tint)
    for x, y in ((81, 36), (213, 70), (57, 154), (135, 218), (196, 147)):
        d.ellipse(box(x-2, y-2, x+2, y+2), "#D3BDFF")

    def star(radius, offset):
        shape = Image.new("L", size)
        brush = ImageDraw.Draw(shape)
        pts = []
        for j in range(10):
            angle = j*pi/5
            distance = 102 if j%2 == 0 else 58
            pts.append(box(128 + sin(angle)*distance, 132+offset - cos(angle)*distance*.95))
        brush.polygon(pts, 255)
        brush.line(pts + pts[:1], 255, width=2*s*radius, joint="curve")
        for x, y in pts[::2]:
            r = s*radius
            brush.ellipse((x-r,y-r,x+r,y+r), 255)
        return shape

    im.paste("#110D33", (0, 0, *size), star(12, 5))
    gradient(star(8, 2), "#FFFCC1", "#FFF1A0", "#FC972D", "#E36527")
    gradient(star(5, 0), "#FFF999", "#FFE14C", "#FFBE28", "#FF931E")
    d.line([box(48, 104), box(97, 99), box(109, 75)], width=4*s,
           fill="#FFFBB9", joint="curve")
    for x in (107, 149):
        d.rounded_rectangle(box(x-9, 100, x+9, 154), radius=9*s, fill="#24163A")
        d.ellipse(box(x-5, 105, x+2, 118), "#FFFFFF")
    if active:
        for r, tone in ((38, "#16112B"), (30, "#71EDD0")):
            d.ellipse(box(210-r, 208-r, 210+r, 208+r), tone)
        d.line([box(196,208), box(206,218), box(224,198)], "#13393E", width=7*s, joint="curve")
    return im.resize((256, 256), Image.Resampling.LANCZOS)


def main():
    preview = Image.new("RGB", (630, 178), "#18162B")
    for row, suffix in enumerate(("", "_tracking")):
        icon = mark(bool(row))
        stem = ASSETS / ("smw_stream_tracker_icon" + suffix)
        icon.save(stem.with_suffix(".png"))
        icon.save(stem.with_suffix(".ico"), sizes=[(v, v) for v in SIZES])
        for x, y, length in ((25, 89, 128), (199, 89, 64), (310, 89, 32), (376, 89, 16)):
            if row and length > 64:
                continue
            if not row and length == 128:
                pos = (x, y-length//2)
            else:
                pos = (x, 48+row*82-length//2)
            art = icon.resize((length, length), Image.Resampling.LANCZOS)
            preview.paste(art, pos, art)
        art = icon.resize((96,96),Image.Resampling.LANCZOS)
        if row:
            preview.paste(art,(470,41),art)
    preview.save(ASSETS / "smw_stream_tracker_icon_preview.png")
    (SETUP / "star_road.ico").write_bytes((ASSETS / "smw_stream_tracker_icon.ico").read_bytes())

    for suffix, bg in (("", "#100F20"), ("_light", "#F2F0FB")):
        sky = Image.new("RGB", (1500, 300), bg)
        layer = masthead(ROOT, *sky.size, light=bool(suffix))
        sky.paste(layer, (0, 0), layer)
        for folder in (SETUP, ASSETS):
            sky.save(folder / f"star_road_banner{suffix}.png")


if __name__ == "__main__":
    main()

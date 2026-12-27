"""Dashboard widget catalog, saved sizes, and responsive layout."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from math import ceil
from typing import NamedTuple

from smw_dashboard_widgets import WIDGET_TITLES


PANEL_TITLES = {
    "banner": "Dashboard banner",
    "game": "Current game",
    "sram": "MiSTer SRAM autosave",
    "timeline": "Session timeline",
    "run": "Current run",
    "queue": "Up next",
    "recent": "Recently Played",
    "controls": "Run controls",
    **WIDGET_TITLES,
}

DEFAULT_WIDTHS = {
    "banner": 100, "game": 100, "sram": 100, "timeline": 100, "run": 100,
    "queue": 50, "recent": 50, "controls": 50, "song": 50, "modes": 50,
}
OPTIONAL_WIDGETS = {"controls", *WIDGET_TITLES}
RUN_STATS = ("game_deaths", "level_deaths", "current_exit", "game_time", "level_time")
RUN_PARTS = (*RUN_STATS, "progress", "controls")
MAX_HEIGHT = 1200
MAX_TOP = 50000
COLUMNS = 12
ROW_HEIGHT = 64


def default_panel(key):
    return {"id": key, "visible": key not in OPTIONAL_WIDGETS,
            "width": DEFAULT_WIDTHS.get(key, 25), "height": 0}


def normalize_panels(saved=None, show_banner=True):
    """Store width as percent and height in scaled UI units (0 fits the content)."""
    panels = []
    remaining = dict.fromkeys(PANEL_TITLES)
    for row in saved if isinstance(saved, list) else ():
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in remaining:
            continue
        remaining.pop(key)
        item = default_panel(key)
        if type(row.get("visible")) is bool:
            item["visible"] = row["visible"]
        width = row.get("width")
        if width in ("full", "half"):
            width = 100 if width == "full" else 50
        # Keep fractional widths for thirds and older saved dashboards.
        if type(width) in (int, float) and 1 <= width <= 100:
            item["width"] = width
        height = row.get("height")
        if type(height) in (int, float) and 0 < height <= MAX_HEIGHT:
            item["height"] = height
        # Old layouts have no coordinates and keep flowing until the first
        # manual move. Reject partial, non-finite and out-of-bounds positions.
        x, y = row.get("x"), row.get("y")
        cell = row.get("cell")
        if (isinstance(cell, list) and len(cell) == 2 and all(type(n) is int for n in cell)
                and 0 <= cell[0] < COLUMNS and 0 <= cell[1] <= MAX_TOP // ROW_HEIGHT):
            item["cell"] = cell.copy()
            space = row.get("space_above")
            if type(space) is int and 0 < space <= cell[1]:
                item["space_above"] = space
        elif (type(x) in (int, float) and 0 <= x <= 1
                and type(y) in (int, float) and 0 <= y <= MAX_TOP):
            item.update(x=x, y=y)
        panels.append(item)
    # These were fixed above the old four-card grid. Migrate without disturbing
    # the user's ordering, hidden cards, or previously hidden banner.
    for key in ("sram", "game", "banner"):
        if key in remaining:
            remaining.pop(key)
            item = default_panel(key)
            if key == "banner":
                item["visible"] = show_banner is not False
            panels.insert(0, item)
    panels.extend(default_panel(key) for key in remaining)
    if set(RUN_PARTS).issubset({p["id"] for p in panels if p["visible"]}):
        next(p for p in panels if p["id"] == "run")["visible"] = False
    return panels


def minimum_span(key, width, px, *, steps=100):
    # Round directly to whole grid columns. Rounding up to a whole percent
    # first used to force a second column even when one was wide enough.
    minimum = {"timeline": 350, "game": 220, "sram": 165, "banner": 160,
               "run": 208, "queue": 185, "recent": 185, "song": 135,
               "identify": 135, "controls": 174, "modes": 176}.get(
                   key, 102 if key in RUN_STATS or key == "progress" else 122)
    return min(steps, ceil(px(minimum + 12) * steps / max(1, width)))


def panel_positions(panels, width, px=int, unavailable=(), *, grid=False):
    """Pack in reading order. Fit narrow screens without changing the saved widths."""
    positions = {}
    row = column = 0
    for item in panels:
        key = item["id"]
        if not item["visible"] or key in unavailable:
            continue
        if grid:
            minimum = minimum_span(key, width, px, steps=COLUMNS)
            span = max(minimum, round(item["width"] * COLUMNS / 100)) * 100 / COLUMNS
        else:
            span = max(item["width"], minimum_span(key, width, px))
        if column + span > 100.000001:
            row, column = row + 1, 0
        positions[key] = (row, column, span)
        column += span
    return positions


class Cell(NamedTuple):
    col: int
    row: int
    cols: int
    rows: int

    def overlaps(self, b):
        return (self.col < b.col + b.cols and b.col < self.col + self.cols
                and self.row < b.row + b.rows and b.row < self.row + self.rows)


class DashboardGrid:
    """Integral dashboard slots. Pixel rounding is shared by both sides of a gutter."""

    columns = COLUMNS

    def __init__(self, width, gap, scale):
        self.width, self.gap, self.scale = width, gap, scale
        self.pitch = (width + gap) / self.columns
        self.step = max(1, round(ROW_HEIGHT * scale))

    def box(self, cell):
        x = round(self.pitch * cell.col)
        right = round(self.pitch * (cell.col + cell.cols)) - self.gap
        return x, cell.row * self.step, max(1, right - x), max(1, cell.rows * self.step - self.gap)

    def rows_for(self, pixels):
        return max(1, ceil((pixels + self.gap) / self.step))

    def arrange(self, panels, positions, natural, banner_height, *, editing=False):
        """Resolve the current viewport without rewriting a saved wide layout."""
        wanted = {}
        line = top = bottom = 0
        for item in panels:
            key = item["id"]
            if key not in positions:
                continue
            number, col, span = positions[key]
            if number != line:
                line, top = number, bottom
            cols = max(1, round(span * self.columns / 100))
            rows = round((item["height"] + 9) / ROW_HEIGHT)
            if key == "banner":
                rows = min(6, max(2, rows or round((banner_height + self.gap) / self.step)))
            else:
                rows = max(rows, self.rows_for(natural[key]))
            bottom = max(bottom, top + rows)
            if "cell" in item:
                x, y = item["cell"]
            elif "x" in item:
                x = round(item["x"] * self.width / self.pitch)
                y = round(item["y"] / ROW_HEIGHT)
            else:
                x, y = round(col * self.columns / 100), top
            wanted[key] = Cell(min(x, self.columns - cols), y, cols, rows)
        # Reserve the user's slots before fitting new and temporarily enlarged cards.
        anchored = {p["id"] for p in panels if "cell" in p or "x" in p}
        slots = self.resolve(dict(sorted(wanted.items(), key=lambda pair: pair[0] not in anchored)))
        if editing or not any("cell" in p for p in panels):
            return slots
        return self._fit_display_rows(slots, panels)

    @staticmethod
    def empty_rows(slots):
        """Count complete unused rows above each group, including spanning cards."""
        gaps = {}
        bottom = 0
        for slot in sorted(slots.values(), key=lambda s: s.row):
            gaps.setdefault(slot.row, max(0, slot.row - bottom))
            bottom = max(bottom, slot.row + slot.rows)
        return gaps

    def _fit_display_rows(self, slots, panels):
        # Edit headers can cost a whole grid row. When they disappear, move
        # everything below a vacant band together so columns stay aligned.
        # Keep deliberate spacing and never rewrite the stored editor cells.
        gaps = self.empty_rows(slots)
        if not any(gaps.values()):
            return slots
        reserved = {}
        for item in panels:
            slot = slots.get(item["id"])
            if slot and item.get("cell") == [slot.col, slot.row]:
                reserved[slot.row] = max(reserved.get(slot.row, 0), item.get("space_above", 0))
        offsets = {}
        removed = 0
        for row, gap in gaps.items():
            removed += max(0, gap - reserved.get(row, 0))
            offsets[row] = removed
        return {key: slot._replace(row=slot.row - offsets[slot.row]) for key, slot in slots.items()}

    def resolve(self, cells, key=None, target=None):
        fixed = {key: target} if key is not None else {}
        displaced = {}
        for other, cell in cells.items():
            if other == key:
                continue
            if any(cell.overlaps(taken) for taken in fixed.values()):
                displaced[other] = cell
            else:
                fixed[other] = cell
        for other, cell in displaced.items():
            # Swapping matching slots is more predictable than pushing a row down.
            if key is not None and len(displaced) == 1 and cell[2:] == cells[key][2:]:
                swap = cells[key]
                if not any(swap.overlaps(taken) for taken in fixed.values()):
                    fixed[other] = swap
                    continue
            fixed[other] = self.nearest(cell, fixed.values())
        return fixed

    def nearest(self, cell, occupied):
        # A closest free row is either the requested one or against an edge.
        rows = {0, cell.row}
        for peer in occupied:
            rows.update((peer.row + peer.rows, peer.row - cell.rows))
        candidates = (Cell(x, y, cell.cols, cell.rows)
                      for y in rows if y >= 0 for x in range(self.columns - cell.cols + 1))
        def score(slot):
            delta = slot.col - cell.col
            distance = (delta * self.pitch)**2 + ((slot.row - cell.row) * self.step)**2
            return distance, abs(delta), slot.row, slot.col
        return next(option for option in sorted(candidates, key=score)
                    if not any(option.overlaps(peer) for peer in occupied))

    def move(self, cell, dx, dy, last_row):
        return Cell(max(0, min(self.columns - cell.cols, cell.col + dx)),
                    max(0, min(last_row, cell.row + dy)), cell.cols, cell.rows)

    def resize(self, cell, corner, dx, dy, min_cols, min_rows, banner=False):
        left, top, cols, rows = cell
        right, bottom = left + cols, top + rows
        maximum = 6 if banner else MAX_HEIGHT // ROW_HEIGHT
        if "w" in corner:
            left = max(0, min(right - min_cols, left + dx))
        else:
            right = min(self.columns, max(left + min_cols, right + dx))
        if "n" in corner:
            top = max(0, bottom - maximum, min(bottom - min_rows, top + dy))
        else:
            bottom = top + max(min_rows, min(maximum, rows + dy))
        return Cell(left, top, right - left, bottom - top)


def _clear(box, occupied, gap):
    left, top, w, h = box
    # Allow a pixel of rounding when two fractional widths share an edge.
    clearance = max(0, gap - 1)

    return all(left + w + clearance <= a or a + c + clearance <= left or
               top + h + clearance <= b or b + d + clearance <= top
               for a, b, c, d in occupied)


def _nearest_open(box, occupied, width, gap):
    """Find the closest clear spot at the edge of another card or the board."""
    x, y, w, h = box
    xs = {x, 0, width - w}
    ys = {y, 0}
    for a, b, c, d in occupied:
        xs.update((a - gap - w, a + c + gap))
        ys.update((b - gap - h, b + d + gap))
    # The space below the last widget is always a legal destination. Stop
    # testing each axis as soon as it cannot improve the current distance.
    best = None
    columns = sorted((a for a in xs if 0 <= a <= width-w), key=lambda a: (abs(a-x), a))
    for top in sorted((b for b in ys if b >= 0), key=lambda b: (abs(b-y), b)):
        dy = (top - y) ** 2
        if best and dy >= best[0]:
            break
        for left in columns:
            distance = dy + (left - x) ** 2
            if best and distance >= best[0]:
                break
            if _clear((left, top, w, h), occupied, gap):
                best = distance, left, top
                break
    return best[1], best[2], w, h


def widget_boxes(panels, positions, width, heights, gap, scale, active=None):
    """Resolve visible cards in pixels without modifying their saved locations.

    Horizontal positions track the dashboard width. Vertical positions use
    logical pixels so extending the scrolling area never moves earlier cards.
    """
    items = {item["id"]: item for item in panels}
    wanted = {}
    top = bottom = row = 0
    for key, (line, col, span) in positions.items():
        if line != row:
            row, top = line, bottom + gap
        h = heights[key]
        bottom = max(bottom, top + h)
        w = min(width, max(1, round((width + gap) * span / 100) - gap))
        item = items[key]
        if "x" in item:
            x, y = round(item["x"] * width), round(item["y"] * scale)
        else:
            x, y = round((width + gap) * col / 100), top
        wanted[key] = (max(0, min(x, width - w)), max(0, y), w, h)

    # Reserve the active widget first, then keep all unaffected widgets in
    # place. Only resolve displaced cards after reserving those destinations.
    fixed = {}
    if active in wanted:
        fixed[active] = wanted[active]
    for anchored in (True, False):
        displaced = []
        for key, box in wanted.items():
            if key == active or ("x" in items[key]) != anchored:
                continue
            if _clear(box, fixed.values(), gap):
                fixed[key] = box
            else:
                displaced.append(key)
        for key in displaced:
            fixed[key] = _nearest_open(wanted[key], fixed.values(), width, gap)
    return fixed


class DashboardSettings:
    """Only startup and display size use the Settings draft. Layout is edited live."""

    def __init__(self, app, parent, colors, checkbox, scale_options):
        px = app._ui_px
        tr = app._translate_ui_text
        bg = colors["surface"]
        parent.columnconfigure(0, weight=1)
        self.scale_options = scale_options
        self.start_compact = tk.BooleanVar(parent, app.config.get("start_compact", False))

        def label(host, text, size=10, bold=False):
            widget = tk.Label(host, text=tr(text), bg=bg, anchor="w", justify="left",
                              fg=colors["text_strong" if bold else "muted"],
                              font=("Segoe UI", size, "bold" if bold else "normal"))
            app._wrap_settings_text(widget)
            return widget

        label(parent, "Dashboard", 18, True).grid(row=0, column=0, sticky="ew")
        label(parent, "Move, resize, or hide widgets directly on your dashboard.").grid(
            row=1, column=0, sticky="ew", pady=(px(6), px(12)))
        self.customize = app._make_action_button(
            parent, text=tr("Customize dashboard"), command=app._edit_dashboard,
            bg=colors["green"], active_bg=colors["green_dark"], width=0,
        )
        self.customize.grid(row=2, column=0, sticky="w")
        tk.Frame(parent, height=1, bg=colors["border"]).grid(
            row=3, column=0, sticky="ew", pady=px(18))

        scale_row = tk.Frame(parent, bg=bg)
        scale_row.grid(row=4, column=0, sticky="ew")
        scale_row.columnconfigure(0, weight=1)
        label(scale_row, "UI scale", 12, True).grid(row=0, column=0, sticky="ew")
        self.scale = ttk.Combobox(
            scale_row, state="readonly", justify="center", width=16,
            values=[tr("Automatic") if n == 100 else f"{n}%" for n in scale_options],
        )
        self.scale.current(scale_options.index(app._ui_scale_percent()))
        self.scale.grid(row=0, column=1, sticky="e", ipady=px(4))
        label(parent, "Percentages adjust the automatic size for your display.").grid(
            row=5, column=0, sticky="ew", pady=(px(4), px(12)))
        compact = checkbox(
            parent, text=tr("Start in Compact Mode"), variable=self.start_compact,
            anchor="w", justify="left", font=("Segoe UI", 10, "bold"),
            fg=colors["text_strong"], activeforeground=colors["text_strong"],
            bg=bg, activebackground=bg, selectcolor=bg,
        )
        app._wrap_settings_text(compact)
        compact.grid(row=6, column=0, sticky="ew")

    def values(self):
        scale_index = self.scale.current()
        return {
            "ui_scale_percent": self.scale_options[scale_index] if scale_index >= 0 else 100,
            "start_compact": self.start_compact.get(),
        }

"""Star Road snap positions shared by the live dashboard and its editor."""

from __future__ import annotations

from math import ceil, floor

from smw_dashboard import MAX_TOP, ROW_HEIGHT, Cell, DashboardGrid
from smw_dashboard_modes import MODE_TITLES

# Keep the original five slot numbers. The optional sixth slot spans both
# columns below the header. A second game list and individual mode shortcuts
# are extra slots, so adding them never shifts the indices of existing cards.
CARDS = ("header", "music", "stats", "save", "queue", "modes")
MIN_CARD_WIDTH = 230
MIN_SHORTCUT_WIDTH = 160
# One stop per visible grid box, in both directions.
COLUMNS = 24
GRID_STEP = ROW_HEIGHT // 2
# Visual trim is inside the slot. It never changes the stored coordinates.
PANEL_INSET = 4
CORNER_SIZE = 20
MAX_ROW = MAX_TOP // GRID_STEP
SPARE_ROWS = 3 * ROW_HEIGHT // GRID_STEP
HEIGHT_LIMITS = {"header": (116, 360), "music": (190, 720), "stats": (224, 820),
                 "save": (72, 350), "queue": (116, 440), "recent": (116, 440), "modes": (138, 720),
                 "rom_testing": (180, 384),
                 **dict.fromkeys(MODE_TITLES, (60, 220))}


def is_recent_slot(key, options):
    """Keep Recently Played in its original location in layouts that selected it."""
    return key == ("queue" if options.get("star_road_recent", False) else "recent")


def mode_columns(width, scale):
    return 4 if width >= 915*scale else (2 if width >= 354*scale else 1)


def normalize_layout(value):
    """Keep device-independent measurements. Never drop an inactive MiSTer slot."""
    data = value if isinstance(value, dict) else {}
    saved = data.get("order")
    order = []
    if isinstance(saved, (list, tuple)):
        for key in saved:
            if isinstance(key, str) and key in HEIGHT_LIMITS and key not in order:
                order.append(key)
    # Older layouts have five or six fixed slots. Only include extras
    # explicitly chosen by the user, keeping any swaps with the fixed slots.
    if not all(k in order for k in CARDS[:-1]):
        order = list(CARDS[:-1])
    legacy = "modes" not in order
    if legacy:
        order.insert(len(CARDS)-1, "modes")
    hidden = data.get("hidden")
    hidden = [k for k in HEIGHT_LIMITS if k in order and k in hidden] if isinstance(hidden, (list, tuple)) else []
    if legacy and "modes" not in hidden:
        hidden.append("modes")
    heights = data.get("heights")
    sizes = {}
    if isinstance(heights, dict):
        for key, (lo, hi) in HEIGHT_LIMITS.items():
            if key in order and type(heights.get(key)) is int:
                sizes[key] = min(hi, max(lo, heights[key]))
    spans = {}
    if isinstance(data.get("spans"), dict):
        for key, span in data["spans"].items():
            if key in MODE_TITLES and key in order and type(span) is int and 1 <= span <= 4:
                spans[key] = span
    # Signed fractions of a row (in ten-thousandths) preserve pixel alignment
    # after snapping. Negative values keep the right edge anchored.
    widths = {}
    if isinstance(data.get("widths"), dict):
        widths = {k: v for k, v in data["widths"].items()
                  if k in order and type(v) is int and 0 < abs(v) < 10000}
    # Multi-launcher rows share all remaining space above their minimum widths.
    weights = {}
    if isinstance(data.get("weights"), dict):
        weights = {k: v for k, v in data["weights"].items()
                   if k in MODE_TITLES and k in order and type(v) is int and 0 <= v <= 4000}
    split = data.get("split")
    result = {"order": order, "hidden": hidden, "heights": sizes, "spans": spans,
              "widths": widths, "weights": weights,
              "split": min(100, max(0, split)) if type(split) is int else 58,
              "stack": data.get("stack") is True}
    if isinstance(data.get("cells"), dict):
        # Older layouts used 12 columns with 16-unit rows, then 24 columns
        # with 8-unit rows. Snap *boundaries* so neighbors stay together.
        factor = 1 if data.get("grid_columns") == COLUMNS else 2
        rows_per_box = 1 if data.get("grid_step") == GRID_STEP else 4 // factor
        result["grid_columns"] = COLUMNS
        result["grid_step"] = GRID_STEP
        cells = result["cells"] = {}
        for key, value in data["cells"].items():
            if (key not in order or not isinstance(value, (list, tuple)) or len(value) != 4
                    or not all(type(n) is int for n in value)):
                continue
            col, row, cols, rows = value
            if (0 <= col < col+cols <= COLUMNS//factor and 0 <= row <= MAX_TOP*rows_per_box//GRID_STEP
                    and 1 <= rows <= 128//factor):
                top = round(row/rows_per_box)
                bottom = round((row+rows)/rows_per_box)
                cells[key] = [col*factor, top, cols*factor, max(1, bottom-top)]
    return result


def board_scale(width, scale):
    return min(max(.85, scale * 1.22), max(.82, width / 520))


class StarGrid(DashboardGrid):
    """Fine grid with a common set of pixel coordinates for guides and cards."""

    columns = COLUMNS

    def __init__(self, width, scale):
        self.margin = round(22*scale)
        self.top = round(8*scale)
        super().__init__(max(1, width-2*self.margin), 0, scale)
        self.step = max(1, round(GRID_STEP*scale))

    def edge(self, col):
        # Round both half-pixel boundaries in the same direction. Rounding
        # to even can otherwise take a pixel from a minimum-width widget.
        return self.margin + (col*self.width + COLUMNS//2)//COLUMNS

    def row_edge(self, row):
        return self.top + row*self.step

    def box(self, cell):
        x = self.edge(cell.col)
        y = self.row_edge(cell.row)
        right = self.edge(cell.col+cell.cols)
        bottom = self.row_edge(cell.row+cell.rows)
        return x, y, right-x, bottom-y

    def min_cols(self, key):
        units = MIN_SHORTCUT_WIDTH if key in MODE_TITLES else MIN_CARD_WIDTH
        return min(COLUMNS, ceil(round(units*self.scale)/self.pitch))

    def limits(self, key, cols):
        lo, hi = HEIGHT_LIMITS[key]
        if key == "modes":
            width = floor(cols*self.pitch)
            lo = 44 + 47 * (len(MODE_TITLES) // mode_columns(width, self.scale))
        return self.rows_for(round(lo*self.scale)), max(1, floor(round(hi*self.scale)/self.step))

    def fit(self, key, cell):
        cols = max(self.min_cols(key), cell.cols)
        lo, hi = self.limits(key, cols)
        return Cell(min(cell.col, COLUMNS-cols), cell.row, cols, min(hi, max(lo, cell.rows)))

    def adjust(self, key, cell, corner, dx, dy):
        # Preserve the diagonally opposite corner, including on west/north drags.
        right, bottom = cell.col+cell.cols, cell.row+cell.rows
        west, north = "w" in corner, "n" in corner
        cols = max(self.min_cols(key), cell.cols + (-dx if west else dx))
        cols = min(right if west else COLUMNS-cell.col, cols)
        lo, hi = self.limits(key, cols)
        rows = max(lo, min(hi, cell.rows + (-dy if north else dy), bottom if north else hi))
        return Cell(right-cols if west else cell.col, max(0, bottom-rows) if north else cell.row,
                    cols, rows)

    @staticmethod
    def mirror(cell):
        return cell._replace(col=COLUMNS-cell.col-cell.cols)

    def slots(self, data, mister):
        visible = [k for k in data["order"] if k not in data["hidden"] and (mister or k != "save")]
        wanted = self.resolve({k: self.fit(k, Cell(*data["cells"][k]))
                               for k in visible if k in data["cells"]})
        # Reserve existing cells first. Freshly added widgets occupy an open
        # area, including holes left when another widget was made smaller.
        for key in visible:
            if key not in wanted:
                cols = 6 if key in MODE_TITLES else (COLUMNS if key in ("header", "modes") else 10)
                height = data["heights"].get(key, 104 if key in MODE_TITLES else HEIGHT_LIMITS[key][0])
                new = self.fit(key, Cell(0, 0, cols, self.rows_for(round(height*self.scale))))
                rows = {0, *(c.row+c.rows for c in wanted.values())}
                candidates = (new._replace(row=r, col=c) for r in sorted(rows)
                              for c in range(COLUMNS-new.cols+1))
                wanted[key] = next(cell for cell in candidates
                                   if all(not cell.overlaps(other) for other in wanted.values()))
        if data["stack"]:
            ordered = sorted(wanted, key=lambda k: (wanted[k].row, wanted[k].col))
            top = 0
            for key in ordered:
                cell = self.fit(key, Cell(0, top, COLUMNS, wanted[key].rows))
                wanted[key] = cell
                top += cell.rows
        return wanted


def grid_layout(width, height, scale, mister, swap=False, layout=None):
    """Snap a draft, leaving pre-grid presets untouched until the user saves."""
    data = normalize_layout(layout)
    if "cells" in data and all(k in data["cells"] or k in data["hidden"] or (k == "save" and not mister)
                               for k in data["order"]):
        return data
    s = board_scale(width, scale)
    grid = StarGrid(width, s)
    if "cells" not in data:
        # Round common boundaries together, without baking in a column swap.
        _, boxes, _ = board_layout(width, height, scale, mister, False, data)
        data["grid_columns"] = COLUMNS
        data["grid_step"] = GRID_STEP
        data["cells"] = {}
        old_gap = round(17*s)
        old_pitch = (grid.width+old_gap)/COLUMNS
        edges = {}
        for key, (x, y, w, h) in sorted(boxes.items(), key=lambda pair: pair[1][1]):
            left = round((x-grid.margin)/old_pitch)
            right = round((x-grid.margin+w+old_gap)/old_pitch)
            cols = max(grid.min_cols(key), right-left)
            if right == COLUMNS:
                left = COLUMNS-cols
            row = edges.get(y, round((y-grid.top)/grid.step))
            # Where two columns shared a bottom edge before editing, retain
            # the same baseline even when their individual heights round apart.
            edge_y = y+h+old_gap
            rows = edges.get(edge_y, round((edge_y-grid.top)/grid.step))-row
            cell = grid.fit(key, Cell(left, row, cols, rows))
            data["cells"][key] = list(cell)
            edges[edge_y] = row+cell.rows
        # Converting a very narrow side column may take one more grid space.
        # Share that boundary with the other column instead of breaking the row.
        for key, (x, y, w, h) in boxes.items():
            for peer, (u, v, _, b) in boxes.items():
                if x+w+old_gap != u or y >= v+b or v >= y+h:
                    continue
                a, c = data["cells"][key], data["cells"][peer]
                edge = min(c[0]+c[2]-grid.min_cols(peer), max(a[0]+grid.min_cols(key), c[0]))
                if a[0] < edge < c[0]+c[2]:
                    a[2], c[2], c[0] = edge-a[0], c[0]+c[2]-edge, edge
        data["cells"].update({k: list(v) for k, v in grid.slots(data, mister).items()})
    else:
        for key, cell in grid.slots(data, mister).items():
            data["cells"].setdefault(key, list(cell))
    return data


def grid_edit(width, height, scale, mister, swap, layout, key, corner, dx, dy):
    """Resolve a move or resize in visible grid units, then save canonical cells."""
    data = grid_layout(width, height, scale, mister, swap, layout)
    grid = StarGrid(width, board_scale(width, scale))
    slots = grid.slots(data, mister)
    if swap:
        slots = {k: grid.mirror(v) for k, v in slots.items()}
    cell = slots.get(key)
    if not cell:
        return None
    across, down = round(dx/grid.pitch), round(dy/grid.step)
    if corner:
        target = grid.adjust(key, cell, corner, across, down)
    else:
        last = max(ceil(height/grid.step), max(v.row+v.rows for v in slots.values())+SPARE_ROWS)
        target = grid.move(cell, across, down, min(MAX_ROW, last))
    if target == cell:
        return None
    resolved = grid.resolve(slots, key, target)
    # A manual placement exits the automatic stack, keeping its visible positions.
    canonical = {name: grid.mirror(v) if swap else v for name, v in resolved.items()}
    for name, result in resolved.items():
        if result != slots[name] or data["stack"]:
            data["cells"][name] = list(canonical[name])
    data["stack"] = False
    # A narrower monitor can have already displaced an unchanged neighbor.
    # Its old coordinates must not reclaim the drop on the next render.
    if grid.slots(data, mister) != canonical:
        for name, result in canonical.items():
            saved = data["cells"][name]
            if grid.fit(name, Cell(*saved)) != result:
                saved[:2] = result[:2]
    return data


def _extra_rows(keys, columns):
    """Pack adjacent launchers, giving any swapped-in regular card a full row."""
    i = 0
    while i < len(keys):
        end = i
        while end < len(keys) and keys[end] in MODE_TITLES:
            end += 1
        if end == i:
            yield keys[i:i+1]
            i += 1
            continue
        # Balance the last two rows instead of leaving a single stretched tile.
        while i < end:
            rows = (end-i+columns-1) // columns
            count = (end-i+rows-1) // rows
            yield keys[i:i+count]
            i += count


def board_layout(width, height, scale, mister, swap=False, layout=None):
    """Compute both the default responsive layout and the user's snap positions."""
    data = normalize_layout(layout)
    width = max(1, width)
    s = board_scale(width, scale)
    if "cells" in data:
        grid = StarGrid(width, s)
        slots = grid.slots(data, mister)
        boxes = {k: grid.box(grid.mirror(v) if swap else v) for k, v in slots.items()}
        bottom = max((c.row+c.rows for c in slots.values()), default=0)
        return s, boxes, max(height, grid.row_edge(bottom))
    gap = round(17 * s)
    x = round(22 * s)
    w = max(1, width - 2*x)
    wide = w >= round(1030*s) and not data["stack"]
    h = max(round(730*s), height) if wide else round(766*s)
    top = round(8*s)
    hero = min(round(236*s), round(.236*h))
    available = h - top - hero - 2*gap
    music = round((available-gap)*.643)
    save = max(round(112*s), round(available*.224))
    stats = available - (save + gap if mister else 0)
    sizes = {"header": hero, "music": music, "queue": available - gap - music,
             "recent": available - gap - music, "rom_testing": round(204*s),
             "stats": stats if wide else round(371*s), "save": save if wide else round(130*s),
             **dict.fromkeys(MODE_TITLES, round(104*s))}
    for key, value in data["heights"].items():
        sizes[key] = round(value*s)
    order = data["order"]
    hidden = set(data["hidden"])
    if not mister:
        hidden.add("save")
    boxes = {}

    def single(key):
        share = data["widths"].get(key, 10000)
        minimum = MIN_SHORTCUT_WIDTH if key in MODE_TITLES else MIN_CARD_WIDTH
        span = min(w, max(round(minimum*s), round(w*abs(share)/10000)))
        return (x+w-span if share < 0 else x), span

    def place(indices, start, column=None):
        y = start
        for index in indices:
            key = order[index]
            if key not in hidden:
                left, span = column or single(key)
                boxes[key] = left, y, span, sizes[key]
                y += sizes[key] + gap
        return y

    lower = round(MIN_CARD_WIDTH*s)
    a = max(lower, min(w-gap-lower, round((w-gap)*data["split"]/100)))
    b = w - gap - a
    first = [i for i in (1, 4) if order[i] not in hidden]
    second = [i for i in (2, 3) if order[i] not in hidden]
    mode_width = single("modes")[1]
    if wide and first and second:
        if order.index("modes") in first:
            mode_width = a
        elif order.index("modes") in second:
            mode_width = b
    rows = len(MODE_TITLES) // mode_columns(mode_width, s)
    min_mode_height = 44 + rows * 47
    sizes["modes"] = round(s * max(min_mode_height, data["heights"].get("modes", 64 + rows*78)))
    y = place((0,), top)
    extras = [key for key in order[len(CARDS):] if key not in hidden]
    cols = 1 if data["stack"] else max(1, min(4, int((w+gap) / (285*s+gap))))
    for row in _extra_rows(extras, cols):
        row_h = max(sizes[k] for k in row)
        if len(row) == 1:
            left, span = single(row[0])
            boxes[row[0]] = left, y, span, row_h
            y += row_h + gap
            continue
        # Keep the exact 220-unit base and proportions of older saved rows
        # until the user adjusts a corner. A zero weight now means minimum.
        if any(k in data["weights"] for k in row):
            base = round(MIN_SHORTCUT_WIDTH*s)
            weights = [data["weights"].get(k, 1000) for k in row]
            if not any(weights):
                weights = [1] * len(row)
        else:
            base = round(220*s)
            weights = [data["spans"].get(k, 2) for k in row]
        free = w - gap*(len(row)-1) - base*len(row)
        left = x
        for i, key in enumerate(row):
            right = x + i*gap + (i+1)*base + round(free*sum(weights[:i+1])/sum(weights))
            boxes[key] = left, y, right-left, row_h
            left = right+gap
        y += row_h + gap
    y = place((5,), y)
    if wide and first and second:
        # If the new row pushes the board beyond the viewport, let both
        # columns fill the same height. An explicit resize takes priority.
        available = h - y
        if "modes" not in hidden or extras:
            def minimum(key):
                if key in data["heights"]:
                    return sizes[key]
                return round(s * (min_mode_height if key == "modes" else HEIGHT_LIMITS[key][0]))

            for indices in (first, second):
                available = max(available, sum(minimum(order[i]) + gap for i in indices))
        for indices in (first, second):
            remaining = available - len(indices)*gap
            keys = [order[i] for i in indices]
            delta = remaining - sum(sizes[k] for k in keys)
            for key in sorted(keys, key=sizes.get, reverse=True):
                if key in data["heights"] or not delta:
                    continue
                lo, hi = HEIGHT_LIMITS[key]
                if key == "modes":
                    lo = min_mode_height
                target = min(round(hi*s), max(round(lo*s), sizes[key] + delta))
                delta -= target - sizes[key]
                sizes[key] = target
        ax, bx = (x+b+gap, x) if swap else (x, x+a+gap)
        y = max(place(first, y, (ax, a)), place(second, y, (bx, b)))
    else:
        y = place((2, 1, 3, 4) if swap else (1, 2, 3, 4), y)
    return s, boxes, max(y, height) if wide or not boxes else y


def exchanged(layout, source, destination):
    result = normalize_layout(layout)
    slots = result["order"]
    i, j = slots.index(source), slots.index(destination)
    slots[i], slots[j] = slots[j], slots[i]
    return result


def _resize_launchers(result, row, boxes, scale, key, corner, delta):
    """Slide the nearest divider first. Other tiles move only at a limit."""
    floor = round(MIN_SHORTCUT_WIDTH*scale)
    extra = {k: boxes[k][2]-floor for k in row}
    total = sum(extra.values())
    if total <= 0:
        return
    i = row.index(key)
    before, after = row[:i][::-1], row[i+1:]
    neighbors = before+after if "w" in corner else after+before
    change = max(-extra[key], round(round(delta/(8*scale))*8*scale))
    for other in neighbors:
        moved = min(change, extra[other])
        extra[other] -= moved
        extra[key] += moved
        change -= moved
        if not change:
            break
    for k in row:
        result["weights"][k] = round(1000*len(row)*extra[k]/total)


def resized(layout, boxes, scale, key, corner, dx, dy, *, board_width=None):
    """Keep shared edges aligned and snap widths to the dashboard grid."""
    result = normalize_layout(layout)
    x, y, w, h = boxes[key]
    slot = result["order"].index(key)
    if abs(dy) >= 4*scale:
        delta = -dy if "n" in corner else dy
        height = round((h + delta)/(8*scale))*8
        result["heights"][key] = height
        if slot >= len(CARDS) and key in MODE_TITLES:
            for other, box in boxes.items():
                if other in MODE_TITLES and box[1] == y:
                    result["heights"][other] = height
    if abs(dx) < 4*scale:
        return normalize_layout(result)
    delta = -dx if "w" in corner else dx
    if slot >= len(CARDS) and key in MODE_TITLES:
        row = sorted((k for k, box in boxes.items() if box[1] == y), key=lambda k: boxes[k][0])
        if len(row) > 1:
            _resize_launchers(result, row, boxes, scale, key, corner, delta)
            return normalize_layout(result)
    # Only siblings in the two body columns share a divider. The banner,
    # extra rows and independently sized stacked cards may have other origins.
    order = result["order"]
    first = [boxes[order[i]] for i in (1, 4) if order[i] in boxes]
    second = [boxes[order[i]] for i in (2, 3) if order[i] in boxes]
    if slot in (1, 2, 3, 4) and first and second and first[0][1] == second[0][1]:
        span = first[0][2] + second[0][2]
        share = round(100*(w+delta)/span)
        result["split"] = share if slot in (1, 4) else 100-share
    else:
        margin = round(22*scale)
        if board_width is None:
            board_width = max(b[0]+b[2] for b in boxes.values()) + margin
        span = max(1, board_width - 2*margin)
        right = result["widths"].get(key, -1 if "w" in corner else 1) < 0
        target = w + delta
        # Snap a standalone edge to the neighboring column or back to full.
        edges = [span]
        for other, (left, _, width, _) in boxes.items():
            if other != key:
                edges.append(margin+span-left if right else left+width-margin)
        closest = min(edges, key=lambda v: abs(v-target))
        if abs(closest-target) <= 10*scale:
            target = closest
        share = max(1, round(10000*target/span))
        result["widths"][key] = -share if right else share
    return normalize_layout(result)

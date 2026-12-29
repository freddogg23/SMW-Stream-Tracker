"""Edit the illustrated dashboard without switching to the classic grid."""

from __future__ import annotations

import tkinter as tk

import smw_dashboard_layouts as layouts
import smw_star_menu as star_menu
from smw_dashboard_editor import EditorToolbar
from smw_dashboard_modes import MODE_TITLES
from smw_motion import cancel_scroll
from smw_star_theme import button_ink
from smw_star_layout import (CARDS, COLUMNS, CORNER_SIZE, PANEL_INSET, StarGrid,
                             board_layout, grid_edit, is_recent_slot, normalize_layout)

_OPTIONS = {"star_road_swap": False, "star_road_sleeve": True, "star_road_recent": False}


class StarRoadEditor(EditorToolbar):
    star_road = True
    widget_caption = "Add widget"
    instructions = "Drag a widget to a grid space. Drag a corner to resize."

    def __init__(self, app, colors):
        self.app, self.root, self.colors = app, app.root, colors
        self.px, self.tr = app._ui_px, app._translate_ui_text
        self.view, self.canvas = app._star_road, app.main_canvas
        self.settings_shell = app.in_app_page_shell if app.active_in_app_page else None
        self.old_scroll = self.canvas.yview()[0]
        self.draft = {k: app.config.get(k, default) for k, default in _OPTIONS.items()}
        self.draft["star_road_layout"] = normalize_layout(app.config.get("star_road_layout"))
        self.press = self.menu = self.selection = None
        self._init_motion()
        self._preview_cell = None
        self.press_root_y = self.guide_box = None
        self.resize_job = self.start_boxes = self.preview_boxes = None
        self.reveal_on_draw = None
        self.removing = None
        self._init_history()

    @property
    def layout(self):
        return self.draft["star_road_layout"]

    def layout_name(self):
        return self.app.config.get("star_road_active_layout", "Star Road")

    def open(self):
        app, view = self.app, self.view
        if self.settings_shell:
            self.settings_shell.pack_forget()
            app.main_shell.pack(side="left", fill="both", expand=True)
        self.old_title = app.stream_top_title_var.get()
        app._dashboard_tools.grid_remove()
        self._toolbar()
        view.editor = self
        view._dragging, view._pressed = False, None
        view._set_cursor("")
        view._highlight(None)
        # Give edit gestures first refusal. Original playback, launch and
        # volume bindings remain attached and resume on exit.
        self.gestures = tk.Frame(self.bar)
        view.bindtags((str(self.gestures), *view.bindtags()))
        for event, handler in (("<Button-1>", self._press), ("<B1-Motion>", self._motion),
                               ("<ButtonRelease-1>", self._release), ("<Motion>", self._hover),
                               ("<FocusIn>", self._focus), ("<KeyPress>", self._key)):
            self.gestures.bind(event, handler)
        self.escape_binding = self.root.bind("<Escape>", self._escape, add="+")
        self._refresh()
        self.bar.focus_set()

    def _refresh(self):
        self.interrupt()
        self.app.stream_dashboard_resize_callback()
        self.app._queue_main_canvas_layout()

    def refresh_theme(self):
        self._refresh_toolbar()
        # Grid lines usually persist between paints. Invalidate their colors
        # without clearing the draft, undo history, or widget selection.
        self.view.delete("snap_grid")
        self.view.delete("alignment")
        if self.press:
            self.interrupt()
        self.view.refresh()

    def _title(self, key):
        if key in MODE_TITLES:
            return self.tr(MODE_TITLES[key])
        if key in ("queue", "recent"):
            return self.tr("Recently Played" if is_recent_slot(key, self.draft) else "Up next")
        return self.tr({"header": "Current game", "music": "Game Music", "stats": "Current run",
                        "modes": "All Game Modes", "rom_testing": "ROM Testing",
                        "save": "MiSTer SRAM autosave"}[key])

    def _gallery(self):
        self.interrupt()
        if self.menu:
            self.menu.destroy()
        button = self.add_button
        menu = self.menu = tk.Menu(button, tearoff=False)
        menu.values = []

        def option(caption, selected, command, parent=menu):
            flag = tk.BooleanVar(menu, selected)
            menu.values.append(flag)
            parent.add_checkbutton(label=caption, variable=flag, command=command)

        for key in (*CARDS[:-1], "recent", "rom_testing"):
            if key != "save" or self.app._dashboard_mister_active:
                visible = key in self.layout["order"] and key not in self.layout["hidden"]
                option(self._title(key), visible, lambda k=key: self._toggle(k))
        modes = tk.Menu(menu, tearoff=False)
        menu.add_cascade(label=self.tr("Game Modes"), menu=modes)
        for key in MODE_TITLES:
            visible = key in self.layout["order"] and key not in self.layout["hidden"]
            option(self._title(key), visible, lambda k=key: self._toggle(k), modes)
        modes.add_separator()
        option(self._title("modes"), "modes" not in self.layout["hidden"], lambda: self._toggle("modes"), modes)
        menu.add_separator()
        option(self.tr("Stack widgets"), self.layout["stack"], lambda: self._flip(self.layout, "stack"))
        for key, caption in (("star_road_swap", "Swap columns"),
                             ("star_road_sleeve", "Show album artwork")):
            option(self.tr(caption), self.draft[key], lambda k=key: self._flip(self.draft, k))
        self.app._style_stream_desk_menu_tree(menu)
        star_menu.popup(menu, button.winfo_rootx(), button.winfo_rooty()+button.winfo_height(), self.colors)

    def _toggle(self, key):
        before = self._snapshot()
        hidden = self.layout["hidden"]
        order = self.layout["order"]
        if key not in order or key in hidden:
            if key not in order:
                order.append(key)
            if key in hidden:
                hidden.remove(key)
            self.selection = self.reveal_on_draw = key
        else:
            hidden.append(key)
            if self.selection == key:
                self.selection = self.reveal_on_draw = None
        self._edited(before)

    def _flip(self, data, key):
        before = self._snapshot()
        data[key] = not data[key]
        self._edited(before)

    def _remove_button(self, box):
        x, y, w, _ = box
        p = self.view.px
        # Keep the whole target inside its own tile, even along a shared edge.
        radius = max(11, p(13))
        return x+w-p(40), y+radius+2, radius

    def _remove_hit(self, event):
        for key, box in self.view.boxes.items():
            x, y, r = self._remove_button(box)
            if (event.x-x)**2 + (event.y-y)**2 <= (r+2)**2:
                return key
        return None

    def _draw_grid(self):
        view = self.view
        if view.find_withtag("snap_grid"):
            return
        grid = StarGrid(view._size[0], view.s)
        # Draw the same boundaries used by the cards and their corner handles.
        xs = [grid.edge(i) for i in range(COLUMNS+1)]
        bottom = int(view.cget("height"))
        line = self.colors.get("border_strong")
        for x in xs:
            view.create_line(x, grid.top, x, bottom, fill=line, dash=(4, 4), tags="snap_grid")
        for row in range((bottom-grid.top)//grid.step+1):
            y = grid.row_edge(row)
            view.create_line(xs[0], y, xs[-1], y, fill=line, dash=(4, 4), tags="snap_grid")
        view.tag_lower("snap_grid")

    def _draw_alignment(self):
        """Mark the four grid boundaries around the inset panel."""
        view = self.view
        view.delete("alignment")
        box = self.guide_box or view.boxes.get(self.selection)
        if box is None or not view.find_withtag("snap_grid"):
            return
        x, y, w, h = box
        grid = StarGrid(view._size[0], view.s)
        bottom = int(view.cget("height"))
        line = self.colors.get("green")
        for left in (x, x+w):
            view.create_line(left, grid.top, left, bottom, fill=line, tags="alignment")
        for top in (y, y+h):
            view.create_line(grid.margin, top, grid.margin+grid.width, top,
                             fill=line, tags="alignment")
        view.tag_raise("alignment", "snap_grid")

    def draw_handles(self):
        view, p, c = self.view, self.view.px, self.colors
        view.delete("handles")
        self._draw_grid()
        self._draw_alignment()
        if not view.boxes:
            view.create_text(view.winfo_width()//2, p(64), text=self.tr("Choose widgets to show on your dashboard."),
                             fill=c.get("text"), font=view._font(16), tags="handles")
        for key, (x, y, w, h) in view.boxes.items():
            view.draw_frame(view.boxes[key], "selected" if key == self.selection else "edit", "handles")
            color = c.get("green" if key == self.selection else "purple")
            cx = x+w/2
            view.create_line(cx-p(22), y+p(7), cx+p(22), y+p(7), width=p(14),
                             capstyle="round", fill=c.get("action"), tags="handles")
            for i in range(-2, 3):
                xx = cx+p(6)*i
                view.create_line(xx, y+p(5), xx, y+p(9), width=p(2), fill=color, tags="handles")
            rx, ry, r = self._remove_button((x, y, w, h))
            fill = c.get("alert_hover" if self.removing == key else "alert")
            view.create_oval(rx-r, ry-r, rx+r, ry+r, fill=fill,
                             outline=c.get("surface"), width=max(1, p(1.5)), tags="handles")
            view.create_text(rx, ry-1, text="×", fill=button_ink(fill), font=view._font(22), tags="handles")
        view.tag_raise("preview")
        # Scroll only after the new layout has been measured and drawn.
        if self.reveal_on_draw in view.boxes:
            self._reveal(self.reveal_on_draw)
            self.reveal_on_draw = None

    def _hit(self, event):
        # Include both arms of the corner guard and its inset from the grid.
        r = self.view.px(CORNER_SIZE)+self.view.px(PANEL_INSET)
        result = (None, "")
        best = None
        for key, (x, y, w, h) in self.view.boxes.items():
            if x-3 <= event.x <= x+w+3 and y-3 <= event.y <= y+h+3:
                sx = "w" if event.x <= x+r else "e" if event.x >= x+w-r else ""
                sy = "n" if event.y <= y+r else "s" if event.y >= y+h-r else ""
                corner = sy+sx if sy and sx else ""
                # Favor the tile under the pointer over a neighbor's hit slop.
                # On the divider itself, prefer an actual corner, then selection.
                distance = max(0, x-event.x, event.x-x-w, y-event.y, event.y-y-h)
                rank = (distance, not corner, key != self.selection)
                if best is None or rank < best:
                    best, result = rank, (key, corner)
        return result

    def _hover(self, event):
        if self._remove_hit(event) is not None:
            self.view._set_cursor("hand2")
            return "break"
        key, corner = self._hit(event)
        cursor = {"ne": "size_ne_sw", "sw": "size_ne_sw", "nw": "size_nw_se", "se": "size_nw_se"}
        self.view._set_cursor(cursor.get(corner, "fleur" if key else ""))
        return "break"

    def _press(self, event):
        self.interrupt()
        if not self.view.boxes:
            return "break"
        self.removing = self._remove_hit(event)
        if self.removing:
            self.draw_handles()
            return "break"
        key, corner = self._hit(event)
        if key:
            self.selection = key
            self.view.focus_set()
            self.press = key, corner, event.x, event.y
            self.press_root_y = getattr(event, "y_root", None)
            cancel_scroll(self.canvas)
            self._press_scroll = self.canvas.canvasy(0)
            self.start_boxes = self.view.boxes
            self.draw_handles()
        return "break"

    def _proposal(self, event):
        view = self.view
        key, corner, x, y = self.press
        dx, dy = event.x-x, event.y-y
        if max(abs(dx), abs(dy)) < view.px(4):
            return None
        return grid_edit(*view._size[:5], self.layout, key, corner, dx, dy)

    def _motion(self, event):
        if self.press:
            self.pointer = event.x_root, event.y_root
            self._queue_motion()
        return "break"

    def _pointer_event(self, x, y):
        event = tk.Event()
        event.x = x - self.view.winfo_rootx()
        # A scroll updates canvasy immediately but the embedded view moves
        # at idle. Preview and release need the same live coordinates.
        if self.press_root_y is not None:
            event.y = self.press[3] + y - self.press_root_y + round(self.canvas.canvasy(0) - self._press_scroll)
        else:
            event.y = y - self.view.winfo_rooty()
        return event

    def _motion_frame(self):
        self.motion_job = None
        if self.press:
            # Preserve the deliberate pull at the edge before auto-scrolling.
            self._edge_scroll(max(12, self.px(24)) / .040, dwell=.175)
            self._preview(self._pointer_event(*self.pointer))

    def _preview(self, event):
        view = self.view
        # grid_edit snaps to these same deltas. Pointer jitter inside the
        # current cell must not rebuild the outline or restart the preview.
        grid = StarGrid(view._size[0], view.s)
        cell = (round((event.x-self.press[2])/grid.pitch),
                round((event.y-self.press[3])/grid.step))
        if cell == self._preview_cell:
            return
        self._preview_cell = cell
        view.delete("preview")
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
            self.resize_job = None
        proposal = self._proposal(event)
        if not proposal:
            self.guide_box = self.start_boxes[self.press[0]]
            self._draw_alignment()
            if self.preview_boxes is not None:
                self._show_resize(self.start_boxes)
            return
        key = self.press[0]
        _, boxes, _ = board_layout(*view._size[:5], proposal)
        x, y, w, h = view.panel_box(boxes[key])
        self.guide_box = boxes[key]
        self._draw_alignment()
        accent = self.colors.get("green")
        # Keep the outline responsive during motion. Pause at any width to
        # see the real content before releasing, without changing the draft.
        for other, box in boxes.items():
            if other != key and box != self.start_boxes[other]:
                u, v, a, b = view.panel_box(box)
                view.create_rectangle(u, v, u+a, v+b, outline=self.colors.get("purple"), width=view.px(2),
                                      dash=(5, 4), tags="preview")
        view.create_rectangle(x, y, x+w, y+h, outline=accent, width=view.px(3), tags="preview")
        caption = self._title(key)
        self.resize_job = self.root.after(95, self._show_resize, boxes)
        if self.press[1]:
            size = f"{w} × {h}"
            caption = f"{caption}   {size}"
            if view._font(16).measure(caption) > w-view.px(28):
                caption = size
        elif view._font(16).measure(caption) > w-view.px(28):
            caption = f"{w} × {h}"
        badge = view.create_text(x+w/2, y+h/2, text=caption, fill=button_ink(accent),
                                 font=view._font(16), tags="preview")
        left, top, right, bottom = view.bbox(badge)
        bg = view.create_rectangle(left-10, top-6, right+10, bottom+6, fill=accent, outline="", tags="preview")
        view.tag_lower(bg, badge)

    def _show_resize(self, boxes):
        self.resize_job = None
        view = self.view
        view.delete("preview")
        if self.press and boxes != view.boxes:
            view.boxes = self.preview_boxes = boxes
            view._cache.clear()
            view.refresh()

    def _scroll_direction(self):
        if not self.press or self.press_root_y is None:
            return 0
        canvas, view = self.canvas, self.view
        y = self.pointer[1]
        travel = y - self.press_root_y
        delta = y - canvas.winfo_rooty()
        edge = view.px(36)
        first, last = canvas.yview()
        if delta < edge and first > 0 and travel < -view.px(8):
            return -1
        if delta > canvas.winfo_height()-edge and last < 1 and travel > view.px(8):
            return 1
        return 0

    def _release(self, event):
        if self.removing:
            key, self.removing = self.removing, None
            if key == self._remove_hit(event):
                self._toggle(key)
            else:
                self.draw_handles()
            return "break"
        if not self.view.boxes and self.view._hit(event) == "customize":
            self._gallery()
        if self.press:
            if self.press_root_y is not None and hasattr(event, "y_root"):
                event = self._pointer_event(event.x_root, event.y_root)
            proposal = self._proposal(event)
            self.interrupt()
            if proposal:
                before = self._snapshot()
                self.draft["star_road_layout"] = proposal
                self._edited(before)
        return "break"

    def interrupt(self):
        self._cancel_motion()
        self._preview_cell = None
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
        if self.preview_boxes is not None and self.view.boxes is self.preview_boxes:
            self.view.boxes = self.start_boxes
            self.view._cache.clear()
            self.view.refresh()
        self.resize_job = self.start_boxes = self.preview_boxes = None
        self.press = self.removing = None
        self.press_root_y = self.guide_box = None
        self.view.delete("preview")
        self.view.delete("alignment")

    def _focus(self, event):
        if self.selection not in self.view.boxes:
            self.selection = next(iter(self.view.boxes), None)
        self.draw_handles()
        return "break"

    def _key(self, event):
        # Arrows select a card. Shift moves by one cell, Ctrl resizes by one cell.
        if event.keysym in ("Tab", "ISO_Left_Tab", "Escape"):
            return
        if event.keysym.lower() in ("z", "y") and event.state & 4:
            # Allow the editor's shared toplevel shortcut to handle this.
            return
        view = self.view
        if event.keysym in ("Return", "space"):
            self._gallery()
        elif self.selection in view.boxes:
            key = self.selection
            directions = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}
            if event.keysym == "Delete":
                self._toggle(key)
            elif event.keysym in directions:
                dx, dy = directions[event.keysym]
                if event.state & 5:
                    grid = StarGrid(view._size[0], view.s)
                    corner = ""
                    if event.state & 4:
                        x, _, w, _ = view.boxes[key]
                        west = x > grid.margin and x+w == grid.margin+grid.width
                        corner = "sw" if west else "se"
                        if west:
                            dx = -dx
                    proposal = grid_edit(*view._size[:5], self.layout, key, corner,
                                         dx*grid.pitch, dy*grid.step)
                    if proposal:
                        before = self._snapshot()
                        self.draft["star_road_layout"] = proposal
                        self.reveal_on_draw = key
                        self._edited(before)
                else:
                    keys = sorted(view.boxes, key=lambda k: (view.boxes[k][1], view.boxes[k][0]))
                    target = keys[(keys.index(key) + dx + dy) % len(keys)]
                    self.selection = target
                    self.draw_handles()
                    self._reveal(self.selection)
        return "break"

    def _reveal(self, key):
        _, y, _, h = self.view.boxes[key]
        top = self.canvas.canvasy(0)
        if y < top or y+h > top + self.canvas.winfo_height():
            self.canvas.yview_moveto(max(0, y-self.px(10))/max(1, self.view.winfo_height()))

    def reset(self):
        before = self._snapshot()
        self.draft = dict(_OPTIONS, star_road_layout=normalize_layout({}))
        self.selection = self.reveal_on_draw = None
        self._edited(before)
        self.canvas.yview_moveto(0)

    def save_as(self):
        name = layouts.ask_layout_name(self.app, self.colors, star=True)
        if name:
            self._save(name)

    def done(self):
        self._save(None)

    def _save(self, name):
        updates = layouts.save_star_layout(self.app.config, self.draft, name, overwrite=True)
        if self.app._set_star_road(True, **updates):
            self._close()

    def _escape(self, event):
        if event.widget.winfo_toplevel() is self.root:
            self.cancel()
            return "break"

    def cancel(self):
        self._close()
        self.canvas.yview_moveto(self.old_scroll)

    def _close(self):
        app, view = self.app, self.view
        self.interrupt()
        self._unbind_shortcuts()
        self.root.unbind("<Escape>", self.escape_binding)
        view.bindtags(tuple(t for t in view.bindtags() if t != str(self.gestures)))
        view.editor = None
        view.delete("handles")
        view.delete("snap_grid")
        view.delete("alignment")
        view._set_cursor("")
        app._hide_pointer_tooltip()
        self.bar.destroy()
        app._dashboard_tools.grid()
        app.stream_top_title_var.set(self.old_title)
        app.dashboard_editor = None
        app.stream_dashboard_resize_callback()
        app._queue_main_canvas_layout()
        if self.settings_shell and self.settings_shell.winfo_exists():
            app.main_shell.pack_forget()
            self.settings_shell.pack(side="left", fill="both", expand=True)
        else:
            self.canvas.focus_set()
        app._queue_responsive_ui_scale()

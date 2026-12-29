"""Star Road is a built-in dashboard view. It never rewrites the user's widget grid."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

import smw_star_road_art as art
from smw_dashboard_modes import MODE_TITLES
from smw_dashboard_widgets import sram_badge
from smw_star_layout import (CORNER_SIZE, PANEL_INSET, SPARE_ROWS, StarGrid, board_layout,
                             grid_layout, is_recent_slot, mode_columns, normalize_layout)
from smw_star_theme import button_ink
from smw_music_visuals import MusicVisuals


# Standalone previews can construct a board without the main application.
# In the running tracker the board receives the active shell palette.
_DEFAULT = dict(window="#100f20", surface="#1b192e", surface_alt="#28243f",
                border="#3a3654", border_strong="#5a507c", text_strong="#fbfaff",
                text="#eae5fa", muted="#c4bfdc", muted_dim="#aaa3c6", green="#71edd0",
                purple="#d3bdff", red="#ff909f", yellow="#ffd576", action="#372e56", selected="#403561")


def _panel(width, height, radius, music=False, colors=_DEFAULT, light=False):
    """Render static card surfaces once per geometry, never on timer ticks."""
    if music:
        small = Image.new("RGB", (52, 32))
        for x in range(52):
            for y in range(32):
                a = max(0, 1 - math.hypot((x-4)/37, y/30))
                b = max(0, 1 - math.hypot((x-51)/40, (y-12)/26))
                rgb = ((int(248-a*29-b*27), int(247-a*39-b*14), 255) if light else
                       (int(33+a*74+b*30), int(27+a*52+b*24), int(61+a*120+b*61)))
                small.putpixel((x, y), rgb)
        surface = small.resize((width, height)).convert("RGBA")
        d = ImageDraw.Draw(surface, "RGBA")
        for k in range(58):
            px, py = int((k*.1732+.11)%1 * width), int((k*k*.02123+.3)%1 * height*.82)
            d.ellipse((px, py, px+1, py+1), fill="#b3a0dd")
    else:
        surface = Image.new("RGBA", (width, height), colors["surface"])
    d = ImageDraw.Draw(surface)
    d.rounded_rectangle((0, 0, width-1, height-1), radius,
                        outline=colors["border_strong" if music else "border"])
    art._corners(surface, radius)
    return surface


class StarRoad(tk.Canvas):
    """A responsive, read-only view of live tracker values plus normal app actions."""

    _panel_inset = 0
    _visuals = None
    _cursor_host = None
    colors = _DEFAULT
    light = False

    def __init__(self, parent, app, base, open_details, *, artwork_dir=None,
                 colors=None, light=False):
        self.colors = dict(colors or _DEFAULT)
        self.light = light
        super().__init__(parent, height=1, width=1, bg=self.colors["window"], bd=0,
                         highlightthickness=0, takefocus=True)
        self.app, self.base, self.open_details = app, base, open_details
        # The dashboard owns this frame while mapped. A cursor change on
        # the canvas itself invalidates the entire board, even at 4K.
        if parent is getattr(app, "content_frame", None):
            self._cursor_host = parent
        self.tr = app._translate_ui_text
        self._size = self._job = self._message_job = self._pressed = None
        self._images, self._fonts, self._cache, self.actions = {}, {}, {}, {}
        self._animation_labels = {}
        self.editor = None
        self._editing = False
        self._focus = None
        self._pointer = None
        self._keyboard = False
        self._tinted = None
        self._hover_key = None
        self._hints = {}
        self._copied = None
        self._traces = []
        self._dragging = False
        self._vol_box = None
        self._seek_box = None
        self._scrub = self._seek_job = None
        self._player = None
        self._test_selection = None
        self._visuals = MusicVisuals(self, artwork_dir)
        self.bind("<Unmap>", self._unmap)
        self.bind("<Map>", lambda _: self.refresh())
        self.bind("<Destroy>", self._dispose)
        self.bind("<Button-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Enter>", self._hover)
        self.bind("<Motion>", self._hover)
        self.bind("<FocusIn>", self._focus_in)
        self.bind("<FocusOut>", self._focus_out)
        self.bind("<Leave>", self._leave)
        for key in ("Return", "space"):
            self.bind("<" + key + ">", self._activate)
        for key in ("Tab", "Right", "Down", "Shift-Tab", "Left", "Up"):
            self.bind("<" + key + ">", self._step)
        for var in (app.game_var, app.author_var, app.difficulty_var, app.hack_type_var,
                    app.stream_dashboard_mode_var, app.stream_dashboard_mode_rules_var,
                    app.live_music.line, app.game_timer_var, app.level_timer_var,
                    app.total_death_counter_var, app.death_counter_var,
                    app.stream_dashboard_current_exit_var, app.stream_dashboard_progress_var,
                    app.stream_dashboard_current_progress_label_var, app.mister_sram_dashboard_status_var,
                    *app.stream_dashboard_queue_title_vars, *app.stream_dashboard_queue_difficulty_vars,
                    *app.stream_dashboard_recent_title_vars, *app.stream_dashboard_recent_difficulty_vars):
            self._traces.append((var, var.trace_add("write", self.refresh)))

    def _unmap(self, event):
        self._visuals.hide()
        self._focus_out(event)

    def _dispose(self, event):
        if event.widget is not self:
            return
        self._visuals.close()
        for job in (self._job, self._message_job, self._seek_job):
            if job:
                self.after_cancel(job)
        for var, token in self._traces:
            var.trace_remove("write", token)
        self._traces.clear()
        # Drop Tk-owned resources on the Tk thread, including when the root
        # rebuilds this view after a change of monitor or display scale.
        self.actions.clear()
        self._images.clear()
        self._fonts.clear()

    def refresh(self, *_):
        if self._job is None and self.winfo_exists() and self.winfo_manager():
            self._job = self.after_idle(self._render)

    def apply_palette(self, colors, light):
        # STREAM_DESK changes in place. Hold a snapshot so a live switch
        # invalidates cached surfaces, text, timers and handles together.
        if self.light == light and self.colors == colors:
            return
        self.colors = dict(colors)
        self.light = light
        self.configure(bg=colors["window"])
        self._cache.clear()
        self.refresh()

    def options(self):
        return self.editor.draft if self.editor else self.app.config

    def resize(self):
        app = self.app
        width, height = app.main_canvas.winfo_width(), app.main_canvas.winfo_height()
        if width < 180 or height < 80:
            return
        options = self.options()
        args = (width, height, app.main_ui_scale, app._dashboard_mister_active,
                options.get("star_road_swap", False))
        if self.editor:
            options["star_road_layout"] = grid_layout(*args, options.get("star_road_layout"))
        # Keep the last rendered size distinct from the editable draft.
        layout = normalize_layout(options.get("star_road_layout"))
        size = (*args, layout)
        if self._size != size or self._editing != bool(self.editor):
            self._size = size
            self._editing = bool(self.editor)
            self.s, self.boxes, h = board_layout(*size)
            # Grid slots share edges. Take the gap from the panel's own padding
            # so positions, minimum sizes and column breakpoints stay unchanged.
            # Older free-flowing layouts already include their own spacing.
            self._panel_inset = self.px(PANEL_INSET) if "cells" in layout else 0
            if self.editor:
                # Three spare major rows give the last widget a drop area.
                grid = StarGrid(width, self.s)
                bottom = max((y+b for _, y, _, b in self.boxes.values()), default=0)
                h = max(h, bottom + grid.gap + round(grid.step*SPARE_ROWS))
            self.configure(height=h)
            self._pressed = self._vol_box = None
            self._seek_box = self._scrub = None
            self._dragging = False
            if self.editor:
                self.editor.interrupt()
            self._fonts.clear()
            self._cache.clear()
            if self._job:
                self.after_cancel(self._job)
            # A fresh canvas has no previous frame to keep on screen while
            # resizing. Paint it before revealing the dashboard after startup
            # or a scale change, then coalesce subsequent drag events.
            self._job = (self.after(40, self._render) if self._images
                         else self.after_idle(self._render))
        elif self.winfo_manager():
            self.refresh()

    def px(self, value):
        return round(value * self.s)

    def panel_box(self, box):
        x, y, w, h = box
        pad = self._panel_inset
        return x+pad, y+pad, w-2*pad, h-2*pad

    def _corner_pad(self):
        """Keep headings and bottom buttons inside the beveled ends."""
        return self._panel_inset+self.px(15)

    def draw_frame(self, box, style, tag):
        if self.light:
            style = "day_" + style
        # Reuse the same four caps across widgets and cache only thin strips
        # for each panel size. Dragging and timer ticks can reuse the artwork.
        x, y, w, h = self.panel_box(box)
        size = min(self.px(CORNER_SIZE), (min(w, h)-1)//2)
        if size < 1:
            return
        key = ("plates", size, style)
        if key not in self._images:
            self._images[key] = tuple(ImageTk.PhotoImage(im, master=self)
                                      for im in art.corner_plates(size, style))
        edges = ("edges", size, style, w, h)
        if edges not in self._images:
            self._images[edges] = tuple(ImageTk.PhotoImage(im, master=self)
                                        for im in art.frame_edges(size, style, w, h))
        right, bottom = x+w-size, y+h-size
        runs = ((x+size, y, "nw"), (x+w, y+size, "ne"),
                (x+size, y+h, "sw"), (x, y+size, "nw"))
        for (left, top, anchor), photo in zip(runs, self._images[edges]):
            self.create_image(left, top, image=photo, anchor=anchor, tags=(tag, "panel_edges"))
        positions = ((x, y), (right, y), (right, bottom), (x, bottom))
        for (left, top), photo in zip(positions, self._images[key]):
            self.create_image(left, top, image=photo, anchor="nw", tags=(tag, "corner_plates"))

    def _font(self, size, bold=True, face="Segoe UI"):
        key = self.px(size), bold, face
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(root=self, family=face, size=-key[0],
                                           weight="bold" if bold else "normal")
        return self._fonts[key]

    def _text(self, x, y, text, width, size=15, color=None, *, center=False, bold=True,
              minimum=12, face="Segoe UI", tag=None):
        color = color or self.colors["text_strong"]
        text = " ".join(str(text).split())
        f = self._font(size, bold, face)
        while size > minimum and f.measure(text) > width:
            size -= 1
            f = self._font(size, bold, face)
        if f.measure(text) > width:
            end = len(text)
            while end and f.measure(text[:end]+"…") > width:
                end -= 1
            text = text[:end].rstrip()+"…"
        self.create_text(x, y, text=text, fill=color, font=f, anchor="center" if center else "w",
                         tags=(tag or self.group,))

    def _image(self, x, y, im, *, animation=None):
        photo = ImageTk.PhotoImage(im, master=self)
        self._images.setdefault(self.group, []).append(photo)
        if animation and not self.editor:
            # Tk combines distant canvas changes into one large repaint.
            # Keep the animations independent of each other and of button
            # highlights. In edit mode the canvas handles the whole card.
            label = self._animation_labels.get(animation)
            if label is None:
                label = self._animation_labels[animation] = tk.Label(
                    self, bd=0, highlightthickness=0, padx=0, pady=0, takefocus=False)
                if animation == "disc":
                    for sequence, handler in (("<Enter>", self._hover), ("<Motion>", self._hover),
                                              ("<Button-1>", self._press), ("<B1-Motion>", self._drag),
                                              ("<ButtonRelease-1>", self._release)):
                        label.bind(sequence, lambda event, fn=handler: self._disc_event(event, fn))
                    label.bind("<Leave>", self._leave)
            label.configure(image=photo)
            self.create_window(x, y, window=label, anchor="nw", tags=self.group)
        else:
            self.create_image(x, y, image=photo, anchor="nw", tags=self.group)
        return photo

    def _disc_event(self, event, handler):
        # The rotating label is inside the music details hit area. Keep
        # press, drag and release in the same coordinates as the canvas.
        event.x += event.widget.winfo_x()
        event.y += event.widget.winfo_y()
        return handler(event)

    def _box(self, x, y, w, h, color, r=12, *, tag=None):
        radius = min(self.px(r), w/2, h/2)
        return self.create_polygon(
            x,y+radius, x,y, x+radius,y, x+w-radius,y, x+w,y, x+w,y+radius,
            x+w,y+h-radius, x+w,y+h, x+w-radius,y+h, x+radius,y+h, x,y+h, x,y+h-radius,
            smooth=True, splinesteps=24, fill=color, tags=tag or self.group)

    def _action(self, key, x, y, w, h, command, *, shape=None):
        self.actions[key] = (self.group, (x, y, x+w, y+h), command)
        if shape is not None:
            self.addtag_withtag("button_"+key, shape)

    def _button(self, key, x, y, w, title, command, bg=None, fg=None, *, height=36):
        h = self.px(height)
        bg = bg or self.colors["action"]
        shape = self._box(x, y, w, h, bg if command else self.colors["surface_alt"], 18)
        self._text(x+w/2, y+h/2, title, w-self.px(9), 15, fg if command else self.colors["muted"],
                   center=True, minimum=11)
        if command:
            self._action(key, x, y, w, h, command, shape=shape)

    def _hit(self, event):
        return self._at(event.x, event.y)

    def _at(self, x, y):
        for key, (_, (left, top, right, bottom), _) in self.actions.items():
            if left <= x < right and top <= y < bottom:
                # Use the actual rounded canvas path, including its cut-out corners.
                shape = self.find_withtag("button_"+key)
                if not shape or shape[0] in self.find_overlapping(x, y, x, y):
                    return key
        return None

    def _highlight(self, key):
        # Timer and progress updates leave most actions intact. A rebuilt
        # button gets a new action tuple even if it has the same key.
        action = self.actions.get(key)
        if (action is not None and action is getattr(self, "_hover_action", None)
                and self._hover_keyboard == self._keyboard):
            return
        self._hover_action = action
        self._hover_keyboard = self._keyboard
        self._hover_key = key
        self.delete("button_hint")
        self.delete("keyboard_focus")
        if getattr(self, "_tinted", None):
            item, original = self._tinted
            self.itemconfigure(item, fill=original)
            self._tinted = None
        if self.editor or key not in self.actions:
            return
        x, y, r, b = self.actions[key][1]
        shape = self.find_withtag("button_"+key)
        if shape:
            item = shape[0]
            original = self.itemcget(item, "fill")
            target = self.colors["text_strong"]
            rgb = zip(self.winfo_rgb(original), self.winfo_rgb(target))
            tint = "#" + "".join(f"{round((a*.84+c*.16)/257):02x}" for a, c in rgb)
            self._tinted = item, original
            self.itemconfigure(item, fill=tint)
        elif key not in ("volume", "seek"):
            # Links and rows have no fill. Tint their label instead.
            for item in self.find_overlapping(x, y, r, b):
                if self.type(item) == "text" and self.actions[key][0] in self.gettags(item):
                    original = self.itemcget(item, "fill")
                    self._tinted = item, original
                    accent = "purple" if original == self.colors["green"] else "green"
                    self.itemconfigure(item, fill=self.colors[accent])
                    break
        if self._keyboard:
            cx = (x+r)/2
            length = min(self.px(12), (r-x)/4)
            self.create_line(cx-length, b+1, cx+length, b+1, width=max(2, self.px(2)),
                             capstyle="round", fill=self.colors["green"], tags="keyboard_focus")
        hint = self._hints.get(key)
        if hint:
            p = self.px
            width = self._font(13).measure(hint) + p(22)
            left, _, span, _ = self.boxes["music"]
            tx = max(left+p(5), min((x+r-width)/2, left+span-width-p(5)))
            self._box(tx, b+p(4), width, p(26), self.colors["text_strong"], 9, tag="button_hint")
            self._text(tx+width/2, b+p(17), hint, width-p(12), 13, self.colors["window"],
                       center=True, tag="button_hint")

    def _hover(self, event):
        self._pointer = event.x, event.y
        self._update_hover(motion=True)

    def _set_cursor(self, cursor):
        # Inherit the cursor from the frame. Standalone previews have no
        # dedicated host and must not change their whole window's cursor.
        host = self._cursor_host or self
        if host.cget("cursor") != cursor:
            host.configure(cursor=cursor)

    def _update_hover(self, *, motion=False):
        key = self._at(*self._pointer) if self._pointer and not self.editor else None
        if motion:
            if not getattr(self, "_keyboard", False) and key == getattr(self, "_hover_key", None):
                return
            self._keyboard = False
        if not key and not self._keyboard and self._hover_key is None:
            return
        self._set_cursor("hand2" if key else "")
        self._highlight(self._focus if self._keyboard else key)

    def _leave(self, _event):
        self._pointer = None
        self._update_hover()

    def _focus_in(self, _event):
        if self._focus not in self.actions:
            self._focus = next(iter(self.actions), None)
        self._keyboard = self._pressed is None and self._pointer is None
        self._update_hover()

    def _focus_out(self, _event):
        self._keyboard = False
        self._pointer = None
        self._set_cursor("")
        self._highlight(None)

    def _press(self, event):
        self._hover(event)
        self._pressed = self._hit(event)
        if self._pressed:
            self._focus = self._pressed
            self.focus_set()
            self._dragging = self._pressed == "volume"
            self._drag(event)

    def _drag(self, event):
        if self._dragging and self._vol_box:
            x, _, w = self._vol_box
            self._volume(150*(event.x-x)/w)
        elif self._pressed == "seek" and self._seek_box:
            x, _, w = self._seek_box
            self._scrub = min(1., max(0., (event.x-x)/w))
            self.refresh()
        elif self._pressed:
            self._hover(event)

    def _release(self, event):
        if self._pressed == "seek" and self._seek_box:
            self._drag(event)
            self._seek(self._scrub)
        key, self._pressed = self._pressed, None
        self._dragging = False
        self._hover(event)
        if key and key == self._hit(event) and key not in ("volume", "seek"):
            self.actions[key][2]()

    def _activate(self, event):
        if self._focus in self.actions:
            self.actions[self._focus][2]()
        return "break"

    def _step(self, event):
        keys = list(self.actions)
        if self._focus not in keys:
            return
        self._keyboard = True
        backwards = event.keysym in ("Left", "Up") or (event.keysym == "Tab" and event.state & 1)
        direction = -1 if backwards else 1
        if self._focus == "volume" and event.keysym in ("Left", "Right"):
            self._volume(self._volume_value() + direction*5)
            return "break"
        if self._focus == "seek" and event.keysym in ("Left", "Right"):
            self._seek_by(direction * .05)
            return "break"
        index = keys.index(self._focus) + direction
        if 0 <= index < len(keys):
            self._focus = keys[index]
            self._highlight(self._focus)
            _, (_,y,_,bottom), _ = self.actions[self._focus]
            viewport = self.app.main_canvas
            top = viewport.canvasy(0)
            if y < top or bottom > top + viewport.winfo_height():
                viewport.yview_moveto(max(0, (y-self.px(30))/max(self.winfo_height(), 1)))
            return "break"

    def _copy(self):
        url = self.app.live_music.current_song_link()
        if url:
            self.clipboard_clear()
            self.clipboard_append(url)
            self._copied = url
            if self._message_job:
                self.after_cancel(self._message_job)
            self._message_job = self.after(1800, self._reset_copy)
            self.refresh()

    def _reset_copy(self):
        self._message_job = self._copied = None
        self.refresh()

    def _volume_value(self):
        try:
            return min(150, max(0, float(self.app.smwcentral_spc_native_state.get("volume", 100))))
        except (ValueError, TypeError):
            return 100

    def _seek_by(self, fraction):
        value = self._scrub
        if value is None:
            value = self.app.smwcentral_spc_native_state.get("progress") or 0
        self._seek(max(0., min(1., float(value)+fraction)))

    def _seek(self, ratio):
        self.app._send_smwcentral_spc_command("seek", ratio)
        # Keep the requested position visible for one command/state round trip.
        self._scrub = ratio
        if self._seek_job:
            self.after_cancel(self._seek_job)
        self._seek_job = self.after(450, self._follow_clock)
        self.refresh()

    def _follow_clock(self):
        self._seek_job = None
        if self._pressed != "seek":
            self._scrub = None
            self.refresh()

    def _transport(self):
        app = self.app
        if not getattr(app, "smwcentral_spc_inline", False):
            return ()
        state = app.smwcentral_spc_native_state
        queue = getattr(app, "_music_queue", None)
        position = (queue.current, len(queue.tracks)) if queue and queue.active else None
        return (app.smwcentral_spc_overlay_mode, app.smwcentral_spc_overlay_target_url,
                state.get("ready"), state.get("playing"), state.get("verification_required"),
                state.get("title"), state.get("subtitle"), state.get("duration"),
                state.get("can_skip"), state.get("looping"), position)

    def _playlist_state(self):
        queue = getattr(self.app, "_music_queue", None)
        if queue and queue.tracks:
            return (len(queue.tracks), queue.shuffle, queue.repeat_all, queue.has_next)
        return ()

    def player_updated(self):
        transport = self._transport()
        state = (self.app.smwcentral_spc_command_path is not None, self._volume_value(), self._playlist_state(),
                 transport, self.app.smwcentral_spc_native_state.get("elapsed") if transport else None,
                 getattr(self.app, "smwcentral_spc_widget_status", None) and
                 self.app.smwcentral_spc_widget_status.get())
        if self._player != state:
            self._player = state
            self.refresh()

    def test_selection_changed(self):
        """Invalidate the selected build on edits, never on timer/audio ticks."""
        self._test_selection = None
        self._cache.pop("testBuild", None)
        if "rom_testing" in getattr(self, "boxes", {}):
            self.refresh()

    def _volume(self, value):
        if self.app.smwcentral_spc_command_path is None:
            return
        value = min(150, max(0, value))
        self.app.smwcentral_spc_native_state["volume"] = value
        self.app._send_smwcentral_spc_command("volume", value)
        if not getattr(self.app, "smwcentral_spc_inline", False):
            self.app._draw_smwcentral_native_spc_player()
        self.refresh()

    def _changed(self, group, *values):
        if self._cache.get(group) == values:
            return False
        self._cache[group] = values
        self.group = group
        self.delete(group)
        self._images.pop(group, None)
        for key, action in list(self.actions.items()):
            if action[0] == group:
                del self.actions[key]
        return True

    def _render(self):
        self._job = None
        if not self._size or not self.winfo_manager():
            return
        app = self.app
        if self._changed("surfaces", self._size):
            self.delete("all")
            self._images.clear()
            self.actions.clear()
            self._visuals.surface = None
            self.configure(bg=self.colors["window"])
            for key, box in self.boxes.items():
                x, y, w, h = self.panel_box(box)
                if key == "header":
                    self._image(x, y, art.banner(self.base, w, h, narrow=w < self.px(385), light=self.light))
                else:
                    surface = _panel(w, h, self.px(18), key == "music", self.colors, self.light)
                    self._image(x, y, surface)
                    if key == "music":
                        self._visuals.surface = (x, y, surface)
                if not self.editor:
                    self.draw_frame(box, "rest", self.group)
        if not self.boxes and self._changed("empty", bool(self.editor)):
            width = min(self.px(230), self._size[0] - self.px(16))
            self._button("customize", (self._size[0]-width)//2, self.px(92), width,
                         self.tr(self.editor.widget_caption if self.editor else "Customize dashboard"),
                         self.editor._gallery if self.editor else app._edit_dashboard)
        fields = (app.game_var, app.author_var, app.hack_type_var, app.difficulty_var,
                  app.stream_dashboard_mode_var, app.stream_dashboard_mode_rules_var)
        header = tuple(v.get() for v in fields)
        editing = bool(self.editor)
        if "header" in self.boxes and self._changed("gameTitle", header, app.non_smw_mode_active, editing):
            self._header(*header)
        if "modes" in self.boxes and self._changed("modeButtons", self.boxes["modes"], editing):
            self._game_modes()
        if self.boxes.keys() & MODE_TITLES.keys() and self._changed("modeShortcuts", self._size, editing):
            self._mode_shortcuts()
        if "rom_testing" in self.boxes and self._changed("testBuild", self.boxes["rom_testing"], editing):
            if self._test_selection is None:
                self._test_selection = app._selected_test_game() or {}
            self._test_card(self._test_selection)
        song = (app.live_music.state or {}).get("song") or {}
        title, url = app.live_music.dashboard_song()
        active = app.smwcentral_spc_command_path is not None
        transport = self._transport()
        status = getattr(app, "smwcentral_spc_widget_status", None)
        failed = status is not None and status.get() == "failed"
        sleeve = self.options().get("star_road_sleeve", True)
        if "music" in self.boxes and self.winfo_ismapped():
            self._visuals.select(app, song, url, bool(transport), sleeve, editing)
        else:
            self._visuals.hide()
            if "music" not in self.boxes:
                self._visuals.clear_drawing()
        if "music" in self.boxes and self._changed(
                "musicBody", title, url, dict(song), self._copied, active, transport, failed,
                sleeve, self._visuals.cover_revision, editing, self._playlist_state()):
            self._visuals.clear_drawing()
            self._cache.pop("playbackTime", None)
            self._seek_box = self._vol_box = self._scrub = None
            if transport:
                self._inline_music(song, title, url)
            else:
                self._music(song, title, url, active, failed)
        if "music" not in self.boxes and transport and not self.editor:
            # Switching to a layout without the widget must not orphan playback.
            app._show_smwcentral_spc_overlay()
        state = app.smwcentral_spc_native_state
        if self._changed("playbackTime", self._seek_box, state.get("elapsed") if transport else None,
                         state.get("duration") if transport else None, self._scrub) and self._seek_box:
            self._playback_time(state)
        if self._changed("levelBar", self._volume_value(), self._vol_box) and self._vol_box:
            x, y, w = self._vol_box
            v = self._volume_value()
            pos = x+w*v/150
            self.create_line(x,y,x+w,y,fill=self.colors["border_strong"],width=self.px(5),tags=self.group)
            self.create_line(x,y,pos,y,fill=self.colors["purple"],width=self.px(5),tags=self.group)
            r = self.px(7)
            self.create_oval(pos-r,y-r,pos+r,y+r,fill=self.colors["text_strong"],outline="",tags=self.group)
            self._text(x-self.px(50), y, f"{v:.0f}%", self.px(46), 13, self.colors["purple"])
        if "stats" in self.boxes:
            if self._changed("run", app.non_smw_mode_active, app.stream_dashboard_mode_var.get(), editing):
                self._stats()
                for i in range(4):
                    self._cache.pop("number"+str(i), None)
            for i, var in enumerate((app.game_timer_var, app.level_timer_var,
                                     app.total_death_counter_var, app.death_counter_var)):
                value = var.get()
                if self._changed("number"+str(i), value):
                    x, middle, width, size = self.stat_rects[i]
                    self._text(x, middle, value, width, size)
            metric, count, percent = (app.stream_dashboard_current_progress_label_var.get(),
                                      app.stream_dashboard_current_exit_var.get(),
                                      app.stream_dashboard_progress_var.get())
            rooms = app.stream_dashboard_progress_structure == "rooms"
            if self._changed("progress", metric, count, percent, rooms, app.non_smw_mode_active):
                self._progress(metric, count, percent, rooms)
        previews = getattr(app, "_dashboard_previews", None)
        for slot in ("queue", "recent"):
            if slot not in self.boxes:
                continue
            recent = is_recent_slot(slot, self.options())
            rows = app.stream_dashboard_recent_title_vars if recent else app.stream_dashboard_queue_title_vars
            diffs = app.stream_dashboard_recent_difficulty_vars if recent else app.stream_dashboard_queue_difficulty_vars
            items = tuple((n.get(), diff.get()) for n, diff in zip(rows, diffs))
            group = "games" if slot == "queue" else "recentGames"
            if self._changed(group, items, recent, getattr(previews, "version", 0), editing):
                self._queue(items, recent, slot)
        if "save" in self.boxes:
            message = app.mister_sram_dashboard_status_var.get()
            color = app.mister_sram_dashboard_title.cget("fg")
            if self._changed("sram", message, color, getattr(app, "_mister_dashboard_notice", None),
                             getattr(app, "_mister_manual_save_pending", False), editing):
                self._sram(message, color)
        if self.editor:
            self.editor.draw_handles()
        else:
            self._update_hover()

    def _header(self, title, author, kind, difficulty, mode, rules):
        x,y,w,h = self.boxes["header"]
        p, tr, app = self.px, self.tr, self.app
        compact = h < p(170)
        narrow = w < p(385)
        pad = self._corner_pad() if compact or w < p(700) else p(25)
        x += pad
        space = min(w-2*pad, max(p(320), round(w*.48)-pad))
        # Keep the labels on the shaded part of the banner even when it is swapped
        # into the narrow column. The opaque action buttons can use more width.
        text_w = min(space, round(w*(.69 if narrow else .51))-pad)
        button_y = y+h-p(39) if compact else y+h*.79-p(18)
        top = y + (p(13) if self.editor and compact else 0)
        text_h = button_y-top
        mode_y = max(top+text_h*.17, y+p(24)) if self.editor else top+text_h*.17
        self._text(x, mode_y, "●   " + mode, text_w, 13 if compact else 14, self.colors["green"])
        self._paragraph(x, top+text_h*.5, title, text_w, text_h*.38,
                        min(36,round(text_h/self.s*.29)), self.colors["text_strong"], bold=True)
        self._action("details", x, top+text_h*.31, text_w, text_h*.38, app._open_current_game_in_library)
        meta = [kind] if app.non_smw_mode_active else [author, kind, difficulty]
        unknown = tr("Unknown").casefold()
        info = "   ·   ".join(v for v in meta if v and v.rsplit(":", 1)[-1].strip().casefold() != unknown)
        self._text(x, top+text_h*.83, info or tr("Choose from Game Library"), text_w,
                   14 if compact else 16, self.colors["text"], bold=False)
        controls = (("＋ " + tr("Add to My Tracker"), app.add_current_hack_to_tracker),
                    ("✓ " + tr("Finish Game Timer"), app.finish_game_timer))
        if app.non_smw_mode_active:
            controls = ((tr("+ Add Death"), app.add_non_smw_death), (tr("Start New Level"), app.start_new_non_smw_level))
        elif w < p(300):
            controls = (("＋ " + tr("My Tracker"), app.add_current_hack_to_tracker),
                        (tr("Finish Timer"), app.finish_game_timer))
        gap = p(6 if narrow else 10)
        btnw = min(p(186), (space-gap)//2)
        for i, (label, command) in enumerate(controls):
            self._button("game"+str(i), x+i*(btnw+gap), button_y, btnw, label, command,
                         (self.colors["selected"] if self.light else "#264763") if i else self.colors["green"],
                         self.colors["text_strong"] if i else self.colors["window"], height=30 if compact else 36)

    def _music_frame(self):
        """Give the controls a full hit area even in the shortest music card."""
        x, y, w, h = self.boxes["music"]
        p = self.px
        # Ease the whitespace out between the full and compact sizes.
        compact = min(1., max(0., (306-h/self.s)/116))
        pad = max(self._corner_pad()-p(2), min(p(23-9*compact), (w-p(210))//2))
        heading = y+p(27-12*compact)
        top = y+p(48-20*compact)
        if self.editor:
            heading = max(heading, y+p(24))  # below the drag handle
            top = max(top, heading+p(11))
        bottom = y+h-p(54-9*compact)
        return compact, x+pad, x+w-pad, heading, top, bottom

    def _music_icon(self, key, cx, cy, ink):
        """Draw small controls at the current scale without relying on emoji fonts."""
        p = self.px
        stroke = max(1, p(2))

        def line(*points):
            coords = [origin+p(v) for origin, v in zip((cx, cy)*(len(points)//2), points)]
            self.create_line(*coords, fill=ink, width=stroke, capstyle="round",
                             joinstyle="round", tags=self.group)

        def arrow(x, y, dx):
            line(x-3*dx, y-3, x, y, x-3*dx, y+3)

        if key == "search_music":
            self.create_oval(cx-p(7), cy-p(7), cx+p(3), cy+p(3),
                             outline=ink, width=stroke, tags=self.group)
            line(2, 2, 7, 7)
        elif key == "playlists":
            line(-7, -5, 6, -5)
            line(-7, 0, -1, 0)
            line(-7, 5, -2, 5)
            self.create_polygon(cx+p(2), cy-p(2), cx+p(2), cy+p(7), cx+p(9), cy+p(2),
                                fill=ink, tags=self.group)
        elif key == "shuffle":
            line(-7, 5, -4, 5, 3, -5, 7, -5)
            line(-7, -5, -4, -5, -2, -2)
            line(1, 2, 3, 5, 7, 5)
            arrow(7, -5, 1)
            arrow(7, 5, 1)
        elif key == "repeat_all":
            line(-7, 1, -7, -3, -5, -5, 5, -5)
            arrow(5, -5, 1)
            line(7, -1, 7, 3, 5, 5, -5, 5)
            arrow(-5, 5, -1)

    def _music_buttons(self, left, right, heading, *, radio):
        p, tr = self.px, self.tr
        x, y, w, _ = self.boxes["music"]
        right = min(right, x+w-self._panel_inset-p(24))
        half = min(p(15), heading-y-p(5))
        compact = right-left < p(300)
        icon, gap = (p(29), p(4)) if compact else (p(34), p(6))
        queue = getattr(self.app, "_music_queue", None)
        controls = [
            ("playlists", ("Playlists",), False, self._open_playlists),
            ("search_music", ("Search Music", "Search"), False,
             lambda: self.app._open_music_search(inline=True)),
        ]
        if queue and queue.tracks and not radio:
            controls.extend((
                ("shuffle", ("Shuffle",), queue.shuffle, queue.toggle_shuffle),
                ("repeat_all", ("Repeat all",), queue.repeat_all, queue.toggle_repeat_all),
            ))
        # Keep the two entry points visible at every size. Give Playlists
        # first choice of a full label, then Search, then the two switches.
        reserve = min(p(130), max(p(76), round((right-left)*.3)))
        budget = right-left-len(controls)*(icon+gap)-reserve
        sizes = {}
        for key, captions, on, command in controls:
            text, width = "", icon
            for caption in captions:
                needed = self._font(13).measure(tr(caption))+p(38)
                if needed-icon <= budget:
                    text, width = tr(caption), needed
                    budget -= width-icon
                    break
            sizes[key] = text, width
        self._hints = {}
        for key, captions, on, command in (controls[1], controls[0], *controls[2:]):
            text, width = sizes[key]
            start = right-width
            bg = self.colors["green" if on else "action"]
            ink = button_ink(bg) if on else self.colors["green"]
            shape = self._box(start, heading-half, width, half*2, bg, 14)
            self._music_icon(key, start+(p(16) if text else width//2), heading, ink)
            if text:
                self._text(start+p(28), heading, text, width-p(36), 13,
                           ink if on else self.colors["text_strong"])
            else:
                self._hints[key] = tr(captions[0]+" on" if on else captions[0])
            self._action(key, start, heading-half, width, half*2, command, shape=shape)
            right = start-gap
        return right

    def _open_playlists(self):
        self.app._open_music_search(inline=True, show_queue=True)

    def _music_heading(self, left, right, heading, label, detail, *, playing=None, queue=None):
        p = self.px
        if self.editor:
            x, _, w, _ = self.boxes["music"]
            right = min(right, x+w-p(56))
        else:
            right = self._music_buttons(left, right, heading, radio=label == "SMW Central Radio")
        width = right-left
        if width < p(270):
            if label == "SMW Central Radio":
                label = "Radio"
            if detail == "Identified from ROM":
                detail = "ROM"
        caption = "♫ " + self.tr(label).upper()
        small = self._font(11)
        if queue:
            count = len(queue.tracks)
            number = f"{queue.current+1}/{count}" if queue.current is not None else f"({count})"
            caption = f"♫ {self.tr('Queue').upper()} {number}"
            if small.measure(caption) > width-p(84):
                caption = f"♫ {number}" if small.measure("♫ "+number) < width-p(16) else number
        elif label == "Game Music" and small.measure(caption) > width:
            caption = self.tr("Music").upper()
        if detail:
            detail = self.tr(detail)
            color = self.colors["muted"]
            if playing is not None:
                detail = "● " + detail
                color = self.colors["green"] if playing else self.colors["purple"]
            if not queue and label == "Game Music" and small.measure(caption+" "+detail)+p(8) > width:
                caption = "♫ " + self.tr("Music").upper()
                if small.measure(caption) > width:
                    caption = self.tr("Music").upper()
            available = width-small.measure(caption)-p(6)
            if small.measure(detail) > available:
                detail = "●" if playing is not None else ""
            if detail and available >= small.measure(detail):
                space = min(self._font(13).measure(detail)+p(3), available)
                self._text(right-space/2, heading, detail, space, 13, color, center=True, minimum=11)
                width -= space+p(5)
        if queue and not self.editor:
            self._action("music_queue", left, heading-p(11), width, p(22), self._open_playlists)
        self._text(left, heading, caption, width, 15,
                   self.colors["purple" if queue else "text_strong"], minimum=9 if queue else 11)

    def _album(self, x, y, size, *, center=False):
        visuals = self._visuals
        disc = art.PictureDisc(self.base, size, visuals.cover if visuals else None)
        left = x-disc.size//2 if center else x
        if visuals:
            # Keep the stationary vinyl on the canvas. Updating only its
            # center leaves time for the wave, especially at high DPI.
            self._image(left, y, disc.vinyl)
            # Embedded windows sit above canvas items. Keep small labels
            # on the canvas if their corners or an icon hint need layering.
            top = y+disc.edge
            under_hint = any(top < self.actions[key][1][3]+self.px(30)
                             for key in self._hints if key in self.actions)
            separate = not under_hint and disc.center.getchannel("A").getextrema() == (255, 255)
            photo = self._image(left+disc.edge, top, disc.frame(visuals.phase, label_only=True),
                                animation="disc" if separate else None)
            visuals.record = (disc, photo)
        else:
            self._image(left, y, disc.frame(0))
        return disc.size

    def _music_cover(self, left, right, top, controls, title_top, *, inline=False, button_height=36):
        """Return text and button origins, reserving room for the transport."""
        if not self.options().get("star_road_sleeve", True):
            return left, left
        _, y, w, h = self.boxes["music"]
        p = self.px
        gap = p(12) if w < p(520) else p(21)
        # At narrow widths the controls run under the sleeve instead of
        # getting squeezed between the record and the right edge.
        full_buttons = w < p(450 if inline else 376)
        base = controls-p(4) if full_buttons else controls+p(button_height)
        size = int(min(w*(.25 if inline else .283), h*(.43 if inline else .477),
                       base-top, right-left-gap-p(200)))
        if size < p(35):
            # Tall, narrow cards have room above the title instead of beside it.
            size = min(title_top-top-p(9), int((right-left)*.55))
            if size >= p(35):
                self._album((left+right)//2, (top+title_top-size)//2, size, center=True)
            return left, left
        middle = (top+base)//2 if inline else y+round(h*.409)
        width = self._album(left, max(top, min(base-size, middle-size//2)), size)
        text = left+width+gap
        return text, left if full_buttons else text

    def _music(self, song, title, url, active, failed=False):
        _, y, _, h = self.boxes["music"]
        p, tr = self.px, self.tr
        compact, left, right, heading, top, bottom = self._music_frame()
        source = ""
        if song.get("stock"):
            source = "Original SMW"
        elif song.get("bank") or "ROM" in str(song.get("strategy", "")):
            source = "Identified from ROM"
        elif url:
            source = "SMW Central"
        self._music_heading(left, right, heading, "Game Music", source)
        middle = y+round(h*.409)
        controls = middle+p(39-24*compact)
        caption = max(heading+p(19), middle-p(70-28*compact))
        tx, buttons = self._music_cover(left, right, top, controls, caption-p(11))
        bw = right-tx
        artist = controls-p(25-11*compact)
        if not (failed or url) and bw < p(290) and compact > .6:
            caption = top-p(8)  # give the instruction two lines
        else:
            self._text(tx, caption, tr("Playback failed. Try again." if failed else "Now playing"),
                       bw, 14, self.colors["red"] if failed else self.colors["purple"])
        name = title or tr("Waiting for game music")
        sub = song.get("author") or ("Koji Kondo" if song.get("stock") else "")
        # At minimum height the empty-state instruction needs the second line.
        show_sub = bool(sub) or compact < .6 or bw >= p(340)
        end = artist if show_sub else controls+p(3)
        room = min(p(58), end-caption-p(21))
        self._paragraph(tx, (caption+end)//2, name, bw, room,
                        max(12, min(round(30-11*compact), round(.75*room/self.s))), self.colors["text_strong"], bold=True)
        if show_sub:
            self._text(tx, artist, sub or tr("Game Music & Twitch Sharing"), bw,
                       round(15-2*compact), self.colors["text"], bold=False)
        self._action("music_details", left, top, right-left, controls-top-p(3), self.open_details)
        b = min((right-buttons-p(10))//2, p(145))
        self._button("play", buttons, controls, b, "▶  "+tr("Play"), self._play_match if url else None,
                     self.colors["purple"], self.colors["window"])
        self._button("copy", buttons+b+p(10), controls, b, tr("Copied" if url and self._copied == url else "Copy link"),
                     self._copy if url else None, self.colors["selected"])
        ceiling = controls+p(43)
        if self._visuals and bottom-ceiling >= p(24):
            center = (bottom-p(15)+ceiling)/2
            self._visuals.wave(left, right, center, min(center-ceiling, p(36)))
        self._music_footer(left, right, bottom, active)

    def _play_match(self):
        self.app.live_music.play_current_song(inline=True)

    def _inline_music(self, song, title, url):
        """Keep the transport tied to the playing track even if the level changes."""
        p, tr, app = self.px, self.tr, self.app
        send = app._send_smwcentral_spc_command
        state = app.smwcentral_spc_native_state
        radio = app.smwcentral_spc_overlay_mode == "radio"
        queue = getattr(app, "_music_queue", None)
        if radio or not queue or not queue.active:
            queue = None
        queued_next = queue and queue.has_next
        same = url and not radio and url == app.smwcentral_spc_overlay_target_url
        verify = state.get("verification_required")
        ready, playing = state.get("ready"), state.get("playing")
        ended = ready and not playing and state.get("ended", (state.get("progress") or 0) >= .999)
        status = ("Verification" if verify else "Loading…" if not ready else
                  "Playing" if playing else "Finished" if ended else "Paused")
        compact, left, right, heading, top, bottom = self._music_frame()
        # Reserve a full row for the seek handle and time labels. On short
        # cards reduce the button height so even the smallest has both rows.
        button_height = round(36-10*compact)
        extra = min(p(20), max(0, self.boxes["music"][3]-p(306))//4)
        controls = bottom-p(114-42*compact)-extra
        divider = self._music_divider(bottom)
        bar_y = divider-p(14)
        self._music_heading(left, right, heading, "SMW Central Radio" if radio else "Game Music",
                            status, playing=bool(playing), queue=queue)
        artist = (top+controls)//2 + p(28-17*compact)
        room = min(p(64), artist-top-p(11))
        cy = max(top+room//2, artist-p(43))
        tx, buttons = self._music_cover(left, right, top, controls, cy-room//2,
                                        inline=True, button_height=button_height)
        bw = right-tx
        entry = queue.tracks[queue.current] if queue and queue.current is not None else {}
        name = (state.get("title") or entry.get("title") or (title if same else "")
                or tr("SMW Central Radio" if radio else "SPC Player"))
        sub = state.get("subtitle") or entry.get("author") or (song.get("author") if same else "") or "SMW Central"
        if verify:
            name, sub = "SMW Central", tr("Verification required")
        self._paragraph(tx, cy, name, bw, room,
                        max(12, min(round(28-10*compact), round(.75*room/self.s))), self.colors["text_strong"], bold=True)
        self._text(tx, artist, sub, bw, round(15-2*compact), self.colors["text"], bold=False)
        self._action("music_details", left, top, right-left, controls-top-p(3), self.open_details)
        gap = p(5 if right-buttons < p(260) else 8)
        b = min(p(136), (right-buttons-2*gap)//3)
        stop = b
        third_width = b
        if not radio and not queued_next and url and not same and b < p(88):
            # Let the longer "Play current" label use spare space from Stop.
            stop = p(49)
            third_width += b-stop
        label = "Verify" if verify else "Pause" if playing else "Replay" if ended else "Play"
        toggle = (lambda: send("restart" if ended else "toggle")) if ready or verify else None
        self._button("toggle", buttons, controls, b, tr(label), toggle, self.colors["purple"], self.colors["window"],
                     height=button_height)
        self._button("stop", buttons+b+gap, controls, stop, tr("Stop"), app._stop_smwcentral_webview_process,
                     height=button_height)
        third = buttons+b+stop+2*gap
        if queued_next:
            self._button("next", third, controls, b, tr("Next"), queue.next,
                         height=button_height)
        elif radio:
            self._button("next", third, controls, b, tr("Next"), (lambda: send("next")) if ready else None,
                         height=button_height)
        elif same:
            self._button("copy", third, controls, b, tr("Copied" if self._copied == url else "Copy link"),
                         self._copy, height=button_height)
        elif url:
            self._button("play", third, controls, third_width, tr("Play current"), self._play_match,
                         height=button_height)
        else:
            self._button("restart", third, controls, b, tr("Replay"), (lambda: send("restart")) if ready else None,
                         height=button_height)
        if ready and not verify and state.get("duration") not in (None, "", "0:00", "00:00"):
            self._seek_box = left+p(56), bar_y, right-left-p(112)
            bx, _, width = self._seek_box
            self._action("seek", bx-p(6), bar_y-p(12), width+p(12), p(24), lambda: self._seek_by(.05))
        if self._visuals and ready and not verify:
            wave_top = controls+p(button_height)
            wave_bottom = bar_y-p(12) if self._seek_box else divider
            height = min(p(36), (wave_bottom-wave_top)/2-p(3))
            self._visuals.wave(left, right, (wave_top+wave_bottom)/2, max(1, height))
        self._music_footer(left, right, bottom, True, radio=radio)

    def _playback_time(self, state):
        x, y, w = self._seek_box
        p = self.px
        ratio = min(1., max(0., state.get("progress") or 0)) if self._scrub is None else self._scrub
        pos = x + w*ratio
        elapsed = state.get("elapsed") or "0:00"
        if self._scrub is not None:
            pieces = str(state["duration"]).split(":")
            if len(pieces) <= 3 and all(part.isdecimal() for part in pieces):
                seconds = sum(int(part)*60**i for i, part in enumerate(reversed(pieces)))
                minutes, seconds = divmod(round(ratio*seconds), 60)
                elapsed = f"{minutes}:{seconds:02d}"
        self._text(x-p(56), y, elapsed, p(50), 14, self.colors["text_strong"])
        self._text(x+w+p(9), y, state["duration"], p(47), 14, self.colors["purple"])
        self.create_line(x,y,x+w,y,fill=self.colors["border_strong"],width=p(6),capstyle="round",tags=self.group)
        self.create_line(x,y,pos,y,fill=self.colors["green"],width=p(6),capstyle="round",tags=self.group)
        r = p(7)
        self.create_oval(pos-r,y-r,pos+r,y+r,fill=self.colors["text_strong"],outline="",tags=self.group)

    def _music_divider(self, bottom):
        return bottom-self.px(6 if self.boxes["music"][3] < self.px(245) else 10)

    def _music_footer(self, left, right, bottom, active, *, radio=False):
        p, tr, app = self.px, self.tr, self.app
        length = right - left
        divider = self._music_divider(bottom)
        self.create_line(left,divider,right,divider,fill=self.colors["border_strong"],tags=self.group)
        gap = p(5 if length < p(270) else 9)
        reserved = p(168) if length >= p(520) else p(124)
        if length < p(270):
            reserved = min(reserved, round(length*.46)) if active else (length+gap)//3
        width = min(p(182), (length-reserved-gap)//2)
        self._button("identify", left, bottom, width, tr("Music Identifier" if width >= p(137) else "Identify"),
                     app._open_music_identifier_page)
        if radio:
            self._button("sharing", left+width+gap, bottom, width,
                         tr("Twitch Sharing") if width >= p(112) else "Twitch", self.open_details)
        else:
            self._button("radio", left+width+gap, bottom, width, tr("SMW Central Radio" if width >= p(137) else "Radio"),
                         lambda: app._open_smwcentral_radio(inline=True))
        self._vol_box = None
        if active:
            bar = min(p(99), reserved-p(57))
            self._vol_box = right-bar, bottom+p(18), bar
            self._action("volume", right-bar-p(9), bottom, bar+2*p(9), p(36), lambda: self._volume(100))
        else:
            sharing = min(p(150), reserved-gap)
            self._button("sharing", right-sharing, bottom, sharing,
                         tr("Twitch Sharing") if sharing >= p(112) else "Twitch", self.open_details)

    def _test_card(self, game):
        """ROM Testing shares the library selection and its normal action guards."""
        x, y, w, h = self.boxes["rom_testing"]
        p, tr, app, c = self.px, self.tr, self.app, self.colors
        pad = max(self._corner_pad(), p(23 if w >= p(420) else 16))
        left, right = x+pad, x+w-pad
        span = right-left
        heading = y+p(28)
        end = right if not self.editor else x+w-p(58)
        if not game:
            self._text(left, heading, tr("ROM Testing"), end-left, 18)
            width = min(p(230), span)
            self._button("test_library", x+(w-width)//2, y+h//2-p(12), width,
                         tr("Choose a test ROM"), app._open_rom_testing, c["green"], button_ink(c["green"]))
            return

        link = tr("Open")+"  →"
        link_w = min(round((end-left)*.37), self._font(14).measure(link)+p(5))
        self._text(left, heading, tr("ROM Testing"), end-left-link_w-p(6), 17, c["purple"])
        self._text(end-link_w, heading, link, link_w, 14, c["purple"])
        self._action("test_library", left, heading-p(14), end-left, p(28), app._open_rom_testing)

        # Narrow and half-width cards keep the two actions below the details.
        # Wider cards use a separate right column rather than stretching buttons.
        wide = span >= p(520)
        gap = p(9)
        bh = 34 if h < p(215) else 39
        by = y+h-p(bh)-pad
        if wide:
            play_w = issue_w = min(p(192), round(span*.30))
            play_x = issue_x = right-play_w
            play_y = y+(h+p(42)-2*p(bh)-gap)//2
            issue_y = play_y+p(bh)+gap
            width, bottom = play_x-left-p(18), y+h-pad
        else:
            play_w = round((span-gap)*.4)
            issue_w = span-gap-play_w
            play_x, issue_x = left, left+play_w+gap
            play_y = issue_y = by
            width, bottom = span, by-p(8)
        top = heading+p(14)
        available = bottom-top
        tag_y = bottom-p(12)
        creator_y = tag_y-min(p(32), available*.30)
        title_h = creator_y-top-p(13)
        title = game["title"]
        if title_h >= p(54):
            self._paragraph(left, top+title_h/2, title, width, min(title_h, p(78)),
                            22, c["text_strong"], bold=True)
        else:
            self._text(left, top+title_h/2, title, width, 19)
        creator = game.get("creator") or tr("Unassigned")
        self._text(left, creator_y, creator, width, 15, c["muted"], bold=False)
        status = game.get("status") or "Not Started"
        tone = {"Testing": "green", "Awaiting Update": "yellow", "Completed": "purple"}.get(status, "muted")
        label = tr(status)
        badge_w = min(width, self._font(13).measure(label)+p(22))
        self._box(left, tag_y-p(11), badge_w, p(22), c["surface_alt"])
        self._text(left+badge_w/2, tag_y, label, badge_w-p(12), 13, c[tone], center=True)
        build = str(game.get("sha256") or "")[:10]
        build_label = tr("Build")+"  "+build
        room = width-badge_w-p(12)
        if build and room >= self._font(13, False).measure(build_label):
            self._text(left+badge_w+p(12), tag_y, build_label, room, 13, c["muted"], bold=False)
        self._button("test_play", play_x, play_y, play_w, tr("Play"), app._play_selected_test_game,
                     c["green"], button_ink(c["green"]), height=bh)
        self._button("test_issue", issue_x, issue_y, issue_w, tr("Report Issue"),
                     lambda: app._report_test_issue(game), height=bh)

    def _mode_shortcuts(self):
        """A standalone launcher uses the same guarded action as the menu."""
        p = self.px
        choices = {"mode_"+key: (title, icon, command)
                   for key, title, icon, command in self.app._dashboard_game_modes()}
        descriptions = {"mode_"+row[7]: row[1] for row in self.app._game_mode_definitions()}
        for key, (x, y, w, h) in self.boxes.items():
            if key not in choices:
                continue
            title, icon, command = choices[key]
            compact = h < p(84)
            narrow = w < p(250)
            # Keep two lines of title below the drag handle and remove button.
            inset = p(18) if self.editor and h < p(100) else 0
            middle = y+(h+inset)//2
            margin = p(14 if inset else 20) if compact else p(24)
            tile = min(p(80), h-inset-margin, w//4)
            tx = x+(self._corner_pad() if compact and inset else p(12 if narrow else 16))
            if tile >= p(30):
                try:
                    size = tile-p(8)
                    image = art.mode_icon(self.base, icon, size)
                except OSError:
                    pass
                else:
                    self._box(tx, middle-tile//2, tile, tile, self.colors["surface_alt"], 16)
                    self._image(tx+(tile-size)//2, middle-size//2, image)
                    tx += tile+p(7 if narrow else 16)
            right = x+w-(self._corner_pad() if compact and inset else p(12 if narrow else 18))
            if compact:
                end = right-p(118) if w >= p(410) else right if narrow else right-p(20)
                room = max(2*self._font(12).metrics("linespace"), h-inset-p(16))
                self._paragraph(tx, middle, self.tr(title), end-tx, room, 17, self.colors["text_strong"], bold=True)
                if w >= p(410):
                    self._text(end+p(10), middle, self.tr("Start Mode")+"  ›", p(108), 14, self.colors["green"])
                elif not narrow:
                    self._text(end+p(5), middle, "›", p(15), 21, self.colors["green"])
            elif w >= p(550):
                end = right-p(156)
                self._text(tx, middle-p(14), self.tr(title), end-tx, 21)
                self._paragraph(tx, middle+p(14), self.tr(descriptions[key]), end-tx, p(36), 15, self.colors["muted"])
                self._box(right-p(136), middle-p(19), p(136), p(38), self.colors["green"], 18)
                self._text(right-p(68), middle, self.tr("Start Mode")+"  ›", p(116), 15, self.colors["window"], center=True)
            else:
                self._paragraph(tx, middle-p(10), self.tr(title), right-tx, p(42), 18, self.colors["text_strong"], bold=True)
                self._text(tx, middle+p(21), self.tr("Start Mode")+"  ›", right-tx, 14, self.colors["green"])
            # Distinct canvas targets let a saved all-modes panel coexist.
            self._action("shortcut_"+key, *self.panel_box(self.boxes[key]), command)

    def _game_modes(self):
        """Each tile uses the same Start Mode action as the Game Modes menu."""
        x, y, w, h = self.boxes["modes"]
        p = self.px
        choices = self.app._dashboard_game_modes()
        columns = mode_columns(w, self.s)
        rows = math.ceil(len(choices) / columns)
        compact = h < p(64+rows*60)
        pad, gap = (self._corner_pad(), p(6)) if compact else (p(20), p(10))
        heading = p(25 if self.editor else 18) if compact else p(27)
        self._text(x+pad, y+heading, self.tr("Game Modes"), w-pad*2, 17 if compact else 20)
        top = y+p(36 if compact else 52)
        card_w = (w-2*pad-gap*(columns-1)) // columns
        card_h = (y+h-(p(11) if compact else pad)-top-gap*(rows-1)) // rows
        for i, (key, title, filename, command) in enumerate(choices):
            row, col = divmod(i, columns)
            left = x+pad+col*(card_w+gap)
            upper = top+row*(card_h+gap)
            middle = upper+card_h//2
            shape = self._box(left, upper, card_w, card_h, self.colors["surface_alt"], 13)
            inset = p(7 if compact or card_w < p(200) else 12)
            tx = left+inset
            size = min(p(54), card_h-p(10), card_w//4)
            if size >= p(26):
                try:
                    self._image(tx, middle-size//2, art.mode_icon(self.base, filename, size))
                    tx += size+inset
                except OSError:
                    pass
            end = left+card_w-inset
            if card_w >= p(218):
                self._text(end-p(13), middle, "›", p(14), 22, self.colors["green"])
                end -= p(24)
            self._paragraph(tx, middle, self.tr(title), end-tx, card_h-p(6), 16, self.colors["text_strong"], bold=True)
            self._action("mode_"+key, left, upper, card_w, card_h, command, shape=shape)

    def _stats(self):
        x, y, w, h = self.boxes["stats"]
        p, tr, app = self.px, self.tr, self.app
        short = h < p(350)
        compact = short or w < p(480)
        narrow = w < p(350)
        pad, gap = (p(12), p(8)) if compact else (p(22), p(12))
        if narrow:
            pad, gap = p(10), p(5)
        title_y = p(24 if self.editor and narrow else 20) if short else p(31)
        edge = max(pad, self._corner_pad())
        self._text(x+edge, y+title_y, tr("Current run"), w-2*edge-(p(44) if self.editor else 0),
                   17 if short else 21)
        if not short and not narrow:
            self._text(x+pad, y+p(58), tr("Run progress") if not app.non_smw_mode_active else tr("NON-SMW MODE"),
                       w-2*pad, 14, self.colors["muted"], bold=False)
        heading, footer = (p(41), p(82)) if short else (p(80), p(126))
        self.stat_rects = []
        # A vertical list leaves room for both long timers and the full labels.
        columns = 1 if narrow else 2
        rows = 4 // columns
        if narrow:
            heading = p(37 if short else 54)
            footer = p(79 if short else 110)
        sw = (w-2*pad-(columns-1)*gap)//columns
        sh = (h-heading-(rows-1)*gap-footer)//rows
        inline = narrow and sh < p(46)
        inset = p(6 if narrow else (9 if compact else 15))
        icon_size = min(p(50), round(sh*.64), round(sw*.18))
        label_size = 13 if compact else 15
        size = 16 if inline else min(38, round(sh/self.s*.41))
        label_height = self._font(label_size).metrics("linespace")
        value_height = self._font(size).metrics("linespace")
        for i, (icon, text) in enumerate((
                ("clock", "Game Time"), ("stopwatch", "Level Time"),
                ("skull", "Game Deaths"), ("heart", "Level Deaths"))):
            left = x+pad+i%columns*(sw+gap)
            top = y+heading+(i//columns)*(sh+gap)
            self._box(left,top,sw,sh,self.colors["surface_alt"])
            self._image(left+inset, top+(sh-icon_size)//2, art.stat_icon(icon, icon_size))
            tx = left+2*inset+icon_size
            width = left+sw-inset-tx
            center = top+sh/2
            if inline:
                label_w = round(width*.54)
                self._text(tx, center, tr(text), label_w-p(4), 13, self.colors["text"])
                self.stat_rects.append((tx+label_w, center, width-label_w, size))
            else:
                self._text(tx, center-value_height/2, tr(text), width, label_size, self.colors["text"])
                self.stat_rects.append((tx, center+label_height/2, width, size))
        by, bh = (y+h-p(39), 30) if short else (y+h-p(54), 36)
        bw = (w-2*edge-gap)//2
        self._button("library", x+edge, by, bw, tr("Game Library"), app.open_game_library, height=bh)
        action = (("finish", tr("Finish Game Timer"), app.finish_game_timer) if app.non_smw_mode_active
                  else ("complete", tr("Complete Hack"), app.complete_in_spreadsheet))
        self._button(action[0], x+edge+bw+gap, by, bw, action[1], action[2], height=bh)

    def _progress(self, label, count, percent, rooms):
        x, y, w, h = self.boxes["stats"]
        p = self.px
        short = h < p(350)
        narrow = w < p(350)
        pad = p(10 if narrow else (12 if short or w < p(480) else 22))
        x += pad
        w -= 2*pad
        if self.app.non_smw_mode_active:
            self._text(x, y+h-p(60 if short else 91), self.tr("NON-SMW MODE"), w, 14, self.colors["muted"])
            return
        line = y+h-p(64 if short else (93 if narrow else 104))
        detail = count if rooms else (f"{count} · {percent}" if narrow else f"{count}   ·   {percent}")
        split = .45 if narrow else .52
        self._text(x, line, label, w*split-p(5), 13 if short else 15)
        self._text(x+w*split, line, detail, w*(1-split), 14 if short else 16, self.colors["purple"])
        try:
            fraction = min(1, max(0, float(percent.rstrip("%"))/100))
        except ValueError:
            fraction = 0
        if not rooms:
            bar, height = (y+h-p(53), p(5)) if short else (y+h-p(76 if narrow else 85), p(8))
            self._box(x, bar, w, height, self.colors["border"], 5)
            if fraction:
                self._box(x, bar, max(2,round(w*fraction)), height, self.colors["purple"], 5)

    def _queue(self, items, recent, slot="queue"):
        x,y,w,h = self.boxes[slot]
        tr,p, app = self.tr,self.px,self.app
        compact = h < p(159) or w < p(440)
        narrow = w < p(320)
        pad = self._corner_pad() if compact else p(22)
        editing = self.editor and compact
        heading = y+p(23 if editing else 18 if compact else 27)
        rows_top = p(36 if editing else 34 if compact else 48)
        end = x+w-(p(58) if self.editor else pad)
        available = end-x-pad-p(8)
        link_width = min(p(72 if narrow else 125), round(available*(.38 if narrow else .42)))
        self._text(x+pad, heading, tr("Recently Played" if recent else "Up next"),
                   available-link_width, 16 if compact else 18)
        link = tr("Library") if narrow else tr("Game Library")
        self._text(end-link_width, heading, link+"  →", link_width, 14, self.colors["purple"])
        self._action(slot+"_library", end-link_width, y+p(3), link_width, rows_top-p(4), app.open_game_library)
        row = (h-rows_top-p(7 if compact else 10))//3
        collection = "recent" if recent else "queue"
        images = getattr(getattr(app, "_dashboard_previews", None), "images", {})
        img_h = max(1, min(p(48), round(row*.82), round(w*.14)))
        img_w = round(img_h*4/3)
        for i, (title, diff) in enumerate(items[:3]):
            middle = y+rows_top+row*i+row//2
            left = x+pad
            if w >= p(380):
                self._text(left,middle,f"{i+1:02d}",p(24),14,self.colors["muted"],bold=False)
                left += p(32)
            preview = art.game_thumbnail(images.get((collection, i)), img_w, img_h, light=self.light)
            self._image(left, middle-img_h//2, preview)
            tx = left+p(8 if narrow else 10)+img_w
            end = x+w-pad-p(18)
            if narrow:
                # A second line is more useful than a squeezed difficulty
                # column. At minimum height, prioritize the clickable title.
                stacked = diff and row >= p(44)
                self._text(tx,middle-p(9) if stacked else middle,title,end-tx,14)
                if stacked:
                    self._text(tx,middle+p(10),diff,end-tx,13,self.colors["muted"],bold=False)
            else:
                diff_w = min(p(95), round(w*.22))
                self._text(tx,middle,title,end-diff_w-tx-p(6),14 if compact else 15)
                self._text(end-diff_w/2,middle,diff,diff_w,13,self.colors["muted"],center=True,bold=False)
            self._text(x+w-pad-p(10),middle,"›",p(18),16 if row < p(30) else 20,self.colors["purple"])
            key = ("row" if slot == "queue" else "recent_row")+str(i)
            self._action(key, x+pad, middle-row//2, w-2*pad, row,
                         lambda index=i: app._open_dashboard_game_action(collection, index))
            if i:
                self.create_line(x+pad,middle-row//2,x+w-pad,middle-row//2,fill=self.colors["border"],tags=self.group)

    def _paragraph(self, x, cy, text, width, height, size, color, bold=False):
        for point in range(size, 11, -1):
            font = self._font(point,bold)
            line_height = font.metrics("linespace")
            lines = []
            for word in text.split():
                if lines and font.measure(lines[-1]+" "+word) <= width:
                    lines[-1] += " "+word
                else:
                    lines.append(word)
            capacity = max(1,int(height/line_height))
            if line_height <= height and len(lines) <= capacity and all(font.measure(line)<=width for line in lines):
                break
        if len(lines) > capacity:
            lines = lines[:capacity]
            lines[-1] += "…"
        for i,line in enumerate(lines):
            self._text(x,cy+(i-(len(lines)-1)/2)*line_height,line,width,point,color,bold=bold)

    def _sram(self, message, color):
        x,y,w,h = self.boxes["save"]
        p = self.px
        compact = h < p(108)
        pad = max(self._corner_pad(), p(22))
        heading_w = w-pad-(p(58) if self.editor else pad)
        title = self.tr("MiSTer SRAM autosave")
        cy = y+p(23 if self.editor or not compact else 19)
        body_top = cy+p(14)
        details_right = x+w-p(8)
        badge = sram_badge(self.app)
        if badge:
            tone, label, clock = badge
            color = self.colors[tone]
            controls_w = 0
            if tone == "red":
                message = message.removeprefix("Save manually. ")
                if not self.editor:
                    pending = getattr(self.app, "_mister_manual_save_pending", False)
                    caption = self.tr("Saving…" if pending else "Save now")
                    button_w = min(round((w-2*pad)*.44), max(p(88), self._font(15).measure(caption)+p(24)))
                    controls_w = button_w+p(8)
                    cy = y+p(23)
                    body_top = cy+p(16)
            width = self._font(13).measure(label)+p(22)
            if heading_w >= self._font(14).measure(title)+width+controls_w+p(14):
                left, middle = x+pad+heading_w-width-controls_w, cy
                heading_w -= width+controls_w+p(12)
            else:
                # Keep the result and save time visible even in a one-row card.
                if compact and clock:
                    label += "  ·  "+clock
                if compact and tone == "red":
                    title = "MiSTer SRAM · " + self.tr("Save failed")
                width = min(w-2*pad-controls_w, self._font(13).measure(label)+p(22))
                left, middle = x+pad, cy+p(25)
                body_top = middle+p(16 if controls_w else 14)
            self._box(left, middle-p(11), width, p(22), color)
            self._text(left+width/2, middle, label, width-p(12), 13, self.colors["window"],
                       center=True, minimum=11)
            if controls_w:
                button_x = x+w-pad-button_w
                # Exclude even the disabled button from the details action.
                details_right = button_x-p(4)
                self._button("sram_save", button_x, middle-p(14), button_w, caption,
                             None if pending else self.app._manual_mister_sram_save,
                             self.colors["purple"], self.colors["window"], height=28)
        self._text(x+pad, cy, title, heading_w, 14 if compact else 16, color)
        space = y+h-p(10)-body_top
        if space >= self._font(12,False).metrics("linespace"):
            self._paragraph(x+pad,body_top+space/2,message,w-2*pad,space,
                            14 if compact else 15,self.colors["muted"])
        self._action("sram_details", x+p(8), y+p(8), details_right-x-p(8), h-p(16),
                     lambda: self.app._show_localized_info(
                         "MiSTer SRAM autosave", self.app.mister_sram_dashboard_status_var.get(),
                         parent=self.app.root))

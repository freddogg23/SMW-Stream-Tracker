"""Star Road popup view for the tracker's existing Tk menu models.

Windows draws Tk menus using the system menu colors. Retain Tk's command,
variable and disabled-state handling and render only the visible rows here.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import tkinter as tk
from tkinter import font as tkfont

import smw_motion


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("bounds", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def monitor_work_area(x, y):
    """Query the nearest Windows display with private, consistent ctypes types."""
    try:
        # windll.user32 caches function signatures across the whole process.
        # A pointer typed with another caller's MonitorInfo is incompatible.
        user = ctypes.WinDLL("user32")
        monitor = user.MonitorFromPoint
        monitor.argtypes = [wintypes.POINT, wintypes.DWORD]
        monitor.restype = wintypes.HANDLE
        lookup = user.GetMonitorInfoW
        lookup.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MonitorInfo)]
        lookup.restype = wintypes.BOOL
        handle = monitor(wintypes.POINT(int(x), int(y)), 2)
        info = _MonitorInfo()
        info.size = ctypes.sizeof(info)
        if handle and lookup(handle, ctypes.byref(info)):
            r = info.work
            return r.left, r.top, r.right, r.bottom
    except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
        pass
    return None


def work_area(root, x, y):
    bounds = monitor_work_area(x, y)
    if bounds is not None:
        return bounds
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def popup(menu, x, y, colors):
    end = menu.index("end")
    if end is None:
        return
    try:
        old_focus = menu.focus_get()
        grab = menu.grab_current()
    except KeyError:
        # A native dropdown owns the keyboard or mouse. Leave it in control.
        return
    view = Popup(menu, colors, old_focus=old_focus, grab=grab)
    try:
        view.show(x, y)
    except tk.TclError:
        # Keep native menus available when the window manager refuses a grab.
        view.close()
        if menu.winfo_exists():
            menu.tk_popup(x, y)


class Popup:
    def __init__(self, menu, colors, *, old_focus=None, grab=None):
        self.menu, self.c = menu, colors
        self.parents = []
        self.old_focus = old_focus
        self.grab = grab
        self.grab_mode = self.grab.grab_status() if self.grab else None
        self.win = win = tk.Toplevel(menu.master)
        win.withdraw()
        win.overrideredirect(True)
        win.transient(menu.master.winfo_toplevel())
        win.configure(bg=colors["border_strong"], bd=0)
        self.font = tkfont.Font(root=win, family="Segoe UI", size=10)
        self.unit = max(14, self.font.metrics("linespace"))
        self.canvas = tk.Canvas(win, highlightthickness=0, borderwidth=0, yscrollincrement=1,
                                background=colors["surface"], takefocus=True)
        self.canvas.pack(fill="both", expand=True, padx=1, pady=1)
        self.canvas.bind("<Motion>", self.motion)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        win.bind("<ButtonPress>", self.press)
        win.bind("<KeyPress>", self.key)
        win.bind("<MouseWheel>", self.scroll)
        win.bind("<FocusOut>", self.focus_out)
        self.closed = False

    def show(self, x, y):
        self.bounds = work_area(self.win, x, y)
        self.pos = (x, y)
        self.build()
        self.win.deiconify()
        self.win.lift()
        self.win.update_idletasks()
        self.win.grab_set()
        self.canvas.focus_set()

    def build(self):
        menu, c, u = self.menu, self.c, self.unit
        self.rows = []
        if self.parents:
            self.rows.append((-1, "back", self.parents[-1][2], "", True, False))
        end = menu.index("end")
        for i in range(0 if end is None else int(end) + 1):
            kind = menu.type(i)
            if kind == "tearoff":
                continue
            if kind == "separator":
                self.rows.append((i, kind, "", "", False, False))
                continue
            enabled = menu.entrycget(i, "state") != "disabled"
            checked = False
            if kind in ("radiobutton", "checkbutton"):
                option = "value" if kind == "radiobutton" else "onvalue"
                try:
                    checked = str(menu.getvar(menu.entrycget(i, "variable"))) == str(menu.entrycget(i, option))
                except tk.TclError:
                    pass
            self.rows.append((i, kind, menu.entrycget(i, "label"), menu.entrycget(i, "accelerator"),
                              enabled, checked))
        left, top, right, bottom = self.bounds
        self.w = min(right-left-12, max([11*u]+[self.font.measure(r[2])+self.font.measure(r[3])+5*u
                                              for r in self.rows]))
        self.index = -1
        self.hot = []
        self.canvas.delete("all")
        y = u//3
        for i, kind, label, accel, enabled, checked in self.rows:
            if kind == "separator":
                self.canvas.create_line(u, y+u//4, self.w-u, y+u//4, fill=c["border"])
                y += u//2
                self.hot.append(None)
                continue
            space = self.w-4*u-(self.font.measure(accel)+u if accel else 0)
            item = self.canvas.create_text(2*u, y+u//3, anchor="nw", text=label,
                                           font=self.font, width=space,
                                           fill=c["text_strong"] if enabled else c["muted_dim"])
            height = max(2*u, self.canvas.bbox(item)[3]-y+u//3)
            mid = y + height//2
            self.canvas.coords(item, 2*u, mid)
            self.canvas.itemconfigure(item, anchor="w")
            base = c["action"] if checked else c["surface"]
            bg = self.canvas.create_rectangle(u//3, y, self.w-u//3, y+height-1, fill=base, outline="")
            self.canvas.tag_lower(bg)
            symbol = "‹" if kind == "back" else ("✓" if checked else "")
            if symbol:
                self.canvas.create_text(u, mid, text=symbol, fill=c["green"], font=("Segoe UI", 12, "bold"))
            if accel or kind == "cascade":
                self.canvas.create_text(self.w-u, mid, anchor="e", font=self.font, fill=c["purple"],
                                        text="›" if kind == "cascade" else accel)
            self.hot.append((y, y+height, bg, base) if enabled else None)
            y += height
        self.total = y+u//3
        self.h = min(self.total, bottom-top-14)
        self.canvas.configure(scrollregion=(0, 0, self.w, self.total))
        smw_motion.cancel_scroll(self.canvas)
        self.canvas.yview_moveto(0)
        x, y = self.pos
        if y + self.h > bottom-4:
            y -= self.h
        x, y = max(left+4, min(x, right-self.w-6)), max(top+4, min(y, bottom-self.h-6))
        self.win.geometry(f"{self.w+2}x{self.h+2}+{x}+{y}")

    def highlight(self, index):
        if self.index >= 0:
            old = self.hot[self.index]
            self.canvas.itemconfigure(old[2], fill=old[3])
        self.index = index
        if index >= 0:
            y, end, item, _ = self.hot[index]
            self.canvas.itemconfigure(item, fill=self.c["selected"])
            top = self.canvas.canvasy(0)
            if y < top or end > top + self.h:
                self.canvas.yview_moveto((y if y < top else end-self.h) / self.total)

    def motion(self, event):
        y = self.canvas.canvasy(event.y)
        index = next((i for i, r in enumerate(self.hot) if r and r[0] <= y < r[1]), -1)
        if index != self.index:
            self.highlight(index)
            cursor = "hand2" if index >= 0 else ""
            if self.win.cget("cursor") != cursor:
                self.win.configure(cursor=cursor)

    def press(self, event):
        if not (0 <= event.x_root-self.win.winfo_rootx() <= self.w+1
                and 0 <= event.y_root-self.win.winfo_rooty() <= self.h+1):
            self.close()
            return "break"

    def release(self, event):
        if not self.closed and 0 <= event.x < self.w and 0 <= event.y < self.h:
            self.motion(event)
            self.choose()

    def scroll(self, event):
        smw_motion.scroll_units(self.canvas, smw_motion.wheel_units(event, max(1, self.h//10)))
        self.highlight(-1)
        return "break"

    def key(self, event):
        smw_motion.cancel_scroll(self.canvas)
        key = event.keysym
        if key in ("Escape", "Left", "BackSpace"):
            self.back()
        elif key in ("Return", "KP_Enter", "space", "Right"):
            if key != "Right" or (self.index >= 0 and self.rows[self.index][1] == "cascade"):
                self.choose()
        else:
            choices = [i for i, row in enumerate(self.hot) if row]
            if not choices:
                return "break"
            if key in ("Home", "End"):
                self.highlight(choices[0 if key == "Home" else -1])
            elif key in ("Up", "Down", "Tab", "ISO_Left_Tab"):
                step = -1 if key in ("Up", "ISO_Left_Tab") or (key == "Tab" and event.state & 1) else 1
                pos = choices.index(self.index) if self.index in choices else (-1 if step == 1 else 0)
                self.highlight(choices[(pos+step) % len(choices)])
            elif event.char and event.char.isprintable():
                for i in choices:
                    if self.rows[i][2].casefold().startswith(event.char.casefold()):
                        self.highlight(i)
                        break
        return "break"

    def back(self):
        if not self.parents:
            self.close()
            return
        self.menu, selected, _ = self.parents.pop()
        self.build()
        self.highlight(selected)

    def choose(self):
        if self.index < 0:
            return
        i, kind, label, _, enabled, _ = self.rows[self.index]
        if not enabled:
            return
        if kind == "back":
            self.back()
        elif kind == "cascade":
            child = self.menu.nametowidget(self.menu.entrycget(i, "menu"))
            self.parents.append((self.menu, self.index, label))
            self.menu = child
            self.build()
        else:
            self.close()
            if self.menu.winfo_exists():
                self.menu.invoke(i)

    def focus_out(self, event):
        if not self.closed:
            self.win.after_idle(self.dismiss_if_blurred)

    def dismiss_if_blurred(self):
        if self.closed:
            return
        focus = str(self.win.tk.call("focus", "-displayof", self.win))
        if focus not in (str(self.win), str(self.canvas)):
            self.close(restore_focus=False)

    def close(self, restore_focus=True):
        if self.closed:
            return
        self.closed = True
        if self.win.winfo_exists():
            self.win.grab_release()
            self.win.destroy()
        if self.grab and self.grab.winfo_exists():
            if self.grab_mode == "global":
                self.grab.grab_set_global()
            else:
                self.grab.grab_set()
        if restore_focus and self.old_focus and self.old_focus.winfo_exists():
            self.old_focus.focus_set()

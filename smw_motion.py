"""Frame timing for visible Tk motion. No timer runs when a gesture is idle."""
from __future__ import annotations

import time
import tkinter as tk


FRAME_SECONDS = 1 / 120
FRAME_MS = round(1000 * FRAME_SECONDS)


def frame_delay(previous_deadline: float | None, now=None) -> tuple[float, int]:
    """Budget the time spent drawing, carrying fractional milliseconds forward."""
    if now is None:
        now = time.monotonic()
    if previous_deadline is None or previous_deadline < now - 2 * FRAME_SECONDS:
        previous_deadline = now
    deadline = max(now, previous_deadline + FRAME_SECONDS)
    return deadline, max(1, round(1000 * (deadline - now)))


def wheel_units(event, step):
    """Scale partial wheel notches without turning each touchpad event into a page."""
    button = getattr(event, "num", None)
    if button in (4, 5):
        return -step if button == 4 else step
    delta = int(getattr(event, "delta", 0) or 0)
    if not delta:
        return 0
    direction = -1 if delta > 0 else 1
    widget = getattr(event, "widget", None)
    if isinstance(widget, tk.Misc):
        # Trackpads can split one notch into many smaller deltas. Accumulate
        # on the receiving control so a slow swipe can't skip a dozen rows.
        key = (step, direction)
        previous, remainder = getattr(widget, "_smw_wheel_fraction", (None, 0))
        units, remainder = divmod(abs(delta) * step + (remainder if previous == key else 0), 120)
        widget._smw_wheel_fraction = key, remainder
        return direction * units
    return direction * max(1, round(abs(delta) * step / 120))


class _Wheel:
    """One short move per viewport, retargeted by successive wheel events."""

    def __init__(self, widget):
        self.widget = widget
        self.job = self.deadline = self.callback = None
        self.remaining = 0
        self.duration = .10 if isinstance(widget, tk.Canvas) else .060
        widget.bind("<Unmap>", self.cancel, add="+")
        widget.bind("<Destroy>", self.cancel, add="+")

    def cancel(self, _event=None):
        if self.job is not None:
            self.widget.after_cancel(self.job)
        self.job = self.deadline = self.callback = None
        self.remaining = 0

    def push(self, amount, callback):
        view = self.widget.yview()
        # A scrollbar drag, keyboard navigation, or a new list takes priority.
        if self.remaining and (view != self.expected or amount * self.remaining < 0):
            self.cancel()
        if (amount < 0 and view[0] <= 0) or (amount > 0 and view[1] >= 1):
            return
        self.expected = view
        self.callback = callback
        self.remaining += amount
        self.distance = self.remaining
        if self.job is None:
            # Begin immediately. Subsequent events share the pending frame.
            self.deadline = time.monotonic()
            self.start = self.deadline - FRAME_SECONDS
            self.tick()
        else:
            # A continuous input stream mustn't restart the clock between paints.
            self.start = self.last_tick

    def tick(self):
        self.job = None
        widget = self.widget
        if not widget.winfo_ismapped() or widget.yview() != self.expected:
            self.cancel()
            return
        self.last_tick = time.monotonic()
        elapsed = self.last_tick - self.start
        fraction = min(1., elapsed / self.duration)
        # Ease out, always landing on the exact requested pixel or row.
        moved = max(1, round(abs(self.distance) * fraction * (2 - fraction)))
        left = max(0, abs(self.distance) - moved)
        target = left if self.distance > 0 else -left
        step = self.remaining - target
        if step:
            widget.yview_scroll(step, "units")
            self.remaining = target
            self.expected = widget.yview()
            if self.callback is not None:
                self.callback()
            if (step < 0 and self.expected[0] <= 0) or (step > 0 and self.expected[1] >= 1):
                self.remaining = 0
        if self.remaining:
            self.deadline, delay = frame_delay(self.deadline)
            self.job = widget.after(delay, self.tick)
        else:
            self.cancel()


def scroll_units(widget, units, after_scroll=None):
    """Move a pixel-increment canvas or advance a native list in whole rows."""
    if not units:
        return
    motion = getattr(widget, "_smw_wheel", None)
    if motion is None:
        motion = widget._smw_wheel = _Wheel(widget)
    motion.push(units, after_scroll)


def cancel_scroll(widget):
    if hasattr(widget, "_smw_wheel_fraction"):
        del widget._smw_wheel_fraction
    motion = getattr(widget, "_smw_wheel", None)
    if motion is not None:
        motion.cancel()

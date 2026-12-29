"""Timing, travel and interruption of visible interface motion."""

import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import smw_motion as motion
import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class FrameTimingTests(unittest.TestCase):
    def test_drawing_time_and_fractional_milliseconds_are_budgeted(self):
        now = deadline = 0.
        for _ in range(120):
            now += .003  # Simulate a 3 ms paint before asking for the next tick.
            deadline, sleep = motion.frame_delay(deadline, now)
            self.assertGreaterEqual(sleep, 1)
            now += sleep / 1000
        self.assertAlmostEqual(now, 1., places=3)

    def test_after_a_pause_skip_missed_frames(self):
        deadline, delay = motion.frame_delay(1., 10.)
        self.assertAlmostEqual(deadline, 10. + 1 / 120)
        self.assertEqual(delay, 8)


class MotionTests(unittest.TestCase):
    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(str(error)) from error
        self.addCleanup(root.destroy)
        root.overrideredirect(True)
        root.attributes("-alpha", 0)
        self.canvas = tk.Canvas(root, bd=0, highlightthickness=0, width=400, height=300,
                                scrollregion=(0, 0, 400, 3000), yscrollincrement=1)
        self.canvas.pack(side="left")
        self.scrollbar = tracker.YellowCanvasScrollbar(root, command=self.canvas.yview)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        root.update()

    def settle(self):
        done = tk.BooleanVar(self.root)
        self.root.after(145, done.set, True)
        self.root.wait_variable(done)

    def test_high_resolution_wheel_preserves_total_travel(self):
        for step in (1, 4, 48):
            event = SimpleNamespace(widget=self.canvas, delta=-10)
            self.assertEqual(sum(motion.wheel_units(event, step) for _ in range(12)), step)
        self.assertEqual(motion.wheel_units(SimpleNamespace(num=4), 48), -48)
        self.assertEqual(motion.wheel_units(SimpleNamespace(num=5), 48), 48)

    def test_burst_has_one_timer_and_lands_at_exact_pixel(self):
        c = self.canvas
        steps = []
        def capture():
            steps.append(c.canvasy(0))
        motion.scroll_units(c, 120, capture)
        self.assertTrue(0 < steps[0] < 120)
        timer = c._smw_wheel.job
        motion.scroll_units(c, 96, capture)
        self.assertEqual(c._smw_wheel.job, timer)
        self.settle()
        self.assertEqual(steps, sorted(set(steps)))
        self.assertEqual(steps[-1], 216)
        self.assertIsNone(c._smw_wheel.job)

    def test_reversal_and_external_movement_cancel_previous_destination(self):
        c = self.canvas
        c.yview_moveto(.5)
        motion.scroll_units(c, 400)
        position = c.canvasy(0)
        motion.scroll_units(c, -48)
        self.settle()
        self.assertEqual(c.canvasy(0), position - 48)
        motion.scroll_units(c, -180)
        c.yview_moveto(.25)
        self.settle()
        self.assertEqual(c.canvasy(0), 750)

    def test_drag_uses_release_position_and_cancels_pending_wheel(self):
        c, bar = self.canvas, self.scrollbar
        motion.scroll_units(c, 200)
        bar.event_generate("<Button-1>", x=4, y=100)
        self.assertIsNone(c._smw_wheel.job)
        for y in range(101, 151):
            bar.event_generate("<B1-Motion>", x=4, y=y)
        self.assertIsNotNone(bar._drag_job)
        bar.event_generate("<ButtonRelease-1>", x=4, y=180)
        self.assertIsNone(bar._drag_job)
        self.assertAlmostEqual(c.yview()[0], .55)

    def test_hiding_or_destroying_cancels_motion(self):
        c = self.canvas
        motion.scroll_units(c, 200)
        c.pack_forget()
        self.root.update()
        self.assertIsNone(c._smw_wheel.job)
        c.pack()
        self.root.update()
        motion.scroll_units(c, 200)
        c.destroy()
        self.assertIsNone(c._smw_wheel.job)

    def test_scrolling_existing_frame_does_not_rebuild_dashboard(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.main_canvas = self.canvas
        app.main_canvas_window_size = (400, 3000)
        app.content_frame = Mock()
        app.content_frame.winfo_reqheight.return_value = 3000
        app.root = Mock()
        app.main_canvas_layout_after_id = None
        event = SimpleNamespace(widget=app.content_frame, width=400, height=3000, y=-50)
        app._queue_main_canvas_layout(event)
        app.root.after_idle.assert_not_called()
        event.height = 3100
        app._queue_main_canvas_layout(event)
        app.root.after_idle.assert_called_once()

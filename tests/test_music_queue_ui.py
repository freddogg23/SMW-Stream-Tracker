"""Offline Tk checks for the queue, with a temporary playlist library and a stub player."""

from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
from unittest import TestCase, SkipTest, mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_music_queue import MusicQueue
from smw_music_queue_ui import QueuePage


TRACKS = [{"submission_id": str(n), "title": "Track " + str(n),
           "author": "Tester", "spc_filename": f"{n}.spc"} for n in (22, 34, 41)]


class TestQueuePage(TestCase):
    def setUp(self):
        try:
            self.root = root = tk.Tk()
        except tk.TclError as error:
            raise SkipTest("Requires Tk display") from error
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        self.addCleanup(root.update_idletasks)
        self.errors = []
        root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        root.geometry("520x305+0+0")
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app._ui_px = round
        app._translate_ui_text = str
        app.appearance_var = tk.StringVar(root, "dark")
        app._ask_localized_yes_no = mock.Mock(return_value=False)
        app._open_smwcentral_music_player = mock.Mock(side_effect=self._open)
        app._stop_smwcentral_webview_process = mock.Mock()
        temp = self.enterContext(TemporaryDirectory())
        q = self.queue = MusicQueue(app, temp)
        self.play = mock.Mock()
        page = self.page = QueuePage(root, app, tracker.STREAM_DESK, q, q.store, self.play)
        app._music_search = SimpleNamespace(queue_changed=page.refresh)
        page.frame.pack(fill="both", expand=True)
        page.enter()
        self.settle()

    def _open(self, url, *, inline, queued=False):
        self.assertTrue(inline)
        self.app.smwcentral_spc_overlay_mode = "spc_player"
        self.app.smwcentral_webview_process = object()
        self.app.smwcentral_spc_overlay_target_url = url

    def settle(self):
        self.root.update()
        self.assertFalse(self.errors)

    def test_empty_and_resized(self):
        p = self.page
        for button in (p.up_button, p.down_button, p.save_button, p.load_button, p.delete_button,
                       p.play_button, p.clear_button, p.remove_button):
            self.assertFalse(button._is_enabled())
        self.queue.append(TRACKS)
        for w, h in ((520, 305), (940, 480), (520, 345)):
            self.root.geometry(f"{w}x{h}+0+0")
            self.settle()
            for control in (p.up_button, p.down_button, p.save_button, p.load_button, p.delete_button,
                            p.play_button, p.clear_button, p.remove_button, p.picker, p.tree):
                self.assertTrue(control.winfo_ismapped(), str(control))
                x, y = control.winfo_rootx() - self.root.winfo_rootx(), control.winfo_rooty() - self.root.winfo_rooty()
                self.assertGreaterEqual(x, 0)
                self.assertGreaterEqual(y, 0)
                self.assertLessEqual(x + control.winfo_width(), w)
                self.assertLessEqual(y + control.winfo_height(), h)
            self.assertGreater(p.tree.winfo_height(), 68)
            self.assertGreater(p.picker.winfo_width(), 86)

    def test_order_and_playback(self):
        q, p = self.queue, self.page
        q.append(TRACKS)
        self.settle()
        self.assertEqual(len(p.tree.get_children()), 3)
        p.tree.selection_set("1")
        self.settle()
        p.up_button.invoke()
        self.settle()
        self.assertEqual(p.tree.selection(), ("0",))
        self.assertEqual(p.tree.set("0", "Song"), "Track 34")
        p.down_button.invoke()
        self.settle()
        self.assertEqual(q.tracks, TRACKS)
        self.assertEqual(p.tree.selection(), ("1",))
        p.play_button.invoke()
        self.play.assert_called_once_with(None)
        p.tree.focus_force()
        self.settle()
        p.tree.event_generate("<Return>")
        self.play.assert_called_with(1)
        p.remove_button.invoke()
        self.assertEqual(len(q.tracks), 2)
        self.assertEqual(p.tree.selection(), ("1",))
        p.clear_button.invoke()
        self.assertEqual(len(q.tracks), 2)
        self.app._ask_localized_yes_no.return_value = True
        p.clear_button.invoke()
        self.settle()
        self.assertEqual(p.tree.get_children(), ())
        self.assertFalse(p.play_button._is_enabled())

    def test_current_and_next_follow_player(self):
        q, p, app = self.queue, self.page, self.app
        app.smwcentral_spc_inline = True
        app.smwcentral_spc_native_state = {"ready": True, "playing": True}
        self._open("stub", inline=True)
        q.append(TRACKS)
        self.assertEqual(p.tree.set("0", "Status"), "Up next")
        p.tree.selection_set("2")
        q.next()
        self.settle()
        self.assertEqual(p.tree.set("0", "Status"), "Current")
        self.assertEqual(p.tree.set("1", "Status"), "Up next")
        self.assertEqual(p.tree.selection(), ("2",))
        with mock.patch("smw_music_queue.random.choice", return_value=2):
            q.toggle_shuffle()
            self.assertEqual(p.tree.set("2", "Status"), "Up next")
            self.assertEqual(p.tree.set("1", "Status"), "")
            self.assertEqual([p.tree.set(i, "Song") for i in p.tree.get_children()],
                             [track["title"] for track in TRACKS])
        q.stopped(failed=True)
        self.assertEqual(p.tree.set("0", "Status"), "Failed")
        q.play(1)
        q.stopped()
        self.assertEqual(p.tree.set("1", "Status"), "Last played")
        self.settle()

    def test_save_overwrite_load_and_delete(self):
        p, q = self.page, self.queue
        q.append(TRACKS)
        p.picker.set("  Morning Mix   ")
        p.save_button.invoke()
        self.settle()
        self.assertEqual(p.picker.get(), "Morning Mix")
        q.remove(0)
        p.picker.set("morning mix")
        p.save_button.invoke()
        self.assertEqual(q.store.load("Morning Mix"), TRACKS)
        p.load_button.invoke()
        self.assertEqual(q.tracks, TRACKS[1:])
        self.app._ask_localized_yes_no.return_value = True
        p.load_button.invoke()
        self.assertEqual(q.tracks, TRACKS)
        q.remove(2)
        p.save_button.invoke()
        self.assertEqual(q.store.load("Morning Mix"), TRACKS[:2])
        p.picker.set("")
        p.enter()
        p.picker.current(0)
        self.assertEqual(p.picker.get(), "Morning Mix")
        self.app._ask_localized_yes_no.return_value = False
        p.delete_button.invoke()
        self.assertEqual(q.store.names(), ["Morning Mix"])
        self.app._ask_localized_yes_no.return_value = True
        p.delete_button.invoke()
        self.assertEqual(q.store.names(), [])
        self.assertEqual(p.picker.get(), "")
        self.assertEqual(q.tracks, TRACKS[:2])
        self.assertFalse(p.delete_button._is_enabled())
        self.settle()

    def test_clearing_detaches_name_and_preserves_library(self):
        p, q = self.page, self.queue
        q.append(TRACKS)
        p.picker.set("Morning")
        p.save_button.invoke()
        self.app._ask_localized_yes_no.return_value = True
        p.clear_button.invoke()
        self.settle()
        self.assertEqual(p.picker.get(), "")
        self.assertEqual(q.tracks, [])
        self.assertEqual(q.store.load("Morning"), TRACKS)

    def test_read_failure_is_visible_and_does_not_break_the_queue(self):
        q, p = self.queue, self.page
        q.append(TRACKS)
        with mock.patch.object(q.store, "names", side_effect=OSError):
            p.enter()
            self.assertIn("Could not read", p.message.cget("text"))
        p.picker.set("Test")
        with mock.patch.object(q.store, "save", side_effect=ValueError):
            p.save_button.invoke()
            self.assertIn("Could not save", p.message.cget("text"))
        self.assertEqual(q.tracks, TRACKS)
        self.assertTrue(p.play_button._is_enabled())
        self.settle()

"""Exercise the compact music card at real Tk font sizes, without audio or a network."""

from itertools import combinations, product
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock

from smw_star_road import StarRoad


class CompactMusicTests(unittest.TestCase):
    def setUp(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        # Only the music drawing methods are needed. Do not start the app's
        # timers or connect to an external player.
        board = self.board = StarRoad.__new__(StarRoad)
        tk.Canvas.__init__(board, root, width=1, height=1)
        board.base = Path(__file__).resolve().parents[1]
        board.editor = board._copied = board._scrub = None
        board._images, board._fonts, board.actions = {}, {}, {}
        board.app = SimpleNamespace(
            config={}, _open_music_identifier_page=Mock(), _open_smwcentral_radio=Mock(),
            _send_smwcentral_spc_command=Mock(), _stop_smwcentral_webview_process=Mock(),
            smwcentral_spc_overlay_target_url="track",
            smwcentral_spc_native_state=dict(ready=True, playing=True, progress=.25,
                                            elapsed="0:15", duration="1:00", volume=40,
                                            title="Player track", subtitle="Composer"))
        board.tr, board.open_details = str, Mock()
        board.group = "musicBody"

    @staticmethod
    def separate(a, b, slack=0):
        return (a[2] <= b[0]+slack or b[2] <= a[0]+slack or
                a[3] <= b[1]+slack or b[3] <= a[1]+slack)

    def draw(self, width, height, scale, mode, *, url="track", title="Forest theme"):
        board = self.board
        board.delete("all")
        board._images.clear()
        board._fonts.clear()
        board.actions.clear()
        board._seek_box = board._vol_box = None
        board.s = scale
        board.boxes = {"music": (14, 18, board.px(width), board.px(height))}
        song = {"author": "Composer", "strategy": "ROM"} if url else {}
        if mode:
            board.app.smwcentral_spc_overlay_mode = mode
            board._inline_music(song, title, url)
            if board._seek_box:
                board._playback_time(board.app.smwcentral_spc_native_state)
        else:
            board._music(song, title, url, False)

    def check_bounds(self):
        board = self.board
        x, y, w, h = board.boxes["music"]
        bounds = {k: box for k, (_, box, _) in board.actions.items()}
        for name, (l, t, r, b) in bounds.items():
            self.assertTrue(x <= l < r <= x+w and y <= t < b <= y+h, (name, bounds[name]))
        for a, b in combinations(bounds, 2):
            self.assertTrue(self.separate(bounds[a], bounds[b]), (a, bounds[a], b, bounds[b]))
        labels = [(board.itemcget(i, "text") if board.type(i) == "text" else "album", board.bbox(i))
                  for i in board.find_all() if board.type(i) in ("text", "image")]
        for name, (l, t, r, b) in labels:
            self.assertTrue(x <= l < r <= x+w and y <= t < b <= y+h, (name, (l, t, r, b)))
        # Tk text bounding boxes can include a one pixel margin on either side.
        for (a, ra), (b, rb) in combinations(labels, 2):
            self.assertTrue(self.separate(ra, rb, 2), (a, ra, b, rb))
        return {name for name, _ in labels}

    def test_buttons_and_labels_fit_at_minimum_and_intermediate_heights(self):
        for width, height, scale, mode in product((340, 450, 720, 1400), (190, 240, 306),
                                                  (.85, 1, 1.5), ("", "radio", "spc_player")):
            with self.subTest(width=width, height=height, scale=scale, mode=mode):
                self.draw(width, height, scale, mode)
                labels = self.check_bounds()
                self.assertIn("Composer", labels)
                self.assertIn("album", labels)
                self.assertIn("Player track" if mode else "Forest theme", labels)
                expected = {"music_details", "identify"}
                if mode:
                    expected.update(("seek", "volume", "toggle", "stop"))
                    expected.update(("next", "sharing") if mode == "radio" else ("copy", "radio"))
                    self.assertIn("0:15", labels)
                else:
                    expected.update(("play", "copy", "radio", "sharing"))
                self.assertEqual(set(self.board.actions), expected)

    def test_long_title_with_no_artwork_and_changed_track(self):
        self.board.app.config["star_road_sleeve"] = False
        title = "A long name for a song that would wrap onto many lines " * 4
        self.board.app.smwcentral_spc_native_state["title"] = title
        for height, mode in product((190, 214, 272, 305), ("", "spc_player")):
            with self.subTest(height=height, mode=mode):
                self.draw(340, height, 1, mode, url="new", title=title)
                self.assertNotIn("album", self.check_bounds())
                self.assertIn("play", self.board.actions)

    def test_narrow_music_keeps_controls_and_edit_handles_clear(self):
        board = self.board
        for editing, scale, mode, url in product((False, True), (.82, 1, 1.5),
                                                  ("", "radio", "spc_player"), ("track", "new")):
            with self.subTest(editing=editing, scale=scale, mode=mode, url=url):
                board.editor = SimpleNamespace(draft={}) if editing else None
                self.draw(230, 190, scale, mode, url=url)
                labels = self.check_bounds()
                self.assertFalse(any("…" in word for word in labels), labels)
                self.assertIn("Identify", labels)
                self.assertIn("Twitch" if mode == "radio" else "Radio", labels)
                if mode:
                    self.assertTrue({"Pause", "Stop", "0:15", "1:00"} <= labels)
                    self.assertIn("Next" if mode == "radio" else
                                  "Copy link" if url == "track" else "Play current", labels)
                if editing:
                    x, y, w, h = board.boxes["music"]
                    p = board.px
                    grip = (x+w/2-p(30), y, x+w/2+p(30), y+p(14))
                    remove = (x+w-p(53), y, x+w-p(27), y+p(21))
                    for item in board.find_all():
                        if board.type(item) == "text":
                            for handle in (grip, remove):
                                self.assertTrue(self.separate(board.bbox(item), handle, 1),
                                                board.itemcget(item, "text"))

    def test_narrow_card_uses_vertical_space_for_art(self):
        for mode in ("", "radio"):
            self.draw(230, 190, 1, mode)
            self.assertNotIn("album", self.check_bounds())
            self.draw(230, 440, 1, mode)
            self.assertIn("album", self.check_bounds())

    def test_narrow_waiting_message_wraps_without_cutting_off(self):
        title = "Start a supported SMW hack to see its music."
        self.draw(230, 190, .82, "", url="", title=title)
        self.check_bounds()
        lines = [self.board.itemcget(i, "text") for i in self.board.find_all()
                 if self.board.type(i) == "text"]
        self.assertIn(title, " ".join(lines))

    def test_waveform_has_its_own_row_above_the_seek_target(self):
        board = self.board
        board._visuals = Mock(cover=None, phase=0)
        sizes = ((230, 190), (340, 214), (450, 240), (720, 306), (1400, 540))
        for size, scale, mode, duration in product(sizes, (.82, 1, 1.5), ("radio", "spc_player"),
                                                   ("1:00", None)):
            with self.subTest(size=size, scale=scale, mode=mode, duration=duration):
                board.app.smwcentral_spc_native_state["duration"] = duration
                board._visuals.wave.reset_mock()
                self.draw(*size, scale, mode)
                board._visuals.wave.assert_called_once()
                left, right, y, height = board._visuals.wave.call_args.args
                self.assertLess(left, right)
                self.assertGreaterEqual(height, 1)
                buttons = ("toggle", "stop", "next" if mode == "radio" else "copy")
                self.assertLess(max(board.actions[key][1][3] for key in buttons), y-height)
                if duration:
                    seek = board.actions["seek"][1]
                    self.assertEqual(seek[3]-seek[1], board.px(24))
                    self.assertLess(y+height, seek[1])
                else:
                    self.assertNotIn("seek", board.actions)
                    self.assertLess(y+height, board.actions["identify"][1][1])

    def test_minimum_size_keeps_seek_volume_and_pause_independent(self):
        self.draw(230, 190, .82, "radio")
        board = self.board
        board._seek_job = None
        board.refresh = Mock()
        board.app.smwcentral_spc_inline = True
        board.app.smwcentral_spc_command_path = object()
        send = board.app._send_smwcentral_spc_command

        def click(x, y):
            event = SimpleNamespace(x=x, y=y)
            board._press(event)
            board._release(event)

        x, y, w = board._seek_box
        click(x+w*.75, y)
        board.after_cancel(board._seek_job)
        send.assert_called_once_with("seek", .75)
        x, y, w = board._vol_box
        click(x+w/2, y)
        send.assert_called_with("volume", 75)
        l, t, r, b = board.actions["toggle"][1]
        click((l+r)/2, (t+b)/2)
        send.assert_called_with("toggle")
        board.app._stop_smwcentral_webview_process.assert_not_called()

"""Exercise Star Road using live Tk variables without opening a user profile or playing audio."""

from copy import deepcopy
import gc
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

from smw_game_music import details_url
from smw_dashboard_modes import MODE_TITLES
from smw_music_live_ui import LiveMusicUI
from smw_star_layout import CARDS
from smw_star_road import StarRoad


class StarRoadTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        # Collect the test-only mock call histories and their Tk interpreters
        # on the creating thread before handing over to threaded audio tests.
        gc.collect()

    def setUp(self):
        try:
            root = self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        self.errors = []
        root.report_callback_exception = lambda _, error, tb: self.errors.append(error)
        root.geometry("1260x810+0+0")
        self.config = {"dashboard_layouts": {"Custom": [{"id": "run", "width": 50}]},
                       "dashboard_active_layout": "Custom", "selected_platform": "MiSTer"}
        self.original = deepcopy(self.config)
        app = self.app = SimpleNamespace(
            root=root, config=self.config, main_canvas=root, main_ui_scale=.9,
            _translate_ui_text=str, non_smw_mode_active=False, _dashboard_mister_active=True,
            stream_dashboard_progress_structure="exits", worker=object(),
            mister_sram_dashboard_title=tk.Label(root, fg="green"),
            smwcentral_spc_native_state={}, smwcentral_spc_command_path=None,
        )
        for name in ("_open_current_game_in_library", "add_current_hack_to_tracker",
                     "finish_game_timer", "open_game_library", "complete_in_spreadsheet",
                     "_open_music_identifier_page", "_open_music_search", "_open_smwcentral_radio",
                     "_open_smwcentral_music_player", "_open_dashboard_game_action"):
            setattr(app, name, Mock())
        for name in ("game", "author", "difficulty", "hack_type", "stream_dashboard_mode",
                     "stream_dashboard_mode_rules", "game_timer", "level_timer", "total_death_counter",
                     "death_counter", "stream_dashboard_current_exit", "stream_dashboard_progress",
                     "stream_dashboard_current_progress_label", "mister_sram_dashboard_status"):
            setattr(app, name + "_var", tk.StringVar(root))
        for source in ("queue", "recent"):
            for field in ("title", "difficulty"):
                setattr(app, f"stream_dashboard_{source}_{field}_vars", [tk.StringVar(root) for _ in range(3)])
        # Use the real URL and playback checks without starting sharing or music detection.
        live = self.live = app.live_music = LiveMusicUI.__new__(LiveMusicUI)
        live.app, live.line, live.state = app, tk.StringVar(root), None
        live.game = SimpleNamespace(message="Waiting for game music", current=Mock(return_value={}))
        board = self.board = StarRoad(root, app, Path(__file__).resolve().parents[1], Mock())
        board.pack(fill="both", expand=True)
        root.update()
        board.resize()
        ready = tk.BooleanVar(root)
        root.after(70, ready.set, True)
        root.wait_variable(ready)
        self.flush()

    def flush(self):
        self.root.update()
        self.assertFalse(self.errors)

    def text(self):
        return [self.board.itemcget(i, "text") for i in self.board.find_all()
                if self.board.type(i) == "text"]

    def click(self, key):
        _, (x, y, right, bottom), _ = self.board.actions[key]
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            self.board.event_generate(event, x=round((x + right)/2), y=round((y + bottom)/2))
        self.flush()

    def track(self, song):
        self.live.state = {"song": song} if song else None
        self.live.game.current.return_value = song
        self.live.line.set(song["title"] if song else "")
        self.flush()

    def test_tcl_dropdown_keeps_focus_during_timer_updates_and_mouse_leave(self):
        board, root = self.board, self.root
        combo = ttk.Combobox(root, values=("Default", "Stream"), state="readonly")
        combo.place(x=10, y=10)
        combo.current(1)
        # Use a Tcl-only child, as ttk does, without taking a global mouse grab.
        path = str(combo) + ".popdown"
        root.tk.call("listbox", path)
        root.tk.call("place", path, "-width", 20, "-height", 20)
        self.flush()
        root.tk.call("focus", "-force", path)
        self.flush()
        self.assertEqual(str(root.tk.call("focus")), path)
        board.event_generate("<Leave>")
        for stamp in ("04:51", "04:52"):
            self.app.game_timer_var.set(stamp)
            self.flush()
            self.assertIn(stamp, self.text())
            self.assertEqual(str(root.tk.call("focus")), path)
        self.assertFalse(board.find_withtag("keyboard_focus"))
        self.assertEqual(combo.get(), "Stream")
        board.focus_force()
        self.flush()
        board.event_generate("<Leave>")
        self.app.game_timer_var.set("04:53")
        self.flush()
        self.assertTrue(board.find_withtag("keyboard_focus"))

    def test_buttons_tint_only_the_visible_shape_and_restore_after_leaving(self):
        board = self.board
        for key in ("playlists", "search_music", "identify", "radio", "library"):
            with self.subTest(key=key):
                _, (left, top, right, bottom), _ = board.actions[key]
                item, = board.find_withtag("button_"+key)
                base = board.itemcget(item, "fill")
                center = SimpleNamespace(x=(left+right)//2, y=(top+bottom)//2)
                corner = SimpleNamespace(x=left, y=top)
                board._hover(center)
                self.assertEqual(board._hit(center), key)
                self.assertNotEqual(board.itemcget(item, "fill"), base)
                self.assertFalse(board.find_withtag("outline"))
                self.assertFalse(board.find_withtag("keyboard_focus"))
                board._hover(corner)
                self.assertIsNone(board._hit(corner))
                self.assertEqual(board.itemcget(item, "fill"), base)
                board._hover(center)
                board._leave(None)
                self.assertEqual(board.itemcget(item, "fill"), base)

    def test_hover_does_not_reconfigure_the_board_or_repaint_on_timer_updates(self):
        self.board.pack_forget()
        host = self.app.content_frame = tk.Frame(self.root)
        host.pack(fill="both", expand=True)
        board = StarRoad(host, self.app, self.board.base, Mock())
        board.pack(fill="both", expand=True)
        self.flush()
        board.resize()
        self.flush()
        def point_to(key):
            _, (x, y, r, b), _ = board.actions[key]
            board.event_generate("<Motion>", x=round((x+r)/2), y=round((y+b)/2))

        with (patch.object(board, "configure", wraps=board.configure) as configure,
              patch.object(host, "configure", wraps=host.configure) as host_configure):
            point_to("radio")
            point_to("identify")
            self.assertEqual(host.cget("cursor"), "hand2")
            self.assertEqual(board._hover_key, "identify")
            host_configure.assert_called_once_with(cursor="hand2")
            with patch.object(board, "itemconfigure", wraps=board.itemconfigure) as change:
                self.app.game_timer_var.set("01:23")
                self.flush()
                change.assert_not_called()
            # The same key must tint its replacement after a real redraw.
            old, color = board._tinted
            board._cache.pop("musicBody")
            board.refresh()
            self.flush()
            self.assertNotEqual(old, board._tinted[0])
            self.assertNotEqual(board.itemcget(board._tinted[0], "fill"), color)
            board.pack_forget()
            self.flush()
            self.assertEqual(host.cget("cursor"), "")
            configure.assert_not_called()

    def test_spinning_label_forwards_clicks_and_cancels_a_drag_off_the_record(self):
        self.start_player("spc_player")
        board = self.board
        label = board._animation_labels["disc"]
        x, y = label.winfo_width()//2, label.winfo_height()//2
        label.event_generate("<Motion>", x=x, y=y)
        self.assertEqual(board._hover_key, "music_details")
        label.event_generate("<ButtonPress-1>", x=x, y=y)
        label.event_generate("<B1-Motion>", x=-2000, y=y)
        label.event_generate("<ButtonRelease-1>", x=-2000, y=y)
        board.open_details.assert_not_called()
        label.event_generate("<ButtonPress-1>", x=x, y=y)
        label.event_generate("<ButtonRelease-1>", x=x, y=y)
        board.open_details.assert_called_once_with()
        self.flush()

    def test_playlist_button_opens_directly_and_preserves_the_player(self):
        for mode in (None, "radio", "spc_player"):
            if mode:
                send = self.start_player(mode)
            self.click("playlists")
            self.app._open_music_search.assert_called_with(inline=True, show_queue=True)
            if mode:
                send.assert_not_called()
                self.app._stop_smwcentral_webview_process.assert_not_called()
        self.assertEqual(self.app._open_music_search.call_count, 3)

    def test_playlist_options_refresh_before_play_and_survive_repainting(self):
        from tempfile import TemporaryDirectory
        from smw_music_queue import MusicQueue
        app, board = self.app, self.board
        app._star_road = board
        q = app._music_queue = MusicQueue(app, self.enterContext(TemporaryDirectory()))
        self.assertNotIn("repeat_all", board.actions)
        q.append([dict(title="Demo", submission_id=123), dict(title="Second", submission_id=456)])
        self.flush()
        for key in ("shuffle", "repeat_all"):
            self.click(key)
            self.assertTrue(getattr(q, key))
            board._leave(None)
            item, = board.find_withtag("button_"+key)
            self.assertEqual(board.itemcget(item, "fill"), board.colors["green"])
        app._open_smwcentral_music_player.assert_not_called()
        self.track(dict(title="Another song", submission_id=789))
        self.assertTrue(q.shuffle and q.repeat_all)
        self.click("shuffle")
        self.assertFalse(q.shuffle)
        self.assertTrue(q.repeat_all)
        q.clear()
        self.flush()
        self.assertNotIn("repeat_all", board.actions)
        self.assertIn("playlists", board.actions)

    def test_play_requires_current_live_submission_even_if_title_is_unchanged(self):
        opened = self.app._open_smwcentral_music_player
        self.app.music_identifier_last_result = {"smwcentral_url": details_url(999)}
        self.assertNotIn("play", self.board.actions)
        self.track(dict(title="Forest theme", submission_id="123"))
        self.assertIn("Forest theme", self.text())
        self.assertIn("copy", self.board.actions)
        self.click("play")
        opened.assert_called_once_with(details_url(123), inline=True)
        # The level changes before the next UI poll. The displayed link is already stale.
        next_song = dict(title="Forest theme", submission_id="456")
        self.live.game.current.return_value = next_song
        self.board.clipboard_clear = Mock()
        self.board.clipboard_append = Mock()
        self.click("copy")
        self.board.clipboard_clear.assert_not_called()
        self.click("play")
        self.assertEqual(opened.call_count, 1)
        self.track(next_song)
        self.click("copy")
        self.board.clipboard_append.assert_called_once_with(details_url(456))
        self.click("play")
        opened.assert_called_with(details_url(456), inline=True)
        for song in (dict(title="Original", stock=True, submission_id=123),
                     dict(title="Unlinked", bank=True), {}):
            self.track(song)
            self.assertNotIn("Forest theme", self.text())
            self.assertNotIn("play", self.board.actions)
            self.assertNotIn("copy", self.board.actions)
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(self.config, self.original)

    def start_player(self, mode):
        a = self.app
        a.smwcentral_spc_inline = True
        a.smwcentral_spc_overlay_mode = mode
        a.smwcentral_spc_overlay_target_url = details_url(123)
        a.smwcentral_spc_command_path = object()
        a._stop_smwcentral_webview_process = Mock()
        a._send_smwcentral_spc_command = Mock()
        a.smwcentral_spc_native_state = dict(ready=True, playing=True, title="Player track",
                                            elapsed="0:15", duration="1:00", progress=.25, volume=40)
        self.board.player_updated()
        self.flush()
        return a._send_smwcentral_spc_command

    def test_search_opens_from_idle_radio_and_song_without_interrupting_playback(self):
        self.click("search_music")
        for mode in ("radio", "spc_player"):
            send = self.start_player(mode)
            self.click("search_music")
            send.assert_not_called()
            self.app._stop_smwcentral_webview_process.assert_not_called()
        self.assertEqual(self.app._open_music_search.call_count, 3)
        self.app._open_music_search.assert_called_with(inline=True)
        self.app._open_music_identifier_page.assert_not_called()

    def test_radio_commands_seek_volume_and_stop_use_one_player(self):
        self.click("radio")
        self.app._open_smwcentral_radio.assert_called_once_with(inline=True)
        send = self.start_player("radio")
        self.assertIn("Player track", self.text())
        self.click("toggle")
        send.assert_called_once_with("toggle")
        self.app.smwcentral_spc_native_state.update(playing=False, elapsed="0:21", progress=.35)
        self.board.player_updated()
        self.flush()
        self.assertIn("Play", self.text())
        self.assertIn("0:21", self.text())
        self.click("toggle")
        send.assert_called_with("toggle")
        self.click("next")
        send.assert_called_with("next")
        send.reset_mock()
        x, y, w = self.board._seek_box
        self.board.event_generate("<ButtonPress-1>", x=x, y=y)
        self.board.event_generate("<B1-Motion>", x=round(x+w*.75), y=y)
        self.flush()
        self.assertIn("0:45", self.text())
        send.assert_not_called()
        self.board.event_generate("<ButtonRelease-1>", x=round(x+w*.75), y=y)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0], "seek")
        self.assertAlmostEqual(send.call_args.args[1], .75, places=2)
        self.click("volume")
        self.assertEqual(send.call_args.args[0], "volume")
        self.assertAlmostEqual(send.call_args.args[1], 75, delta=1)
        self.click("stop")
        self.app._stop_smwcentral_webview_process.assert_called_once_with()
        self.app._open_smwcentral_radio.assert_called_once()

    def test_level_change_preserves_playing_title_and_offers_new_match(self):
        self.track(dict(title="First level", submission_id="123"))
        send = self.start_player("spc_player")
        self.assertIn("copy", self.board.actions)
        self.track(dict(title="Second level", submission_id="456"))
        self.assertIn("Player track", self.text())
        self.assertNotIn("copy", self.board.actions)
        self.app._open_smwcentral_music_player.assert_not_called()
        self.click("play")
        self.app._open_smwcentral_music_player.assert_called_once_with(details_url(456), inline=True)
        self.app.smwcentral_spc_native_state = dict(verification_required=True)
        self.board.player_updated()
        self.flush()
        self.assertIn("Verify", self.text())
        self.assertNotIn("seek", self.board.actions)
        self.click("toggle")
        send.assert_called_once_with("toggle")
        self.app.smwcentral_spc_inline = False
        self.app.smwcentral_spc_command_path = None
        self.board.player_updated()
        self.flush()
        self.assertIn("Second level", self.text())
        self.assertNotIn("stop", self.board.actions)

    def test_separate_mode_buttons_and_all_modes_can_share_a_layout(self):
        from SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER import TrackerApp
        tracker = object.__new__(TrackerApp)
        tracker._request_game_mode_start = Mock()
        self.app._dashboard_game_modes = tracker._dashboard_game_modes
        self.app._game_mode_definitions = tracker._game_mode_definitions
        choices = tracker._dashboard_game_modes()
        self.assertEqual({"mode_"+k: title for k, title, _, _ in choices}, MODE_TITLES)
        self.config["star_road_layout"] = {"order": [*CARDS, *MODE_TITLES]}
        self.board.resize()
        ready = tk.BooleanVar(self.root)
        self.root.after(80, ready.set, True)
        self.root.wait_variable(ready)
        self.flush()
        for key, title in MODE_TITLES.items():
            for target in (key, "shortcut_"+key):
                tracker._request_game_mode_start.reset_mock()
                self.click(target)
                tracker._request_game_mode_start.assert_called_once()
                self.assertEqual(tracker._request_game_mode_start.call_args.args[0], title)

    def assert_panel_frames(self):
        board = self.board
        corners = [board.bbox(i) for i in board.find_withtag("corner_plates")]
        edges = [board.bbox(i) for i in board.find_withtag("panel_edges")]
        self.assertTrue(edges, "No border connects the corner plates")
        self.assertEqual(len(corners), 4*len(board.boxes))
        pieces = corners + edges
        placed = 0
        for key, box in board.boxes.items():
            x, y, w, h = board.panel_box(box)
            right, bottom = x+w, y+h
            inside = [(l, t, r, b) for l, t, r, b in pieces
                      if x <= l < r <= right and y <= t < b <= bottom]
            placed += len(inside)
            # The caps and straight strips must meet along every side, even
            # when scaling rounds the widget and its trim in different ways.
            for side, start, end, spans in (
                ("top", x, right, [(l, r) for l, t, r, b in inside if t == y]),
                ("bottom", x, right, [(l, r) for l, t, r, b in inside if b == bottom]),
                ("left", y, bottom, [(t, b) for l, t, r, b in inside if l == x]),
                ("right", y, bottom, [(t, b) for l, t, r, b in inside if r == right]),
            ):
                covered = start
                for first, last in sorted(spans):
                    self.assertLessEqual(first, covered, (key, side, spans))
                    covered = max(covered, last)
                self.assertEqual(covered, end, (key, side, spans))
        self.assertEqual(placed, len(pieces), "Frame extends into the gap between widgets")

    def test_live_palette_repaints_widget_interiors_and_preserves_state(self):
        import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
        b = self.board
        self.app.game_timer_var.set("01:23:45")
        self.app.game_var.set("Test Hack")
        self.flush()
        geometry = dict(b.boxes)
        original_actions = set(b.actions)
        palette = {}
        for light in (True, False, True):
            palette.update(tracker.STREAM_DESK_LIGHT if light else tracker.STREAM_DESK_DARK)
            old_panels = list(b._images["surfaces"])
            b.apply_palette(palette, light)
            self.flush()
            self.assertEqual(b.cget("bg"), palette["window"])
            self.assertEqual(b.boxes, geometry)
            self.assertEqual(set(b.actions), original_actions)
            self.assertIn("01:23:45", self.text())
            for group in ("gameTitle", "musicBody", "run", "number0", "games"):
                fills = [b.itemcget(i, "fill") for i in b.find_withtag(group) if b.type(i) == "text"]
                self.assertIn(palette["text_strong"], fills, group)
            for key, old, new in zip(b.boxes, old_panels, b._images["surfaces"]):
                self.assertIsNot(old, new)
                rgb = b.tk.call(str(new), "get", 30, new.height()//2)
                self.assertEqual(sum(rgb)>420, light, key)
            self.assert_panel_frames()
        self.assertEqual(self.config, self.original)

    def test_frame_surrounds_every_panel_and_does_not_accumulate_on_refresh(self):
        board = self.board
        self.assert_panel_frames()
        self.config["star_road_layout"] = {"grid_columns": 24, "grid_step": 32, "cells": {}}
        # Star Road multiplies the requested scale by 1.22. Include an
        # exact 1:1 scale between the two fractional cases.
        for scale in (.75, 1/1.22, 1.25):
            with self.subTest(scale=scale):
                self.app.main_ui_scale = scale
                board.resize()
                ready = tk.BooleanVar(self.root)
                self.root.after(75, ready.set, True)
                self.root.wait_variable(ready)
                self.flush()
                self.assertIn("header", board.boxes)
                self.assert_panel_frames()
                tags = ("panel_edges", "corner_plates")
                counts = [len(board.find_withtag(tag)) for tag in tags]
                for tick in ("01:23", "01:24"):
                    self.app.game_timer_var.set(tick)
                    board.refresh()
                    self.flush()
                    self.assertEqual([len(board.find_withtag(tag)) for tag in tags], counts)

    def test_visible_gap_excludes_clicks_and_keeps_shared_grid_edges(self):
        b = self.board
        # Unedited dashboards already have space between cards.
        self.assertEqual(b.boxes["header"], b.panel_box(b.boxes["header"]))
        self.assertEqual(len(b.find_withtag("corner_plates")), len(b.boxes)*4)
        keys = list(MODE_TITLES)[:4]
        self.app._dashboard_game_modes = lambda: [
            (k[5:], MODE_TITLES[k], "time_capsule_icon.png", Mock()) for k in keys]
        self.app._game_mode_definitions = lambda: [
            (0, "Game mode", 0, 0, 0, 0, 0, k[5:]) for k in keys]
        self.config["star_road_layout"] = {
            "order": [*CARDS, *keys], "hidden": list(CARDS), "grid_columns": 24, "grid_step": 32,
            "cells": {k: [12*(i%2), 4*(i//2), 12, 4] for i, k in enumerate(keys)}}
        before = deepcopy(self.config)
        for scale in (.75, 1.25):
            self.app.main_ui_scale = scale
            b.resize()
            ready = tk.BooleanVar(self.root)
            self.root.after(75, ready.set, True)
            self.root.wait_variable(ready)
            self.flush()
            self.assert_panel_frames()
            panels = [b.panel_box(b.boxes[k]) for k in keys]
            x, y, w, h = b.boxes[keys[0]]
            self.assertEqual((x+w, y+h), b.boxes[keys[3]][:2])
            left, top, width, height = panels[0]
            self.assertEqual(panels[1][0]-left-width, 2*b.px(4))
            self.assertEqual(panels[2][1]-top-height, 2*b.px(4))
            for u, v in ((x+w, y+h//2), (x+w//2, y+h), (x+w, y+h)):
                self.assertIsNone(b._hit(SimpleNamespace(x=u, y=v)))
            plates = b.find_withtag("corner_plates")
            self.assertEqual(len(plates), 16)
            self.assertEqual(len({b.itemcget(i, "image") for i in plates}), 4)
            for key, (u, v, a, c) in zip(keys, panels):
                self.assertEqual(b.actions["shortcut_"+key][1], (u, v, u+a, v+c))
                trim = [b.bbox(i) for i in plates if u <= b.bbox(i)[0] < u+a and v <= b.bbox(i)[1] < v+c]
                self.assertEqual(len(trim), 4)
                self.assertTrue(all(r <= u+a and bottom <= v+c for _, _, r, bottom in trim))
        self.assertEqual(self.config, before)

    def test_game_mode_tiles_dispatch_only_the_clicked_action_and_disappear_on_removal(self):
        start = Mock()
        self.app._dashboard_game_modes = lambda: tuple(
            (str(i), f"Mode {i}", "time_capsule_icon.png", lambda n=i: start(n))
            for i in range(8)
        )
        self.assertNotIn("modes", self.board.boxes)
        for hidden in ([], ["modes"]):
            self.config["star_road_layout"] = {"order": list(CARDS), "hidden": hidden}
            self.board.resize()
            ready = tk.BooleanVar(self.root)
            self.root.after(70, ready.set, True)
            self.root.wait_variable(ready)
            self.flush()
            if hidden:
                self.assertFalse(any(key.startswith("mode_") for key in self.board.actions))
            else:
                for i in range(8):
                    start.reset_mock()
                    self.click(f"mode_{i}")
                    start.assert_called_once_with(i)

    def test_switching_to_layout_without_music_keeps_player_reachable(self):
        self.start_player("radio")
        self.app._show_smwcentral_spc_overlay = Mock()
        self.config["star_road_layout"] = {"hidden": ["music"]}
        self.board.resize()
        done = tk.BooleanVar(self.root)
        self.root.after(70, done.set, True)
        self.root.wait_variable(done)
        self.flush()
        self.assertNotIn("music", self.board.boxes)
        self.app._show_smwcentral_spc_overlay.assert_called_once_with()
        self.app._stop_smwcentral_webview_process.assert_not_called()

    def test_short_run_shows_four_icons_and_live_values_inside_the_card(self):
        a, board = self.app, self.board
        self.config["star_road_layout"] = {"split": 66, "heights": {"stats": 224}}
        a.game_timer_var.set("12:34:56")
        a.level_timer_var.set("01:23")
        a.total_death_counter_var.set("1492")
        a.death_counter_var.set("31")
        board.resize()
        ready = tk.BooleanVar(self.root)
        self.root.after(100, ready.set, True)
        self.root.wait_variable(ready)
        self.flush()
        self.assertTrue({"Game Time", "Level Time", "Game Deaths", "Level Deaths",
                         "12:34:56", "01:23", "1492", "31"} <= set(self.text()))
        items = [i for group in ("run", "number0", "number1", "number2", "number3")
                 for i in board.find_withtag(group) if board.type(i) in ("text", "image")]
        self.assertEqual(sum(board.type(i) == "image" for i in items), 4)
        x, y, width, height = board.boxes["stats"]
        for item in items:
            l, t, r, b = board.bbox(item)
            self.assertTrue(x <= l < r <= x+width and y <= t < b <= y+height)
        self.click("library")
        self.click("complete")
        a.open_game_library.assert_called_once()
        a.complete_in_spreadsheet.assert_called_once()

    def test_run_values_survive_mode_change_and_room_progress_replaces_exits(self):
        a = self.app
        a.game_var.set("Sample game")
        a.game_timer_var.set("1:23:45")
        a.level_timer_var.set("00:39")
        a.total_death_counter_var.set("135")
        a.death_counter_var.set("18")
        a.stream_dashboard_current_progress_label_var.set("Current exit")
        a.stream_dashboard_current_exit_var.set("36 / 96")
        a.stream_dashboard_progress_var.set("38%")
        self.flush()
        self.assertIn("Sample game", self.text())
        self.assertTrue(any("36 / 96" in s and "38%" in s for s in self.text()))
        a.stream_dashboard_progress_structure = "rooms"
        a.stream_dashboard_current_progress_label_var.set("Room number")
        a.stream_dashboard_current_exit_var.set("23")
        a.stream_dashboard_mode_var.set("Challenge")
        self.flush()
        self.assertIn("Room number", self.text())
        self.assertIn("23", self.text())
        self.assertFalse(any("38%" in s for s in self.text()))
        # A repainted tile must not cover its text when that particular value didn't change.
        board = self.board
        for value in ("1:23:45", "00:39", "135", "18"):
            item, = (i for i in board.find_all() if board.type(i) == "text"
                     and board.itemcget(i, "text") == value)
            x1, y1, x2, y2 = board.bbox(item)
            x, y = (x1+x2)//2, (y1+y2)//2
            self.assertEqual(board.find_overlapping(x, y, x+1, y+1)[-1], item, value)
        self.assertEqual(self.config, self.original)

    def test_both_game_lists_have_independent_rows_and_keep_legacy_positions(self):
        self.config["star_road_layout"] = {"order": [*CARDS, "recent"],
                                           "hidden": ["modes", "stats", "save", "header", "music"]}
        self.app.stream_dashboard_recent_title_vars[0].set("Last played")
        self.app.stream_dashboard_queue_title_vars[0].set("Queued game")
        self.board.resize()
        self.root.after(80, self.root.quit)
        self.root.mainloop()
        for legacy in (False, True):
            self.config["star_road_recent"] = legacy
            self.board.refresh()
            self.flush()
            for text in ("Up next", "Recently Played", "Last played", "Queued game"):
                self.assertIn(text, self.text())
            self.click("row0")
            self.app._open_dashboard_game_action.assert_called_with("recent" if legacy else "queue", 0)
            self.click("recent_row0")
            self.app._open_dashboard_game_action.assert_called_with("queue" if legacy else "recent", 0)
        self.app.stream_dashboard_queue_title_vars[0].set("Other game")
        self.flush()
        self.assertIn("Last played", self.text())
        self.assertNotIn("Queued game", self.text())
        self.assertIn("Other game", self.text())

    def test_queue_and_save_refresh_without_changing_classic_layout(self):
        a = self.app
        a.stream_dashboard_queue_title_vars[1].set("Forest")
        a.stream_dashboard_queue_difficulty_vars[1].set("Kaizo")
        a.mister_sram_dashboard_status_var.set("No save yet")
        self.flush()
        self.assertTrue({"Forest", "Kaizo", "No save yet"} <= set(self.text()))
        self.click("row1")
        a._open_dashboard_game_action.assert_called_once_with("queue", 1)
        a.stream_dashboard_queue_title_vars[1].set("Desert")
        a.mister_sram_dashboard_status_var.set("Saved after checkpoint")
        self.flush()
        self.assertTrue({"Desert", "Saved after checkpoint"} <= set(self.text()))
        self.assertFalse({"Forest", "No save yet"} & set(self.text()))
        self.assertEqual(self.config, self.original)
        a.game_timer_var.set("01:23")
        self.board.destroy()
        self.flush()
        for var in (a.game_timer_var, a.live_music.line, a.mister_sram_dashboard_status_var,
                    *a.stream_dashboard_queue_title_vars):
            self.assertFalse(var.trace_info())

    def test_save_badge_replaces_old_success_and_opens_details_in_both_themes(self):
        import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
        app, board = self.app, self.board
        app._show_localized_info = Mock()
        app._manual_mister_sram_save = Mock()
        app._mister_sram_saved_record = lambda: dict(
            saved_at="2026-01-01T13:00:00+00:00", verified_bytes=2048, live_verified_bytes=2048)
        warning = "Save manually. The live SRAM buffer is blank."
        for light, palette in ((True, tracker.STREAM_DESK_LIGHT), (False, tracker.STREAM_DESK_DARK)):
            board.apply_palette(palette, light)
            for tone, text, badge in (("green", "", "✓ Saved"), ("red", warning, "Save manually")):
                app._mister_dashboard_notice = (("console", "game"), text, tone)
                app.mister_sram_dashboard_status_var.set(text or "Last saved today at 10:00 AM.")
                self.flush()
                fills = [board.itemcget(i, "fill") for i in board.find_withtag("sram")
                         if board.type(i) == "polygon"]
                self.assertEqual(fills, [palette[tone], palette["purple"]] if tone == "red" else [palette[tone]])
                self.assertIn(badge, self.text())
                self.assertEqual("sram_save" in board.actions, tone == "red")
            self.assertNotIn("✓ Saved", self.text())
            app._show_localized_info.reset_mock()
            app._manual_mister_sram_save.reset_mock()
            self.click("sram_save")
            app._manual_mister_sram_save.assert_called_once_with()
            app._show_localized_info.assert_not_called()
            app._mister_manual_save_pending = True
            board.refresh()
            self.flush()
            self.assertIn("Saving…", self.text())
            self.assertIn("Save manually", self.text())
            self.assertNotIn("sram_save", board.actions)
            self.click("sram_details")
            app._show_localized_info.assert_called_with("MiSTer SRAM autosave", warning, parent=self.root)
            app._mister_manual_save_pending = False
            board.refresh()
            self.flush()
            self.assertIn("sram_save", board.actions)

"""Star Road view regression tests. No ROM, audio, network, or saved profile."""
import gc
import threading
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_star_theme as theme
import smw_star_shell as shell
from smw_star_menu import Popup, popup


class ThemeTests(unittest.TestCase):
    def test_menu_masters_cover_high_dpi_and_reuse_only_the_right_render(self):
        from smw_star_shell import _menu_master, _menu_scene
        base = tracker.bundled_resource_path()
        self.addCleanup(_menu_master.cache_clear)
        self.addCleanup(_menu_scene.cache_clear)
        for key, (name, _) in tracker.MENU_SCENES.items():
            with self.subTest(page=key):
                master = _menu_master(base, name)
                # Even a 200% automatic scale with 150% manual scaling
                # needs at most 570 physical pixels in height.
                self.assertGreaterEqual(master.height, 190 * 2 * 1.5)
                self.assertEqual(master.width * 168, master.height * 1350)
                for width, height in ((1440, 190), (3500, 380)):
                    dark = _menu_scene(base, name, width, height, "#102a44")
                    light = _menu_scene(base, name, width, height, "#e1edff")
                    self.assertEqual((width, height), dark.size)
                    self.assertEqual(light.size, dark.size)
                    self.assertIs(dark, _menu_scene(base, name, width, height, "#102a44"))
                    self.assertEqual(dark.getpixel((50, height // 2))[:3], (16, 42, 68))
                    self.assertEqual(light.getpixel((50, height // 2))[:3], (225, 237, 255))
                    self.assertEqual(dark.getpixel((width-60, height // 2)),
                                     light.getpixel((width-60, height // 2)))
        self.assertEqual(_menu_master.cache_info().currsize, 1)
        self.assertEqual(_menu_scene.cache_info().maxsize, len(tracker.MENU_SCENES))
        self.assertLessEqual(_menu_scene.cache_info().maxsize * shell._MAX_BANNER_PIXELS * 4, 64*1024*1024)

    def test_banner_preparation_is_optional(self):
        with patch.object(shell._banners, "start") as start:
            with patch.object(shell, "ImageTk", None):
                shell.prewarm_menu_banners(".", 1920, round, tracker.STREAM_DESK)
            shell.prewarm_menu_banners(".", 1, round, tracker.STREAM_DESK)
            shell.prewarm_menu_banners(".", 20000, round, tracker.STREAM_DESK)
            start.assert_not_called()

    def test_buttons_remain_readable_in_both_palettes(self):
        dark, light = tracker.STREAM_DESK_DARK, tracker.STREAM_DESK_LIGHT
        self.assertEqual(set(dark), set(light))
        for c in (dark, light):
            for source in (dark, light):
                for role in ("purple", "green", "blue", "red", "yellow", "surface_deep", "surface_alt"):
                    bg, hover = theme.action_colors(source[role], "", c, dark, light, tracker.THEME)
                    expected = c["window"] if c == dark and role in ("purple", "green", "blue", "yellow") else "#FFFFFF"
                    if role.startswith("surface") and c == light:
                        expected = dark["window"]
                    self.assertEqual(theme.button_ink(bg), expected, (role, bg))
                    self.assertEqual(theme.button_ink(hover), expected, (role, hover))


class ControlsTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.attributes("-alpha", 0)
        self.root.geometry("520x300+0+0")
        self.original = dict(tracker.STREAM_DESK)
        self.errors = []
        self.root.report_callback_exception = lambda _, error, tb: self.errors.append(error)

    def tearDown(self):
        tracker.STREAM_DESK.update(self.original)
        self.root.destroy()
        gc.collect()
        self.assertFalse(self.errors)

    def test_shared_wordmark_tracks_the_bar_and_protects_both_controls(self):
        from smw_star_road_art import _asset
        source = _asset(tracker.bundled_resource_path(), "banner_title_assets",
                        "smw_stream_tracker_logo")
        bar = tk.Frame(self.root, height=52)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        title = tk.Frame(bar, width=80, height=30)
        status = tk.Frame(bar, width=180, height=30)
        title.pack(side="left")
        status.pack(side="right")
        logo = tracker.top_bar_wordmark(bar, title, status, source, round)
        self.root.update()
        self.assertEqual(logo.winfo_height(), 44)
        self.assertLessEqual(abs(2*logo.winfo_x() + logo.winfo_width() - bar.winfo_width()), 1)
        status.configure(width=240)
        self.root.update()
        self.assertTrue(logo.winfo_ismapped())
        self.assertLess(logo.winfo_x() + logo.winfo_width(), status.winfo_x())
        title.configure(width=200)
        self.root.update()
        self.assertFalse(logo.winfo_ismapped())
        self.root.geometry("800x300")
        self.root.update()
        self.assertTrue(logo.winfo_ismapped())
        self.assertLessEqual(abs(2*logo.winfo_x() + logo.winfo_width() - bar.winfo_width()), 1)
        # Windows may deliver a final resize after the title has been destroyed.
        title.destroy()
        bar.event_generate("<Configure>")
        self.root.update()

    def test_child_banner_appears_at_first_idle_and_tracks_theme(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = self.root
        frame = app.in_app_banner_frame = tk.Frame(self.root, height=126)
        frame.pack(fill="x")
        frame.pack_propagate(False)
        app.in_app_banner_label = tk.Label(frame)
        app.in_app_banner_label.pack(fill="both", expand=True)
        frame.bind("<Configure>", app._queue_in_app_banner_resize)
        tracker.STREAM_DESK.update(tracker.STREAM_DESK_DARK)
        self.root.update()
        first = app.in_app_banner_photo
        self.assertEqual(first.width(), frame.winfo_width())
        self.assertEqual(first.height(), frame.winfo_height())
        tracker.STREAM_DESK.update(tracker.STREAM_DESK_LIGHT)
        app._render_in_app_banner()
        self.assertIsNot(first, app.in_app_banner_photo)
        self.assertEqual(app.in_app_banner_label.cget("bg"), tracker.STREAM_DESK["window"])

    def test_menu_artwork_and_wrapped_captions_survive_resize_and_close(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = self.root
        app._translate_ui_text = str
        app.main_ui_scale = .75
        caption = tk.StringVar(self.root, "11 tracked")
        self.assertEqual(set(tracker.MENU_SCENES), {
            "overview", "my_tracker", "platform_game_library", "game_modes", "smwcentral",
            "language", "music_identifier", "settings",
        })
        for key in tracker.MENU_SCENES:
            with self.subTest(page=key):
                banner = tracker.MenuBanner(self.root, app, tracker.bundled_resource_path(),
                                            tracker.STREAM_DESK, key, caption)
                if key == "my_tracker":
                    banner.add_action("Add hack", lambda: None, primary=True)
                    banner.add_action("Remove hack", lambda: None)
                for width in (1440, 622, 1080):
                    self.root.geometry(f"{width}x370+0+0")
                    caption.set("1850 en seguimiento   ·   645 completados   ·   250 en curso   ·   955 previstos")
                    self.root.update()
                    self.assertIsNotNone(banner._photo)
                    title = banner.find_withtag("copy")[0]
                    self.assertLessEqual(banner.bbox(title)[3], banner.bbox("caption")[1])
                    self.assertLessEqual(banner.bbox("caption")[3], banner._photo.height())
                    if key == "my_tracker":
                        self.assertLessEqual(banner.bbox("caption")[3], banner._actions.winfo_y())
                caption.set("0 tracked")
                banner.destroy()
                self.root.update()
                self.assertFalse(caption.trace_info())

    def test_prepared_artwork_reused_across_sections_and_theme_changes(self):
        app = SimpleNamespace(_ui_px=round, _translate_ui_text=str)
        base = tracker.bundled_resource_path()
        self.root.geometry("1440x370+0+0")
        self.root.update()
        self.addCleanup(shell._menu_scene.cache_clear)
        for palette in (tracker.STREAM_DESK_DARK, tracker.STREAM_DESK_LIGHT):
            shell.prewarm_menu_banners(base, self.root.winfo_width(), round, palette)
            worker = shell._banners.worker
            if worker is not None:
                worker.join(10)
                self.assertFalse(worker.is_alive())
            misses = shell._menu_scene.cache_info().misses
            for key in tracker.MENU_SCENES:
                banner = tracker.MenuBanner(self.root, app, base, palette, key, "Title")
                self.root.update()
                photo = banner._photo
                self.assertIsNotNone(photo)
                rgb = self.root.tk.call(str(photo), "get", 0, 0)
                self.assertEqual(tuple(map(int, rgb)), tuple(c//257 for c in self.root.winfo_rgb(palette["window"])))
                banner.destroy()
            self.assertEqual(shell._menu_scene.cache_info().misses, misses)

    def test_pending_art_cannot_block_navigation_or_replace_new_section(self):
        app = SimpleNamespace(_ui_px=round, _translate_ui_text=str)
        base = tracker.bundled_resource_path()
        blocked, resume = threading.Event(), threading.Event()
        def prepare(*args):
            if threading.current_thread() is not threading.main_thread():
                blocked.set()
                resume.wait(5)
            else:
                self.fail("Pillow work should stay on the background worker")
        self.root.geometry("1440x370+0+0")
        self.root.update()
        with patch.object(shell, "_menu_scene", side_effect=prepare):
            shell.prewarm_menu_banners(base, 1440, round, tracker.STREAM_DESK)
            worker = shell._banners.worker
            try:
                self.assertTrue(blocked.wait(2))
                banner = tracker.MenuBanner(self.root, app, base, tracker.STREAM_DESK, "overview", "Title")
                self.root.update()
                banner.set_page("settings", "New title")
                self.root.update()
                self.assertEqual(banner._scene, "settings")
                self.assertIsNotNone(banner._art_pending)
                self.assertTrue(banner.find_withtag("caption"))
                banner.destroy()
            finally:
                resume.set()
                worker.join(5)
            done = tk.BooleanVar(self.root)
            self.root.after(32, done.set, True)
            self.root.wait_variable(done)

    def test_popup_respects_tcl_owned_grab_and_focus(self):
        root = self.root
        menu = tk.Menu(root, tearoff=0)
        menu.add_command(label="Test")
        path = ".popdown"
        root.tk.call("listbox", path)
        root.tk.call("pack", path)
        root.update()
        root.tk.call("grab", "set", path)
        try:
            popup(menu, 0, 0, tracker.STREAM_DESK)
            self.assertEqual(str(root.tk.call("grab", "current", root)), path)
        finally:
            root.tk.call("grab", "release", path)
        view = Popup(menu, tracker.STREAM_DESK)
        root.tk.call("focus", "-force", path)
        root.update()
        view.dismiss_if_blurred()
        self.assertTrue(view.closed)
        self.assertEqual(str(root.tk.call("focus")), path)

    def test_popup_preserves_disabled_check_and_nested_command(self):
        calls = []
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="Disabled", state="disabled", command=lambda: calls.append("wrong"))
        m.add_separator()
        child = tk.Menu(m, tearoff=0)
        enabled = tk.BooleanVar(m, False)
        child.add_checkbutton(label="Switch", variable=enabled, command=lambda: calls.append(enabled.get()))
        m.add_cascade(label="Actions", menu=child)
        view = Popup(m, tracker.STREAM_DESK)
        view.bounds, view.pos = (0, 0, 800, 600), (755, 555)
        view.build()
        def key(name):
            view.key(SimpleNamespace(keysym=name, state=0, char=""))
        key("Down")
        self.assertEqual(view.index, 2)
        key("Right")
        self.assertEqual(view.menu, child)
        key("Left")
        self.assertEqual(view.index, 2)
        key("Right")
        key("End")
        key("Return")
        self.assertEqual(calls, [True])
        self.assertTrue(view.closed)
        self.assertTrue(m.winfo_exists())

    def test_radio_and_song_transport_hit_regions_survive_theme_changes(self):
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        canvas = tk.Canvas(self.root, width=460, height=226)
        canvas.pack()
        self.root.update()
        app.smwcentral_spc_native_widgets = {"canvas":canvas}
        app.smwcentral_spc_native_state = dict(title="Sample", progress=.4, volume=45, loop=True)
        for mode in ("light", "dark"):
            app._activate_stream_desk_palette(mode)
            for source in ("song", "radio"):
                app.smwcentral_spc_native_state["player_mode"] = source
                for collapsed in (True, False):
                    app.smwcentral_spc_native_collapsed = collapsed
                    app._draw_smwcentral_native_spc_player()
                    regions = app.smwcentral_spc_native_widgets["regions"]
                    self.assertIn("progress", regions)
                    self.assertTrue(canvas.find_all())
                    if collapsed:
                        # Only change the pixels in the title strip on a tick.
                        original_items = canvas.find_all()
                        app.smwcentral_spc_native_widgets["marquee_paint"]()
                        self.assertEqual(canvas.find_all(), original_items)
                    else:
                        self.assertNotIn("marquee_paint", app.smwcentral_spc_native_widgets)
                        self.assertTrue({"play", "restart", "loop", "volume"}.issubset(regions))
                        self.assertEqual("next" in regions, source == "radio")

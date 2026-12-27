"""Star Road view regression tests. No ROM, audio, network, or saved profile."""
import gc
from types import SimpleNamespace
import tkinter as tk
import unittest

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_star_theme as theme
from smw_star_menu import Popup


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
        self.assertLessEqual(_menu_scene.cache_info().currsize, 3)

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
                    if not collapsed:
                        self.assertTrue({"play", "restart", "loop", "volume"}.issubset(regions))
                        self.assertEqual("next" in regions, source == "radio")

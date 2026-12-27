"""Exercise Settings search with real Tk controls and no tracker profile."""
import tkinter as tk
import unittest
from unittest.mock import Mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class SettingsSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as error:
            raise unittest.SkipTest(f"Tk display unavailable: {error}") from error
        cls.addClassCleanup(cls.root.destroy)
        cls.root.attributes("-alpha", 0)
        cls.root.geometry("350x255+0+0")

    def setUp(self):
        app = object.__new__(tracker.TrackerApp)
        app.main_ui_scale = 1.0
        app._active_language_code = lambda: "en"
        self.navigate = Mock()
        self.form = tk.Frame(self.root)
        self.addCleanup(self.form.destroy)
        self.form.pack(fill="both", expand=True)
        area = tk.Frame(self.form)
        self.draft = tk.Entry(area)
        self.draft.pack()
        self.draft.insert(0, "unsaved scene")
        self.banner = tracker.MenuBanner(
            self.form, app, tracker.bundled_resource_path(), tracker.STREAM_DESK,
            "settings", "Search settings or browse by section",
        )
        self.search = self.banner.add_control(tracker._SettingsSearch, area, app, self.navigate)
        area.pack(fill="both", expand=True)
        self.search.add_pages(("Platform", "Dashboard", "Music", "Streamer.bot", "Elgato", "Timers"))
        self.search.add("Platform", "Automatically save MiSTer SRAM", "checkpoint")
        self.root.update()

    def results(self, query):
        self.search.query.set(query)
        self.root.update_idletasks()
        return self.search.matches

    def test_search_moves_below_art_without_losing_query(self):
        self.addCleanup(self.root.geometry, self.root.geometry())
        self.results("audio")
        for width, inline in ((1440, True), (640, False), (1440, True)):
            with self.subTest(width=width):
                self.root.geometry(f"{width}x450+0+0")
                self.root.update()
                row = self.search.master
                scene_bottom = self.banner.bbox("scene")[3]
                self.assertEqual(row.winfo_y() < scene_bottom, inline)
                self.assertLessEqual(row.winfo_y() + row.winfo_height(), self.banner.winfo_height())
                self.assertLessEqual(row.winfo_x() + row.winfo_width(), self.banner.winfo_width())
                self.assertGreater(self.search.entry.winfo_width(), 100)
                self.assertTrue(self.search.entry.winfo_ismapped())
                self.assertEqual(self.search.query.get(), "audio")
                self.assertTrue(self.search.results.winfo_ismapped())

    def test_keywords_rank_captions_and_sections_before_indirect_matches(self):
        for query, expected in (
            ("sRaM", ("Platform", "Automatically save MiSTer SRAM")),
            ("Twitch", ("Music", "Game Music & Twitch")),
            ("audio", ("Music", "Audio source")),
            ("Music Identifier & Radio", ("Music", "Music")),
            ("Use for Game Audio", ("Music", "Use for Game Audio")),
            ("SMW Central Radio", ("Music", "Play SMW Central Radio")),
            ("share new game matches", ("Streamer.bot", "Game Music & Twitch")),
            ("streamerbot", ("Streamer.bot", "Streamer.bot")),
            ("Twitch cost", ("Streamer.bot", "Reward cost (channel points)")),
            ("dashboard", ("Dashboard", "Dashboard")),
            ("customize dashboard", ("Dashboard", "Customize dashboard")),
            ("dashboard panels", ("Dashboard", "Customize dashboard")),
            ("session timeline", ("Dashboard", "Customize dashboard")),
            ("current run", ("Dashboard", "Customize dashboard")),
            ("up next", ("Dashboard", "Customize dashboard")),
            ("recently played", ("Dashboard", "Customize dashboard")),
            ("show dashboard banner", ("Dashboard", "Customize dashboard")),
            ("reset layout", ("Dashboard", "Customize dashboard")),
            ("resize widgets", ("Dashboard", "Customize dashboard")),
            ("compact mode", ("Dashboard", "Start in Compact Mode")),
            ("UI scale", ("Dashboard", "UI scale")),
            ("live split", ("Timers", "Game LiveSplit port:")),
        ):
            with self.subTest(query=query):
                self.assertEqual(self.results(query)[0], expected)
        self.navigate.assert_not_called()

    def test_music_uses_its_own_banner_and_keeps_settings_search(self):
        for page, title in (("music_identifier", "Music Identifier & Radio"), ("settings", "Settings")):
            self.banner.set_page(page, "Settings section")
            self.root.update()
            self.assertEqual(self.banner._title, title)
            self.assertIsNotNone(self.banner._photo)
            self.assertTrue(self.search.entry.winfo_ismapped())
            self.assertEqual(self.results("music")[0], ("Music", "Music"))

    def test_keyboard_selection_scrolls_and_preserves_unsaved_text(self):
        matches = self.results("streamer.bot")
        last = matches[-1]
        self.assertTrue(self.search.results.bar.winfo_ismapped())
        self.search._move(-1)
        self.root.update_idletasks()
        self.assertEqual(self.search.results.canvas.yview()[1], 1.0)
        self.search._choose(self.search.selected)
        self.navigate.assert_called_once_with(*last)
        self.assertEqual(self.draft.get(), "unsaved scene")
        self.assertEqual(self.search.query.get(), "")
        self.assertFalse(self.search.results.winfo_ismapped())

    def test_no_results_clear_and_click(self):
        self.assertEqual(self.results("unsaved scene"), [])
        notice, = self.search.results.form.winfo_children()
        self.assertEqual(notice.cget("text"), "No matching settings")
        self.search._choose(0)
        self.navigate.assert_not_called()
        clear, = self.search.grid_slaves(row=0, column=2)
        clear.invoke()
        self.assertFalse(self.search.results.winfo_ismapped())
        self.results("sram")
        self.search.rows[0].event_generate("<Button-1>")
        self.navigate.assert_called_once_with("Platform", "Automatically save MiSTer SRAM")

    def test_translated_and_english_captions_match_without_accents(self):
        self.search.translations = {"Recent": "Récemment"}
        self.search.add("Dashboard", "Recent")
        for query in ("recemment", "recent"):
            self.assertEqual(self.results(query)[0], ("Dashboard", "Recent"))
            self.assertIn("Récemment", self.search.rows[0].cget("text"))

    def test_shortcut_is_scoped_to_search_lifetime(self):
        self.results("audio")
        self.assertTrue(self.root.bind("<Control-f>"))
        self.search._focus_search(None)
        self.assertTrue(self.search.entry.selection_present())
        self.form.destroy()
        self.assertFalse(self.root.bind("<Control-f>"))


if __name__ == "__main__":
    unittest.main()

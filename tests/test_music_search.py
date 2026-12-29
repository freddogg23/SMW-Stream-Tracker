"""Only synthetic metadata. Never access the network, player or clipboard."""

import gzip
import json
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from types import SimpleNamespace
from unittest import TestCase, SkipTest, mock

from smw_game_music import load_catalog, details_url, PreviewCatalog
import smw_music_search as music
from smw_music_queue import MusicQueue
import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


def catalog():
    key = "a" * 64
    tracks = [
        [[key], "21", "Café Quest - Castle", "Tester", "Castle_1.spc"],
        [[key], "24", "Racing - Finish", "Helper", "Win.spc"],
        [[], "25", "Other - Sea", "Tester", "water.spc"],
        [[key], "213&invalid", "Ignore", "Other", "skip.spc"],
    ]
    return load_catalog(gzip.compress(json.dumps(dict(schema=1, tracks=tracks)).encode()))


class TestCatalog(TestCase):
    def test_ambiguous_tracks_are_searchable_without_affecting_recognition(self):
        source = PreviewCatalog(catalog())
        self.assertIsNone(source["a" * 64])
        index = music.build_index(source)
        self.assertEqual(len(index), 3)
        for text, sid in (("cafe TESTER", "21"), ("Castle_1.spc", "21"),
                          ("HELPer", "24"), ("#24", "24"), ("water", "25")):
            results, count = music.search(index, text)
            self.assertEqual((results[0].sid, count), (sid, 1))
        self.assertEqual(music.search(index, "missing"), ([], 0))

    def test_bounded_exact_ids_first_and_duplicate_keys_collapsed(self):
        source = {i: dict(title=f"A 28 {i}", submission_id=str(i)) for i in range(1, 303)}
        source[0] = source[1]
        source[400] = dict(title="bad", submission_id="28&bad")
        source[401] = None
        results, count = music.search(music.build_index(source), "28", 10)
        self.assertEqual((len(results), count, results[0].sid), (10, 302, "28"))

    def test_cache_reused_then_superseded_by_live_metadata(self):
        game = SimpleNamespace(catalog={}, _download=mock.Mock(return_value=(catalog(), "")))
        app = SimpleNamespace(live_music=SimpleNamespace(game=game))
        request = music._request_index(app)
        self.assertEqual(len(request.result(2)), 3)
        self.assertIs(request, music._request_index(app))
        game.catalog = {"x": dict(title="New", submission_id="100")}
        self.assertEqual(music._request_index(app).result(2)[0].sid, "100")
        game._download.assert_called_once_with()


class TestSearchDialog(TestCase):
    def setUp(self):
        try:
            self.root = root = tk.Tk()
        except tk.TclError as exc:
            raise SkipTest("Requires a Tk display") from exc
        root.attributes("-alpha", 0)
        self.addCleanup(root.destroy)
        self.addCleanup(root.update_idletasks)
        self.errors = []
        root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        root.geometry("620x490+0+0")
        self.app = app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = root
        app._music_queue = MusicQueue(app, self.enterContext(TemporaryDirectory()))
        app._ui_px = round
        app._translate_ui_text = str
        app.appearance_var = tk.StringVar(root, "dark")
        app._stream_action_button_icon = lambda *_: None
        def dialog(parent):
            win = tk.Toplevel(parent)
            win.attributes("-alpha", 0)
            return win
        app._create_tracker_dialog = dialog
        app._size_dialog_for_ui = lambda win, *_: win.geometry("570x460+0+0")
        app._open_smwcentral_music_player = mock.Mock()
        app._open_smwcentral_webview = mock.Mock()
        self.game = SimpleNamespace(catalog=catalog(), _download=mock.Mock())
        app.live_music = SimpleNamespace(game=self.game)

    def settle(self, dialog):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            self.root.update()
            if not dialog.pending:
                break
            time.sleep(.01)
        self.assertFalse(self.errors)
        self.assertIsNone(dialog.pending)

    def test_dialog_and_user_actions(self):
        self.game.catalog.search_tracks[0]["submission_url"] = "https://invalid.example"
        self.app._open_music_search()
        dialog = self.app._music_search
        self.app._open_music_search()
        self.assertIs(dialog, self.app._music_search)
        self.settle(dialog)
        for button in dialog.actions:
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_x() + button.winfo_width(), button.master.winfo_width())
        dialog.query.set("none")
        self.settle(dialog)
        self.assertEqual(dialog.status["text"], "No songs found.")
        dialog.actions[2].invoke()
        self.app._open_smwcentral_music_player.assert_not_called()
        dialog.query.set("helper")
        dialog.query.set("cafe")
        self.settle(dialog)
        dialog.window.clipboard_clear = mock.Mock()
        dialog.window.clipboard_append = mock.Mock()
        dialog.actions[0].invoke()
        dialog.window.clipboard_append.assert_called_once_with(details_url("21"))
        dialog.actions[2].invoke()
        self.app._open_smwcentral_music_player.assert_called_once_with(details_url("21"), inline=False)
        self.assertIsNone(self.app._music_search)
        self.game._download.assert_not_called()

    def test_widget_search_reuses_query_and_obeys_the_latest_playback_destination(self):
        for first in (False, True):
            self.app._open_music_search(inline=first)
            dialog = self.app._music_search
            dialog.query.set("helper")
            self.settle(dialog)
            self.app._open_music_search(inline=not first)
            self.assertIs(self.app._music_search, dialog)
            self.assertEqual(dialog.query.get(), "helper")
            self.app._open_smwcentral_music_player.assert_not_called()
            dialog.actions[2].invoke()
            self.app._open_smwcentral_music_player.assert_called_once_with(details_url("24"), inline=not first)
            self.app._open_smwcentral_music_player.reset_mock()
            self.assertIsNone(self.app._music_search)
        self.game._download.assert_not_called()

    def test_multiple_results_save_reload_and_play_in_widget_even_from_settings(self):
        app = self.app
        app._open_music_search()
        dialog = app._music_search
        self.settle(dialog)
        dialog.tree.selection_set("0", "2")
        self.settle(dialog)
        self.assertFalse(dialog.actions[2]._is_enabled())
        dialog.enqueue.invoke()
        self.settle(dialog)
        app._open_smwcentral_music_player.assert_not_called()
        self.assertEqual([song["submission_id"] for song in dialog.queue.tracks], ["21", "24"])
        dialog.queue_tab.invoke()
        self.settle(dialog)
        page = dialog.queue_page
        page.name.set("Morning")
        page.save_button.invoke()
        self.settle(dialog)
        dialog.window.destroy()
        app._music_queue = MusicQueue(app, dialog.queue.store.path.parent)
        app._open_music_search(show_queue=True)
        dialog = app._music_search
        self.settle(dialog)
        self.assertFalse(hasattr(dialog, "request"))
        self.assertEqual(dialog.window.title(), "Playlists")
        page = dialog.queue_page
        page.name.set("Morning")
        page.load_button.invoke()
        self.settle(dialog)
        self.assertEqual(len(dialog.queue.tracks), 2)
        app.smwcentral_webview_process = object()
        app.smwcentral_spc_overlay_mode = "spc_player"
        app.smwcentral_spc_overlay_target_url = details_url("21")
        with mock.patch.object(dialog.queue, "play", wraps=dialog.queue.play) as play:
            page.play_button.invoke()
            play.assert_called_once_with(None)
        self.settle(dialog)
        self.assertIsNone(app._music_search)
        app._open_smwcentral_music_player.assert_called_once_with(details_url("21"), inline=True, queued=True)

    def test_add_to_loaded_playlist_and_report_duplicates(self):
        app = self.app
        app._ask_localized_yes_no = mock.Mock(return_value=True)
        queue = app._music_queue
        queue.store.save("Morning", [self.game.catalog.search_tracks[0]])
        app._open_music_search(inline=True, show_queue=True)
        dialog = app._music_search
        self.settle(dialog)
        self.assertEqual(dialog.window.title(), "Playlists")
        self.assertFalse(hasattr(dialog, "request"))
        page = dialog.queue_page
        page.picker.current(0)
        page.load_button.invoke()
        dialog.search_tab.invoke()
        self.settle(dialog)
        self.assertEqual(dialog.window.title(), "Search Music")
        self.assertEqual(dialog.enqueue.cget("text"), "Add to Playlist")
        dialog.tree.selection_set("0", "1")
        self.settle(dialog)
        dialog.enqueue.invoke()
        self.settle(dialog)
        self.assertIn("Added 1. Skipped 1", dialog.status.cget("text"))
        self.assertEqual(dialog.queue_tab.cget("text"), "Playlists (2)")
        dialog.enqueue.invoke()
        self.settle(dialog)
        self.assertIn("Nothing added", dialog.status.cget("text"))
        self.assertEqual([track["submission_id"] for track in queue.tracks], ["21", "25"])
        self.assertEqual(len(queue.store.load("Morning")), 1)
        app._open_music_search(inline=True, show_queue=True)
        self.settle(dialog)
        self.assertIs(app._music_search, dialog)
        self.assertEqual(dialog.window.title(), "Playlists")
        self.assertEqual(page.picker.get(), "Morning")
        page.save_button.invoke()
        self.settle(dialog)
        app._ask_localized_yes_no.assert_called_once()
        self.assertEqual(queue.store.load("Morning"), queue.tracks)
        app._open_smwcentral_music_player.assert_not_called()
        self.game._download.assert_not_called()

    def test_load_retry_light_and_view(self):
        self.game.catalog = {}
        self.game._download.side_effect = [OSError("offline"), (catalog(), "")]
        music.show(self.app, tracker.STREAM_DESK_LIGHT)
        dialog = self.app._music_search
        self.settle(dialog)
        self.assertTrue(dialog.retry.winfo_ismapped())
        dialog.query.set("finish")
        dialog.retry.invoke()
        self.settle(dialog)
        dialog.actions[1].invoke()
        self.app._open_smwcentral_webview.assert_called_once_with(details_url("24"), mode="browse")
        self.app._open_smwcentral_music_player.assert_not_called()

"""Music visuals driven by deterministic envelope samples, without audio or network."""
from pathlib import Path
from types import SimpleNamespace
import time
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops

from smw_music_visuals import COVER_RETRY_SECONDS, CoverRequests, Envelope, MusicVisuals, playing_game
from smw_star_road_art import PictureDisc


class CoverTests(unittest.TestCase):
    def test_art_turns_clockwise_within_a_stable_circular_rim(self):
        cover = Image.new("RGB", (120, 120), "blue")
        cover.paste("red", (0, 0, 120, 49))
        disc = PictureDisc(None, 120, cover)
        first, quarter = disc.frame(0), disc.frame(90)
        self.assertEqual(first.size, (120, 120))
        self.assertEqual(first.getpixel((0, 0))[3], 0)
        self.assertEqual(first.getpixel((60, 30)), (255, 0, 0, 255))
        self.assertEqual(quarter.getpixel((60, 30)), (0, 0, 255, 255))
        self.assertEqual(quarter.getpixel((90, 60)), (255, 0, 0, 255))
        self.assertEqual(first.getpixel((60, 4)), quarter.getpixel((60, 4)))
        for angle in (7.6, 64.3, 147.7, 267.1, 342.8):
            self.assertEqual(first.getchannel("A").tobytes(), disc.frame(angle).getchannel("A").tobytes())
        self.assertEqual(first.tobytes(), disc.frame(360).tobytes())

    def test_supplied_fallback_turns_too(self):
        base = Path(__file__).resolve().parents[1]
        disc = PictureDisc(base, 120)
        with Image.open(base / "app_assets" / "music_sleeve.png") as sleeve:
            self.assertEqual(disc.frame(0).tobytes(), PictureDisc(base, 120, sleeve).frame(0).tobytes())
        diff = ImageChops.difference(disc.frame(0).convert("RGB"), disc.frame(90).convert("RGB"))
        self.assertIsNotNone(diff.crop((30, 30, 90, 90)).getbbox())

    def test_stale_results_and_queued_skips_do_not_replace_new_track(self):
        started, release = threading.Event(), threading.Event()
        calls = []

        def load(folder, name):
            calls.append(name)
            if name == "First":
                started.set()
                release.wait(2)
            return name + " cover"

        with patch("smw_music_visuals.load_cover", load):
            requests = CoverRequests(Path("."))
            requests.select("First")
            self.assertTrue(started.wait(2))
            requests.select("Skipped")
            requests.select("Last")
            release.set()
            end = time.monotonic() + 2
            while requests.busy and time.monotonic() < end:
                time.sleep(.005)
            self.assertEqual(requests.poll(), ("Last", "Last cover"))
            self.assertEqual(calls, ["First", "Last"])
            self.assertIsNone(requests.poll())

    def test_radio_never_borrows_the_in_game_art(self):
        state = dict(ready=True, title="Wind Scene")
        app = SimpleNamespace(smwcentral_spc_native_state=state, smwcentral_spc_overlay_mode="radio",
                              smwcentral_spc_overlay_target_url="link")
        game = {"title": "DKC - Title Screen"}
        self.assertEqual(playing_game(app, game, "link", True), "")
        state["title"] = "Chrono Trigger - Wind Scene"
        self.assertEqual(playing_game(app, game, "link", True), "Chrono Trigger")
        state["verification_required"] = True
        self.assertEqual(playing_game(app, game, "link", True), "")
        app.smwcentral_spc_overlay_mode = "spc_player"
        state.update(ready=True, title="Title Screen", verification_required=False)
        self.assertEqual(playing_game(app, game, "link", True), "Donkey Kong Country")
        self.assertEqual(playing_game(app, game, "other", True), "")


class AnimationTests(unittest.TestCase):
    @patch("smw_music_visuals.time")
    def test_recheck_failed_cover_while_same_song_keeps_playing(self, clock):
        board, requests = Mock(), Mock()
        board.winfo_ismapped.return_value = True
        view = MusicVisuals(board, None, Mock())
        view.requests = requests
        view.playing = view.pending = True
        view.game = "Example"
        artwork = Image.new("RGB", (100, 100), "blue")
        requests.poll.side_effect = [("Example", None), ("Example", artwork)]
        clock.monotonic.return_value = 20
        view._tick()
        clock.monotonic.return_value += COVER_RETRY_SECONDS-1
        view._tick()
        requests.select.assert_not_called()
        clock.monotonic.return_value += 1
        view._tick()
        requests.select.assert_called_once_with("Example")
        view._tick()
        self.assertIs(view.cover, artwork)
        self.assertIsNone(view.cover_retry)

    @patch("smw_music_visuals.time")
    def test_record_turns_once_in_2_4_seconds_and_holds_when_paused(self, clock):
        for fps in (20, 50):
            with self.subTest(fps=fps):
                board, disc, photo = Mock(), Mock(), Mock()
                board.winfo_ismapped.return_value = True
                view = MusicVisuals(board, None, meter=Mock())
                view.record = disc, photo
                state = dict(ready=True, playing=True, title="Song")
                app = SimpleNamespace(smwcentral_spc_native_state=state,
                                      smwcentral_spc_overlay_target_url="track")
                clock.monotonic.return_value = 100.
                view.select(app, {}, "", True, True, False)
                for frame in range(1, 3*fps+1):
                    clock.monotonic.return_value = 100. + frame/fps
                    view._tick()
                    # A quarter turn at 0.6 s, then a full turn later at 3 s.
                    if frame in (round(.6*fps), 3*fps):
                        self.assertAlmostEqual(disc.frame.call_args.args[0], 90.)

                state["playing"] = False
                view.select(app, {}, "", True, True, False)
                photo.paste.reset_mock()
                clock.monotonic.return_value = 107.
                view._tick()
                self.assertAlmostEqual(view.phase, 90.)
                photo.paste.assert_not_called()
                state["playing"] = True
                clock.monotonic.return_value = 110.
                view.select(app, {}, "", True, True, False)
                clock.monotonic.return_value = 110.04
                view._tick()
                self.assertAlmostEqual(view.phase, 96.)
                view.close()

    def test_silence_and_quiet_attacks(self):
        e = Envelope()
        self.assertFalse(e.sample(0.))
        for i in range(40):
            e.sample(.015)
        e.sample(.029)
        self.assertGreater(e.history[0], e.history[1])
        self.assertLessEqual(max(e.history), 1)
        for i in range(e.history.maxlen):
            e.sample(0.)
        self.assertEqual(max(e.history), 0)
        self.assertFalse(e.sample(0.))

    def test_meter_follows_player_or_game_and_no_canvas_items_accumulate(self):
        board, meter = Mock(), Mock()
        board.px.side_effect = round
        board.winfo_ismapped.return_value = True
        app = SimpleNamespace(smwcentral_spc_native_state=dict(ready=True, playing=True, title="Song"),
                              smwcentral_webview_process=SimpleNamespace(pid=13),
                              smwcentral_spc_overlay_target_url="track",
                              config={"streamerbot_song_reward_audio_source":"application|game.exe"},
                              live_music=SimpleNamespace(state={"slot": 1}))
        v = MusicVisuals(board, None, meter)
        v.select(app, {}, "", False, True, False)
        meter.select.assert_called_with(player_pid=0, source="application|game.exe")
        v.wave(4, 950, 100, 22)
        count = board.create_line.call_count
        disc, photo = PictureDisc(None, 100, Image.new("RGB", (100, 100))), Mock()
        v.record = disc, photo
        meter.read.return_value = .45
        v._tick()
        self.assertGreater(v.envelope.history[0], 0)
        self.assertGreater(v.phase, 0)
        photo.paste.assert_called_once()
        v.select(app, {}, "", True, True, False)
        meter.select.assert_called_with(player_pid=13, source="")
        self.assertEqual(max(v.envelope.history), 0)
        v._tick()
        self.assertEqual(board.create_line.call_count, count)
        self.assertTrue(v.playing)
        app.smwcentral_spc_native_state["playing"] = False
        v.select(app, {}, "", True, True, False)
        meter.select.assert_called_with(player_pid=0, source="")
        phase = v.phase
        v._tick()
        self.assertEqual(v.phase, phase)
        self.assertIsNone(v.job)
        app.smwcentral_spc_native_state["playing"] = True
        v.select(app, {}, "", True, True, False)
        v.hide()
        self.assertIsNone(v.job)
        meter.select.assert_called_with()
        board.after_cancel.assert_called()
        v.close()
        meter.close.assert_called_once()
        self.assertIsNone(v.record)

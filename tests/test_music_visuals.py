"""Music visuals driven by deterministic envelope samples, without audio or network."""
from pathlib import Path
from types import SimpleNamespace
import time
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops

from smw_music_visuals import (LEVEL_SECONDS, FRAME_SECONDS, COVER_RETRY_SECONDS,
                               CoverRequests, Envelope, MusicVisuals, playing_game)
from smw_star_road_art import PictureDisc


class CoverTests(unittest.TestCase):
    def test_redrawing_just_the_label_keeps_the_full_record_identical(self):
        for size in (35, 120, 327):
            disc = PictureDisc(None, size, Image.new("RGB", (70, 90), "gold"))
            for angle in (0., 84.7, 197.2):
                composite = disc.vinyl.copy()
                label = disc.frame(angle, label_only=True)
                self.assertLess(label.width, size)
                composite.paste(label, (disc.edge, disc.edge))
                self.assertEqual(composite.tobytes(), disc.frame(angle).tobytes())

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
        for fps in (20, 50, 120):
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
                self.assertEqual(board.after.call_args.args[0], 8)
                for frame in range(1, 3*fps+1):
                    clock.monotonic.return_value = 100. + frame/fps
                    view._tick()
                    # A quarter turn at 0.6 s, then a full turn later at 3 s.
                    if frame in (round(.6*fps), 3*fps):
                        self.assertAlmostEqual(disc.frame.call_args.args[0], 90.)
                self.assertEqual(photo.paste.call_count, 3*fps)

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

    @patch("smw_music_visuals.time")
    def test_disc_and_wave_update_together_even_when_artwork_arrives(self, clock):
        view = MusicVisuals(Mock(), None, Mock())
        view.playing = view.monitoring = view.pending = True
        view.requests = Mock()
        view.requests.poll.return_value = ("Game", Image.new("RGB", (64, 64), "blue"))
        view.game = "Game"
        photo = Mock()
        view.record = Mock(size=64), photo
        view.meter.read_samples.side_effect = lambda now: [(now, .3)]
        view._paint_wave = Mock()
        view.last_tick = 10.
        for n in range(1, 121):
            clock.monotonic.return_value = 10. + n/120
            view._tick()
            self.assertEqual(photo.paste.call_count, n)
            self.assertEqual(view._paint_wave.call_count, n)
        self.assertAlmostEqual(view.phase, 150.)
        # A late cover can still replace the label once on a paused record.
        view.playing = view.monitoring = False
        view.pending = True
        clock.monotonic.return_value += 1.
        view._tick()
        self.assertEqual(photo.paste.call_count, 121)
        self.assertAlmostEqual(view.phase, 150.)
        self.assertIsNone(view.job)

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

    def test_transients_have_headroom_at_different_volumes_and_fade_smoothly(self):
        for peak in (.012, .2, .75):
            envelope = Envelope()
            for _ in range(180):
                envelope.sample(peak, FRAME_SECONDS)
            steady = envelope.history[0]
            self.assertLess(steady, .4)
            envelope.sample(peak*1.25, FRAME_SECONDS)
            beat = envelope.history[0]
            self.assertGreater(beat, steady+.2)
            self.assertLessEqual(beat, 1)
            for _ in range(6):
                previous = envelope.history[0]
                envelope.sample(0, FRAME_SECONDS)
                self.assertTrue(previous*.7 < envelope.history[0] < previous)
            envelope.sample(0, .5)
            self.assertEqual(max(envelope.history), 0.)

    def test_meter_timestamps_survive_irregular_frame_intervals(self):
        for delays in ([FRAME_SECONDS]*24, [LEVEL_SECONDS]*6, [.012, .045, .092, .051]):
            e = Envelope()
            e.sample(.8, LEVEL_SECONDS)
            original = e.history[0]
            for elapsed in delays:
                e.sample(0., elapsed)
            self.assertAlmostEqual(e.clock-e.times[-2], .2)
            self.assertEqual(e.history[-2], original)
            e.sample(0., FRAME_SECONDS)
            self.assertAlmostEqual(e.clock-e.times[-2], .2+FRAME_SECONDS)
            self.assertLess(e.history[0], original)

    @patch("smw_music_visuals.time")
    def test_animation_accounts_for_time_spent_rendering_and_skips_missed_frames(self, clock):
        board = Mock()
        v = MusicVisuals(board, None, meter=Mock())
        v.monitoring = True
        clock.monotonic.return_value = 1.
        v._schedule()
        self.assertEqual(FRAME_SECONDS, 1/120)
        self.assertEqual(board.after.call_args.args[0], 8)
        v.job = None
        clock.monotonic.return_value += FRAME_SECONDS+.005
        v._schedule()
        self.assertEqual(board.after.call_args.args[0], 3)
        v.job = None
        clock.monotonic.return_value = v.next_frame+FRAME_SECONDS+.001
        v._schedule()
        self.assertEqual(board.after.call_args.args[0], 1)
        v.job = None
        clock.monotonic.return_value += .7
        v._schedule()
        self.assertEqual(board.after.call_args.args[0], 8)
        v.hide()
        self.assertIsNone(v.next_frame)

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
        board._image.assert_called_once()
        strip = board._image.return_value
        disc, photo = PictureDisc(None, 100, Image.new("RGB", (100, 100))), Mock()
        v.record = disc, photo
        meter.read_samples.side_effect = lambda now: [(now, .45)]
        v._tick()
        self.assertGreater(v.envelope.history[0], 0)
        self.assertGreater(v.phase, 0)
        photo.paste.assert_called_once()
        v.select(app, {}, "", True, True, False)
        meter.select.assert_called_with(player_pid=13, source="")
        self.assertEqual(max(v.envelope.history), 0)
        v._tick()
        board._image.assert_called_once()
        self.assertGreaterEqual(strip.paste.call_count, 2)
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

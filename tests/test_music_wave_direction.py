"""Inspect the filled waveform without playing or recording audio."""
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from smw_music_visuals import Envelope, FRAME_SECONDS, MusicVisuals, Waveform


class WaveDirectionTests(unittest.TestCase):
    def test_high_dpi_does_not_stretch_repeated_mixer_peaks_into_steps(self):
        envelope = Envelope()
        for value in (.14, .5, .12):
            for _ in range(6):  # 50 ms meter hold, 120 Hz display
                envelope.sample(value, FRAME_SECONDS)
        self.assertEqual(len(envelope.history), 4)  # initial silence, three readings
        self.assertAlmostEqual(envelope.clock, .15)
        for zoom in (1, 2):
            wave = Waveform(2027, 138, lambda n: round(n*zoom), False)
            points = wave._outline(envelope, 0)
            distance = (points[2][0]-points[1][0])/wave.scale
            self.assertGreater(distance, 6)
            self.assertLess(distance, 9)
            self.assertLess(points[2][1], points[1][1])

    def test_both_renderers_keep_short_peaks_and_mirror_the_strip(self):
        envelope = Envelope()
        for volume in (.05, .04, .85, .04, .03):
            envelope.sample(volume, .01)
        import smw_music_visuals
        for backend in (smw_music_visuals.np, None):
            with patch.object(smw_music_visuals, 'np', backend):
                wave = Waveform(840, 93, round, False)
                image = wave.frame(envelope, .25)
                self.assertEqual(image, image.transpose(Image.Transpose.FLIP_TOP_BOTTOM))
                top = image.getchannel("A").crop((0, 0, 840, 10)).getbbox()
                self.assertIsNotNone(top)
                self.assertLess(top[0], 45)
                self.assertGreater(top[2], 40)

    def test_first_beat_after_silence_does_not_fill_the_whole_strip(self):
        envelope = Envelope()
        wave = Waveform(600, 56, round, False)
        for _ in range(300):
            envelope.sample(0., FRAME_SECONDS)
        envelope.sample(.7, FRAME_SECONDS)
        alpha = wave.frame(envelope).getchannel("A")
        alpha.paste(0, (0, 27, 600, 29))
        self.assertIsNotNone(alpha.getbbox())
        self.assertLess(alpha.getbbox()[2], 6)

    def test_every_peak_moves_by_time_even_if_redraws_are_irregular(self):
        wave = Waveform(606, 56, round, False)
        for cadence in ((FRAME_SECONDS,), (.016, .017, .018, .015), (.028, .005, .023, .010)):
            with self.subTest(cadence=cadence):
                envelope = Envelope()
                for _ in range(600):
                    envelope.sample(.2, FRAME_SECONDS)
                steady = wave._outline(envelope, 0)[0][1]
                envelope.sample(.85, FRAME_SECONDS)
                start = envelope.clock
                peaks = []
                for n in range(140):
                    envelope.sample(.2, cadence[n % len(cadence)])
                    points = wave._outline(envelope, 0)
                    x, top = min(points, key=lambda p: p[1])
                    self.assertAlmostEqual(x, (envelope.clock-start)*wave.span/wave.duration, delta=1)
                    self.assertLess(top, steady-12)
                    if n >= 65:
                        peaks.append(top)
                self.assertAlmostEqual(envelope.clock-start, sum(cadence)*(140//len(cadence)))
                self.assertLessEqual(max(peaks)-min(peaks), 1)

    def test_one_beat_crosses_the_widget_then_returns_to_silence(self):
        for width in (110, 420, 990):
            with self.subTest(width=width):
                wave = Waveform(width, 36, round, False)
                envelope = Envelope()
                baseline = wave.frame(envelope)
                envelope.sample(.7)
                def center_of_motion():
                    alpha = wave.frame(envelope).getchannel("A")
                    alpha.paste(0, (0, 16, width, 20))
                    box = alpha.getbbox()
                    self.assertIsNotNone(box)
                    return (box[0]+box[2]) / (2*width)

                self.assertLess(center_of_motion(), .2)
                for _ in range(round(wave.duration/FRAME_SECONDS/2)):
                    envelope.sample(0., FRAME_SECONDS)
                self.assertAlmostEqual(center_of_motion(), .5, delta=.13)
                for _ in range(round(wave.duration/FRAME_SECONDS/2)):
                    envelope.sample(0., FRAME_SECONDS)
                self.assertGreater(center_of_motion(), .8)
                for _ in range(80):
                    envelope.sample(0., FRAME_SECONDS)
                self.assertEqual(wave.frame(envelope), baseline)

    def test_peaks_are_filled_mirrored_and_keep_the_dashboard_palette(self):
        for height, light in ((55, False), (56, True)):
            wave = Waveform(430, height, round, light)
            e = Envelope()
            for n in range(640):
                e.sample((.09, .11, .1, .5, .1, .12, .13)[n%7], FRAME_SECONDS)
            image = wave.frame(e)
            self.assertEqual(image, image.transpose(Image.Transpose.FLIP_TOP_BOTTOM))
            ends = ((85, 65, 181), (19, 105, 135)) if light else ((178, 170, 255), (112, 238, 222))
            for x, rgb in zip((0, 429), ends):
                self.assertEqual(image.getpixel((x, height//2)), (*rgb, 255))
            alpha = image.getchannel("A")
            crests = []
            for x in range(image.width):
                column = [alpha.getpixel((x, y)) for y in range(wave.half)]
                self.assertEqual(column, sorted(column))
                self.assertEqual(column[-1], 255)
                crests.append(column.index(255))
            self.assertGreater(max(crests)-min(crests), 4)
            self.assertGreater(sum(a != b for a, b in zip(crests, crests[1:])), 80)

    def test_delayed_frames_keep_short_peaks_and_clear_on_disconnect(self):
        meter, board = Mock(), Mock(px=round, light=False)
        view = MusicVisuals(board, None, meter)
        view.wave(10, 610, 50, 27)
        meter.read_samples.side_effect = [
            [(10., .02), (10.008, .76), (10.017, .01)], [], [], [],
        ]
        view._update_wave(10.02)
        self.assertEqual(len(view.envelope.history), 4)
        self.assertGreater(view.envelope.history[1], view.envelope.history[0])
        strip = view.wave_strip[0]
        first = strip._outline(view.envelope, .003)
        view._update_wave(10.03)
        second = strip._outline(view.envelope, .013)
        self.assertGreater(second[-2][0], first[-2][0])
        self.assertEqual(len(view.envelope.history), 4)
        view._update_wave(10.08)
        self.assertEqual(len(view.envelope.history), 5)
        view._update_wave(10.55)
        self.assertIsNone(view.envelope.last_peak)

    def test_strip_fits_the_available_row_and_resets_when_hidden(self):
        for height, light in ((1, True), (14.5, False), (28, True)):
            with self.subTest(height=height, light=light):
                board = Mock(light=light, px=round)
                view = MusicVisuals(board, None, meter=Mock())
                view.surface = (0, 0, Image.new("RGBA", (470, 160), "#352b53"))
                view.monitoring = True
                view.wave(20, 440, 80.5, height)
                left, top, image = board._image.call_args.args
                self.assertEqual((left, image.width), (20, 420))
                self.assertGreaterEqual(top, 80.5-height)
                self.assertLessEqual(top+image.height, 80.5+height)
                photo = board._image.return_value
                view.envelope.sample(.8)
                view._paint_wave()
                self.assertNotEqual(photo.paste.call_args.args[0], image)
                view.hide()
                self.assertEqual(photo.paste.call_args.args[0], image)
                board._image.assert_called_once()
                view.clear_drawing()
                self.assertIsNone(view.wave_strip)

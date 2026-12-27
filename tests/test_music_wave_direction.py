"""Check the rendered waveform without Tk, an audio device, or a playback clock."""
import unittest

from smw_music_visuals import MusicVisuals


class WaveCanvas:
    group = "musicBody"
    px = staticmethod(round)

    def __init__(self):
        self.lines = {}

    def create_line(self, *points, **options):
        item = len(self.lines) + 1
        self.coords(item, *points)
        return item

    def coords(self, item, x, top, _, bottom):
        self.lines[item] = (x, bottom - top)

    def heights(self):
        return [height for x, height in sorted(self.lines.values())]


class WaveDirectionTests(unittest.TestCase):
    def test_one_peak_crosses_the_whole_card_from_left_to_right(self):
        for width, count in ((110, 19), (420, 70), (990, 155)):
            with self.subTest(width=width):
                canvas = WaveCanvas()
                view = MusicVisuals(canvas, None, meter=object())
                view.wave(20, 20 + width, 80, 18)
                baseline = canvas.heights()
                self.assertEqual(len(baseline), count)

                def advance(peak):
                    if view.envelope.sample(peak):
                        view._paint_wave()
                    return canvas.heights()

                # A short release tail may trail the peak but never lead it.
                for position in range(count):
                    heights = advance(.7 if position == 0 else 0.)
                    self.assertGreater(heights[position], baseline[position])
                    self.assertEqual(heights.index(max(heights)), position)
                    self.assertEqual(heights[position+1:], baseline[position+1:])

                # Wait out the release and ensure there is no reflected peak.
                for _ in range(count):
                    heights = advance(0.)
                    self.assertEqual(heights[0], baseline[0])
                self.assertEqual(heights, baseline)

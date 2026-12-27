"""Stock cue lookup uses only nonreconstructive, independently checked hashes."""
import unittest

import smw_stock_cues as cues
from smw_stock_music import is_stock_song


CONTROL = "f958e40560a4b52fdf1dc8f47ab8af76b127b2f41d7032a8abad7994df4c8cd6"
SCENE_2 = "df55d6d0488cfdfbf46f1269e60f4675aea4b8c2474b0bbf1d312cada27e877c"
SCENE_3 = "395254f1a14ef47c558af8ca6b1e501b2f092f59774cebc56a11de7efc766496"
FIRST = "a" * 64
OTHER = "b" * 64


class StockCueTest(unittest.TestCase):
    def test_relocated_controls_produce_a_stock_title_without_a_fake_submission(self):
        for first in (FIRST, OTHER):
            result = cues.stock_cue((first, CONTROL))
            self.assertTrue(is_stock_song(result))
            self.assertEqual(result["title"], "Super Mario World - Bowser Defeated")
            self.assertNotIn("submission_url", result)
            self.assertNotIn("submission_id", result)

    def test_matching_weaker_or_raw_digests_do_not_identify_a_cue(self):
        for keys in (None, (), (CONTROL,), (CONTROL, OTHER), (FIRST, OTHER, CONTROL),
                     (FIRST, CONTROL[:-1] + "0"), (FIRST, OTHER, OTHER, CONTROL)):
            with self.subTest(keys=keys):
                self.assertIsNone(cues.stock_cue(keys))

    def test_scenes_require_distinguishing_control_not_the_shared_score(self):
        common_score = "c" * 64
        for rel, scene in ((SCENE_2, "2"), (SCENE_3, "3")):
            result = cues.stock_cue((FIRST, rel, common_score))
            self.assertEqual(result["title"], "Super Mario World - Bowser Scene " + scene)
        self.assertIsNone(cues.stock_cue((FIRST, OTHER, common_score)))

    def test_all_reviewed_digests_resolve_to_a_recognized_stock_cue(self):
        self.assertEqual(len(cues._CUES), 75)
        self.assertEqual(len(set(cues._CUES.values())), 8)
        for relative, title in cues._CUES.items():
            self.assertRegex(relative, "^[a-f0-9]{64}$")
            result = cues.stock_cue((FIRST, relative))
            self.assertTrue(is_stock_song(result))
            self.assertEqual(result["title"], "Super Mario World - " + title)

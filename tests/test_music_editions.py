import gzip
import json
import unittest

import smw_game_music as gm
from smw_music_editions import edition_tie, same_work


def ref(sid, title, member=""):
    return {"title": title, "submission_id": sid, "spc_filename": member}


KEY = "b" * 64
ALBUM = ref("30", "Example Game Soundtrack", "OST/SPCs/Mountain.spc")
BASE = ref("31", "Example Game - Mountain", "Mountain.spc")


class Editions(unittest.TestCase):
    def test_reviewed_renames_require_exact_album_and_single_members(self):
        from smw_music_editions import exact_album_member
        game = "Super Mario World 2: Yoshi's Island"
        album = ref("20485", game + " Soundtrack", "OST/SPCs/Flower Garden.spc")
        single = ref("43292", game + " - Flower Field", "Flower Garden.spc")
        match = exact_album_member([album, single])
        self.assertEqual(match, {"title": game + " - Flower Garden", "strategy": "ROM song title"})
        for bad in (dict(single, submission_id="9"), dict(single, spc_filename="Other.spc"),
                    dict(single, title=game + " - Different")):
            self.assertFalse(exact_album_member([album, bad]))
        self.assertFalse(same_work([album, single], linked=True))

    def test_album_and_single_need_same_game_and_member(self):
        ranking = [(1.5, "A", "30"), (1.4, "B", "31")]
        pick = edition_tie(ranking, {"A": ALBUM, "B": BASE})
        self.assertEqual(pick["submission_id"], "31")
        self.assertEqual(pick["submission_url"], gm.details_url("31"))
        self.assertNotIn("spc_filename", pick)
        for album in (dict(ALBUM, title="Other Game Soundtrack"),
                      dict(ALBUM, spc_filename="Mountain II.spc"),
                      dict(ALBUM, spc_filename=""),
                      dict(ALBUM, submission_id="73"), None):
            self.assertFalse(edition_tie(ranking, {"A": album, "B": BASE}))
        self.assertFalse(edition_tie([(.9, "A", "30"), (.9, "B", "31")], {"A": ALBUM, "B": BASE}))

    def test_conflicts_with_third_track_or_multiple_editions(self):
        rivals = [ALBUM, BASE, ref("32", BASE["title"])]
        self.assertNotIn("submission_id", same_work(rivals, linked=True))
        self.assertIsNone(same_work(rivals+[ref("34", "Example Game - Mountain II")]))
        self.assertIsNone(same_work([ALBUM, ALBUM]))
        self.assertIsNone(same_work([BASE, ref("33", "Other - Mountain", "Mountain.spc")]))
        self.assertIsNone(same_work([BASE, ref("33", BASE["title"]+" (Part 2)")]))
        self.assertNotIn("submission_id", same_work([BASE, ref("33", BASE["title"]+" (SNES Style)")], linked=True))

    def test_double_release_must_identify_one_exact_member(self):
        double = ref("50", "Example Game - Mountain / Beach", "A/Mountain.spc")
        self.assertEqual(same_work([double, BASE])["title"], BASE["title"])
        self.assertFalse(same_work([dict(double, spc_filename="Beach.spc"), BASE]))
        self.assertFalse(same_work([dict(double, title="Example Game - Peak / Beach"), BASE]))

    def test_exact_key_never_gains_link_or_overrides_contradiction(self):
        def load(*tracks):
            rows = [[[KEY], t["submission_id"], t["title"], "", t["spc_filename"]] for t in tracks]
            return gm.load_catalog(gzip.compress(json.dumps(dict(schema=1, tracks=rows)).encode()))
        catalog = load(BASE, ALBUM)
        self.assertIsNone(catalog[KEY])
        self.assertEqual(gm.lookup((KEY,), catalog), {"title": BASE["title"], "strategy": "ROM song title"})
        for tracks in ((BASE, ALBUM), (ALBUM, BASE)):
            bad = load(*tracks, dict(ALBUM, spc_filename="Beach.spc"))
            self.assertIsNone(gm.lookup((KEY,), bad))

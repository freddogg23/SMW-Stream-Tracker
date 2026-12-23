"""Generated scores exercise the same fingerprint path used by the SPC builder."""
import gzip
import json
import struct
import threading
from types import SimpleNamespace
import unittest

import smw_game_music as gm
from smw_stock_music import _STOCK_TITLES


def make_song(parts, base=0x2800, *, once=False, extra=b""):
    header = struct.pack("<HH", base + 4, 0) if once else struct.pack("<HHH", base + 6, 255, base)
    data = bytearray(header + bytes(16))
    for i, part in enumerate(parts):
        struct.pack_into("<H", data, len(header) + 2*i, base + len(data))
        data.extend(part + b"\x00")
    data.extend(extra)
    return gm.song_keys(bytes(data), base)


def catalog(*rows):
    tracks = [[keys, str(i+1), "Title", "Porter", "sample.spc"] for i, keys in enumerate(rows)]
    return gm.load_catalog(gzip.compress(json.dumps({"schema": 1, "tracks": tracks}).encode()))


def tune(voice, count=48, duration=12):
    return bytes([duration]) + bytes(0x80 + voice*12 + (i*(voice+1)) % 11 for i in range(count))


class ScoreTests(unittest.TestCase):
    def test_one_shot_cues_allow_relocation(self):
        a = make_song([tune(0)], once=True)
        b = make_song([tune(0)], base=0x2C10, once=True)
        self.assertEqual(len(a), 2)
        self.assertNotEqual(a[0], b[0])
        self.assertEqual(a[1], b[1])
        self.assertEqual(gm.lookup(a, catalog(b))["submission_id"], "1")

    def test_mixing_and_both_loop_formats_match_but_different_notes_do_not(self):
        repeated = tune(0)*3
        plain = make_song([repeated, tune(1)])
        mixed = make_song([b"\xe7\x90\xe6\x00" + tune(0) + b"\xe6\x02", tune(1)])
        sub_address = 0x2800 + 22 + 5 + len(tune(1)) + 1
        sub = make_song([struct.pack("<BHB", 0xE9, sub_address, 3), tune(1)], extra=tune(0))
        ref = catalog(plain)
        for changed in (mixed, sub):
            self.assertNotEqual(plain[1], changed[1])
            self.assertEqual(gm.lookup(changed, ref)["submission_id"], "1")
        for different in (tune(2), tune(1, duration=6), tune(1) + b"\xc7"):
            self.assertIsNone(gm.lookup(make_song([repeated, different]), ref))
        # Identical scores from different submissions must not pick a random port.
        self.assertIsNone(gm.lookup(mixed, catalog(plain, sub)))
        self.assertEqual(gm.lookup(sub, catalog(plain, sub))["submission_id"], "2")

    def test_long_loop_requires_every_pitch_class_and_channel(self):
        parts = [tune(n, 360) for n in range(3)]
        ref = catalog(make_song(parts))
        part = bytearray(parts[2])
        part[55:71] = bytes(n - 12 for n in part[55:71])
        self.assertTrue(gm.lookup(make_song(parts[:2] + [part]), ref))
        part[62] += 1
        self.assertIsNone(gm.lookup(make_song(parts[:2] + [part]), ref))
        self.assertIsNone(gm.lookup(make_song(parts[::-1]), ref))
        self.assertIsNone(gm.lookup(make_song([tune(0), tune(1), tune(2)]), ref))

    def test_invalid_or_excessive_expansions_do_not_produce_score_keys(self):
        for corrupt in (b"\xe9\x16\x28\xff", b"\xe6\x00" + tune(1, 350) + b"\xe6\xff",
                        b"\xfb\x7f", b"\xe6\x03", b"\xff", b"\xf5\x02", b"\xe9\xff\xff\x10"):
            self.assertEqual(len(make_song([corrupt, tune(1), tune(2)])), 2)
        self.assertEqual(len(make_song([tune(0), tune(0)])), 2)

    def test_originals_follow_the_sequence_and_need_online_catalog(self):
        keys = ("0"*64, next(iter(_STOCK_TITLES)))
        self.assertIsNone(gm.lookup(keys, {}))
        worker = SimpleNamespace(previous_rom_path="test.sfc", config={}, stop_event=threading.Event(),
                                 current_amk_identity=(0x52, -1, -1), current_hack_record={
                                     "title": "Example", "local_rom_path": "C:/Games/test.sfc"})
        game = gm.GameMusic()
        game.inbox.put((gm._context(worker), ("a"*64, {0x52: keys}), catalog(make_song([tune(0)])), ""))
        state = game.tick(worker)
        self.assertTrue(state["overworld"])
        self.assertEqual(state["song"], {"stock": True, "title": game.current(worker)["title"]})
        self.assertNotIn("submission_url", game.current(worker))
        worker.current_amk_identity = (0x0A, 1, 2)
        self.assertIsNone(game.tick(worker)["song"])

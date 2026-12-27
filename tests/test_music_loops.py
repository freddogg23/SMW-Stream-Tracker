"""Loop fingerprint regression tests using deterministic synthetic byte fixtures."""
import random
import unittest

from smw_music_loops import fingerprints


def fixture(seed, count=72):
    source = random.Random(seed)
    return bytes(source.randrange(128, 198) if i % 2 == 0 else 8 for i in range(count * 2))


def group(*voices):
    return voices + (b"",) * (8 - len(voices))


A, B = fixture(13), fixture(83)
INTRO = group(fixture(102), fixture(29))
BODY = group(A, B)
REST = b"\xc7\x08"
TIE = b"\xc6\x08"


class LoopMatchTests(unittest.TestCase):
    def test_complete_repeats_or_channel_reordering_retain_one_signature(self):
        baseline = fingerprints(BODY)
        self.assertEqual(len(baseline), 1)
        self.assertRegex(baseline[0], "^[0-9a-f]{64}$")
        for count in (2, 3, 8, 12):
            self.assertEqual(fingerprints(group(B * count, A * count)), baseline)
            self.assertEqual(fingerprints(INTRO + group(B * count, A * count)),
                             fingerprints(INTRO + BODY))

    def test_intro_and_every_note_in_each_pass_still_matter(self):
        expected = fingerprints(INTRO + BODY)
        self.assertNotEqual(expected, fingerprints(BODY))
        self.assertNotEqual(expected, fingerprints(group(A, A) + BODY))
        self.assertNotEqual(expected, fingerprints(INTRO + group(A * 2, B + fixture(729))))
        self.assertNotEqual(expected, fingerprints(INTRO + group(A * 2, B * 2 + fixture(40))))
        self.assertNotEqual(expected, fingerprints(INTRO + group(A, B[:-1] + b"\x07")))
        self.assertNotEqual(expected, fingerprints(INTRO + group(A, B + b"\xc8\x08")))

    def test_padding_preserves_boundaries_and_rejects_new_material(self):
        pulse = b"\x80\x08" * 73
        held = B + REST
        end = A + REST
        baseline = fingerprints(group(end, held, pulse))
        self.assertTrue(baseline)
        # The clipped tie starts after a rest. The pulse continues unchanged.
        padded = B + b"\xc7\x04" + TIE * 80
        self.assertEqual(fingerprints(group(end, padded, pulse * 3)), baseline)
        self.assertEqual(fingerprints(group(end, held + REST * 200, pulse)), baseline)
        for changed in (pulse + b"\x81\x08", pulse + b"\x80\x06", pulse + fixture(3)):
            self.assertFalse(fingerprints(group(end, padded, changed)))
        self.assertFalse(fingerprints(group(end, padded + fixture(81), pulse)))
        self.assertFalse(fingerprints(group(end, B + b"\x80\x0c", pulse)))

    def test_sparse_cues_duplicates_and_percussion_are_insufficient(self):
        # Avoid crossing the boundary between pitched events and control events.
        lower = bytes(n if i % 2 else 128 + ((n - 128) % 50) for i, n in enumerate(A))
        shifted = bytes(n + 1 if i % 2 == 0 else n for i, n in enumerate(lower))
        for part in (group(A), group(A, A), group(lower, shifted), group(A, REST * 72),
                     group(A, b"\xc8\x08" * 72), group(fixture(1, 16) * 12, fixture(2, 16) * 12)):
            self.assertFalse(fingerprints(part))
            self.assertFalse(fingerprints(INTRO + part))

    def test_invalid_and_overlong_input_is_ignored(self):
        for parts in ((), (A, B), BODY * 3, group(A * 500, B * 500), group(A, B[:-1]),
                      group(A, B + b"\x80\x00"), group(A, B + b"\xda\x01")):
            self.assertFalse(fingerprints(parts))

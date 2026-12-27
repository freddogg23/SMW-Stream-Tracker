"""Synthetic patch metadata only. These tests use no external services or game files."""
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import zlib

from release_tools.build_music_credits import build
import smw_music_credits as credits


ROM = bytes(0x80000)
DIGEST = sha256(ROM).hexdigest()
ID1, ID2 = "12", "34"
K1, K2 = "a" * 64, "b" * 64
CATALOG = {K1: dict(title="First Game - Sky", submission_id=ID1),
           K2: dict(title="First Game - Sky (SMW Mix)", submission_id=ID2)}
TIED = [(2.0, K1, ID1), (1.75, K2, ID2)]
LINK = "https://www.smwcentral.net/?p=section&a=details&id=12"


def number(n):
    out = bytearray()
    while n >= 128:
        out.append(n & 127)
        n = (n >> 7) - 1
    out.append(n | 128)
    return bytes(out)


def identity_patch():
    crc = zlib.crc32(ROM).to_bytes(4, "little")
    raw = b"BPS1" + number(len(ROM)) * 2 + number(0) + number((len(ROM) - 1) << 2) + crc * 2
    return raw + zlib.crc32(raw).to_bytes(4, "little")


class CreditTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "archive.zip"
        env = patch.dict(os.environ, LOCALAPPDATA=temp.name)
        env.start()
        self.addCleanup(env.stop)

    def archive(self, docs=None, payload=None):
        with zipfile.ZipFile(self.path, "w") as z:
            z.writestr("hack.bps", identity_patch() if payload is None else payload)
            for name, value in (docs or {"Music List.txt": LINK}).items():
                z.writestr(name, value)

    def test_asset_uses_only_valid_rom_keys_and_numeric_ids(self):
        index = credits.bundled_credits()
        self.assertTrue(index)
        self.assertEqual(credits.decode(credits.encode(index)), index)
        for rom, ids in index.items():
            self.assertRegex(rom, r"^[a-f0-9]{64}$")
            for submission in ids:
                self.assertRegex(submission, r"^[1-9][0-9]{0,9}$")

    def test_named_documents_and_supported_canonical_urls_only(self):
        self.archive({"text/Music List.txt": LINK.replace("&", "&amp;") + "\nhttps://smwc.me/s/34",
                      "Credits.txt": "http://smwcentral.net/s/56\nhttps://smwc.me/u/42\n"
                                     "https://malicious.example/?copy=https://smwc.me/s/67\n"
                                     "https://smwc.me/s/68abc\nhttps://smwc.me/s/69/redirect\n"
                                     "https://smwcentral.net.invalid/s/71\nhttps://smwc.me/s/7?id=36",
                      "other.txt": "https://smwc.me/s/78", "Music.bin": LINK})
        self.assertEqual(credits.archive_evidence(self.path), ((len(ROM), zlib.crc32(ROM)), {ID1, ID2, "56"}))

    def test_single_target_and_catalog_membership_are_required(self):
        self.archive({"readme.txt": LINK + "\nhttps://smwc.me/s/88"})
        game = self.folder / "unrelated-name.sfc"
        game.write_bytes(ROM)
        self.assertEqual(build([self.folder], self.folder, CATALOG), {DIGEST: {ID1}})
        self.assertFalse(build([self.folder], self.folder, {K1: None}))
        game.write_bytes(ROM[:-1] + b"x")
        self.assertFalse(build([self.folder], self.folder, CATALOG))
        self.archive({"Credits.txt": LINK, "second.bps": identity_patch()})
        self.assertIsNone(credits.archive_evidence(self.path))
        self.archive({"Credits.txt": LINK, "legacy.ips": b"unknown"})
        self.assertIsNone(credits.archive_evidence(self.path))

    def test_corrupt_or_excessive_content_can_never_fail_a_download(self):
        damaged = identity_patch()[:-1] + bytes([identity_patch()[-1] ^ 1])
        for data in (b"", b"BPS1", damaged):
            self.archive(payload=data)
            self.assertIsNone(credits.archive_evidence(self.path))
        self.archive({"credits.txt": LINK + " " * 262144})
        self.assertIsNone(credits.archive_evidence(self.path))
        self.path.write_bytes(b"broken")
        credits.cache_credits(ROM, self.path)
        self.assertFalse(credits.credit_ids(ROM))
        self.archive()
        with patch.object(credits, "_local", side_effect=PermissionError):
            credits.cache_credits(ROM, self.path)
            self.assertFalse(credits.credit_ids(ROM))

    def test_download_cache_bound_to_verified_revision_and_optional_header(self):
        self.archive()
        other = b"x" + ROM[1:]
        credits.cache_credits(other, self.path)
        self.assertFalse(credits.credit_ids(other))
        credits.cache_credits(ROM, self.path)
        self.path.unlink()
        self.assertEqual(credits.credit_ids(bytes(512) + ROM), {ID1})
        self.assertFalse(credits.credit_ids(other))
        path = credits._local(DIGEST)
        self.assertEqual(credits.decode(path.read_bytes()), {DIGEST: {ID1}})
        path.write_bytes(credits.encode({"b" * 64: {ID2}}))
        self.assertFalse(credits.credit_ids(ROM))
        path.write_bytes(b"corrupt")
        self.assertFalse(credits.credit_ids(ROM))

    def test_invalid_table_rejected(self):
        for rows in ([[DIGEST, [ID1]], [DIGEST, [ID2]]], [["../path", [ID1]]],
                     [[DIGEST, [ID1, ID1]]], [[DIGEST, [LINK]]], [[DIGEST, []]], [[DIGEST, [True]]]):
            with self.assertRaises(ValueError):
                credits.decode(gzip.compress(json.dumps({"schema": 1, "roms": rows}).encode()))
        with self.assertRaises(ValueError):
            credits.decode(gzip.compress(bytes(credits._MAX_RAW + 1)))

    def test_only_one_credited_strong_arrangement_can_break_a_tie(self):
        found = credits.credited_tie(TIED, CATALOG, {ID2})
        self.assertEqual(found["submission_id"], ID2)
        self.assertEqual(found["title"], CATALOG[K2]["title"])
        self.assertEqual(found["submission_url"], LINK[:-2] + ID2)
        self.assertEqual(found["strategy"], "Alternate ROM arrangement")
        for ids in (set(), {ID1, ID2}, {"999"}):
            self.assertIsNone(credits.credited_tie(TIED, CATALOG, ids))
        for ranked in ([], TIED[:1], [TIED[0], (1.2, K2, ID2)],
                       [(1.1, K1, ID1), (.95, K2, ID2)]):
            self.assertIsNone(credits.credited_tie(ranked, CATALOG, {ID2}))

    def test_stale_reference_distinct_acts_and_collections_abstain(self):
        for other in (None, CATALOG[K1], dict(title="First Game - Cave", submission_id=ID2),
                      dict(title="First Game - Sky (Act 2)", submission_id=ID2)):
            self.assertIsNone(credits.credited_tie(TIED, {K1: CATALOG[K1], K2: other}, {ID1}))
        for title in ("Game Soundtrack", "Game OST", "Game Music Pack", "Demo Compilation"):
            catalog = {key: dict(value, title=title) for key, value in CATALOG.items()}
            self.assertIsNone(credits.credited_tie(TIED, catalog, {ID2}))

    def test_hex_slots_scope_a_tie_to_each_named_song(self):
        self.archive({"Music List.txt": "2F  Sky (" + LINK + ")\n30  Sky (SMW Mix) https://smwc.me/s/34"})
        credits.cache_credits(ROM, self.path)
        choose = credits.credit_lookup(ROM, {47: (K1,), 48: (K2,)}, CATALOG)
        self.assertEqual(choose(K1), {ID1})
        self.assertEqual(choose(K2), {ID2})
        self.assertFalse(choose("other"))
        self.assertFalse(credits.credit_lookup(ROM, {49: (K1,)}, CATALOG)(K1))
        self.assertEqual(credits.credited_tie(TIED, CATALOG, choose(K2))["submission_id"], ID2)
        self.assertIsNone(credits.credited_tie([], CATALOG, choose(K2)))
        self.assertIsNone(credits.credited_tie([(.9, K1, ID1), (.9, K2, ID2)], CATALOG, choose(K2)))
        self.assertFalse(credits.credit_lookup(b"x"+ROM[1:], {47: (K1,)}, CATALOG)(K1))
        self.assertFalse(credits.credit_lookup(ROM, {47: (K1,), 48: (K1,)}, CATALOG)(K1))
        self.assertEqual(credits.credit_lookup(bytes(512) + ROM, {47: (K1,)}, CATALOG)(K1), {ID1})

    def test_no_unsigned_playlists_or_misleading_prefixes(self):
        for doc in ("01 - First Game - Sky\n02 - Second Game - Sky", "01. Sky " + LINK,
                    "3D Galax - Main Theme " + LINK, "Be Careful - Intro - Music",
                    "2F  " + LINK, "$2F Sky " + LINK + " " + LINK, "00  Sky " + LINK,
                    "$FF  Sky " + LINK):
            with self.subTest(doc=doc):
                self.assertFalse(credits._slot_rows(doc))
        self.assertEqual(credits._slot_rows("slot 2F: Sky " + LINK), {(47, ID1)})
        self.assertEqual(credits._slot_rows("0xAF  Sky " + LINK), {(175, ID1)})
        self.assertEqual(credits._slot_rows("2F  Be Higher (https://smwc.me/s/10874)"), {(47, "10874")})

    def test_plain_slot_name_requires_full_title_and_unique_current_submission(self):
        self.archive({"Music List.txt": "$2F - First Game - Sky (SMW Mix)"})
        self.assertIsNone(credits.archive_evidence(self.path))
        credits.cache_credits(ROM, self.path)
        self.assertFalse(credits.credit_ids(ROM))
        choose = credits.credit_lookup(ROM, {47: (K1,)}, CATALOG)
        self.assertEqual(choose(K1), {ID2})
        self.assertFalse(choose(K2))
        self.assertFalse(credits.credit_lookup(ROM, object(), CATALOG)(K1))
        other = dict(CATALOG[K2], submission_id="66")
        revised = dict(CATALOG, extra=other)
        self.assertFalse(credits.credit_lookup(ROM, {47: (K1,)}, revised)(K1))
        self.assertFalse(credits.credit_lookup(ROM, {47: (K1,)}, {K1: CATALOG[K1]})(K1))
        path = credits._local(DIGEST).with_name(DIGEST + "." + credits._SLOT_FILE)
        self.assertNotIn(b"First Game", gzip.decompress(path.read_bytes()))
        path.write_bytes(b"corrupt")
        self.assertFalse(credits.credit_lookup(ROM, {47: (K1,)}, CATALOG)(K1))

    def test_slot_builder_requires_exact_patch_revision_and_no_conflicting_credits(self):
        self.archive({"Music List.txt": "2F  Sky (" + LINK + ")\n2F  Sky (SMW Mix) https://smwc.me/s/34"})
        game = self.folder / "game.sfc"
        game.write_bytes(ROM)
        entries = build([self.folder], self.folder, CATALOG, slots=True)
        self.assertEqual(entries, {DIGEST: {(47, ID1), (47, ID2)}})
        self.assertEqual(credits.decode_slots(credits.encode_slots(entries)), entries)
        credits.cache_credits(ROM, self.path)
        self.assertFalse(credits.credit_lookup(ROM, {47: (K1,)}, CATALOG)(K1))
        game.write_bytes(ROM[:-1] + b"x")
        self.assertFalse(build([self.folder], self.folder, CATALOG, slots=True))

    def test_slot_metadata_validation_and_bundle(self):
        index = credits.bundled_slots()
        self.assertTrue(index)
        self.assertEqual(credits.decode_slots(credits.encode_slots(index)), index)
        for hints in ([], [[True, "1"]], [[1, "0"]], [[255, "1"]], [[1, LINK]],
                      [[1, "1"], [1, "1"]], [[1, None]], [["1", "2"]]):
            with self.assertRaises(ValueError):
                credits.encode_slots({DIGEST: hints})

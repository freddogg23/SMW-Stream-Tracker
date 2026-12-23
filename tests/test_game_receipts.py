"""Offline checks for opt-in, transient game music match receipts."""

from pathlib import Path
import unittest
from unittest.mock import patch

import smwc_music_index as music


ENDPOINT = "https://example.invalid"
VALUES = list(range(music.CHROMAPRINT_MINIMUM_VALUES + 20))
RECEIPT = "0123456789abcdef" * 4
MATCH = {
    "submission_id": "1729", "title": "Test song", "confidence": 95,
    "track_key": "a" * 64, "game_receipt": RECEIPT,
}


class GameReceiptTests(unittest.TestCase):
    def test_no_request_and_no_receipt_by_default(self):
        with patch.object(music, "_community_api_json", return_value={
            "ok": True, "matches": [MATCH],
        }) as api:
            result = music.match_cloud_chromaprint_values(ENDPOINT, VALUES)
        self.assertEqual(api.call_args.args, (ENDPOINT, "v1/music/match"))
        self.assertEqual(api.call_args.kwargs["payload"], {
            "schema_version": 1, "catalog": "smwcentral",
            "fingerprint_values": VALUES, "limit": 3,
        })
        self.assertNotIn("_game_receipt", result[0])
        self.assertNotIn("game_receipt", result[0])

    def test_receipt_is_private_and_only_for_first_match(self):
        with patch.object(music, "_community_api_json", return_value={
            "ok": True, "matches": [MATCH, dict(MATCH, submission_id="1730")],
        }) as api:
            first, second = music.match_cloud_chromaprint_values(
                ENDPOINT, VALUES, want_game_receipt=True,
            )
        self.assertIs(api.call_args.kwargs["payload"]["want_game_receipt"], True)
        self.assertEqual(first["_game_receipt"], RECEIPT)
        self.assertNotIn("_game_receipt", second)
        for match in (first, second):
            self.assertNotIn("game_receipt", match)
        contribution = music.community_learning_contribution(
            first, VALUES, client_id_hash="b" * 64, catalog_version="test", app_version="test",
        )
        self.assertNotIn("_game_receipt", contribution)
        self.assertNotIn("game_receipt", contribution)

    def test_missing_or_invalid_receipt_keeps_a_normal_match(self):
        for value in (None, True, 123, [], {}, "0" * 63, "a" * 65, "g" * 64,
                      RECEIPT.upper(), RECEIPT + "\n", " " + RECEIPT):
            with self.subTest(value=value), patch.object(music, "_community_api_json", return_value={
                "ok": True, "matches": [dict(MATCH, game_receipt=value)],
            }):
                result = music.match_cloud_chromaprint_values(
                    ENDPOINT, VALUES, want_game_receipt=True,
                )
                self.assertEqual(result[0]["title"], MATCH["title"])
                self.assertNotIn("_game_receipt", result[0])

    def test_invalid_top_match_never_promotes_runner_up_receipt(self):
        with patch.object(music, "_community_api_json", return_value={
            "ok": True, "matches": [dict(MATCH, title=""), MATCH],
        }):
            result = music.match_cloud_chromaprint_values(
                ENDPOINT, VALUES, want_game_receipt=True,
            )
        self.assertEqual(len(result), 1)
        self.assertNotIn("_game_receipt", result[0])

    def test_receipt_survives_raw_focused_and_hybrid_match_paths(self):
        for cloud_only, miss_first in ((True, False), (True, True), (False, False)):
            focused = list(reversed(VALUES))
            responses = [{"ok": True, "matches": [MATCH]}]
            if miss_first:
                responses.insert(0, {"ok": True, "matches": []})
            with (
                self.subTest(cloud_only=cloud_only, miss_first=miss_first),
                patch.object(music, "_pcm16_channel_variants", return_value=([("mono", [0.2])], 22050)),
                patch.object(music, "_music_focused_samples", return_value=[0.1]),
                patch.object(music, "_music_spectral_flatness", return_value=0.1),
                patch.object(music, "validate_music_index", return_value={}),
                patch.object(music, "chromaprint_fingerprint_samples", side_effect=[VALUES, focused]),
                patch.object(music, "_community_api_json", side_effect=responses) as api,
            ):
                result = music.match_wav(
                    Path("unused.sqlite3"), Path("unused.wav"), cloud_only=cloud_only,
                    recognition_api_url=ENDPOINT, want_game_receipt=True,
                    include_learning_fingerprint=True,
                )
                self.assertEqual(api.call_count, len(responses))
                for call in api.call_args_list:
                    self.assertIs(call.kwargs["payload"]["want_game_receipt"], True)
                self.assertEqual(result[0]["_game_receipt"], RECEIPT)
                self.assertIn("_learning_fingerprint", result[0])

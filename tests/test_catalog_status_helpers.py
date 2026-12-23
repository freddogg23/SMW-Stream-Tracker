import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TRACKER_SOURCE = (
    PROJECT_ROOT
    / "SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER.py"
)


def load_tracker_module():
    spec = importlib.util.spec_from_file_location(
        "smw_stream_tracker_catalog_status_test_module",
        TRACKER_SOURCE,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CatalogStatusHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tracker = load_tracker_module()

    def test_reports_new_hacks_from_remote_catalog_count(self):
        self.assertEqual(
            self.tracker.catalog_available_new_hack_count(
                2750,
                {"hack_count": 2754},
            ),
            4,
        )

    def test_never_reports_a_negative_new_hack_count(self):
        self.assertEqual(
            self.tracker.catalog_available_new_hack_count(
                2755,
                {"hack_count": 2754},
            ),
            0,
        )

    def test_missing_remote_count_is_unavailable(self):
        self.assertIsNone(
            self.tracker.catalog_available_new_hack_count(
                2750,
                {},
            )
        )

    def test_matching_sequence_clears_a_temporary_count_mismatch(self):
        self.assertEqual(
            self.tracker.catalog_available_new_hack_count(
                2751,
                {"hack_count": 2752, "sequence": 12},
                12,
            ),
            0,
        )

    def test_newer_remote_sequence_still_reports_new_count(self):
        self.assertEqual(
            self.tracker.catalog_available_new_hack_count(
                2751,
                {"hack_count": 2752, "sequence": 13},
                12,
            ),
            1,
        )

    def test_live_smwcentral_refresh_is_not_marked_stale_by_mirror_count(self):
        self.assertEqual(
            self.tracker.catalog_available_new_hack_count(
                2751,
                {"hack_count": 2752, "sequence": 13},
                0,
                "SMW Central Live API",
            ),
            0,
        )

    def test_cloud_update_time_uses_smwcentral_utc_reference_time(self):
        self.assertEqual(
            self.tracker.format_smwcentral_cloud_update_time(
                {"cloud_updated_at": "2026-08-29T21:31:04Z"}
            ),
            "Aug 29, 2026 at 9:31 PM UTC",
        )

    def test_cloud_update_time_falls_back_to_existing_index_version(self):
        self.assertEqual(
            self.tracker.format_smwcentral_cloud_update_time(
                {"index_version": "20260829212637"}
            ),
            "Aug 29, 2026 at 9:26 PM UTC",
        )

    def test_cloud_countdown_uses_shared_schedule_and_manual_cooldown(self):
        self.assertEqual(
            self.tracker.format_smwcentral_cloud_update_countdown(
                datetime(2026, 8, 31, 12, 34, 45, tzinfo=timezone.utc),
                details={"refresh_state": "cooldown",
                         "next_check_at": "2026-09-01T12:34:45Z",
                         "manual_available_at": "2026-08-31T18:34:45Z"},
            ),
            "Automatic check in 24h 00m 00s   ·   Manual check for everyone in 6h 00m 00s",
        )

    def test_manual_availability_and_automatic_due_are_independent(self):
        self.assertEqual(
            self.tracker.format_smwcentral_cloud_update_countdown(
                datetime(2026, 8, 31, 12, 0, 0, tzinfo=timezone.utc),
                details={"refresh_state": "cooldown",
                         "next_check_at": "2026-08-31T12:00:01Z",
                         "manual_available_at": "2026-08-31T14:00:00+02:00"},
            ),
            "Automatic check in 0m 01s   ·   Manual check available",
        )

    def test_overdue_or_legacy_schedule_does_not_invent_an_hourly_refresh(self):
        countdown = self.tracker.format_smwcentral_cloud_update_countdown
        self.assertEqual(countdown(details={"cloud_only": True}), "Shared check schedule unavailable")
        self.assertIn("Automatic check due", countdown(
            datetime(2026, 8, 31, 13, 0, tzinfo=timezone.utc),
            details={"refresh_state": "idle", "next_check_at": "2026-08-31T12:00:00Z"},
        ))
        self.assertIn("pending", countdown(details={"refresh_state": "failed", "next_check_at": "bad"}))

    def test_music_catalog_shows_cloud_update_time_on_its_own_line(self):
        fake_app = type("FakeApp", (), {"music_index_details": {}})()
        details = {
            "track_count": 12360,
            "cloud_updated_at": "2026-08-29T21:31:04Z",
        }
        self.assertEqual(
            self.tracker.TrackerApp._music_index_ready_text(
                fake_app,
                details,
            ),
            "Online SMW Central catalog ready — 12,360 songs",
        )
        self.assertEqual(
            self.tracker.TrackerApp._music_index_last_update_text(
                fake_app,
                details,
            ),
            (
                "Last cloud update: Aug 29, 2026 at 9:31 PM UTC "
                "(SMW Central time)"
            ),
        )


if __name__ == "__main__":
    unittest.main()

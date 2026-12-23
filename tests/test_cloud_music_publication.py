from pathlib import Path
import tempfile
import unittest
from unittest import mock

from release_tools import push_cloud_music_update as publisher


class CloudMusicPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.checkpoint = root / "checkpoint.json"
        self.baseline = root / "previous.sqlite3"
        self.current = root / "current.sqlite3"
        self.baseline.touch()
        self.revisions = {
            self.baseline: {"version": "100", "submissions": {"1": "1", "2": "2"}},
        }
        resolver = mock.patch.object(
            publisher, "_catalog_revision", side_effect=self.revisions.__getitem__,
        )
        metadata = mock.patch.object(
            publisher.music_index,
            "music_index_metadata",
            side_effect=lambda path: {
                "index_version": self.revisions[path]["version"],
            },
        )
        for patch in (resolver, metadata):
            patch.start()
            self.addCleanup(patch.stop)

    def prepare(self, online_version, target_version, submissions):
        self.revisions[self.current] = {
            "version": target_version, "submissions": submissions,
        }
        return publisher.prepare_cloud_publication(
            self.checkpoint, self.current, online_version, [self.baseline],
        )

    def published_submissions(self, cloud_version):
        with (
            mock.patch.object(publisher, "_cloud_revision", return_value=cloud_version),
            mock.patch.object(publisher, "publish") as publish,
        ):
            publisher.publish_prepared_catalog(
                self.checkpoint,
                self.current,
                endpoint="https://example.com/v1/admin/music/catalog",
                token="test-token",
                dry_run=False,
            )
        return (
            publish.call_args.kwargs["submission_ids"],
            publish.call_args.kwargs["deleted_submission_ids"],
        )

    def test_unchanged_hour_needs_no_checkpoint(self):
        self.assertFalse(self.prepare("100", "100", {"1": "1", "2": "2"}))
        self.assertFalse(self.checkpoint.exists())

    def test_next_hour_uses_the_confirmed_cloud_revision(self):
        self.assertTrue(self.prepare("100", "200", {"1": "1", "2": "3", "3": "3"}))
        self.assertEqual(self.published_submissions("100"), (["2", "3"], []))
        self.assertFalse(self.prepare("200", "200", {"1": "1", "2": "3", "3": "3"}))
        self.assertTrue(self.prepare("200", "300", {"1": "1", "2": "3", "4": "4"}))
        self.assertEqual(self.published_submissions("200"), (["4"], ["3"]))

    def test_retry_repairs_partial_changes_even_when_the_source_changes_again(self):
        self.assertTrue(self.prepare("100", "200", {"1": "2", "3": "3"}))
        self.assertTrue(self.prepare("100", "300", {"1": "1", "2": "2", "4": "4"}))
        self.assertEqual(self.published_submissions("100"), (["1", "2", "4"], ["3"]))
        self.assertFalse(self.prepare("300", "300", {"1": "1", "2": "2", "4": "4"}))

    def test_unknown_cloud_baseline_fails_without_preparing_writes(self):
        with self.assertRaisesRegex(RuntimeError, "No verified baseline"):
            self.prepare("099", "100", {"1": "1", "2": "2"})
        self.assertFalse(self.checkpoint.exists())

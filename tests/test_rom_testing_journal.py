"""Self-contained playtest records and portable feedback exports."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from PIL import Image
import smw_playtesting as play
import smw_rom_testing as rom


class JournalTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        source = self.root / "Level.smc"
        source.write_bytes(b"test" * 8192)
        self.game = rom.TestLibrary(self.root).add(source, creator="Ada & Dax")
        self.journal = play.Journal(self.root)
        self.info = dict(active=True, platform="MiSTer", timestamp="2026-01-01T17:18:19+00:00",
                         deaths=6, level_deaths=3, elapsed=600, level="105", room="106", exits=3,
                         username="do-not-export", rom_path=str(source))
        self.image = Image.new("RGB", (640, 480), color="red")

    def test_status_selection_and_mismatched_paths(self):
        self.assertEqual(self.journal.decorate(self.game)["status"], "Not Started")
        self.journal.remember(self.game)
        self.journal.set_status(self.game, "Awaiting Update")
        reopened = play.Journal(self.root)
        self.assertEqual(reopened.selected(), self.game["id"])
        self.assertEqual(reopened.decorate(self.game)["status"], "Awaiting Update")
        with self.assertRaises(ValueError):
            reopened.set_status(self.game, "Other")
        with self.assertRaises(ValueError):
            reopened.save(dict(self.game, id="../other"), "Note", "Example", self.info)
        reopened.remember(None)
        self.assertIsNone(reopened.selected())

    def test_issue_edit_retains_original_version_and_stats_and_removes_screenshot(self):
        original = self.journal.save(self.game, "Issue", "Jump", self.info, self.image)
        updated = dict(self.game, sha256="b"*64)
        result = self.journal.save(updated, "Issue", "Jump twice", dict(room="10A", level="105"),
                                   editing=original["id"])
        self.assertEqual(result["deaths"], 6)
        self.assertEqual(result["room"], "10A")
        self.assertEqual(result["sha256"], self.game["sha256"])
        self.assertEqual(self.journal.image(updated, result).size, (640, 480))
        self.journal.save(updated, "Issue", "Jump twice", result, editing=result["id"], keep_image=False)
        self.assertFalse(list(self.journal.folder(updated).glob("*.png")))
        self.journal.delete(updated, result["id"])
        self.assertEqual(self.journal.entries(self.game), [])

    def test_feedback_escapes_markup_and_excludes_files_without_consent(self):
        note = self.journal.save(self.game, "Note", "Review the midpoint", dict(level="106", active=False))
        issue = self.journal.save(self.game, "Issue", "<script>test</script>", self.info, self.image)
        self.assertNotIn("deaths", note)
        for key in ("username", "rom_path"):
            self.assertNotIn(key, issue)
        items = self.journal.entries(self.game)
        rows = play.builds(self.game, [], items, [])
        self.assertEqual((rows[0]["issues"], rows[0]["notes"]), (1, 1))
        args = self.journal, self.game, items, rows
        report = play.feedback(*args, html=True)
        self.assertNotIn("base64", report)
        self.assertNotIn("<script>", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertIn("Ada &amp; Dax", report)
        self.assertNotIn("do-not-export", report)
        self.assertNotIn(str(self.root), report)
        self.assertIn("Room 106", report)
        play.export(self.root / "review.html", *args, screenshots=True)
        self.assertIn("data:image/png;base64", (self.root / "review.html").read_text(encoding="utf-8"))
        play.export(self.root / "review.txt", *args, screenshots=True)
        text = (self.root / "review.txt").read_text(encoding="utf-8")
        self.assertIn("Review the midpoint", text)
        self.assertNotIn("base64", text)
        with self.assertRaises(ValueError):
            play.export(self.root / "Level.smc", *args)

    def test_comparison_separates_builds_and_includes_unplayed_versions_once(self):
        old = "b"*64
        self.game["history"] = [old, self.game["sha256"]]
        stats = [dict(sha256=old, deaths=4, sessions=2, best_time=76.7)]
        notes = [dict(sha256=old, kind="Issue")]
        current, previous = play.builds(self.game, stats, notes, [dict(sha256=old)])
        self.assertEqual(current["issues"], 0)
        self.assertEqual(previous["issues"], 1)
        self.assertEqual(previous["deaths"], 4)
        self.assertEqual(play.duration(previous["best_time"]), "0:01:16")
        self.assertEqual(play.duration(current["best_time"]), "—")

    def test_damaged_journal_is_preserved(self):
        self.journal.set_status(self.game, "Completed")
        path = self.journal.folder(self.game) / "journal.json"
        path.write_text(json.dumps({"status": "Completed", "entries": "bad"}))
        self.assertEqual(self.journal.decorate(self.game)["status"], "Unavailable")
        with self.assertRaises(ValueError):
            self.journal.save(self.game, "Note", "New", self.info)
        self.assertEqual(json.loads(path.read_text())["entries"], "bad")

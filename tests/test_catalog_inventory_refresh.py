"""Exercise library refresh and Random Hack against temporary local ROMs."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


class CatalogInventoryRefreshTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.library = Path(directory.name)
        self.first, self.second = self.library / "First.sfc", self.library / "Second.sfc"
        self.callbacks = []
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(
            selected_platform="RetroArch",
            platform_rom_library_folder=str(self.library),
            rom_builder_library_folder=str(self.library),
        )
        app.platform_var = SimpleNamespace(get=lambda: "RetroArch")
        app.hack_catalog = [dict(title="First", smwc_id="11"), dict(title="Second", smwc_id="22")]
        app.root = SimpleNamespace(after=lambda _, fn: self.callbacks.append(fn))
        app.downloader_dialog = SimpleNamespace(winfo_exists=lambda: True)
        app.downloader_inventory_thread = None
        any_value = SimpleNamespace(get=lambda: "Any")
        app.downloader_widgets = dict(
            tree=Mock(), catalog_view_only=True,
            minimum_rating_var=any_value, maximum_rating_var=any_value,
        )
        app._translate_ui_text = str

    def random_titles(self):
        return [game["title"] for game in self.app._random_main_hack_candidates("Any", "Any", "Any")]

    def queue_scan(self, force=True):
        self.app._refresh_downloader_preview(force_library_scan=force)
        worker = self.app.downloader_inventory_thread
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertTrue(self.callbacks)

    def finish_scan(self):
        with patch.object(self.app, "_refresh_downloader_preview") as repaint:
            for callback in self.callbacks:
                callback()
            self.callbacks.clear()
            repaint.assert_called_once_with()

    def write_stale_index(self):
        (self.library / "_library_index.json").write_text(
            json.dumps({"entries": {"11": {"output_path": "First.sfc"}}}), encoding="utf-8"
        )

    def test_refresh_replaces_cached_random_candidates_without_another_scan(self):
        self.first.write_bytes(b"first")
        self.assertEqual(self.random_titles(), ["First"])
        self.first.rename(self.library / "First.bak")
        self.second.write_bytes(b"second")
        with patch.object(tracker, "rom_builder_scan_existing_roms",
                          wraps=tracker.rom_builder_scan_existing_roms) as scan:
            self.queue_scan()
            self.finish_scan()
            self.assertEqual(self.random_titles(), ["Second"])
            self.assertEqual(self.random_titles(), ["Second"])
            scan.assert_called_once()

    def test_refresh_finds_first_addition_even_if_random_ran_while_scan_was_pending(self):
        self.assertEqual(self.random_titles(), [])
        self.second.write_bytes(b"second")
        self.queue_scan()
        self.random_titles()
        self.finish_scan()
        self.assertEqual(self.random_titles(), ["Second"])

    def test_refresh_drops_deleted_catalog_local_path_but_preserves_outside_file(self):
        folder = self.library / "Patched ROMs"
        folder.mkdir()
        removed = folder / self.first.name
        removed.write_bytes(b"removed")
        self.second.write_bytes(b"outside")
        first, second = self.app.hack_catalog
        first["local_rom_path"] = str(removed)
        second["local_rom_path"] = str(self.second)
        self.assertEqual(self.random_titles(), ["First", "Second"])
        removed.unlink()
        self.queue_scan()
        self.finish_scan()
        self.assertFalse(self.app._catalog_game_has_downloaded_rom(first, probe_direct_paths=False))
        self.assertTrue(self.app._catalog_game_has_downloaded_rom(second, probe_direct_paths=False))
        self.assertEqual(self.random_titles(), ["Second"])

    def test_expired_inventory_cannot_be_extended_by_reusing_old_refresh(self):
        self.first.write_bytes(b"first")
        self.queue_scan()
        self.finish_scan()
        self.assertEqual(self.random_titles(), ["First"])
        self.first.rename(self.library / "First.bak")
        self.second.write_bytes(b"second")
        with patch.object(tracker.time, "monotonic", return_value=tracker.time.monotonic() + 301):
            self.assertEqual(self.random_titles(), ["Second"])

    def test_older_game_library_scan_cannot_publish_over_completed_refresh(self):
        self.first.write_bytes(b"first")
        scan = tracker.rom_builder_scan_existing_roms

        def delayed_walk(root, **options):
            snapshot = scan(root, **options)
            if self.first.exists():
                self.first.rename(self.library / "First.bak")
                self.second.write_bytes(b"second")
                self.queue_scan()
                self.finish_scan()
            return snapshot

        with patch.object(tracker, "rom_builder_scan_existing_roms", side_effect=delayed_walk):
            self.app._catalog_game_has_downloaded_rom(self.app.hack_catalog[0])
        self.assertEqual(self.random_titles(), ["Second"])

    def test_filter_repaint_cannot_replace_pending_refresh_with_stale_index(self):
        self.write_stale_index()
        self.second.write_bytes(b"second")
        self.queue_scan()
        self.queue_scan(force=False)
        self.finish_scan()
        self.assertEqual(self.random_titles(), ["Second"])

    def test_opening_catalog_with_stale_index_does_not_feed_random(self):
        self.write_stale_index()
        self.second.write_bytes(b"second")
        with patch.object(tracker, "rom_builder_scan_existing_roms",
                          wraps=tracker.rom_builder_scan_existing_roms) as scan:
            self.queue_scan(force=False)
            self.finish_scan()
            self.app._catalog_game_has_downloaded_rom(self.app.hack_catalog[1], probe_direct_paths=False)
            scan.assert_not_called()
            self.assertEqual(self.random_titles(), ["Second"])
            self.assertEqual(self.random_titles(), ["Second"])
            scan.assert_called_once()

    def test_refresh_covers_the_same_folders_as_play_and_keeps_patch_index_root(self):
        patched = self.library / "Patched ROMs"
        patched.mkdir()
        self.first.write_bytes(b"first")
        nested = patched / "Another Name.sfc"
        nested.write_bytes(b"second")
        (patched / "_library_index.json").write_text(json.dumps(
            {"entries": {"22": {"output_path": nested.name}}}
        ), encoding="utf-8")
        self.assertEqual(self.random_titles(), ["First", "Second"])
        with patch.object(tracker, "rom_builder_scan_existing_roms",
                          wraps=tracker.rom_builder_scan_existing_roms) as scan:
            self.queue_scan()
            self.finish_scan()
            self.assertEqual(self.random_titles(), ["First", "Second"])
            self.assertEqual(self.random_titles(), ["First", "Second"])
            scan.assert_called_once()
        for game, path in zip(self.app.hack_catalog, (self.first, nested)):
            self.assertEqual(self.app._resolve_local_rom_path(game, "RetroArch")[0], path)

    def test_duplicate_outside_patch_folder_cannot_fail_random_launch(self):
        patched = self.library / "Patched ROMs"
        patched.mkdir()
        (patched / self.second.name).write_bytes(b"copy")
        self.second.write_bytes(b"original")
        self.queue_scan()
        self.finish_scan()
        with self.assertRaisesRegex(RuntimeError, "Multiple ROMs"):
            self.app._resolve_local_rom_path(self.app.hack_catalog[1], "RetroArch")
        self.assertEqual(self.random_titles(), [])
        self.second.unlink()
        self.queue_scan()
        self.finish_scan()
        self.assertEqual(self.random_titles(), ["Second"])

    def test_local_playable_extensions_do_not_change_builder_scan(self):
        paths = (self.first.with_suffix(".FIG"), self.second.with_suffix(".bin"))
        for game, path in zip(self.app.hack_catalog, paths):
            path.write_bytes(b"game")
            self.assertEqual(self.app._resolve_local_rom_path(game, "RetroArch")[0], path)
        self.assertEqual(tracker.rom_builder_scan_existing_roms(self.library), {})
        self.assertEqual(self.random_titles(), ["First", "Second"])
        self.queue_scan()
        self.finish_scan()
        self.assertEqual(self.random_titles(), ["First", "Second"])
        self.app.hack_catalog[0]["local_rom_path"] = str(paths[0])
        paths[0].unlink()
        self.queue_scan()
        self.finish_scan()
        self.assertEqual(self.random_titles(), ["Second"])
        self.assertFalse(self.app._catalog_game_has_downloaded_rom(
            self.app.hack_catalog[0], probe_direct_paths=False))


if __name__ == "__main__":
    unittest.main()

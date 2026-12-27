"""MiSTer launch regression checks with synthetic bridge replies."""
import json
import queue
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


CHICANERY = "/media/fat/games/SNES/SMW Stream Tracker/Chicanery [SMWC 33810].sfc"
GENERIC = "memory://SUPER MARIOWORLD.sfc"


class Bridge:
    def __init__(self):
        self.info = ["MiSTer"]
        self.title = "SUPER MARIOWORLD"
        self.checksum = 0x1234

    def send(self, message):
        self.request = json.loads(message)

    def recv(self):
        if self.request["Opcode"] == "Info":
            return json.dumps({"Results": self.info})
        assert self.request["Opcode"] == "GetAddress"
        address, size = self.request["Operands"]
        if address == "7FC0" and self.title:
            return (self.title.encode("ascii").ljust(21, b" ") + bytes(7)
                    + (self.checksum ^ 0xFFFF).to_bytes(2, "little")
                    + self.checksum.to_bytes(2, "little"))
        return bytes(int(size, 16))

    def close(self):
        pass


class MisterLaunchTitleTests(unittest.TestCase):
    def setUp(self):
        self.bridge = Bridge()
        self.events = queue.Queue()
        config = dict(tracker.DEFAULT_CONFIG, selected_platform="MiSTer",
                      active_mister_profile="Multisystem 2", mister_host="test.invalid")
        key = tracker.platform_mapping_key(config, "MiSTer")
        config["platform_last_roms"] = {key: {"path": "/media/fat/games/SNES/Old.sfc"}}
        self.worker = w = tracker.TrackerWorker(config, self.events)
        self.files = {}
        w.write_text_file = self.files.__setitem__
        w.log = Mock()
        w.reset_all_timers_for_new_rom = Mock()
        self.game = dict(title="Chicanery", smwc_id="33810", total_exits=12, author="Test")
        w.hack_catalog = [self.game]
        w.database = {"supermarioworld": [dict(title="Copy A"), dict(title="Copy B")]}
        self.enterContext(patch.object(tracker, "find_non_smw_rom_record", return_value=None))

    def launch(self, game=None, path=CHICANERY):
        self.worker.notify_catalog_launch(game or self.game, path)
        self.worker.process_commands()

    def poll(self):
        return self.worker.get_loaded_rom_path(self.bridge)

    def test_connection_loop_uses_launched_identity_for_stats_dashboard_and_obs(self):
        w = self.worker
        w.start_qusb2snes_if_needed = Mock()
        w.connect_to_fxpak = Mock(return_value=(self.bridge, "MiSTer"))
        for method in ("save_current_level_progress", "save_current_game_time",
                       "save_current_death_count", "write_session_recovery_checkpoint",
                       "update_timer_files", "_poll_amk_slot"):
            setattr(w, method, Mock())
        w.read_game_state = Mock(side_effect=lambda ws: w.stop_event.set())
        w.stabilize_live_state = Mock(return_value=None)
        app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.config = dict(w.config, platform_rom_mappings={})
        app.worker = w
        app.platform_var = Mock()
        app.platform_var.get.return_value = "MiSTer"
        app.status_var = Mock()
        app._remember_last_launched_hack = Mock()
        app._finish_hot_potato_launch = Mock()
        result = dict(device="MiSTer", confirmation="rom", path=CHICANERY, host="test.invalid")
        with patch.object(tracker, "save_config"):
            app._finish_catalog_game_launch(self.game, result, None)
        w._run_connection(w.database)
        games = [event for event in self.events.queue if event["type"] == "game"]
        self.assertEqual([event["title"] for event in games], ["Chicanery"])
        self.assertEqual(self.files["hack_name.txt"], "Chicanery")
        self.assertEqual(w.current_total, self.game["total_exits"])
        self.assertEqual(w.current_rom_key, w.make_rom_save_key(CHICANERY))
        self.assertEqual(w.current_hack_record["smwc_id"], "33810")
        self.assertFalse(w.pending_catalog_launch_game)
        with patch.object(tracker.time, "monotonic", return_value=tracker.time.monotonic()+3600):
            self.assertEqual(self.poll(), CHICANERY)

    def test_two_app_launches_with_identical_headers_have_different_keys(self):
        self.launch()
        first = self.poll()
        other = "/media/usb0/games/SNES/Next Hack.smc"
        self.launch(dict(title="Next Hack", total_exits="Unknown"), other)
        second = self.poll()
        self.assertEqual((first, second), (CHICANERY, other))
        self.assertNotEqual(self.worker.make_rom_save_key(first), self.worker.make_rom_save_key(second))

    def test_generic_header_alone_never_resurrects_the_saved_hint(self):
        self.assertEqual(self.poll(), GENERIC)
        self.bridge.info.append("NO_ROM_READ")
        self.assertEqual(self.poll(), "")

    def test_generic_header_is_not_an_alias_for_a_non_smw_launch(self):
        self.launch(dict(title="Other Game", _non_smw_rom=True), "/media/fat/Other Game.sfc")
        self.assertEqual(self.poll(), GENERIC)

    def test_matching_custom_title_and_filename_retain_the_catalog_id(self):
        self.launch()
        self.bridge.title = "CHICANERY"
        self.assertEqual(self.poll(), CHICANERY)
        self.bridge.info.append("Chicanery [SMWC 33810].sfc")
        self.assertEqual(self.poll(), CHICANERY)

    def test_header_to_unreadable_bridge_cannot_reuse_the_title(self):
        self.launch()
        self.assertEqual(self.poll(), CHICANERY)
        self.bridge.info.append("NO_ROM_READ")
        self.assertEqual(self.poll(), "")

    def test_explicit_path_wins_and_invalidates_the_old_launch(self):
        self.launch()
        self.bridge.info.append(CHICANERY)
        self.assertEqual(self.poll(), CHICANERY)
        self.bridge.info.pop()
        self.assertEqual(self.poll(), CHICANERY)
        other = "/media/fat/games/SNES/Other.sfc"
        self.bridge.info.append(other)
        self.assertEqual(self.poll(), other)
        self.bridge.info.pop()
        self.assertEqual(self.poll(), GENERIC)

    def test_a_distinct_title_beats_the_launch_even_on_the_first_poll(self):
        self.launch()
        self.bridge.title = "Other Game"
        self.assertEqual(self.poll(), "memory://Other Game.sfc")
        self.bridge.title = "SUPER MARIOWORLD"
        self.assertEqual(self.poll(), GENERIC)

    def test_changed_checksum_breaks_the_binding_even_with_the_same_title(self):
        self.launch()
        self.assertEqual(self.poll(), CHICANERY)
        self.bridge.checksum += 1
        self.assertEqual(self.poll(), GENERIC)

    def test_lost_connection_during_header_read_is_not_a_blank_cartridge(self):
        self.launch()
        self.assertEqual(self.poll(), CHICANERY)
        with patch.object(self.worker, "read_memory", side_effect=ConnectionResetError):
            with self.assertRaises(ConnectionResetError):
                self.poll()
        self.assertEqual(self.poll(), CHICANERY)
        self.bridge.checksum += 1
        self.assertEqual(self.poll(), GENERIC)

    def test_no_game_ends_a_live_binding_but_allows_initial_load_time(self):
        self.launch()
        self.bridge.title = ""
        self.assertEqual(self.poll(), "")
        self.bridge.title = "SUPER MARIO WORLD"
        self.assertEqual(self.poll(), CHICANERY)
        self.bridge.title = ""
        self.assertEqual(self.poll(), "")
        self.bridge.title = "SUPER MARIO WORLD"
        self.assertEqual(self.poll(), "memory://SUPER MARIO WORLD.sfc")

    def test_profile_change_invalidates_the_launch(self):
        self.launch()
        self.assertEqual(self.poll(), CHICANERY)
        self.worker.config["active_mister_profile"] = "Nano"
        self.assertEqual(self.poll(), GENERIC)
        self.worker.config["active_mister_profile"] = "Multisystem 2"
        self.assertEqual(self.poll(), GENERIC)

    def test_expired_unobserved_launch_is_not_trusted(self):
        self.worker.notify_catalog_launch(self.game, CHICANERY)
        with patch.object(tracker.time, "monotonic", return_value=tracker.time.monotonic()+60):
            self.worker.process_commands()
            self.assertEqual(self.poll(), GENERIC)

    def test_wram_only_needs_a_confirmed_launch_and_live_memory(self):
        self.bridge.info.append("NO_ROM_READ")
        self.launch()
        self.assertEqual(self.poll(), CHICANERY)
        with patch.object(self.worker, "read_memory", side_effect=OSError):
            self.assertEqual(self.poll(), "")
        self.assertEqual(self.poll(), "")

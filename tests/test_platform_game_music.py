"""Exercise the startup filename, music slot and dashboard with simulated devices."""
import json
import queue
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
import smw_game_audio as audio
import smw_game_music as music
from smw_live_rom import local_candidate
from smw_music_live_ui import LiveMusicUI


class PlatformGameMusicTests(unittest.TestCase):
    def setUp(self):
        # Run the file scan and audio source discovery immediately. The live
        # memory reader still uses its own real executor with a fake socket.
        def immediate(*, target, args, **kwargs):
            return SimpleNamespace(start=lambda: target(*args))

        jobs = SimpleNamespace(Thread=immediate)
        self.enterContext(patch.object(music, "threading", jobs))
        self.enterContext(patch.object(audio, "threading", jobs))
        self.enterContext(patch.object(tracker, "find_non_smw_rom_record", return_value=None))
        self.scan = self.enterContext(patch.object(music, "analyze_file", return_value=(
            "a" * 64, {75: ("c" * 64,), 80: ("d" * 64,), 85: ("e" * 64,)}
        )))
        self.enterContext(patch.object(music, "fetch_catalog", return_value={
            "c" * 64: {"title": "Known", "submission_id": "25"},
            "f" * 64: {"title": "Another song", "submission_id": "27"},
        }))
        self.connect = self.enterContext(patch.object(tracker.websocket, "create_connection"))
        self.socket = self.connect.return_value

    def attach(self, platform, device):
        self.device = device
        config = dict(selected_platform=platform, fxpak_websocket_url="ws://test.invalid:4321",
                      platform_last_roms={platform: {"path": "Previous.sfc"}})
        config[audio.SOURCE] = "application|game.exe"
        config[audio.MEMORY] = {"a" * 64 + ":50": {"title": "Saved", "submission_id": "26"}}
        worker = self.worker = tracker.TrackerWorker(config, queue.Queue())
        self.addCleanup(worker._stop_amk_reader)
        worker.write_text_file = worker.log = worker.reset_both_livesplits = Mock()
        self.source = {"token": config[audio.SOURCE], "is_browser": False}
        app = self.app = SimpleNamespace(
            config=config, worker=worker, shutdown_in_progress=False, root=Mock(),
            music_index_details={"cloud_only": True}, music_identifier_poll_after_id=None,
            music_identifier_thread=None, music_identifier_streamerbot_request=None,
            music_identifier_queued_streamerbot_request=None, music_identifier_state="listening",
            music_identifier_cancel_event=worker.stop_event, _refresh_obs_widget_state=Mock(),
            _resolve_streamerbot_song_audio_source=Mock(return_value=self.source),
            _start_music_identifier=Mock(), _open_smwcentral_music_player=Mock(),
        )
        live = self.live = LiveMusicUI.__new__(LiveMusicUI)
        live.app, live.state, live.line, live.sharing = app, None, Mock(), Mock()
        live.sharing.status.return_value = {"enabled": False}
        live.game = music.GameMusic()
        app.game_audio = audio.GameAudio(app, live.game, Mock())
        app._start_music_identifier.side_effect = lambda **kw: app.game_audio.begin(**kw) or True
        self.load("Lucky", "32513")

    def load(self, title, smwc_id):
        w = self.worker
        path = f"/All_Hacks/{title}.sfc"
        local = f"C:/Games/{title}.sfc"
        game = dict(title=title, smwc_id=smwc_id, total_exits=10, author="Test",
                    rom_path=path, local_rom_path=local)
        w.hack_catalog = [game]
        w.database = {tracker.normalize_title(title): [game]}
        bridge = Mock()
        if w.config["selected_platform"] == "RetroArch":
            w.get_retroarch_network_status = Mock(return_value=f"GET_STATUS PLAYING snes,{title}")
            bridge.recv.side_effect = AssertionError("The live RetroArch name takes precedence")
        else:
            bridge.recv.return_value = json.dumps({"Results": [self.device, path]})
        active = w.get_loaded_rom_path(bridge)
        w.previous_rom_path = active
        w.reset_all_timers_for_new_rom()
        w.current_rom_key = w.make_rom_save_key(active)
        w.refresh_current_hack_metadata()
        self.assertEqual(w.current_hack_title, title)
        self.assertEqual(local_candidate(w), (local, ""))
        self.live.tick()
        self.scan.assert_called_with(local, "")
        self.live.tick()
        self.assertTrue(w.amk_tracking_enabled)
        self.assertIsNone(self.live.state)

    def sample(self, mode, slot, room=257):
        worker = self.worker
        self.socket.recv.return_value = bytes([slot])
        raw = dict(mode=mode, level_number=room, translevel=3, music_track=slot)
        for _ in range(5):
            reader = worker._amk_reader
            if reader and reader.pending:
                reader.pending.result(timeout=2)
            worker._poll_amk_slot(raw, self.device)
        for _ in range(4):
            self.app.game_audio.since -= 2
            self.live.tick()
        self.assertEqual(self.live.state["slot"], slot)
        return self.live.dashboard_song()

    def check_music(self):
        known = ("Known", music.details_url("25"))
        saved = ("Saved", music.details_url("26"))
        self.assertEqual(self.sample(7, 75), known)
        self.assertEqual(self.sample(tracker.OVERWORLD_MODE, 80), saved)
        self.assertEqual(self.sample(tracker.LEVEL_MODE, 75), known)
        self.live.play_current_song()
        self.app._open_smwcentral_music_player.assert_called_once_with(known[1])
        self.assertEqual(self.sample(tracker.LEVEL_MODE, 80, room=300), saved)
        self.app._resolve_streamerbot_song_audio_source.assert_not_called()
        self.app._start_music_identifier.assert_not_called()
        self.assertEqual(self.connect.call_args.args[0], "ws://test.invalid:4321")
        requests = [json.loads(call.args[0]) for call in self.socket.send.call_args_list]
        self.assertEqual(requests[1]["Operands"], [self.device])
        self.assertEqual(requests[2]["Operands"], [tracker.AMK_SLOT_ADDRESS, "1"])
        self.sample(tracker.LEVEL_MODE, 85, room=301)
        self.app._start_music_identifier.assert_called_once_with(source=self.source, automatic=True)

    def test_fxpak_already_running_on_card(self):
        self.attach("FXPAK Pro", "SD2SNES")
        self.check_music()

    def test_retroarch_already_running_without_extension(self):
        self.attach("RetroArch", "RetroArch")
        self.check_music()

    def test_same_room_and_slot_in_a_different_rom_cannot_reuse_the_old_match(self):
        for platform, device in (("FXPAK Pro", "SD2SNES"), ("RetroArch", "RetroArch")):
            with self.subTest(platform=platform):
                self.scan.return_value = ("a" * 64, {80: ("d" * 64,)})
                self.attach(platform, device)
                self.assertEqual(self.sample(tracker.LEVEL_MODE, 80)[0], "Saved")
                self.scan.return_value = ("b" * 64, {80: ("f" * 64,)})
                self.load("Chicanery", "33810")
                self.assertEqual(self.sample(tracker.LEVEL_MODE, 80)[0], "Another song")
                self.app._start_music_identifier.assert_not_called()

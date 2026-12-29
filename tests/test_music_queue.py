"""Exercise the actual tracker poll loop and SPC controls without a network or audio."""
import json
import shutil
import subprocess
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker
from smw_music_queue import MusicQueue
from smw_game_music import details_url

TRACKS = [dict(title=f"Test {n}", submission_id=str(n)) for n in (11, 22, 33)]
PLAY = dict(ready=True, playing=True, volume=37, progress=.5)
END = dict(ready=True, playing=False, ended=True, volume=37, progress=1.)


class MusicQueueTests(unittest.TestCase):
    def setUp(self):
        app = self.app = tracker.TrackerApp.__new__(tracker.TrackerApp)
        app.root = Mock()
        app.app_language = "en"
        app.smwcentral_webview_process = app.smwcentral_spc_overlay_poll_after_id = None
        app.smwcentral_spc_ready_signal_path = app.smwcentral_spc_profile_dir = None
        app.smwcentral_spc_overlay_host = None
        app.smwcentral_spc_native_state = {}
        app._create_smwcentral_spc_popup_payload = Mock(return_value={})
        app._read_smwcentral_spc_state = Mock(return_value={})
        app._refresh_obs_widget_state = Mock()
        app._music_queue = self.q = MusicQueue(app, self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(tracker, "IS_WINDOWS", False))
        self.start = self.enterContext(patch.object(tracker.subprocess, "Popen", side_effect=self.start_player))
        self.calls = []

    def start_player(self, command, **kwargs):
        url, language, mode, payload = tracker._smwcentral_webview_values_from_arguments(command)
        self.calls.append((url, mode, payload))
        proc = Mock()
        proc.poll.return_value = None
        return proc

    def poll(self, state):
        app = self.app
        app._read_smwcentral_spc_state.side_effect = [state, {}]
        app.root.after.reset_mock()
        app._watch_smwcentral_spc_player_process()
        app._read_smwcentral_spc_state.side_effect = None
        self.assertLessEqual(app.root.after.call_count, 1)

    def test_progress_and_pause_cannot_skip_and_player_changes_once_on_end(self):
        q = self.q
        q.append(TRACKS)
        self.start.assert_not_called()
        self.assertTrue(q.play())
        proc = self.app.smwcentral_webview_process
        for state in [END, PLAY, {}, dict(ready=False, verification_required=True),
                      dict(PLAY, progress=1.), dict(END, ended=False), dict(END, looping=True)]:
            self.poll(state)
            self.assertEqual(q.current, 0)
        self.poll(END)
        self.assertEqual(q.current, 1)
        proc.terminate.assert_called_once()
        self.assertFalse(q.observe(proc, END))
        self.assertEqual(self.calls[-1], (details_url(22), "spc_player", dict(queued=True, volume=37)))
        for i in [2, None]:
            self.poll(PLAY)
            self.poll(END)
            self.assertEqual(q.current, i)
        self.poll(END)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(q.position, 2)
        self.assertFalse(q.failed)
        self.assertEqual(len(q.tracks), 3)

    def test_reject_duplicate_previews_in_same_batch_later_additions_and_loaded_lists(self):
        q = self.q
        alias = dict(TRACKS[0], title="Alternate name", submission_id=11, spc_filename="other.spc")
        self.assertEqual(q.append([TRACKS[0], alias]), 1)
        self.assertEqual(q.append([alias]), 0)
        self.assertEqual(q.append([alias, *TRACKS]), 2)
        self.assertEqual([t["title"] for t in q.tracks], [t["title"] for t in TRACKS])
        q.replace([*TRACKS, alias])
        self.assertEqual(len(q.tracks), 3)
        q.play()
        self.assertEqual(q.append([alias]), 0)
        self.assertEqual(q.current, 0)
        self.assertEqual(q.next_index, 1)
        self.assertEqual(len(self.calls), 1)

    def test_adding_a_standalone_song_to_the_playlist_does_not_play_it_twice(self):
        self.app._open_smwcentral_music_player(details_url(11), inline=True)
        self.poll(PLAY)
        self.q.append(TRACKS)
        self.assertEqual(self.q.current, 0)
        self.poll(END)
        self.assertEqual(self.q.current, 1)
        self.assertEqual(len(self.calls), 2)

    def test_order_and_current_song_survive_edits(self):
        q = self.q
        q.append(TRACKS)
        q.play(0)
        q.move(0, 2)
        self.assertEqual(q.current, 2)
        q.remove(0)
        self.assertEqual(q.current, 1)
        q.move(1, 0)
        self.app._send_smwcentral_spc_command("next")
        self.assertEqual(q.current, 1)
        self.assertEqual([row[0] for row in self.calls], [details_url(11), details_url(33)])
        self.assertFalse(q.has_next)
        q.remove(1)
        self.assertIsNone(self.app.smwcentral_webview_process)
        self.assertFalse(q.active)

    def test_shuffle_is_a_complete_pass_and_does_not_rearrange_the_saved_list(self):
        q = self.q
        q.append(TRACKS)
        q.toggle_shuffle()
        original = list(q.tracks)
        with patch("smw_music_queue.random.randrange", return_value=2):
            q.play()
        self.assertEqual(q.current, 2)
        observed = []
        for _ in TRACKS:
            observed.append(q.current)
            planned = q.next_index
            self.poll(PLAY)
            self.poll(END)
            self.assertEqual(q.current, planned)
        self.assertEqual(sorted(observed), [0, 1, 2])
        self.assertEqual(original, q.tracks)
        self.assertFalse(q.active)
        self.assertEqual(len(self.calls), 3)
        q.play(1)
        self.assertEqual(q.current, 1)

    def test_repeat_all_obeys_stop_and_only_wraps_while_enabled(self):
        q = self.q
        q.replace(TRACKS)
        q.play()
        q.toggle_repeat_all()
        self.assertEqual(len(self.calls), 1)
        for i in (1, 2, 0, 1, 2):
            self.assertEqual(q.next_index, i)
            self.poll(PLAY)
            self.poll(END)
            self.assertEqual(q.current, i)
        q.toggle_repeat_all()
        self.assertFalse(q.has_next)
        self.poll(PLAY)
        self.poll(END)
        self.assertFalse(q.active)
        q.toggle_repeat_all()
        q.replace(TRACKS[:1])
        q.play()
        owner = self.app.smwcentral_webview_process
        self.poll(PLAY)
        self.poll(END)
        self.assertEqual(q.current, 0)
        self.assertIsNot(self.app.smwcentral_webview_process, owner)
        self.app._stop_smwcentral_webview_process()
        self.assertFalse(q.has_next)
        self.assertFalse(q.next())

    def test_shuffled_loop_does_not_repeat_a_song_across_passes(self):
        q = self.q
        q.replace(TRACKS)
        q.play()
        q.toggle_shuffle()
        q.toggle_repeat_all()
        self.assertEqual(len(self.calls), 1)
        for _ in range(5):
            seen = set()
            for _ in TRACKS:
                self.assertNotIn(q.current, seen)
                seen.add(q.current)
                planned = q.next_index
                self.assertNotEqual(planned, q.current)
                self.assertTrue(q.next())
                self.assertEqual(q.current, planned)
            self.assertEqual(seen, {0, 1, 2})
        q.toggle_shuffle()
        q.toggle_repeat_all()
        self.assertEqual(q.next_index, 1 if q.current == 0 else 0)

    def test_remove_current_plays_planned_song_even_in_shuffle_or_repeat(self):
        q = self.q
        q.append(TRACKS)
        q.toggle_shuffle()
        q.play(1)
        following = q.tracks[q.next_index]
        q.remove(1)
        self.assertEqual(q.tracks[q.current], following)
        q.toggle_repeat_all()
        q.remove(q.current)
        self.assertEqual(q.next_index, 0)
        q.remove(0)
        self.assertFalse(q.active)
        self.assertFalse(q.has_next)
        self.assertIsNone(self.app.smwcentral_webview_process)

    def test_repeat_switch_and_reordering_keep_the_up_next_song_in_shuffle(self):
        q = self.q
        q.append(TRACKS)
        q.play()
        with patch("smw_music_queue.random.choice", side_effect=lambda choices: choices[-1]):
            q.toggle_shuffle()
            self.assertEqual(q.next_index, 2)
            q.move(2, 1)
            q.toggle_repeat_all()
            self.assertEqual(q.next_index, 1)
            q.next()
            self.assertEqual(self.calls[-1][0], details_url(33))

    def test_stop_clear_replace_and_an_unrelated_play_prevent_advance(self):
        q = self.q
        for action in [q.clear, self.app._stop_smwcentral_webview_process, lambda: q.replace(TRACKS),
                       lambda: self.app._open_smwcentral_music_player(details_url(99), inline=True)]:
            q.replace(TRACKS)
            q.play(0)
            self.poll(PLAY)
            old = self.app.smwcentral_webview_process
            action()
            self.assertFalse(q.observe(old, END))
            self.assertFalse(q.active)
            self.assertFalse(q.next())

    def test_add_after_standalone_song_but_not_radio(self):
        app, q = self.app, self.q
        app._open_smwcentral_music_player(details_url(44), inline=True)
        self.poll(PLAY)
        q.append(TRACKS)
        self.assertTrue(q.has_next)
        self.assertIsNone(q.current)
        self.assertEqual(len(self.calls), 1)
        self.poll(END)
        self.assertEqual(q.current, 0)
        self.assertEqual(self.calls[-1][0], details_url(11))
        q.clear()
        app._open_smwcentral_radio(inline=True)
        self.poll(PLAY)
        q.append(TRACKS)
        self.poll(END)
        self.assertFalse(q.active)
        self.assertEqual(self.calls[-1][1], "radio")

    def test_exited_process_keeps_failed_entry_for_retry(self):
        self.q.append(TRACKS)
        self.q.play(1)
        self.app.smwcentral_webview_process.poll.return_value = 1
        self.poll({})
        self.assertFalse(self.q.active)
        self.assertTrue(self.q.failed)
        self.assertEqual(self.q.position, 1)
        self.assertEqual(len(self.calls), 1)
        self.q.play(1)
        self.assertFalse(self.q.failed)
        self.assertEqual(self.q.current, 1)


class PlayerClockTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Requires Node to simulate the player controls")
    def test_actual_js_distinguishes_pause_seek_loop_finish_and_replay(self):
        scripts = dict(read=tracker._smwcentral_native_spc_state_javascript())
        for command in ("toggle", "restart", "seek"):
            scripts[command] = tracker._smwcentral_native_spc_command_javascript({"action": command, "value": 1})
        check = """
        const assert = require('node:assert/strict');
        let ms=0, time='0:00', running=true, loop=false;
        const performance = {now:()=>ms}, window={}, title={textContent:'Demo'}, pause={
            classList:{contains:()=>!running},click:()=>{running=false}
        };
        const player={
            querySelectorAll:sel=>sel==='.track-info h2.title' ? [title] : [],
            querySelector:sel=>({
                '.track-info':title, '.track-time-elapsed':{textContent:time}, '.track-duration':{textContent:'0:10'},
                '.pause':pause,'.play':{click:()=>{running=true}},
                '.restart':{classList:{contains:()=>true},click:()=>{time='0:00';running=true}},
                '.seek':{getBoundingClientRect:()=>({width:1,height:1}),dispatchEvent:()=>{}},
                '#spc-player-loop':{checked:loop}
            })[sel]
        };
        class MouseEvent {}
        const document={querySelectorAll:()=>[player],querySelector:()=>null};
        const read=()=>eval(s.read);
        assert.equal(read().playing,true);
        ms=9800;time='0:09';read();
        eval(s.toggle);ms=30000;assert.equal(read().ended,false);
        eval(s.seek);time='0:10';assert.equal(read().ended,false);
        eval(s.restart);read();ms+=10000;time='0:10';running=false;
        assert.equal(read().ended,true);
        eval(s.restart);assert.equal(read().ended,false);
        loop=true;ms+=10000;assert.equal(read().ended,false);
        loop=false;time='0:09';ms+=9000;read();
        time='0:00';running=false;ms+=1000;
        assert.equal(read().ended,true);
        """
        result = subprocess.run([shutil.which("node"), "-"],
                                input=("const s="+json.dumps(scripts)+";\n"+check).encode(),
                                timeout=12, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode()[:900])

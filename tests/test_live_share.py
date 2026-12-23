"""Offline tests for broadcaster login, scheduling and public snapshots."""

import io
import json
import threading
import unittest
from unittest import mock
from urllib import error, parse

import smw_live_share as live


BASE = "https://example.invalid"
API = BASE + "/v1/live"
STATE = {
    "hack": "A Game", "rom": "0123456789abcdef",
    "level": 511, "room": 65535, "slot": 255,
    "song": {"title": "Gold/Silver", "submission_id": "123"},
}
DEVICE = {
    "verification_uri": "https://www.twitch.tv/activate?public=true&device-code=ABCD",
    "user_code": "ABCD", "device_code": "private", "interval": 5, "expires_in": 600,
}
TOKENS = {"access_token": "a", "refresh_token": "r+/%"}
IDENTITY = {"login": "test", "client_id": "public", "scopes": []}
ACK = {"ok": True, "channel": "test"}


class LiveTests(unittest.TestCase):
    @mock.patch.object(live, "_request")
    def test_viewer_validates_channel_delay_age_and_contents(self, send):
        send.return_value = dict(ACK, state=STATE, age_seconds=121)
        result = live.fetch_channel(BASE + "/", " @Test ", 120)
        self.assertEqual(send.return_value, result)
        send.assert_called_once_with(API + "/channel/test?delay=120")
        send.return_value = dict(ACK, state=None, age_seconds=0)
        self.assertIsNone(live.fetch_channel(BASE, "test", 120)["state"])
        for change in ({"channel": "other"}, {"age_seconds": 55}, {"age_seconds": float("nan")},
                       {"ok": 1}, {"state": dict(STATE, level=True)}):
            send.return_value = {**ACK, "state": STATE, "age_seconds": 3, **change}
            with self.assertRaises(RuntimeError):
                live.fetch_channel(BASE, "test")
        send.reset_mock()
        for args in (("http://example.invalid", "test", 0), (BASE, "test?a", 0),
                     (BASE, "test", True), (BASE, "test", 121), (BASE, "test", -1)):
            with self.assertRaises(ValueError):
                live.fetch_channel(*args)
        send.assert_not_called()

    def test_only_public_game_fields_are_accepted(self):
        self.assertEqual(live._state(STATE), STATE)
        for change in ({"path": "private"}, {"rom": "A Game.sfc"}, {"room": -1},
                       {"hack": "C:/private/file"}, {"hack": "run.zip"}, {"slot": 256},
                       {"song": {"title": "song", "submission_id": "001"}},
                       {"song": {"title": "https://test", "submission_id": "123"}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                live._state(dict(STATE, **change))

    @mock.patch.object(live, "_request")
    def test_overworld_is_explicit_and_never_carries_a_previous_position(self, send):
        level = dict(STATE, level=0, room=0, slot=1)
        for state in (level, dict(level, overworld=True),
                      dict(level, overworld=True, slot=254, song=None)):
            self.assertEqual(live._state(state), state)
            send.return_value = dict(ACK, state=state, age_seconds=20)
            self.assertEqual(live.fetch_channel(BASE, "test", 20)["state"], state)
        for change in ({"overworld": 1}, {"overworld": False}, {"overworld": "true"},
                       {"room": 1}, {"level": 1}, {"room": False}, {"slot": 0},
                       {"slot": 255}, {"slot": True}, {"path": "private"}):
            state = {**level, "overworld": True, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                live._state(state)

    @mock.patch.object(live, "_request")
    def test_title_screen_round_trip_and_labels(self, send):
        from smw_music_live_ui import _label, _now_playing, _submission_link

        screen = dict(STATE, level=0, room=0, slot=21, title_screen=True)
        stock = {"title": "Super Mario World - Title", "stock": True}
        for song in (STATE["song"], stock, None):
            state = dict(screen, song=song)
            self.assertEqual(live._state(state), state)
            send.return_value = dict(ACK, state=state, age_seconds=5)
            self.assertEqual(live.fetch_channel(BASE, "test", 5)["state"], state)
            self.assertIn("Title screen", _label(state))
            self.assertNotIn("Level", _label(state))
            self.assertNotIn("Room", _label(state))
            title = song["title"] if song else "Unidentified track 15"
            self.assertEqual(_now_playing(state), "♪  Title screen · " + title)
            self.assertEqual(bool(_submission_link(state)), song == STATE["song"])

        for change in ({"title_screen": False}, {"title_screen": 1}, {"title_screen": "true"},
                       {"overworld": True}, {"overworld": False}, {"room": 1}, {"level": 1},
                       {"slot": 0}, {"slot": 255}, {"path": "private"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                live._state({**screen, **change})

    @mock.patch.object(live, "_request")
    def test_stock_music_on_levels_and_maps_never_needs_a_submission(self, send):
        stock = {"title": "Super Mario World - Yoshi's Island", "stock": True}
        level = dict(STATE, slot=12, song=stock)
        for state in (level, dict(level, level=0, room=0, overworld=True), STATE):
            self.assertEqual(live._state(state), state)
            send.return_value = dict(ACK, state=state, age_seconds=10)
            self.assertEqual(live.fetch_channel(BASE, "test", 10)["state"], state)
        for change in ({"stock": False}, {"stock": 1}, {"stock": "true"}, {"stock": None},
                       {"submission_id": "123"}, {"url": "link"}, {"title": "Custom"},
                       {"title": "Super Mario World -   "}, {"title": "Super Mario World -x"},
                       {"title": "Super Mario World - C:/private/file"},
                       {"title": "Super Mario World - https://example.net"}, {"title": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                live._state(dict(level, song={**stock, **change}))

    @mock.patch.object(live.request, "build_opener")
    def test_device_polling_and_one_use_refresh(self, opener):
        def response(data):
            return io.BytesIO(json.dumps(data).encode())

        def pending(reason):
            return error.HTTPError(live._TWITCH + "/token", 400, "", {}, response({"message": reason}))

        http = opener.return_value.open
        http.side_effect = [
            response({"client_id": "public"}), response(DEVICE), pending("authorization_pending"),
            pending("slow_down"), response(TOKENS), response(IDENTITY),
            response({"access_token": "b", "refresh_token": "new"}), response(IDENTITY),
            response(ACK),
        ]
        stopped = mock.Mock()
        stopped.is_set.return_value = stopped.wait.return_value = False
        report = mock.Mock()
        publisher = live._Publisher(API, *live._device_login(API, stopped, report))
        self.assertEqual(report.call_args.kwargs["verification_uri"], DEVICE["verification_uri"])
        self.assertEqual(stopped.wait.call_args_list, [mock.call(5), mock.call(5), mock.call(10)])
        publisher.refresh()
        publisher.send(STATE)
        self.assertEqual(publisher.tokens["refresh_token"], "new")
        requests = [call.args[0] for call in http.call_args_list]
        for req in requests:
            self.assertEqual(req.get_header("User-agent"), "SMWStreamTracker")
        self.assertEqual(requests[1].full_url, live._TWITCH + "/device")
        self.assertEqual(requests[1].data, b"client_id=public&scopes=")
        self.assertEqual(parse.parse_qs(requests[6].data.decode()), {
            "grant_type": ["refresh_token"], "refresh_token": ["r+/%"], "client_id": ["public"],
        })
        self.assertEqual(requests[-1].get_header("Authorization"), "Bearer b")
        self.assertEqual(set(json.loads(requests[-1].data)), {"session", "state", "sequence"})
        self.assertIsNone(live._NoRedirect().redirect_request())

    @mock.patch.object(live, "_request")
    def test_reject_untrusted_activation_or_unexpected_identity(self, send):
        send.side_effect = [
            {"client_id": "public"}, dict(DEVICE, verification_uri="https://evil.invalid/activate"),
            dict(IDENTITY, client_id="other"), dict(IDENTITY, scopes=["additional"]),
        ]
        report = mock.Mock()
        with self.assertRaises(ValueError):
            live._device_login(API, threading.Event(), report)
        report.assert_not_called()
        for _ in range(2):
            with self.assertRaises(ValueError):
                live._Publisher(API, "public", TOKENS)

    @mock.patch.object(live, "_request")
    def test_quick_stop_restart_ignores_old_device_reply(self, send):
        entered, release = threading.Event(), threading.Event()

        def network(url, **kwargs):
            if url == API + "/config":
                return {"client_id": "public"}
            entered.set()
            release.wait(2)
            return DEVICE

        send.side_effect = network
        sharing = live.LiveSharing(BASE)
        self.assertFalse(sharing.status()["enabled"])
        sharing.start()
        sharing.start()
        self.assertTrue(entered.wait(2))
        sharing.stop()
        sharing.start()
        sharing.stop()
        release.set()
        sharing.close()
        self.assertEqual(sharing.status(), live._status())
        self.assertEqual(send.call_count, 2)
        self.assertFalse(sharing._thread.is_alive())

    @mock.patch.object(live, "_device_login", return_value=("public", TOKENS))
    @mock.patch.object(live, "_request")
    def test_stop_during_publish_clears_and_does_not_restore_old_status(self, send, login):
        entered, release = threading.Event(), threading.Event()
        posts = []

        def network(url, **kwargs):
            if url == live._TWITCH + "/validate":
                return IDENTITY
            posts.append(kwargs["payload"])
            entered.set()
            release.wait(2)
            return ACK

        send.side_effect = network
        sharing = live.LiveSharing(BASE)
        sharing.start()
        sharing.update(STATE)
        self.assertTrue(entered.wait(2))
        self.assertEqual(sharing.status()["channel"], "test")
        sharing.stop()
        release.set()
        sharing.close()
        self.assertEqual(sharing.status(), live._status())
        self.assertEqual([p["state"] for p in posts], [STATE, None])
        self.assertEqual(posts[0]["session"], posts[1]["session"])
        self.assertEqual(posts[1]["sequence"], 2)
        self.assertNotIn("pause", posts[1])

    @mock.patch.object(live, "time")
    @mock.patch.object(live, "_request")
    def test_coalesce_heartbeat_pause_resume_and_rate_limit(self, send, clock):
        now = 0
        clock.monotonic.side_effect = lambda: now
        sharing = live.LiveSharing(BASE)
        sharing._status = live._status(True)
        sharing._pause_at = 0
        sharing._state = None
        sharing._wake = wake = threading.Event()
        stopped = threading.Event()
        changed = dict(STATE, level=4)
        posts = []

        def network(url, **kwargs):
            if url.endswith("validate"):
                return IDENTITY
            posts.append((now, kwargs["payload"]))
            return ACK

        def advance(delay):
            nonlocal now
            self.assertGreater(delay, 0)
            now += min(1, delay)
            if now == 1:
                sharing.update(STATE)
            if now == 2:
                sharing.update(dict(STATE, level=2))
            if now == 3:
                sharing.update(changed)
            if now == 12:
                sharing.update(None)
                sharing.update(changed)
            if now == 30:
                sharing.update(dict(STATE, hack="/private"))
            if now == 52:
                sharing.update(STATE)
            if now >= 56:
                stopped.set()

        send.side_effect = network
        publisher = live._Publisher(API, "public", TOKENS)
        with mock.patch.object(wake, "wait", side_effect=advance):
            sharing._share(publisher, stopped, wake, mock.Mock())
        publisher.send(None)
        publisher.send(STATE)
        self.assertEqual([t for t, p in posts], [1, 5, 25, 31, 51, 55, 56, 56])
        self.assertEqual([p["state"] for t, p in posts],
                         [STATE, changed, changed, None, None, STATE, None, STATE])
        self.assertEqual([p["sequence"] for t, p in posts], [1, 2, 3, 4, 5, 6, 7, 1])
        self.assertEqual([t for t, p in posts if p.get("pause") is True], [31, 51])
        self.assertEqual(len({p["session"] for t, p in posts[:-1]}), 1)
        self.assertNotEqual(posts[6][1]["session"], posts[7][1]["session"])

    @mock.patch.object(live, "time")
    @mock.patch.object(live, "_request")
    def test_idle_session_validates_hourly_without_publishing(self, send, clock):
        now = 0
        clock.monotonic.side_effect = lambda: now
        sharing = live.LiveSharing(BASE)
        sharing._state = None
        sharing._pause_at = 0
        wake = threading.Event()
        stopped = threading.Event()
        validations = []

        def network(url, **kwargs):
            self.assertEqual(url, live._TWITCH + "/validate")
            validations.append(now)
            if len(validations) == 3:
                stopped.set()
            return IDENTITY

        def advance(delay):
            nonlocal now
            now += delay
            self.assertLessEqual(delay, 3600)

        send.side_effect = network
        publisher = live._Publisher(API, "public", TOKENS)
        with mock.patch.object(wake, "wait", side_effect=advance):
            sharing._share(publisher, stopped, wake, mock.Mock())
        self.assertEqual(validations, [0, 3550, 7100])

    @mock.patch.object(live, "time")
    @mock.patch.object(live, "_request")
    def test_expired_login_then_temporary_outage_resends_only_latest(self, send, clock):
        now = 0
        clock.monotonic.side_effect = lambda: now
        sharing = live.LiveSharing(BASE)
        sharing._status = live._status(True)
        sharing._pause_at = 0
        sharing._state = STATE
        sharing._wake = wake = threading.Event()
        stopped = threading.Event()
        changed = dict(STATE, room=22)
        posts = []

        def network(url, **kwargs):
            if url.endswith("validate"):
                return IDENTITY
            if url.endswith("token"):
                return {"access_token": "second", "refresh_token": "replacement"}
            posts.append((now, kwargs["token"], kwargs["payload"]["state"]))
            if len(posts) == 1:
                raise live._Failure(401)
            if len(posts) == 2:
                sharing.update(changed)
                raise live._Failure(503)
            stopped.set()
            return ACK

        def advance(delay):
            nonlocal now
            now += delay
            self.assertLess(now, 100)

        send.side_effect = network
        publisher = live._Publisher(API, "public", TOKENS)
        with mock.patch.object(wake, "wait", side_effect=advance):
            sharing._share(publisher, stopped, wake, mock.Mock())
        self.assertEqual(posts, [(0, "a", STATE), (4, "second", STATE), (9, "second", changed)])

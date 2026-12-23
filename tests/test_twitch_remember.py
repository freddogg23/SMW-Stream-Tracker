"""Offline regression tests for saved Twitch sign-ins and explicit sharing."""

import threading
import unittest
from unittest import mock

import smw_live_share as live


BASE = "https://live.invalid"
API = BASE + "/v1/live"
CLIENT = "public123"
IDENTITY = {"login": "Player_1", "client_id": CLIENT, "user_id": "17",
            "scopes": [], "expires_in": 3600}
SAVED = {"client_id": CLIENT, "login": "player_1", "refresh_token": "original+/%"}
TOKENS = {"access_token": "temporary", "refresh_token": SAVED["refresh_token"]}
ROTATED = {"access_token": "renewed", "refresh_token": "replacement+/%"}
STATE = {"hack": "Game", "rom": "a" * 16, "level": 3, "room": 242, "slot": 42, "song": None}


class MemoryLogin:
    """Copy on read/write as a real vault would, with no Windows access."""

    def __init__(self):
        self.record = None
        self.writes = []

    def load(self):
        return self.record.copy() if self.record else None

    def save(self, record):
        self.writes.append(record.copy())
        self.record = record.copy()

    def clear(self):
        self.record = None


class RememberTwitchTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryLogin()
        self.config = mock.Mock(return_value={"client_id": CLIENT})
        self.approval = self.enterContext(mock.patch.object(live, "_device_login",
                                                            return_value=(CLIENT, TOKENS)))
        self.refresh = mock.Mock(return_value=ROTATED)
        self.validate = mock.Mock(return_value=IDENTITY)
        self.published = threading.Event()
        self.posts = []
        self.http = self.enterContext(mock.patch.object(live, "_request", side_effect=self.request))

    def request(self, url, **kwargs):
        if url == API + "/config":
            return self.config()
        if url == live._TWITCH + "/token":
            return self.refresh(kwargs["form"])
        if url == live._TWITCH + "/validate":
            return self.validate(kwargs["token"])
        if url == API + "/publish":
            self.posts.append(kwargs)
            self.published.set()
            return {"ok": True, "channel": "player_1"}
        raise AssertionError("Unexpected endpoint")

    def sharing(self):
        sharing = live.LiveSharing(BASE, credentials=self.store)
        self.addCleanup(sharing.close)
        return sharing

    def connect(self, sharing):
        return sharing._connect(API, threading.Event(), mock.Mock(), sharing._login_generation)

    def start_publication(self, sharing):
        self.published.clear()
        sharing.start()
        sharing.update(STATE)
        self.assertTrue(self.published.wait(2), sharing.status())

    def join(self, sharing):
        sharing._thread.join(2)
        self.assertFalse(sharing._thread.is_alive())

    def test_first_approval_stop_restart_and_forget(self):
        first = self.sharing()
        self.start_publication(first)
        self.approval.assert_called_once()
        self.validate.assert_called_once_with(TOKENS["access_token"])
        self.assertEqual(self.store.writes, [dict(SAVED, resume_sharing=True)])
        self.assertEqual(first.status()["saved_login"], "player_1")
        self.assertNotIn(TOKENS["access_token"], str(first.status()))
        self.assertNotIn(TOKENS["refresh_token"], str(first.status()))
        first.stop()
        self.join(first)
        self.assertFalse(first.status()["enabled"])
        self.assertEqual(first.status()["saved_login"], "player_1")
        first.close()

        self.http.reset_mock()
        second = self.sharing()
        second.update(STATE)
        self.assertFalse(second.status()["enabled"])
        self.assertEqual(second.status()["saved_login"], "player_1")
        self.assertFalse(second.status()["channel"])
        self.http.assert_not_called()

        self.start_publication(second)
        self.approval.assert_called_once()  # no second device prompt
        self.refresh.assert_called_once_with({"client_id": CLIENT, "grant_type": "refresh_token",
                                              "refresh_token": SAVED["refresh_token"]})
        self.assertEqual(self.store.record, dict(SAVED, refresh_token=ROTATED["refresh_token"], resume_sharing=True))
        second.forget()
        self.join(second)
        self.assertIsNone(self.store.record)
        self.assertFalse(second.status()["enabled"])
        self.assertFalse(second.status()["saved_login"])
        self.assertEqual([p["payload"]["state"] for p in self.posts], [STATE, None, STATE, None])
        self.assertNotEqual(self.posts[0]["payload"]["session"], self.posts[2]["payload"]["session"])
        self.assertEqual([p["token"] for p in self.posts], ["temporary"] * 2 + ["renewed"] * 2)
        self.assertNotIn("refresh_token", str(self.posts))
        self.assertIsNotNone(self.connect(self.sharing()))
        self.assertEqual(self.approval.call_count, 2)

    def test_live_refresh_persists_the_next_single_use_token_for_another_restart(self):
        self.store.record = SAVED
        latest = {"access_token": "a3", "refresh_token": "r3"}
        self.refresh.side_effect = [ROTATED, latest, {"access_token": "a4", "refresh_token": "r4"}]
        publisher = self.connect(self.sharing())
        publisher.refresh()
        self.assertEqual(publisher.tokens, latest)
        self.assertEqual(self.store.record, dict(SAVED, refresh_token="r3"))
        self.connect(self.sharing())
        self.assertEqual([c.args[0]["refresh_token"] for c in self.refresh.call_args_list],
                         [SAVED["refresh_token"], ROTATED["refresh_token"], "r3"])
        self.assertEqual([set(record) for record in self.store.writes], [set(SAVED)] * 3)
        self.approval.assert_not_called()

    def test_active_refresh_clears_rejected_grant_but_survives_transient_validation_failure(self):
        for error in (400, 401, 503, "wrong account"):
            with self.subTest(error=error):
                self.refresh.side_effect = self.validate.side_effect = None
                self.validate.return_value = IDENTITY
                self.store.record = SAVED
                sharing = self.sharing()
                publisher = self.connect(sharing)
                if error == "wrong account":
                    self.validate.return_value = dict(IDENTITY, login="another_channel")
                elif error == 503:
                    self.validate.side_effect = live._Failure(503)
                else:
                    self.refresh.side_effect = live._Failure(error)
                with self.assertRaises((ValueError, live._Failure)):
                    publisher.refresh()
                self.assertEqual(bool(self.store.record), error == 503)

    def test_invalid_device_identity_is_never_saved_or_published(self):
        for change in ({"client_id": "other"}, {"scopes": ["chat:read"]}, {"login": "bad/login"}):
            with self.subTest(change=change):
                self.validate.return_value = {**IDENTITY, **change}
                sharing = self.sharing()
                sharing.start()
                self.join(sharing)
                self.assertFalse(sharing.status()["enabled"])
                self.assertFalse(self.store.writes)
                self.assertFalse(self.posts)

    def test_invalid_app_configuration_never_releases_saved_refresh_token(self):
        self.store.record = SAVED
        for config in ({}, {"client_id": None}, {"client_id": ""}, {"client_id": "bad/id"}):
            with self.subTest(config=config):
                self.config.return_value = config
                sharing = self.sharing()
                sharing.start()
                self.join(sharing)
                self.assertFalse(sharing.status()["enabled"])
                self.assertEqual(self.store.record, SAVED)
        self.refresh.assert_not_called()
        self.approval.assert_not_called()
        self.assertFalse(self.posts)

    def test_changed_client_id_requires_approval_without_using_old_token(self):
        self.store.record = dict(SAVED, client_id="obsolete")
        self.approval.return_value = None
        self.assertIsNone(self.connect(self.sharing()))
        self.refresh.assert_not_called()
        self.approval.assert_called_once()
        self.assertIsNone(self.store.record)

    def test_rejected_refresh_or_wrong_account_requires_a_fresh_login(self):
        self.approval.return_value = None
        for rejection in (400, 401, {"login": "someone_else"}, {"client_id": "other"},
                          {"scopes": ["chat:read"]}):
            with self.subTest(rejection=rejection):
                self.store.record = SAVED
                self.approval.reset_mock()
                self.refresh.side_effect = live._Failure(rejection) if isinstance(rejection, int) else None
                self.validate.return_value = dict(IDENTITY, **rejection) if isinstance(rejection, dict) else IDENTITY
                sharing = self.sharing()
                self.assertIsNone(self.connect(sharing))
                self.approval.assert_called_once()
                self.assertIsNone(self.store.record)
                self.assertFalse(sharing.status()["saved_login"])
                self.assertFalse(self.posts)

    def test_transient_errors_do_not_prompt_or_discard_the_current_login(self):
        for failure, status in ((self.config, 503), (self.refresh, 0), (self.refresh, 429),
                                (self.refresh, 503), (self.validate, 503)):
            with self.subTest(status=status, stage=failure):
                self.store.record = SAVED
                failure.side_effect = live._Failure(status, "private detail")
                sharing = self.sharing()
                sharing.start()
                self.join(sharing)
                failure.side_effect = None
                expected = ROTATED["refresh_token"] if failure is self.validate else SAVED["refresh_token"]
                self.assertEqual(self.store.record, dict(SAVED, refresh_token=expected))
                self.assertFalse(sharing.status()["enabled"])
                self.assertNotIn("private detail", str(sharing.status()))
        self.assertFalse(self.posts)
        self.approval.assert_not_called()

    def test_unavailable_vault_does_not_block_sharing_or_expose_errors(self):
        self.store.load = mock.Mock(side_effect=OSError("private detail"))
        self.store.save = mock.Mock(side_effect=OSError("private detail"))
        sharing = self.sharing()
        self.assertTrue(sharing.status()["login_notice"])
        self.start_publication(sharing)
        self.assertTrue(sharing.status()["login_notice"])
        self.assertNotIn("private detail", str(sharing.status()))
        self.assertIsNone(self.store.record)

    def test_failed_forget_reports_saved_login_until_removal_succeeds(self):
        self.store.record = SAVED
        sharing = self.sharing()
        with mock.patch.object(self.store, "clear", side_effect=OSError("private detail")):
            sharing.forget()
        self.assertEqual(sharing.status()["saved_login"], SAVED["login"])
        self.assertTrue(sharing.status()["login_notice"])
        self.assertNotIn("private detail", str(sharing.status()))
        sharing.forget()
        self.assertFalse(sharing.status()["saved_login"])
        self.assertFalse(sharing.status()["login_notice"])
        self.http.assert_not_called()

    def test_mid_refresh_stop_retains_successor_but_forget_prevents_resurrection(self):
        for forget in (False, True):
            with self.subTest(forget=forget):
                entered, release = threading.Event(), threading.Event()

                def delayed_refresh(form):
                    entered.set()
                    release.wait(2)
                    return ROTATED

                self.store.record = SAVED
                self.refresh.side_effect = delayed_refresh
                sharing = self.sharing()
                sharing.start()
                sharing.update(STATE)
                try:
                    self.assertTrue(entered.wait(2))
                    (sharing.forget if forget else sharing.stop)()
                finally:
                    release.set()
                self.join(sharing)
                expected = None if forget else dict(SAVED, refresh_token=ROTATED["refresh_token"])
                self.assertEqual(self.store.record, expected)
                self.assertFalse(sharing.status()["enabled"])
                self.assertEqual(sharing.status()["saved_login"], "" if forget else "player_1")
                self.assertFalse(self.posts)
        self.approval.assert_not_called()

    def test_forget_during_first_validation_cannot_restore_login_or_publish(self):
        entered, release = threading.Event(), threading.Event()

        def delayed_validation(token):
            entered.set()
            release.wait(2)
            return IDENTITY

        self.validate.side_effect = delayed_validation
        sharing = self.sharing()
        sharing.start()
        sharing.update(STATE)
        try:
            self.assertTrue(entered.wait(2))
            sharing.forget()
        finally:
            release.set()
        self.join(sharing)
        self.assertFalse(sharing.status()["enabled"])
        self.assertFalse(self.store.writes)
        self.assertFalse(self.posts)

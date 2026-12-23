"""Offline restart tests for the Twitch sharing checkbox."""

import threading
import unittest
from unittest import mock

from tests import test_twitch_remember as remember


class ResumeSharingTests(unittest.TestCase):
    # Share the fake vault and Twitch endpoints without inheriting its tests.
    setUp = remember.RememberTwitchTests.setUp
    request = remember.RememberTwitchTests.request
    sharing = remember.RememberTwitchTests.sharing
    start_publication = remember.RememberTwitchTests.start_publication
    join = remember.RememberTwitchTests.join

    def assert_stays_off(self):
        self.http.reset_mock()
        self.approval.reset_mock()
        app = self.sharing()
        app.resume()
        app.update(remember.STATE)
        self.assertFalse(app.status()["enabled"])
        app.close()
        self.http.assert_not_called()
        self.approval.assert_not_called()

    def test_new_install_and_existing_login_without_opt_in_stay_private(self):
        self.assert_stays_off()
        self.store.record = remember.SAVED.copy()
        self.assert_stays_off()
        self.assertEqual(self.store.record, remember.SAVED)

    def test_close_resumes_on_reopen_but_unchecking_keeps_only_the_login(self):
        first = self.sharing()
        self.start_publication(first)
        first.close()
        self.assertIs(self.store.record["resume_sharing"], True)
        self.assertEqual([p["payload"]["state"] for p in self.posts], [remember.STATE, None])

        self.published.clear()
        second = self.sharing()
        second.resume()
        second.update(remember.STATE)
        self.assertTrue(self.published.wait(2), second.status())
        self.assertTrue(second.status()["enabled"])
        self.assertEqual(second.status()["channel"], remember.SAVED["login"])
        self.approval.assert_called_once()
        self.refresh.assert_called_once()
        self.assertIs(self.store.record["resume_sharing"], True)
        self.assertEqual(self.posts[-1]["token"], remember.ROTATED["access_token"])

        second.stop()
        second.close()
        self.assertFalse(self.store.record.get("resume_sharing"))
        self.assertEqual(self.store.record["refresh_token"], remember.ROTATED["refresh_token"])
        self.assertEqual([p["payload"]["state"] for p in self.posts], [remember.STATE, None] * 2)
        self.assert_stays_off()

    def test_forget_after_resume_prevents_future_sharing(self):
        self.store.record = dict(remember.SAVED, resume_sharing=True)
        app = self.sharing()
        app.resume()
        app.update(remember.STATE)
        self.assertTrue(self.published.wait(2), app.status())
        app.forget()
        app.close()
        self.assertIsNone(self.store.record)
        self.approval.assert_not_called()
        self.assert_stays_off()

    def test_retry_when_offline_is_cancelled_by_unchecking(self):
        self.store.record = dict(remember.SAVED, resume_sharing=True)
        self.config.side_effect = remember.live._Failure(503)
        waiting = threading.Event()
        original_wait = threading.Event.wait

        def wait(event, timeout=None):
            if timeout == 30:
                waiting.set()
            return original_wait(event, timeout)

        app = self.sharing()
        with mock.patch.object(threading.Event, "wait", wait):
            app.resume()
            self.assertTrue(waiting.wait(2))
            self.assertTrue(app.status()["enabled"])
            app.stop()
            self.join(app)
        self.assertEqual(self.store.record, remember.SAVED)
        self.assert_stays_off()

    def test_opt_out_when_vault_cannot_update_removes_login_to_prevent_resume(self):
        self.store.record = dict(remember.SAVED, resume_sharing=True)
        app = self.sharing()
        with mock.patch.object(self.store, "save", side_effect=OSError):
            app.stop()
        self.assertIsNone(self.store.record)
        self.assert_stays_off()

    def test_revoked_grant_or_account_change_cannot_prompt_or_share_at_launch(self):
        for case in ("revoked", "different channel", "different client"):
            with self.subTest(case=case):
                self.store.record = dict(remember.SAVED, resume_sharing=True)
                self.refresh.side_effect = remember.live._Failure(401) if case == "revoked" else None
                self.validate.return_value = dict(remember.IDENTITY)
                if case == "different channel":
                    self.validate.return_value["login"] = "another_channel"
                if case == "different client":
                    self.store.record["client_id"] = "old"
                app = self.sharing()
                app.resume()
                app.update(remember.STATE)
                self.join(app)
                self.assertFalse(app.status()["enabled"])
                self.assertFalse(app.status()["user_code"])
                self.assertFalse(self.posts)
                self.approval.assert_not_called()

    def test_uncheck_during_resume_refresh_does_not_restore_opt_in(self):
        entered, release = threading.Event(), threading.Event()

        def refresh(form):
            entered.set()
            release.wait(2)
            return remember.ROTATED

        self.store.record = dict(remember.SAVED, resume_sharing=True)
        self.refresh.side_effect = refresh
        app = self.sharing()
        app.resume()
        app.update(remember.STATE)
        try:
            self.assertTrue(entered.wait(2))
            app.stop()
        finally:
            release.set()
        self.join(app)
        self.assertFalse(self.posts)
        self.approval.assert_not_called()
        self.assertEqual(self.store.record["refresh_token"], remember.ROTATED["refresh_token"])
        self.assertFalse(self.store.record.get("resume_sharing"))
        self.assert_stays_off()

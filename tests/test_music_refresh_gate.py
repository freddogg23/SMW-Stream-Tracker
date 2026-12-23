import contextlib
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from release_tools import music_refresh_gate as gate


class MusicRefreshGateTests(unittest.TestCase):
    def setUp(self):
        self.token = "no-test-token-in-logs"
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "4",
            "MUSIC_CATALOG_UPDATE_TOKEN": self.token,
        }))
        self.open = self.enterContext(patch.object(gate, "build_opener")).return_value.open
        self.sleep = self.enterContext(patch.object(gate.time, "sleep"))

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = gate.main(list(args))
        self.assertNotIn(self.token, out.getvalue() + err.getvalue())
        return code, out.getvalue()

    def check_request(self, **body):
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, gate.ENDPOINT)
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer " + self.token)
        self.assertEqual(json.loads(request.data), {"run_id": "123-4", **body})

    def test_claim_only_emits_safe_job_outputs(self):
        for claimed in (True, False):
            with self.subTest(claimed=claimed):
                self.open.return_value = io.BytesIO(json.dumps(
                    {"ok": True, "claimed": claimed, "refresh_state": self.token}
                ).encode())
                self.assertEqual(self.invoke("claim"), (0, f"claimed={str(claimed).lower()}\nattempt=4\n"))
                self.check_request(operation="claim")

    def test_bad_responses_and_http_errors_do_not_authorize_work(self):
        for body in (b"{}", b'{"ok":false,"claimed":true}', b'{"ok":true,"claimed":"true"}',
                     b'{"ok":true,"claimed":1}', self.token.encode(), b" " * 65537):
            self.open.return_value = io.BytesIO(body)
            self.assertEqual(self.invoke("claim"), (1, ""))
        self.open.side_effect = HTTPError(gate.ENDPOINT, 503, self.token, {}, None)
        self.assertEqual(self.invoke("claim"), (1, ""))
        self.sleep.assert_not_called()
        self.assertIsNone(gate._NoRedirect().redirect_request(None, None, 302, None, {}, None))

    def test_missing_secret_never_calls_service(self):
        os.environ.pop("MUSIC_CATALOG_UPDATE_TOKEN")
        self.assertEqual(self.invoke("claim"), (1, ""))
        self.open.assert_not_called()

    def test_finish_reports_build_success_or_failure_for_same_attempt(self):
        for success in (True, False):
            self.open.return_value = io.BytesIO(b'{"ok":true}')
            self.assertEqual(self.invoke("finish", str(success).lower()), (0, ""))
            self.check_request(operation="finish", success=success)

    def test_finish_retries_transient_failures_but_reports_rejection(self):
        self.open.side_effect = [TimeoutError(self.token), io.BytesIO(b'{"ok":true}')]
        self.assertEqual(self.invoke("finish", "true"), (0, ""))
        self.assertEqual(self.open.call_count, 2)
        self.check_request(operation="finish", success=True)
        self.open.side_effect = HTTPError(gate.ENDPOINT, 403, self.token, {}, None)
        self.assertEqual(self.invoke("finish", "false"), (1, ""))
        self.assertEqual(self.open.call_count, 3)

    def test_workflow_applies_gate_to_manual_and_scheduled_jobs(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/update-smwc-music-index.yml"
        text = workflow.read_text(encoding="utf-8")
        self.assertIn('cron: "7,22,37,52 * * * *"', text)
        self.assertIn("needs: gate", text)
        self.assertIn("needs: [gate, update-index]", text)
        self.assertIn("always() && needs.gate.outputs.claimed == 'true'", text)
        self.assertEqual(text.count("needs.gate.outputs.claimed == 'true'"), 2)
        self.assertEqual(text.count("needs.gate.outputs.attempt == github.run_attempt"), 2)
        self.assertIn("needs.update-index.result == 'success'", text)
        self.assertIn("timeout-minutes: 80", text)
        self.assertIn("inputs.cache_only", text)

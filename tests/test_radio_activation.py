"""Run the real radio script against a simulated page without opening WebView."""
import json
import shutil
import subprocess
import unittest


NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node.js is needed to execute the radio script")
class RadioActivationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_smwcentral_comments import load_tracker_module

        cls.tracker = load_tracker_module()
        cls.activation = cls.tracker._smwcentral_radio_javascript()

    def test_detail_player_and_fallback_share_one_preview_request(self):
        preview = self.tracker._SPC_PREVIEW_REQUEST
        for builder in (self.tracker._smwcentral_spc_player_javascript,
                        self.tracker._smwcentral_custom_spc_player_javascript):
            script = builder()
            self.assertIn(preview, script)
            self.assertNotIn(">= 900", script)
            # Compile the complete JavaScript, then drive the real helper
            # with two simultaneous listeners on the same document.
            checked = subprocess.run([NODE, "--check", "-"], input=script.encode("utf-8"),
                                     capture_output=True, timeout=10)
            self.assertEqual(checked.returncode, 0, checked.stderr)
        script = """
            function run(loadedAt, launchPreview) {
                let now = 0;
                const performance = {now: () => now}, window = {}, clicks = [];
                const preview = {click: () => clicks.push(now)};
                const install = () => {
                    """ + preview + """
                    return requestPreview;
                };
                const normal = install(), fallback = install();
                for (; now < 90000; now += 250) {
                    normal(preview, now === loadedAt);
                    fallback(preview, false);
                }
                return clicks;
            }
            console.log(JSON.stringify([run(3000, true),run(-1, true),run(-1, false)]));
        """
        result = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [[0], [0, 6000, 20000], []])

    def clicks(self, scenario):
        # Each poll is a fresh invocation. Only the page's globals persist.
        script = """
            let now = 0, enabled = false, shown = false, present = true;
            const clicks = [];
            const performance = {now: () => now};
            const window = {getComputedStyle: () => ({})};
            const button = {
                getBoundingClientRect: () => ({width: 0, height: 0}),
                click: () => clicks.push(now),
            };
            const document = {
                body: {classList: {contains: () => enabled}},
                querySelector: () => shown ? {} : null,
                querySelectorAll: selector =>
                    present && selector.includes('enable-button') ? [button] : [],
            };
            const poll = () => (""" + self.activation + """);
            for (; now < 60000; now += 180) {
                """ + scenario + """
                poll();
            }
            console.log(JSON.stringify(clicks));
        """
        result = subprocess.run(
            [NODE, "-"], input=script, capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_delayed_player_and_track_changes_do_not_reactivate_radio(self):
        self.assertEqual(self.clicks("""
            enabled = now >= 1300 && now < 25000;
            shown = now >= 15000 && now < 25000;
        """), [0])

    def test_radio_already_enabled_while_loading(self):
        self.assertEqual(self.clicks("enabled = true;"), [])

    def test_disabled_or_missing_buttons_do_not_consume_attempts(self):
        self.assertEqual(self.clicks("""
            present = now >= 9000;
            button.disabled = now < 18000;
            shown = clicks.length > 0;
        """), [18000])

    def test_unanswered_clicks_are_spaced_and_bounded_across_polls(self):
        clicks = self.clicks("")
        self.assertEqual(len(clicks), 3)
        self.assertGreaterEqual(clicks[1] - clicks[0], 6000)
        self.assertGreaterEqual(clicks[2] - clicks[1], 14000)

    def test_late_button_does_not_reset_deadline(self):
        self.assertEqual(self.clicks("present = now > 30000;"), [])

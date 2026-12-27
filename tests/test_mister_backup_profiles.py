import errno
import hashlib
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import SMWStreamTracker_MARIO_UI_STATS_CHARTS_MARIO_TIGHTER as tracker


ROM = "/media/fat/games/SNES/Example.sfc"


class MisterBackupProfileTests(unittest.TestCase):
    def test_keys_follow_the_console_and_separate_cloned_cards(self):
        def key(profile="Nano", host="mister", port=22, fingerprint="key-a", rom=ROM):
            return tracker.mister_sram_snapshot_key(
                rom, profile=profile, host=host, port=port, fingerprint=fingerprint
            )

        self.assertRegex(key(), r"^[a-f0-9]{24}$")
        self.assertEqual(key(), key(profile=" nano ", host="192.0.2.1"))
        self.assertNotEqual(key(), key(profile="Multisystem"))
        self.assertNotEqual(key(), key(fingerprint="key-b"))
        self.assertNotEqual(key(), key(rom=ROM.replace("Example", "Other")))
        fallback = key(fingerprint="")
        self.assertEqual(fallback, key(host="MiSTer", fingerprint=""))
        self.assertNotEqual(fallback, key(host="another", fingerprint=""))
        self.assertNotEqual(fallback, key(port=2222, fingerprint=""))
        self.assertNotEqual(fallback, key(profile="Other", fingerprint=""))

    def test_retention_only_prunes_the_captured_profile_and_keeps_legacy_files(self):
        app = object.__new__(tracker.TrackerApp)
        app.config = {"active_mister_profile": "Multisystem"}
        app.root = SimpleNamespace(after=lambda delay, callback: callback())
        app.mister_session_password = ""
        app._record_mister_sram_save_success = mock.Mock()
        app._record_mister_sram_save_failure = mock.Mock()
        payload = b"s" * tracker.MISTER_SRAM_SIZE
        app.worker = mock.Mock()
        app.worker.confirm_mister_sram_snapshot.return_value = payload
        client = mock.Mock()
        server_key = client.get_transport.return_value.get_remote_server_key.return_value
        server_key.asbytes.return_value = b"shared key"
        fingerprint = app._mister_host_key_fingerprint(client)
        client.open_sftp.return_value.stat.side_effect = FileNotFoundError(
            errno.ENOENT, "No previous save"
        )
        app._open_mister_ssh_client = mock.Mock(return_value=client)
        app._verified_mister_peer = mock.Mock()
        app._read_mister_sram_session = mock.Mock(
            return_value=("1" * 32, "/media/fat/saves/SNES/Example.sav")
        )
        app._mister_run_checked = mock.Mock()
        app._request_mister_core_sram_flush = mock.Mock(return_value="saved")
        app._mister_sftp_read = mock.Mock(return_value=payload)
        endpoint = {"host": "192.0.2.1", "port": 22}
        with (
            tempfile.TemporaryDirectory() as temp,
            mock.patch.object(tracker, "APP_DATA_DIR", Path(temp)),
            mock.patch.object(tracker, "append_error_log") as errors,
        ):
            root = Path(temp) / "MiSTer SRAM Backups"
            legacy = root / hashlib.sha256(ROM.encode()).hexdigest()[:12]
            legacy.mkdir(parents=True)
            (legacy / "old.sav").write_bytes(b"legacy")
            nano, other = [
                root / tracker.mister_sram_snapshot_key(
                    ROM, profile=profile, fingerprint=fingerprint, **endpoint
                )
                for profile in ("Nano", "Multisystem")
            ]
            nano.mkdir()
            for index in range(48):
                old = nano / f"{index}.sav"
                old.write_bytes(b"old")
                os.utime(old, (1000, 1000))
            other.mkdir()
            (other / "keep.sav").write_bytes(b"unrelated")
            app._flush_mister_sram_in_background(
                dict(endpoint, profile="Nano", rom_path=ROM, sram_payload=payload)
            )
            errors.assert_not_called()
            app._record_mister_sram_save_success.assert_called_once()
            self.assertEqual(len(list(nano.glob("*.sav"))), 48)
            self.assertEqual(next(nano.glob("*-verified.sav")).read_bytes(), payload)
            self.assertEqual((legacy / "old.sav").read_bytes(), b"legacy")
            self.assertEqual((other / "keep.sav").read_bytes(), b"unrelated")


if __name__ == "__main__":
    unittest.main()

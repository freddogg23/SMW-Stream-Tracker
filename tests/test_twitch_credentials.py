"""Exercise the vault adapter with mocks and a disposable Windows-only entry."""

import ctypes
import json
import sys
import unittest
from unittest import mock
import uuid

import smw_twitch_credentials as vault


RECORD = {"client_id": "demo123", "login": "a_channel", "refresh_token": "opaque+/%&="}


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.api = self.enterContext(mock.patch.object(vault, "_api")).return_value
        self.error = self.enterContext(mock.patch.object(ctypes, "get_last_error", create=True))

    def test_generic_local_entry_has_only_expected_fields(self):
        def write(ref, flags):
            entry = ctypes.cast(ref, vault._Pointer).contents
            self.assertEqual((flags, entry.Type, entry.Persist), (0, 1, 2))
            self.assertEqual(entry.TargetName, vault._TARGET)
            self.assertNotIn(RECORD["login"], entry.UserName)
            self.assertEqual(json.loads(ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize)), RECORD)
            return True

        self.api.CredWriteW.side_effect = write
        self.assertIsNone(vault.save(RECORD))
        self.api.CredWriteW.assert_called_once()

    def test_invalid_input_never_reaches_windows_or_exception_text(self):
        for record in (None, {}, dict(RECORD, access_token="private"),
                       dict(RECORD, resume_sharing="false"), dict(RECORD, resume_sharing=1),
                       dict(RECORD, login="abc.def"), dict(RECORD, client_id=""),
                       dict(RECORD, refresh_token=None), dict(RECORD, refresh_token=""),
                       dict(RECORD, refresh_token="private\x00"), dict(RECORD, refresh_token="private" * 512)):
            with self.assertRaises(ValueError) as error:
                vault.save(record)
            self.assertNotIn("private", str(error.exception))
            self.assertNotIn(RECORD["refresh_token"], str(error.exception))
        self.api.CredWriteW.assert_not_called()

    def test_read_and_release_even_for_malformed_credentials(self):
        def read(target, kind, flags, out):
            self.assertEqual((target, kind, flags), (vault._TARGET, 1, 0))
            ctypes.cast(out, ctypes.POINTER(vault._Pointer))[0] = ctypes.pointer(entry)
            return True

        self.api.CredReadW.side_effect = read
        for data in (json.dumps(RECORD).encode(), b"private", b"\xff", b"", b"[]", b"a" * 2561):
            buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
            entry = vault._Credential(CredentialBlobSize=len(data), CredentialBlob=buffer)
            self.api.CredFree.reset_mock()
            if data.startswith(b"{"):
                self.assertEqual(vault.load(), RECORD)
            else:
                with self.assertRaises(ValueError) as error:
                    vault.load()
                self.assertNotIn("private", str(error.exception))
            self.api.CredFree.assert_called_once()

    def test_missing_login_is_distinct_from_access_failure(self):
        self.api.CredReadW.return_value = False
        self.api.CredDeleteW.return_value = False
        self.api.CredWriteW.return_value = False
        self.error.return_value = 1168
        self.assertIsNone(vault.load())
        self.assertIsNone(vault.clear())
        self.api.CredFree.assert_not_called()
        self.error.return_value = 5
        for operation in (vault.load, vault.clear, lambda: vault.save(RECORD)):
            with self.assertRaises(OSError) as error:
                operation()
            self.assertNotIn(RECORD["refresh_token"], str(error.exception))


@unittest.skipUnless(sys.platform == "win32", "Requires Windows Credential Manager")
class WindowsCredentialTests(unittest.TestCase):
    def test_disposable_round_trip_and_rotation(self):
        temporary = "SMWStreamTracker-TEST/" + uuid.uuid4().hex
        with mock.patch.object(vault, "_TARGET", temporary):
            try:
                self.assertIsNone(vault.load())
            except OSError as exc:
                if exc.errno in (5, 1312):  # Access denied or no logon session in restricted CI.
                    self.skipTest("Windows Credential Manager is unavailable in this session")
                raise
            try:
                vault.save(RECORD)
                self.assertEqual(vault.load(), RECORD)
                rotated = dict(RECORD, refresh_token="another-test-value", resume_sharing=True)
                vault.save(rotated)
                self.assertEqual(vault.load(), rotated)
                vault.clear()
                self.assertIsNone(vault.load())
            finally:
                vault.clear()

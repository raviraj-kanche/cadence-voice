"""Native and browser authentication without model loading or live keys."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from src.cadence import native_access


class NativeAccessTests(TestCase):
    def test_owner_only_rotation(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "token"
            with mock.patch.object(native_access, "TOKEN_FILE", path):
                old = native_access.publish()
                key = native_access.publish()
                self.assertEqual(path.read_text(), key)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                for token in ("", old, "abc"):
                    self.assertFalse(native_access.native({"x-cadence-token": token}, key))
                self.assertTrue(native_access.native({"x-cadence-token": key}, key))
                self.assertFalse(native_access.native({"x-cadence-token": key, "origin": "null"}, key))

    def test_browser_requires_matching_loopback_origin(self):
        for host in ("localhost:8765", "127.0.0.1:8765"):
            self.assertTrue(native_access.browser({"origin": "http://" + host, "host": host}))
            self.assertFalse(native_access.browser({"origin": "http://other.invalid", "host": host}))
            self.assertFalse(native_access.browser({"host": host}))
        self.assertFalse(native_access.browser({"host": "other.invalid", "origin": "http://other.invalid"}))

import tempfile
import unittest
from pathlib import Path

from liru_app.session import SessionError, SessionStore, normalize_cookie


class SessionTests(unittest.TestCase):
    def test_normalize_variants(self):
        self.assertEqual(normalize_cookie("MoodleSession=abc; TS011=x"), "MoodleSession=abc; TS011=x")
        self.assertEqual(normalize_cookie("Cookie: MoodleSession=abc\n"), "MoodleSession=abc")
        with self.assertRaises(SessionError):
            normalize_cookie("foo=bar")
        with self.assertRaises(SessionError):
            normalize_cookie('{"MoodleSession":"abc"}')

    def test_dpapi_roundtrip_never_stores_plaintext(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "session.dpapi"
            store = SessionStore(path)
            self.assertIsNone(store.load())
            secret = "MoodleSession=this-is-a-test-session-value-123456; TS011=abcdef"
            store.save(secret)
            blob = path.read_bytes()
            self.assertNotIn(b"this-is-a-test-session", blob)
            self.assertNotIn(b"MoodleSession", blob)
            self.assertEqual(store.load(), secret)
            store.clear()
            self.assertIsNone(store.load())


if __name__ == "__main__":
    unittest.main()

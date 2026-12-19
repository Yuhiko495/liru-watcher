import unittest
from email.message import Message

from liru_app.moodle import AuthError, MoodleClient


class _FakeResponse:
    def __init__(self, html: str, url: str):
        self._body = html.encode("utf-8")
        self._url = url
        self.status = 200
        self.headers = Message()
        self.headers["Content-Type"] = "text/html; charset=utf-8"

    def read(self) -> bytes:
        return self._body

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class _FakeOpener:
    def __init__(self, html: str):
        self.html = html

    def open(self, request, timeout=None):
        return _FakeResponse(self.html, str(request.full_url))


def _page(*, user_id=100001, sesskey="sesskey-value", guest_notice=False):
    notice = (
        '<div class="logininfo">您正在用访客帐号访问 '
        '(<a href="https://moodle.scnu.edu.cn/login/index.php">登录</a>)</div>'
        if guest_notice
        else ""
    )
    return (
        f"{notice}<script>"
        f'M.cfg = {{"userId":{user_id},"sesskey":"{sesskey}",'
        f'"admin":"admin","homeurl":{{}}}}; var yui = {{}};</script>'
    )


class MoodleSessionValidationTests(unittest.TestCase):
    def _client(self, html: str) -> MoodleClient:
        return MoodleClient("MoodleSession=test", opener=_FakeOpener(html))

    def test_rejects_guest_account_even_with_sesskey(self):
        with self.assertRaises(AuthError):
            self._client(_page(user_id=1, guest_notice=True)).init()

    def test_rejects_guest_id_without_notice(self):
        with self.assertRaises(AuthError):
            self._client(_page(user_id=1)).init()

    def test_rejects_guest_notice_for_non_guest_id(self):
        with self.assertRaises(AuthError):
            self._client(_page(user_id=100001, guest_notice=True)).init()

    def test_accepts_real_logged_in_session(self):
        client = self._client(_page(user_id=100001, sesskey="real-sesskey"))
        client.init()
        self.assertEqual(client.user_id, 100001)
        self.assertEqual(client.sesskey, "real-sesskey")


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from unittest.mock import patch

from cp_sync.browser import BrowserSession, browser_http
from cp_sync.config import JudgeConfig
from cp_sync.http import HTTPError
from cp_sync.judges import ADAPTERS
from cp_sync.model import SyncError


class FakeResponse:
    def __init__(self, status=200, headers=None, body=b""):
        self.status = status
        self._headers = headers or {"content-type": "text/html"}
        self.headers = self._headers
        self._body = body

    def all_headers(self):
        return self._headers

    def body(self):
        return self._body


class FakePage:
    def __init__(self, responses):
        self.responses = responses
        self.visits = []
        self.extra = None

    def set_extra_http_headers(self, headers):
        self.extra = headers

    def goto(self, url, **kwargs):
        self.visits.append(url)
        return self.responses.pop(0)


class FakeContext:
    def __init__(self, responses):
        self.pages = [FakePage(responses)]
        self.closed = False

    def close(self):
        self.closed = True


class BrowserProfileTest(unittest.TestCase):
    def setUp(self):
        self.profile = tempfile.mkdtemp()
        env = patch.dict(os.environ, {"RUNNER_ENVIRONMENT": ""})
        env.start()
        self.addCleanup(env.stop)

    def http(self, name, responses):
        context = FakeContext(responses)
        judge = JudgeConfig(name, handle="alice", browser_profile=self.profile)
        http = browser_http(judge, 0, launcher=lambda profile, headless: context)
        return http, context

    def test_get_uses_profile_cookies_and_query(self):
        http, context = self.http("spoj", [FakeResponse(body=b"<p>ok</p>")])
        text = http.text("https://www.spoj.com/status/alice/", params={"start": 20},
                         headers={"Cookie": "ignored", "Accept": "text/html"})
        self.assertEqual(text, "<p>ok</p>")
        page = context.pages[0]
        self.assertEqual(page.visits, ["https://www.spoj.com/status/alice/?start=20"])
        self.assertEqual(page.extra, {"Accept": "text/html"})

    def test_challenge_page_is_not_solved(self):
        challenge = FakeResponse(403, {"cf-mitigated": "challenge", "content-type": "text/html"})
        http, context = self.http("vnoj", [challenge])
        with self.assertRaises(HTTPError) as caught:
            http.text("https://oj.vnoi.info/api/v2/submissions")
        self.assertEqual(caught.exception.blocked_by, "Cloudflare challenge")
        self.assertEqual(context.pages[0].visits, ["https://oj.vnoi.info/api/v2/submissions"])

    def test_adapters_need_no_cookie_in_browser_mode(self):
        with patch.dict(os.environ, {"SPOJ_COOKIE": "", "VNOJ_COOKIE": ""}):
            for name in ("spoj", "vnoj"):
                judge = JudgeConfig(name, handle="alice", browser_profile=self.profile)
                adapter = ADAPTERS[name](judge, browser_http(judge, 0, launcher=lambda *_: FakeContext([])))
                self.assertNotIn("Cookie", adapter.headers)
                if name == "spoj":
                    adapter.login()

    def test_refuses_github_hosted_runner(self):
        with patch.dict(os.environ, {"RUNNER_ENVIRONMENT": "github-hosted"}):
            with self.assertRaises(SyncError):
                BrowserSession(self.profile)

    def test_missing_profile_directory(self):
        with self.assertRaises(SyncError):
            BrowserSession(os.path.join(self.profile, "missing"))

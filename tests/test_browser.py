import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cp_sync.browser import BrowserSession, browser_http, login
from cp_sync.config import JudgeConfig, load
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
        self.main_frame = object()
        self.listeners = []
        self.followups = []
        self.download_listeners = []
        self.url = "about:blank"
        self.dom = Mock(return_value=None)

    def locator(self, selector):
        assert selector == "html"
        return SimpleNamespace(evaluate=self.dom)

    def set_extra_http_headers(self, headers):
        self.extra = headers

    def goto(self, url, **kwargs):
        self.visits.append(url)
        self.url = url
        return self.emit(url, self.responses.pop(0))

    def on(self, event, listener):
        (self.listeners if event == "response" else self.download_listeners).append(listener)

    def remove_listener(self, event, listener):
        (self.listeners if event == "response" else self.download_listeners).remove(listener)

    def emit(self, url, response):
        response.url = url
        response.request = SimpleNamespace(method="GET", is_navigation_request=lambda: True, frame=self.main_frame,
                                           url=url, redirected_from=None)
        for listener in self.listeners:
            listener(response)
        return response

    def wait_for_event(self, event, *, predicate, timeout):
        assert event == "response"
        while self.followups:
            response = self.emit(*self.followups.pop(0))
            if predicate(response):
                return response
        raise TimeoutError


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

    def test_browser_attachment_uses_response_headers_and_deletes_download(self):
        url = "https://www.spoj.com/files/src/save/10"
        data = b"print(1)\r\n"
        for status, headers in ((200, {"Content-Disposition": "attachment", "Content-Type": "application/octet-stream"}),
                                (200, {"Content-Disposition": "attachment"}),
                                (403, {"Content-Disposition": "attachment", "CF-Mitigated": "challenge"})):
            with self.subTest(status=status, headers=headers), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "download"
                path.write_bytes(data)
                http, context = self.http("spoj", [])
                page = context.pages[0]
                download = Mock(url=url)
                download.path.return_value = path
                download.delete.side_effect = path.unlink

                def start_download(target, **kwargs):
                    self.assertEqual(target, url)
                    page.emit(target, FakeResponse(status, headers))
                    raise RuntimeError("Page.goto: Download is starting")

                page.goto = Mock(side_effect=start_download)
                page.wait_for_event = Mock(return_value=download)
                if status == 200:
                    result = http.request("GET", url)
                    self.assertEqual(result.content, data)
                    self.assertEqual(result.headers["Content-Type"], headers.get("Content-Type", "text/plain"))
                    self.assertFalse(path.exists())
                    download.delete.assert_called_once()
                    page.wait_for_event.assert_called_once()
                else:
                    with self.assertRaises(HTTPError) as error:
                        http.request("GET", url)
                    self.assertEqual((error.exception.status, error.exception.blocked_by), (403, "Cloudflare challenge"))
                    page.wait_for_event.assert_not_called()
                    download.path.assert_not_called()
                page.goto.assert_called_once()
                self.assertEqual(page.listeners, [])
                self.assertEqual(page.download_listeners, [])

    def test_interactive_browser_uses_a_real_followup_response_without_renavigating(self):
        url = "https://www.spoj.com/status/alice/"
        challenge = FakeResponse(403, {"cf-mitigated": "challenge", "content-type": "text/html"})
        challenge.body = Mock(side_effect=AssertionError("do not read the interstitial body"))
        http, context = self.http("spoj", [challenge])
        http.session.headless = False
        page = context.pages[0]
        page.followups = [
            ("https://www.spoj.com/login/", FakeResponse(body=b"<p>Not the requested page</p>")),
            (url, FakeResponse(200, body=b"<table>Follow-up response</table>")),
        ]
        with (patch.dict(os.environ, {"CP_SYNC_INTERACTIVE": "1"}), patch("sys.stdin.isatty", return_value=True),
              patch.dict("sys.modules", {"playwright.sync_api": SimpleNamespace(
                  Error=RuntimeError, TimeoutError=TimeoutError,
              )}), patch("cp_sync.browser.wait_for_enter") as confirm):
            self.assertEqual(http.text(url), "<table>Follow-up response</table>")
        confirm.assert_not_called()
        self.assertEqual(page.visits, [url])
        self.assertEqual(page.listeners, [])

    def test_interactive_browser_prompts_once_and_returns_original_plain_text_bytes(self):
        url = "https://dmoj.ca/src/1/raw"
        challenge = FakeResponse(403, body=b"<title>Just a moment...</title>")
        raw = b"int main() {}\r\n"
        for verified in (True, False):
            with self.subTest(verified=verified):
                http, context = self.http("dmoj", [challenge])
                http.session.headless = False
                page = context.pages[0]

                def verify():
                    self.assertEqual(page.visits, [url])
                    if verified:
                        page.emit(url, FakeResponse(200, {"content-type": "text/plain; charset=utf-8"}, raw))
                    return True

                with (patch.dict(os.environ, {"CP_SYNC_INTERACTIVE": "1"}),
                      patch("sys.stdin.isatty", return_value=True), patch("sys.stderr") as stderr,
                      patch.dict("sys.modules", {"playwright.sync_api": SimpleNamespace(TimeoutError=TimeoutError)}),
                      patch("cp_sync.browser.wait_for_enter", side_effect=lambda _: verify()) as confirm):
                    if verified:
                        response = http.request("GET", url)
                        self.assertEqual((response.status_code, response.headers["Content-Type"], response.content),
                                         (200, "text/plain; charset=utf-8", raw))
                    else:
                        with self.assertRaises(HTTPError) as caught:
                            http.request("GET", url)
                        self.assertEqual((caught.exception.status, caught.exception.blocked_by),
                                         (403, "Cloudflare challenge"))
                confirm.assert_called_once_with(120)
                self.assertIn("Complete the check in the cp-sync tab", stderr.write.call_args_list[0].args[0])
                self.assertEqual(page.visits, [url])
                self.assertEqual(page.listeners, [])

    def test_adapters_need_no_cookie_in_browser_mode(self):
        with patch.dict(os.environ, {"SPOJ_COOKIE": "", "VNOJ_COOKIE": ""}):
            for name in ("spoj", "vnoj"):
                judge = JudgeConfig(name, handle="alice", browser_profile=self.profile)
                adapter = ADAPTERS[name](judge, browser_http(judge, 0, launcher=lambda *_: FakeContext([])))
                self.assertNotIn("Cookie", adapter.headers)
                if name == "spoj":
                    adapter.login()

    def test_dmoj_browser_token_is_sent_only_on_the_requested_url(self):
        http, context = self.http("dmoj", [])
        context.request = Mock()
        context.request.fetch.return_value = FakeResponse(body=b"source")
        judge = JudgeConfig("dmoj", handle="alice", browser_profile=self.profile)
        with patch.dict(os.environ, {"DMOJ_TOKEN": "fixture-token", "DMOJ_COOKIE": "session=fixture"}):
            adapter = ADAPTERS["dmoj"](judge, http)
            url = "https://dmoj.ca/src/1/raw"
            self.assertEqual(http.text(url, headers=adapter.headers), "source")
        context.request.fetch.assert_called_once_with(
            url, method="GET", headers={"Authorization": "Bearer fixture-token"}, form=None, data=None,
            max_redirects=0, timeout=35000,
        )
        self.assertEqual(context.pages[0].visits, [])
        with patch.dict(os.environ, {"DMOJ_TOKEN": "", "DMOJ_COOKIE": "session=fixture"}):
            self.assertEqual(ADAPTERS["dmoj"](judge, http).headers, {})

    def test_dmoj_history_passes_exact_query_and_single_bearer_prefix(self):
        http, context = self.http("dmoj", [])
        context.request = Mock()
        context.request.fetch.return_value = FakeResponse(
            body=b'{"data": {"page_index": 1, "objects": [], "has_more": false}}',
        )
        judge = JudgeConfig("dmoj", handle="Alice", browser_profile=self.profile)
        with patch.dict(os.environ, {"DMOJ_TOKEN": "Bearer fixture-token"}):
            self.assertEqual(list(ADAPTERS["dmoj"](judge, http).list_submissions()), [])
        context.request.fetch.assert_called_once_with(
            "https://dmoj.ca/api/v2/submissions?user=Alice&page=1&result=AC", method="GET",
            headers={"Authorization": "Bearer fixture-token"}, form=None, data=None,
            max_redirects=0, timeout=35000,
        )

    def test_dmoj_history_reports_server_token_format_error_without_echoing_body(self):
        http, context = self.http("dmoj", [])
        context.request = Mock()
        context.request.fetch.return_value = FakeResponse(status=400, body=b"Invalid authorization header")
        judge = JudgeConfig("dmoj", handle="Alice", browser_profile=self.profile)
        with patch.dict(os.environ, {"DMOJ_TOKEN": "fixture-token"}):
            with self.assertRaisesRegex(SyncError, "rejected the API token format"):
                list(ADAPTERS["dmoj"](judge, http).list_submissions())

    def test_dmoj_accepts_profile_channel_or_local_cdp(self):
        config = Path(self.profile) / "cp-sync.yml"
        header = "judges:\n  dmoj:\n    handle: alice\n"
        config.write_text(header + "    browser_profile: dedicated\n    browser_channel: chrome\n")
        judge, = load(config).judges
        self.assertEqual((judge.browser_profile, judge.browser_channel), ("dedicated", "chrome"))
        config.write_text(header + "    browser_cdp_url: 'http://localhost:9222'\n")
        self.assertEqual(load(config).judges[0].browser_cdp_url, "http://localhost:9222")

    def test_refuses_github_hosted_runner(self):
        with patch.dict(os.environ, {"RUNNER_ENVIRONMENT": "github-hosted"}):
            with self.assertRaises(SyncError):
                BrowserSession(self.profile)

    def test_missing_profile_directory(self):
        with self.assertRaises(SyncError):
            BrowserSession(os.path.join(self.profile, "missing"))

    def test_browser_channel_requires_profile_and_supported_channel(self):
        config = Path(self.profile) / "cp-sync.yml"
        config.write_text("judges:\n  spoj:\n    handle: alice\n    browser_channel: chrome\n")
        with self.assertRaisesRegex(SyncError, "requires browser_profile"):
            load(config)
        with config.open("a") as handle:
            handle.write("    browser_profile: dedicated\n")
        self.assertEqual(load(config).judges[0].browser_channel, "chrome")
        config.write_text(config.read_text().replace("chrome", "custom"))
        with self.assertRaisesRegex(SyncError, "browser_channel must be one of"):
            load(config)

    def test_preview_and_login_launch_with_same_channel(self):
        context = FakeContext([FakeResponse()])
        playwright = Mock()
        playwright.sync_playwright.return_value.start.return_value.chromium.launch_persistent_context.return_value = (
            context
        )
        with patch.dict("sys.modules", {"playwright.sync_api": playwright}), patch("builtins.input"):
            judge = JudgeConfig("spoj", handle="alice", browser_profile=self.profile, browser_channel="msedge")
            http = browser_http(judge, 0)
            http.session.open()
            launch = playwright.sync_playwright.return_value.start.return_value.chromium.launch_persistent_context
            launch.assert_called_once_with(self.profile, headless=True, channel="msedge")
            launch.reset_mock()
            self.assertEqual(login([self.profile, "https://www.spoj.com/login/", "--channel", "msedge"]), 0)
            launch.assert_called_once_with(self.profile, headless=False, channel="msedge")
            self.assertTrue(context.closed)


class FakeAttached:
    def __init__(self, responses):
        self.page = FakePage(responses)
        self.pages = [self.page]
        self.page.close = Mock()
        self.detach = Mock()

    def new_page(self):
        return self.page


class AttachedBrowserTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"RUNNER_ENVIRONMENT": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_uses_own_tab_and_leaves_browser_open(self):
        attached = FakeAttached([FakeResponse(body=b"ok")])
        judge = JudgeConfig("vnoj", handle="alice", browser_cdp_url="http://127.0.0.1:9222")
        http = browser_http(judge, 0, launcher=lambda *_: attached)
        self.assertEqual(http.session.request("GET", "https://oj.vnoi.info/").text, "ok")
        http.session.close()
        attached.page.close.assert_called_once()
        attached.detach.assert_called_once()
        adapter = ADAPTERS["vnoj"](judge, http)
        self.assertNotIn("Cookie", adapter.headers)

    def test_spoj_status_can_be_read_from_the_visible_tab_only_after_enter(self):
        url = "https://www.spoj.com/status/alice/"
        challenge = FakeResponse(403, {"cf-mitigated": "challenge"})
        fixture = Path(__file__).parent / "fixtures" / "spoj_public_status.html"
        attached = FakeAttached([challenge])
        user_tab = FakePage([])
        user_tab.url = url
        user_tab.dom.return_value = fixture.read_text()
        other_tab = FakePage([])
        other_tab.url = "https://www.spoj.com/status/bob/"
        attached.pages.extend([user_tab, other_tab])
        judge = JudgeConfig("spoj", handle="alice", browser_cdp_url="http://127.0.0.1:9222")
        http = browser_http(judge, 0, launcher=lambda *_: attached)
        adapter = ADAPTERS["spoj"](judge, http)

        def confirm(seconds):
            self.assertEqual(seconds, 120)
            user_tab.dom.assert_not_called()
            return True

        with (patch.dict(os.environ, {"CP_SYNC_INTERACTIVE": "1"}), patch("sys.stdin.isatty", return_value=True),
              patch.dict("sys.modules", {"playwright.sync_api": SimpleNamespace(
                  Error=RuntimeError, TimeoutError=TimeoutError,
              )}), patch("cp_sync.browser.monotonic", side_effect=[0, 0, 31, 31, 31, 31, 31]),
              patch("cp_sync.browser.wait_for_enter", side_effect=confirm)):
            item, = adapter.list_submissions()
        self.assertEqual((item.submission_id, item.problem_id, item.verdict, item.language),
                         ("10001", "CPCRC1C", "accepted", "PYTHON3"))
        self.assertEqual(item.submitted_at.isoformat(), "2025-11-21T09:09:44+00:00")
        self.assertEqual(attached.page.visits, [url])
        self.assertEqual(user_tab.visits, [])
        other_tab.dom.assert_not_called()

    def test_cdp_url_validation(self):
        folder = Path(tempfile.mkdtemp())
        config = folder / "cp-sync.yml"
        cases = {
            "http://127.0.0.1:9222": None,
            "http://example.com:9222": "must be a local",
        }
        for url, error in cases.items():
            config.write_text(f"judges:\n  spoj:\n    handle: alice\n    browser_cdp_url: '{url}'\n")
            if error:
                with self.assertRaisesRegex(SyncError, error):
                    load(config)
            else:
                self.assertEqual(load(config).judges[0].browser_cdp_url, url)
        config.write_text("judges:\n  spoj:\n    handle: alice\n    browser_cdp_url: 'http://localhost:9222'\n"
                          "    browser_profile: dedicated\n")
        with self.assertRaisesRegex(SyncError, "cannot be combined"):
            load(config)
        config.write_text("judges:\n  codeforces:\n    handle: alice\n    browser_cdp_url: 'http://localhost:9222'\n")
        with self.assertRaisesRegex(SyncError, "only for SPOJ, VNOJ and DMOJ"):
            load(config)

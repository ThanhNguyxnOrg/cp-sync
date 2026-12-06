import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from requests import Response
from test_adapters import FixtureHTTP

from cp_sync.config import JudgeConfig
from cp_sync.http import HTTP, HTTPError
from cp_sync.judges import ADAPTERS
from cp_sync.judges.kattis import WEB_USER_AGENT
from cp_sync.model import Submission, language, timestamp
from cp_sync.presentation import submission_summary


def response(text, mime="text/plain"):
    return SimpleNamespace(text=text, headers={"Content-Type": mime}, status_code=200)


def request(url, **fields):
    def compare(actual, kwargs):
        assert actual == url, (actual, url)
        for key, value in fields.items():
            assert kwargs[key] == value, (key, kwargs[key], value)
    return compare


def table(row="", attrs=""):
    return f"<table {attrs}><tbody>{row}</tbody></table>"


KATTIS_LOGIN_FORM = '<form method="post"><input type="hidden" name="csrf_token" value="fixture-csrf"></form>'
FIXTURES = Path(__file__).parent / "fixtures"


class WebFixtureHTTP(FixtureHTTP):
    def request(self, method, url, **kwargs):
        return self.next(url, {"method": method, **kwargs})


class ExperimentalAdaptersTest(unittest.TestCase):
    def adapter(self, name, fixtures, handle="alice", timezone=None):
        secrets = patch.dict(os.environ, {
            "KATTIS_PASSWORD": "fixture-password", "TIMUS_PASSWORD": "fixture",
            "SPOJ_PASSWORD": "fixture", "CODECHEF_COOKIE": "session=fixture",
        })
        secrets.start()
        self.addCleanup(secrets.stop)
        return ADAPTERS[name](JudgeConfig(name, handle=handle, timezone=timezone), WebFixtureHTTP(*fixtures))

    def test_kattis_cookie_pagination_and_single_file_download(self):
        base = "https://open.kattis.com"
        profile = base + "/users/alice"
        headers = {"User-Agent": WEB_USER_AGENT, "Cookie": "KattisSiteCookie=fixture-cookie=="}

        def page(index, body=""):
            return (request(profile, headers=headers | {"Cookie": headers["Cookie"] + "; timezone=UTC"},
                            params={"tab": "submissions", "page": index, "status": "AC"}),
                    response('<div id="submissions-tab">' + table(body) + "</div>"))

        def row(sid, result):
            return f"""<tr data-submission-id="{sid}"><td></td>
            <td><time datetime="2025-05-04T20:00:00+02:00"></time></td><td></td>
            <td><a href="/problems/hello">Hello</a></td><td>{result}</td><td>0.01 s</td><td>C++</td>
            <td>1/1</td><td><a href="/submissions/{sid}">View</a></td></tr>"""

        adapter = self.adapter("kattis", [
            page(0, row(32, "Accepted") + row(31, "Wrong Answer")),
            page(1, row(30, "Accepted")), page(2),
            (request(base + "/submissions/32", headers=headers),
             '<a href="/submissions/32/source/hello.cpp">Download</a>'
             '<a href="https://elsewhere.test/submissions/32/source/fake.cpp">Ignore</a>'),
            (request(base + "/submissions/32/source/hello.cpp", headers=headers),
             response("int main() {}")),
            (base + "/submissions/30", '<a href="/submissions/30/source/a.cpp">A</a>'
             '<a href="/submissions/30/source/b.cpp">B</a>'),
        ])
        with patch.dict(os.environ, {"KATTIS_COOKIE": "fixture-cookie=="}):
            first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["32", "30"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T18:00:00+00:00")
        self.assertEqual(language(first.language)[1], "cpp")
        self.assertEqual(adapter.source(first), "int main() {}")
        self.assertIsNone(adapter.source(second))
        self.assertFalse(adapter.http.responses)

    def test_kattis_full_cookie_header_takes_precedence_over_password(self):
        base = "https://open.kattis.com"
        cookie = "KattisSiteCookie=fixture-cookie; other=fixture-other"
        for value in (cookie, "Cookie: " + cookie):
            with self.subTest(value=value):
                adapter = self.adapter("kattis", [
                    (request(base + "/users/Alice",
                             headers={"User-Agent": WEB_USER_AGENT, "Cookie": cookie + "; timezone=UTC"}),
                     response(table(attrs='class="table2 double-rows"'))),
                ], handle=" Alice\n")
                with patch.dict(os.environ, {"KATTIS_COOKIE": value}), redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(adapter.list_submissions(), [])
                self.assertEqual(output.getvalue(), "")
                self.assertFalse(adapter.http.responses)

    def test_kattis_history_times_use_profile_zone_and_response_date(self):
        profile = "https://open.kattis.com/users/alice"
        html = (FIXTURES / "kattis-history-times.html").read_text(encoding="utf-8")
        for date in ("Sun, 06 Dec 2026 04:49:00 GMT", "Sun, 06 Dec 2026 23:00:02 GMT"):
            with self.subTest(date=date):
                history = response(html, "text/html")
                history.headers["Date"] = date
                adapter = self.adapter("kattis", [
                    (request(profile, method="GET", headers={
                        "User-Agent": WEB_USER_AGENT, "Cookie": "KattisSiteCookie=fixture-cookie; timezone=UTC",
                    }), history),
                    (profile, response(table(attrs='class="table2 double-rows"'))),
                ])
                with patch.dict(os.environ, {
                    "KATTIS_COOKIE": "KattisSiteCookie=fixture-cookie; timezone=Asia%2FBangkok",
                }), redirect_stdout(io.StringIO()) as output:
                    records = adapter.list_submissions()
                self.assertEqual([(item.submission_id, item.submitted_at.isoformat()) for item in records], [
                    ("20980268", "2026-12-06T04:22:45+00:00"),
                    ("20978941", "2026-12-05T16:07:51+00:00"),
                ])
                self.assertEqual(output.getvalue(), "")
                self.assertFalse(adapter.http.responses)

    def test_kattis_detail_pages_show_the_same_timestamp_formats(self):
        adapter = self.adapter("kattis", [])
        zone = ZoneInfo("Europe/Stockholm")
        reference = datetime(2026, 12, 6, 4, 49, tzinfo=UTC).astimezone(zone)
        for submission_id, expected in (
            ("20980268", "2026-12-06T04:22:45+00:00"),
            ("20978941", "2026-12-05T16:07:51+00:00"),
        ):
            html = (FIXTURES / f"kattis-submission-{submission_id}-time.html").read_text(encoding="utf-8")
            cell = BeautifulSoup(html, "html.parser").select_one("td[data-type=time]")
            self.assertEqual(adapter.original_time(cell, display_zone=zone, reference=reference).isoformat(), expected)

    def test_kattis_rejected_cookie_restarts_history_with_password(self):
        base = "https://open.kattis.com"
        profile = base + "/users/alice"
        login = base + "/login/email"
        web_headers = {"User-Agent": WEB_USER_AGENT}
        cookie_headers = web_headers | {"Cookie": "KattisSiteCookie=fixture-expired; timezone=UTC"}
        row = """<tr data-submission-id="32"><td></td>
        <td><time datetime="2025-05-04T20:00:00+02:00"></time></td><td></td>
        <td><a href="/problems/hello">Hello</a></td><td>Accepted</td><td>0.01 s</td><td>C++</td></tr>"""
        history, empty = (table(body, 'class="table2 double-rows"') for body in (row, ""))

        def page(headers, index, body):
            return (request(profile, headers=headers, params={"tab": "submissions", "page": index, "status": "AC"}),
                    response(body) if isinstance(body, str) else body)

        for name, cookie_pages in (
            ("public profile", [page(cookie_headers, 0, "<h1>Alice</h1>")]),
            ("signed-out navigation", [page(cookie_headers, 0, '<nav><a href="/login/email">Log in</a></nav>' + empty)]),
            ("forbidden on a later page", [page(cookie_headers, 0, history),
                                           page(cookie_headers, 1, HTTPError("open.kattis.com", 403))]),
            ("login redirect", [page(cookie_headers, 0, HTTPError("open.kattis.com", 302, response=SimpleNamespace(
                headers={"Location": "/login?todo=%2Fusers%2Falice"},
            )))]),
        ):
            with self.subTest(name=name):
                adapter = self.adapter("kattis", [
                    *cookie_pages,
                    (request(login, headers=web_headers), KATTIS_LOGIN_FORM),
                    (request(login, method="POST", headers=web_headers | {"Origin": base, "Referer": login},
                             data={"user": "alice", "csrf_token": "fixture-csrf", "password": "fixture-password"}),
                     response("")),
                    page(web_headers, 0, history),
                    page(web_headers, 1, empty),
                    (request(base + "/submissions/32", headers=web_headers),
                     '<a href="/submissions/32/source/hello.cpp">Download</a>'),
                    (request(base + "/submissions/32/source/hello.cpp", headers=web_headers),
                     response("int main() {}")),
                ])
                with patch.dict(os.environ, {"KATTIS_COOKIE": "fixture-expired"}), redirect_stdout(io.StringIO()) as out:
                    item, = adapter.list_submissions()
                    self.assertEqual(adapter.source(item), "int main() {}")
                self.assertEqual(item.submission_id, "32")
                self.assertEqual(out.getvalue(),
                                 "WARNING: kattis: KATTIS_COOKIE rejected; falling back to KATTIS_PASSWORD\n")
                self.assertFalse(adapter.http.responses)

    def test_kattis_cookie_does_not_trigger_password_for_unrelated_error_or_missing_password(self):
        profile = "https://open.kattis.com/users/alice"
        for status, password in ((403, ""), (429, "fixture-password")):
            with self.subTest(status=status):
                adapter = self.adapter("kattis", [(profile, HTTPError("open.kattis.com", status))])
                with patch.dict(os.environ, {
                    "KATTIS_COOKIE": "fixture-expired", "KATTIS_PASSWORD": password,
                }), redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(adapter.list_submissions(), [])
                self.assertIn(f"HTTP {status}", out.getvalue())
                self.assertNotIn("falling back", out.getvalue())
                self.assertFalse(adapter.http.responses)

    def test_kattis_token_alone_warns_without_making_a_request(self):
        adapter = self.adapter("kattis", [])
        with patch.dict(os.environ, {
            "KATTIS_TOKEN": "fixture-token", "KATTIS_PASSWORD": "", "KATTIS_COOKIE": "",
        }), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(adapter.list_submissions(), [])
        self.assertIn("KATTIS_TOKEN cannot read Kattis history; set KATTIS_PASSWORD or KATTIS_COOKIE", output.getvalue())
        self.assertNotIn("fixture-token", output.getvalue())

    def test_kattis_failed_password_login_does_not_fetch_history(self):
        url = "https://open.kattis.com/login/email"
        for failed in (
            response(KATTIS_LOGIN_FORM, "text/html"),
            HTTPError("open.kattis.com", 302, response=SimpleNamespace(headers={"Location": "/login/email"})),
        ):
            with self.subTest(failed=failed):
                adapter = self.adapter("kattis", [
                    (url, KATTIS_LOGIN_FORM),
                    (request(url, method="POST"), failed),
                ])
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(adapter.list_submissions(), [])
                self.assertIn("Kattis email login rejected; check KATTIS_PASSWORD", output.getvalue())
                self.assertNotIn("fixture", output.getvalue())
                self.assertFalse(adapter.http.responses)

    def test_kattis_history_403_logs_path_and_keeps_web_login_cookies_and_browser_agent(self):
        base = "https://open.kattis.com"
        url = base + "/login/email"
        http = HTTP(interval=0)
        self.addCleanup(http.session.close)
        adapter = ADAPTERS["kattis"](JudgeConfig("kattis", handle="alice"), http)
        form = Response()
        form.status_code = 200
        form._content = KATTIS_LOGIN_FORM.encode()
        form_headers = Message()
        form_headers["Set-Cookie"] = "csrf=fixture-cookie-csrf; Path=/; Secure"
        form.raw = SimpleNamespace(_original_response=SimpleNamespace(msg=form_headers))
        headers = Message()
        headers["Set-Cookie"] = "session=fixture-cookie; Path=/; Secure"
        login = Response()
        login.status_code = 303
        login.headers["Location"] = "/"
        login._content = b""
        login.raw = SimpleNamespace(_original_response=SimpleNamespace(msg=headers))
        login.cookies.set("session", "fixture-cookie")
        forbidden = Response()
        forbidden.status_code = 403
        forbidden.headers.update({
            "Server": "cloudflare", "CF-Ray": "example-IAD", "CF-Cache-Status": "DYNAMIC",
            "Content-Type": "text/html; charset=UTF-8", "Set-Cookie": "other=fixture-other",
        })
        forbidden.cookies.set("other", "fixture-other")
        forbidden._content = (
            b"<title>Forbidden\nfixture-password fixture-csrf fixture-cookie fixture-other "
            b"/users/alice?hidden=value</title>"
        )

        def send_response(request, **kwargs):
            result = login if request.method == "POST" else form if request.url == url else forbidden
            result.request = request
            result.url = request.url
            return result

        with patch.dict(os.environ, {
            "KATTIS_PASSWORD": "fixture-password", "KATTIS_COOKIE": "",
        }), redirect_stdout(io.StringIO()) as output:
            with patch.object(http.session.get_adapter(base), "send", side_effect=send_response) as send:
                self.assertEqual(adapter.list_submissions(), [])
        form_request, post, get = (call.args[0] for call in send.call_args_list)
        self.assertEqual((form_request.method, form_request.url), ("GET", url))
        self.assertEqual((post.method, post.url), ("POST", url))
        self.assertEqual(post.body, "csrf_token=fixture-csrf&user=alice&password=fixture-password")
        self.assertEqual((post.headers["Origin"], post.headers["Referer"]), (base, url))
        self.assertEqual(post.headers["Cookie"], "csrf=fixture-cookie-csrf")
        self.assertEqual((get.method, get.url), ("GET", base + "/users/alice?tab=submissions&page=0&status=AC"))
        for prepared in (form_request, post, get):
            self.assertEqual(prepared.headers["User-Agent"], WEB_USER_AGENT)
        self.assertIn("session=fixture-cookie", get.headers["Cookie"].split("; "))
        self.assertIn("timezone=UTC", get.headers["Cookie"].split("; "))
        self.assertIn("history request to /users/alice failed (HTTP 403)", output.getvalue())
        self.assertNotIn("tab=submissions", output.getvalue())
        self.assertNotIn("fixture-", output.getvalue())
        self.assertNotIn("hidden=value", output.getvalue())
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        diagnostic, _ = json.JSONDecoder().raw_decode(output.getvalue().split("; ", 1)[1])
        self.assertEqual(diagnostic, {
            "login_cookie_names": ["session"], "history_cookie_sent": True, "server": "cloudflare",
            "cf-ray": "example-IAD", "cf-cache-status": "DYNAMIC", "content-type": "text/html; charset=UTF-8",
            "title": "Forbidden [redacted] [redacted] [redacted] [redacted] /users/alice",
        })

    def test_kattis_history_challenge_with_only_timezone_cookie_truncates_title(self):
        base = "https://open.kattis.com"
        http = HTTP(interval=0)
        self.addCleanup(http.session.close)
        adapter = ADAPTERS["kattis"](JudgeConfig("kattis", handle="alice"), http)

        def send_response(request, **kwargs):
            result = Response()
            result.request = request
            result.status_code = 200 if request.url == base + "/login/email" else 403
            result._content = KATTIS_LOGIN_FORM.encode() if request.method == "GET" else b""
            if result.status_code == 403:
                self.assertEqual(request.headers["Cookie"], "timezone=UTC")
                result.headers["CF-Mitigated"] = "challenge"
                result._content = b"<title>" + b"A" * 90 + b"</title>"
            return result

        with patch.dict(os.environ, {
            "KATTIS_PASSWORD": "fixture-password", "KATTIS_COOKIE": "",
        }), redirect_stdout(io.StringIO()) as output:
            with patch.object(http.session.get_adapter(base), "send", side_effect=send_response):
                self.assertEqual(adapter.list_submissions(), [])
        self.assertIn("failed (HTTP 403, Cloudflare challenge)", output.getvalue())
        diagnostic, _ = json.JSONDecoder().raw_decode(output.getvalue().split("; ", 1)[1])
        self.assertEqual(diagnostic, {
            "login_cookie_names": [], "history_cookie_sent": True,
            "cf-mitigated": "challenge", "title": "A" * 80,
        })

    def test_kattis_contest_problem_and_statement_format(self):
        base = "https://open.kattis.com"
        problem = base + "/problems/helloworld"
        row = """<tr data-submission-id="98"><td></td>
        <td><time datetime="2025-05-04T20:00:00+02:00"></time></td><td></td>
        <td><a href="/contests/summer">Summer</a>
        <a href="/contests/summer/problems/helloworld">Hello World!</a></td>
        <td class="accepted">Accepted</td><td>0.01 s</td><td>Zig</td></tr>"""
        statement = r"""
        <nav>Account menu</nav>
        <div class="problembody">
          <p>Print \(n_1\) lines.</p>
          <p><span class="tex2jax_process">$n_1$</span> is positive.</p>
          <span class="tex2jax_process">\[n_1 > 0\]</span>
          <div class="illustration"><img src="/assets/diagram.png" alt="Diagram"></div>
          <table class="sample"><tr><th>Sample Input 1</th><th>Sample Output 1</th></tr>
          <tr><td><pre>1
  2</pre></td><td><pre>Hello World!</pre></td></tr></table>
        </div>"""
        adapter = self.adapter("kattis", [
            (base + "/login/email", KATTIS_LOGIN_FORM),
            (request(base + "/login/email", method="POST"), response("")),
            (base + "/users/alice", response('<div id="submissions-tab">' + table(attrs='class="unrelated"')
             + table(row, 'class="table2 double-rows"') + "</div>")),
            (base + "/users/alice", response(table('<tr><td colspan="9"></td></tr>', 'class="table2 double-rows"'))),
            (problem, statement),
        ])
        item, = adapter.list_submissions()
        self.assertEqual((item.problem_id, item.problem_name, item.problem_url),
                         ("helloworld", "Hello World!", problem))
        self.assertEqual(item.fields("best", "alice")["ext"], "zig")
        body = adapter.statement(item).body
        self.assertIn("Print $n_1$ lines.", body)
        self.assertIn("$n_1$ is positive.", body)
        self.assertIn("$$\nn_1 > 0\n$$", body)
        self.assertIn(f"![Diagram]({base}/assets/diagram.png)", body)
        self.assertIn("### Sample Input 1\n\n```\n1\n  2\n```", body)
        self.assertIn("### Sample Output 1\n\n```\nHello World!\n```", body)
        self.assertNotIn("Account menu", body)

    def test_kattis_language_extensions_from_cli(self):
        extensions = {
            "Algol 68": "a68", "APL": "apl", "Forth": "fth", "Gerbil": "ss", "Modula-2": "mod",
            "Odin": "odin", "Prolog": "pl", "Simula 67": "sim", "SNOBOL": "sno", "Zig": "zig",
        }
        for name, expected in extensions.items():
            with self.subTest(name=name):
                self.assertEqual(language(name)[1], expected)

    def test_timus_author_filter_cursor_and_authenticated_source_form(self):
        base = "https://acm.timus.ru"
        url = base + "/status.aspx"

        def row(sid, author=7, link=False):
            id_cell = f'<a href="getsubmit.aspx/{sid}.cpp">{sid}</a>' if link else str(sid)
            return f"""<tr class="even"><td class="id">{id_cell}</td>
            <td class="date"><nobr>20:15:22</nobr><br><nobr>4 May 2025</nobr></td>
            <td class="coder"><a href="author.aspx?id={author}">Alice</a></td>
            <td class="problem"><a href="problem.aspx?space=1&amp;num=1000">1000<span class="problemname">. A+B</span></a></td>
            <td class="language">G++ 13.2 x64</td><td class="verdict_ac">Accepted</td>
            <td class="runtime">0.01</td><td class="memory">1 228 KB</td></tr>"""

        params = {"space": "1", "author": "7", "locale": "en"}
        source = base + "/getsubmit.aspx/98.cpp"
        problem = base + "/problem.aspx?space=1&num=1000"
        adapter = self.adapter("timus", [
            (request(url, params=params), table(row(98, link=True) + row(97, author=8), 'class="status"')
             + '<a href="status.aspx?space=1&amp;author=7&amp;from=96">Next 10</a>'),
            (request(url, params=params | {"from": "96"}), table(row(96), 'class="status"')),
            (source, response("<form></form>", "text/html")),
            (request(source, method="POST", data={"Action": "getsubmit", "JudgeID": "7", "Password": "fixture"}),
             response("int main() {}", "application/octet-stream")),
            (request(problem, params={"locale": "en"}), """<div class="problem_limits">Time limit: 1 second</div>
             <div id="problem_text"><p>Add the numbers.</p><img src="/image/get.aspx/example" alt="Illustration">
             <h3>Sample</h3><table class="sample"><tr><th>input</th><th>output</th></tr>
             <tr><td><pre>1 2\r\n3 4\r\n</pre></td><td><pre>3\r\n7\r\n</pre></td></tr></table></div>
             <a>Submit solution</a>"""),
        ], handle="7")
        first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["98", "96"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T15:15:22+00:00")
        self.assertEqual(language(first.language)[1], "cpp")
        self.assertEqual(adapter.source(first), "int main() {}")
        self.assertEqual(second.url, base + "/getsubmit.aspx?id=96")
        self.assertEqual(submission_summary(first), "[Timus] 1000. A+B - Runtime 10 ms, Memory 1228 KB")
        self.assertEqual(language("GCC 13.2 x64")[1], "c")
        self.assertEqual(language("Visual C 2022 x64")[1], "c")
        statement = adapter.statement(first)
        self.assertIn("![Illustration](https://acm.timus.ru/image/get.aspx/example)", statement.body)
        self.assertIn("#### Input\n\n```\n1 2\n3 4\n```", statement.body)
        self.assertIn("#### Output\n\n```\n3\n7\n```", statement.body)
        self.assertNotIn("Submit solution", statement.body)
        self.assertFalse(adapter.http.responses)

    def test_timus_uses_private_judge_id_only_in_source_form(self):
        base = "https://acm.timus.ru"
        status = base + "/status.aspx"
        source = base + "/getsubmit.aspx/98.cpp"
        row = """<tr><td class="id"><a href="getsubmit.aspx/98.cpp">98</a></td>
            <td class="date">20:15:22 4 May 2025</td>
            <td class="coder"><a href="author.aspx?id=7">Alice</a></td>
            <td class="problem"><a href="problem.aspx?num=1000">1000. A+B</a></td>
            <td class="language">G++</td><td class="verdict_ac">Accepted</td></tr>"""
        for handle, secret in (("7AB", ""), ("7", "7AB")):
            with self.subTest(handle=handle), patch.dict(os.environ, {"TIMUS_JUDGE_ID": secret}):
                adapter = self.adapter("timus", [
                    (request(status, params={"space": "1", "author": "7", "locale": "en"}),
                     table(row, 'class="status"')),
                    (source, response("<form></form>", "text/html")),
                    (request(source, method="POST", data={
                        "Action": "getsubmit", "JudgeID": "7AB", "Password": "fixture",
                    }), response("int main() {}", "application/octet-stream")),
                ], handle=handle)
                item, = adapter.list_submissions()
                self.assertEqual(adapter.source(item), "int main() {}")
                self.assertFalse(adapter.http.responses)

    def test_timus_rejects_judge_id_from_another_account_before_history(self):
        with patch.dict(os.environ, {"TIMUS_JUDGE_ID": "8AB"}), redirect_stdout(io.StringIO()) as warnings:
            adapter = self.adapter("timus", [], handle="7")
            self.assertEqual(adapter.list_submissions(), [])
        self.assertIn("must match the configured author ID", warnings.getvalue())
        self.assertNotIn("8AB", warnings.getvalue())

    def test_timus_distinguishes_authentication_from_unexpected_source_responses(self):
        base = "https://acm.timus.ru"
        source = base + "/getsubmit.aspx/98.cpp"
        form = """<td><form name="GetSubmit" method="POST" action="">
            Enter your JUDGE_ID and password.
            <input type="hidden" name="Action" value="getsubmit">
            <input name="JudgeID" value="7AB"><input type="password" name="Password">
            {message}</form></td>"""
        cases = (
            (form.format(message="Invalid JUDGE_ID"), "text/html; charset=utf-8",
             "rejected the Judge ID or password"),
            (form.format(message="Wrong password"), "text/html; charset=utf-8",
             "rejected the Judge ID or password"),
            (form.format(message=""), "text/html; charset=utf-8",
             "returned the authentication form after source login"),
            ("<html><pre>unrecognized source response</pre></html>", "text/html; charset=utf-8",
             "unexpected response format"),
            ("not\x00source", "application/octet-stream", "unexpected response format"),
        )
        for body, mime, warning in cases:
            with self.subTest(warning=warning), redirect_stdout(io.StringIO()) as log:
                adapter = self.adapter("timus", [
                    (source, response(form.format(message=""), "text/html")),
                    (request(source, method="POST", data={
                        "Action": "getsubmit", "JudgeID": "7AB", "Password": "fixture",
                    }), response(body, mime)),
                ], handle="7")
                adapter.judge_id = "7AB"
                adapter.password = "fixture"
                self.assertIsNone(adapter.source(SimpleNamespace(url=source)))
                self.assertIn(warning, log.getvalue())
                self.assertNotIn("7AB", log.getvalue())
                self.assertNotIn("fixture", log.getvalue())
                self.assertFalse(adapter.http.responses)

    def test_spoj_session_status_pagination_and_download_fallback(self):
        base = "https://www.spoj.com"
        login = base + "/login/"
        profile = base + "/status/alice/"

        def row(sid, result):
            return f"""<tr><td class="kol1"><a>{sid}</a></td>
            <td class="kol2">2025-05-04 20:00:00</td><td class="sproblem"><a href="/problems/TEST/">TEST</a></td>
            <td class="kol4">{result}</td><td class="kol5">0.01</td><td></td><td class="kol7">PYTH 3.12</td></tr>"""

        adapter = self.adapter("spoj", [
            (login, '<form id="login-form" action="/login"><input type="hidden" name="token" value="csrf"></form>'),
            (request(base + "/login", method="POST",
                     data={"token": "csrf", "login_user": "alice", "password": "fixture"}),
             HTTPError("www.spoj.com", 302)),
            (profile, table(row(11, "accepted") + row(10, "wrong answer"), 'class="problems"')
             + '<a href="?start=20" rel="next">Next</a>'),
            (profile + "?start=20", table(row(8, "accepted"), 'class="problems"')),
            (base + "/files/src/plain/11", HTTPError("www.spoj.com", 404)),
            (base + "/files/src/11/", HTTPError("www.spoj.com", 404)),
            (base + "/files/src/save/11", response("print(1)")),
        ])
        first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["11", "8"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T20:00:00+00:00")
        self.assertEqual(language(first.language)[1], "py")
        self.assertEqual(adapter.source(first), "print(1)")
        self.assertFalse(adapter.http.responses)

    def test_spoj_uses_plaintext_source_without_requesting_a_download(self):
        url = "https://www.spoj.com/files/src"
        adapter = self.adapter("spoj", [(url + "/plain/11", response("print(1)\r\n"))])
        self.assertEqual(adapter.source(SimpleNamespace(submission_id="11", url=url + "/11/")), "print(1)\r\n")
        self.assertFalse(adapter.http.responses)

    def test_spoj_distinguishes_non_status_page_from_empty_submission_table(self):
        url = "https://www.spoj.com/status/alice/"
        headings = "<tr><th>ID</th><th>Date</th><th>Problem</th><th>Result</th></tr>"
        cases = (
            ("<form id='login-form'></form>", "SPOJ status table not found"),
            (table("<tr><td>Problem list</td></tr>", 'class="problems"'),
             "SPOJ status table found but no submissions parsed (1 data rows)"),
            (table(headings + "<tr><td>Different markup</td><td>Accepted</td></tr>", 'class="problems"'),
             "SPOJ status table found but no submissions parsed (1 data rows)"),
            (table(headings + '<tr><td colspan="4">No submissions</td></tr>', 'class="problems"'), ""),
        )
        for html, expected_warning in cases:
            with self.subTest(html=html):
                adapter = self.adapter("spoj", [(url, html)])
                with patch.dict(os.environ, {"SPOJ_COOKIE": "session=fixture"}), redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(adapter.list_submissions(), [])
                if expected_warning:
                    self.assertIn(expected_warning, output.getvalue())
                else:
                    self.assertEqual(output.getvalue(), "")

    def test_spoj_reports_timezone_load_failure(self):
        url = "https://www.spoj.com/status/alice/"
        html = table(
            "<tr><th>ID</th><th>Date</th><th>Problem</th><th>Result</th><th>Lang</th></tr>"
            "<tr><td>10</td><td>2026-12-05 16:40:41</td><td><a href='/problems/TEST/'>Test</a></td>"
            "<td>accepted</td><td>CPP14</td></tr>",
        )
        config = JudgeConfig("spoj", handle="alice", timezone="Invalid/Timezone")
        adapter = ADAPTERS["spoj"](config, WebFixtureHTTP((url, html)))
        with patch.dict(os.environ, {"SPOJ_COOKIE": "session=fixture"}), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(adapter.list_submissions(), [])
        self.assertIn("could not load timezone 'Invalid/Timezone'", output.getvalue())
        self.assertIn("tzdata is installed", output.getvalue())

    def test_spoj_accepted_status_cells_can_contain_action_links(self):
        def row(sid, problem, title, language):
            return f"""<tr class="kol"><td class="kol1">{sid}</td>
            <td class="kol2">2026-12-05 16:40:41</td>
            <td class="kol3"><a href="/problems/{problem}/">{title}</a></td>
            <td class="statusres"><strong>accepted</strong> <a href="/edit/{sid}">edit</a>
            <a href="/ideone/{sid}">ideone it</a></td>
            <td class="kol5">0.22</td><td>1.0M</td><td class="slang">{language}</td></tr>"""

        html = "<h1>: submissions</h1>" + table(
            row("36132423", "BACTERIAL", "Bacterial", "CPP14")
            + row("36132419", "BUGFUNNY", "Substring Check (Bug Funny)", "BF"), 'class="problems"',
        )
        adapter = self.adapter("spoj", [("https://www.spoj.com/status/alice/", html)])
        with patch.dict(os.environ, {"SPOJ_COOKIE": "session=fixture"}):
            self.assertEqual([(item.submission_id, item.verdict) for item in adapter.list_submissions()],
                             [("36132423", "accepted"), ("36132419", "accepted")])

    def test_spoj_history_uses_headers_with_checkbox_and_absolute_problem_link(self):
        html = table(
            "<tr><th>ID</th><th>DATE</th><th>PROBLEM</th><th>RESULT</th><th>TIME</th><th>MEM</th>"
            "<th>LANG</th></tr><tr><td>36132423</td><td><input type='checkbox'></td>"
            "<td>2026-12-05<br>16:40:41</td><td><a href='https://spoj.com/problems/BACTERIAL/'>Bacterial</a></td>"
            "<td><b>accepted</b> <a href='/edit/36132423'>edit</a></td><td>0.22</td><td>1M</td><td>CPP14</td></tr>",
        )
        adapter = self.adapter("spoj", [("https://www.spoj.com/status/alice/", html)])
        with patch.dict(os.environ, {"SPOJ_COOKIE": "session=fixture"}):
            item, = adapter.list_submissions()
        self.assertEqual((item.submission_id, item.problem_id, item.language), ("36132423", "BACTERIAL", "CPP14"))
        self.assertEqual(item.submitted_at.isoformat(), "2026-12-05T16:40:41+00:00")

    def test_spoj_unrecognized_timestamp_saves_redacted_status_table(self):
        html = table(
            "<tr><th>ID</th><th>DATE</th><th>PROBLEM</th><th>RESULT</th><th>LANG</th></tr>"
            "<tr><td>10</td><td>Invalid timestamp</td><td><a href='/problems/TEST/'>Test</a></td>"
            "<td>accepted</td><td>CPP14</td></tr>",
        )
        adapter = self.adapter("spoj", [("https://www.spoj.com/status/alice/", html)])
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "SPOJ_COOKIE": "session=fixture", "CP_SYNC_DEBUG_DIR": directory,
        }), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(adapter.list_submissions(), [])
            snapshot, = Path(directory).glob("spoj-*.html")
            self.assertIn(str(snapshot), output.getvalue())
            self.assertNotIn("Invalid timestamp", snapshot.read_text())
        self.assertIn("no recognizable original timestamp", output.getvalue())

    def test_spoj_bad_row_saves_redacted_html_and_reports_missing_fields(self):
        html = "<script>fixture_secret</script><table class='problems'><tr><td class='kol1' >36132423</td>" \
               "<td><a href='/elsewhere?token=fixture_secret'>Fixture private text</a></td></tr></table>"
        adapter = self.adapter("spoj", [("https://www.spoj.com/status/alice/", html)])
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
            "SPOJ_COOKIE": "session=fixture_secret", "CP_SYNC_DEBUG_DIR": directory,
        }), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(adapter.list_submissions(), [])
            path, = Path(directory).glob("spoj-*.html")
            snapshot = path.read_text()
            self.assertIn(str(path), output.getvalue())
        self.assertIn("status row 1: missing problem link", output.getvalue())
        self.assertIn('class="kol1"', snapshot)
        self.assertNotIn("fixture_secret", snapshot)
        self.assertNotIn("Fixture private text", snapshot)

    def test_spoj_browser_challenge_skips_without_attempting_to_parse_or_retry(self):
        url = "https://www.spoj.com/status/alice/"
        config = JudgeConfig("spoj", handle="alice", browser_cdp_url="http://127.0.0.1:9222")
        http = WebFixtureHTTP((url, HTTPError("www.spoj.com", 403, "Cloudflare challenge")))
        adapter = ADAPTERS["spoj"](config, http)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(adapter.list_submissions(), [])
        self.assertIn("before parsing the status table", output.getvalue())
        self.assertIn("Cloudflare challenge", output.getvalue())
        self.assertFalse(http.responses)

    def test_codechef_cookie_scoped_status_pages_and_plaintext(self):
        base = "https://www.codechef.com"
        path = base + "/status/TEST,alice"
        headers = {"Cookie": "session=fixture"}

        def row(sid, verdict, date):
            return f"""<tr><td><time datetime="{date}"></time></td><td>{verdict}</td>
            <td>Python 3</td><td><a href="/viewsolution/{sid}">View</a></td></tr>"""

        def status(rows):
            return ('<table class="dataTable"><thead><tr><th>Time</th><th>Result</th><th>Language</th>'
                    f'<th>Solution</th></tr></thead><tbody>{rows}</tbody></table>')

        adapter = self.adapter("codechef", [
            (request(base + "/users/alice", headers=headers),
             '<section class="problems-solved"><a href="/status/TEST,alice">TEST</a>'
             '<a href="/status/TEST,bob">Ignore</a></section>'),
            (request(path + "?status=15", headers=headers), status(
                row(12, '<img alt="accepted">', "2025-05-04T20:00:00") + row(11, "WA", "2025-05-04T20:00:00"))
             + '<a href="?status=15&amp;page=1">Next</a>'),
            (request(path + "?status=15&page=1", headers=headers), status(
                row(10, "Full AC", "2025-05-03T20:00:00") + row(9, "Full AC", "2025-05-03"))),
            (request(base + "/viewplaintext/12", headers=headers),
             response("<pre>print(&lt;x&gt;)\n</pre>", "text/html")),
        ], timezone="Asia/Kolkata")
        first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["12", "10"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T14:30:00+00:00")
        self.assertEqual(language(first.language)[1], "py")
        self.assertEqual(adapter.source(first), "print(<x>)\n")
        self.assertFalse(adapter.http.responses)

    def test_codechef_status_metrics_are_normalized_for_best_selection(self):
        base = "https://www.codechef.com"
        adapter = self.adapter("codechef", [
            (base + "/users/alice", '<section class="problems-solved"><a href="/status/TEST,alice">TEST</a></section>'),
            (base + "/status/TEST,alice?status=15", """
             <table><thead><tr><th>Date</th><th>Result</th><th>Execution time</th><th>Memory</th>
             <th>Language</th><th>Solution</th></tr></thead><tbody>
             <tr><td>04 May 2025 20:00</td><td>AC</td><td>0.42 s</td><td>2048 KB</td><td>JAVA</td>
             <td><a href="/viewsolution/12">View</a></td></tr>
             </tbody></table>
             """),
        ])
        item, = adapter.list_submissions()
        self.assertEqual((item.runtime, item.memory), (420, 2.048))
        self.assertEqual(submission_summary(item), "[CodeChef] TEST. TEST - Runtime 420 ms, Memory 2.048 MB")
        self.assertEqual(language(item.language)[1], "java")
        self.assertFalse(adapter.http.responses)

    def test_codechef_relative_recent_activity_uses_verified_submission_date(self):
        base = "https://www.codechef.com"
        headers = {"Cookie": "session=fixture"}
        route = "/practice/course/cpp/PCPP01/problems/INSTNOODLE"

        def row(sid):
            return f"""<tr><td title="21 min ago"><i class="fa-clock-o"></i></td>
                <td><a href="{route}">INSTNOODLE</a></td><td><img alt="accepted"></td>
                <td>C++</td><td><a href="/viewsolution/{sid}">View</a></td></tr>"""

        def detail(sid, owner):
            return request(base + f"/api/submission-details/{sid}", headers=headers), {
                "status": "success", "data": {"other_details": {
                    "submissionId": sid, "submissionOwnerHandle": owner, "problemCode": "INSTNOODLE",
                    "submissionDate": 1796486413000, "submissionTime": "0.00", "submissionMemory": "3.7M",
                }},
            }

        adapter = self.adapter("codechef", [
            (base + "/users/alice", "<section class='problems-solved'></section>"),
            (base + "/recent/user", {"max_page": 1, "content": """
            <table><thead><tr><th>Time</th><th>Problem</th><th>Result</th><th>Lang</th><th>Solution</th></tr></thead>
            """ + f"<tbody>{row('21')}{row('20')}</tbody></table>"}),
            detail("21", "ALICE"),
            detail("20", "bob"),
        ])
        item, = adapter.list_submissions()
        self.assertEqual(item.submission_id, "21")
        self.assertEqual(item.submitted_at.isoformat(), "2026-12-05T16:00:13+00:00")
        self.assertEqual((item.problem_url, item.contest_id), (base + route, "PCPP01"))
        self.assertEqual((item.runtime, item.memory), (0, 3.7))
        self.assertFalse(adapter.http.responses)

    def test_codechef_merges_recent_and_course_history_with_owner_validation(self):
        base = "https://www.codechef.com"
        headers = {"Cookie": "session=fixture"}

        def detail(sid, code, owner="alice"):
            return request(base + f"/api/submission-details/{sid}", headers=headers), {
                "status": "success", "data": {"other_details": {
                    "submissionId": str(sid), "problemCode": code, "submissionOwnerHandle": owner,
                    "submissionDate": 1772798400000, "languageShortName": "C++",
                    "humanReadableResult": "Accepted", "submissionTime": "0.04", "submissionMemory": "3.7M",
                }},
            }

        def syllabus(contest, *rows):
            return {"status": "success", "modules": [{"submodules": [{
                "contest_code": contest, "problems_with_status": [
                    {"code": code, "status": status, "contentType": kind} for code, status, kind in rows
                ],
            }]}]}

        adapter = self.adapter("codechef", [
            (base + "/users/alice", '<section class="problems-solved">'
             '<a href="/practice/cpp">Practice C++</a><a href="/learn/course/python">Learn Python</a>'
             '<a href="https://other.example/practice/ignored">Ignore</a><h3>Total Problems Solved: 3</h3></section>'),
            (request(base + "/recent/user", params={"page": 0, "user_handle": "alice"}),
             {"max_page": 1, "content": """
              <table><thead><tr><th>Time</th><th>Problem</th><th>Result</th><th>Lang</th><th>Solution</th></tr></thead>
              <tbody><tr><td title="2026-03-06T12:00:00+00:00"></td>
              <td><a href="/practice/course/cpp/PCPP01/problems/NOODLE">NOODLE</a></td>
              <td>AC</td><td>C++</td><td><a href="/viewsolution/30">View</a></td></tr></tbody></table>
              """}),
            (request(base + "/api/learn/syllabus/python", headers=headers),
             syllabus("PY01", ("LOOP", "solved", "default"))),
            (request(base + "/api/problems/my-submissions/PY01/LOOP", headers=headers),
             {"submissions": [{"id": "10"}]}),
            detail(10, "LOOP", "bob"),
            (request(base + "/api/practice/syllabus/cpp", headers=headers), syllabus(
                "PCPP01", ("NOODLE", "solved", "default"), ("OLDER", "solved", "default"),
                ("QUIZ", "solved", "mcq"), ("UNTRIED", "unattempted", "default"),
            )),
            (request(base + "/api/problems/my-submissions/PCPP01/NOODLE", headers=headers),
             {"submissions": [{"id": 30}, {"id": 29}, {"id": 29}]}),
            detail(29, "NOODLE"),
            (request(base + "/api/problems/my-submissions/PCPP01/OLDER", headers=headers),
             {"submissions": [{"id": 20}]}),
            detail(20, "OLDER"),
            (request(base + "/api/problems/my-submissions/PCPP01/QUIZ", headers=headers),
             {"submissions": []}),
        ])
        with redirect_stdout(io.StringIO()) as output:
            records = adapter.list_submissions()
        self.assertEqual([item.submission_id for item in records], ["30", "29", "20"])
        older = records[-1]
        self.assertEqual((older.contest_id, older.problem_url),
                         ("PCPP01", base + "/practice/course/cpp/PCPP01/problems/OLDER"))
        self.assertEqual((older.submitted_at, older.runtime, older.memory), (timestamp(1772798400), 40, 3.7))
        self.assertIn("profile reports 3 solved problem(s); history exposed 2 distinct accepted problem(s)",
                      output.getvalue())
        self.assertIn("did not expose accepted submissions for every profile solve", output.getvalue())
        self.assertIn("linked syllabuses marked 4 distinct problem(s) solved; "
                      "2 solved course entries lack a verified accepted submission", output.getvalue())
        self.assertIn("no verified accepted submission for solved course entry PCPP01/QUIZ (mcq)", output.getvalue())
        self.assertIn("no verified accepted submission for solved course entry PY01/LOOP (default)", output.getvalue())
        self.assertNotIn("course entry PCPP01/NOODLE", output.getvalue())
        self.assertFalse(adapter.http.responses)

    def test_codechef_loads_course_syllabus_when_recent_activity_is_empty(self):
        base = "https://www.codechef.com"
        adapter = self.adapter("codechef", [
            (base + "/users/alice", '<section class="problems-solved"><a href="/practice/cpp">C++</a></section>'),
            (base + "/recent/user", {"max_page": 0, "content": ""}),
            (base + "/api/practice/syllabus/cpp", {"status": "success", "modules": []}),
        ])
        self.assertEqual(adapter.list_submissions(), [])
        self.assertFalse(adapter.http.responses)

    def test_codechef_prefers_structured_markdown_to_legacy_example_body(self):
        base = "https://www.codechef.com"
        adapter = self.adapter("codechef", [
            (base + "/api/contests/PCPP01/problems/INSTNOODLE", {
                "status": "success", "problem_code": "INSTNOODLE", "problem_name": "Chef and Instant Noodles",
                "body": "This is an example statement in markdown.",
                "problemComponents": {
                    "statement": "Cook **noodles** in $X$ stoves.\n\n![Stoves](/assets/stoves.png)",
                    "inputFormat": "- Two space-separated integers $X$ and $Y$.",
                    "inputFormatState": True,
                    "outputFormat": "- Print the maximum served.",
                    "constraints": "- $1 \\leq X, Y \\leq 1000$",
                    "subtasks": "Unpublished section",
                    "subtasksState": False,
                    "sampleTestCases": [{"input": "3 7\n", "output": "21", "explanation": "Cook $3$ per minute."}],
                },
            }),
        ])
        item = Submission("codechef", "21", "INSTNOODLE", "INSTNOODLE", timestamp(1796486413), "C++",
                          base + "/viewsolution/21", base + "/practice/course/cpp/PCPP01/problems/INSTNOODLE",
                          contest_id="PCPP01")
        result = adapter.statement(item)
        self.assertEqual(result.body, (
            "Cook **noodles** in $X$ stoves.\n\n![Stoves](/assets/stoves.png)\n\n"
            "### Input Format\n\n- Two space-separated integers $X$ and $Y$.\n\n"
            "### Output Format\n\n- Print the maximum served.\n\n"
            "### Constraints\n\n- $1 \\leq X, Y \\leq 1000$\n\n"
            "### Sample 1\n\n**Input**\n\n```\n3 7\n```\n\n"
            "**Output**\n\n```\n21\n```\n\n**Explanation**\n\nCook $3$ per minute."
        ))
        self.assertFalse(adapter.http.responses)

    def test_access_errors_defer_history_for_each_adapter(self):
        for judge, path in [
            ("kattis", "/login/email"), ("timus", "/status.aspx"),
            ("spoj", "/login/"), ("codechef", "/users/alice"),
        ]:
            base = ADAPTERS[judge].base_url
            for status, challenge in [(401, None), (403, "Cloudflare challenge"), (429, None)]:
                with self.subTest(judge=judge, status=status):
                    adapter = self.adapter(judge, [
                        (base + path, HTTPError("judge.test", status, challenge)),
                    ], handle="7" if judge == "timus" else "alice")
                    with redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(adapter.list_submissions(), [])
                    self.assertIn(challenge or f"HTTP {status}", output.getvalue())
                    self.assertIn("without writing partial history", output.getvalue())
                    self.assertFalse(adapter.http.responses)

    def test_kattis_and_spoj_unsafe_login_forms_are_not_archived(self):
        kattis = self.adapter("kattis", [
            ("https://open.kattis.com/login/email", KATTIS_LOGIN_FORM.replace(
                '<form method="post">', '<form method="post" action="https://elsewhere.test/login">',
            )),
        ])
        spoj = self.adapter("spoj", [("https://www.spoj.com/login/",
                                     '<form id="login-form" action="https://elsewhere.test/login"></form>')])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(kattis.list_submissions(), [])
            self.assertEqual(spoj.list_submissions(), [])
        self.assertIn("unexpected Kattis email login target", output.getvalue())
        self.assertIn("unexpected SPOJ login target", output.getvalue())
        self.assertNotIn("fixture", output.getvalue())

    def test_codechef_source_rate_limit_pauses_remaining_downloads(self):
        adapter = self.adapter("codechef", [
            ("https://www.codechef.com/viewplaintext/11", HTTPError("www.codechef.com", 303)),
            ("https://www.codechef.com/viewplaintext/12", HTTPError("www.codechef.com", 429)),
        ])
        with redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(adapter.source(SimpleNamespace(submission_id="11")))
            self.assertIsNone(adapter.source(SimpleNamespace(submission_id="12")))
            self.assertIsNone(adapter.source(SimpleNamespace(submission_id="13")))
        self.assertIn("HTTP 303", output.getvalue())
        self.assertIn("paused for this run", output.getvalue())
        self.assertFalse(adapter.http.responses)

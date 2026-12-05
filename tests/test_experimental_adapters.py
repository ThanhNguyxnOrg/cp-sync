import io
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from test_adapters import FixtureHTTP

from cp_sync.config import JudgeConfig
from cp_sync.http import HTTPError
from cp_sync.judges import ADAPTERS
from cp_sync.model import language


def response(text, mime="text/plain"):
    return SimpleNamespace(text=text, headers={"Content-Type": mime})


def request(url, **fields):
    def compare(actual, kwargs):
        assert actual == url, (actual, url)
        for key, value in fields.items():
            assert kwargs[key] == value, (key, kwargs[key], value)
    return compare


def table(row="", attrs=""):
    return f"<table {attrs}><tbody>{row}</tbody></table>"


class WebFixtureHTTP(FixtureHTTP):
    def request(self, method, url, **kwargs):
        return self.next(url, {"method": method, **kwargs})


class ExperimentalAdaptersTest(unittest.TestCase):
    def adapter(self, name, fixtures, handle="alice", timezone="UTC"):
        secrets = patch.dict(os.environ, {
            "KATTIS_TOKEN": "fixture", "TIMUS_PASSWORD": "fixture",
            "SPOJ_PASSWORD": "fixture", "CODECHEF_COOKIE": "session=fixture",
        })
        secrets.start()
        self.addCleanup(secrets.stop)
        return ADAPTERS[name](JudgeConfig(name, handle=handle, timezone=timezone), WebFixtureHTTP(*fixtures))

    def test_kattis_token_pagination_and_single_file_download(self):
        base = "https://open.kattis.com"
        profile = base + "/users/alice"

        def page(index, body=""):
            return (request(profile, params={"tab": "submissions", "page": index, "status": "AC"}),
                    '<div id="submissions-tab">' + table(body) + "</div>")

        def row(sid, result):
            return f"""<tr data-submission-id="{sid}"><td></td>
            <td><time datetime="2025-05-04T20:00:00+02:00"></time></td><td></td>
            <td><a href="/problems/hello">Hello</a></td><td>{result}</td><td>0.01 s</td><td>C++</td>
            <td>1/1</td><td><a href="/submissions/{sid}">View</a></td></tr>"""

        adapter = self.adapter("kattis", [
            (request(base + "/login", method="POST",
                     data={"user": "alice", "token": "fixture", "script": "true"}),
             response("Success")),
            page(0, row(32, "Accepted") + row(31, "Wrong Answer")),
            page(1, row(30, "Accepted")), page(2),
            (base + "/submissions/32", '<a href="/submissions/32/source/hello.cpp">Download</a>'
             '<a href="https://elsewhere.test/submissions/32/source/fake.cpp">Ignore</a>'),
            (base + "/submissions/32/source/hello.cpp", response("int main() {}")),
            (base + "/submissions/30", '<a href="/submissions/30/source/a.cpp">A</a>'
             '<a href="/submissions/30/source/b.cpp">B</a>'),
        ])
        first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["32", "30"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T18:00:00+00:00")
        self.assertEqual(language(first.language)[1], "cpp")
        self.assertEqual(adapter.source(first), "int main() {}")
        self.assertIsNone(adapter.source(second))
        self.assertFalse(adapter.http.responses)

    def test_timus_author_filter_cursor_and_authenticated_source_form(self):
        base = "https://acm.timus.ru"
        url = base + "/status.aspx"

        def row(sid, author=7):
            return f"""<tr class="even"><td class="id">{sid}</td>
            <td class="date"><nobr>20:15:22</nobr><br><nobr>4 May 2025</nobr></td>
            <td class="coder"><a href="author.aspx?id={author}">Alice</a></td>
            <td class="problem"><a href="problem.aspx?space=1&amp;num=1000">1000. A+B</a></td>
            <td class="language">G++ 13.2 x64</td><td class="verdict_ac">Accepted</td>
            <td class="runtime">0.01</td></tr>"""

        params = {"space": "1", "author": "7", "locale": "en"}
        source = base + "/getsubmit.aspx?id=98"
        adapter = self.adapter("timus", [
            (request(url, params=params), table(row(98) + row(97, author=8), 'class="status"')
             + '<a href="status.aspx?space=1&amp;author=7&amp;from=96">Next 10</a>'),
            (request(url, params=params | {"from": "96"}), table(row(96), 'class="status"')),
            (source, response("<form></form>", "text/html")),
            (request(source, method="POST", data={"Action": "getsubmit", "JudgeID": "7", "Password": "fixture"}),
             response("int main() {}", "application/octet-stream")),
        ], handle="7", timezone="Asia/Yekaterinburg")
        first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["98", "96"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T15:15:22+00:00")
        self.assertEqual(language(first.language)[1], "cpp")
        self.assertEqual(adapter.source(first), "int main() {}")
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
            (base + "/files/src/11/", HTTPError("www.spoj.com", 404)),
            (base + "/files/src/save/11", response("print(1)")),
        ])
        first, second = adapter.list_submissions()
        self.assertEqual([i.submission_id for i in (first, second)], ["11", "8"])
        self.assertEqual(first.submitted_at.isoformat(), "2025-05-04T20:00:00+00:00")
        self.assertEqual(language(first.language)[1], "py")
        self.assertEqual(adapter.source(first), "print(1)")
        self.assertFalse(adapter.http.responses)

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

    def test_access_errors_defer_history_for_each_adapter(self):
        for judge, path in [
            ("kattis", "/login"), ("timus", "/status.aspx"),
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

    def test_kattis_rejected_login_and_spoj_unsafe_form_are_not_archived(self):
        kattis = self.adapter("kattis", [("https://open.kattis.com/login", response("Login failed"))])
        spoj = self.adapter("spoj", [("https://www.spoj.com/login/",
                                     '<form id="login-form" action="https://elsewhere.test/login"></form>')])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(kattis.list_submissions(), [])
            self.assertEqual(spoj.list_submissions(), [])
        self.assertIn("script login rejected", output.getvalue())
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

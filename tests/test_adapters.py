import hashlib
import io
import os
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

from cp_sync.config import JudgeConfig
from cp_sync.http import HTTP, HTTPError
from cp_sync.judges import ADAPTERS
from cp_sync.judges.atcoder import INDEX
from cp_sync.model import SyncError, timestamp


class FixtureHTTP:
    def __init__(self, *responses):
        self.responses = list(responses)

    def next(self, url, kwargs):
        expected, response = self.responses.pop(0)
        if callable(expected):
            expected(url, kwargs)
        else:
            assert expected == url, (expected, url)
        if isinstance(response, Exception):
            raise response
        return response

    def json(self, url, **kwargs):
        return self.next(url, kwargs)

    def text(self, url, **kwargs):
        return self.next(url, kwargs)

    def request(self, method, url, **kwargs):
        assert method == "GET"
        return self.next(url, kwargs)


class AdaptersTest(unittest.TestCase):
    def adapter(self, name, fixtures, **kwargs):
        with patch.dict(os.environ, {
            "LEETCODE_SESSION": "sample-session", "LEETCODE_CSRF_TOKEN": "sample-csrf",
            "DMOJ_COOKIE": "sessionid=sample", "VNOJ_COOKIE": "sessionid=sample",
            "HR_COOKIE": "sample", "CSES_COOKIE": "PHPSESSID=sample",
        }):
            return ADAPTERS[name](JudgeConfig(name, handle="alice", **kwargs), FixtureHTTP(*fixtures))

    def leetcode(self, signed_in="alice"):
        graphql = "https://leetcode.com/graphql/"

        def validate(url, kwargs):
            self.assertEqual(url, graphql)
            self.assertEqual(kwargs["headers"]["x-csrftoken"], "sample-csrf")
            self.assertIn("LEETCODE_SESSION=sample-session", kwargs["headers"]["Cookie"])
            self.assertIn("userStatus", kwargs["json"]["query"])

        return self.adapter("leetcode", [
            (validate, {"data": {"userStatus": {"username": signed_in, "isSignedIn": True}}}),
            (graphql, {"data": {"submissionList": {"hasNext": True, "submissions": [
                {"id": "012", "title": "Two Sum", "titleSlug": "two-sum", "lang": "cpp",
                 "timestamp": "1700000002", "statusDisplay": "Accepted", "runtime": "2 ms",
                 "memory": "5.4 MB"},
                {"id": "011", "timestamp": "1700000001", "statusDisplay": "Wrong Answer"},
            ]}}}),
            (graphql, {"data": {"submissionList": {"hasNext": False, "submissions": []}}}),
            (graphql, {"data": {"submissionDetails": {"code": "return 2;", "question": {"questionId": "1"}}}}),
            (graphql, {"data": {"question": {"content": "<p>Description</p>"}}}),
        ])

    def test_leetcode_auth_list_source_and_statement(self):
        adapter = self.leetcode()
        item, = list(adapter.list_submissions())
        self.assertEqual((item.problem_id, item.runtime, item.memory), ("two-sum", 2.0, 5.4))
        item = adapter.details(item)
        self.assertEqual((item.problem_index, item.code), ("0001", "return 2;"))
        self.assertEqual(adapter.statement(item), "<p>Description</p>")
        self.assertFalse(adapter.http.responses)

    def test_leetcode_rejects_another_account_before_listing(self):
        with self.assertRaisesRegex(SyncError, "configured handle"):
            list(self.leetcode("bob").list_submissions())

    def test_codeforces_uses_signed_sources_and_defers_active_contests(self):
        base = "https://codeforces.com/api"

        def args(url, kwargs):
            self.assertEqual(url, f"{base}/user.status")
            params = kwargs["params"].copy()
            sig = params.pop("apiSig")
            query = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
            checksum = hashlib.sha512(f"{sig[:6]}/user.status?{query}#sample-secret".encode()).hexdigest()
            self.assertEqual(sig[6:], checksum)
            self.assertEqual(params["includeSources"], "true")

        submission = {
            "id": 5, "contestId": 10, "creationTimeSeconds": 1700000000,
            "verdict": "OK", "author": {"members": [{"handle": "Alice"}]},
            "programmingLanguage": "PyPy 3", "sourceBase64": "cHJpbnQoMSk=",
            "problem": {"index": "A", "name": "Example"},
        }
        adapter = self.adapter("codeforces", [
            (f"{base}/contest.list", {"status": "OK", "result": [
                {"id": 10, "phase": "FINISHED", "name": "Round 10"}, {"id": 11, "phase": "CODING"},
            ]}),
            (f"{base}/contest.list", {"status": "OK", "result": []}),
            (args, {"status": "OK", "result": [
                submission, submission | {"id": 6, "contestId": 11},
                submission | {"id": 7, "verdict": "WRONG_ANSWER"},
            ]}),
        ])
        with patch.dict(os.environ, {"CF_API_KEY": "sample-key", "CF_API_SECRET": "sample-secret"}):
            item, = list(adapter.list_submissions())
        self.assertEqual((item.problem_id, item.contest_name, item.code), ("10-A", "Round 10", "print(1)"))
        self.assertFalse(adapter.http.responses)

    def test_codeforces_public_preview_does_not_send_credentials_or_request_source(self):
        base = "https://codeforces.com/api"

        def public(url, kwargs):
            self.assertEqual(url, f"{base}/user.status")
            self.assertEqual(kwargs["params"], {"handle": "alice", "from": 1, "count": 1000})

        adapter = self.adapter("codeforces", [
            (f"{base}/contest.list", {"status": "OK", "result": []}),
            (f"{base}/contest.list", {"status": "OK", "result": []}),
            (public, {"status": "OK", "result": [{
                "id": 5, "contestId": 10, "creationTimeSeconds": 1700000000, "verdict": "OK",
                "author": {"members": [{"handle": "alice"}]}, "programmingLanguage": "GNU C++20",
                "problem": {"index": "A", "name": "Sample"}, "sourceCode": "Unexpected source",
            }]}),
        ], public_only=True)
        submission, = list(adapter.list_submissions())
        self.assertIsNone(submission.code)

    def test_atcoder_overlaps_inclusive_cursor_and_reads_public_source(self):
        submissions = INDEX + "/atcoder-api/v3/user/submissions"
        item = {
            "id": 501, "epoch_second": 1700000500, "user_id": "alice",
            "result": "AC", "contest_id": "abc300", "problem_id": "abc300_a",
            "language": "Python (CPython 3.11.4)", "execution_time": 16,
        }
        full = [item | {"id": i, "result": "WA", "epoch_second": 1700000000 + i}
                for i in range(1, 500)] + [item]

        def check_cursor(url, kwargs):
            self.assertEqual(url, submissions)
            self.assertEqual(kwargs["params"]["from_second"], item["epoch_second"])

        adapter = self.adapter("atcoder", [
            (INDEX + "/resources/problems.json", [{"id": "abc300_a", "name": "N-choice question"}]),
            (submissions, full),
            (check_cursor, [item, item | {"id": 502, "epoch_second": 1700000501}]),
            ("https://atcoder.jp/contests/abc300/submissions/501",
             '<pre id="submission-code">if i &lt; 2:\n    print(i)</pre>'),
            ("https://atcoder.jp/contests/abc300/submissions/502", HTTPError("atcoder.jp", 403)),
        ])
        first, second = list(adapter.list_submissions())
        self.assertEqual(first.problem_name, "N-choice question")
        self.assertEqual(adapter.source(first), "if i < 2:\n    print(i)")
        self.assertIsNone(adapter.source(second))

    def test_dmoj_family_validates_page_and_reads_authenticated_plain_source(self):
        for name, origin in (("dmoj", "https://dmoj.ca"), ("vnoj", "https://oj.vnoi.info")):
            with self.subTest(name=name):
                item = {"id": 120, "user": "alice", "result": "AC", "problem": "aplusb",
                        "date": "2025-01-02T13:00:00+07:00", "language": "PY3", "contest": None}

                def next_page(url, kwargs):
                    self.assertEqual(url, origin + "/api/v2/submissions")
                    self.assertEqual(kwargs["params"], {"page": 2, "result": "AC", "user": "alice"})

                adapter = self.adapter(name, [
                    (origin + "/api/v2/submissions", {"data": {
                        "page_index": 1, "has_more": True, "objects": [item | {"id": 119, "user": "bob"}],
                    }}),
                    (next_page, {"data": {"page_index": 2, "has_more": False, "objects": [item]}}),
                    (origin + "/src/120/raw", SimpleNamespace(
                        headers={"Content-Type": "text/plain; charset=UTF-8"}, text="print(3)"
                    )),
                ])
                solution, = list(adapter.list_submissions())
                self.assertEqual(solution.submitted_at, datetime(2025, 1, 2, 6, tzinfo=UTC))
                self.assertEqual(adapter.source(solution), "print(3)")

    def test_vnoj_discards_partial_history_when_cloudflare_challenges_a_later_page(self):
        origin = "https://oj.vnoi.info"
        adapter = self.adapter("vnoj", [
            (origin + "/api/v2/submissions", {"data": {"page_index": 1, "has_more": True, "objects": [
                {"id": 120, "user": "alice", "result": "AC", "problem": "aplusb",
                 "date": "2025-01-02T13:00:00+07:00", "language": "PY3", "contest": None},
            ]}}),
            (origin + "/api/v2/submissions", HTTPError("oj.vnoi.info", 403, "Cloudflare challenge")),
        ])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(list(adapter.list_submissions()), [])
        self.assertIn("Cloudflare challenge", output.getvalue())
        self.assertIn("will retry next run", output.getvalue())

    def test_atcoder_pauses_source_requests_after_cloudfront_block(self):
        adapter = self.adapter("atcoder", [
            ("https://atcoder.jp/submission", HTTPError("atcoder.jp", 403, "CloudFront block")),
        ])
        with redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(adapter.source(SimpleNamespace(url="https://atcoder.jp/submission")))
            self.assertIsNone(adapter.source(SimpleNamespace(url="https://atcoder.jp/another")))
        self.assertIn("CloudFront block", output.getvalue())
        self.assertIn("retry next time", output.getvalue())

    def test_transport_recognizes_cloudflare_challenge_even_on_http_200(self):
        http = HTTP()
        with patch.object(http.session, "request", return_value=SimpleNamespace(
                status_code=200, headers={"CF-Mitigated": "challenge"})):
            with self.assertRaises(HTTPError) as raised:
                http.json("https://oj.vnoi.info/api/v2/submissions")
        self.assertEqual(raised.exception.blocked_by, "Cloudflare challenge")

    def test_hackerrank_uses_owned_bulk_records_detail_fallback_and_optional_contests(self):
        base = "https://www.hackerrank.com/rest/contests"
        item = {"id": 22, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings",
                "created_at_epoch": 0}

        def owned(url, kwargs):
            self.assertEqual(url, base + "/master/submissions")
            self.assertEqual(kwargs["headers"]["Cookie"], "_hrank_session=sample")
            self.assertEqual(kwargs["params"], {"offset": 0, "limit": 10})

        adapter = self.adapter("hackerrank", [
            (base + "/master/hackers/alice/profile", {"model": {"id": 7, "username": "alice"}}),
            (owned, {"models": [item, item | {"id": 23, "hacker_id": 2}, item | {"id": 24, "custom": "true"}],
                     "total": 3}),
            (base + "/master/challenges/strings/submissions/22",
             {"model": {"id": 22, "created_at": "2024-01-02T15:00:00Z",
                        "language": "cpp", "code": "int main() {}"}}),
            (base + "/projecteuler/submissions", HTTPError("www.hackerrank.com", 404)),
        ], contests=["projecteuler"])
        submission, = list(adapter.list_submissions())
        self.assertEqual(submission.submitted_at, timestamp("2024-01-02T15:00:00Z"))
        self.assertEqual(adapter.details(submission).code, "int main() {}")
        self.assertFalse(adapter.http.responses)

    def test_hackerrank_rejects_incomplete_bulk_history(self):
        base = "https://www.hackerrank.com/rest/contests"
        adapter = self.adapter("hackerrank", [
            (base + "/master/hackers/alice/profile", {"model": {"id": 7, "username": "alice"}}),
            (base + "/master/submissions", {"models": [{"id": 7}], "total": 2}),
            (base + "/master/submissions", {"models": [], "total": 2}),
        ])
        with self.assertRaisesRegex(SyncError, "reported count"):
            list(adapter.list_submissions())

    def test_cses_reads_original_date_from_the_authenticated_result(self):
        base = "https://cses.fi"
        account = '<a class="account" href="/user/7">Alice</a>'
        adapter = self.adapter("cses", [
            (base + "/problemset/list/", account + """
             <ul class="task-list">
               <li><a href="/problemset/task/1068">Weird Algorithm<span class="task-score icon full"></span></a></li>
               <li><a href="/problemset/task/1069">Repetitions<span class="task-score icon zero"></span></a></li>
             </ul>"""),
            (base + "/problemset/task/1068", account + """
             <a href="/problemset/result/42/"><span class="task-score icon full"></span></a>
             <a href="/problemset/result/43/"><span class="task-score icon zero"></span></a>"""),
            (base + "/problemset/result/42/", account + """
             <table>
               <tr><td>Verdict:</td><td>ACCEPTED</td></tr>
               <tr><td>Submission time:</td><td>2025-01-02 13:00:00</td></tr>
               <tr><td>Language:</td><td>C++17</td></tr>
             </table><pre class="prettyprint linenums">a &lt; b</pre>"""),
        ], timezone="Asia/Ho_Chi_Minh")
        item, = list(adapter.list_submissions())
        self.assertEqual(item.submitted_at, datetime(2025, 1, 2, 6, tzinfo=UTC))
        self.assertEqual(item.code, "a < b")
        self.assertFalse(adapter.http.responses)

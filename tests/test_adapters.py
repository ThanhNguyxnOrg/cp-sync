import hashlib
import io
import os
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cp_sync.config import JudgeConfig
from cp_sync.engine import file_fields, select, solution_path
from cp_sync.http import HTTP, HTTPError, RequestBudgetExceeded
from cp_sync.judges import ADAPTERS
from cp_sync.judges.atcoder import INDEX
from cp_sync.model import SyncError, language, timestamp
from cp_sync.presentation import render_statement, submission_summary
from cp_sync.statement import statement_markdown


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

    def test_aizu_history_pagination_and_public_review(self):
        base = "https://onlinejudge.u-aizu.ac.jp/api"
        first = {"judgeId": 7, "userId": "Alice", "problemId": "0001", "status": 4,
                 "submissionDate": 1700000000123, "language": "C++23", "cpuTime": 0, "memory": 35}
        review = {"judgeId": 7, "userId": "Alice", "problemId": "0001",
                  "policy": "public", "sourceCode": "// fixture"}

        def page(index):
            def check(url, kwargs):
                self.assertEqual(url, base + "/submission_records/users/alice")
                self.assertEqual(kwargs["params"], {"page": index, "size": 2})
                self.assertEqual(kwargs["headers"], {})
            return check

        adapter = self.adapter("aizu", [
            (page(0), [first, first | {"judgeId": 6, "status": 1}]),
            (page(1), [first | {"judgeId": 5, "userId": "someone-else"}]),
            (base + "/reviews/7", review | {"policy": "private"}),
            (base + "/reviews/7", review | {"problemId": "0002"}),
            (base + "/reviews/7", review),
            ("https://onlinejudge.u-aizu.ac.jp/resources/descriptions/en/0001.html",
             "<p>Statement without a title</p><h2>Input</h2><p>Read an integer.</p>"),
        ])
        adapter.page_size = 2
        item, = adapter.list_submissions()
        self.assertEqual((item.submitted_at, item.runtime, language(item.language)),
                         (datetime(2023, 11, 14, 22, 13, 20, 123000, tzinfo=UTC), 0, ("cpp", "cpp")))
        self.assertIsNone(adapter.source(item))
        self.assertIsNone(adapter.source(item))
        self.assertEqual(adapter.source(item), "// fixture")
        self.assertEqual(adapter.statement(item).body, "Statement without a title\n\n## Input\n\nRead an integer.")
        self.assertFalse(adapter.http.responses)

    def test_library_checker_offsets_and_source_identity(self):
        base = "https://v3.api.judge.yosupo.jp/submissions"
        first = {"id": 25, "problem_name": "aplusb", "problem_title": "A + B",
                 "user_name": "alice", "status": "AC", "lang": "rust", "time": 0.001, "memory": 128,
                 "submission_time": "2025-05-04T11:10:24.476191Z"}

        def page(skip):
            def check(url, kwargs):
                self.assertEqual(url, base)
                self.assertEqual(kwargs["params"], {
                    "user": "alice", "status": "AC", "order": "-id", "limit": 100, "skip": skip,
                })
                self.assertEqual(kwargs["headers"], {})
            return check

        adapter = self.adapter("library-checker", [
            (page(0), {"count": 3, "submissions": [first, first | {"id": 24, "user_name": "bob"}]}),
            (page(2), {"count": 3, "submissions": [first | {"id": 23, "status": "WA"}]}),
            (base + "/25", {"overview": first | {"id": 26}, "source": "mismatch"}),
            (base + "/25", {"overview": first, "source": "fn main() {}"}),
        ])
        item, = adapter.list_submissions()
        self.assertEqual(item.submitted_at.isoformat(), "2025-05-04T11:10:24.476191+00:00")
        self.assertEqual(language(item.language), ("rust", "rs"))
        self.assertIsNone(adapter.source(item))
        self.assertEqual(adapter.source(item), "fn main() {}")
        self.assertFalse(adapter.http.responses)

    def test_yukicoder_filtered_pages_japan_time_and_raw_source(self):
        base = "https://yukicoder.me"

        def cell_row(sid, owner=123, verdict="AC"):
            return f"""<tr><td class="col-id"><a href="/submissions/{sid}">{sid}</a></td>
            <td class="time col-date">2025-05-04 18:00:00</td>
            <td class="table_username col-user"><a href="/users/{owner}">alice</a></td>
            <td class="col-problem"><a href="/problems/no/17">No.17 Example</a></td>
            <td class="col-lang">C++23</td><td class="col-status"><span>{verdict}</span></td>
            <td class="col-score">300</td><td class="col-runtime">9 ms</td></tr>"""

        def page(index):
            def check(url, kwargs):
                self.assertEqual(url, base + "/submissions")
                self.assertEqual(kwargs["params"], {"submitter": "123", "status": "AC", "page": index})
            return check

        table = '<table class="table submissions-table">{}</table>'
        adapter = ADAPTERS["yukicoder"](JudgeConfig("yukicoder", handle="123"), FixtureHTTP(
            (page(1), table.format(cell_row(3) + cell_row(2, owner=99))
             + '<a href="/submissions?submitter=123&amp;page=2&amp;status=AC">next</a>'),
            (page(2), table.format(cell_row(1, verdict="WA"))),
            (base + "/submissions/3/source", SimpleNamespace(headers={"Content-Type": "text/html"}, text="login")),
            (base + "/submissions/3/source", SimpleNamespace(headers={"Content-Type": "text/plain"},
                                                             text="// source")),
        ))
        item, = adapter.list_submissions()
        self.assertEqual((item.problem_id, item.score, item.runtime), ("17", 300, 9))
        self.assertEqual(item.submitted_at.isoformat(), "2025-05-04T09:00:00+00:00")
        self.assertEqual(language(item.language), ("cpp", "cpp"))
        self.assertIsNone(adapter.source(item))
        self.assertEqual(adapter.source(item), "// source")
        self.assertFalse(adapter.http.responses)
        adapter.http = FixtureHTTP((page(1), table.format("<tr><th>ID</th></tr>")))
        self.assertEqual(adapter.list_submissions(), [])

    def test_public_adapters_defer_restricted_or_rate_limited_history_and_source(self):
        for name, path, detail in [
            ("aizu", "/api/submission_records/users/alice", "/api/reviews/1"),
            ("library-checker", "/submissions", "/submissions/1"),
            ("yukicoder", "/submissions", "/submissions/1/source"),
        ]:
            for status, block in [(401, None), (403, None), (429, None), (403, "Cloudflare challenge")]:
                with self.subTest(judge=name, status=status, block=block):
                    cls = ADAPTERS[name]
                    err = HTTPError("public.example", status, block)
                    adapter = cls(JudgeConfig(name, handle="123" if name == "yukicoder" else "alice"),
                                  FixtureHTTP((cls.base_url + path, err), (cls.base_url + detail, err)))
                    item = SimpleNamespace(submission_id="1")
                    with redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(adapter.list_submissions(), [])
                        self.assertIsNone(adapter.source(item))
                        if block or status == 429:
                            self.assertIsNone(adapter.source(item))
                    self.assertIn("without writing partial history", output.getvalue())
                    self.assertIn(block or f"HTTP {status}", output.getvalue())
                    self.assertFalse(adapter.http.responses)

    def test_codeforces_gym_uses_contest_metadata_and_gym_links(self):
        base = "https://codeforces.com"
        item = {"id": 55, "contestId": 100001, "creationTimeSeconds": 1700000000, "verdict": "OK",
                "author": {"members": [{"handle": "alice"}]}, "programmingLanguage": "GNU C++20",
                "problem": {"index": "A", "name": "Gym Sample"}}
        adapter = self.adapter("codeforces", [
            (base + "/api/contest.list", {"status": "OK", "result": []}),
            (base + "/api/contest.list", {"status": "OK", "result": [
                {"id": 100001, "phase": "FINISHED", "name": "Gym round"},
            ]}),
            (base + "/api/user.status", {"status": "OK", "result": [item]}),
        ], public_only=True)
        submission, = list(adapter.list_submissions())
        self.assertEqual(submission.contest_name, "Gym round")
        self.assertEqual(submission.url, base + "/gym/100001/submission/55")
        self.assertEqual(submission.problem_url, base + "/gym/100001/problem/A")

    def test_language_extensions_for_judge_labels(self):
        for label, ext in [
            ("C++23", "cpp"), ("G++ 13.2 x64", "cpp"), ("cpp", "cpp"), ("C17", "c"),
            ("PYPY3", "py"), ("Python 3 (PyPy)", "py"), ("GHC", "hs"), ("Java 1.8", "java"),
            ("rust", "rs"), ("Free Pascal", "pas"), ("kotlin", "kt"), ("unknown_42", "txt"),
            ("d", "d"), ("LDC2", "d"), ("nim", "nim"), ("lisp", "lisp"), ("crystal", "cr"),
        ]:
            with self.subTest(label=label):
                self.assertEqual(language(label)[1], ext)

    def test_hackerrank_environment_language_extensions(self):
        for ext, labels in {
            "adb": ("Ada",), "sh": ("BASH",), "c": ("C",), "clj": ("Clojure",),
            "cs": ("C#",), "cpp": ("C++", "C++14", "C++20", "C++23"),
            "cob": ("COBOL",), "coffee": ("Coffeescript",), "lisp": ("Common Lisp (SBCL)", "commonlisp"),
            "d": ("D",), "sql": ("DB2", "Microsoft SQL", "MySQL", "ORACLE", "PostgreSQL"),
            "ex": ("Elixir",), "erl": ("Erlang",), "fs": ("F#", "fsharp"), "f90": ("Fortran",),
            "m": ("GNU Octave", "Objective-C", "objectivec"), "go": ("Go",),
            "groovy": ("Groovy",), "hack": ("Hack",), "hs": ("Haskell",),
            "java": ("Java", "Java 8", "Java 15", "Java 17", "Java 21"),
            "js": ("Javascript", "nodejs"), "jl": ("Julia",), "kt": ("Kotlin",),
            "lol": ("LOLCODE",), "lua": ("Lua",), "nim": ("Nim",), "ml": ("OCaml",),
            "pas": ("PASCAL",), "pl": ("Perl",), "php": ("PHP",),
            "py": ("PyPy", "PyPy 3", "Python", "Python 3"),
            "r": ("R",), "rkt": ("RACKET",), "rb": ("Ruby",), "rs": ("RUST",),
            "scala": ("Scala",), "st": ("Smalltalk",), "swift": ("Swift",), "tcl": ("Tcl",),
            "txt": ("Text", "Plain Text"), "ts": ("TypeScript",), "vb": ("VB.NET", "visualbasic"),
            "v": ("Verilog",), "ws": ("Whitespace",), "bf": ("Brainf88k", "Brainfuck"),
        }.items():
            for label in labels:
                with self.subTest(label=label):
                    self.assertEqual(language(label)[1], ext)
        self.assertEqual(language("Plain Text"), ("text", "txt"))

    def test_hackerrank_statement_recovers_kaprekar_math_and_preserves_sections(self):
        base = "https://www.hackerrank.com"
        problem = f"{base}/challenges/kaprekar-numbers"
        html = """
<div class="challenge-body-html"><div class="challenge_problem_statement">
  <div class="msB challenge_problem_statement_body"><div class="hackdown-content">
    <style id="MathJax_SVG_styles">.MathJax_SVG_Display {text-align: center;}</style>
    <p>The first line contains <span class="MathJax_SVG" id="MathJax-Element-1-Frame">
      <svg role="img"><g><path d="M0 1"></path></g></svg></span>.</p>
    <ul><li>Use an inclusive range.</li></ul>
  </div></div>
</div><div class="challenge_sample_input">
  <div class="msB challenge_sample_input_title"><strong>Sample Input</strong></div>
  <div class="msB challenge_sample_input_body"><pre><code>1
100</code></pre></div>
</div></div>"""
        adapter = self.adapter("hackerrank", [(f"{base}/rest/contests/master/challenges/kaprekar-numbers",
                                               {"model": {"body_html": html, "problem_statement": "Contains $p_1$."}})])
        statement = adapter.statement(SimpleNamespace(contest_id="master", problem_id="kaprekar-numbers",
                                                      problem_url=problem))
        self.assertIn("contains $p_1$.", statement.body)
        self.assertIn("## Sample Input", statement.body)
        self.assertIn("```\n1\n100\n```", statement.body)
        self.assertIn("* Use an inclusive range.", statement.body)
        self.assertNotRegex(statement.body, r"MathJax|<div|<style|<svg")

    def test_statement_markdown_keeps_semantic_content_and_math_sources(self):
        body = statement_markdown(r"""
<h2>Constraints</h2><p>Let <span class="MathJax" id="m-Frame">rendered</span>
<script type="math/tex" id="m">x_1</script> and
<mjx-container><math><semantics><mi>y</mi><annotation encoding="application/x-tex">\sqrt{y}</annotation>
</semantics></math></mjx-container> and <span class="MathJax"><svg aria-label="z^2"/></span>.</p>
<table><tr><th>Input</th><th>Output</th></tr><tr><td>one</td><td>two</td></tr></table>
<img alt="Diagram" src="/images/diagram.png"><script>bad()</script>
<span class="MathJax_SVG"><svg role="img"/></span>""", "https://example.com/problem")
        for snippet in ("## Constraints", "$x_1$", r"$\sqrt{y}$", "$z^2$", "| one | two |",
                        "![Diagram](https://example.com/images/diagram.png)",
                        "[formula on the original problem](https://example.com/problem)"):
            self.assertIn(snippet, body)
        self.assertNotRegex(body, r"rendered|<svg|bad\(\)")

    def test_codeforces_gym_statement_keeps_math_and_ignores_cloudflare(self):
        url = "https://codeforces.com/gym/100001/problem/A"
        adapter = self.adapter("codeforces", [(url, response) for response in (
            '<div class="problem-statement"><div class="time-limit">1 second</div>'
            '<p>Given $$$a_{i}$$$, print its value.</p><pre>plain $$$ text</pre></div>',
            HTTPError(url, 403, blocked_by="Cloudflare"),
        )], public_only=True)
        item = SimpleNamespace(problem_url=url)
        self.assertIn("Given $a_{i}$", adapter.statement(item).body)
        self.assertIsNone(adapter.statement(item))
        self.assertTrue(adapter.statements_paused)

    def test_additional_leetcode_codeforces_and_atcoder_language_labels(self):
        for label, expected in [
            ("Pandas", ("python", "py")), ("MS SQL Server", ("sql", "sql")),
            ("Oracle SQL", ("sql", "sql")), ("D (dmd)", ("d", "d")),
            ("GNU C11", ("c", "c")), ("GNU Guile", ("scheme", "scm")),
        ]:
            with self.subTest(label=label):
                self.assertEqual(language(label), expected)

    def test_codeforces_statement_falls_back_to_correct_contest_problem(self):
        base = "https://codeforces.com"
        url = f"{base}/contest/2193/problem/G"
        adapter = self.adapter("codeforces", [
            (url, HTTPError("codeforces.com", 403, "Cloudflare challenge")),
            (f"{base}/problemset/problem/2193/G",
             '<div class="problem-statement"><div class="header"><div class="title">Title only</div></div></div>'),
            (f"{base}/contest/2193/problems",
             '<div class="problemindexholder" problemindex="F"><div class="problem-statement">'
             '<p>Other problem</p></div></div><div class="problemindexholder" problemindex="G">'
             '<div class="problem-statement"><div class="time-limit">2 seconds</div>'
             '<p>Given $$$x$$$, use it.</p></div></div>'),
        ], public_only=True)
        statement = adapter.statement(SimpleNamespace(problem_url=url))
        self.assertIn("Given $x$", statement.body)
        self.assertNotIn("Other problem", statement.body)
        self.assertEqual(statement.metadata, {"Time limit": "2 seconds"})
        self.assertFalse(adapter.statements_paused)

    def test_codeforces_renders_the_complete_saved_1154a_statement(self):
        url = "https://codeforces.com/contest/1154/problem/A"
        source = Path(__file__).with_name("fixtures").joinpath("codeforces-1154A.html").read_text(encoding="utf-8")
        adapter = self.adapter("codeforces", [(url, source)], public_only=True)
        statement = adapter.statement(SimpleNamespace(problem_url=url))
        self.assertEqual(statement.metadata, {"Time limit": "1 second", "Memory limit": "256 megabytes"})
        for part in ("Polycarp has guessed three positive integers $a$, $b$ and $c$.",
                     "## Input\n", "## Output\n", "## Examples\n", "### Input\n\n```\n3 6 5 4\n```",
                     "### Output\n\n```\n1 100 100\n```"):
            self.assertIn(part, statement.body)
        self.assertNotRegex(statement.body, r"Restoring Three Numbers|time limit per test|\$\$\$")

    def test_codeforces_keeps_exact_example_lines_from_wrappers_and_breaks(self):
        url = "https://codeforces.com/contest/1873/problem/C"
        fixture = Path(__file__).with_name("fixtures") / "codeforces-multiline-example.html"
        adapter = self.adapter("codeforces", [(url, fixture.read_text(encoding="utf-8"))], public_only=True)
        body = adapter.statement(SimpleNamespace(problem_url=url)).body
        self.assertIn("### Input\n\n```\n2\nX.\n\n .X\n```", body)
        self.assertIn("### Output\n\n```\n1\n2\n\n3\n```", body)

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
                {"id": "011", "title": "Two Sum", "titleSlug": "two-sum", "lang": "cpp",
                 "timestamp": "1700000001", "statusDisplay": "Wrong Answer"},
            ]}}}),
            (graphql, {"data": {"submissionList": {"hasNext": False, "submissions": []}}}),
            (graphql, {"data": {"submissionDetails": {"code": "return 2;", "question": {"questionId": "1"},
                                                      "runtimePercentile": 22.8, "memoryPercentile": 98.08}}}),
            (graphql, {"data": {"question": {"content": "<p>Description with <code>10<sup>5</sup></code>.</p>", "difficulty": "Easy",
                                            "topicTags": [{"name": "Array"}]}}}),
        ])

    def test_leetcode_auth_list_source_and_statement(self):
        adapter = self.leetcode()
        item, = list(adapter.list_submissions())
        self.assertEqual((item.problem_id, item.runtime, item.memory), ("two-sum", 2.0, 5.4))
        item = adapter.details(item)
        self.assertEqual((item.problem_index, item.code), ("0001", "return 2;"))
        self.assertEqual((item.runtime_percentile, item.memory_percentile), (22.8, 98.08))
        statement = adapter.statement(item)
        self.assertEqual(statement.body, "Description with `10^(5)`.")
        self.assertEqual(statement.metadata, {"Difficulty": "Easy", "Tags": "Array"})
        self.assertFalse(adapter.http.responses)

    def test_leetcode_returns_selected_non_accepted_verdicts(self):
        adapter = self.leetcode()
        adapter.config.verdicts = ("wrong_answer",)
        item, = adapter.list_submissions()
        self.assertEqual((item.submission_id, item.verdict), ("011", "wrong_answer"))

    def test_leetcode_rejects_another_account_before_listing(self):
        with self.assertRaisesRegex(SyncError, "configured handle"):
            list(self.leetcode("bob").list_submissions())

    def test_leetcode_loads_and_caches_problem_index_without_submission_source(self):
        def metadata(url, kwargs):
            self.assertEqual(url, "https://leetcode.com/graphql/")
            self.assertNotIn("submissionDetails", kwargs["json"]["query"])
            self.assertEqual(kwargs["json"]["variables"], {"slug": "two-sum"})

        adapter = self.leetcode()
        item, = list(adapter.list_submissions())
        adapter.http.responses = [(metadata, {"data": {"question": {"questionId": "1"}}})]
        self.assertEqual(adapter.problem_index(item), "0001")
        self.assertEqual(adapter.problem_index(item), "0001")
        self.assertFalse(adapter.http.responses)

    def test_leetcode_batches_unique_legacy_problem_ids_and_falls_back_only_when_needed(self):
        adapter = self.leetcode()
        item, = list(adapter.list_submissions())
        adapter.index_batch_size = 2
        other, last = (replace(item, problem_id=slug) for slug in ("add-two-numbers", "longest-substring"))
        graphql = "https://leetcode.com/graphql/"

        def batch(url, kwargs):
            self.assertEqual(url, graphql)
            self.assertEqual(kwargs["json"]["variables"], {"slug0": "two-sum", "slug1": "add-two-numbers"})
            self.assertIn("q1: question(titleSlug: $slug1) { questionId }", kwargs["json"]["query"])
            self.assertNotIn("submissionDetails", kwargs["json"]["query"])

        adapter.http.responses = [
            (batch, {"data": {"q0": {"questionId": "1"}, "q1": {"questionId": "2"}}}),
            (graphql, {"errors": [{"message": "fixture rejection"}]}),
            (graphql, {"data": {"question": {"questionId": "3"}}}),
        ]
        adapter.prefetch_problem_indices([item, item, other, last])
        self.assertEqual([adapter.problem_index(record) for record in (item, other, last)], ["0001", "0002", "0003"])
        self.assertFalse(adapter.http.responses)

    def test_codeforces_uses_signed_sources_and_defers_active_contests(self):
        base = "https://codeforces.com/api"

        def args(url, kwargs, *, source=False):
            self.assertEqual(url, f"{base}/user.status")
            params = kwargs["params"].copy()
            sig = params.pop("apiSig")
            query = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
            checksum = hashlib.sha512(f"{sig[:6]}/user.status?{query}#sample-secret".encode()).hexdigest()
            self.assertEqual(sig[6:], checksum)
            if source:
                self.assertEqual(params["includeSources"], "true")
                self.assertEqual((params["from"], params["count"]), (1, 1))
            else:
                self.assertNotIn("includeSources", params)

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
            (lambda url, kwargs: args(url, kwargs, source=True), {"status": "OK", "result": [submission]}),
            (lambda url, kwargs: args(url, kwargs, source=True), {"status": "OK", "result": [submission | {"id": 8}]}),
        ])
        with patch.dict(os.environ, {"CF_API_KEY": "sample-key", "CF_API_SECRET": "sample-secret"}):
            item, = list(adapter.list_submissions())
            self.assertEqual((item.problem_id, item.contest_name, item.code), ("10-A", "Round 10", None))
            self.assertEqual(adapter.source(item), "print(1)")
            self.assertIsNone(adapter.source(item))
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
        self.assertEqual(first.submitted_at.isoformat(), "2023-11-14T22:21:40+00:00")
        self.assertEqual(first.problem_name, "N-choice question")
        self.assertEqual(adapter.source(first), "if i < 2:\n    print(i)")
        self.assertIsNone(adapter.source(second))

    def test_atcoder_uses_the_index_for_the_submission_contest(self):
        problem = {"id": "arc058_a", "contest_id": "arc058", "problem_index": "C", "name": "Iroha's Obsession"}
        item = {"id": 501, "epoch_second": 1700000500, "user_id": "alice", "result": "AC",
                "contest_id": "arc058", "problem_id": "arc058_a", "language": "C++23"}
        adapter = self.adapter("atcoder", [
            (INDEX + "/resources/problems.json",
             [problem, problem | {"contest_id": "practice", "problem_index": "A"}]),
            (INDEX + "/atcoder-api/v3/user/submissions",
             [item, item | {"id": 502, "contest_id": "other"}]),
        ])
        original, reused = list(adapter.list_submissions())
        self.assertEqual((original.problem_index, reused.problem_index), ("C", ""))

    def test_atcoder_renders_english_statement_math_and_multiline_samples(self):
        base = "https://atcoder.jp/contests"
        bilingual = f"{base}/arc232/tasks/arc232_a"
        plain = f"{base}/cf17-final/tasks/cf17_final_i"
        adapter = self.adapter("atcoder", [
            (bilingual, (Path(__file__).parent / "fixtures" / "atcoder-bilingual-statement.html").read_text()),
            (plain, '<div id="task-statement"><h3>Problem Statement</h3><p>Older statement.</p></div>'),
        ])
        statement = adapter.statement(SimpleNamespace(problem_url=bilingual))
        self.assertEqual(statement.metadata, {"Limits": "Time Limit: 2 sec / Memory Limit: 1024 MiB"})
        self.assertIn("### Problem Statement\n\nYou are given $L_i$ and $R_i$.", statement.body)
        self.assertIn("### Sample Input 1\n\n```\n2\n1 4\n3 7\n```", statement.body)
        self.assertIn("### Sample Output 1\n\n```\nYes\nNo\n```", statement.body)
        self.assertNotIn("問題文", statement.body)
        self.assertIn("Older statement.", adapter.statement(SimpleNamespace(problem_url=plain)).body)

    def test_atcoder_uses_live_title_and_reuses_task_page_when_index_is_stale(self):
        base = "https://atcoder.jp/contests/abc487"
        item = {"id": 501, "epoch_second": 1700000500, "user_id": "alice", "result": "AC",
                "contest_id": "abc487", "problem_id": "abc487_a", "language": "C++23"}
        source = '<pre id="submission-code">int main() {}</pre>'
        adapter = self.adapter("atcoder", [
            (INDEX + "/resources/problems.json", []),
            (INDEX + "/atcoder-api/v3/user/submissions", [item, item | {"id": 502}]),
            (f"{base}/submissions/501", source),
            (f"{base}/tasks/abc487_a", '<meta property="og:title" content="A - Inch">'
             '<div id="task-statement"><p>Convert centimeters to inches.</p></div>'),
            (f"{base}/submissions/502", source),
            (f"{base}/submissions/503", source),
        ])
        first, second = list(adapter.list_submissions())
        self.assertEqual(first.problem_name, "abc487_a")
        first, second = adapter.details(first), adapter.details(second)
        self.assertEqual((first.problem_name, second.problem_name), ("Inch", "Inch"))
        self.assertEqual(first.code, "int main() {}")
        self.assertIn("Convert centimeters", adapter.statement(first).body)
        self.assertEqual(adapter.details(replace(
            second, url=f"{base}/submissions/503", problem_name="Indexed title",
        )).problem_name, "Indexed title")
        self.assertFalse(adapter.http.responses)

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

    def test_dmoj_browser_source_does_not_use_the_api_token(self):
        origin = "https://dmoj.ca"
        item = {"id": 120, "user": "alice", "result": "AC", "problem": "aplusb",
                "date": "2025-01-02T13:00:00+07:00", "language": "PY3", "contest": None}

        def check(url, path, kwargs, headers):
            self.assertEqual(url, origin + path)
            self.assertEqual(kwargs["headers"], headers)

        token = {"Authorization": "Bearer fixture-token"}
        for browser in ({"browser_profile": "fixture-profile"}, {"browser_cdp_url": "http://127.0.0.1:9222"}):
            with self.subTest(browser=browser), patch.dict(os.environ, {"DMOJ_TOKEN": "fixture-token"}, clear=True):
                adapter = self.adapter("dmoj", [
                    (lambda url, kw: check(url, "/api/v2/submissions", kw, token), {"data": {
                        "page_index": 1, "has_more": False, "objects": [item],
                    }}),
                    (lambda url, kw: check(url, "/src/120/raw", kw, {}),
                     SimpleNamespace(headers={"Content-Type": "text/plain"}, text="print(3)")),
                    (lambda url, kw: check(url, "/api/v2/problem/aplusb", kw, token),
                     {"data": {"object": {"code": "aplusb", "name": "A Plus B"}}}),
                ], write_statement=False, **browser)
                submission, = list(adapter.list_submissions())
                result = adapter.details(submission)
                self.assertEqual((result.code, result.problem_name), ("print(3)", "A Plus B"))
                self.assertFalse(adapter.http.responses)

    def test_dmoj_archives_best_accepted_source_with_title_statement_and_metrics(self):
        origin = "https://dmoj.ca"
        item = {"id": 119, "user": "alice", "result": "AC", "problem": "aplusb",
                "date": "2025-01-02T13:00:00+07:00", "language": "CLPP17", "contest": None,
                "time": 0.0125, "memory": 2048}

        def check(url, expected, kwargs):
            self.assertEqual(url, origin + expected)
            self.assertEqual(kwargs["headers"], {"Authorization": "Bearer fixture-token"})

        with patch.dict(os.environ, {"DMOJ_TOKEN": " fixture-token "}, clear=True):
            adapter = self.adapter("dmoj", [
                (origin + "/api/v2/submissions", {"data": {
                    "page_index": 1, "has_more": False, "objects": [
                        item, item | {"id": 120, "time": 0.030}, item | {"id": 121, "result": "WA", "time": 0},
                    ],
                }}),
                (lambda url, kw: check(url, "/src/119/raw", kw),
                 SimpleNamespace(headers={"Content-Type": "text/plain"}, text="// accepted")),
                (lambda url, kw: check(url, "/api/v2/problem/aplusb", kw), {"data": {"object": {
                    "code": "aplusb", "name": "A Plus B", "time_limit": 1, "memory_limit": 65536,
                    "types": ["Simple Math"],
                }}}),
                (lambda url, kw: check(url, "/problem/aplusb", kw), r"""
                    <div id="content-left"><div class="content-description screen">
                      <p>Read \(a_1\) and <img class="inline-math" src="/formula.svg" alt="b_2">.</p>
                      <p>\[a_1 + b_2\]</p>
                      <img src="/static/diagram.png" alt="Diagram">
                      <h2>Sample Input</h2><pre>2
3</pre><span class="license">License</span><hr><a class="button clarify">Report an issue</a>
                    </div></div><p>Unrelated</p>
                """),
            ])
        (_, best), = select(adapter.list_submissions(), adapter.config, {}, set())
        result = adapter.details(best)
        self.assertEqual(result.code, "// accepted")
        self.assertEqual(result.language, "CLPP17")
        self.assertEqual(result.submitted_at, datetime(2025, 1, 2, 6, tzinfo=UTC))
        self.assertEqual(submission_summary(result), "[DMOJ] aplusb. A Plus B - Runtime 12 ms, Memory 2 MB")
        self.assertEqual(submission_summary(replace(result, runtime=0.0329609, memory=3804)),
                         "[DMOJ] aplusb. A Plus B - Runtime 33 ms, Memory 3.71 MB")
        self.assertEqual(submission_summary(replace(result, judge="vnoj", runtime=0.000565, memory=22732.8)),
                         "[VNOJ] aplusb. A Plus B - Runtime 0.56 ms, Memory 22.2 MB")
        self.assertEqual(submission_summary(replace(result, runtime=None, memory=None)), "[DMOJ] aplusb. A Plus B")
        fields = file_fields(result, adapter.config) | {"problem_folder": "aplusb-a-plus-b"}
        self.assertEqual(solution_path(fields, adapter.config), "platforms/dmoj/aplusb-a-plus-b/solution.cpp")
        readme = render_statement(result, result.statement)
        for line in ("# A Plus B", "- **Memory limit:** 64 MB", "Read $a_1$ and $b_2$.",
                     "$$\na_1 + b_2\n$$", "![Diagram](https://dmoj.ca/static/diagram.png)",
                     "## Sample Input", "```\n2\n3\n```"):
            self.assertIn(line, readme)
        for line in ("Report an issue", "License", "Unrelated", "---"):
            self.assertNotIn(line, readme)
        self.assertEqual(adapter.statement(result).body, result.statement)
        self.assertFalse(adapter.http.responses)

    def test_dmoj_reports_missing_auth_and_access_errors(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(SyncError, "DMOJ_TOKEN.*DMOJ_COOKIE"):
                ADAPTERS["dmoj"](JudgeConfig("dmoj", handle="alice"))
        submission = SimpleNamespace(submission_id="119")

        def check_cookie(url, kwargs):
            self.assertEqual(url, "https://dmoj.ca/src/119/raw")
            self.assertEqual(kwargs["headers"], {"Cookie": "sessionid=sample"})

        adapter = self.adapter("dmoj", [
            (check_cookie, HTTPError("dmoj.ca", 302)),
            (check_cookie, HTTPError("dmoj.ca", 403, "Cloudflare challenge")),
        ])
        with self.assertRaisesRegex(SyncError, "HTTP 302.*refresh"):
            adapter.source(submission)
        with self.assertRaisesRegex(SyncError, "Cloudflare challenge.*retry"):
            adapter.source(submission)

    def test_dmoj_language_ids_resolve_to_source_file_extensions(self):
        for key, extension in {
            "ALGL68": "a68", "BF": "bf", "CLANG": "c", "CLPP17": "cpp", "MONOFS": "fs",
            "PAS": "pas", "PY3": "py", "TEXT": "txt", "V8JS": "js", "ZIG": "zig",
        }.items():
            with self.subTest(key=key):
                self.assertEqual(language(key)[1], extension)

    def test_dmoj_does_not_archive_source_alone_when_statement_is_missing(self):
        origin = "https://dmoj.ca"
        adapter = self.adapter("dmoj", [
            (origin + "/src/119/raw", SimpleNamespace(headers={"Content-Type": "text/plain"}, text="pass")),
            (origin + "/api/v2/problem/aplusb", {"data": {"object": {"code": "aplusb", "name": "A Plus B"}}}),
            (origin + "/problem/aplusb", "<html><body>Something other than a statement</body></html>"),
        ])
        submission = SimpleNamespace(submission_id="119", problem_id="aplusb", problem_url=origin + "/problem/aplusb")
        with self.assertRaisesRegex(SyncError, "statement unavailable for aplusb"):
            adapter.details(submission)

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

    def test_vnoj_history_api_404_falls_back_to_paginated_user_history(self):
        def check_history(url, kwargs):
            self.assertEqual(url, "https://oj.vnoi.info/api/v2/submissions")
            self.assertEqual(kwargs["params"], {"user": "alice", "page": 1, "result": "AC"})

        def row(sid, user, result):
            return f"""<div class="submission-row" id="{sid}">
                <div class="state"><span class="status">{result}</span><span class="language">PY3</span></div>
                <div class="name"><a href="/problem/aplusb">A Plus B</a></div>
                <div class="sub-info"><a href="/user/{user}">{user}</a>
                <span class="time"><span data-iso="2025-01-02T06:00:00+00:00">Jan 2</span></span></div>
                <div class="sub-usage"><div class="time" title="0.125s">0.13s</div></div></div>"""

        origin = "https://oj.vnoi.info/submissions/user/alice/"
        adapter = self.adapter("vnoj", [
            (check_history, HTTPError("oj.vnoi.info", 404)),
            (origin, '<div id="submissions-table">' + row(120, "Alice", "AC") + row(119, "bob", "AC")
             + row(118, "Alice", "WA") + '</div><div class="bottom-pagination-bar"><a href="2">»</a></div>'),
            (origin + "2", '<div id="submissions-table">' + row(117, "Alice", "AC") + '</div>'),
        ])
        first, second = adapter.list_submissions()
        self.assertEqual((first.submission_id, second.submission_id), ("120", "117"))
        self.assertEqual(first.problem_name, "A Plus B")
        self.assertEqual(first.submitted_at.isoformat(), "2025-01-02T06:00:00+00:00")
        self.assertEqual(first.runtime, 0.125)
        self.assertEqual(first.problem_id, "aplusb")
        self.assertEqual(first.problem_url, "https://oj.vnoi.info/problem/aplusb")

    def test_vnoj_history_rejects_problem_links_with_encoded_path_components(self):
        origin = "https://oj.vnoi.info"
        adapter = self.adapter("vnoj", [
            (origin + "/api/v2/submissions", HTTPError("oj.vnoi.info", 404)),
            (origin + "/submissions/user/alice/", """<div id="submissions-table">
                <div class="submission-row" id="120">
                <div class="state"><span class="status">AC</span><span class="language">PY3</span></div>
                <div class="name"><a href="/problem/%2F.git">A Plus B</a></div>
                <div class="sub-info"><a href="/user/alice">Alice</a>
                <span class="time"><span data-iso="2025-01-02T06:00:00+00:00">Jan 2</span></span></div>
                </div></div>"""),
        ])
        with self.assertRaisesRegex(SyncError, "invalid problem code"):
            adapter.list_submissions()

    def test_vnoj_history_404_mentions_username_when_user_page_is_missing(self):
        origin = "https://oj.vnoi.info"
        adapter = self.adapter("vnoj", [
            (origin + "/api/v2/submissions", HTTPError("oj.vnoi.info", 404)),
            (origin + "/submissions/user/alice/", HTTPError("oj.vnoi.info", 404)),
        ])
        with self.assertRaisesRegex(SyncError, "user page returned HTTP 404; check the VNOJ username"):
            adapter.list_submissions()

    def test_atcoder_pauses_source_requests_after_cloudfront_block(self):
        adapter = self.adapter("atcoder", [
            ("https://atcoder.jp/submission", HTTPError("atcoder.jp", 403, "CloudFront block")),
        ])
        with redirect_stdout(io.StringIO()) as output:
            self.assertIsNone(adapter.source(SimpleNamespace(url="https://atcoder.jp/submission")))
            self.assertIsNone(adapter.source(SimpleNamespace(url="https://atcoder.jp/another")))
        self.assertIn("CloudFront block", output.getvalue())
        self.assertIn("retry next time", output.getvalue())

    def test_atcoder_sends_a_browser_user_agent_for_submission_source(self):
        url = "https://atcoder.jp/contests/abc300/submissions/501"

        def check_source_request(request_url, kwargs):
            self.assertEqual(request_url, url)
            self.assertRegex(kwargs["headers"]["User-Agent"], r"^Mozilla/5\.0 .*Chrome/.*Safari/")

        adapter = self.adapter("atcoder", [(check_source_request, '<pre id="submission-code">print(1)</pre>')])
        self.assertEqual(adapter.source(SimpleNamespace(url=url)), "print(1)")

    def test_transport_recognizes_cloudflare_challenge_even_on_http_200(self):
        http = HTTP()
        with patch.object(http.session, "request", return_value=SimpleNamespace(
                status_code=200, headers={"CF-Mitigated": "challenge"})):
            with self.assertRaises(HTTPError) as raised:
                http.json("https://oj.vnoi.info/api/v2/submissions")
            self.assertEqual(raised.exception.blocked_by, "Cloudflare challenge")

    def test_transport_retries_429_and_honors_retry_after(self):
        http = HTTP(interval=0)
        limited = SimpleNamespace(status_code=429, headers={"Retry-After": "7"})
        ok = SimpleNamespace(status_code=200, headers={}, json=lambda: {"ok": True})
        with patch.object(http.session, "request", side_effect=[limited, limited, ok]) as request, \
                patch("cp_sync.http.time.sleep") as sleep:
            self.assertEqual(http.json("https://fixture.test/"), {"ok": True})
        self.assertEqual(request.call_count, 3)
        self.assertEqual(sum(call.args == (7,) for call in sleep.call_args_list), 2)

    def test_transport_retries_5xx_with_http_date_then_jitter_and_honors_long_429(self):
        http = HTTP(interval=0)
        unavailable = SimpleNamespace(status_code=503, headers={"Retry-After": "Tue, 14 Nov 2023 22:13:30 GMT"})
        server_error = SimpleNamespace(status_code=500, headers={})
        limited = SimpleNamespace(status_code=429, headers={"Retry-After": "180"})
        with patch.object(http.session, "request", side_effect=[unavailable, server_error, limited]) as request, \
                patch("cp_sync.http.time.time", return_value=1700000000), \
                patch("cp_sync.http.time.sleep") as sleep, patch("cp_sync.http.uniform", return_value=0.25):
            with self.assertRaises(HTTPError) as raised:
                http.json("https://fixture.test/")
        self.assertEqual((raised.exception.status, raised.exception.retry_after), (429, 180))
        self.assertEqual(request.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list if call.args[0] > 0], [10, 2.25])

    def test_transport_does_not_retry_before_explicit_delay_exceeding_its_bound(self):
        http = HTTP(interval=0)
        limited = SimpleNamespace(status_code=429, headers={"Retry-After": "180"})
        with patch.object(http.session, "request", return_value=limited) as request, \
                patch("cp_sync.http.time.sleep") as sleep:
            with self.assertRaises(HTTPError) as raised:
                http.json("https://fixture.test/")
        self.assertEqual(raised.exception.retry_after, 180)
        request.assert_called_once()
        sleep.assert_called_once_with(0)

    def test_authenticated_adapters_reject_inaccessible_history(self):
        for name, url in [
            ("leetcode", "https://leetcode.com/graphql/"),
            ("codeforces", "https://codeforces.com/api/contest.list"),
            ("hackerrank", "https://www.hackerrank.com/rest/contests/master/hackers/alice/profile"),
            ("dmoj", "https://dmoj.ca/api/v2/submissions"),
            ("cses", "https://cses.fi/problemset/list/"),
        ]:
            with self.subTest(judge=name), patch.dict(
                os.environ, {"CF_API_KEY": "sample", "CF_API_SECRET": "sample"}
            ):
                adapter = self.adapter(name, [(url, HTTPError("fixture.test", 401))])
                with self.assertRaisesRegex(HTTPError, "HTTP 401"):
                    list(adapter.list_submissions())

    def test_leetcode_pagination_advances_by_received_record_count(self):
        base = "https://leetcode.com/graphql/"
        item = {"id": 101, "titleSlug": "example", "title": "Example", "lang": "python3",
                "timestamp": "1700000000", "statusDisplay": "Accepted"}

        def page(url, kwargs):
            self.assertEqual(url, base)
            self.assertEqual(kwargs["json"]["variables"], {"offset": 1, "limit": 20})

        adapter = self.adapter("leetcode", [
            (base, {"data": {"userStatus": {"username": "alice", "isSignedIn": True}}}),
            (base, {"data": {"submissionList": {"hasNext": True, "submissions": [item]}}}),
            (page, {"data": {"submissionList": {"hasNext": False, "submissions": [item | {"id": 100}]}}}),
        ])
        self.assertEqual([row.submission_id for row in adapter.list_submissions()], ["101", "100"])
        self.assertFalse(adapter.http.responses)

    def test_hackerrank_uses_owned_bulk_records_detail_fallback_and_optional_contests(self):
        base = "https://www.hackerrank.com/rest/contests"
        item = {"id": 22, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings",
                "created_at_epoch": 0}

        def owned(url, kwargs):
            self.assertEqual(url, base + "/master/submissions")
            self.assertEqual(kwargs["headers"]["Cookie"], "_hrank_session=sample")
            self.assertEqual(kwargs["params"], {"offset": 0, "limit": 100})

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

    def test_hackerrank_rechecks_moving_history_without_duplicates_or_wrong_owner(self):
        base = "https://www.hackerrank.com/rest/contests"
        original = {"id": 22, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings",
                    "created_at_epoch": 1700000000, "language": "cpp"}
        newer = original | {"id": 23}
        older = original | {"id": 21}
        foreign = newer | {"hacker_id": 8}

        def page(offset):
            def request(url, kwargs):
                self.assertEqual(url, base + "/master/submissions")
                self.assertEqual(kwargs["params"], {"offset": offset, "limit": 100})
            return request

        adapter = self.adapter("hackerrank", [
            (base + "/master/hackers/alice/profile", {"model": {"id": 7, "username": "alice"}}),
            (page(0), {"models": [foreign, original], "total": 3}),
            (page(2), {"models": [original, older], "total": 4}),
            (page(0), {"models": [newer, foreign], "total": 4}),
            (page(2), {"models": [original, older], "total": 4}),
        ])
        self.assertEqual([item.submission_id for item in adapter.list_submissions()], ["22", "21", "23"])
        self.assertFalse(adapter.http.responses)

    def test_hackerrank_skips_archived_ids_before_missing_metadata_fallback(self):
        base = "https://www.hackerrank.com/rest/contests"
        adapter = self.adapter("hackerrank", [
            (base + "/master/hackers/alice/profile", {"model": {"id": 7, "username": "alice"}}),
            (base + "/master/submissions", {"models": [
                {"id": 22, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings"},
            ], "total": 1}),
        ])
        adapter.skip_submission_ids = {"22"}
        self.assertEqual(list(adapter.list_submissions()), [])
        self.assertFalse(adapter.http.responses)

    def test_hackerrank_skips_bad_detail_and_keeps_other_submissions(self):
        base = "https://www.hackerrank.com/rest/contests/master"
        item = {"id": 22, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings"}
        complete = {"created_at_epoch": 1700000000, "language": "cpp"}
        adapter = self.adapter("hackerrank", [
            (base + "/hackers/alice/profile", {"model": {"id": 7, "username": "alice"}}),
            (base + "/submissions", {"models": [item, item | complete | {"id": 23},
                                               item | complete | {"id": 24}], "total": 3}),
            (base + "/challenges/strings/submissions/22", {"model": None}),
            (base + "/challenges/strings/submissions/23", {"model": {"status": "Wrong Answer", "code": "reject"}}),
            (base + "/challenges/strings/submissions/24", {"model": {"hacker_id": 7, "code": "keep"}}),
        ])
        with redirect_stdout(io.StringIO()) as log:
            submissions = [adapter.details(item) for item in adapter.list_submissions()]
        self.assertEqual([(item.submission_id, item.code) for item in submissions], [("23", None), ("24", "keep")])
        self.assertIn("22 (missing model); will retry next run", log.getvalue())
        self.assertIn("23 (verdict mismatch); will retry next run", log.getvalue())
        self.assertFalse(adapter.http.responses)

    def test_hackerrank_continues_after_two_limits_and_preserves_source_when_budget_runs_out(self):
        base = "https://www.hackerrank.com/rest/contests/master"
        item = {"id": 22, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings",
                "created_at_epoch": 1700000000, "language": "cpp"}
        limited = HTTPError("www.hackerrank.com", 429, retry_after=7)

        def detail(sid, interval):
            def request(url, kwargs):
                self.assertEqual(url, base + f"/challenges/strings/submissions/{sid}")
                self.assertEqual(kwargs["min_interval"], interval)
                self.assertEqual(kwargs["deadline"], 200)
            return request

        adapter = self.adapter("hackerrank", [
            (base + "/hackers/alice/profile", {"model": {"id": 7, "username": "alice"}}),
            (base + "/submissions", {"models": [
                {**item, "id": sid} for sid in (22, 23, 24, 25, 26, 28, 29)
            ] + [{**item, "id": 27, "language": None}], "total": 8}),
            (detail(27, 4.0), {"model": {"language": "cpp", "code": "cached"}}),
            (detail(22, 4.0), limited),
            (detail(23, 6.0), {"model": {"code": "recovered"}}),
            (detail(24, 6.0), limited),
            (detail(25, 9.0), limited),
            (detail(26, 13.5), {"model": {"code": " ", "source_code": "after two limits"}}),
            (detail(28, 13.5), HTTPError("www.hackerrank.com", 429, retry_after=101)),
        ], detail_budget_seconds=100)
        now = 100

        def advance(seconds):
            nonlocal now
            now += seconds

        with (redirect_stdout(io.StringIO()) as log,
              patch("cp_sync.judges.hackerrank.monotonic", side_effect=lambda: now),
              patch("cp_sync.judges.hackerrank.uniform", return_value=0),
              patch("cp_sync.judges.hackerrank.sleep", side_effect=advance) as sleep):
            records = list(adapter.list_submissions())
            submissions = [adapter.details(record) for record in records]
        self.assertEqual([(item.submission_id, item.code) for item in submissions], [
            ("22", None), ("23", "recovered"), ("24", None), ("25", None), ("26", "after two limits"),
            ("28", None), ("29", None), ("27", "cached"),
        ])
        self.assertEqual([call.args for call in sleep.call_args_list], [(15,), (15,), (30,)])
        self.assertIn("submission 22 detail unavailable (HTTP 429); will retry next run", log.getvalue())
        self.assertIn("pausing remaining detail requests", log.getvalue())
        self.assertFalse(adapter.detail_outcomes)
        self.assertFalse(adapter.http.responses)

    def test_http_honors_a_long_retry_after_only_within_a_detail_deadline(self):
        limited = SimpleNamespace(status_code=429, headers={"Retry-After": "180"})
        ok = SimpleNamespace(status_code=200, headers={})
        for budget in (120, 240):
            now = 100

            def advance(seconds):
                nonlocal now
                now += seconds

            http = HTTP(interval=0)
            with (patch("cp_sync.http.time.monotonic", side_effect=lambda: now),
                  patch("cp_sync.http.time.sleep", side_effect=advance),
                  patch.object(http.session, "request", side_effect=[limited, ok]) as request):
                if budget == 120:
                    with self.assertRaises(RequestBudgetExceeded):
                        http.request("GET", "https://example.test/", deadline=now + budget)
                    self.assertEqual(request.call_count, 1)
                    self.assertEqual(now, 100)
                else:
                    self.assertIs(http.request("GET", "https://example.test/", deadline=now + budget), ok)
                    self.assertEqual(request.call_count, 2)
                    self.assertEqual(now, 280)

    def test_hackerrank_reports_scope_and_unavailable_source_reasons_without_exposing_details(self):
        base = "https://www.hackerrank.com/rest/contests/master/challenges/strings/submissions/"
        adapter = self.adapter("hackerrank", [
            (base + "1", {"model": {"contest_slug": "unconfigured-contest", "code": "do not archive"}}),
            (base + "2", {"model": {"company": {"name": "confidential"}, "code": "do not archive"}}),
            (base + "3", {"model": {"is_custom": True, "code": "do not archive"}}),
            (base + "4", HTTPError("www.hackerrank.com", 403)),
            (base + "5", {"model": {"id": 5}}),
        ])
        with redirect_stdout(io.StringIO()) as log:
            for sid in ("1", "2", "3", "4"):
                self.assertIsNone(adapter.detail("master", "strings", sid, "accepted"))
            self.assertIsNone(adapter.code(adapter.detail("master", "strings", "5", "accepted")))
        self.assertFalse(adapter.http.responses)
        for reason in ("contest mismatch", "company assessment", "custom assessment", "HTTP 403", "did not include source"):
            self.assertIn(reason, log.getvalue())
        for detail in ("unconfigured-contest", "confidential", "do not archive"):
            self.assertNotIn(detail, log.getvalue())
        self.assertEqual({key: row["reason"] for key, row in adapter.detail_outcomes.items()}, {
            adapter.outcome_key("master", "3"): "custom assessment",
            adapter.outcome_key("master", "5"): "missing source",
        })

    def test_hackerrank_bounds_both_scans_of_growing_history(self):
        base = "/rest/contests/master/submissions"
        url = "https://www.hackerrank.com" + base
        adapter = self.adapter("hackerrank", [
            (url, {"models": [{"id": 1}], "total": 2}),
            (url, {"models": [{"id": 2}], "total": 3}),
            (url, {"models": [{"id": 4}], "total": 2}),
            (url, {"models": [{"id": 1}], "total": 3}),
        ])
        self.assertEqual([item["id"] for item in adapter.pages(base)], [1, 2, 4])
        self.assertFalse(adapter.http.responses)

    def test_hackerrank_falls_back_when_large_history_pages_are_rejected(self):
        path = "https://www.hackerrank.com/rest/contests/master/submissions"

        def small_page(url, kwargs):
            self.assertEqual(url, path)
            self.assertEqual(kwargs["params"], {"offset": 0, "limit": 10})

        adapter = self.adapter("hackerrank", [
            (path, HTTPError("www.hackerrank.com", 400)),
            (small_page, {"models": [{"id": 1}], "total": 1}),
        ])
        self.assertEqual(list(adapter.pages("/rest/contests/master/submissions")), [{"id": 1}])
        self.assertFalse(adapter.http.responses)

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

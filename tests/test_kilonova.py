import os
import unittest
from base64 import b64encode
from datetime import UTC, datetime
from unittest.mock import patch

from test_adapters import FixtureHTTP

from cp_sync.config import JudgeConfig
from cp_sync.engine import file_fields
from cp_sync.judges.kilonova import Kilonova
from cp_sync.model import SyncError
from cp_sync.presentation import render_statement, submission_summary

BASE = "https://kilonova.ro"
HEADERS = {"Authorization": "fixture-token"}
ACCOUNT = {"id": 27, "name": "Alice"}
RUN = {
    "id": 345, "user_id": 27, "problem_id": 91, "language": "cpp23",
    "status": "finished", "submission_type": "classic", "compile_error": False,
    "score": 100, "max_time": 0.038, "max_memory": 512,
    "created_at": "2025-07-01T03:04:05.123456Z",
}


class KilonovaTest(unittest.TestCase):
    def adapter(self, *responses, **options):
        with patch.dict(os.environ, {"KILONOVA_SESSION": "fixture-token"}):
            return Kilonova(JudgeConfig("kilonova", handle="alice", **options), FixtureHTTP(*responses))

    def api(self, path, data, **options):
        def check(url, kwargs):
            self.assertEqual(url, BASE + path)
            self.assertEqual(kwargs, {"headers": HEADERS} | options)

        return check, {"status": "success", "data": data}

    def history(self, offset, count, *rows):
        return self.api(
            "/api/submissions/get",
            {"submissions": rows, "count": count,
             "problems": {"91": {"name": "Sum", "time_limit": 0.5, "memory_limit": 32768}}},
            params={"user_id": 27, "status": "finished", "limit": 50, "offset": offset},
        )

    def test_paginates_owner_history_and_preserves_source_statement_and_layout(self):
        code = "\t// original\nint main() {}\n"
        detail = RUN | {"code": b64encode(code.encode()).decode()}
        adapter = self.adapter(
            self.api("/api/user/self", ACCOUNT),
            self.history(0, 4, RUN, RUN | {"id": 344, "user_id": 45}),
            self.history(2, 4, RUN | {"id": 343, "score": 90}, RUN | {"id": 342, "status": "working"}),
            self.api("/api/submissions/getByID", detail | {"user_id": 45}, params={"id": "345"}),
            self.api("/api/submissions/getByID", detail | {"code": ""}, params={"id": "345"}),
            self.api("/api/submissions/getByID", detail, params={"id": "345"}),
            (lambda url, kwargs: (
                self.assertEqual(url, BASE + "/problems/91"),
                self.assertEqual(kwargs, {"headers": {"Cookie": "kn-sessionid=fixture-token"}}),
            ), '<div class="statement-content">Site controls<article><p>Add two numbers.</p>'
                '<img alt="Diagram" src="/assets/figure.png"></article></div>'),
        )
        item, = adapter.list_submissions()
        self.assertEqual(item.submitted_at, datetime(2025, 7, 1, 3, 4, 5, 123456, tzinfo=UTC))
        self.assertEqual(item.url, BASE + "/submissions/345")
        self.assertEqual(file_fields(item, adapter.config)["file"], "solution.cpp")
        self.assertEqual(submission_summary(item), "[Kilonova] 91. Sum - Runtime 0.038 s, Memory 512 KB")
        self.assertIsNone(adapter.source(item))
        self.assertIsNone(adapter.source(item))
        self.assertEqual(adapter.source(item), code)
        statement = render_statement(item, adapter.statement(item))
        self.assertIn("Add two numbers.", statement)
        self.assertIn("![Diagram](https://kilonova.ro/assets/figure.png)", statement)
        self.assertIn("**Time limit:** 0.5 s", statement)
        self.assertNotIn("Site controls", statement)
        self.assertFalse(adapter.http.responses)

    def test_session_owner_and_pagination_errors_do_not_return_partial_history(self):
        adapter = self.adapter(self.api("/api/user/self", ACCOUNT | {"name": "Bob"}))
        with self.assertRaisesRegex(SyncError, "signed-in account does not match"):
            adapter.list_submissions()
        adapter = self.adapter(
            self.api("/api/user/self", ACCOUNT), self.history(0, 3, RUN), self.history(1, 3),
        )
        with self.assertRaisesRegex(SyncError, "ended before its reported count"):
            adapter.list_submissions()

    def test_output_only_submissions_use_text_layout(self):
        output = RUN | {"language": "outputOnly"}
        adapter = self.adapter(
            self.api("/api/user/self", ACCOUNT),
            self.history(0, 1, output),
            self.api("/api/submissions/getByID", output | {"code": "NDIK"}, params={"id": "345"}),
        )
        item, = adapter.list_submissions()
        self.assertEqual(file_fields(item, adapter.config)["file"], "solution.txt")
        self.assertEqual(adapter.source(item), "42\n")

    def test_finished_verdicts_and_since(self):
        adapter = self.adapter(
            self.api("/api/user/self", ACCOUNT),
            self.history(0, 5, RUN | {"id": 350, "compile_error": True},
                         RUN | {"id": 349, "submission_type": "acm-icpc", "icpc_verdict": "test_verdict.accepted"},
                         RUN | {"id": 348, "submission_type": "acm-icpc",
                                "icpc_verdict": "test_verdict.timeout (test_verdict.test_x #2)", "score": 10},
                         RUN | {"id": 347, "score": 20},
                         RUN | {"id": 346, "created_at": "2025-01-01T00:00:00Z"}),
            since=datetime(2025, 6, 1, tzinfo=UTC), verdicts=("all",),
        )
        self.assertEqual([item.verdict for item in adapter.list_submissions()],
                         ["compilation_error", "accepted", "time_limit_exceeded", "partial"])

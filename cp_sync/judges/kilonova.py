from base64 import b64decode
from binascii import Error

from ..model import Submission, SyncError, normalize_verdict, number, timestamp
from .base import PublicArchiveAdapter, unique_pages


class Kilonova(PublicArchiveAdapter):
    base_url = "https://kilonova.ro"
    access_label = "signed-in"
    page_size = 50

    def __init__(self, config, http=None):
        super().__init__(config, http)
        session = config.secret("session", "KILONOVA_SESSION").strip()
        if not session or not session.isascii() or any(not char.isalnum() and char not in "-_=" for char in session):
            raise SyncError("kilonova: expected only the kn-sessionid cookie value")
        self.headers = {"Authorization": session}
        self.web_headers = {"Cookie": f"kn-sessionid={session}"}
        self.user_id = None

    def api_data(self, path, **kwargs):
        result = self.json(path, **kwargs)
        if (not isinstance(result, dict) or result.get("status") != "success"
                or not isinstance(result.get("data"), dict)):
            raise SyncError("kilonova: unexpected API response")
        return result["data"]

    @staticmethod
    def verdict(item):
        if item.get("status") != "finished":
            return ""
        if item.get("compile_error"):
            return "compilation_error"
        score = number(item.get("score"))
        if item.get("submission_type") == "acm-icpc":
            label = item.get("icpc_verdict") or ""
            label = label.partition(" (")[0].removeprefix("test_verdict.")
            return normalize_verdict("time limit exceeded" if label == "timeout" else label)
        if score is None:
            return ""
        return "accepted" if score == 100 else "partial" if 0 < score < 100 else "failed"

    @staticmethod
    def source_language(item):
        label = item.get("language", "")
        return "Text" if label == "outputOnly" else label

    def history(self):
        account = self.api_data("/api/user/self")
        if str(account.get("name", "")).casefold() != self.handle.casefold() or not account.get("id"):
            raise SyncError("kilonova: signed-in account does not match the configured handle")
        self.user_id = account["id"]
        offset = 0
        check = unique_pages()
        while True:
            data = self.api_data("/api/submissions/get", params={
                "user_id": self.user_id, "status": "finished", "limit": self.page_size, "offset": offset,
            })
            batch = data["submissions"]
            if not batch:
                if offset < data["count"]:
                    raise SyncError("kilonova: submission history ended before its reported count")
                return
            check(batch)
            for item in batch:
                verdict = self.verdict(item)
                if item["user_id"] != self.user_id or not self.config.allows_verdict(verdict):
                    continue
                if not item.get("created_at"):
                    self.warn_once("timestamp", "a submission lacks its original timestamp; skipping it")
                    continue
                date = timestamp(item["created_at"])
                if self.config.since and date < self.config.since:
                    continue
                sid, problem = str(item["id"]), str(item["problem_id"])
                info = data["problems"].get(problem)
                if not info or not info.get("name"):
                    continue
                metadata = {}
                if (limit := number(info.get("time_limit"))) is not None:
                    metadata["Time limit"] = f"{limit:g} s"
                if (limit := number(info.get("memory_limit"))) is not None:
                    metadata["Memory limit"] = f"{limit:g} KB"
                yield Submission(
                    self.config.name, sid, problem, info["name"], date,
                    self.source_language(item),
                    f"{self.base}/submissions/{sid}", f"{self.base}/problems/{problem}",
                    runtime=number(item.get("max_time")), memory=number(item.get("max_memory")),
                    verdict=verdict, score=number(item.get("score")), problem_metadata=metadata,
                )
            offset += len(batch)
            if offset >= data["count"] and not data.get("truncated_count"):
                return

    def public_source(self, submission):
        detail = self.api_data("/api/submissions/getByID", params={"id": submission.submission_id})
        if (self.user_id is None or detail.get("user_id") != self.user_id
                or str(detail.get("id")) != submission.submission_id
                or str(detail.get("problem_id")) != submission.problem_id
                or self.source_language(detail) != submission.language
                or self.verdict(detail) != submission.verdict):
            return None
        code = detail.get("code")
        if isinstance(code, str) and code:
            try:
                return b64decode(code, validate=True).decode("utf-8")
            except (Error, UnicodeError):
                self.warn_once("encoding", "a submission source could not be decoded as UTF-8")
        return None

    def statement(self, submission):
        return self.read_statement(submission.problem_url, ".statement-content article", headers=self.web_headers)

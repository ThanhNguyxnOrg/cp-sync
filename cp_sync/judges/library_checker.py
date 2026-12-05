from ..http import HTTPError
from ..model import (
    ProblemStatement,
    Submission,
    SyncError,
    normalize_verdict,
    timestamp,
    urlpart,
)
from .base import PublicArchiveAdapter, unique_pages


class LibraryChecker(PublicArchiveAdapter):
    base_url = "https://v3.api.judge.yosupo.jp"
    site = "https://judge.yosupo.jp"
    storage = "https://storage.googleapis.com/v2-prod-library-checker-data-public/v4/files"
    page_size = 100

    def history(self):
        skip = 0
        check = unique_pages()
        while True:
            params = {
                "user": self.handle, "order": "-id",
                "limit": self.page_size, "skip": skip,
            }
            if self.config.accepted_only:
                params["status"] = "AC"
            data = self.json("/submissions", params=params)
            batch = data["submissions"]
            if not batch:
                if skip < data["count"]:
                    raise SyncError("library-checker: public history ended before its reported count")
                return
            check(batch)
            for item in batch:
                verdict = normalize_verdict(item["status"])
                if not self.config.allows_verdict(verdict) or item.get("user_name") != self.handle:
                    continue
                if not item.get("submission_time"):
                    self.warn_once("timestamp", "a submission lacks an original timestamp; skipping it")
                    continue
                date = timestamp(item["submission_time"])
                if self.config.since and date < self.config.since:
                    continue
                sid = str(item["id"])
                problem = item["problem_name"]
                yield Submission(
                    self.config.name, sid, problem, item["problem_title"], date, item["lang"],
                    f"{self.site}/submission/{urlpart(sid)}", f"{self.site}/problem/{urlpart(problem)}",
                    runtime=item.get("time"), memory=item.get("memory"), verdict=verdict,
                )
            skip += len(batch)
            if skip >= data["count"]:
                return

    def public_source(self, submission):
        detail = self.json(f"/submissions/{urlpart(submission.submission_id)}")
        overview = detail["overview"]
        if (str(overview["id"]) != submission.submission_id
                or overview.get("user_name") != self.handle
                or overview["problem_name"] != submission.problem_id
                or normalize_verdict(overview["status"]) != submission.verdict):
            return None
        return detail.get("source")

    def statement(self, submission):
        if self.statements_paused:
            return None
        problem = urlpart(submission.problem_id)
        try:
            info = self.json(f"/problems/{problem}")
            version = info.get("overall_version") if isinstance(info, dict) else None
            if not version:
                return None
            body = self.http.text(f"{self.storage}/{problem}/{urlpart(version)}/{problem}/task.md")
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.statements_paused = True
                self.warn_once("statements", f"{error.blocked_by or error}; deferring remaining statement requests")
            elif error.status not in (301, 302, 303, 307, 308, 401, 403, 404):
                raise
            return None
        return ProblemStatement(body, {"Time limit": f"{info['time_limit']} s"} if "time_limit" in info else {})

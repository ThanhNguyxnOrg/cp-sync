from ..model import Submission, SyncError, timestamp, urlpart
from .base import PublicArchiveAdapter, unique_pages


class LibraryChecker(PublicArchiveAdapter):
    base_url = "https://v3.api.judge.yosupo.jp"
    site = "https://judge.yosupo.jp"
    page_size = 100

    def history(self):
        skip = 0
        check = unique_pages()
        while True:
            data = self.json("/submissions", params={
                "user": self.handle, "status": "AC", "order": "-id",
                "limit": self.page_size, "skip": skip,
            })
            batch = data["submissions"]
            if not batch:
                if skip < data["count"]:
                    raise SyncError("library-checker: public history ended before its reported count")
                return
            check(batch)
            for item in batch:
                if item["status"] != "AC" or item.get("user_name") != self.handle:
                    continue
                if not item.get("submission_time"):
                    self.warn_once("timestamp", "an Accepted record lacks an original timestamp; skipping it")
                    continue
                date = timestamp(item["submission_time"])
                if self.config.since and date < self.config.since:
                    continue
                sid = str(item["id"])
                problem = item["problem_name"]
                yield Submission(
                    self.config.name, sid, problem, item["problem_title"], date, item["lang"],
                    f"{self.site}/submission/{urlpart(sid)}", f"{self.site}/problem/{urlpart(problem)}",
                    runtime=item.get("time"), memory=item.get("memory"),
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
                or overview["status"] != "AC"):
            return None
        return detail.get("source")

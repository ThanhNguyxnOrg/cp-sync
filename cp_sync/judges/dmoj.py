from ..http import HTTPError
from ..model import Submission, SyncError, normalize_verdict, timestamp, urlpart
from .base import Adapter, unique_pages


class DMOJ(Adapter):
    base_url = "https://dmoj.ca"
    custom_origin = True
    source_host_blocked = False

    def __init__(self, config, http=None):
        if config.name == "vnoj":
            self.base_url = "https://oj.vnoi.info"
        super().__init__(config, http)
        cookie = config.secret("cookie", f"{config.name.upper()}_COOKIE")
        self.headers = {"Cookie": cookie}

    def list_submissions(self):
        if self.config.name != "vnoj":
            return self._list_submissions()
        try:
            return list(self._list_submissions())
        except HTTPError as error:
            if not error.blocked_by and error.status not in (403, 429):
                raise
            self.warn_once("history", f"submission history blocked ({error.blocked_by or error}); "
                           "skipping this judge without writing partial history; will retry next run")
            return []

    def _list_submissions(self):
        page = 1
        check = unique_pages()
        while True:
            params = {"user": self.handle, "page": page}
            if self.config.accepted_only:
                params["result"] = "AC"
            data = self.json(
                "/api/v2/submissions", params=params
            )["data"]
            if data["page_index"] != page:
                raise SyncError(f"{self.config.name}: upstream returned the wrong page")
            batch = data["objects"]
            if batch or data["has_more"]:
                check(batch)
            for item in batch:
                verdict = normalize_verdict(item["result"])
                if not self.config.allows_verdict(verdict) or item["user"].casefold() != self.handle.casefold():
                    continue
                problem = item["problem"]
                sid = str(item["id"])
                date = timestamp(item["date"])
                if self.config.since and date < self.config.since:
                    continue
                contest = (item.get("contest") or {}).get("key", "")
                yield Submission(
                    self.config.name, sid, problem, problem, date, item["language"],
                    f"{self.base}/submission/{urlpart(sid)}", f"{self.base}/problem/{urlpart(problem)}",
                    contest_id=contest, runtime=item.get("time"), memory=item.get("memory"), verdict=verdict,
                )
            if not data["has_more"]:
                return
            page += 1

    def source(self, submission):
        if self.source_host_blocked:
            return None
        try:
            response = self.http.request(
                "GET", f"{self.base}/src/{urlpart(submission.submission_id)}/raw", headers=self.headers
            )
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.source_host_blocked = True
                self.warn_once("source", f"{error.blocked_by or 'HTTP 429'} on source pages; "
                               "source downloads are paused for this run and will retry next time")
                return None
            if error.status in (302, 401, 403, 404):
                self.warn_once("source-access", f"submission source returned HTTP {error.status}; "
                               "inaccessible submissions are skipped and retried next run")
                return None
            raise
        return response.text if response.headers.get("Content-Type", "").startswith("text/plain") else None

    def statement(self, submission):
        return self.read_statement(submission.problem_url, ".problem-content", headers=self.headers)

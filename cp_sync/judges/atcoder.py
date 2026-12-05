from dataclasses import replace

from ..http import HTTPError
from ..model import Submission, SyncError, normalize_verdict, timestamp, urlpart
from .base import Adapter

INDEX = "https://kenkoooo.com/atcoder"
SOURCE_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
STATEMENT = "#task-statement .lang-en, #task-statement:not(:has(.lang-ja, .lang-en))"
STATEMENT_METADATA = {"Limits": '#main-container p:-soup-contains("Time Limit:")'}


class AtCoder(Adapter):
    base_url = "https://atcoder.jp"
    source_host_blocked = False

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.task_pages = {}

    def list_submissions(self):
        cursor = int(self.config.since.timestamp()) if self.config.since else 0
        problems = self.http.json(INDEX + "/resources/problems.json")
        names = {item["id"]: item["name"] for item in problems if item.get("name")}
        indices = {(item.get("contest_id"), item["id"]): item["problem_index"]
                   for item in problems if item.get("problem_index")}
        seen = set()
        while True:
            batch = self.http.json(
                INDEX + "/atcoder-api/v3/user/submissions",
                params={"user": self.handle, "from_second": cursor},
            )
            for item in batch:
                sid = str(item["id"])
                if sid in seen or item["user_id"].casefold() != self.handle.casefold():
                    continue
                seen.add(sid)
                date = timestamp(item["epoch_second"])
                verdict = normalize_verdict(item["result"])
                if not self.config.allows_verdict(verdict) or (self.config.since and date < self.config.since):
                    continue
                contest = item["contest_id"]
                problem = item["problem_id"]
                base = f"{self.base}/contests/{urlpart(contest)}"
                yield Submission(
                    self.config.name, sid, problem, names.get(problem, problem), date, item["language"],
                    f"{base}/submissions/{urlpart(sid)}", f"{base}/tasks/{urlpart(problem)}",
                    contest_id=contest, problem_index=indices.get((contest, problem), ""),
                    runtime=item.get("execution_time"), verdict=verdict,
                )
            if len(batch) < 500:
                return
            next_cursor = max(item["epoch_second"] for item in batch)
            if next_cursor <= cursor:
                raise SyncError("atcoder: 500 submissions share a timestamp; unable to paginate safely")
            cursor = next_cursor

    def source(self, submission):
        if self.source_host_blocked:
            return None
        try:
            node = self.page(submission.url, headers={"User-Agent": SOURCE_USER_AGENT}).select_one("#submission-code")
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.source_host_blocked = True
                self.warn_once("source", f"{error.blocked_by or 'HTTP 429'} on submission pages; "
                               "source downloads are paused for this run and will retry next time")
                return None
            if error.status in (302, 401, 403, 404):
                self.warn_once("source-access", f"submission source returned HTTP {error.status}; "
                               "inaccessible submissions are skipped and retried next run")
                return None
            raise
        return node.get_text() if node else None

    def details(self, submission):
        code = self.source(submission)
        name = submission.problem_name
        if code and name == submission.problem_id:
            page = self.task_page(submission.problem_url)
            if (page and page.select_one("#task-statement")
                    and (node := page.select_one('meta[property="og:title"][content]'))):
                _, _, title = node["content"].partition(" - ")
                name = title.strip() or name
        return replace(submission, code=code, problem_name=name)

    def task_page(self, url):
        if url not in self.task_pages and not self.statements_paused:
            try:
                self.task_pages[url] = self.page(url, params={"lang": "en"})
            except SyncError as error:
                self.task_pages[url] = None
                if isinstance(error, HTTPError) and (error.blocked_by or error.status == 429):
                    self.statements_paused = True
                self.warn_once("task-title", f"task title unavailable ({error}); using problem ID")
        return self.task_pages.get(url)

    def statement(self, submission):
        url = submission.problem_url
        if url in self.task_pages:
            page = self.task_pages[url]
            return self.statement_from_page(page, url, STATEMENT, metadata=STATEMENT_METADATA) if page else None
        return self.read_statement(url, STATEMENT, metadata=STATEMENT_METADATA)

    @staticmethod
    def statement_from_page(page, url, selector, **kwargs):
        for var in page.select(f":is({selector}) var"):
            if not var.find_parent(("pre", "code")):
                var["data-tex"] = var.get_text()
        return Adapter.statement_from_page(page, url, selector, **kwargs)

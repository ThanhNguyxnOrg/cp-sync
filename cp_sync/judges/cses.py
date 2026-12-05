import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..model import Submission, SyncError, normalize_verdict, number, timestamp
from .base import Adapter

TASK = re.compile(r"^/problemset/task/(\d+)/?$")
RESULT = re.compile(r"^/problemset/result/(\d+)/?$")


class CSES(Adapter):
    base_url = "https://cses.fi"
    interval = 2.1

    def __init__(self, config, http=None):
        super().__init__(config, http)
        cookie = config.secret("cookie", "CSES_COOKIE").strip()
        self.headers = {"Cookie": cookie}
        try:
            self.zone = ZoneInfo(config.timezone)
        except ZoneInfoNotFoundError as error:
            raise SyncError("cses: timezone must be an IANA timezone name") from error

    def account_page(self, path):
        page = self.page(self.base + path, headers=self.headers)
        account = page.select_one("a.account")
        if not account or not (account.get("href") or "").startswith("/user/"):
            raise SyncError("cses: session did not return an account page")
        identities = {account.get_text(strip=True).casefold(), account["href"].strip("/").split("/")[-1]}
        if self.handle.casefold() not in identities:
            raise SyncError("cses: session does not match the configured handle or user ID")
        return page

    def list_submissions(self):
        tasks = self.account_page("/problemset/list/")
        seen_tasks, seen_ids = set(), set()
        for link in tasks.select("ul.task-list a[href]"):
            path = link["href"]
            match = TASK.fullmatch(path)
            if not match or match[1] in seen_tasks:
                continue
            seen_tasks.add(match[1])
            mark = link.select_one(".task-score")
            if self.config.accepted_only and mark and "full" not in mark.get("class", []):
                continue
            problem = self.account_page(path)
            name = link.get_text(strip=True)
            for result in problem.select('a[href^="/problemset/result/"]'):
                result_path = result["href"]
                match_result = RESULT.fullmatch(result_path)
                if not match_result or match_result[1] in seen_ids:
                    continue
                seen_ids.add(match_result[1])
                verdict = result.select_one(".task-score, .verdict")
                if self.config.accepted_only and verdict and any(
                    flag in verdict.get("class", []) for flag in ("zero", "partial")
                ):
                    continue
                item = self.result(result_path, match_result[1], match[1], name, path)
                if item and (not self.config.since or item.submitted_at >= self.config.since):
                    yield item
        if not seen_tasks:
            raise SyncError("cses: no problem links found in the task inventory")

    def result(self, path, sid, problem_id, name, problem_path):
        page = self.account_page(path)
        fields = {}
        for row in page.select("table tr"):
            cells = row.find_all(["td", "th"], recursive=False)
            if len(cells) >= 2:
                fields[cells[0].get_text(strip=True).rstrip(":").casefold()] = cells[1]
        value = fields.get("verdict") or fields.get("result")
        verdict = normalize_verdict(value.get_text(" ", strip=True) if value else "")
        code = page.select_one("pre.linenums")
        date = fields.get("submission time") or fields.get("time")
        lang = fields.get("language") or fields.get("programming language")
        if not self.config.allows_verdict(verdict):
            return None
        if date is None or lang is None:
            raise SyncError(f"cses: submission {sid} lacks time or language")
        machine_date = date.select_one("time[datetime]")
        raw = machine_date["datetime"] if machine_date else date.get_text(strip=True)
        try:
            try:
                when = datetime.fromisoformat(raw)
            except ValueError:
                when = datetime.strptime(raw, "%Y-%m-%d %H:%M:%S")
            when = timestamp(when.replace(tzinfo=when.tzinfo or self.zone))
        except ValueError as error:
            raise SyncError(f"cses: unsupported original timestamp for submission {sid}") from error
        elapsed = fields.get("runtime")
        return Submission(
            self.config.name, sid, problem_id, name, when, lang.get_text(strip=True),
            self.base + path, self.base + problem_path,
            code=code.get_text() if code else None,
            runtime=number(elapsed.get_text(strip=True).removesuffix("s").strip()) if elapsed else None,
            verdict=verdict,
        )

    def statement(self, submission):
        return self.read_statement(submission.problem_url, ".content", metadata={"Limits": ".task-constraints"})

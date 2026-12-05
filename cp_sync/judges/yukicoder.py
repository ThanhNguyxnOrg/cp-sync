import re
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from ..model import Submission, SyncError, normalize_verdict, number, timestamp, urlpart
from .base import PublicArchiveAdapter, unique_pages


class Yukicoder(PublicArchiveAdapter):
    base_url = "https://yukicoder.me"

    def history(self):
        if not re.fullmatch(r"[0-9]+", self.handle):
            raise SyncError("yukicoder: handle must be the numeric user ID from /users/<id>")
        page_number = 1
        check = unique_pages()
        while True:
            params = {"submitter": self.handle, "page": page_number}
            if self.config.accepted_only:
                params["status"] = "AC"
            page = self.page(
                self.base + "/submissions",
                params=params,
            )
            table = page.select_one("table.submissions-table")
            if table is None:
                raise SyncError("yukicoder: submission table not found")
            rows = table.select("tr:has(td.col-id)")
            if rows:
                check([{"id": self.cell(row, ".col-id")} for row in rows])
            for row in rows:
                owner = row.select_one("td.col-user a[href]")
                status = row.select_one("td.col-status .badge") or row.select_one("td.col-status")
                verdict = normalize_verdict(status.get_text(" ", strip=True) if status else "")
                if (not owner or owner.get("href") != f"/users/{self.handle}"
                        or not self.config.allows_verdict(verdict)):
                    continue
                problem_link = row.select_one("td.col-problem a[href]")
                href = problem_link["href"] if problem_link else ""
                if not re.fullmatch(r"/problems/no/[0-9]+", href):
                    continue
                problem = href.rsplit("/", 1)[-1]
                sid = self.cell(row, ".col-id")
                if not re.fullmatch(r"[0-9]+", sid):
                    continue
                local = datetime.fromisoformat(self.cell(row, ".col-date"))
                date = timestamp(local.replace(tzinfo=local.tzinfo or ZoneInfo("Asia/Tokyo")))
                if self.config.since and date < self.config.since:
                    return
                yield Submission(
                    self.config.name, sid, problem, problem_link.get_text(" ", strip=True), date,
                    self.cell(row, ".col-lang"), f"{self.base}/submissions/{urlpart(sid)}",
                    self.base + href, score=self.cell_number(row, ".col-score"),
                    runtime=self.cell_number(row, ".col-runtime"), verdict=verdict,
                )
            if not any(
                parts.path == "/submissions"
                and parse_qs(parts.query).get("page") == [str(page_number + 1)]
                for link in page.select("a[href*='page=']")
                if not (parts := urlsplit(link["href"])).netloc and not parts.scheme
            ):
                return
            page_number += 1

    @staticmethod
    def cell(row, selector):
        node = row.select_one(f"td{selector}")
        return node.get_text(" ", strip=True) if node else ""

    @classmethod
    def cell_number(cls, row, selector):
        text = cls.cell(row, selector).split()
        return number(text[0].replace(",", "")) if text else None

    def public_source(self, submission):
        response = self.http.request(
            "GET", f"{self.base}/submissions/{urlpart(submission.submission_id)}/source",
        )
        return response.text if response.headers.get("Content-Type", "").startswith("text/plain") else None

    def statement(self, submission):
        return self.read_statement(submission.problem_url, "#content:has(h4.shadow)", metadata={
            "Limits and difficulty": ".problem-header-main > div:first-child",
        })

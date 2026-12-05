import re
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from ..model import Submission, SyncError, number, timestamp, urlpart
from .base import PublicArchiveAdapter, unique_pages


class Yukicoder(PublicArchiveAdapter):
    base_url = "https://yukicoder.me"

    def history(self):
        if not re.fullmatch(r"[0-9]+", self.handle):
            raise SyncError("yukicoder: handle must be the numeric user ID from /users/<id>")
        page_number = 1
        check = unique_pages()
        while True:
            page = self.page(
                self.base + "/submissions",
                params={"submitter": self.handle, "status": "AC", "page": page_number},
            )
            table = page.select_one("table.submissions-table")
            if table is None:
                raise SyncError("yukicoder: submission table not found")
            rows = table.select("tr:has(td.col-id)")
            if rows:
                check([{"id": self.cell(row, ".col-id")} for row in rows])
            for row in rows:
                owner = row.select_one("td.col-user a[href]")
                if (not owner or owner.get("href") != f"/users/{self.handle}"
                        or self.cell(row, ".col-status").split()[:1] != ["AC"]):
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
                    runtime=self.cell_number(row, ".col-runtime"),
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

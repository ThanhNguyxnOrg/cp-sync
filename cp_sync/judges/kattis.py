import re
from urllib.parse import urlsplit

from ..model import Submission, normalize_verdict, number, urlpart
from .experimental import ExperimentalWebAdapter, Unavailable


class Kattis(ExperimentalWebAdapter):
    base_url = "https://open.kattis.com"

    def history(self):
        token = self.config.secret("token", "KATTIS_TOKEN", optional=True)
        if not token:
            raise Unavailable("set the Kattis token from .kattisrc")
        login = self.http.request("POST", self.base + "/login", data={
            "user": self.handle, "token": token, "script": "true",
        })
        if not login.text.strip().startswith("Success"):
            raise Unavailable("script login rejected; check the username and token from .kattisrc")
        page_index = 0
        seen = set()
        url = f"{self.base}/users/{urlpart(self.handle)}"
        while True:
            params = {"tab": "submissions", "page": page_index}
            if self.config.accepted_only:
                params["status"] = "AC"
            page = self.page(url, params=params)
            table = page.select_one("#submissions-tab table, table.table2.double-rows")
            if not table:
                raise Unavailable("submission table not found; confirm the account and website layout")
            rows = table.select("tbody tr:has(td)")
            if not rows:
                return
            ids = []
            for row in rows:
                cells = row.find_all("td", recursive=False)
                problem = row.select_one("a[href^='/problems/']")
                detail = row.select_one("a[href^='/submissions/']")
                sid = row.get("data-submission-id", "")
                if detail and (match := re.fullmatch(r"/submissions/([0-9]+)", detail["href"])):
                    sid = match[1]
                if not re.fullmatch(r"[0-9]+", sid):
                    continue
                ids.append(sid)
                if not problem or len(cells) < 7:
                    raise Unavailable("submission columns changed")
                status = cells[4].get_text(" ", strip=True)
                verdict = ("accepted" if row.select_one(".accepted") or re.match(r"^accepted\b", status, re.I)
                           else normalize_verdict(status))
                if not self.config.allows_verdict(verdict):
                    continue
                when = self.original_time(cells[1], ("%Y-%m-%d %H:%M", "%b %d, %Y %H:%M:%S"))
                if when:
                    yield Submission(
                        self.config.name, sid, problem["href"].split("/")[2], problem.get_text(" ", strip=True),
                        when, cells[6].get_text(" ", strip=True),
                        f"{self.base}/submissions/{sid}", self.base + problem["href"],
                        runtime=number(cells[5].get_text(strip=True).removesuffix("s").strip()),
                        verdict=verdict,
                    )
            if not ids:
                raise Unavailable("no submission IDs found in a nonempty page")
            signature = tuple(ids)
            if signature in seen:
                raise Unavailable("submission pagination repeated a page")
            seen.add(signature)
            page_index += 1

    def public_source(self, submission):
        page = self.page(submission.url)
        prefix = f"/submissions/{submission.submission_id}/source/"
        urls = {
            target for a in page.select("a[href]")
            if (target := self.local_url(submission.url, a["href"]))
            and urlsplit(target).path.startswith(prefix) and urlsplit(target).path != prefix
        }
        if len(urls) != 1:
            self.warn_once("source-format", "source is unavailable or has multiple files; only single-file submissions "
                           "can be archived")
            return None
        return self.download(urls.pop())

    def statement(self, submission):
        return self.read_statement(submission.problem_url, ".problembody", metadata={
            "Limits": ".problem-summary", "Difficulty": ".difficulty_number",
        })

import re
from urllib.parse import parse_qs, urlsplit

from ..model import Submission, normalize_verdict, number
from .experimental import ExperimentalWebAdapter, Unavailable


class Timus(ExperimentalWebAdapter):
    base_url = "https://acm.timus.ru"

    def history(self):
        if not re.fullmatch(r"[0-9]+", self.handle):
            raise Unavailable("handle must be the numeric Timus author ID")
        self.password = self.config.secret("password", "TIMUS_PASSWORD", optional=True)
        if not self.password:
            raise Unavailable("set the Timus account password")
        url = self.base + "/status.aspx"
        params = {"space": "1", "author": self.handle, "locale": "en"}
        cursors = set()
        while True:
            page = self.page(url, params=params)
            table = page.select_one("table.status")
            if not table:
                raise Unavailable("status table not found")
            for row in table.select("tr:has(td.id)"):
                owner = row.select_one("td.coder a[href]")
                problem = row.select_one("td.problem a[href]")
                result = row.select_one("td[class*='verdict']")
                verdict = normalize_verdict(result.get_text(" ", strip=True) if result else "")
                if not owner or not problem or not self.config.allows_verdict(verdict):
                    continue
                owner_id = parse_qs(urlsplit(owner["href"]).query).get("id", [])
                problem_id = parse_qs(urlsplit(problem["href"]).query).get("num", [""])[0]
                sid = row.select_one("td.id").get_text(strip=True)
                problem_url = self.local_url(url, problem["href"])
                if (owner_id != [self.handle] or not sid.isascii() or not sid.isdigit()
                        or not problem_id or not problem_url):
                    continue
                when = self.original_time(row.select_one("td.date"), ("%H:%M:%S %d %b %Y",))
                if when:
                    lang = row.select_one("td.language")
                    runtime = row.select_one("td.runtime")
                    if not lang:
                        raise Unavailable("Timus status columns changed")
                    yield Submission(
                        self.config.name, sid, problem_id, problem.get_text(" ", strip=True),
                        when, lang.get_text(" ", strip=True),
                        f"{self.base}/getsubmit.aspx?id={sid}", problem_url,
                        runtime=number(runtime.get_text(strip=True)) if runtime else None, verdict=verdict,
                    )
            cursor = None
            for anchor in page.select("a[href*='from=']"):
                if anchor.get_text(" ", strip=True).casefold().startswith("next"):
                    cursor = parse_qs(urlsplit(anchor["href"]).query).get("from", [None])[0]
                    break
            if not cursor:
                return
            if not re.fullmatch(r"[0-9]+", cursor) or cursor in cursors:
                raise Unavailable("invalid or repeated Timus history cursor")
            cursors.add(cursor)
            params["from"] = cursor

    def public_source(self, submission):
        self.http.request("GET", submission.url)
        code = self.download(submission.url, method="POST", data={
            "Action": "getsubmit", "JudgeID": self.handle, "Password": self.password,
        })
        if code is None:
            self.warn_once("source-auth", "Timus did not return raw source; check the JUDGE_ID and password")
        return code

    def statement(self, submission):
        return self.read_statement(submission.problem_url, "#problem_text", metadata={
            "Limits": ".problem_limits", "Tags": ".problem_tags",
        }, params={"locale": "en"})

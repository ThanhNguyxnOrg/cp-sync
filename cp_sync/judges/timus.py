import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from ..model import Submission, normalize_verdict, number
from .experimental import ExperimentalWebAdapter, Unavailable


def memory_kb(cell):
    text = "".join(cell.get_text().split()) if cell else ""
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([KM]B)", text, re.I)
    if match and (size := number(match[1])) is not None:
        return size * (1024 if match[2].upper() == "MB" else 1)
    return None


class Timus(ExperimentalWebAdapter):
    base_url = "https://acm.timus.ru"

    def history(self):
        author = self.config.archive_handle
        if not author:
            raise Unavailable("handle must be the numeric Timus author ID or the full Judge ID")
        self.judge_id = (self.config.secret("judge_id", "TIMUS_JUDGE_ID", optional=True) or self.handle).strip()
        if not re.fullmatch(rf"{author}(?:[A-Za-z]{{2}})?", self.judge_id):
            raise Unavailable("the Timus Judge ID must match the configured author ID")
        self.password = self.config.secret("password", "TIMUS_PASSWORD", optional=True)
        if not self.password:
            raise Unavailable("set the Timus account password")
        url = self.base + "/status.aspx"
        params = {"space": "1", "author": author, "locale": "en"}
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
                id_cell = row.select_one("td.id")
                sid = id_cell.get_text(strip=True)
                problem_url = self.local_url(url, problem["href"])
                if (owner_id != [author] or not sid.isascii() or not sid.isdigit()
                        or not problem_id or not problem_url):
                    continue
                source_url = f"{self.base}/getsubmit.aspx?id={sid}"
                if link := id_cell.select_one("a[href]"):
                    target = self.local_url(url, link["href"])
                    if target and re.fullmatch(rf"/getsubmit\.aspx/{sid}\.[a-z0-9]+",
                                               urlsplit(target).path, re.I):
                        source_url = target
                title_node = problem.select_one(".problemname")
                title = (title_node or problem).get_text(" ", strip=True)
                title = re.sub(rf"^{re.escape(problem_id)}\s*\.\s*|^\.\s*", "", title)
                title = title or problem_id
                when = self.original_time(row.select_one("td.date"), ("%H:%M:%S %d %b %Y",))
                if when:
                    lang = row.select_one("td.language")
                    runtime = row.select_one("td.runtime")
                    if not lang:
                        raise Unavailable("Timus status columns changed")
                    yield Submission(
                        self.config.name, sid, problem_id, title, when, lang.get_text(" ", strip=True),
                        source_url, problem_url, runtime=number(runtime.get_text(strip=True)) if runtime else None,
                        memory=memory_kb(row.select_one("td.memory")), verdict=verdict,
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
        response = self.http.request("POST", submission.url, headers=self.headers, data={
            "Action": "getsubmit", "JudgeID": self.judge_id, "Password": self.password,
        })
        mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if mime in ("text/plain", "application/octet-stream") and "\x00" not in response.text:
            if response.text.strip():
                return response.text
        if mime == "text/html":
            page = BeautifulSoup(response.text, "html.parser")
            form = page.select_one('form[name="GetSubmit" i]:has(input[name="JudgeID"]):has(input[name="Password"])')
            if form:
                message = form.parent.get_text(" ", strip=True)
                if re.search(r"\b(?:invalid|incorrect|wrong)\s+(?:judge[_ ]id|password)\b", message, re.I):
                    self.warn_once("source-credentials", "Timus rejected the Judge ID or password for source access")
                else:
                    self.warn_once("source-login", "Timus returned the authentication form after source login")
                return None
        self.warn_once("source-format", "Timus returned an unexpected response format instead of raw source")
        return None

    def statement(self, submission):
        return self.read_statement(submission.problem_url, "#problem_text", metadata={
            "Limits": ".problem_limits",
        }, params={"locale": "en"})

    @staticmethod
    def statement_from_page(page, url, selector, **kwargs):
        for table in page.select(f"{selector} table.sample"):
            headings = table.select("th")
            samples = [row.select("td > pre") for row in table.select("tr:has(td)")]
            if not headings or not samples or any(len(row) != len(headings) for row in samples):
                continue
            block = page.new_tag("div")
            for row in samples:
                for heading, sample in zip(headings, row, strict=True):
                    label = page.new_tag("h4")
                    label.string = heading.get_text(" ", strip=True).capitalize()
                    code = page.new_tag("cpsyncexample")
                    code.string = sample.get_text().replace("\r\n", "\n").rstrip("\n")
                    block.extend((label, code))
            table.replace_with(block)
        return ExperimentalWebAdapter.statement_from_page(page, url, selector, **kwargs)

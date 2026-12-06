import re
from dataclasses import replace
from urllib.parse import urlsplit

from ..http import HTTPError
from ..model import Submission, normalize_verdict, number, urlpart
from .experimental import ExperimentalWebAdapter, Unavailable


class SPOJ(ExperimentalWebAdapter):
    base_url = "https://www.spoj.com"
    statement_selector = "#problem-body, .problem-body"
    statement_metadata = {"Limits": "#problem-meta", "Tags": ".problem-tags"}

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.problems = {}

    def login(self):
        if self.config.browser_profile or self.config.browser_cdp_url:
            return
        cookie = self.config.secret("cookie", "SPOJ_COOKIE", optional=True)
        if cookie:
            self.headers = {"Cookie": cookie}
            return
        password = self.config.secret("password", "SPOJ_PASSWORD", optional=True)
        if not password:
            raise Unavailable("set the SPOJ source request Cookie header or the SPOJ account password")
        url = self.base + "/login/"
        form = self.page(url).select_one("form#login-form, form:has(input[name='login_user'])")
        if not form:
            raise Unavailable("SPOJ login form not found")
        action = self.local_url(url, form.get("action") or url)
        if not action or urlsplit(action).path.rstrip("/") != "/login":
            raise Unavailable("unexpected SPOJ login target")
        fields = {node["name"]: node.get("value", "") for node in form.select("input[type='hidden'][name]")}
        fields.update(login_user=self.handle, password=password)
        try:
            self.http.request("POST", action, data=fields)
        except HTTPError as error:
            if error.status not in (302, 303) or error.blocked_by:
                raise
            return
        raise Unavailable("SPOJ login did not establish a session; check the username and password")

    def history(self):
        self.login()
        path = f"/status/{urlpart(self.handle)}/"
        url = self.base + path
        seen = set()
        while url:
            if url in seen:
                raise Unavailable("SPOJ pagination repeated a page")
            seen.add(url)
            page = self.page(url, headers=self.headers)
            table = page.select_one("table:has(td.kol1)") or page.select_one("table.problems")
            if not table:
                raise Unavailable("SPOJ status table not found; check the SPOJ username and signed-in status page")
            rows = table.select("tr:has(td.kol1)")
            parsed = 0
            for row in rows:
                sid = row.select_one("td.kol1").get_text(strip=True)
                problem = row.select_one("a[href^='/problems/']")
                if not re.fullmatch(r"[0-9]+", sid) or not problem:
                    continue
                problem_url = self.local_url(url, problem["href"])
                path_match = re.fullmatch(r"/problems/([A-Za-z0-9_]+)/?", urlsplit(problem_url or "").path)
                if not path_match:
                    continue
                parsed += 1
                date = row.select_one("td.kol2")
                result = row.select_one("td.kol4, td.statusres")
                lang = row.select_one("td.kol7, td.slang")
                if not (date and result and lang):
                    raise Unavailable("SPOJ status columns changed")
                for link in result.select("a"):
                    if link.get_text(" ", strip=True).casefold() in {"edit", "ideone it"}:
                        link.decompose()
                verdict = normalize_verdict(result.get_text(" ", strip=True))
                if not self.config.allows_verdict(verdict):
                    continue
                when = self.original_time(date, ("%Y-%m-%d %H:%M:%S",))
                if when:
                    runtime = row.select_one("td.kol5")
                    problem_id = path_match[1]
                    title = self.problem_title(problem_id, problem.get_text(" ", strip=True))
                    yield Submission(
                        self.config.name, sid, problem_id, title,
                        when, lang.get_text(" ", strip=True), f"{self.base}/files/src/{sid}/",
                        problem_url, runtime=number(runtime.get_text(strip=True)) if runtime else None,
                        verdict=verdict,
                    )
            if not parsed:
                data_rows = table.select("tr:has(td):not(:has(th))")
                headings = {heading.get_text(" ", strip=True).casefold() for heading in table.select("th")}
                empty = not data_rows or all(row.select_one("td[colspan]:only-child") for row in data_rows)
                if rows or not empty or not ("problem" in headings and {"result", "status"} & headings):
                    raise Unavailable(f"SPOJ status table found but no submissions parsed ({len(data_rows)} data rows); "
                                      "check the SPOJ username and signed-in status page")
            url = self.next_page(page, url, path)

    def public_source(self, submission):
        try:
            code = self.download(submission.url, html_selector="pre#source, pre.source")
        except HTTPError as error:
            if error.blocked_by or error.status != 404:
                raise
        else:
            if code and code.strip():
                return code
        return self.download(f"{self.base}/files/src/save/{urlpart(submission.submission_id)}")

    @staticmethod
    def problem_title(problem_id, label):
        return re.sub(rf"^{re.escape(problem_id)}\s*[-–—:]\s*", "", label, flags=re.IGNORECASE) or problem_id

    def details(self, submission):
        code = self.source(submission)
        if code and code.strip() and submission.problem_name.casefold() == submission.problem_id.casefold():
            if submission.problem_url not in self.problems:
                page = self.page(submission.problem_url, headers=self.headers)
                heading = page.select_one("#problem-name")
                title = self.problem_title(submission.problem_id, heading.get_text(" ", strip=True) if heading else "")
                statement = self.statement_from_page(
                    page, submission.problem_url, self.statement_selector, metadata=self.statement_metadata,
                )
                self.problems[submission.problem_url] = title, statement
            title, _ = self.problems[submission.problem_url]
            if title.casefold() == submission.problem_id.casefold():
                self.warn_once("title", "problem title not found; will retry affected submissions later")
                return replace(submission, code=None)
            submission = replace(submission, problem_name=title)
        return replace(submission, code=code)

    def statement(self, submission):
        if submission.problem_url in self.problems:
            return self.problems[submission.problem_url][1]
        return self.read_statement(submission.problem_url, self.statement_selector, metadata=self.statement_metadata,
                                   headers=self.headers)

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
            try:
                page = self.page(url, headers=self.headers)
            except HTTPError as error:
                if error.blocked_by and (self.config.browser_profile or self.config.browser_cdp_url):
                    self.warn_once("browser-history", "SPOJ blocked this browser request before parsing the status "
                                   "table; signing in does not guarantee access.")
                raise
            table = next((table for table in page.select("table") if "id" in self.status_headings(table)
                          and "problem" in self.status_headings(table)), None)
            table = table or page.select_one("table:has(td.kol1)") or page.select_one("table.problems")
            if not table:
                self.save_parse_debug(page)
                raise Unavailable("SPOJ status table not found; check the SPOJ username and signed-in status page")
            headings = self.status_headings(table)
            rows = [row for row in table.select("tr:has(td):not(:has(th))")
                    if not row.select_one("td[colspan]:only-child")]
            parsed = 0
            for index, row in enumerate(rows, 1):
                cells = row.find_all("td", recursive=False)
                if len(cells) != len(headings):
                    cells = [cell for cell in cells if not cell.select_one("input[type=checkbox]")]
                columns = dict(zip(headings, cells)) if len(headings) == len(cells) else {}
                id_cell = columns.get("id") or row.select_one("td.kol1") or next(
                    (cell for cell in cells if re.fullmatch(r"[0-9]+", cell.get_text(strip=True))), None
                )
                sid = id_cell.get_text(strip=True) if id_cell else ""
                problem, problem_id = self.status_problem(columns.get("problem") or row)
                date = columns.get("date") or row.select_one("td.kol2")
                result = columns.get("result") or columns.get("status") or row.select_one("td.kol4, td.statusres")
                lang = columns.get("lang") or columns.get("language") or row.select_one("td.kol7, td.slang")
                missing = [key for key, valid in (
                    ("numeric ID", re.fullmatch(r"[0-9]+", sid)), ("problem link", problem), ("date", date),
                    ("result", result), ("language", lang),
                ) if not valid]
                if missing:
                    self.warn_once(("status-row", url, index), f"SPOJ status row {index}: missing {', '.join(missing)}")
                    continue
                for link in result.select("a"):
                    if link.get_text(" ", strip=True).casefold() in {"edit", "ideone it"}:
                        link.decompose()
                verdict = normalize_verdict(result.get_text(" ", strip=True))
                if not self.config.allows_verdict(verdict):
                    parsed += 1
                    continue
                when = self.original_time(date, ("%Y-%m-%d %H:%M:%S",))
                if not when:
                    continue
                parsed += 1
                runtime = columns.get("time") or row.select_one("td.kol5")
                problem_url = f"{self.base}/problems/{problem_id}/"
                title = self.problem_title(problem_id, problem.get_text(" ", strip=True))
                yield Submission(
                    self.config.name, sid, problem_id, title,
                    when, lang.get_text(" ", strip=True), f"{self.base}/files/src/{sid}/",
                    problem_url, runtime=number(runtime.get_text(strip=True)) if runtime else None,
                    verdict=verdict,
                )
            invalid = not parsed and (rows or not ("problem" in headings and
                                                   ("result" in headings or "status" in headings)))
            if parsed < len(rows) or invalid:
                self.save_parse_debug(page)
            if invalid:
                raise Unavailable(f"SPOJ status table found but no submissions parsed ({len(rows)} data rows); "
                                  "check the SPOJ username and signed-in status page")
            url = self.next_page(page, url, path)

    @staticmethod
    def status_headings(table):
        header = table.select_one("tr:has(> th)")
        if header is None:
            return []
        headings = []
        for cell in header.find_all(("th", "td"), recursive=False):
            headings.append(cell.get_text(" ", strip=True).casefold())
            span = cell.get("colspan", "1")
            if span in ("2", "3"):
                headings.extend([""] * (int(span) - 1))
        return headings

    @staticmethod
    def status_problem(cell):
        for link in cell.select("a[href]"):
            try:
                target = urlsplit(link["href"])
                if target.netloc and target.netloc.lower() not in ("spoj.com", "www.spoj.com"):
                    continue
            except ValueError:
                continue
            match = re.fullmatch(r"/?problems/([A-Za-z0-9_]+)/?", target.path)
            if match and target.scheme in ("", "http", "https"):
                return link, match[1]
        return None, None

    def public_source(self, submission):
        sid = urlpart(submission.submission_id)
        for url in (f"{self.base}/files/src/plain/{sid}", submission.url):
            try:
                code = self.download(url, html_selector="pre#source, pre.source")
            except HTTPError as error:
                if error.blocked_by or error.status != 404:
                    raise
            else:
                if code and code.strip():
                    return code
        return self.download(f"{self.base}/files/src/save/{sid}")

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

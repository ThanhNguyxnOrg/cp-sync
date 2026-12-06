import re
from dataclasses import replace
from urllib.parse import unquote, urljoin, urlsplit

from ..http import HTTPError
from ..model import (
    ProblemStatement,
    Submission,
    SyncError,
    normalize_verdict,
    number,
    timestamp,
    urlpart,
)
from ..statement import statement_markdown
from .base import Adapter, unique_pages

TEX = re.compile(r"\\\((.+?)\\\)|\\\[(.+?)\\\]", re.S)


class DMOJFamily(Adapter):
    base_url = "https://dmoj.ca"
    custom_origin = True
    source_host_blocked = False

    def __init__(self, config, http=None):
        if config.name == "vnoj":
            self.base_url = "https://oj.vnoi.info"
        super().__init__(config, http)
        self.headers = self.credential_headers()

    def credential_headers(self):
        if self.config.browser_profile or self.config.browser_cdp_url:
            return {}
        return {"Cookie": self.config.secret("cookie", f"{self.config.name.upper()}_COOKIE")}

    def list_submissions(self):
        if self.config.name != "vnoj":
            return self._list_submissions()
        try:
            try:
                return list(self._list_submissions())
            except HTTPError as error:
                if error.status != 404 or error.blocked_by:
                    raise
                return list(self._vnoj_html_submissions())
        except HTTPError as error:
            if error.status == 404 and not error.blocked_by:
                raise SyncError("VNOJ submission history API and user page returned HTTP 404; "
                                "check the VNOJ username") from None
            if not error.blocked_by and error.status not in (403, 429):
                raise
            self.warn_once("history", f"submission history blocked ({error.blocked_by or error}); "
                           "skipping this judge without writing partial history; will retry next run")
            return []

    def _vnoj_html_submissions(self):
        base_url = f"{self.base}/submissions/user/{urlpart(self.handle)}/"
        url = base_url
        seen = set()
        while url:
            if url in seen:
                raise SyncError("VNOJ submission history repeated a page")
            seen.add(url)
            page = self.page(url, headers=self.headers)
            listing = page.select_one("#submissions-table")
            if listing is None:
                self.save_parse_debug(page)
                raise SyncError("VNOJ submission history list not found; check the VNOJ username and session")
            for row in listing.select(".submission-row"):
                sid = row.get("id", "")
                user = row.select_one(".sub-info a[href^='/user/']")
                verdict = row.select_one(".state .status")
                if not sid.isdecimal() or not user or not verdict:
                    self.save_parse_debug(page)
                    raise SyncError("VNOJ submission history row layout changed")
                if unquote(urlsplit(user["href"]).path.rstrip("/").split("/")[-1]).casefold() != self.handle.casefold():
                    continue
                result = verdict.get_text(strip=True)
                if result in {"QU", "P", "G"}:
                    continue
                verdict = normalize_verdict(result)
                if not self.config.allows_verdict(verdict):
                    continue
                problem = row.select_one(".name a[href^='/problem/']")
                lang = row.select_one(".state .language")
                date = row.select_one(".sub-info .time [data-iso]")
                if not (problem and lang and date):
                    self.save_parse_debug(page)
                    raise SyncError("VNOJ submission history is missing problem, language or timestamp")
                when = timestamp(date["data-iso"])
                if self.config.since and when < self.config.since:
                    continue
                problem_path = unquote(urlsplit(problem["href"]).path)
                match = re.fullmatch(r"/problem/([A-Za-z0-9_-]+)/?", problem_path)
                if not match:
                    self.save_parse_debug(page)
                    raise SyncError("VNOJ submission history returned an invalid problem code")
                problem_id = match[1]
                runtime = row.select_one(".sub-usage .time[title]")
                contest = row.select_one(".sub-info a.submission-contest[href^='/contest/']")
                yield Submission(
                    self.config.name, sid, problem_id, problem.get_text(" ", strip=True), when,
                    lang.get_text(strip=True), f"{self.base}/submission/{sid}",
                    f"{self.base}/problem/{urlpart(problem_id)}",
                    contest_id=unquote(urlsplit(contest["href"]).path.split("/")[2]) if contest else "",
                    runtime=number(runtime["title"].removesuffix("s")) if runtime else None, verdict=verdict,
                )
            next_page = next((link for link in page.select(".bottom-pagination-bar a[href]")
                              if link.get_text(strip=True) == "»"), None)
            url = urljoin(url, next_page["href"]) if next_page else ""
            if url and (not url.startswith(base_url) or not url[len(base_url):].isdecimal()):
                raise SyncError("VNOJ submission history returned an unexpected pagination link")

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
                "GET", f"{self.base}/src/{urlpart(submission.submission_id)}/raw", headers=self.source_headers()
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

    def source_headers(self):
        # A signed-in browser session loads source pages like a user's own tab; the token is for the API.
        if self.config.browser_profile or self.config.browser_cdp_url:
            return {}
        return self.headers

    def statement(self, submission):
        return self.read_statement(
            submission.problem_url,
            "#content-left > .content-description, #problem-content, .problem-content",
            headers=self.headers,
        )

    def statement_from_page(self, page, url, selector, **kwargs):
        node = page.select_one(selector)
        if node is not None:
            for extra in node.select("#raw_problem, #pdfContainer, .license, .clarify"):
                extra.decompose()
            if divider := node.select_one(":scope > hr:last-child"):
                divider.decompose()
        statement = super().statement_from_page(page, url, selector, **kwargs)
        if statement is None:
            self.warn_once(("statement-layout", url), "VNOJ problem statement was missing or empty")
            self.save_parse_debug(page)
        return statement


class DMOJ(DMOJFamily):
    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.problems = {}
        self.statements = {}

    def _list_submissions(self):
        try:
            yield from super()._list_submissions()
        except HTTPError as error:
            if error.status == 400 and not error.blocked_by and "Authorization" in self.headers:
                body = error.response.text.strip() if error.response is not None else ""
                if body == "Invalid authorization header":
                    raise SyncError("DMOJ rejected the API token format (HTTP 400); "
                                    "copy the token from Edit Profile without the Bearer prefix") from None
                raise SyncError("DMOJ rejected the submission history request (HTTP 400); "
                                "check the DMOJ username and API token") from None
            raise

    def credential_headers(self):
        token = self.config.secret("token", "DMOJ_TOKEN", optional=True)
        if token and token.strip():
            value = re.sub(r"^bearer\s+", "", token.strip(), count=1, flags=re.IGNORECASE)
            return {"Authorization": f"Bearer {value}"}
        if self.config.browser_profile or self.config.browser_cdp_url:
            return {}
        cookie = self.config.secret("cookie", "DMOJ_COOKIE", optional=True)
        if cookie and cookie.strip():
            return {"Cookie": cookie.strip()}
        token_env = self.config.credentials.get("token", "DMOJ_TOKEN")
        cookie_env = self.config.credentials.get("cookie", "DMOJ_COOKIE")
        raise SyncError(f"dmoj: set {token_env} (DMOJ API token) or {cookie_env} (signed-in Cookie header)")

    def source(self, submission):
        try:
            response = self.http.request(
                "GET", f"{self.base}/src/{urlpart(submission.submission_id)}/raw", headers=self.source_headers()
            )
        except HTTPError as error:
            if error.blocked_by:
                raise SyncError(f"dmoj: {error.blocked_by} on submission source; retry later") from None
            if error.status in (301, 302, 303, 307, 308, 400, 401, 403):
                raise SyncError(f"dmoj: source access failed (HTTP {error.status}); check the DMOJ "
                                "token or refresh the signed-in cookie and verify access to the submission") from None
            if error.status == 404:
                return None
            raise
        if not response.headers.get("Content-Type", "").startswith("text/plain"):
            raise SyncError("dmoj: expected plain-text source; check the DMOJ token or signed-in cookie")
        return response.text

    def details(self, submission):
        code = self.source(submission)
        if not code or not code.strip():
            return submission
        problem = self.problem(submission.problem_id)
        statement = self.statement(submission) if self.config.write_statement else None
        if self.config.write_statement and not statement:
            raise SyncError(f"dmoj: statement unavailable for {submission.problem_id}; not archiving source alone")
        return replace(submission, code=code, problem_name=problem["name"],
                       statement=statement.body if statement else None,
                       problem_metadata=statement.metadata if statement else {})

    def problem(self, problem_id):
        if problem_id not in self.problems:
            problem = self.json(f"/api/v2/problem/{urlpart(problem_id)}")["data"]["object"]
            if problem["code"] != problem_id or not problem["name"].strip():
                raise SyncError(f"dmoj: invalid problem metadata for {problem_id}")
            self.problems[problem_id] = problem
        return self.problems[problem_id]

    def statement(self, submission):
        problem_id = submission.problem_id
        if problem_id in self.statements:
            return self.statements[problem_id]
        if self.statements_paused:
            return None
        try:
            page = self.page(submission.problem_url, headers=self.headers)
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.statements_paused = True
                raise SyncError(f"dmoj: {error.blocked_by or error} on problem statement; retry later") from None
            if error.status in (401, 403, 404):
                return None
            raise
        node = page.select_one("#content-left > .content-description, .problem-content")
        if node is None:
            return None
        for extra in node.select(".license, a.clarify"):
            extra.decompose()
        if divider := node.select_one(":scope > hr:last-child"):
            divider.decompose()
        for image in node.select("img.inline-math[alt], img.display-math[alt], img.tex-image[alt]"):
            math_classes = {"inline-math", "display-math"}
            target = image.parent if math_classes.intersection(image.parent.get("class", ())) else image
            formula = page.new_tag("cpsyncmath")
            if "display-math" in target.get("class", ()):
                formula["display"] = ""
            formula.string = image["alt"]
            target.replace_with(formula)
        for text in node.find_all(string=TEX):
            if text.find_parent(("pre", "code", "script", "cpsyncmath")):
                continue
            parts = []
            start = 0
            for match in TEX.finditer(text):
                formula = page.new_tag("cpsyncmath")
                if match[2] is not None:
                    formula["display"] = ""
                formula.string = match[1] or match[2]
                parts.extend((text[start:match.start()], formula))
                start = match.end()
            text.replace_with(*parts, text[start:])
        body = statement_markdown(str(node), submission.problem_url)
        if not body:
            return None
        problem = self.problem(problem_id)
        time_limit = number(problem.get("time_limit"))
        memory_limit = number(problem.get("memory_limit"))
        metadata = {
            "Time limit": f"{time_limit:g} s" if time_limit is not None else "",
            "Memory limit": f"{memory_limit / 1024:g} MB" if memory_limit is not None else "",
            "Tags": ", ".join(problem.get("types", ())),
        }
        self.statements[problem_id] = ProblemStatement(body, metadata)
        return self.statements[problem_id]

import json
import re
from contextlib import contextmanager
from urllib.parse import quote, quote_plus, urlsplit

from bs4 import BeautifulSoup

from ..http import HTTPError
from ..model import Submission, normalize_verdict, number, urlpart
from .experimental import ExperimentalWebAdapter, Unavailable

PROBLEM_PATH = re.compile(r"/(?:contests/[^/]+/)?problems/([a-z0-9_-]+)/?")
INLINE_MATH = re.compile(r"\\\((.+?)\\\)", re.S)
DIAGNOSTIC_HEADERS = ("server", "cf-ray", "cf-mitigated", "cf-cache-status", "content-type")


def history_403_diagnostic(login, response, token):
    request = response.request
    cookie_header = request.headers.get("Cookie", "")
    login_cookies = list(login.cookies)
    secrets = {token, urlsplit(request.url).query}
    secrets.update(cookie.value for cookie in (*login_cookies, *response.cookies))
    secrets.update(part.partition("=")[2].strip().strip('"') for part in cookie_header.split(";"))
    redactions = {
        encoded for value in secrets if value
        for encoded in (value, quote(value, safe=""), quote_plus(value, safe=""))
    }
    pattern = re.compile("|".join(map(re.escape, sorted(redactions, key=len, reverse=True))))

    def safe(value):
        value = re.split(r"\?|%3[fF]", pattern.sub("[redacted]", value), maxsplit=1)[0]
        return " ".join(value.split())

    diagnostic = {
        "login_cookie_names": sorted({safe(cookie.name) for cookie in login_cookies}),
        "history_cookie_sent": bool(cookie_header),
    }
    for header in DIAGNOSTIC_HEADERS:
        if header in response.headers:
            diagnostic[header] = safe(response.headers[header])
    title = BeautifulSoup(response.text, "html.parser").title
    if title is not None:
        diagnostic["title"] = safe(title.get_text())[:80]
    return json.dumps(diagnostic)


class Kattis(ExperimentalWebAdapter):
    base_url = "https://open.kattis.com"

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.headers = {"User-Agent": "kattis-cli-submit"}

    def page(self, url, **kwargs):
        return super().page(url, headers=self.headers, **kwargs)

    @contextmanager
    def history_request(self, url, *, login=None, token=None):
        try:
            yield
        except HTTPError as error:
            if not error.blocked_by and error.status not in self.history_access_statuses:
                raise
            detail = f"HTTP {error.status}"
            if error.blocked_by:
                detail += f", {error.blocked_by}"
            message = f"history request to {urlsplit(url).path} failed ({detail})"
            if error.status == 403 and login is not None and error.response is not None:
                message += f"; {history_403_diagnostic(login, error.response, token)}"
            raise Unavailable(message) from None

    def history(self):
        token = (self.config.secret("token", "KATTIS_TOKEN", optional=True) or "").strip()
        if not token:
            raise Unavailable("set the Kattis token from .kattisrc")
        handle = self.handle.strip()
        login_url = self.base + "/login"
        with self.history_request(login_url):
            login = self.http.request(
                "POST", login_url, headers=self.headers,
                data={"user": handle, "script": "true", "token": token},
            )
        if login.status_code != 200:
            raise Unavailable(f"script login at /login returned HTTP {login.status_code}; expected HTTP 200")
        page_index = 0
        seen = set()
        url = f"{self.base}/users/{urlpart(handle)}"
        while True:
            params = {"tab": "submissions", "page": page_index}
            if self.config.accepted_only:
                params["status"] = "AC"
            with self.history_request(url, login=login, token=token):
                page = self.page(url, params=params)
            table = (page.select_one("#submissions-tab table.table2.double-rows")
                     or page.select_one("table.table2.double-rows")
                     or page.select_one("#submissions-tab table"))
            if not table:
                raise Unavailable("submission table not found; confirm the account and website layout")
            rows = [row for row in table.select("tbody > tr:has(td)")
                    if row.has_attr("data-submission-id") or row.get_text(strip=True)]
            if not rows:
                return
            ids = []
            for row in rows:
                cells = row.find_all("td", recursive=False)
                detail = row.select_one("a[href^='/submissions/']")
                sid = row.get("data-submission-id", "")
                if detail and (match := re.fullmatch(r"/submissions/([0-9]+)", detail["href"])):
                    sid = match[1]
                if not re.fullmatch(r"[0-9]+", sid):
                    continue
                ids.append(sid)
                if len(cells) < 7:
                    raise Unavailable("submission columns changed")
                problems = [
                    (path[1], link.get_text(" ", strip=True))
                    for link in cells[3].select("a[href]")
                    if (target := self.local_url(url, link["href"]))
                    and (path := PROBLEM_PATH.fullmatch(urlsplit(target).path))
                ]
                if not problems:
                    raise Unavailable("submission problem link not found")
                problem_id, title = problems[-1]
                status = cells[4].get_text(" ", strip=True)
                verdict = ("accepted" if row.select_one(".accepted") or re.match(r"^accepted\b", status, re.I)
                           else normalize_verdict(status))
                if not self.config.allows_verdict(verdict):
                    continue
                when = self.original_time(cells[1], ("%Y-%m-%d %H:%M", "%b %d, %Y %H:%M:%S"))
                if when:
                    yield Submission(
                        self.config.name, sid, problem_id, title,
                        when, cells[6].get_text(" ", strip=True),
                        f"{self.base}/submissions/{sid}", f"{self.base}/problems/{problem_id}",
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
        }, inline_math=INLINE_MATH)

    def statement_from_page(self, page, url, selector, **kwargs):
        for node in page.select(".problembody .tex2jax_process"):
            text = node.get_text().strip()
            for opening, closing in ((r"\[", r"\]"), ("$$", "$$"), (r"\(", r"\)"), ("$", "$")):
                if text.startswith(opening) and text.endswith(closing) and len(text) > len(opening) + len(closing):
                    node["data-tex"] = text[len(opening):-len(closing)]
                    if opening in (r"\[", "$$"):
                        node["display"] = "block"
                    break
        for table in page.select(".problembody table.sample"):
            headings = table.select("th")
            samples = table.select("td > pre")
            if not samples or len(headings) != len(samples):
                continue
            sections = []
            for heading, sample in zip(headings, samples, strict=True):
                label = page.new_tag("h3")
                label.string = heading.get_text(" ", strip=True)
                sample.name = "cpsyncexample"
                sample.string = sample.get_text().strip("\r\n")
                sections.extend((label, sample.extract()))
            table.replace_with(*sections)
        return super().statement_from_page(page, url, selector, **kwargs)

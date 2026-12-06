import json
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, quote_plus, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bs4 import BeautifulSoup

from ..http import HTTPError
from ..model import Submission, normalize_verdict, number, urlpart
from .experimental import ExperimentalWebAdapter, Unavailable

PROBLEM_PATH = re.compile(r"/(?:contests/[^/]+/)?problems/([a-z0-9_-]+)/?")
INLINE_MATH = re.compile(r"\\\((.+?)\\\)", re.S)
DIAGNOSTIC_HEADERS = ("server", "cf-ray", "cf-mitigated", "cf-cache-status", "content-type")
WEB_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
LOGIN_FORM = "form[method=post i]:has(input[type=hidden i][name=csrf_token])"
SIGNED_OUT = (f"{LOGIN_FORM}:has(input[name=password]), "
              ":is(header, nav) a:is([href='/login'], [href='/login/email'])")


class CookieRejected(Unavailable):
    pass


def history_403_diagnostic(login, response, credentials):
    request = response.request
    cookie_header = request.headers.get("Cookie", "")
    login_cookies = list(login.cookies) if login is not None else []
    secrets = {*credentials, urlsplit(request.url).query}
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
        self.headers = {"User-Agent": WEB_USER_AGENT}

    def page(self, url, **kwargs):
        return super().page(url, headers=self.headers, **kwargs)

    @contextmanager
    def history_request(self, url, *, credentials=None, login=None, cookie_auth=False):
        try:
            yield
        except HTTPError as error:
            if not error.blocked_by and error.status not in self.history_access_statuses:
                raise
            detail = f"HTTP {error.status}"
            if error.blocked_by:
                detail += f", {error.blocked_by}"
            message = f"history request to {urlsplit(url).path} failed ({detail})"
            if error.status == 403 and credentials is not None and error.response is not None:
                message += f"; {history_403_diagnostic(login, error.response, credentials)}"
            if cookie_auth and (
                error.status in (401, 403) or self.redirects_to_login(url, error)
            ):
                raise CookieRejected(message) from None
            raise Unavailable(message) from None

    def redirects_to_login(self, url, error):
        if error.status not in (301, 302, 303, 307, 308) or error.response is None:
            return False
        target = self.local_url(url, error.response.headers.get("Location", ""))
        path = urlsplit(target or "").path
        return path == "/login" or path.startswith("/login/")

    def web_login(self, handle, password):
        url = self.base + "/login/email"
        with self.history_request(url):
            form = self.page(url).select_one(LOGIN_FORM)
            if form is None or not (csrf := form.select_one("input[type=hidden i][name=csrf_token]").get("value")):
                raise Unavailable("Kattis email login form or CSRF token not found")
            if self.local_url(url, form.get("action") or url) != url:
                raise Unavailable("unexpected Kattis email login target")
            headers = self.headers | {"Origin": self.base, "Referer": url}
            try:
                login = self.http.request(
                    "POST", url, headers=headers, data={"csrf_token": csrf, "user": handle, "password": password},
                )
            except HTTPError as error:
                if error.blocked_by or error.status not in (302, 303) or error.response is None:
                    raise
                login = error.response
                target = self.local_url(url, login.headers.get("Location", ""))
                if not target or urlsplit(target).path.startswith("/login"):
                    raise Unavailable("Kattis email login rejected; check KATTIS_PASSWORD") from None
            else:
                if BeautifulSoup(login.text, "html.parser").select_one(LOGIN_FORM):
                    raise Unavailable("Kattis email login rejected; check KATTIS_PASSWORD")
        return login, (password, csrf)

    def history(self):
        handle = self.handle.strip()
        self.headers.pop("Cookie", None)
        cookie = (self.config.secret("cookie", "KATTIS_COOKIE", optional=True) or "").strip()
        password = self.config.secret("password", "KATTIS_PASSWORD", optional=True)
        if cookie:
            try:
                self.headers["Cookie"] = self.cookie_header(cookie)
                records = list(self.submission_history(handle, cookie_auth=True))
            except CookieRejected:
                if not password:
                    raise
                self.headers.pop("Cookie", None)
                self.warn_once("cookie-fallback", "KATTIS_COOKIE rejected; falling back to KATTIS_PASSWORD")
            else:
                yield from records
                return
        if not password:
            raise Unavailable("KATTIS_TOKEN cannot read Kattis history; set KATTIS_PASSWORD or KATTIS_COOKIE")
        login, credentials = self.web_login(handle, password)
        yield from self.submission_history(handle, login=login, credentials=credentials)

    @staticmethod
    def cookie_header(cookie):
        match = re.match(r"Cookie:\s*", cookie, re.I)
        if match:
            cookie = cookie[match.end():]
        if not cookie or not re.fullmatch(r"[\x20-\x7e]+", cookie):
            raise CookieRejected("invalid KATTIS_COOKIE; set the raw KattisSiteCookie or Cookie header value")
        if not match and not re.match(r"^[\w!#$%&'*+.^_\x60|~-]+=[^=]", cookie) and ";" not in cookie:
            cookie = f"KattisSiteCookie={cookie}"
        return cookie

    def history_page(self, url, params, timezone_cookie):
        headers = self.headers
        if cookie := headers.get("Cookie"):
            parts = [part.strip() for part in cookie.split(";") if part.partition("=")[0].strip() != "timezone"]
            headers = headers | {"Cookie": "; ".join(parts + [f"timezone={timezone_cookie}"])}
            options = {}
        else:
            options = {"cookies": {"timezone": timezone_cookie}}
        response = self.http.request("GET", url, params=params, headers=headers, **options)
        try:
            reference = parsedate_to_datetime(response.headers.get("Date", ""))
            if reference.tzinfo is None:
                reference = reference.replace(tzinfo=UTC)
        except (ValueError, OverflowError):
            reference = datetime.now(UTC)
        return BeautifulSoup(response.text, "html.parser"), reference

    def submission_history(self, handle, *, login=None, credentials=(), cookie_auth=False):
        page_index = 0
        seen = set()
        try:
            zone = ZoneInfo(self.config.timezone)
        except ZoneInfoNotFoundError:
            raise Unavailable("timezone must be an IANA timezone name") from None
        timezone_cookie = quote(zone.key, safe="")
        url = f"{self.base}/users/{urlpart(handle)}"
        while True:
            params = {"tab": "submissions", "page": page_index}
            if self.config.accepted_only:
                params["status"] = "AC"
            with self.history_request(url, login=login, credentials=credentials, cookie_auth=cookie_auth):
                page, reference = self.history_page(url, params, timezone_cookie)
            table = (page.select_one("#submissions-tab table.table2.double-rows")
                     or page.select_one("table.table2.double-rows")
                     or page.select_one("#submissions-tab table"))
            signed_out = page.select_one(SIGNED_OUT)
            if cookie_auth and (table is None or signed_out):
                raise CookieRejected("Kattis history is not visible with KATTIS_COOKIE; check the account and session")
            if signed_out:
                raise Unavailable("Kattis history returned a logged-out page; check KATTIS_PASSWORD")
            if not table:
                raise Unavailable("submission table not found; check the Kattis account and session")
            if option := page.select_one("#profile_timezone_identifier option[selected][value]"):
                try:
                    zone = ZoneInfo(option["value"])
                except (ValueError, ZoneInfoNotFoundError):
                    raise Unavailable("unrecognized Kattis profile time zone") from None
            reference = reference.astimezone(zone)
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
                when = self.original_time(cells[1], ("%Y-%m-%d %H:%M", "%b %d, %Y %H:%M:%S"),
                                          display_zone=zone, reference=reference)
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

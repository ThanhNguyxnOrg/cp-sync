import re
from urllib.parse import urlsplit

from ..http import HTTPError
from ..model import Submission, normalize_verdict, number, urlpart
from .experimental import ExperimentalWebAdapter, Unavailable


class SPOJ(ExperimentalWebAdapter):
    base_url = "https://www.spoj.com"

    def login(self):
        password = self.config.secret("password", "SPOJ_PASSWORD", optional=True)
        if not password:
            raise Unavailable("set the SPOJ account password")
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
            page = self.page(url)
            table = page.select_one("table.problems, table:has(td.kol1)")
            if not table:
                raise Unavailable("SPOJ status table not found; check the account and session")
            for row in table.select("tr:has(td.kol1)"):
                sid = row.select_one("td.kol1").get_text(strip=True)
                date = row.select_one("td.kol2")
                problem = row.select_one("a[href^='/problems/']")
                result = row.select_one("td.kol4, td.statusres")
                lang = row.select_one("td.kol7, td.slang")
                if not re.fullmatch(r"[0-9]+", sid) or not problem:
                    continue
                if not (date and result and lang):
                    raise Unavailable("SPOJ status columns changed")
                verdict = normalize_verdict(result.get_text(" ", strip=True))
                if not self.config.allows_verdict(verdict):
                    continue
                when = self.original_time(date, ("%Y-%m-%d %H:%M:%S",))
                if when:
                    runtime = row.select_one("td.kol5")
                    yield Submission(
                        self.config.name, sid, problem["href"].split("/")[2], problem.get_text(" ", strip=True),
                        when, lang.get_text(" ", strip=True), f"{self.base}/files/src/{sid}/",
                        self.base + problem["href"], runtime=number(runtime.get_text(strip=True)) if runtime else None,
                        verdict=verdict,
                    )
            url = self.next_page(page, url, path)

    def public_source(self, submission):
        try:
            return self.download(submission.url, html_selector="pre#source, pre.source")
        except HTTPError as error:
            if error.blocked_by or error.status != 404:
                raise
            return self.download(f"{self.base}/files/src/save/{urlpart(submission.submission_id)}")

    def statement(self, submission):
        return self.read_statement(submission.problem_url, "#problem-body, .problem-body", metadata={
            "Limits": "#problem-meta", "Tags": ".problem-tags",
        })

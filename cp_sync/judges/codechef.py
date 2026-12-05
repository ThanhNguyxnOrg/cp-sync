import re
from urllib.parse import urlsplit

from ..model import Submission, normalize_verdict, urlpart
from .experimental import ExperimentalWebAdapter, Unavailable


class CodeChef(ExperimentalWebAdapter):
    base_url = "https://www.codechef.com"

    def history(self):
        cookie = self.config.secret("cookie", "CODECHEF_COOKIE", optional=True)
        if not cookie:
            raise Unavailable("set the CodeChef session cookie")
        self.headers = {"Cookie": cookie}
        profile = f"{self.base}/users/{urlpart(self.handle)}"
        page = self.page(profile, headers=self.headers)
        solved = page.select_one("section.problems-solved")
        if not solved:
            raise Unavailable("CodeChef profile did not return a solved-problems section")
        targets = {}
        for link in solved.select("a[href]"):
            target = self.local_url(profile, link["href"])
            if not target:
                continue
            path = urlsplit(target).path.rstrip("/")
            match = re.fullmatch(r"(?:/[A-Za-z0-9_-]+)?/status/([A-Za-z0-9_-]+),([A-Za-z0-9_-]+)", path)
            if match and match[2].casefold() == self.handle.casefold():
                targets[path] = match[1]
        if not targets and solved.select("a[href*='/status/']"):
            raise Unavailable("CodeChef account-scoped status links changed")
        seen_ids = set()
        for path, problem in targets.items():
            url = self.base + path + ("?status=15" if self.config.accepted_only else "")
            seen_urls = set()
            while url:
                if url in seen_urls:
                    raise Unavailable("CodeChef status pagination repeated a page")
                seen_urls.add(url)
                page = self.page(url, headers=self.headers)
                table = page.select_one("table:has(a[href^='/viewsolution/']), table.dataTable")
                if not table:
                    raise Unavailable("CodeChef status table not found; check the session and website layout")
                labels = [cell.get_text(" ", strip=True).casefold() for cell in table.select("thead th")]
                time_idx = next((i for i, label in enumerate(labels)
                                 if any(s in label for s in ("date", "submitted", "submission time"))), None)
                lang_idx = next((i for i, label in enumerate(labels) if "language" in label), 10)
                status_idx = next((i for i, label in enumerate(labels) if "result" in label or "status" in label), None)
                for row in table.select("tbody tr"):
                    detail = row.select_one("a[href^='/viewsolution/']")
                    if not detail or not (match := re.fullmatch(r"/viewsolution/([0-9]+)", detail["href"])):
                        continue
                    sid = match[1]
                    if sid in seen_ids:
                        continue
                    cells = row.find_all("td", recursive=False)
                    if not cells or lang_idx >= len(cells):
                        raise Unavailable("CodeChef status columns changed")
                    result = cells[status_idx] if status_idx is not None and status_idx < len(cells) else row
                    verdict = self.verdict(result, has_column=result is not row)
                    if not self.config.allows_verdict(verdict):
                        continue
                    date = row.select_one("td:has(time), td[data-timestamp], td.submission-time, td.date")
                    if not date and time_idx is not None and time_idx < len(cells):
                        date = cells[time_idx]
                    if not date:
                        self.warn_once("timestamp", "submission has no original timestamp column; skipping it")
                        continue
                    when = self.original_time(date, ("%d %b %Y %H:%M:%S", "%d %b %Y %H:%M"))
                    if when:
                        seen_ids.add(sid)
                        yield Submission(
                            self.config.name, sid, problem, problem, when, cells[lang_idx].get_text(" ", strip=True),
                            self.base + detail["href"], f"{self.base}/problems/{urlpart(problem)}",
                            verdict=verdict,
                        )
                url = self.next_page(page, url, path)

    @staticmethod
    def verdict(cell, *, has_column):
        for node in [cell, *cell.select("img, [title], [alt]")]:
            if node.get("src") == "/misc/tick-icon.gif":
                return "accepted"
            for attr in ("alt", "title"):
                value = normalize_verdict(node.get(attr))
                if value and (has_column or value in ("accepted", "correct_answer")):
                    return "accepted" if value == "correct_answer" else value
        return normalize_verdict(cell.get_text(" ", strip=True)) if has_column else ""

    def public_source(self, submission):
        return self.download(f"{self.base}/viewplaintext/{urlpart(submission.submission_id)}",
                             html_selector="pre")

    def statement(self, submission):
        return self.read_statement(submission.problem_url, "#problem-statement, .problem-statement",
                                   headers=self.headers)

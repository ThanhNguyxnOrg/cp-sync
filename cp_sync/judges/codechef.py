import re
from dataclasses import replace
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from ..http import HTTPError
from ..model import (
    ProblemStatement,
    Submission,
    SyncError,
    normalize_verdict,
    timestamp,
    urlpart,
)
from ..statement import statement_markdown
from .experimental import ExperimentalWebAdapter, Unavailable


class CodeChef(ExperimentalWebAdapter):
    base_url = "https://www.codechef.com"
    runtime_scales = {"s": 1000, "sec": 1000, "ms": 1}
    memory_scales = {"kb": 0.001, "mb": 1, "gb": 1000}

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.problems = {}

    def history(self):
        cookie = self.config.secret("cookie", "CODECHEF_COOKIE", optional=True)
        if not cookie:
            raise Unavailable("set the CodeChef session cookie")
        self.headers = {"Cookie": cookie}
        profile = f"{self.base}/users/{urlpart(self.handle)}"
        page = self.page(profile, headers=self.headers)
        solved = page.select_one("section.problems-solved")
        targets, courses = {}, set()
        for link in solved.select("a[href]") if solved else ():
            target = self.local_url(profile, link["href"])
            if not target:
                continue
            path = urlsplit(target).path.rstrip("/")
            match = re.fullmatch(r"(?:/([A-Za-z0-9_-]+))?/status/([A-Za-z0-9_-]+),([A-Za-z0-9_-]+)", path)
            if match and match[3].casefold() == self.handle.casefold():
                targets[path] = (match[1] or "", match[2])
            course = re.fullmatch(r"/(practice|learn/course)/([A-Za-z0-9_-]+)", path)
            if course:
                courses.add((course[1].split("/")[0], course[2]))
        seen_ids, accepted_problems, course_solves = set(), set(), {}
        history = self.status_history(targets) if targets else self.recent_history()
        for item in self.with_course_history(history, courses, seen_ids, course_solves):
            seen_ids.add(item.submission_id)
            if item.verdict == "accepted":
                accepted_problems.add(item.problem_id)
            yield item
        count = re.search(r"Total Problems Solved:\s*([\d,]+)", solved.get_text(" ", strip=True), re.I) if solved else None
        if count:
            total = int(count[1].replace(",", "") or "0")
            print(f"codechef: profile reports {total} solved problem(s); "
                  f"history exposed {len(accepted_problems)} distinct accepted problem(s)")
            if self.config.allows_verdict("accepted") and len(accepted_problems) < total:
                self.warn_once("coverage", "CodeChef did not expose accepted submissions for every profile solve")
                if courses:
                    self.report_course_coverage(course_solves, accepted_problems)

    @staticmethod
    def report_course_coverage(course_solves, accepted_problems):
        missing = sorted(
            (contest, problem, kind)
            for (contest, problem), kind in course_solves.items()
            if problem not in accepted_problems
        )
        print(f"codechef: linked syllabuses marked {len({problem for _, problem in course_solves})} "
              f"distinct problem(s) solved; {len(missing)} solved course entries lack a verified accepted submission")
        for contest, problem, kind in missing[:10]:
            print(f"codechef: no verified accepted submission for solved course entry {contest}/{problem} ({kind})")

    def with_course_history(self, history, courses, seen_ids, course_solves):
        yield from history
        if not courses:
            return
        try:
            yield from self.course_history(courses, seen_ids, course_solves)
        except HTTPError as error:
            if not error.blocked_by and error.status not in self.history_access_statuses:
                raise
            self.warn_once("course-history", f"CodeChef course history unavailable ({error}); keeping listed history")
        except Unavailable as error:
            self.warn_once("course-history", f"{error}; keeping listed history")

    def course_history(self, courses, seen_ids, course_solves):
        visited = set()
        for kind, slug in sorted(courses):
            data = self.json(f"/api/{kind}/syllabus/{urlpart(slug)}")
            modules = data.get("modules") if isinstance(data, dict) and data.get("status") == "success" else None
            if isinstance(modules, dict):
                modules = modules.values()
            elif not isinstance(modules, list):
                raise Unavailable("CodeChef course syllabus response changed")
            for module in modules:
                for lesson in self.syllabus_rows(module, "submodules"):
                    contest = lesson.get("contest_code")
                    if not isinstance(contest, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", contest):
                        continue
                    for problem in self.syllabus_rows(lesson, "problems_with_status"):
                        status, code = problem.get("status"), problem.get("code")
                        if (not status or status == "unattempted" or
                                (self.config.accepted_only and status != "solved") or not isinstance(code, str) or
                                not re.fullmatch(r"[A-Za-z0-9_-]+", code) or (contest, code) in visited):
                            continue
                        visited.add((contest, code))
                        if status == "solved":
                            kind_name = problem.get("contentType")
                            course_solves[contest, code] = (
                                kind_name if isinstance(kind_name, str) and re.fullmatch(r"[a-z_]{1,30}", kind_name)
                                else "unknown exercise type"
                            )
                        yield from self.course_submissions(kind, slug, contest, code, seen_ids)

    @staticmethod
    def syllabus_rows(parent, key):
        rows = parent.get(key, []) if isinstance(parent, dict) else []
        return (row for row in rows if isinstance(row, dict)) if isinstance(rows, list) else ()

    def course_submissions(self, kind, slug, contest, problem, seen_ids):
        result = self.json(f"/api/problems/my-submissions/{urlpart(contest)}/{urlpart(problem)}")
        rows = result.get("submissions") if isinstance(result, dict) else None
        if not isinstance(rows, list):
            raise Unavailable("CodeChef per-problem submission list unavailable; check the session")
        for row in rows:
            sid = str(row.get("id", "")) if isinstance(row, dict) else ""
            if not sid.isdecimal() or sid in seen_ids:
                continue
            info = self.submission_info(sid, problem)
            if not info:
                continue
            verdict = normalize_verdict(info.get("humanReadableResult"))
            lang = info.get("languageShortName")
            if not self.config.allows_verdict(verdict) or not isinstance(lang, str) or not lang.strip():
                continue
            prefix = f"/{kind}/course/{urlpart(slug)}/{urlpart(contest)}"
            yield Submission(
                self.config.name, sid, problem, problem, timestamp(info["submissionDate"] / 1000), lang,
                f"{self.base}/viewsolution/{urlpart(sid)}", f"{self.base}{prefix}/problems/{urlpart(problem)}",
                contest_id=contest, verdict=verdict, runtime=self.detail_runtime(info), memory=self.detail_memory(info),
            )

    def recent_history(self):
        index = 0
        seen_ids = set()
        while True:
            result = self.json("/recent/user", params={"page": index, "user_handle": self.handle})
            if not isinstance(result, dict) or not isinstance(result.get("content"), str):
                raise Unavailable("CodeChef recent activity response changed")
            max_page = result.get("max_page")
            if type(max_page) is not int or max_page < 0:
                raise Unavailable("CodeChef recent activity pagination changed")
            if not max_page and not result["content"].strip():
                return
            page = BeautifulSoup(result["content"], "html.parser")
            rows = list(self.submissions(page))
            ids = {item.submission_id for item in rows}
            if ids and ids <= seen_ids:
                raise Unavailable("CodeChef recent activity pagination repeated a page")
            for item in rows:
                if item.submission_id not in seen_ids:
                    seen_ids.add(item.submission_id)
                    if self.config.allows_verdict(item.verdict):
                        yield item
            index += 1
            if index >= max_page:
                return

    def status_history(self, targets):
        seen_ids = set()
        for path, (contest, problem) in targets.items():
            url = self.base + path + ("?status=15" if self.config.accepted_only else "")
            seen_urls = set()
            while url:
                if url in seen_urls:
                    raise Unavailable("CodeChef status pagination repeated a page")
                seen_urls.add(url)
                page = self.page(url, headers=self.headers)
                for item in self.submissions(page, contest, problem):
                    if item.submission_id not in seen_ids and self.config.allows_verdict(item.verdict):
                        seen_ids.add(item.submission_id)
                        yield item
                url = self.next_page(page, url, path)

    def submissions(self, page, contest="", problem=""):
        table = page.select_one("table:has(a[href^='/viewsolution/'])") or page.select_one("table.dataTable")
        if table is None:
            raise Unavailable("CodeChef submission table not found; check the session and website layout")
        labels = [" ".join(cell.get_text(" ", strip=True).casefold().split()) for cell in table.select("thead th")]
        for row in table.select("tbody tr"):
            detail = row.select_one("a[href^='/viewsolution/']")
            if not detail or not (match := re.fullmatch(r"/viewsolution/([0-9]+)", detail["href"])):
                continue
            sid = match[1]
            cells = row.find_all("td", recursive=False)

            def column(predicate, fallback=None):
                index = next((i for i, label in enumerate(labels) if predicate(label)), fallback)
                return cells[index] if index is not None and index < len(cells) else None

            lang = column(lambda label: label == "lang" or "language" in label, 10 if problem else None)
            if lang is None:
                raise Unavailable("CodeChef submission language column changed")
            result = column(lambda label: "result" in label or "status" in label)
            verdict = self.verdict(result or row, has_column=result is not None)
            date = row.select_one("td:has(time), td[data-timestamp], td.submission-time, td.date")
            if date is None:
                date = column(lambda label: label == "time" or any(
                    term in label for term in ("date", "submitted", "submission time")))
            row_contest, row_problem = contest, problem
            target = None
            if not row_problem:
                node = column(lambda label: label == "problem")
                link = node.select_one("a[href]") if node else None
                target = self.local_url(self.base + "/", link["href"]) if link else None
                match = re.fullmatch(
                    r"(?:/(?:practice|learn)/course/[A-Za-z0-9_-]+)?(?:/([A-Za-z0-9_-]+))?/problems/([A-Za-z0-9_-]+)/?",
                    urlsplit(target).path,
                ) if target else None
                if not match:
                    raise Unavailable("CodeChef recent activity problem links changed")
                row_contest, row_problem = match[1] or "", match[2]
            prefix = f"/{urlpart(row_contest)}" if row_contest else ""
            runtime_cell = column(lambda label: label.startswith(("runtime", "execution time", "time (")))
            memory_cell = column(lambda label: label.startswith("memory"))
            runtime = self.metric(runtime_cell.get_text(" ", strip=True), self.runtime_scales) if runtime_cell else None
            memory = self.metric(memory_cell.get_text(" ", strip=True), self.memory_scales) if memory_cell else None
            if not problem and date is not None and re.search(r"\bago$", date.get("title", "").strip(), re.I):
                if not self.config.allows_verdict(verdict):
                    continue
                info = self.submission_info(sid, row_problem)
                if not info:
                    continue
                when = timestamp(info["submissionDate"] / 1000)
                if runtime is None:
                    runtime = self.detail_runtime(info)
                if memory is None:
                    memory = self.detail_memory(info)
            else:
                when = self.original_time(date, (
                    "%I:%M %p %d/%m/%y", "%d %b %Y %H:%M:%S", "%d %b %Y %H:%M",
                ))
            if not when:
                continue
            yield Submission(
                self.config.name, sid, row_problem, row_problem, when, lang.get_text(" ", strip=True),
                self.base + detail["href"], target or f"{self.base}{prefix}/problems/{urlpart(row_problem)}",
                contest_id=row_contest, verdict=verdict, runtime=runtime, memory=memory,
            )

    def submission_info(self, sid, problem):
        result = self.json(f"/api/submission-details/{urlpart(sid)}")
        data = result.get("data") if isinstance(result, dict) and result.get("status") == "success" else None
        info = data.get("other_details") if isinstance(data, dict) else None
        if isinstance(info, dict):
            owner = info.get("submissionOwnerHandle")
            date = info.get("submissionDate")
            if (str(info.get("submissionId")) == sid and info.get("problemCode") == problem
                    and isinstance(owner, str) and owner.casefold() == self.handle.casefold()
                    and type(date) is int and 10**12 <= date < 10**13):
                return info
        self.warn_once("submission-info", "could not verify original timestamp from CodeChef submission details")
        return None

    @staticmethod
    def metric(text, scales):
        match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([A-Za-z]+)", text)
        if match and match[2].lower() in scales:
            return float(match[1]) * scales[match[2].lower()]
        return None

    def detail_runtime(self, info):
        return self.metric(f"{info.get('submissionTime')} s", self.runtime_scales)

    def detail_memory(self, info):
        return self.metric(str(info.get("submissionMemory")), {**self.memory_scales, "m": 1})

    @staticmethod
    def verdict(cell, *, has_column):
        for node in [*cell.select("img, [title], [alt]"), cell]:
            if urlsplit(node.get("src", "")).path == "/misc/tick-icon.gif":
                return "accepted"
            for attr in ("alt", "title"):
                value = normalize_verdict(node.get(attr))
                if value and (value in ("accepted", "correct_answer") or (
                    has_column and value != "status_icon" and not value.isdecimal()
                )):
                    return "accepted" if value == "correct_answer" else value
        value = normalize_verdict(cell.get_text(" ", strip=True)) if has_column else ""
        return "" if value.isdecimal() else value

    def public_source(self, submission):
        return self.download(f"{self.base}/viewplaintext/{urlpart(submission.submission_id)}",
                             html_selector="pre")

    def details(self, submission):
        code = self.source(submission)
        title = self.problem(submission)[0] if code else ""
        return replace(submission, code=code, problem_name=title or submission.problem_name)

    def problem(self, submission):
        url = submission.problem_url
        if url not in self.problems and not self.statements_paused:
            contest = (submission.contest_id or "PRACTICE").upper()
            self.problems[url] = ("", None, None)
            for code in dict.fromkeys((contest, "PRACTICE")):
                path = f"/api/contests/{urlpart(code)}/problems/{urlpart(submission.problem_id)}"
                try:
                    data = self.json(path)
                except SyncError as error:
                    if isinstance(error, HTTPError) and error.status == 404:
                        continue
                    if isinstance(error, HTTPError) and (error.blocked_by or error.status == 429):
                        self.statements_paused = True
                    self.warn_once("problem", f"problem details unavailable ({error}); using problem ID")
                    break
                if (not isinstance(data, dict) or data.get("status") != "success"
                        or data.get("problem_code") != submission.problem_id):
                    continue
                title = data.get("problem_name")
                self.problems[url] = (title.strip() if isinstance(title, str) else "",
                                      data.get("body"), data.get("problemComponents"))
                break
        return self.problems.get(url, ("", None, None))

    @staticmethod
    def structured_statement(components):
        if not isinstance(components, dict):
            return None
        statement = components.get("statement")
        if not isinstance(statement, str) or not statement.strip():
            return None
        sections = [statement.strip()]
        for key, heading in (("inputFormat", "Input Format"), ("outputFormat", "Output Format"),
                             ("constraints", "Constraints"), ("subtasks", "Subtasks")):
            text = components.get(key)
            if components.get(f"{key}State") is not False and isinstance(text, str) and text.strip():
                sections.append(f"### {heading}\n\n{text.strip()}")
        samples = components.get("sampleTestCases")
        if isinstance(samples, list):
            number = 1
            for sample in samples:
                if not isinstance(sample, dict):
                    continue
                tests = []
                for key in ("input", "output"):
                    text = sample.get(key)
                    if isinstance(text, str):
                        fence = "`" * max(3, max(map(len, re.findall(r"`+", text)), default=0) + 1)
                        text = text.rstrip("\r\n")
                        tests.append(f"**{key.title()}**\n\n{fence}\n{text}\n{fence}")
                explanation = sample.get("explanation")
                if isinstance(explanation, str) and explanation.strip():
                    tests.append(f"**Explanation**\n\n{explanation.strip()}")
                if tests:
                    sections.append(f"### Sample {number}\n\n" + "\n\n".join(tests))
                    number += 1
        return "\n\n".join(sections)

    def statement(self, submission):
        _, body, components = self.problem(submission)
        if text := self.structured_statement(components):
            return ProblemStatement(text)
        if not isinstance(body, str) or not body.strip():
            return self.read_statement(submission.problem_url, "#problem-statement, .problem-statement",
                                       headers=self.headers)
        soup = BeautifulSoup(body, "html.parser")
        for note in soup.select("aside"):
            if note.get_text(" ", strip=True) == "All submissions for this problem are available.":
                note.decompose()
        text = statement_markdown(soup, submission.problem_url)
        return ProblemStatement(text) if text else None

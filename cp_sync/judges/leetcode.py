from dataclasses import replace

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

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
from .base import Adapter, unique_pages


def statement_markdown(content):
    soup = BeautifulSoup(content, "html.parser")
    for index in soup.select("code sup, code sub, pre sup, pre sub"):
        marker = "^" if index.name == "sup" else "_"
        index.replace_with(f"{marker}({index.get_text()})")
    return MarkdownConverter(heading_style="ATX", sup_symbol="<sup>", sub_symbol="<sub>").convert_soup(soup).strip()


class LeetCode(Adapter):
    base_url = "https://leetcode.com"
    index_batch_size = 40

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.problem_indices = {}
        session = config.secret("session", "LEETCODE_SESSION")
        csrf = config.secret("csrf", "LEETCODE_CSRF_TOKEN")
        self.headers = {
            "Cookie": f"csrftoken={csrf}; LEETCODE_SESSION={session}",
            "x-csrftoken": csrf, "Origin": self.base, "Referer": self.base + "/",
        }

    def graphql(self, query, **variables):
        payload = self.json("/graphql/", json={"query": query, "variables": variables})
        if payload.get("errors") or not isinstance(payload.get("data"), dict):
            raise SyncError("leetcode: GraphQL rejected the request; check session and CSRF")
        return payload["data"]

    def list_submissions(self):
        user = self.graphql("query { userStatus { username isSignedIn } }")["userStatus"]
        if not user.get("isSignedIn") or str(user.get("username")).casefold() != self.handle.casefold():
            raise SyncError("leetcode: session does not belong to the configured handle")
        offset = 0
        check = unique_pages()
        while True:
            page = self.graphql(
                "query ($offset: Int!, $limit: Int!) { submissionList(offset: $offset, limit: $limit) "
                "{ hasNext submissions { id title titleSlug lang timestamp statusDisplay runtime memory } } }",
                offset=offset, limit=20,
            )["submissionList"]
            batch = page["submissions"]
            if batch or page["hasNext"]:
                check(batch)
            for item in batch:
                date = timestamp(item["timestamp"])
                if self.config.since and date < self.config.since:
                    return
                verdict = normalize_verdict(item["statusDisplay"])
                if not self.config.allows_verdict(verdict):
                    continue
                problem = urlpart(item["titleSlug"])
                sid = str(item["id"])
                yield Submission(
                    self.config.name, sid, item["titleSlug"], item["title"], date, item["lang"],
                    f"{self.base}/submissions/detail/{urlpart(sid)}/", f"{self.base}/problems/{problem}/",
                    runtime=self.metric(item.get("runtime"), "ms"),
                    memory=self.metric(item.get("memory"), "MB"),
                    verdict=verdict,
                )
            if not page["hasNext"]:
                return
            offset += len(batch)

    @staticmethod
    def metric(value, unit):
        return number(str(value).removesuffix(unit).strip())

    def problem_index(self, submission):
        slug = submission.problem_id
        if slug not in self.problem_indices:
            try:
                question = self.graphql(
                    "query ($slug: String!) { question(titleSlug: $slug) { questionId } }",
                    slug=slug,
                ).get("question")
            except SyncError:
                question = None
            question_id = (question or {}).get("questionId")
            self.problem_indices[slug] = str(question_id).zfill(4) if question_id else ""
        return self.problem_indices[slug]

    def prefetch_problem_indices(self, submissions):
        slugs = list(dict.fromkeys(item.problem_id for item in submissions if item.problem_id not in self.problem_indices))
        for offset in range(0, len(slugs), self.index_batch_size):
            batch = slugs[offset:offset + self.index_batch_size]
            variables = {f"slug{i}": slug for i, slug in enumerate(batch)}
            names = ", ".join(f"${name}: String!" for name in variables)
            fields = " ".join(f"q{i}: question(titleSlug: ${name}) {{ questionId }}"
                              for i, name in enumerate(variables))
            try:
                result = self.graphql(f"query ({names}) {{ {fields} }}", **variables)
            except SyncError:
                self.warn_once("batch-index", "batched problem ID lookup unavailable; falling back to individual lookups")
                return
            for i, slug in enumerate(batch):
                if f"q{i}" in result:
                    question = result[f"q{i}"]
                    if question is None or isinstance(question, dict):
                        question_id = (question or {}).get("questionId")
                        self.problem_indices[slug] = str(question_id).zfill(4) if question_id else ""

    def details(self, submission):
        try:
            details = self.graphql(
                "query ($id: Int!) { submissionDetails(submissionId: $id) "
                "{ code runtimePercentile memoryPercentile question { questionId } } }",
                id=int(submission.submission_id),
            )["submissionDetails"]
        except HTTPError as error:
            if error.status == 403:
                return submission
            raise
        if not details:
            return submission
        question_id = (details.get("question") or {}).get("questionId")
        return replace(
            submission, code=details.get("code"),
            problem_index=str(question_id).zfill(4) if question_id else "",
            runtime_percentile=number(details.get("runtimePercentile")),
            memory_percentile=number(details.get("memoryPercentile")),
        )

    def statement(self, submission):
        if self.statements_paused:
            return None
        try:
            data = self.graphql(
                "query ($slug: String!) { question(titleSlug: $slug) { content difficulty topicTags { name } } }",
                slug=submission.problem_id,
            )
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.statements_paused = True
                self.warn_once("statements", f"{error.blocked_by or error}; deferring remaining statement requests")
                return None
            if error.status in (401, 403, 404):
                self.warn_once(("statement", submission.problem_id),
                               f"statement unavailable for {submission.problem_id} ({error})")
                return None
            raise
        question = data.get("question") or {}
        content = question.get("content")
        body = statement_markdown(content) if content else ""
        if not body:
            self.warn_once(("statement", submission.problem_id),
                           f"statement unavailable for {submission.problem_id} (empty content)")
            return None
        return ProblemStatement(body, {
            "Difficulty": question.get("difficulty", ""),
            "Tags": ", ".join(tag["name"] for tag in question.get("topicTags") or [] if tag.get("name")),
        })

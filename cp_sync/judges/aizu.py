from ..model import Submission, SyncError, timestamp, urlpart
from .base import PublicArchiveAdapter, unique_pages

VERDICTS = {
    0: "compilation_error", 1: "wrong_answer", 2: "time_limit_exceeded",
    3: "memory_limit_exceeded", 4: "accepted", 6: "output_limit_exceeded",
    7: "runtime_error", 8: "presentation_error",
}


class Aizu(PublicArchiveAdapter):
    base_url = "https://onlinejudge.u-aizu.ac.jp"
    page_size = 100

    def history(self):
        page = 0
        check = unique_pages()
        while True:
            batch = self.json(
                f"/api/submission_records/users/{urlpart(self.handle)}",
                params={"page": page, "size": self.page_size},
            )
            if not isinstance(batch, list):
                raise SyncError("aizu: invalid submissions list")
            if not batch:
                return
            check([{"id": item["judgeId"]} for item in batch])
            for item in batch:
                verdict = VERDICTS.get(item["status"], "")
                if not self.config.allows_verdict(verdict) or item["userId"].casefold() != self.handle.casefold():
                    continue
                sid = str(item["judgeId"])
                problem = item["problemId"]
                date = timestamp(item["submissionDate"] / 1000)
                if self.config.since and date < self.config.since:
                    continue
                yield Submission(
                    self.config.name, sid, problem, item.get("problemTitle") or problem,
                    date, item["language"],
                    f"{self.base}/solutions/{urlpart(sid)}",
                    f"{self.base}/problems/{urlpart(problem)}",
                    score=item.get("score"), runtime=item.get("cpuTime"), memory=item.get("memory"),
                    verdict=verdict,
                )
            if len(batch) < self.page_size:
                return
            page += 1

    def public_source(self, submission):
        review = self.json(f"/api/reviews/{urlpart(submission.submission_id)}")
        if (review.get("policy") != "public"
                or str(review.get("judgeId")) != submission.submission_id
                or str(review.get("userId")).casefold() != self.handle.casefold()
                or review.get("problemId") != submission.problem_id):
            return None
        return review.get("sourceCode")

    def statement(self, submission):
        url = f"{self.base}/resources/descriptions/en/{urlpart(submission.problem_id)}.html"
        return self.read_statement(url, 'h1, h2:-soup-contains("Input")', fragment=True)

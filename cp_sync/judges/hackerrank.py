from dataclasses import replace

from ..http import HTTPError
from ..model import Submission, SyncError, normalize_verdict, number, timestamp, urlpart
from .base import Adapter


def value(data, *keys):
    return next((data[key] for key in keys if data.get(key) not in (None, "")), None)


def affirmative(item):
    return str(item).strip().casefold() in {"1", "true", "yes"}


def submission_verdict(item):
    verdict = normalize_verdict(value(item, "status", "verdict", "result"))
    if verdict == "accepted" and item.get("solved") is not None and not affirmative(item["solved"]):
        return "partial"
    return verdict


def safe_scope(item, contest):
    actual = item.get("contest_slug")
    return (
        (not actual or actual.casefold() == contest.casefold())
        and item.get("company") in (None, "", False, {})
        and not any(affirmative(item.get(key)) for key in ("custom", "is_custom"))
    )


class HackerRank(Adapter):
    base_url = "https://www.hackerrank.com"

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.skip_submission_ids = set()
        cookie = config.secret("cookie", "HR_COOKIE").strip()
        if not any(part.strip().startswith("_hrank_session=") for part in cookie.split(";")):
            if ";" in cookie or cookie.startswith(("cookie:", "Cookie:")):
                raise SyncError("hackerrank: cookie must include _hrank_session")
            cookie = f"_hrank_session={cookie}"
        self.headers = {"Cookie": cookie, "Accept": "application/json",
                        "X-Requested-With": "XMLHttpRequest"}
        self.owner = None

    def get(self, path, referer="/", **kwargs):
        return self.http.json(
            self.base + path, headers=self.headers | {"Referer": self.base + referer}, **kwargs
        )

    def pages(self, path, referer="/"):
        offset, limit = 0, 10
        seen = set()
        total = None
        while True:
            data = self.get(path, referer, params={"offset": offset, "limit": limit})
            batch = data.get("models")
            if not isinstance(batch, list):
                raise SyncError("hackerrank: response did not contain submission models")
            reported = value(data, "total", "total_count", "totalCount")
            if reported is not None:
                if total is not None and total != int(reported):
                    raise SyncError("hackerrank: submission count changed during pagination")
                total = int(reported)
            signature = tuple(str(value(item, "id", "submission_id", "slug")) for item in batch)
            if batch and signature in seen:
                raise SyncError("hackerrank: submission feed repeated a page")
            seen.add(signature)
            offset += len(batch)
            yield from batch
            if total is not None:
                if offset == total:
                    return
                if offset > total or not batch:
                    raise SyncError("hackerrank: submission feed did not match its reported count")
            elif len(batch) < limit:
                return

    def list_submissions(self):
        account = urlpart(self.handle)
        profile = self.get(f"/rest/contests/master/hackers/{account}/profile")["model"]
        returned_name = value(profile, "username", "user_name", "handle")
        self.owner = value(profile, "id", "hacker_id", "user_id")
        if self.owner is None or str(returned_name).casefold() != self.handle.casefold():
            raise SyncError("hackerrank: unable to verify the configured account")
        for contest in dict.fromkeys(["master", *self.config.contests]):
            contest_path = f"/rest/contests/{urlpart(contest)}/submissions"
            owned, records = 0, 0
            try:
                page_items = list(self.pages(contest_path, "/submissions/all"))
            except HTTPError as error:
                if contest != "master" and error.status in (403, 404):
                    print(f"hackerrank: {contest} history is unavailable; skipping this optional contest")
                    continue
                raise
            for item in page_items:
                records += 1
                if str(value(item, "hacker_id", "hackerId", "user_id")) != str(self.owner):
                    continue
                owned += 1
                verdict = submission_verdict(item)
                if not safe_scope(item, contest) or not self.config.allows_verdict(verdict):
                    continue
                challenge = item.get("challenge") or {}
                slug = value(challenge, "slug", "challenge_slug") or item.get("challenge_slug")
                sid = value(item, "id", "submission_id", "submissionId")
                if not slug or not str(sid).isdigit():
                    print("hackerrank: skipping a submission without a challenge slug or ID")
                    continue
                if str(sid) in self.skip_submission_ids:
                    continue
                name = value(challenge, "name", "title") or slug
                base = f"/contests/{urlpart(contest)}" if contest != "master" else ""
                problem_url = f"{self.base}{base}/challenges/{urlpart(slug)}"
                code = None
                lang = value(item, "language", "lang")
                date = self.date(item)
                if not date or not lang:
                    detail = self.detail(contest, slug, str(sid), verdict)
                    date = date or self.date(detail or {})
                    lang = lang or value(detail or {}, "language", "lang")
                    code = self.code(detail or {})
                if not date or not lang:
                    print(f"hackerrank: skipping submission {sid} without original time or language")
                    continue
                if self.config.since and date < self.config.since:
                    continue
                yield Submission(
                    self.config.name, str(sid), slug, name, date, lang, self.base + f"/submissions/code/{sid}",
                    problem_url, contest_id=contest, code=code, score=number(item.get("score")),
                    runtime=number(item.get("runtime")), memory=number(item.get("memory")), verdict=verdict,
                )
            if records and not owned:
                raise SyncError(f"hackerrank: no submission in {contest} matched the configured account")
            if contest == "master" and not records:
                probe = self.get(f"/rest/hackers/{account}/recent_challenges",
                                 params={"limit": 20, "response_version": "v2"})
                if not isinstance(probe.get("models"), list) or probe["models"]:
                    raise SyncError("hackerrank: unexpected empty history; check the session cookie")

    @staticmethod
    def date(item):
        for key in ("created_at_epoch", "created_at", "createdAt", "timestamp", "submitted_at"):
            try:
                return timestamp(item.get(key))
            except (ValueError, OSError, OverflowError):
                pass
        return None

    def detail(self, contest, slug, sid, expected_verdict):
        path = f"/contests/{urlpart(contest)}/challenges/{urlpart(slug)}/submissions"
        referer = path.removeprefix("/contests/master") if contest == "master" else path
        try:
            item = self.get(f"/rest{path}/{urlpart(sid)}", referer)["model"]
        except HTTPError as error:
            if error.status in (403, 404):
                return None
            raise
        owner = value(item, "hacker_id", "hackerId", "user_id")
        detail_id = value(item, "id", "submission_id", "submissionId")
        verdict = value(item, "status", "verdict", "result")
        if ((owner is not None and str(owner) != str(self.owner))
                or (detail_id is not None and str(detail_id) != sid)
                or not safe_scope(item, contest)
                or (verdict is not None and submission_verdict(item) != expected_verdict)):
            raise SyncError(f"hackerrank: unexpected detail for submission {sid}")
        return item

    @staticmethod
    def code(item):
        code = value(item, "code", "source_code", "source", "solution", "answer", "raw_code")
        return code if isinstance(code, str) else None

    def details(self, submission):
        if submission.code:
            return submission
        item = self.detail(submission.contest_id, submission.problem_id, submission.submission_id, submission.verdict)
        return replace(submission, code=self.code(item or {}))

    def statement(self, submission):
        return self.read_statement(submission.problem_url + "/problem",
                                   ".challenge_problem_statement, .challenge-body-html",
                                   headers=self.headers)

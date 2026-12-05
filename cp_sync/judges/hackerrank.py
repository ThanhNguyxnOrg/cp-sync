from dataclasses import replace
from time import monotonic, sleep

from ..http import MAX_RETRY_AFTER, HTTPError, retryable_status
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


def scope_rejection(item, contest):
    actual = item.get("contest_slug")
    if item.get("company") not in (None, "", False, {}):
        return "company assessment"
    if any(affirmative(item.get(key)) for key in ("custom", "is_custom")):
        return "custom assessment"
    if actual and (not isinstance(actual, str) or actual.casefold() != contest.casefold()):
        return "contest mismatch"
    return None


class HackerRank(Adapter):
    base_url = "https://www.hackerrank.com"
    page_size = 100
    detail_interval = 2.0
    detail_rate_limit_threshold = 2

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
        self.page_requests = 0
        self.detail_requests = 0
        self.detail_rate_limits = 0
        self.detail_not_before = 0
        self.details_paused = False

    def get(self, path, referer="/", **kwargs):
        return self.http.json(
            self.base + path, headers=self.headers | {"Referer": self.base + referer}, **kwargs
        )

    def pages(self, path, referer="/"):
        delivered = set()
        moving = yield from self.scan_pages(path, referer, delivered)
        if moving:
            self.warn_once("moving-history", "submission history changed; rechecking once and deduplicating IDs")
            if (yield from self.scan_pages(path, referer, delivered, moving=True)):
                self.warn_once("still-moving", "submission history is unstable; unseen entries will retry next run")

    def scan_pages(self, path, referer, delivered, moving=False):
        offset = 0
        seen = set()
        signatures = set()
        total = None
        initial_total = None
        changed = False
        while True:
            try:
                self.page_requests += 1
                data = self.get(path, referer, params={"offset": offset, "limit": self.page_size})
            except HTTPError as error:
                if offset or self.page_size == 10 or error.status not in (400, 422):
                    raise
                self.page_size = 10
                self.warn_once("page-size", "large history page rejected; retrying with 10 records")
                continue
            batch = data.get("models")
            if not isinstance(batch, list):
                raise SyncError("hackerrank: response did not contain submission models")
            reported = value(data, "total", "total_count", "totalCount")
            if reported is not None:
                count = int(reported)
                if initial_total is None:
                    initial_total = count
                changed |= total is not None and total != count
                total = count
            keys = [
                (str(value(item, "hacker_id", "hackerId", "user_id")),
                 str(value(item, "id", "submission_id", "submissionId")))
                for item in batch
            ]
            signature = tuple(keys)
            if batch and signature in signatures:
                if changed or moving:
                    return True
                raise SyncError("hackerrank: submission feed repeated a page")
            signatures.add(signature)
            offset += len(batch)
            for item, key in zip(batch, keys):
                if not key[1].isdigit():
                    yield item
                    continue
                changed |= key in seen
                seen.add(key)
                if key not in delivered:
                    delivered.add(key)
                    yield item
            if total is not None:
                if offset == total:
                    return changed
                if offset > total or not batch:
                    if changed or moving:
                        return True
                    raise SyncError("hackerrank: submission feed did not match its reported count")
                if offset >= initial_total:
                    return True
            elif not batch:
                return changed

    def list_submissions(self):
        started = monotonic()
        account = urlpart(self.handle)
        profile = self.get(f"/rest/contests/master/hackers/{account}/profile")["model"]
        returned_name = value(profile, "username", "user_name", "handle")
        self.owner = value(profile, "id", "hacker_id", "user_id")
        if self.owner is None or str(returned_name).casefold() != self.handle.casefold():
            raise SyncError("hackerrank: unable to verify the configured account")
        tracked = 0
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
                sid = str(value(item, "id", "submission_id", "submissionId"))
                if sid in self.skip_submission_ids:
                    tracked += 1
                    continue
                verdict = submission_verdict(item)
                if scope_rejection(item, contest) or not self.config.allows_verdict(verdict):
                    continue
                challenge = item.get("challenge") or {}
                slug = value(challenge, "slug", "challenge_slug") or item.get("challenge_slug")
                if not slug or not sid.isdigit():
                    print("hackerrank: skipping a submission without a challenge slug or ID")
                    continue
                name = value(challenge, "name", "title") or slug
                base = f"/contests/{urlpart(contest)}" if contest != "master" else ""
                problem_url = f"{self.base}{base}/challenges/{urlpart(slug)}"
                code = None
                lang = value(item, "language", "lang")
                date = self.date(item)
                if date and self.config.since and date < self.config.since:
                    continue
                if not date or not lang:
                    detail = self.detail(contest, slug, sid, verdict)
                    date = date or self.date(detail or {})
                    lang = lang or value(detail or {}, "language", "lang")
                    code = self.code(detail or {})
                if not date or not lang:
                    print(f"hackerrank: skipping submission {sid} without original time or language")
                    continue
                if self.config.since and date < self.config.since:
                    continue
                yield Submission(
                    self.config.name, sid, slug, name, date, lang, self.base + f"/submissions/code/{sid}",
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
        print(f"hackerrank: history completed in {monotonic() - started:.1f}s: "
              f"{self.page_requests} page requests, {tracked} archived records skipped, "
              f"{self.detail_requests} metadata detail requests")

    @staticmethod
    def date(item):
        for key in ("created_at_epoch", "created_at", "createdAt", "timestamp", "submitted_at"):
            try:
                return timestamp(item.get(key))
            except (ValueError, OSError, OverflowError):
                pass
        return None

    def detail(self, contest, slug, sid, expected_verdict):
        if self.details_paused:
            return None
        if (delay := self.detail_not_before - monotonic()) > 0:
            sleep(delay)
        self.detail_not_before = 0
        path = f"/contests/{urlpart(contest)}/challenges/{urlpart(slug)}/submissions"
        referer = path.removeprefix("/contests/master") if contest == "master" else path
        try:
            self.detail_requests += 1
            data = self.get(f"/rest{path}/{urlpart(sid)}", referer, min_interval=self.detail_interval)
        except HTTPError as error:
            if retryable_status(error.status):
                self.defer_detail(sid, error)
                return None
            self.detail_rate_limits = 0
            if not error.blocked_by and error.status in (403, 404):
                self.warn_once(("detail-http", sid),
                               f"submission {sid} detail unavailable (HTTP {error.status}); will retry next run")
                return None
            raise
        self.detail_rate_limits = 0
        item = data.get("model") if isinstance(data, dict) else None
        if not isinstance(item, dict) or not item:
            return self.unexpected_detail(sid, "missing model")
        owner = value(item, "hacker_id", "hackerId", "user_id")
        detail_id = value(item, "id", "submission_id", "submissionId")
        verdict = value(item, "status", "verdict", "result")
        if owner is not None and str(owner) != str(self.owner):
            return self.unexpected_detail(sid, "owner mismatch")
        if detail_id is not None and str(detail_id) != sid:
            return self.unexpected_detail(sid, "ID mismatch")
        if reason := scope_rejection(item, contest):
            return self.unexpected_detail(sid, reason)
        if verdict is not None and submission_verdict(item) != expected_verdict:
            return self.unexpected_detail(sid, "verdict mismatch")
        if not (code := self.code(item)) or not code.strip():
            self.warn_once(("detail-code", sid),
                           f"submission {sid} detail did not include source code; will retry next run")
        return item

    def defer_detail(self, sid, error):
        self.detail_rate_limits = self.detail_rate_limits + 1 if error.status == 429 else 0
        delay = error.retry_after if error.retry_after is not None else 4
        self.warn_once(("detail-http", sid),
                       f"submission {sid} detail unavailable (HTTP {error.status}); will retry next run")
        if error.blocked_by or self.detail_rate_limits >= self.detail_rate_limit_threshold or delay > MAX_RETRY_AFTER:
            self.details_paused = True
            self.warn_once("detail-pause", "pausing remaining detail requests for this run; "
                           "already fetched submissions can still be archived")
        else:
            self.detail_not_before = monotonic() + delay

    def unexpected_detail(self, sid, reason):
        self.warn_once(("detail", sid), f"unexpected detail for submission {sid} ({reason}); will retry next run")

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

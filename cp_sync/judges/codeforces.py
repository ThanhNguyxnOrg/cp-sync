import base64
import hashlib
import re
import secrets
import string
import time

from ..http import HTTPError
from ..model import (
    ProblemStatement,
    Submission,
    SyncError,
    normalize_verdict,
    timestamp,
    urlpart,
)
from ..statement import codeforces_markdown
from .base import Adapter, unique_pages


class Codeforces(Adapter):
    base_url = "https://codeforces.com"
    interval = 2.1

    def __init__(self, config, http=None):
        super().__init__(config, http)
        self.source_offsets = {}
        self.contest_statements = {}

    def api(self, method, **params):
        if not self.config.public_only:
            params["apiKey"] = self.config.secret("api_key", "CF_API_KEY")
            secret = self.config.secret("api_secret", "CF_API_SECRET")
            params["time"] = str(int(time.time()))
            prefix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(6))
            canonical = "&".join(f"{key}={value}" for key, value in sorted(params.items()))
            params["apiSig"] = prefix + hashlib.sha512(
                f"{prefix}/{method}?{canonical}#{secret}".encode()
            ).hexdigest()
        payload = self.json("/api/" + method, params=params)
        if payload.get("status") != "OK":
            raise SyncError(f"codeforces: {method} failed; check API credentials and handle")
        return payload["result"]

    def list_submissions(self):
        contests = {}
        for gym in ("false", "true"):
            contests.update({str(item["id"]): item for item in self.api("contest.list", gym=gym)})
        start, count = 1, 1000
        check = unique_pages()
        while True:
            params = {"from": start, "count": count}
            batch = self.api("user.status", handle=self.handle, **params)
            if not batch:
                return
            check(batch)
            for offset, item in enumerate(batch, start):
                date = timestamp(item["creationTimeSeconds"])
                if self.config.since and date < self.config.since:
                    return
                verdict = normalize_verdict(item.get("verdict"))
                if not self.config.allows_verdict(verdict):
                    continue
                problem = item["problem"]
                contest_id = str(item.get("contestId") or problem.get("contestId") or "")
                index = str(problem["index"])
                contest = contests.get(contest_id, {})
                if contest.get("phase", "FINISHED") != "FINISHED":
                    continue
                member_handles = {member["handle"].casefold()
                                  for member in item.get("author", {}).get("members", [])}
                if self.handle.casefold() not in member_handles:
                    continue
                sid = str(item["id"])
                if not self.config.public_only:
                    self.source_offsets[sid] = offset
                kind = "gym" if contest_id.isdigit() and int(contest_id) >= 100000 else "contest"
                base = f"{self.base}/{kind}/{urlpart(contest_id)}"
                yield Submission(
                    self.config.name, sid, f"{contest_id}-{index}", problem["name"], date,
                    item["programmingLanguage"], f"{base}/submission/{urlpart(sid)}",
                    f"{base}/problem/{urlpart(index)}",
                    contest_id=contest_id, contest_name=contest.get("name", f"Contest {contest_id}"),
                    problem_index=index, runtime=item.get("timeConsumedMillis"),
                    memory=item.get("memoryConsumedBytes"),
                    verdict=verdict,
                    problem_metadata={
                        "Difficulty": str(problem.get("rating", "")),
                        "Tags": ", ".join(problem.get("tags") or []),
                    },
                )
            if len(batch) < count:
                return
            start += len(batch)

    def source(self, submission):
        offset = self.source_offsets.get(submission.submission_id)
        if offset is None:
            return None
        batch = self.api("user.status", handle=self.handle, **{
            "from": offset, "count": 1, "includeSources": "true",
        })
        if not batch or str(batch[0].get("id")) != submission.submission_id:
            self.warn_once("source-offset", "submission history changed; deferring unmatched sources")
            return None
        item = batch[0]
        if item.get("sourceCode"):
            return item["sourceCode"]
        if item.get("sourceBase64"):
            try:
                return base64.b64decode(item["sourceBase64"], validate=True).decode("utf-8")
            except (ValueError, TypeError):
                pass
        return None

    def statement(self, submission):
        url = submission.problem_url
        if self.statements_paused:
            return None
        candidates = [url]
        batch = None
        if route := re.fullmatch(re.escape(self.base) + r"/contest/([0-9]+)/problem/([a-zA-Z0-9]+)", url):
            contest, index = route.groups()
            batch = f"{self.base}/contest/{contest}/problems"
            candidates.extend((f"{self.base}/problemset/problem/{contest}/{index}", batch))
        block = None
        for candidate in candidates:
            try:
                if candidate == batch:
                    if contest not in self.contest_statements:
                        self.contest_statements[contest] = self.page(batch)
                    page = self.contest_statements[contest].select_one(f'.problemindexholder[problemindex="{index}"]')
                    if page is None:
                        continue
                else:
                    page = self.page(candidate)
                node = page.select_one(".problem-statement")
                if node is None:
                    continue
                metadata = {}
                for key, selector in (("Time limit", ".time-limit"), ("Memory limit", ".memory-limit"),
                                      ("Input file", ".input-file:not(.input-standard)"),
                                      ("Output file", ".output-file:not(.output-standard)")):
                    if limit := node.select_one(selector):
                        label = limit.select_one(".property-title")
                        value = limit.get_text(" ", strip=True)
                        metadata[key] = value.removeprefix(label.get_text(" ", strip=True)).strip() if label else value
                if body := codeforces_markdown(str(node), candidate):
                    return ProblemStatement(body, metadata)
            except HTTPError as error:
                if error.status == 429:
                    block = error
                    break
                if error.blocked_by:
                    block = error.blocked_by
                elif error.status not in (301, 302, 303, 307, 308, 401, 403, 404):
                    raise
        if block:
            self.statements_paused = True
            self.warn_once("statements", f"{block}; deferring remaining statement requests")
        return None

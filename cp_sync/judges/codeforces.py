import base64
import hashlib
import secrets
import string
import time

from ..model import Submission, SyncError, normalize_verdict, timestamp, urlpart
from .base import Adapter, unique_pages


class Codeforces(Adapter):
    base_url = "https://codeforces.com"
    interval = 2.1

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
            if not self.config.public_only:
                params["includeSources"] = "true"
            batch = self.api("user.status", handle=self.handle, **params)
            if not batch:
                return
            check(batch)
            for item in batch:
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
                code = None if self.config.public_only else item.get("sourceCode")
                if not self.config.public_only and not code and item.get("sourceBase64"):
                    try:
                        code = base64.b64decode(item["sourceBase64"], validate=True).decode("utf-8")
                    except (ValueError, TypeError):
                        pass
                sid = str(item["id"])
                kind = "gym" if contest_id.isdigit() and int(contest_id) >= 100000 else "contest"
                base = f"{self.base}/{kind}/{urlpart(contest_id)}"
                yield Submission(
                    self.config.name, sid, f"{contest_id}-{index}", problem["name"], date,
                    item["programmingLanguage"], f"{base}/submission/{urlpart(sid)}",
                    f"{base}/problem/{urlpart(index)}",
                    contest_id=contest_id, contest_name=contest.get("name", f"Contest {contest_id}"),
                    problem_index=index, code=code, runtime=item.get("timeConsumedMillis"),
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

    def statement(self, submission):
        return self.read_statement(submission.problem_url, ".problem-statement", metadata={
            "Time limit": ".problem-statement .time-limit", "Memory limit": ".problem-statement .memory-limit",
        })

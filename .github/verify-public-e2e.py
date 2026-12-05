import hashlib
import json
import os
import shlex
import subprocess
from datetime import UTC, datetime
from pathlib import Path

STATE = ".cp-sync/state.json"
WORKSPACE = Path(os.environ["GITHUB_WORKSPACE"])
TEMP = Path(os.environ["RUNNER_TEMP"])
ACCEPTED = {
    ("aizu", "6923757"): "2022-08-27T09:49:37.816000+00:00",
    ("library-checker", "419737"): "2026-11-27T03:02:15.530656+00:00",
    ("library-checker", "421434"): "2026-12-03T19:46:56.911771+00:00",
    ("library-checker", "421713"): "2026-12-05T03:39:05.519851+00:00",
    ("yukicoder", "1204578"): "2026-12-05T00:59:33+00:00",
    ("yukicoder", "1204579"): "2026-12-05T01:10:59+00:00",
}
NON_ACCEPTED = {
    ("library-checker", "419733"): ("2026-11-27T02:46:19.230492+00:00", "wrong_answer"),
    ("library-checker", "420594"): ("2026-11-30T09:30:19.257054+00:00", "compilation_error"),
    ("yukicoder", "1204577"): ("2026-12-05T00:58:14+00:00", "wrong_answer"),
}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).rstrip("\n")


def entries(repo, revision):
    state = json.loads(git(repo, "show", f"{revision}:{STATE}"))
    return {
        (entry["judge"], entry["id"]): entry
        for archive in state["archives"].values()
        for entry in archive.values()
    }


def verify_commits(repo, start, end, expected, *, backfill=False):
    commits = git(repo, "rev-list", "--reverse", f"{start}..{end}").splitlines()
    previous = entries(repo, start) if backfill else {}
    seen = {}
    for commit in commits:
        current = entries(repo, commit)
        added = current.keys() - previous.keys()
        assert len(added) == 1 and previous.keys() <= current.keys(), commit
        submission = added.pop()
        entry = current[submission]
        submitted_at = datetime.fromisoformat(entry["submitted_at"])
        assert submitted_at.tzinfo == UTC, entry
        if submission in expected:
            assert entry["submitted_at"] == expected[submission], entry
        date = f"{int(submitted_at.timestamp())} +0000"
        raw = git(repo, "cat-file", "commit", commit).split("\n\n", 1)[0].splitlines()
        for role in ("author", "committer"):
            line = next(line for line in raw if line.startswith(f"{role} "))
            assert line.endswith(f"> {date}"), line
        path = entry["path"]
        if backfill:
            assert Path(path).stem == f"solution-{submission[1]}", path
        changed = set(git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", commit).splitlines())
        statement_path = Path(path).with_name("README.md")
        statement = str(statement_path)
        assert {STATE, path} <= changed, (commit, changed)
        assert git(repo, "show", f"{commit}:{path}").strip(), path
        body = git(repo, "show", f"{commit}:{statement}")
        assert body.strip(), statement
        for asset in map(Path, changed - {STATE, path, statement}):
            assert statement in changed and asset.parent == statement_path.parent / "images", (commit, asset)
            assert asset.relative_to(statement_path.parent).as_posix() in body, (commit, asset)
            data = subprocess.check_output(["git", "-C", repo, "show", f"{commit}:{asset}"])
            assert asset.stem == hashlib.sha256(data).hexdigest(), (commit, asset)
        seen[submission] = entry
        previous = current
    assert expected.keys() <= seen.keys(), f"Missing submissions: {expected.keys() - seen.keys()}"
    return seen


def verify_remote(repo, name):
    head = git(repo, "rev-parse", "HEAD")
    assert head == git(TEMP / f"{name}.git", "rev-parse", "main"), name
    assert not git(repo, "status", "--porcelain"), name
    return head, git(repo, "rev-list", "--max-parents=0", head)


def main():
    accepted_repo = WORKSPACE / "e2e-accepted"
    best_repo = WORKSPACE / "e2e-best"
    accepted_head = os.environ["ACCEPTED_HEAD"]
    all_head, baseline = verify_remote(accepted_repo, "accepted")
    accepted = verify_commits(accepted_repo, baseline, accepted_head, ACCEPTED)
    backfilled = verify_commits(
        accepted_repo, accepted_head, all_head,
        {submission: date for submission, (date, _) in NON_ACCEPTED.items()},
        backfill=True,
    )
    for submission in NON_ACCEPTED:
        assert Path(backfilled[submission]["path"]).stem == f"solution-{submission[1]}"
    for entry in accepted.values():
        path = entry["path"]
        assert git(accepted_repo, "rev-parse", f"{accepted_head}:{path}") == git(
            accepted_repo, "rev-parse", f"{all_head}:{path}",
        ), path

    best_head, baseline = verify_remote(best_repo, "best")
    best_expected = {submission: date for submission, date in ACCEPTED.items()
                     if submission != ("library-checker", "419737")}
    best = verify_commits(best_repo, baseline, best_head, best_expected)
    assert ("library-checker", "419737") not in best, "A slower solution was selected"
    best_problems = [Path(entry["path"]).parent for entry in best.values()]
    assert len(set(best_problems)) == len(best_problems)
    assert set(best_problems) == {Path(entry["path"]).parent for entry in accepted.values()}

    pushes = [
        shlex.split(line.split("built-in: git push ", 1)[1])
        for line in Path(os.environ["GIT_TRACE"]).read_text().splitlines()
        if "built-in: git push " in line and "--porcelain" in line
    ]
    assert pushes == [["--porcelain", "origin", "HEAD:refs/heads/main"]] * 3, pushes
    print(f"Verified {len(accepted)} Accepted, {len(backfilled)} backfilled, and {len(best)} best commits")
    print(git(accepted_repo, "log", "-3", "--format=%H %aI %cI %s"))


if __name__ == "__main__":
    main()

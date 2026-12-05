import os
import subprocess
from pathlib import Path

from .model import SyncError, timestamp


class Git:
    def __init__(self, workspace):
        self.root = Path(workspace).resolve()
        self.root = Path(self.run("rev-parse", "--show-toplevel").strip())

    def command(self, *args, env=None):
        return subprocess.run(
            ["git", "-C", str(self.root), "--literal-pathspecs", *args],
            text=True, capture_output=True, env=os.environ | (env or {}),
        )

    def run(self, *args, env=None):
        result = self.command(*args, env=env)
        if result.returncode:
            raise SyncError(f"git {args[0]} failed (exit {result.returncode})")
        return result.stdout

    def require_clean(self):
        if self.run("status", "--porcelain"):
            raise SyncError("archive workspace must be clean before writing commits")

    def path(self, value):
        path = Path(value)
        if (not path.parts or path.is_absolute() or "\\" in value or ":" in value
                or any(part.casefold() in (".git", "..") for part in path.parts)
                or any(ord(char) < 32 for char in value)):
            raise SyncError("archive paths must be relative to the repository and cannot target .git")
        probe = self.root
        for part in path.parts:
            probe = probe / part
            if probe.is_symlink():
                raise SyncError("archive paths cannot resolve through symlinks")
        return probe

    def commit(self, message, paths, date, config):
        git_date = f"@{int(timestamp(date).timestamp())} +0000"
        self.run("add", "--", *paths)
        self.run("commit", "--no-gpg-sign", "-m", message, "--", *paths, env={
            "GIT_AUTHOR_DATE": git_date,
            "GIT_COMMITTER_DATE": git_date,
            "GIT_AUTHOR_NAME": config.author_name,
            "GIT_AUTHOR_EMAIL": config.author_email,
            "GIT_COMMITTER_NAME": config.committer_name or config.author_name,
            "GIT_COMMITTER_EMAIL": config.committer_email or config.author_email,
        })

    def push(self, config=None):
        branch = self.run("symbolic-ref", "--short", "HEAD").strip()
        dest = "refs/heads/" + branch
        attempt = self.command("push", "--porcelain", "origin", f"HEAD:{dest}")
        if not attempt.returncode:
            return
        if "(non-fast-forward)" not in attempt.stdout and "(fetch first)" not in attempt.stdout:
            raise SyncError("git push failed; check repository write permissions and branch protection")
        self.run("fetch", "origin", dest)
        identity = {
            "GIT_COMMITTER_NAME": config.committer_name or config.author_name,
            "GIT_COMMITTER_EMAIL": config.committer_email or config.author_email,
        } if config else None
        rebased = self.command(
            "-c", "commit.gpgsign=false", "rebase", "--committer-date-is-author-date", "FETCH_HEAD",
            env=identity,
        )
        if rebased.returncode:
            if self.command("rev-parse", "--verify", "REBASE_HEAD").returncode == 0:
                self.run("rebase", "--abort")
            raise SyncError("archive overlaps upstream changes; rerun against a fresh checkout")
        self.run("push", "origin", f"HEAD:{dest}")

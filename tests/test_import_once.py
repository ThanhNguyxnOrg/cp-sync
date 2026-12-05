import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "import-once.ps1"
PWSH = shutil.which("pwsh")


@unittest.skipUnless(PWSH and os.name == "posix", "requires PowerShell and POSIX command fixtures")
class ImportOnceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.remote = root / "owner" / "archive.git"
        self.remote.parent.mkdir()
        self.local = root / "local"
        self.gh_log = root / "pr.json"
        commands = root / "commands"
        commands.mkdir()
        self.env = os.environ | {
            "GIT_AUTHOR_NAME": "Archive Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
            "GIT_COMMITTER_NAME": "Archive Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid",
            "GIT_TERMINAL_PROMPT": "0", "LOCALAPPDATA": str(root),
            "PATH": f"{commands}{os.pathsep}{os.environ['PATH']}", "GH_TEST_LOG": str(self.gh_log),
        }
        self.git("init", "--bare", "-b", "main", str(self.remote))
        self.git("clone", str(self.remote), str(self.local))
        self.git("commit", "--allow-empty", "-m", "Archive base", cwd=self.local)
        self.git("push", "origin", "main", cwd=self.local)
        self.base = self.git("rev-parse", "main", cwd=self.remote)

        self.executable(commands / "py", "")
        self.executable(commands / "gh", """import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    sys.exit(int(os.environ["GH_TEST_AUTH_EXIT"]))
assert args[:2] == ["pr", "create"]
Path(os.environ["GH_TEST_LOG"]).write_text(json.dumps(args))
""")
        python = root / "cp-sync" / "venv" / "Scripts" / "python.exe"
        python.parent.mkdir(parents=True)
        self.executable(python, """import os, subprocess, sys
if sys.argv[1:3] == ["-m", "cp_sync"] and "--dry-run" not in sys.argv:
    submitted = "2025-05-04T18:00:00+00:00"
    subprocess.run(["git", "commit", "--allow-empty", "-m", "Archived submission"], check=True,
                   env=os.environ | dict(GIT_AUTHOR_DATE=submitted, GIT_COMMITTER_DATE=submitted))
""")

    @staticmethod
    def executable(path, body):
        path.write_text("#!/usr/bin/env python3\n" + body)
        path.chmod(0o755)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def run_import(self, *, auth_exit=0, no_push=False):
        result = subprocess.run([
            PWSH, "-NoProfile", "-File", str(SCRIPT), "-Archive", "owner/archive",
            "-Directory", str(self.local), "-SpojHandle", "alice", "-AuthorName", "Archive Owner",
            "-AuthorEmail", "owner@example.invalid", *(["-NoPush"] if no_push else []),
        ], env=self.env | {"GH_TEST_AUTH_EXIT": str(auth_exit)}, input="y\ny\n",
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        branch = self.git("branch", "--show-current", cwd=self.local)
        self.assertRegex(branch, re.compile(r"^cp-sync/import-\d{8}-\d{6}$"))
        self.assertEqual(self.git("rev-parse", "main", cwd=self.remote), self.base)
        self.assertEqual(self.git("log", "-1", "--format=%at %ct", cwd=self.local),
                         "1746381600 1746381600")
        return branch, result.stdout

    def test_authenticated_gh_opens_pull_request_without_updating_main(self):
        branch, _ = self.run_import()
        self.assertEqual(self.git("rev-parse", branch, cwd=self.remote),
                         self.git("rev-parse", "HEAD", cwd=self.local))
        self.assertEqual(json.loads(self.gh_log.read_text())[:-1], [
            "pr", "create", "--repo", "owner/archive", "--base", "main", "--head", branch,
            "--title", "Import SPOJ/VNOJ submissions", "--body",
        ])

    def test_unauthenticated_gh_prints_compare_url(self):
        branch, stdout = self.run_import(auth_exit=1)
        self.assertIn(f"https://github.com/owner/archive/compare/main...{branch}?expand=1", stdout)
        self.assertFalse(self.gh_log.exists())

    def test_no_push_keeps_branch_local_and_prints_safe_publish_command(self):
        branch, stdout = self.run_import(no_push=True)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=self.remote),
                         "main")
        self.assertIn(f"git push -u origin {branch}", stdout)
        self.assertFalse(self.gh_log.exists())

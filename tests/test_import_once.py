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
BASH = shutil.which("bash")


class ImportOnceChecks:
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.remote = root / "owner" / "archive.git"
        self.remote.parent.mkdir()
        self.local = root / "local"
        self.gh_log = root / "pr.json"
        self.sync_log = root / "sync.jsonl"
        self.tool = root / "cp-sync"
        commands = root / "commands"
        commands.mkdir()
        self.env = os.environ | {
            "GIT_AUTHOR_NAME": "Archive Owner", "GIT_AUTHOR_EMAIL": "owner@example.invalid",
            "GIT_COMMITTER_NAME": "Archive Owner", "GIT_COMMITTER_EMAIL": "owner@example.invalid",
            "GIT_TERMINAL_PROMPT": "0", "LOCALAPPDATA": str(root),
            "PATH": f"{commands}{os.pathsep}{os.environ['PATH']}", "GH_TEST_LOG": str(self.gh_log),
            "SYNC_TEST_LOG": str(self.sync_log), "XDG_DATA_HOME": str(root),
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
        fixture = """import json, os, subprocess, sys
if sys.argv[1] == "-m":
    args = sys.argv[2:]
    if args[0] == "cp_sync":
        args = [args[0], os.path.basename(args[2]), "--dry-run" in args,
                os.environ.get("DMOJ_TOKEN") == "fixture-token"]
    with open(os.environ["SYNC_TEST_LOG"], "a") as log:
        log.write(json.dumps(args) + "\\n")
if sys.argv[1:3] == ["-m", "cp_sync"] and "--dry-run" in sys.argv:
    judge = os.path.basename(sys.argv[4]).removeprefix("import-").removesuffix(".yml")
    print(f"Would archive platforms/{judge}/test/solution.py")
    if judge == os.environ.get("SYNC_TEST_BLOCKED"):
        print(f"WARNING: {judge}: Cloudflare challenge; source downloads are paused for this run")
if sys.argv[1:3] == ["-m", "cp_sync"] and "--dry-run" not in sys.argv:
    submitted = "2025-05-04T18:00:00+00:00"
    subprocess.run(["git", "commit", "--allow-empty", "-m", "Archived submission"], check=True,
                   env=os.environ | dict(GIT_AUTHOR_DATE=submitted, GIT_COMMITTER_DATE=submitted))
"""
        self.executable(python, fixture)
        bash_python = self.tool / "venv" / "bin" / "python"
        bash_python.parent.mkdir()
        self.executable(bash_python, fixture)

    @staticmethod
    def executable(path, body):
        path.write_text("#!/usr/bin/env python3\n" + body)
        path.chmod(0o755)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def run_import(self, *, auth_exit=0, no_push=False, handles=("-SpojHandle", "alice"), token=None,
                   blocked=None, answers="y\ny\n"):
        env = self.env | {"GH_TEST_AUTH_EXIT": str(auth_exit)}
        if token is not None:
            env["DMOJ_TOKEN"] = token
        if blocked is not None:
            env["SYNC_TEST_BLOCKED"] = blocked
        result = subprocess.run(self.import_command(handles, no_push), env=env, input=answers,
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

    def test_dmoj_only_uses_token_for_preview_and_archive_without_browser(self):
        branch, stdout = self.run_import(handles=("-DmojHandle", "alice"), token="fixture-token")
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertEqual([call for call in calls if call[0] != "pip"], [
            ["cp_sync", "import-dmoj.yml", True, True],
            ["cp_sync", "import-dmoj.yml", False, True],
        ])
        config = (self.tool / "import-dmoj.yml").read_text()
        self.assertIn("statement_image_limit: 0", config)
        self.assertIn("  dmoj:\n    handle: 'alice'\n    mode: best", config)
        self.assertNotIn("browser_", config)
        self.assertNotIn("fixture-token", config + stdout)
        self.assertEqual(json.loads(self.gh_log.read_text())[:-1], [
            "pr", "create", "--repo", "owner/archive", "--base", "main", "--head", branch,
            "--title", "Import competitive programming submissions", "--body",
        ])

    def test_dmoj_runs_alongside_browser_judges(self):
        self.run_import(
            no_push=True, handles=("-SpojHandle", "alice", "-VnojHandle", "bob", "-DmojHandle", "chris"),
            token="fixture-token",
        )
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertEqual([call[-1] for call in calls if call[0] == "cp_sync.browser"], [
            "https://www.spoj.com/login/", "https://oj.vnoi.info/accounts/login/",
        ])
        self.assertEqual([call[1:3] for call in calls if call[0] == "cp_sync"], [
            ["import-spoj.yml", True], ["import-vnoj.yml", True], ["import-dmoj.yml", True],
            ["import-spoj.yml", False], ["import-vnoj.yml", False], ["import-dmoj.yml", False],
        ])

    def test_challenged_judge_is_not_retried_after_preview(self):
        self.run_import(
            no_push=True, handles=("-SpojHandle", "alice", "-VnojHandle", "bob"), blocked="spoj",
        )
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertEqual([call[1:3] for call in calls if call[0] == "cp_sync"], [
            ["import-spoj.yml", True], ["import-vnoj.yml", True], ["import-vnoj.yml", False],
        ])

    def test_reinstalls_cp_sync_so_a_stale_install_is_replaced(self):
        self.run_import(no_push=True)
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        installs = [call for call in calls if call[:2] == ["pip", "install"]
                    and any(arg.startswith(("cp-sync @ ", "cp-sync[browser] @ ")) for arg in call)]
        self.assertEqual(len(installs), 2)
        self.assertIn("--upgrade", installs[0])
        self.assertNotIn("--no-deps", installs[0])
        self.assertIn("--force-reinstall", installs[1])
        self.assertIn("--no-deps", installs[1])

    def test_installed_browser_uses_its_own_profile_without_downloading_chromium(self):
        self.run_import(handles=("-SpojHandle", "alice", "-Browser", "chrome"), no_push=True)
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertNotIn(["playwright", "install", "chromium"], calls)
        self.assertIn(
            ["cp_sync.browser", str(self.tool / "profiles" / "spoj-chrome"), "https://www.spoj.com/login/",
             "--channel", "chrome"],
            calls,
        )
        self.assertIn("browser_channel: 'chrome'", (self.tool / "import-spoj.yml").read_text())

    def test_attached_browser_skips_profile_sign_in_and_chromium(self):
        self.run_import(handles=("-SpojHandle", "alice", "-CdpUrl", "http://127.0.0.1:9222"), no_push=True,
                        answers="\ny\n")
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertNotIn(["playwright", "install", "chromium"], calls)
        self.assertFalse(any(call[:1] == ["cp_sync.browser"] for call in calls))
        config = (self.tool / "import-spoj.yml").read_text()
        self.assertIn("browser_cdp_url: 'http://127.0.0.1:9222'", config)
        self.assertNotIn("browser_profile", config)

    def test_dmoj_explicit_browser_uses_profile_and_token(self):
        self.run_import(handles=("-DmojHandle", "alice", "-Browser", "chrome"), no_push=True,
                        token="fixture-token")
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertTrue(any(call[0] == "pip" and any(arg.startswith("cp-sync[browser] @ ") for arg in call)
                            for call in calls))
        self.assertNotIn(["playwright", "install", "chromium"], calls)
        self.assertIn(
            ["cp_sync.browser", str(self.tool / "profiles" / "dmoj-chrome"),
             "https://dmoj.ca/accounts/login/", "--channel", "chrome"], calls,
        )
        self.assertEqual([call[-1] for call in calls if call[0] == "cp_sync"], [True, True])
        self.assertIn("browser_channel: 'chrome'", (self.tool / "import-dmoj.yml").read_text())

    def test_dmoj_explicit_cdp_prompts_sign_in_and_keeps_token(self):
        _, stdout = self.run_import(handles=("-DmojHandle", "alice", "-CdpUrl", "http://127.0.0.1:9222"),
                                    no_push=True, token="fixture-token", answers="\ny\n")
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertTrue(any(call[0] == "pip" and any(arg.startswith("cp-sync[browser] @ ") for arg in call)
                            for call in calls))
        self.assertFalse(any(call[0] in {"playwright", "cp_sync.browser"} for call in calls))
        self.assertEqual([call[-1] for call in calls if call[0] == "cp_sync"], [True, True])
        self.assertIn("Open https://dmoj.ca/accounts/login/", stdout)
        config = (self.tool / "import-dmoj.yml").read_text()
        self.assertIn("browser_cdp_url: 'http://127.0.0.1:9222'", config)
        self.assertNotIn("browser_profile", config)


@unittest.skipUnless(PWSH and os.name == "posix", "requires PowerShell and POSIX command fixtures")
class ImportOnceTests(ImportOnceChecks, unittest.TestCase):
    def import_command(self, handles, no_push):
        return [
            PWSH, "-NoProfile", "-File", str(SCRIPT), "-Archive", "owner/archive",
            "-Directory", str(self.local), *handles, "-AuthorName", "Archive Owner",
            "-AuthorEmail", "owner@example.invalid", *(["-NoPush"] if no_push else []),
        ]


@unittest.skipUnless(BASH and os.name == "posix", "requires Bash and POSIX command fixtures")
class BashImportOnceTests(ImportOnceChecks, unittest.TestCase):
    def import_command(self, handles, no_push):
        names = {
            "-SpojHandle": "--spoj-handle", "-VnojHandle": "--vnoj-handle", "-DmojHandle": "--dmoj-handle",
            "-Browser": "--browser", "-CdpUrl": "--cdp-url",
        }
        return [
            BASH, str(SCRIPT.with_suffix(".sh")), "--archive", "owner/archive", "--directory", str(self.local),
            *(names.get(handle, handle) for handle in handles), "--author-name", "Archive Owner",
            "--author-email", "owner@example.invalid", *(["--no-push"] if no_push else []),
        ]

    def test_prompted_token_is_used_without_echoing_or_saving_it(self):
        _, stdout = self.run_import(
            handles=("-DmojHandle", "alice"), no_push=True, answers="fixture-token\ny\n",
        )
        calls = [json.loads(line) for line in self.sync_log.read_text().splitlines()]
        self.assertEqual([call[-1] for call in calls if call[0] == "cp_sync"], [True, True])
        self.assertNotIn("fixture-token", stdout + (self.tool / "import-dmoj.yml").read_text())

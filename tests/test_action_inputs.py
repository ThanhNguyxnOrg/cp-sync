import os
import re
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import yaml

from cp_sync.config import ACTION_CREDENTIALS, JUDGES, load
from cp_sync.model import SyncError

ROOT = Path(__file__).resolve().parents[1]


class ActionInputsTests(unittest.TestCase):
    def test_workflow_actor_identity_and_explicit_author_overrides(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp), patch.dict(os.environ, {
            "GITHUB_ACTOR": "archive-owner", "GITHUB_ACTOR_ID": "42", "CP_SYNC_INPUT_AIZU_HANDLE": "fixture",
        }, clear=True):
            settings = load(None, action_inputs=True)
            self.assertEqual((settings.author_name, settings.author_email),
                             ("archive-owner", "42+archive-owner@users.noreply.github.com"))
            Path("cp-sync.yml").write_text("author_name: Archive Owner\n")
            self.assertEqual(load(None, action_inputs=True).author_name, "Archive Owner")
            os.environ["CP_SYNC_INPUT_COMMIT_AUTHOR_NAME"] = "Override Name"
            os.environ["CP_SYNC_INPUT_COMMIT_AUTHOR_EMAIL"] = "override@example.invalid"
            settings = load(None, action_inputs=True)
            self.assertEqual((settings.author_name, settings.author_email),
                             ("Override Name", "override@example.invalid"))

    def test_all_judges_can_run_without_yaml(self):
        variables = {
            "CP_SYNC_INPUT_" + name.upper().replace("-", "_") + "_HANDLE": "  fixture  "
            for name in JUDGES
        }
        variables.update({
            "CP_SYNC_INPUT_LEETCODE_SESSION": "fixture-session",
            "CP_SYNC_INPUT_LEETCODE_CSRF_TOKEN": "fixture-token",
        })
        with tempfile.TemporaryDirectory() as temp, chdir(temp), patch.dict(os.environ, variables, clear=True):
            settings = load(None, action_inputs=True)
            self.assertEqual([judge.name for judge in settings.judges], list(JUDGES))
            self.assertTrue(all(judge.handle == "fixture" for judge in settings.judges))
            self.assertTrue(all(judge.mode == "best" for judge in settings.judges))
            self.assertTrue(all(judge.verdicts == ("accepted",) and judge.write_statement
                                and not judge.solution_header for judge in settings.judges))
            leetcode = settings.judges[0]
            self.assertEqual(leetcode.secret("session", "LEETCODE_SESSION"), "fixture-session")
            self.assertEqual(leetcode.secret("csrf", "LEETCODE_CSRF_TOKEN"), "fixture-token")
            self.assertNotIn("fixture-session", repr(settings))
            self.assertEqual(next(j.timezone for j in settings.judges if j.name == "timus"), "Asia/Yekaterinburg")
            self.assertFalse(Path("cp-sync.yml").exists())

    def test_inputs_merge_with_auto_discovered_yaml(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            Path("cp-sync.yml").write_text("""defaults:
  max_submissions: 8
judges:
  leetcode:
    enabled: false
    handle_env: OLD_HANDLE
    mode: best
    credentials:
      session: CUSTOM_SESSION
      csrf: CUSTOM_CSRF
  codeforces:
    handle: yaml-user
    mode: latest
  aizu:
    enabled: false
""")
            with patch.dict(os.environ, {
                "CP_SYNC_INPUT_LEETCODE_HANDLE": "input-user",
                "CP_SYNC_INPUT_LEETCODE_SESSION": "input-session",
                "CP_SYNC_INPUT_LEETCODE_CSRF_TOKEN": "",
                "CP_SYNC_INPUT_CODEFORCES_HANDLE": "",
                "CUSTOM_CSRF": "yaml-token",
                "CP_SYNC_INPUT_MODE": "all-accepted",
                "CP_SYNC_INPUT_PATH_TEMPLATE": "archive/{judge}/{file}",
                "CP_SYNC_INPUT_VERDICTS": "AC,Wrong Answer",
                "CP_SYNC_INPUT_STATEMENTS": "false",
                "CP_SYNC_INPUT_SOLUTION_HEADER": "true",
            }, clear=True):
                leetcode, codeforces = load(None, action_inputs=True).judges
                self.assertEqual(leetcode.handle, "input-user")
                self.assertEqual(leetcode.handle_env, "")
                self.assertEqual(leetcode.secret("session", "LEETCODE_SESSION"), "input-session")
                self.assertEqual(leetcode.secret("csrf", "LEETCODE_CSRF_TOKEN"), "yaml-token")
                self.assertEqual(codeforces.handle, "yaml-user")
                for judge in (leetcode, codeforces):
                    self.assertEqual(judge.mode, "all-accepted")
                    self.assertEqual(judge.path_template, "archive/{judge}/{file}")
                    self.assertEqual(judge.max_submissions, 8)
                    self.assertEqual(judge.verdicts, ("accepted", "wrong_answer"))
                    self.assertFalse(judge.write_statement)
                    self.assertTrue(judge.solution_header)

    def test_explicit_missing_file_errors_and_empty_handles_do_not_enable_judges(self):
        with tempfile.TemporaryDirectory() as temp, chdir(temp), patch.dict(os.environ, {
            "CP_SYNC_INPUT_LEETCODE_HANDLE": " ",
            "CP_SYNC_INPUT_LEETCODE_SESSION": "fixture",
        }, clear=True):
            with self.assertRaisesRegex(SyncError, "unable to read YAML"):
                load(Path("missing.yml"), action_inputs=True)
            with self.assertRaisesRegex(SyncError, "set at least one judge handle"):
                load(None, action_inputs=True)
            with self.assertRaisesRegex(SyncError, "unable to read YAML"):
                load(None)

    def test_workflow_and_readme_wire_all_action_inputs(self):
        metadata = yaml.safe_load((ROOT / "action.yml").read_text())
        step = metadata["runs"]["steps"][-1]
        workflow = (ROOT / "examples/sync.yml").read_text()
        quick_start = yaml.safe_load(workflow)["jobs"]["sync"]["steps"][-1]
        full_workflow = yaml.safe_load((ROOT / "examples/sync-all-judges.yml").read_text())
        full_action = full_workflow["jobs"]["sync"]["steps"][-1]
        examples = full_action["with"]
        guide = (ROOT / "docs/judges.md").read_text()
        readme = (ROOT / "README.md").read_text()
        self.assertEqual(re.search(r"```yaml\n(.*?)```", readme, re.S)[1], workflow)
        self.assertNotIn("config", examples)
        for field in ("name", "email"):
            name = f"commit-author-{field}"
            self.assertIn(name, metadata["inputs"])
            self.assertEqual(step["env"][f"CP_SYNC_INPUT_COMMIT_AUTHOR_{field.upper()}"], "${{ inputs." + name + " }}")
        for action in (quick_start, full_action):
            self.assertEqual(action["uses"], "ThanhNguyxnOrg/cp-sync@v1.0.1")
            self.assertEqual(action["name"], "Competitive Programming Sync")
        quick_inputs = {f"{judge}-{suffix}" for judge in ("leetcode", "codeforces")
                        for suffix in ("handle", *ACTION_CREDENTIALS[judge].values())}
        self.assertEqual(quick_start["with"], {name: examples[name] for name in quick_inputs})
        for judge in JUDGES:
            extras = ACTION_CREDENTIALS.get(judge, {}).values()
            for suffix, namespace in [("handle", "vars"), *((suffix, "secrets") for suffix in extras)]:
                name = f"{judge}-{suffix}"
                self.assertIn(name, metadata["inputs"])
                self.assertEqual(step["env"]["CP_SYNC_INPUT_" + name.upper().replace("-", "_")],
                                 "${{ inputs." + name + " }}")
                variable = re.fullmatch(r"\$\{\{ " + namespace + r"\.([A-Z_]+) \}\}", examples[name])[1]
                self.assertIn(f"`{variable}`", guide)
                self.assertIn(f"`{name}` → `{namespace}.{variable}`", readme)

    def test_migration_config_works_with_empty_action_inputs(self):
        workflow = yaml.safe_load((ROOT / "examples/competitive-programming.sync.yml").read_text())
        action = workflow["jobs"]["archive"]["steps"][-1]
        self.assertEqual(action["with"]["config"], "cp-sync.yml")
        with patch.dict(os.environ, {
            "LEETCODE_HANDLE": "legacy-lc", "CF_HANDLE": "legacy-cf", "HR_USERNAME": "legacy-hr",
            "LEETCODE_SESSION": "legacy-session", "CP_SYNC_INPUT_LEETCODE_SESSION": "",
        }, clear=True):
            leetcode, codeforces, hackerrank = load(
                ROOT / "examples/competitive-programming.cp-sync.yml", action_inputs=True
            ).judges
            self.assertEqual([j.handle for j in (leetcode, codeforces, hackerrank)],
                             ["legacy-lc", "legacy-cf", "legacy-hr"])
            self.assertEqual(leetcode.secret("session", "LEETCODE_SESSION"), "legacy-session")
            self.assertEqual(leetcode.legacy_commit_prefix, "[LeetCode Archive Sync]")
            self.assertEqual(leetcode.mode, "latest-per-language")
            self.assertEqual((codeforces.mode, hackerrank.mode), ("all-accepted", "all-accepted"))
            self.assertEqual(hackerrank.contests, ["projecteuler"])

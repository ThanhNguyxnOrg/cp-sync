import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .model import SyncError, timestamp

JUDGES = (
    "leetcode", "codeforces", "atcoder", "hackerrank", "dmoj", "vnoj", "cses",
    "aizu", "library-checker", "yukicoder", "kattis", "timus", "spoj", "codechef",
)
MODES = ("best", "latest", "all-accepted", "latest-per-language")
DEFAULT_MESSAGE = "[{judge}] {problem_name} ({submission_id})"


def keys(data, allowed, label):
    if not isinstance(data, dict):
        raise SyncError(f"{label} must be a mapping")
    for key in data:
        if key not in allowed:
            raise SyncError(f"unknown setting in {label}: {key}")


@dataclass
class JudgeConfig:
    name: str
    enabled: bool = True
    handle: str = ""
    handle_env: str = ""
    mode: str = "all-accepted"
    languages: list[str] = field(default_factory=list)
    since: object = None
    max_submissions: int = 0
    path_template: str = ""
    commit_message: str = DEFAULT_MESSAGE
    write_statement: bool = False
    base_url: str = ""
    credentials: dict[str, str] = field(default_factory=dict)
    contests: list[str] = field(default_factory=list)
    timezone: str = "UTC"
    legacy_commit_prefix: str = ""
    public_only: bool = False

    def secret(self, key, default, optional=False):
        name = self.credentials.get(key, default)
        value = os.environ.get(name)
        if not value and not optional:
            raise SyncError(f"{self.name}: set environment variable {name}")
        return value


@dataclass
class Config:
    judges: list[JudgeConfig]
    author_name: str = "cp-sync[bot]"
    author_email: str = "cp-sync@users.noreply.github.com"
    committer_name: str = ""
    committer_email: str = ""
    state_file: str = ".cp-sync/state.json"
    stats_readme: str = ""
    dry_run: bool = False


def load(path: Path):
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise SyncError("unable to read YAML configuration") from error
    keys(raw, set(Config.__dataclass_fields__) | {"defaults"}, "config")
    defaults = raw.pop("defaults", {})
    keys(
        defaults,
        {"mode", "languages", "since", "max_submissions", "path_template",
         "commit_message", "write_statement"},
        "defaults",
    )
    judge_map = raw.pop("judges", {})
    keys(judge_map, JUDGES, "judges")
    judges = []
    for name, options in judge_map.items():
        keys(options, JudgeConfig.__dataclass_fields__.keys() - {"name"}, name)
        judge = JudgeConfig(name, **(defaults | options))
        for field_name in ("enabled", "write_statement", "public_only"):
            if type(getattr(judge, field_name)) is not bool:
                raise SyncError(f"{name}.{field_name} must be a boolean")
        if not judge.enabled:
            continue
        if judge.public_only and name != "codeforces":
            raise SyncError("public_only is supported only for Codeforces")
        for field_name in (
            "handle", "handle_env", "path_template", "commit_message", "base_url", "mode", "timezone",
            "legacy_commit_prefix",
        ):
            if not isinstance(getattr(judge, field_name), str):
                raise SyncError(f"{name}.{field_name} must be a string")
        if judge.handle_env:
            if judge.handle or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", judge.handle_env):
                raise SyncError(f"{name}.handle_env must be a variable name and cannot accompany handle")
            judge.handle = os.environ.get(judge.handle_env, "")
        if not judge.handle.strip():
            raise SyncError(f"{name}.handle is required")
        if judge.legacy_commit_prefix and (
            name != "leetcode" or judge.mode not in ("latest", "latest-per-language")
        ):
            raise SyncError("legacy_commit_prefix requires leetcode in a latest mode")
        if judge.mode not in MODES:
            raise SyncError(f"{name}.mode must be one of {', '.join(MODES)}")
        if type(judge.max_submissions) is not int or judge.max_submissions < 0:
            raise SyncError(f"{name}.max_submissions must be a nonnegative integer")
        for field_name in ("languages", "contests"):
            values = getattr(judge, field_name)
            if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
                raise SyncError(f"{name}.{field_name} must be a list of strings")
        if not isinstance(judge.credentials, dict) or any(
            not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", value)
            for value in judge.credentials.values()
        ):
            raise SyncError(f"{name}.credentials must map keys to environment variable names")
        if judge.since is not None:
            try:
                judge.since = timestamp(judge.since)
            except (ValueError, OSError, OverflowError) as error:
                raise SyncError(f"{name}.since must be an ISO date or Unix timestamp") from error
        judges.append(judge)
    if not judges:
        raise SyncError("configure at least one enabled judge")
    config = Config(judges, **raw)
    if type(config.dry_run) is not bool:
        raise SyncError("dry_run must be a boolean")
    if any(not isinstance(getattr(config, key), str) for key in (
        "author_name", "author_email", "committer_name", "committer_email", "state_file",
        "stats_readme",
    )):
        raise SyncError("Git identities and state/stats paths must be strings")
    return config

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import yaml

from .model import SyncError, normalize_verdict, timestamp

JUDGES = (
    "leetcode", "codeforces", "atcoder", "hackerrank", "dmoj", "vnoj", "cses",
    "aizu", "library-checker", "yukicoder", "kattis", "timus", "spoj", "codechef", "kilonova",
)
MODES = ("best", "best-per-language", "latest", "all-accepted", "latest-per-language")
DEFAULT_MESSAGE = "{summary}"
ACTION_CREDENTIALS = {
    "leetcode": {"session": "session", "csrf": "csrf-token"},
    "codeforces": {"api_key": "api-key", "api_secret": "api-secret"},
    "hackerrank": {"cookie": "cookie"},
    "dmoj": {"token": "token", "cookie": "cookie"},
    "vnoj": {"cookie": "cookie"},
    "cses": {"cookie": "cookie"},
    "kattis": {"token": "token", "password": "password", "cookie": "cookie"},
    "timus": {"judge_id": "judge-id", "password": "password"},
    "spoj": {"cookie": "cookie", "password": "password"},
    "codechef": {"cookie": "cookie"},
    "kilonova": {"session": "session"},
}
JUDGE_TIMEZONES = {"timus": "Asia/Yekaterinburg", "codechef": "Asia/Kolkata"}
BROWSER_CHANNELS = ("chrome", "chrome-beta", "msedge", "msedge-beta")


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
    mode: str = "best"
    languages: list[str] = field(default_factory=list)
    since: object = None
    max_submissions: int = 0
    detail_budget_seconds: int = 1800
    path_template: str = ""
    commit_message: str = DEFAULT_MESSAGE
    write_statement: bool = True
    solution_header: bool = False
    base_url: str = ""
    credentials: dict[str, str] = field(default_factory=dict)
    contests: list[str] = field(default_factory=list)
    timezone: str | None = None
    legacy_commit_prefix: str = ""
    public_only: bool = False
    verdicts: tuple[str, ...] = ("accepted",)
    browser_profile: str = ""
    browser_headless: bool = True
    browser_channel: str = ""
    browser_cdp_url: str = ""

    def __post_init__(self):
        if self.timezone is None:
            self.timezone = JUDGE_TIMEZONES.get(self.name, "UTC")

    def allows_verdict(self, verdict):
        return bool(verdict) and ("all" in self.verdicts or verdict in self.verdicts)

    @property
    def accepted_only(self):
        return self.verdicts == ("accepted",)

    @property
    def archive_handle(self):
        if self.name != "timus":
            return self.handle
        match = re.fullmatch(r"([0-9]+)(?:[A-Za-z]{2})?", self.handle.strip())
        return match[1] if match else ""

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
    fail_on_judge_error: bool = False
    migrate_layout: bool = False
    migration_statement_limit: int = 25
    migration_match_limit: int = 600
    migration_refresh_from: str = ""
    statement_image_limit: int | Literal["unlimited"] = 100


def action_env(name):
    return "CP_SYNC_INPUT_" + name.upper().replace("-", "_")


def merge_action_inputs(judge_map):
    overrides = {
        field: value for field in ("mode", "path_template", "verdicts")
        if (value := os.environ.get(action_env(field), "").strip())
    }
    for name, target in (("statements", "write_statement"), ("solution_header", "solution_header")):
        value = os.environ.get(action_env(name), "").strip()
        if value:
            if value not in ("true", "false"):
                raise SyncError(f"{name.replace('_', '-')} must be true or false")
            overrides[target] = value == "true"
    for name in JUDGES:
        handle = os.environ.get(action_env(f"{name}-handle"), "").strip()
        if name not in judge_map:
            if not handle:
                continue
            judge_map[name] = {}
        options = judge_map[name]
        keys(options, JudgeConfig.__dataclass_fields__.keys() - {"name"}, name)
        if handle:
            options.update(handle=handle, enabled=True)
            options.pop("handle_env", None)
        credentials = {
            key: variable for key, suffix in ACTION_CREDENTIALS.get(name, {}).items()
            if os.environ.get(variable := action_env(f"{name}-{suffix}"))
        }
        if credentials:
            current = options.get("credentials", {})
            if not isinstance(current, dict):
                raise SyncError(f"{name}.credentials must map keys to environment variable names")
            options["credentials"] = current | credentials
        options.update(overrides)


def load(path: Path | None, *, action_inputs=False):
    source = path or Path("cp-sync.yml")
    try:
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        if path is not None or not action_inputs:
            raise SyncError("unable to read YAML configuration") from error
        raw = {}
    except (OSError, yaml.YAMLError) as error:
        raise SyncError("unable to read YAML configuration") from error
    if raw is None:
        raw = {}
    keys(raw, set(Config.__dataclass_fields__) | {"defaults"}, "config")
    if action_inputs:
        if limit := os.environ.get(action_env("statement-image-limit"), "").strip():
            try:
                raw["statement_image_limit"] = int(limit) if re.fullmatch(r"[0-9]+", limit) else limit
            except ValueError:
                raise SyncError("statement_image_limit must be a nonnegative integer or unlimited") from None
        actor = os.environ.get("GITHUB_ACTOR", "").strip()
        actor_id = os.environ.get("GITHUB_ACTOR_ID", "").strip()
        if actor:
            raw.setdefault("author_name", actor)
            address = f"{actor_id}+{actor}" if actor_id else actor
            raw.setdefault("author_email", f"{address}@users.noreply.github.com")
        for author_field in ("name", "email"):
            if override := os.environ.get(action_env(f"commit-author-{author_field}"), "").strip():
                raw[f"author_{author_field}"] = override
    defaults = raw.pop("defaults", {})
    keys(
        defaults,
        {"mode", "languages", "since", "max_submissions", "path_template", "verdicts",
         "commit_message", "write_statement", "solution_header"},
        "defaults",
    )
    judge_map = raw.pop("judges", {})
    keys(judge_map, JUDGES, "judges")
    if action_inputs:
        merge_action_inputs(judge_map)
    judges = []
    for name, options in judge_map.items():
        keys(options, JudgeConfig.__dataclass_fields__.keys() - {"name"}, name)
        judge = JudgeConfig(name, **(defaults | options))
        for field_name in ("enabled", "write_statement", "solution_header", "public_only", "browser_headless"):
            if type(getattr(judge, field_name)) is not bool:
                raise SyncError(f"{name}.{field_name} must be a boolean")
        if not judge.enabled:
            continue
        if judge.public_only and name != "codeforces":
            raise SyncError("public_only is supported only for Codeforces")
        for field_name in (
            "handle", "handle_env", "path_template", "commit_message", "base_url", "mode", "timezone",
            "legacy_commit_prefix", "browser_profile", "browser_channel", "browser_cdp_url",
        ):
            if not isinstance(getattr(judge, field_name), str):
                raise SyncError(f"{name}.{field_name} must be a string")
        if judge.handle_env:
            if judge.handle or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", judge.handle_env):
                raise SyncError(f"{name}.handle_env must be a variable name and cannot accompany handle")
            judge.handle = os.environ.get(judge.handle_env, "")
        if not judge.handle.strip():
            raise SyncError(f"{name}.handle is required")
        if judge.browser_profile and name not in ("spoj", "vnoj", "dmoj"):
            raise SyncError("browser_profile is supported only for SPOJ, VNOJ and DMOJ")
        if judge.browser_cdp_url:
            if name not in ("spoj", "vnoj", "dmoj"):
                raise SyncError("browser_cdp_url is supported only for SPOJ, VNOJ and DMOJ")
            if judge.browser_profile or judge.browser_channel:
                raise SyncError("browser_cdp_url cannot be combined with browser_profile or browser_channel")
            cdp = urlsplit(judge.browser_cdp_url)
            if cdp.scheme not in ("http", "ws") or cdp.hostname not in ("127.0.0.1", "localhost", "::1"):
                raise SyncError("browser_cdp_url must be a local http:// or ws:// address such as http://127.0.0.1:9222")
        if judge.browser_channel:
            if not judge.browser_profile:
                raise SyncError("browser_channel requires browser_profile")
            if judge.browser_channel not in BROWSER_CHANNELS:
                raise SyncError(f"browser_channel must be one of {', '.join(BROWSER_CHANNELS)}")
        if judge.legacy_commit_prefix and (
            name != "leetcode" or judge.mode not in ("latest", "latest-per-language")
        ):
            raise SyncError("legacy_commit_prefix requires leetcode in a latest mode")
        if judge.mode not in MODES:
            raise SyncError(f"{name}.mode must be one of {', '.join(MODES)}")
        verdicts = judge.verdicts.split(",") if isinstance(judge.verdicts, str) else judge.verdicts
        if (not isinstance(verdicts, (list, tuple)) or not verdicts
                or any(not isinstance(value, str) or not normalize_verdict(value) for value in verdicts)):
            raise SyncError(f"{name}.verdicts must be all or a nonempty list of verdict names")
        judge.verdicts = tuple(dict.fromkeys(normalize_verdict(value) for value in verdicts))
        if "all" in judge.verdicts and len(judge.verdicts) > 1:
            raise SyncError(f"{name}.verdicts: use all by itself")
        if type(judge.max_submissions) is not int or judge.max_submissions < 0:
            raise SyncError(f"{name}.max_submissions must be a nonnegative integer")
        if "detail_budget_seconds" in options and name != "hackerrank":
            raise SyncError("detail_budget_seconds is supported only for HackerRank")
        if type(judge.detail_budget_seconds) is not int or judge.detail_budget_seconds <= 0:
            raise SyncError(f"{name}.detail_budget_seconds must be a positive integer")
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
        if action_inputs:
            raise SyncError("set at least one judge handle input or configure an enabled judge in YAML")
        raise SyncError("configure at least one enabled judge")
    config = Config(judges, **raw)
    for key in ("dry_run", "fail_on_judge_error", "migrate_layout"):
        if type(getattr(config, key)) is not bool:
            raise SyncError(f"{key} must be a boolean")
    for key in ("migration_statement_limit", "migration_match_limit"):
        if type(getattr(config, key)) is not int or getattr(config, key) < 0:
            raise SyncError(f"{key} must be a nonnegative integer")
    limit = config.statement_image_limit
    if limit != "unlimited" and (type(limit) is not int or limit < 0):
        raise SyncError("statement_image_limit must be a nonnegative integer or unlimited")
    if not isinstance(config.migration_refresh_from, str) or (
            config.migration_refresh_from and not re.fullmatch(r"[0-9a-f]{40}", config.migration_refresh_from)):
        raise SyncError("migration_refresh_from must be a full Git commit SHA")
    if any(not isinstance(getattr(config, key), str) for key in (
        "author_name", "author_email", "committer_name", "committer_email", "state_file",
        "stats_readme",
    )):
        raise SyncError("Git identities and state/stats paths must be strings")
    return config

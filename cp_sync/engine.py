import json
import re
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from string import Formatter
from time import monotonic

from .browser import browser_http
from .files import normalize_newlines, write_text
from .images import StatementImages
from .judges import ADAPTERS
from .model import JudgeSyncError, SyncError, language, number, slug, timestamp
from .presentation import render_statement, solution_text, submission_summary

LEETCODE_TEMPLATE = "platforms/leetcode/{problem_index}-{problem_slug}/{file}"
CODEFORCES_TEMPLATE = "platforms/codeforces/contests/{contest_folder}/{problem_folder}/{file}"
HACKERRANK_TEMPLATE = "platforms/hackerrank/{contest_id}/{problem_id}/{file}"
DEFAULT_TEMPLATE = "platforms/{judge}/{problem_folder}/{file}"
STATS_START = "<!-- cp-sync:stats:start -->"
STATS_END = "<!-- cp-sync:stats:end -->"
JUDGE_ERRORS = (SyncError, KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError)


def render(template, fields):
    try:
        for _, field, spec, conversion in Formatter().parse(template):
            if field is not None and (field not in fields or spec or conversion):
                raise ValueError
        return template.format_map(fields)
    except (ValueError, KeyError):
        raise SyncError("invalid template; use only documented placeholders") from None


def file_fields(submission, judge):
    fields = submission.fields(judge.mode, judge.archive_handle)
    if judge.name == "leetcode":
        fields["problem_slug"] = re.sub(
            r"[^a-zA-Z0-9_-]", "", re.sub(r"\s", "-", submission.problem_name.lower())
        ) or fields["problem_id"]
        fields["problem_index"] = fields["problem_index"] or fields["problem_id"]
    if judge.name == "codeforces":
        def old_slug(text):
            return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:70].strip("-") or "unknown"

        fields["contest_folder"] = f"{fields['contest_id']}-{old_slug(submission.contest_name)}"
        fields["problem_folder"] = f"{fields['problem_index'] or 'X'}-{old_slug(submission.problem_name)}"
    else:
        fields["contest_folder"] = fields["contest_id"]
        fields["problem_folder"] = fields["problem_id"]
    stem = "solution" if judge.mode == "best" else f"solution-{fields['submission_id']}"
    fields["file"] = f"{stem}.{fields['ext']}"
    return fields


def solution_path(fields, judge):
    template = judge.path_template
    if not template:
        template = {
            "leetcode": LEETCODE_TEMPLATE,
            "codeforces": CODEFORCES_TEMPLATE,
            "hackerrank": HACKERRANK_TEMPLATE,
        }.get(judge.name, DEFAULT_TEMPLATE)
    path = Path(render(template, fields))
    if fields["verdict"] != "accepted" and judge.path_template:
        path = path.with_name(f"{path.stem}-{fields['verdict']}{path.suffix}")
    return path.as_posix()


def rank(submission, mode):
    sid = submission.submission_id
    tie = [submission.submitted_at.timestamp(), int(sid) if sid.isdigit() else -1, sid]
    if mode not in ("best", "best-per-language"):
        return tie
    score, runtime, memory = map(number, (submission.score, submission.runtime, submission.memory))
    return [score if score is not None else -1,
            -runtime if runtime is not None else -1e100,
            -memory if memory is not None else -1e100, *tie]


def selection_rank(stored, mode, submitted_at=None, *, is_text=False):
    date, sid, label = stored[-3:]
    if submitted_at:
        date = timestamp(submitted_at).timestamp()
    if mode in ("best", "best-per-language"):
        return (mode == "best" and not is_text, *stored[1:3], -date, -sid, label)
    return (date, sid, label)


def candidate_rank(item, mode):
    return selection_rank(rank(item, mode), mode, is_text=language(item.language)[0] == "text")


def text_rank_override(item, path):
    is_text = language(item.language)[0] == "text"
    return {"is_text": is_text} if is_text != (Path(path).suffix.casefold() == ".txt") else {}


def entry_is_text(entry):
    return entry.get("is_text", Path(entry["path"]).suffix.casefold() == ".txt")


def verified_text_answer(path, item, adapter):
    if item is None or language(item.language)[0] != "text" or path.suffix.casefold() != ".txt":
        return False
    try:
        if not path.is_file():
            return False
        if not item.code:
            item = (adapter.details(item) if hasattr(adapter, "details")
                    else replace(item, code=adapter.source(item)))
        return bool(item.code and item.code.strip()
                    and path.read_text(encoding="utf-8") == normalize_newlines(solution_text(item, False)))
    except JUDGE_ERRORS + (OSError,):
        return False


def group(submission, mode):
    if mode == "all-accepted":
        return submission.submission_id
    parts = [submission.problem_id]
    if submission.judge == "hackerrank":
        parts.insert(0, submission.contest_id)
    if mode in ("best-per-language", "latest-per-language"):
        parts.append(language(submission.language)[0])
    if submission.verdict != "accepted":
        parts.append(submission.verdict)
    return json.dumps(parts, separators=(",", ":"))


def select(submissions, judge, entries, existing_ids):
    groups = {}
    filters = {value.casefold() for value in judge.languages}
    best = judge.mode in ("best", "best-per-language")
    for item in submissions:
        if not judge.allows_verdict(item.verdict) or (best and item.verdict != "accepted"):
            continue
        lang, ext = language(item.language)
        if filters and not filters.intersection((lang, ext, item.language.casefold())):
            continue
        if judge.since and item.submitted_at < judge.since:
            continue
        slot = group(item, judge.mode)
        quality = candidate_rank(item, judge.mode)
        current = entries.get(slot)
        if judge.mode == "all-accepted" and (current or item.submission_id in existing_ids):
            continue
        if current:
            if current["id"] == item.submission_id:
                continue
            current_rank = selection_rank(
                current["rank"], judge.mode, current.get("submitted_at"),
                is_text=entry_is_text(current),
            )
            if quality <= current_rank:
                continue
        if slot not in groups or quality > candidate_rank(groups[slot], judge.mode):
            groups[slot] = item
    return sorted(groups.items(), key=lambda pair: rank(pair[1], "latest"))


def load_state(text):
    try:
        state = json.loads(text)
        outcomes = state.get("hackerrank_outcomes", {}) if isinstance(state, dict) else None
        if (state["version"] == 1 and isinstance(state["archives"], dict)
                and isinstance(outcomes, dict)
                and all(isinstance(rows, dict) and all(
                    isinstance(row, dict) and type(row.get("recheck_after")) is int
                    for row in rows.values()
                ) for rows in outcomes.values())):
            return state
    except (ValueError, KeyError, TypeError):
        pass
    raise SyncError("archive state is invalid or was written by an unsupported version")


def read_checkpoint(git, path):
    if path.exists():
        return load_state(path.read_text(encoding="utf-8")), False
    relative = path.relative_to(git.root).as_posix()
    if not git.command("rev-parse", "--verify", "HEAD").returncode:
        revision = git.run("log", "--diff-filter=AM", "-1", "--format=%H", "--", relative).strip()
        if revision:
            return load_state(git.run("show", f"{revision}:{relative}")), True
    return {"version": 1, "archives": {}}, False


def write_stats(path, state):
    counts = Counter()
    for archive in state["archives"].values():
        for row in archive.values():
            counts[row["judge"]] += 1
    body = [
        STATS_START, "## Competitive programming archive", "",
        "| Judge | Archived solutions |", "| --- | ---: |",
        *(f"| {judge} | {count} |" for judge, count in sorted(counts.items())), STATS_END,
    ]
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    start = text.find(STATS_START)
    end = text.find(STATS_END, max(0, start))
    if start == -1 and end == -1:
        text = text.rstrip() + ("\n\n" if text.strip() else "") + "\n".join(body) + "\n"
    elif start >= 0 and end >= 0:
        text = text[:start] + "\n".join(body) + text[end + len(STATS_END):]
    else:
        raise SyncError("stats README has incomplete cp-sync markers")
    write(path, text)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as output:
        write_text(output, text)


def previous_ids(tracked, judge):
    if judge.name not in ("codeforces", "hackerrank"):
        return set()
    prefix = f"platforms/{judge.name}/"
    depth = 6 if judge.name == "codeforces" else 5
    ids = (re.fullmatch(r"(?:solution-)?([0-9]+)(?:-[a-z_-]+)?", Path(path).stem)
           for path in tracked if path.startswith(prefix) and len(Path(path).parts) == depth)
    return {match[1] for match in ids if match}


def legacy_checkpoint(git, prefix):
    if not prefix:
        return None, set()
    if git.run("rev-parse", "--is-shallow-repository").strip() == "true":
        raise SyncError("legacy_commit_prefix requires full Git history (fetch-depth: 0)")
    if git.command("rev-parse", "--verify", "HEAD").returncode:
        return None, set()
    for record in git.run("log", "--format=%H%x09%ct%x09%s").splitlines():
        commit, when, subject = record.split("\t", 2)
        if subject.startswith(prefix):
            paths = git.run("ls-tree", "-r", "--name-only", "-z", commit)
            return timestamp(when), set(paths.rstrip("\0").split("\0"))
    return None, set()


def warn_judge_failure(failures, judge, phase, error):
    reason = str(error) if isinstance(error, SyncError) else "unexpected response from judge"
    print(f"WARNING: {judge.name}: {phase} failed ({reason}); deferring this judge")
    failures.add(judge.name)


def timed_lookup(totals, counts, judge, phase, lookup, *args):
    key = (judge.name, phase)
    counts[key] += 1
    started = monotonic()
    try:
        return lookup(*args)
    finally:
        totals[key] += monotonic() - started


def run(git, config, *, dry_run=False, adapters=None):
    dry_run = dry_run or config.dry_run
    if not dry_run and any(judge.public_only for judge in config.judges):
        raise SyncError("Codeforces public_only requires dry-run; sources are not fetched")
    if not dry_run:
        git.require_clean()
    images = StatementImages(config.statement_image_limit)
    state_path = git.path(config.state_file)
    stats = git.path(config.stats_readme) if config.stats_readme else None
    if stats == state_path:
        raise SyncError("state_file and stats_readme must be distinct")
    state, restore_state = read_checkpoint(git, state_path)
    outcomes = state.get("hackerrank_outcomes", {})
    saved_outcomes = json.dumps(outcomes, sort_keys=True)

    def refresh_outcomes():
        active = {key: rows for key, rows in outcomes.items() if rows}
        if active:
            state["hackerrank_outcomes"] = active
        else:
            state.pop("hackerrank_outcomes", None)
        return json.dumps(active, sort_keys=True)

    tracked = set(git.run("ls-files", "-z").rstrip("\0").split("\0"))
    managed_paths = {entry["path"] for archive in state["archives"].values() for entry in archive.values()}
    existing_folders = {Path(path).parent.as_posix() for path in tracked | managed_paths}
    problem_folders = {}
    pending = []
    failures = set()
    lookup_times = Counter()
    lookup_counts = Counter()
    legacy_skips = Counter()
    source_judges = []
    for judge in config.judges:
        cutoff, legacy_paths = legacy_checkpoint(git, judge.legacy_commit_prefix)
        try:
            factory = (adapters or ADAPTERS)[judge.name]
            if judge.browser_profile or judge.browser_cdp_url:
                adapter = factory(judge, browser_http(judge, getattr(factory, "interval", 1.1)))
            else:
                adapter = factory(judge)
        except JUDGE_ERRORS as error:
            warn_judge_failure(failures, judge, "setup", error)
            continue
        archive_key = json.dumps([judge.name, adapter.base, judge.archive_handle.casefold(), judge.mode])
        if hasattr(adapter, "detail_outcomes"):
            account_key = json.dumps([adapter.base, judge.archive_handle.casefold()])
            adapter.detail_outcomes = outcomes.setdefault(account_key, {})
        entries = state["archives"].setdefault(archive_key, {})
        for row in entries.values():
            parent = Path(row["path"]).parent
            if row.get("problem_id") and parent.parts[:2] == ("platforms", judge.name):
                problem_folders[archive_key, row["problem_id"]] = parent.name
        existing_ids = previous_ids(tracked, judge)
        if judge.mode == "all-accepted" and hasattr(adapter, "skip_submission_ids"):
            adapter.skip_submission_ids = existing_ids | entries.keys()
        started = monotonic()
        try:
            records = list(adapter.list_submissions())
        except JUDGE_ERRORS as error:
            warn_judge_failure(failures, judge, "history", error)
            continue
        print(f"{judge.name}: fetched {len(records)} candidate record(s) in {monotonic() - started:.1f}s")
        candidates = select(records, judge, entries, existing_ids)
        text_records = {item.submission_id: item for item in records if language(item.language)[0] == "text"}
        source_judges.append(judge.name)
        if cutoff and not judge.public_only and hasattr(adapter, "prefetch_problem_indices"):
            missing = [item for slot, item in candidates if slot not in entries and item.verdict == "accepted"
                       and item.submitted_at <= cutoff and not item.problem_index]
            if missing:
                try:
                    timed_lookup(lookup_times, lookup_counts, judge, "legacy", adapter.prefetch_problem_indices, missing)
                except JUDGE_ERRORS as error:
                    warn_judge_failure(failures, judge, "problem lookup", error)
                    continue
        for slot, item in candidates:
            pending.append((item, slot, judge, adapter, entries, cutoff, legacy_paths, archive_key, text_records))
    pending.sort(key=lambda event: rank(event[0], "latest"))
    counts = Counter()
    statements = {}
    writes = 0
    for item, slot, judge, adapter, entries, cutoff, legacy_paths, archive_key, text_records in pending:
        if judge.name in failures:
            continue
        if judge.max_submissions and counts[judge.name] >= judge.max_submissions:
            continue
        if judge.public_only:
            counts[judge.name] += 1
            print(f"Would archive public metadata for {judge.name} submission {item.submission_id} (source not requested)")
            continue
        current = entries.get(slot)
        old = git.path(current["path"]) if current else None
        legacy = cutoff and old is None and item.verdict == "accepted"
        if legacy and item.submitted_at <= cutoff:
            if not item.problem_index and hasattr(adapter, "problem_index"):
                try:
                    item = replace(item, problem_index=timed_lookup(
                        lookup_times, lookup_counts, judge, "legacy", adapter.problem_index, item,
                    ))
                except JUDGE_ERRORS as error:
                    warn_judge_failure(failures, judge, "problem lookup", error)
                    continue
            if item.problem_index:
                fields = file_fields(item, judge)
                path = solution_path(fields, judge)
                historical = solution_path(fields | {"file": f"solution.{fields['ext']}"}, judge)
                if {path, historical} & (legacy_paths | tracked):
                    legacy_skips[judge.name] += 1
                    continue
        try:
            if hasattr(adapter, "details"):
                item = timed_lookup(lookup_times, lookup_counts, judge, "source", adapter.details, item)
            else:
                item = replace(item, code=timed_lookup(lookup_times, lookup_counts, judge, "source", adapter.source, item))
        except JUDGE_ERRORS as error:
            warn_judge_failure(failures, judge, "source", error)
            continue
        fields = file_fields(item, judge)
        default_folder = not judge.path_template and judge.name not in ("leetcode", "codeforces", "hackerrank")
        problem_id, title = fields["problem_id"], fields["problem_slug"]
        folder_key = (archive_key, problem_id)
        if default_folder:
            if f"platforms/{judge.name}/{problem_id}" not in existing_folders:
                suggested = problem_id if title in (problem_id, "unknown") else f"{problem_id}-{title}"
                fields["problem_folder"] = problem_folders.get(folder_key, suggested)
        relative = solution_path(fields, judge)
        if current and current.get("problem_id") and not judge.path_template and judge.mode == "best":
            relative = Path(current["path"]).with_name(Path(relative).name).as_posix()
        solution = git.path(relative)
        if solution in (state_path, stats):
            raise SyncError("solution path overlaps a state or stats file")
        if not item.code or not item.code.strip():
            print(f"{judge.name}: source unavailable for {item.submission_id}; will retry later")
            continue
        if relative in managed_paths and solution != old:
            raise SyncError(f"refusing to overwrite an archive path owned by another slot: {relative}; "
                            "choose a distinct path_template for each problem, submission or mode")
        allow_legacy = legacy and relative in tracked
        if legacy and item.submitted_at <= cutoff and (allow_legacy or relative in legacy_paths):
            legacy_skips[judge.name] += 1
            continue
        if solution.exists() and solution != old and not allow_legacy:
            if judge.mode == "all-accepted" and item.code and solution.read_text(encoding="utf-8").rstrip("\n") in (
                normalize_newlines(item.code).rstrip("\n"),
                normalize_newlines(solution_text(item, judge.solution_header)).rstrip("\n"),
            ):
                continue
            raise SyncError(f"refusing to overwrite an existing archive path: {relative}")
        prior_copy = None
        accepted_entries = {}
        prune_text = False
        if current and judge.mode != "all-accepted":
            accepted_key = json.dumps([judge.name, adapter.base, judge.archive_handle.casefold(), "all-accepted"])
            accepted_entries = state["archives"].get(accepted_key, {})
            prior = accepted_entries.get(current["id"])
            replacing_text = (judge.mode == "best" and entry_is_text(current)
                              and language(item.language)[0] != "text")
            prune_text = replacing_text and verified_text_answer(old, text_records.get(current["id"]), adapter)
            if not prune_text and ((prior and prior["path"] == current["path"]) or (not prior and replacing_text)):
                if judge.mode == "best" or old == solution:
                    previous_path = Path(current["path"])
                    saved = previous_path.with_name(f"solution-{slug(current['id'])}{previous_path.suffix}").as_posix()
                    prior_copy = git.path(saved)
                    if prior_copy.exists() or saved in managed_paths:
                        raise SyncError(f"refusing to overwrite a preserved solution: {saved}")
                else:
                    old = None
        message = render(judge.commit_message, fields | {"summary": submission_summary(item)}).strip()
        if not message:
            raise SyncError("commit message cannot be empty")
        statement = None
        if judge.write_statement:
            statement = git.path(Path(relative).with_name("README.md").as_posix())
            if statement in (solution, state_path, stats):
                raise SyncError("problem statement overlaps another archive file")
        counts[judge.name] += 1
        print(f"{'Would archive' if dry_run else 'Archiving'} {relative}")
        managed_paths.add(relative)
        if prune_text:
            print(f"{'Would remove' if dry_run else 'Removing'} superseded text answer {current['path']}")
        if dry_run:
            if default_folder:
                problem_folders[folder_key] = fields["problem_folder"]
            continue
        text = None
        if statement and not statement.exists():
            key = (adapter, item.problem_url)
            if key not in statements:
                try:
                    statements[key] = item.statement or timed_lookup(
                        lookup_times, lookup_counts, judge, "statement", adapter.statement, item,
                    )
                except SyncError as error:
                    print(f"WARNING: {judge.name}: problem statement unavailable ({error}); archiving source only")
                    statements[key] = None
            if statements[key]:
                text = render_statement(item, statements[key])
        paths = {relative, config.state_file}
        if prune_text:
            for archive in state["archives"].values():
                for key, row in list(archive.items()):
                    if row["path"] == current["path"]:
                        del archive[key]
        if prior_copy:
            if old.is_file():
                old.rename(prior_copy)
                paths.update((prior_copy.relative_to(git.root).as_posix(), current["path"]))
            saved = prior_copy.relative_to(git.root).as_posix()
            previous = current["path"]
            for archive in state["archives"].values():
                for row in archive.values():
                    if row["path"] == previous:
                        row["path"] = saved
            managed_paths.add(saved)
        if old and old != solution and old.exists():
            if old in (state_path, stats):
                raise SyncError("existing archive state points at a state or stats file")
            old.unlink()
            managed_paths.discard(current["path"])
            paths.add(current["path"])
        if statement and text:
            target = statement.relative_to(git.root).as_posix()
            text, assets = images.localize(git, target, text, item.problem_url)
            write(statement, text)
            paths.update(assets | {target})
        entries[slot] = {
            "id": item.submission_id, "path": relative, "rank": rank(item, judge.mode),
            "judge": judge.name, "submitted_at": item.submitted_at.isoformat(),
        }
        if judge.mode == "best":
            entries[slot].update(text_rank_override(item, relative))
        if default_folder or prior_copy or (current and current.get("problem_id")):
            entries[slot]["problem_id"] = fields["problem_id"]
            problem_folders[folder_key] = fields["problem_folder"]
        if judge.mode == "best" and (prior_copy or prune_text):
            if prune_text or (replacing_text and prior_copy.is_file()):
                accepted_entries = state["archives"].setdefault(accepted_key, accepted_entries)
            if prior_copy and replacing_text and prior_copy.is_file():
                accepted_entries[current["id"]] = current | {"rank": current["rank"][-3:]}
            accepted_entries[item.submission_id] = entries[slot] | {"rank": rank(item, "all-accepted")}
        write(solution, solution_text(item, judge.solution_header))
        saved_outcomes = refresh_outcomes()
        write(state_path, json.dumps(state, indent=2, sort_keys=True) + "\n")
        if stats:
            write_stats(stats, state)
            paths.add(config.stats_readme)
        git.commit(message, sorted(paths), item.submitted_at, config)
        writes += 1
    for name in source_judges:
        elapsed = sum(lookup_times[name, phase] for phase in ("legacy", "source", "statement"))
        print(f"{name}: source phase lookups took {elapsed:.1f}s: "
              f"legacy problem IDs {lookup_times[name, 'legacy']:.1f}s ({legacy_skips[name]} legacy paths skipped), "
              f"source {lookup_times[name, 'source']:.1f}s ({lookup_counts[name, 'source']} lookups), "
              f"statements {lookup_times[name, 'statement']:.1f}s ({lookup_counts[name, 'statement']} lookups)")
    changed_outcomes = refresh_outcomes() != saved_outcomes
    if (restore_state and not writes) or changed_outcomes:
        if dry_run:
            if restore_state:
                print(f"Would restore archive checkpoint {config.state_file} from Git history")
            if changed_outcomes:
                print(f"Would update HackerRank detail outcomes in {config.state_file}")
        else:
            write(state_path, json.dumps(state, indent=2, sort_keys=True) + "\n")
            restoring = restore_state and not writes
            subject = "Restore cp-sync archive checkpoint" if restoring else "Update HackerRank detail outcomes"
            git.commit(subject, [config.state_file], datetime.now(UTC), config)
            if restoring:
                print(f"Restored archive checkpoint {config.state_file} from Git history")
            if changed_outcomes:
                print(f"Updated HackerRank detail outcomes in {config.state_file}")
    print(f"{'Would archive' if dry_run else 'Archived'} {sum(counts.values())} submission(s)")
    if failures and config.fail_on_judge_error:
        raise JudgeSyncError(f"judge synchronization failed: {', '.join(sorted(failures))}")
    return writes

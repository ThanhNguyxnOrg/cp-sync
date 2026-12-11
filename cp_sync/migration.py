import json
import re
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from .config import JUDGES
from .engine import (
    JUDGE_ERRORS,
    candidate_rank,
    file_fields,
    group,
    rank,
    read_checkpoint,
    text_rank_override,
    verified_text_answer,
    warn_judge_failure,
    write,
)
from .files import normalize_newlines
from .images import StatementImages, image_links
from .judges import ADAPTERS
from .model import JudgeSyncError, language, timestamp, urlpart
from .presentation import render_statement, solution_text

SUBMISSION_FILE = re.compile(r"(?:solution-)?([0-9]+)(?:-[a-z_-]+)?")
LEGACY_STATEMENT_WRAPPER = '<div class="challenge-body-html">'
MIGRATION_MESSAGE = "Reconcile competitive programming archive layout"
CODEFORCES_README = re.compile(
    r"\A# [^\n]+\n\n\[Original problem\]\(https://codeforces\.com/"
    r"(?:contest/\d+/problem|gym/\d+/problem|problemset/problem/\d+)/[A-Za-z0-9]+\)\n"
)
EXAMPLE_BLOCK = re.compile(r"^### (Input|Output)\n\n(`{3,})\n([\s\S]*?)\n\2$", re.M)
SPACED_EXAMPLE = re.compile(r"[^\n]+(?:\n{4}[^\n]+)+")


def scope(judge, adapter, mode):
    return json.dumps([judge.name, adapter.base, judge.archive_handle.casefold(), mode])


def ordered_after(rows, cursor):
    return sorted(rows, key=lambda row: (row <= cursor, row))


def generated_codeforces_readme(git, path, text):
    if not CODEFORCES_README.match(text) or not any(
        SPACED_EXAMPLE.fullmatch(match[3]) for match in EXAMPLE_BLOCK.finditer(text)
    ):
        return False
    subjects = git.run("log", "--format=%s", "--", path).splitlines()
    return bool(subjects) and all(
        subject == MIGRATION_MESSAGE or subject.startswith("[Codeforces] ") for subject in subjects
    )


def repair_codeforces_examples(original, rendered):
    examples = list(EXAMPLE_BLOCK.finditer(original))
    replacements = list(EXAMPLE_BLOCK.finditer(rendered))
    if [block[1] for block in examples] != [block[1] for block in replacements]:
        return original
    for old, new in reversed(list(zip(examples, replacements, strict=True))):
        if not SPACED_EXAMPLE.fullmatch(old[3]):
            continue
        before = [line.strip() for line in old[3].splitlines() if line.strip()]
        after = [line.strip() for line in new[3].splitlines() if line.strip()]
        if before == after:
            original = original[:old.start()] + new[0] + original[old.end():]
    return original


def match_source(git, adapter, path, records, cache, budget):
    extension = path.suffix.lstrip(".")
    src = git.path(path.as_posix()).read_text(encoding="utf-8").rstrip("\n")
    by_content = []
    complete = True
    for item in records:
        if language(item.language)[1] != extension:
            continue
        sid = item.submission_id
        if sid not in cache:
            if budget[0] == 0:
                complete = False
                break
            budget[0] -= 1
            try:
                cache[sid] = (adapter.details(item) if hasattr(adapter, "details")
                              else replace(item, code=adapter.source(item)))
            except JUDGE_ERRORS:
                cache[sid] = None
        detail = cache[sid]
        if not detail or not detail.code:
            complete = False
        elif src in (normalize_newlines(detail.code).rstrip("\n"),
                     normalize_newlines(solution_text(detail, True)).rstrip("\n")):
            by_content.append(detail)
    if complete and len(by_content) == 1:
        return by_content[0]
    if complete and by_content:
        date = git.run("log", "-1", "--format=%at", "--", path.as_posix()).strip()
        exact = [item for item in by_content if date and item.submitted_at == timestamp(date)]
        if len(exact) == 1:
            return exact[0]
    return None


def checkpoint_row(item, path, mode):
    row = {"id": item.submission_id, "judge": item.judge, "path": path.as_posix(),
           "problem_id": item.problem_id, "submitted_at": item.submitted_at.isoformat(),
           "rank": rank(item, mode)}
    if mode == "best":
        row.update(text_rank_override(item, path))
    return row


def migration_folders(git, judge, owned, tracked):
    folders = defaultdict(list)
    for relative in tracked:
        path = Path(relative)
        if (not path.suffix or path.name == "README.md" or len(path.parts) < 2
                or (relative not in owned and
                    (path.parts[:2] != ("platforms", judge.name)
                     or not (SUBMISSION_FILE.fullmatch(path.stem) or path.stem == "solution"
                             or path.stem.startswith("solution-"))))):
            continue
        if git.path(relative).is_file():
            folders[path.parent].append(path)
    return folders


def resolve_folder(git, adapter, judge, paths, owned, records, by_slug, cache, budget):
    found = {}
    for path in sorted(paths):
        ids = owned.get(path.as_posix(), ())
        if len(ids) > 1:
            continue
        sid = next(iter(ids), None)
        match = SUBMISSION_FILE.fullmatch(path.stem)
        if not sid and match:
            sid = match[1]
        item = records.get(sid)
        if not sid and judge.name == "leetcode" and len(paths) > 1:
            folder_slug = path.parent.name
            candidates = by_slug.get(folder_slug.partition("-")[2] or folder_slug, ())
            item = match_source(git, adapter, path, candidates, cache, budget)
        if not sid and judge.name == "timus" and path.stem == "solution":
            problem_id = path.parent.name.partition("-")[0]
            candidates = [record for record in by_slug.get(problem_id, ()) if record.problem_id == problem_id]
            item = match_source(git, adapter, path, candidates, cache, budget)
        if item:
            found[path] = item
    counts = Counter(item.submission_id for item in found.values())
    return {path: item for path, item in found.items() if counts[item.submission_id] == 1}


def moves_for_folder(git, judge, paths, found):
    choices = [p for p, item in found.items() if item.verdict == "accepted"]
    # Without proof for an existing file that could be the best accepted submission, don't replace it.
    best = max(choices, key=lambda p: candidate_rank(found[p], "best"), default=None)
    winner = best if len(found) == len(paths) else None
    moves = {}
    for path, item in found.items():
        if winner is None and path == best and path.stem == "solution":
            continue
        stem = "solution" if path == winner else f"solution-{item.submission_id}"
        ext = "txt" if path.suffix == ".txt" and judge.name != "timus" else file_fields(item, judge)["ext"]
        target = path.with_name(f"{stem}.{ext}")
        if path != target:
            moves[path] = target
    while moves:
        targets = Counter(moves.values())
        blocked = {old for old, target in moves.items()
                   if targets[target] > 1 or (git.path(target.as_posix()).exists() and target not in moves)}
        if not blocked:
            break
        if winner in blocked:
            winner = None
        for old in blocked:
            del moves[old]
    return winner, moves


def apply_moves(git, moves, removals):
    if not moves and not removals:
        return
    with TemporaryDirectory(dir=git.root) as directory:
        files = {p: Path(directory) / str(i) for i, p in enumerate(sorted(moves.keys() | removals))}
        staged, placed = [], []
        try:
            for old, temporary in files.items():
                source = git.path(old.as_posix())
                source.rename(temporary)
                staged.append((source, temporary))
            for old, new in moves.items():
                temporary, destination = files[old], git.path(new.as_posix())
                temporary.rename(destination)
                placed.append((temporary, destination))
        except OSError:
            for temporary, destination in reversed(placed):
                destination.rename(temporary)
            for source, temporary in reversed(staged):
                temporary.rename(source)
            raise


def legacy_problem(folder, judge, adapter):
    parts = folder.parts
    if parts[:2] != ("platforms", judge.name):
        return None
    index, contest_id = "", ""
    name = folder.name.partition("-")[2] or folder.name
    if judge.name == "hackerrank" and len(parts) == 4:
        contest_id, slug = parts[2:]
        contest = "" if contest_id == "master" else f"/contests/{urlpart(contest_id)}"
        route, name = f"{contest}/challenges/{urlpart(slug)}", slug
    elif judge.name == "codeforces" and len(parts) == 5 and parts[2] == "contests":
        contest_id = parts[3].partition("-")[0]
        index = parts[4].partition("-")[0]
        if not contest_id.isdigit():
            return None
        kind = "gym" if int(contest_id) >= 100000 else "contest"
        route = f"/{kind}/{contest_id}/problem/{urlpart(index)}"
    elif judge.name == "leetcode" and len(parts) == 3:
        route = f"/problems/{urlpart(name)}/"
    else:
        return None
    return SimpleNamespace(problem_name=name.replace("-", " ").title(), problem_url=adapter.base + route,
                           problem_index=index, contest_id=contest_id, problem_metadata={}, statement=None)


def reconcile_judge(git, config, state, tracked, judge, adapter, items, refresh, dry_run, images):
    records = {item.submission_id: item for item in items}
    by_slug = defaultdict(list)
    for item in records.values():
        for slug in {item.problem_id, file_fields(item, judge)["problem_slug"]}:
            by_slug[slug].append(item)
    archives = state["archives"]
    owned = defaultdict(set)
    for mode in ("best", "latest", "all-accepted", "best-per-language", "latest-per-language"):
        for row in archives.get(scope(judge, adapter, mode), {}).values():
            owned[row["path"]].add(row["id"])
    folders = migration_folders(git, judge, owned, tracked)
    changes = set()
    moves = {}
    removals = set()
    statements = {}
    refresh_statements = set()
    example_repairs = {}
    check_examples = (judge.name == "codeforces" and judge.write_statement
                      and git.run("rev-parse", "--is-shallow-repository").strip() == "false")
    cache = {}
    budget = [config.migration_match_limit]
    cursors = state.setdefault("migration", {})
    key = scope(judge, adapter, "layout")
    cursor = cursors.get(key, {})
    remaining = 0
    adopted = []
    deferred = 0
    for folder_name in ordered_after([p.as_posix() for p in folders], cursor.get("match", "")):
        folder = Path(folder_name)
        paths = folders[folder]
        before = budget[0]
        found = resolve_folder(git, adapter, judge, paths, owned, records, by_slug, cache, budget)
        if before != budget[0]:
            cursor["match"] = folder_name
        winner, folder_moves = moves_for_folder(git, judge, paths, found)
        discarded = set()
        if judge.name != "timus" and winner is not None and language(found[winner].language)[0] != "text":
            for path, item in found.items():
                if (path != winner and language(item.language)[0] == "text" and path.suffix.casefold() == ".txt"
                        and verified_text_answer(git.path(path.as_posix()), item, adapter)):
                    discarded.add(path)
                    folder_moves.pop(path, None)
        removals.update(discarded)
        moves.update(folder_moves)
        if winner is None and found:
            deferred += 1
        for path in sorted(set(paths) - found.keys()):
            print(f"{judge.name}: keeping unmatched solution {path.as_posix()}")
            remaining += 1
        for path, item in found.items():
            if path in discarded:
                continue
            target = folder_moves.get(path, path)
            if target.stem == f"solution-{item.submission_id}" or path == winner:
                adopted.append(("all-accepted", path, item))
            if path == winner:
                adopted.append(("best", path, item))
        if judge.write_statement:
            statement = folder / "README.md"
            file = git.path(statement.as_posix())
            target = statement.as_posix()
            exists = file.exists()
            repair = False
            if exists and check_examples and target in tracked and statement.parts[:2] == ("platforms", "codeforces"):
                original = file.read_text(encoding="utf-8")
                repair = generated_codeforces_readme(git, target, original)
            if not exists or repair or (target in refresh and
                                        LEGACY_STATEMENT_WRAPPER in file.read_text(encoding="utf-8")):
                item = found.get(winner) or next(iter(found.values()), None) or legacy_problem(folder, judge, adapter)
                if item:
                    statements[target] = item
                    if exists:
                        refresh_statements.add(target)
                    if repair:
                        example_repairs[target] = original
                else:
                    print(f"{judge.name}: cannot identify problem for {statement.as_posix()}")
    for rows in archives.values():
        for slot, row in list(rows.items()):
            old = Path(row["path"])
            if old in removals:
                del rows[slot]
            elif old in moves:
                row["path"] = moves[old].as_posix()
    for mode, path, item in adopted:
        entries = archives.setdefault(scope(judge, adapter, mode), {})
        slot = group(item, mode)
        target = moves.get(path, path)
        current = entries.get(slot)
        if not current or current["path"] == target.as_posix() or (
                mode == "best" and Path(current["path"]).parent == path.parent
                and (current["path"] in tracked or Path(current["path"]) in moves.values())):
            entries[slot] = checkpoint_row(item, target, mode)
    for old, new in moves.items():
        changes.update((old.as_posix(), new.as_posix()))
        print(f"{'Would move' if dry_run else 'Moving'} {old.as_posix()} -> {new.as_posix()}")
    for path in sorted(removals):
        changes.add(path.as_posix())
        print(f"{'Would remove' if dry_run else 'Removing'} superseded text answer {path.as_posix()}")
    if not dry_run:
        apply_moves(git, moves, removals)
    lookup_done = rendered = repaired = 0
    readmes = ordered_after(refresh_statements, cursor.get("statement_refresh", "")) + ordered_after(
        statements.keys() - refresh_statements, cursor.get("statement", ""),
    )
    for target in readmes[:config.migration_statement_limit]:
        item = statements[target]
        if getattr(adapter, "statements_paused", False):
            break
        lookup_done += 1
        cursor["statement_refresh" if target in refresh_statements else "statement"] = target
        try:
            problem = item.statement or adapter.statement(item)
            text = render_statement(item, problem) if problem else None
        except JUDGE_ERRORS as error:
            print(f"WARNING: {judge.name}: statement lookup failed for {target} ({type(error).__name__})")
            text = None
        if text and target in example_repairs:
            original = example_repairs[target]
            text = repair_codeforces_examples(original, text)
            if text == original:
                print(f"{judge.name}: no verified example change for {target}")
                continue
            repaired += 1
            print(f"{'Would repair' if dry_run else 'Repairing'} Codeforces examples in {target}")
            if not dry_run:
                write(git.path(target), text)
            changes.add(target)
            continue
        if text:
            rendered += 1
            print(f"{'Would write' if dry_run else 'Writing'} {target}")
            if dry_run and rendered == 1:
                for line in text.splitlines()[:12]:
                    print(f"  {line}")
            if not dry_run:
                text, assets = images.localize(git, target, text, item.problem_url)
                write(git.path(target), text)
                changes.update(assets)
            changes.add(target)
        else:
            print(f"{judge.name}: statement unavailable for {target}; will retry")
    if cursor:
        cursors[key] = cursor
    print(f"{judge.name}: migration moves={len(moves)}, text answers removed={len(removals)}, "
          f"unmatched={remaining}, deferred folders={deferred}, "
          f"statement candidates={len(readmes)}, statement attempts={lookup_done}, statements rendered={rendered}, "
          f"{'Timus' if judge.name == 'timus' else 'LeetCode'} "
          f"content lookups={config.migration_match_limit - budget[0]}")
    if check_examples:
        print(f"{judge.name}: example repair candidates={len(example_repairs)}, examples repaired={repaired}")
    return changes


def backfill_statement_images(git, state, tracked, refresh, changes, images):
    owned = {Path(row["path"]).with_name("README.md").as_posix()
             for rows in state["archives"].values() for row in rows.values()}
    readmes = {p for p in tracked - changes if p.endswith("/README.md") and
               (p in owned or (len(parts := Path(p).parts) >= 4
                              and parts[0] == "platforms" and parts[1] in JUDGES))}
    cursor = state.get("statement_image_cursor", "")
    if not isinstance(cursor, str):
        cursor = ""
    localized = 0
    for target in ordered_after(readmes, cursor):
        if images.remaining == 0:
            break
        path = git.path(target)
        if not path.is_file():
            continue
        original = path.read_text(encoding="utf-8")
        if (target in refresh and LEGACY_STATEMENT_WRAPPER in original) or not next(image_links(original), None):
            continue
        cursor = target
        text, assets = images.localize(git, target, original)
        if text != original:
            write(path, text)
            changes.update(assets | {target})
            localized += 1
    else:
        cursor = ""
    if cursor:
        state["statement_image_cursor"] = cursor
    else:
        state.pop("statement_image_cursor", None)
    print(f"Migration: localized images in {localized} existing README(s)")


def migrate_archive(git, config, *, dry_run=False, adapters=None):
    dry_run = dry_run or config.dry_run
    if not dry_run:
        git.require_clean()
    checkpoint = git.path(config.state_file)
    state, restore = read_checkpoint(git, checkpoint)
    before = json.dumps(state, sort_keys=True)
    tracked = set(git.run("ls-files", "-z").rstrip("\0").split("\0")) - {config.state_file, config.stats_readme}
    refresh = set()
    if config.migration_refresh_from:
        paths = git.run("diff", "--name-only", "--diff-filter=A", "-z", config.migration_refresh_from, "HEAD",
                        "--", "platforms/hackerrank/")
        refresh = {path for path in paths.split("\0") if path.endswith("/README.md")}
    changes = set()
    failures = set()
    images = StatementImages(config.statement_image_limit)
    judges = sorted(config.judges, key=lambda judge: judge.name != "hackerrank") if refresh else config.judges
    for judge in judges:
        try:
            adapter = (adapters or ADAPTERS)[judge.name](replace(judge, since=None, verdicts=("all",)))
            items = list(adapter.list_submissions())
        except JUDGE_ERRORS as error:
            warn_judge_failure(failures, judge, "migration history", error)
            continue
        changes.update(reconcile_judge(git, config, state, tracked, judge, adapter, items, refresh, dry_run, images))
    if not dry_run and images.remaining != 0:
        backfill_statement_images(git, state, tracked, refresh, changes, images)
    previous_archives = json.loads(before)["archives"]
    remapped = sum(
        row["path"] != previous_archives.get(key, {}).get(slot, {}).get("path", row["path"])
        for key, rows in state["archives"].items() for slot, row in rows.items()
    )
    print(f"Migration: {remapped} existing checkpoint path(s) remapped")
    if not state.get("migration"):
        state.pop("migration", None)
    if not dry_run and (changes or restore or before != json.dumps(state, sort_keys=True)):
        write(checkpoint, json.dumps(state, indent=2, sort_keys=True) + "\n")
        git.commit(MIGRATION_MESSAGE, sorted(changes | {config.state_file}),
                   datetime.now(UTC), config)
    if failures and config.fail_on_judge_error:
        raise JudgeSyncError(f"judge migration failed: {', '.join(sorted(failures))}")

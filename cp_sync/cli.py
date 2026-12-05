import argparse
import sys
from pathlib import Path

from .config import load
from .engine import run
from .git import Git
from .migration import migrate_archive
from .model import JudgeSyncError, SyncError


def main(argv=None):
    parser = argparse.ArgumentParser(description="Archive accepted judge submissions in Git")
    parser.add_argument("--config", type=Path, help="path to YAML configuration (default: cp-sync.yml)")
    parser.add_argument("--action-inputs", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--push", action="store_true", help="push new commits to origin")
    args = parser.parse_args(argv)
    try:
        config = load(args.config, action_inputs=args.action_inputs)
        git = Git(args.workspace)
        push_changes = args.push and not (args.dry_run or config.dry_run)
        if push_changes:
            git.run("symbolic-ref", "--short", "HEAD")
            before = git.command("rev-parse", "--verify", "HEAD").stdout
        failure = None
        try:
            action = migrate_archive if config.migrate_layout else run
            action(git, config, dry_run=args.dry_run)
        except JudgeSyncError as error:
            failure = error
        if push_changes and git.command("rev-parse", "--verify", "HEAD").stdout != before:
            git.push(config)
        if failure:
            raise failure
    except SyncError as error:
        print(f"cp-sync: {error}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, OSError):
        print("cp-sync: unexpected judge response or filesystem error", file=sys.stderr)
        return 1
    return 0

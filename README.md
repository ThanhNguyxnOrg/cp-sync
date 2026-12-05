# Competitive Programming Sync

Archive your accepted solutions on GitHub without leaving a browser extension or computer running. Each archived submission gets its own commit with **both Git timestamps set to the original submission time**. A submission discovered later is appended to the branch with its original date; existing Git history is not rewritten. See [judge setup and coverage](docs/judges.md) before enabling an adapter.

## Quick start on GitHub

1. Copy [the example configuration](examples/cp-sync.yml) to `cp-sync.yml` in your archive repository. Set your handle, and enable the judges you use.
2. In **Settings → Secrets and variables → Actions**, add only the secrets for those judges. Follow the [judge-specific setup](docs/judges.md); do not put secrets in YAML or source code.
3. Copy [the example workflow](examples/sync.yml) to `.github/workflows/cp-sync.yml`. The example uses the `v1` release ref; it requires that release to exist. Pin a published immutable tag or commit SHA instead if preferred.
4. In **Actions → Sync competitive programming submissions**, manually run with **Preview without committing** selected. Check the planned paths, then run it again without preview. The example schedule runs at 02:00 UTC from the default branch. If you want to preview before any scheduled writes, temporarily omit the `schedule` block.

The workflow checks out a real branch, uses GitHub's built-in token with `contents: write`, and serializes runs. The token must be allowed to push to that branch; if it is protected, use a dedicated archive branch or set `push: 'false'` and run locally. Only run this action with credentials in a trusted workflow and checkout, never on untrusted pull-request contents. Use a private archive unless you intend to publish your solutions and have the necessary permission. Leave `write_statement` off if you cannot redistribute problem text.

## CLI

The same package works outside Actions on Python 3.11+ with Git:

```sh
python -m venv /path/outside/archive/venv
/path/outside/archive/venv/bin/pip install 'git+https://github.com/ThanhNguyxnOrg/cp-sync.git'
cd /path/to/archive
/path/outside/archive/venv/bin/python -m cp_sync --config cp-sync.yml --dry-run
/path/outside/archive/venv/bin/python -m cp_sync --config cp-sync.yml
```

Set judge credentials in the environment before invoking the CLI. The archive worktree must be clean before writing. The CLI makes local commits by default, and accepts `--push` to push to the checked-out branch on `origin`. `--workspace` changes the Git workspace; `--config` is relative to the directory where the CLI was invoked. Preview contacts the judges and fetches source but writes no files, commits or refs.

## Configuration reference

Top-level settings:

| Key | Default | Meaning |
| --- | --- | --- |
| `judges` | Required | Map of judge names to configuration: `leetcode`, `codeforces` (including Gym), `atcoder`, `hackerrank`, `dmoj`, `vnoj`, `cses`, `aizu`, `library-checker`, `yukicoder`, `kattis`, `timus`, `spoj`, `codechef`. |
| `defaults` | Empty | Defaults for `mode`, `languages`, `since`, `max_submissions`, `path_template`, `commit_message`, and `write_statement`. Judge settings override these. |
| `author_name` | `cp-sync[bot]` | Git author name. |
| `author_email` | `cp-sync@users.noreply.github.com` | Git author email; use your GitHub verified or noreply email if you want the commits attributed to you. |
| `committer_name`, `committer_email` | Match author | Git committer identity. |
| `state_file` | `.cp-sync/state.json` | Versioned resume state. Commit and retain this file. |
| `stats_readme` | Disabled | Set e.g. `README.md` to create/update only the section delimited by `cp-sync:stats` comments. Counts managed solution slots; excludes adopted legacy files and does not claim to count problems on the judge. |
| `dry_run` | `false` | Always preview even if the CLI/action doesn't request a preview. |

Settings on each judge:

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Set to `false` to skip the judge without requiring credentials. Omitted judges are disabled. |
| `handle`, `handle_env` | One required | Literal judge username, or name of an environment variable containing it. CSES also accepts a numeric user ID (quote numeric YAML values). |
| `mode` | `all-accepted` | Choose a mode from the table below. |
| `languages` | All | Case-insensitive list of normalized language names (`cpp`, `python`), file extensions without the dot, or exact upstream language labels. |
| `since` | Entire available history | Inclusive ISO date/time or Unix timestamp. A date alone means midnight UTC. |
| `max_submissions` | `0` | Maximum new commits per judge per run. Zero is unlimited; use a bounded value for first imports. Applies to archives, not API requests. |
| `path_template` | Judge layout below | Relative solution path; see placeholders below. |
| `commit_message` | `[{judge}] {problem_name} ({submission_id})` | Commit message template. |
| `write_statement` | `false` | Write `README.md` next to the solution if the adapter provides the statement and there is no README already. Raw HTML is kept if the judge returns HTML. HackerRank does not fetch statements. |
| `credentials` | Judge defaults | Map credential keys to **environment variable names**, never values (e.g. `credentials: {session: PERSONAL_LC_SESSION}`). Keys and default names are listed in the [judge guide](docs/judges.md). |
| `base_url` | Judge default | HTTPS origin with no path. Intended for trusted DMOJ-family installations; never send a session cookie to an origin you do not control or trust. |
| `contests` | `[]` | Additional HackerRank contest slugs. Practice (`master`) is always included. |
| `timezone` | `UTC` | IANA zone for timezone-less timestamps from CSES, Kattis, Timus, SPOJ, and CodeChef. Match the judge's displayed timezone; explicit offsets take precedence. |
| `legacy_commit_prefix` | Disabled | LeetCode-only migration in a latest mode. See below. |
| `public_only` | `false` | Codeforces-only, requires dry-run. Uses unsigned public APIs and previews accepted submission metadata; never downloads or writes code. |

### How a solution is selected

| Mode | What is kept |
| --- | --- |
| `all-accepted` | Every Accepted submission, with its own ID-named source file and commit. |
| `latest` | The newest Accepted submission per problem. |
| `latest-per-language` | The newest Accepted submission per problem and normalized language. |
| `best` | One Accepted submission per problem, ranked by higher score, then lower runtime, then lower memory, using metrics supplied by that judge. Missing metrics rank below known metrics. Ties use the newest submission time, then ID. Best is deterministic, not a claim about algorithmic complexity. |

The latest/best modes replace the *managed* previous file when a better match becomes available; Git retains the old version. An inaccessible or missing winning source is not marked archived, and a later run retries it instead of committing a placeholder. Mode or path changes are archive migrations: use a separate destination or explicitly migrate the tracked state, rather than expecting old managed files to be deleted.

### Layout and templates

```text
platforms/leetcode/0001-two-sum/<file>
platforms/codeforces/contests/1234-codeforces-round/A-problem-title/<file>
platforms/hackerrank/master/30-arrays/<file>
platforms/{judge}/{problem_id}/<file>       # Other judges
```

`{file}` is `<submission-id>.<ext>` in all-accepted, `solution-<lang>.<ext>` in latest-per-language, and `solution.<ext>` in best/latest. Use it unless you explicitly need another naming convention. Include `{submission_id}` or `{file}` in all-accepted mode to keep paths distinct. `{ext}` has no leading dot.

Both templates accept `judge`, `handle`, `mode`, `contest_id`, `contest_slug`, `contest_folder`, `problem_id`, `problem_index`, `problem_slug`, `problem_name`, `problem_folder`, `submission_id`, `language`, `lang`, `ext`, `file`, `url`, `problem_url`, `date`, `timestamp`, `score`, `runtime`, and `memory`. Use slugs/IDs rather than display labels and URLs in file paths. Exact score/runtime/memory units, where available, are judge-specific.

The engine orders one run's commits by submission time across judges. Existing submission IDs in the standard Codeforces and HackerRank layouts are recognized without creating duplicate commits. A non-fast-forward push retries once on top of upstream changes without forcing; overlapping archive edits may conflict, in which case rerun from a fresh checkout.

## Migrate the Competitive Programming Archive

For [the reference archive](https://github.com/RealThanhNguyxn/competitive-programming), use [its config](examples/competitive-programming.cp-sync.yml) and [its workflow](examples/competitive-programming.sync.yml). Copy them to `cp-sync.yml` and `.github/workflows/cp-sync.yml`, keep existing secrets and variables, and add the LeetCode account username as the `LEETCODE_HANDLE` variable. Disable the three previous sync workflows before enabling writes. Keep validation if you still maintain those scripts.

This migration keeps the existing layout. Codeforces and HackerRank skip already-tracked numeric submission IDs across their platform directories. LeetCode has no submission IDs in legacy paths, so the migration checks tracked solution paths against the latest original timestamp found in the legacy `[LeetCode Archive Sync]` commit history (`fetch-depth: 0` required). It preserves older tracked solutions and continues keeping the newest solution per language, not historical versions already overwritten by the old tool. It writes new commits under a different prefix, so the legacy checkpoint does not move. Existing platform READMEs and old metadata are untouched.

## Development

```sh
python -m pip install -e '.[test]'
python -m ruff check .
python -m unittest discover -s tests -v
```

[MIT License](LICENSE)

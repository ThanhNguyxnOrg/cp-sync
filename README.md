# Competitive Programming Sync

<p align="center">
  <img src=".github/assets/banner.png" alt="cp-sync: archive competitive programming submissions with their original timestamps">
</p>

Archive your competitive programming submissions on GitHub without leaving a browser extension or computer running. By default only Accepted submissions are eligible. Each archived submission gets its own commit with **both Git timestamps set to the original submission time**. A submission discovered later is appended to the branch with its original date; existing Git history is not rewritten. See [judge setup and coverage](docs/judges.md) before enabling an adapter.

## Quick start on GitHub

1. Copy the workflow below to `.github/workflows/cp-sync.yml` in your archive repository. **No `cp-sync.yml` config file is needed.** The example uses the `v1` release ref; it requires that release to exist. You can pin a published immutable tag or commit SHA instead.
2. In **Settings → Secrets and variables → Actions**, create the [repository variables and secrets](docs/judges.md#repository-variables-and-secrets) for the judges you use. A non-empty handle variable enables its judge. Leave everything else unset.
3. In **Actions → Sync competitive programming submissions**, manually run with **Preview without committing** selected. Check the planned paths, then run again without preview. Omit `schedule` until you are ready for scheduled writes.

<details>
<summary>Copy the workflow</summary>

```yaml
name: Sync competitive programming submissions

on:
  workflow_dispatch:
    inputs:
      dry_run:
        description: Preview without committing
        type: boolean
        default: true
  schedule:
    - cron: '20 0 * * *'

permissions:
  contents: write

concurrency:
  group: coding-solutions-sync-${{ github.repository }}-${{ github.ref }}
  cancel-in-progress: false

jobs:
  sync:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.ref_name }}
          fetch-depth: 0
      - uses: ThanhNguyxnOrg/cp-sync@v1
        with:
          dry-run: ${{ github.event_name == 'workflow_dispatch' && inputs.dry_run }}
          mode: ${{ vars.CP_SYNC_MODE }}
          path-template: ${{ vars.CP_SYNC_PATH_TEMPLATE }}
          verdicts: ${{ vars.CP_SYNC_VERDICTS }}
          statements: ${{ vars.CP_SYNC_STATEMENTS }}
          solution-header: ${{ vars.CP_SYNC_SOLUTION_HEADER }}
          leetcode-handle: ${{ vars.LEETCODE_HANDLE }}
          leetcode-session: ${{ secrets.LEETCODE_SESSION }}
          leetcode-csrf-token: ${{ secrets.LEETCODE_CSRF_TOKEN }}
          codeforces-handle: ${{ vars.CF_HANDLE }}
          codeforces-api-key: ${{ secrets.CF_API_KEY }}
          codeforces-api-secret: ${{ secrets.CF_API_SECRET }}
          atcoder-handle: ${{ vars.ATCODER_HANDLE }}
          hackerrank-handle: ${{ vars.HR_USERNAME }}
          hackerrank-cookie: ${{ secrets.HR_COOKIE }}
          dmoj-handle: ${{ vars.DMOJ_HANDLE }}
          dmoj-cookie: ${{ secrets.DMOJ_COOKIE }}
          vnoj-handle: ${{ vars.VNOJ_HANDLE }}
          vnoj-cookie: ${{ secrets.VNOJ_COOKIE }}
          cses-handle: ${{ vars.CSES_HANDLE }}
          cses-cookie: ${{ secrets.CSES_COOKIE }}
          aizu-handle: ${{ vars.AIZU_HANDLE }}
          library-checker-handle: ${{ vars.LIBRARY_CHECKER_HANDLE }}
          yukicoder-handle: ${{ vars.YUKICODER_HANDLE }}
          kattis-handle: ${{ vars.KATTIS_HANDLE }}
          kattis-token: ${{ secrets.KATTIS_TOKEN }}
          timus-handle: ${{ vars.TIMUS_HANDLE }}
          timus-password: ${{ secrets.TIMUS_PASSWORD }}
          spoj-handle: ${{ vars.SPOJ_HANDLE }}
          spoj-password: ${{ secrets.SPOJ_PASSWORD }}
          codechef-handle: ${{ vars.CODECHEF_HANDLE }}
          codechef-cookie: ${{ secrets.CODECHEF_COOKIE }}
```

</details>

The same workflow is available as [`examples/sync.yml`](examples/sync.yml).

### Schedule and timestamps

The example schedules a run at **00:20 UTC every day** on the default branch: shortly after LeetCode's 00:00 UTC daily rollover and off the top of the hour, when GitHub Actions is more likely to delay scheduled runs. Codeforces and AtCoder contests end at different times, so no daily cron matches them all. This workflow archives submissions, not newly published problems with no submissions. To change the schedule, edit `on.schedule[].cron` in your workflow (for example, `'35 15 * * *'` for 15:35 UTC daily), add another cron entry, or use **Run workflow** after a contest. Scheduled runs can start late.

The workflow time does not affect submission dates. Both Git dates use the judge's original UTC instant at Git's whole-second precision (stored with offset `+0000`). New state entries retain the source timestamp as ISO 8601 UTC, including fractional seconds when provided.

The workflow checks out a real branch, uses GitHub's built-in token with `contents: write`, and serializes runs. The token must be allowed to push to that branch; if it is protected, use a dedicated archive branch or set `push: 'false'` and run locally. Only run this action with credentials in a trusted workflow and checkout, never on untrusted pull-request contents. Use a private archive unless you intend to publish your solutions and have permission. Set `CP_SYNC_STATEMENTS` to `false` before publishing if you cannot redistribute problem text.

If preview finds no submissions, check that the handle variable is set, that your account has submissions matching the mode and verdict filter, and that the judge exposes their source. Read the judge-specific warnings and [credential refresh instructions](docs/judges.md#collecting-and-refreshing-browser-credentials). A preview that skips a judge is not proof that its credentials work.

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

## Optional action inputs and advanced YAML

Set these optional **repository variables** in the copy-paste workflow. If you write your own workflow, pass the corresponding action inputs under `with:` instead.

| Repository variable | Action input | Default and example |
| --- | --- | --- |
| `CP_SYNC_MODE` | `mode` | LeetCode: `latest-per-language`; other judges: `all-accepted`. Set `all-accepted` with `CP_SYNC_VERDICTS=all` to keep all available attempts for every judge. |
| `CP_SYNC_PATH_TEMPLATE` | `path-template` | The layouts below; e.g. `archive/{judge}/{problem_id}/{file}`. |
| `CP_SYNC_VERDICTS` | `verdicts` | `accepted`; use `all` for all available completed attempts or e.g. `accepted,wrong_answer`. |
| `CP_SYNC_STATEMENTS` | `statements` | `true`; use `false` to skip problem READMEs. |
| `CP_SYNC_SOLUTION_HEADER` | `solution-header` | `false`; use `true` to add problem/submission links, verdict, language, runtime/memory and original date as comments in supported languages. |

For per-judge options, put an optional [advanced config](examples/cp-sync.yml) at `cp-sync.yml` in the archive root, or set the action's `config` input to another path. A non-empty handle input replaces YAML's `handle` or `handle_env` and enables that judge even if YAML marks it disabled. Non-empty credential inputs replace just their matching YAML credential mappings. Empty inputs leave YAML unchanged. The CLI still reads YAML by default.

If you check out the archive into a subdirectory (for example, with `actions/checkout` and `path: archive`), pass `repository-path: archive`. Relative `config` paths and automatic `cp-sync.yml` discovery use that checkout root; pushes go to that checkout's `origin`.

### YAML configuration reference

Top-level settings:

| Key | Default | Meaning |
| --- | --- | --- |
| `judges` | Empty | Map of judge names to configuration. At least one judge must be configured through YAML or action handle inputs. See the [judge guide](docs/judges.md#repository-variables-and-secrets) for all names. |
| `defaults` | Empty | Defaults for `mode`, `verdicts`, `languages`, `since`, `max_submissions`, `path_template`, `commit_message`, `write_statement`, and `solution_header`. Judge settings override these. |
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
| `mode` | `latest-per-language` for LeetCode, `all-accepted` otherwise | Choose a mode from the table below. |
| `verdicts` | `accepted` | `all`, a comma-separated list, or a YAML list of verdicts, for example `[accepted, wrong_answer]`. Unjudged/pending submissions are left for later. |
| `languages` | All | Case-insensitive list of normalized language names (`cpp`, `python`), file extensions without the dot, or exact upstream language labels. |
| `since` | Entire available history | Inclusive ISO date/time or Unix timestamp. A date alone means midnight UTC. |
| `max_submissions` | `0` | Maximum new commits per judge per run. Zero is unlimited; use a bounded value for first imports. Applies to archives, not API requests. |
| `path_template` | Judge layout below | Relative solution path; see placeholders below. |
| `commit_message` | `[{judge}] {problem_name} ({submission_id})` | Commit message template. |
| `write_statement` | `true` | Write `README.md` next to the solution if available. Include title, problem link, and limits/tags/difficulty when available. Existing READMEs are never overwritten. |
| `solution_header` | `false` | Add metadata in language-appropriate comments. Unknown or unsupported languages retain unmodified source; existing managed solutions are not rewritten just to add headers. |
| `credentials` | Judge defaults | Map credential keys to **environment variable names**, never values (e.g. `credentials: {session: PERSONAL_LC_SESSION}`). Keys and default names are listed in the [judge guide](docs/judges.md). |
| `base_url` | Judge default | HTTPS origin with no path. Intended for trusted DMOJ-family installations; never send a session cookie to an origin you do not control or trust. |
| `contests` | `[]` | Additional HackerRank contest slugs. Practice (`master`) is always included. |
| `timezone` | `UTC`; Timus: `Asia/Yekaterinburg`; CodeChef: `Asia/Kolkata` | IANA zone for timezone-less timestamps from CSES, Kattis, Timus, SPOJ, and CodeChef. Match the judge's displayed timezone; explicit offsets take precedence. AtCoder uses Unix time, and yukicoder's timezone-less timestamps are interpreted as Japan Standard Time. |
| `legacy_commit_prefix` | Disabled | LeetCode-only migration in a latest mode. See below. |
| `public_only` | `false` | Codeforces-only, requires dry-run. Uses unsigned public APIs and previews accepted submission metadata; never downloads or writes code. |

### How a solution is selected

| Mode | What is kept |
| --- | --- |
| `all-accepted` | Every matching submission, with its own ID-named source file and commit. With `verdicts: all`, this keeps all completed attempts whose source is accessible. |
| `latest` | The newest matching submission per problem and verdict. |
| `latest-per-language` | The newest matching submission per problem, verdict and normalized language. |
| `best` | One Accepted submission per problem, ranked by lower runtime, then lower memory. Missing metrics rank below known metrics; ties and submissions without metrics use the newest original timestamp, then ID. Non-Accepted verdicts are never eligible. |

Modes keep separate state. If switching modes would reuse a managed filename (for example, both `best` and `latest` can write `solution.cpp`), choose a different `path_template` such as `platforms/{judge}/{mode}/{problem_id}/{file}` for the new mode. Changing modes does not delete or migrate earlier archives. Include a distinct problem directory to keep each statement separate; switching on statements does not by itself revisit already archived submissions.

The latest/best modes replace the *managed* previous file when a better match becomes available; Git retains the old version. An inaccessible or missing winning source is not marked archived, and a later run retries it instead of committing a placeholder. Mode or path changes are archive migrations: use a separate destination or explicitly migrate the tracked state, rather than expecting old managed files to be deleted.

### Layout and templates

```text
platforms/leetcode/0001-two-sum/<file>
platforms/codeforces/contests/1234-codeforces-round/A-problem-title/<file>
platforms/hackerrank/master/30-arrays/<file>
platforms/{judge}/{problem_id}/<file>       # Other judges
```

`{file}` is `<submission-id>.<ext>` in all-accepted, `solution-<lang>.<ext>` in latest-per-language, and `solution.<ext>` in best/latest. LeetCode uses `solution.<ext>` in latest-per-language to match the reference archive. Use `{file}` unless you need another naming convention. Include `{submission_id}` or `{file}` in all-accepted mode to keep paths distinct. `{ext}` has no leading dot. Non-Accepted files get an automatic verdict suffix, e.g. `123-wrong_answer.cpp`, even with custom templates, so they never replace accepted solutions.

Both templates accept `judge`, `handle`, `mode`, `contest_id`, `contest_slug`, `contest_folder`, `problem_id`, `problem_index`, `problem_slug`, `problem_name`, `problem_folder`, `submission_id`, `verdict`, `language`, `lang`, `ext`, `file`, `url`, `problem_url`, `date`, `timestamp`, `score`, `runtime`, and `memory`. Use slugs/IDs rather than display labels and URLs in file paths. Exact score/runtime/memory units, where available, are judge-specific.

Sync state is checked before downloading selected source, and statements are cached per problem during each run. Public history may still be rescanned so older backfills, broadened verdict filters and previously unavailable source can be discovered. If a judge denies a statement, source can still be archived.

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

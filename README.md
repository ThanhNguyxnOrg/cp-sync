# Competitive Programming Sync

<p align="center">
  <img src=".github/assets/banner.png" alt="cp-sync: archive competitive programming submissions with their original timestamps">
</p>

Archive your competitive programming submissions on GitHub without leaving a browser extension or computer running. By default only Accepted submissions are eligible. Each archived submission gets its own commit with **both Git timestamps set to the original submission time**. A submission discovered later is appended to the branch with its original date; existing Git history is not rewritten. See [judge setup and coverage](docs/judges.md) before enabling an adapter.

## Usage

1. Copy this workflow to `.github/workflows/cp-sync.yml` in your archive repository. No separate config file is needed.
2. Keep only the judges you use. Add inputs for any other judge from the [input reference](#judge-input-reference), then follow [Setup](#setup) to collect and test your credentials.

```yaml
name: Sync competitive programming submissions

on:
  workflow_dispatch:
  schedule:
    - cron: '20 0 * * *'

permissions:
  contents: write

jobs:
  sync:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          ref: ${{ github.ref_name }}
          fetch-depth: 0
      - name: Competitive Programming Sync
        uses: ThanhNguyxnOrg/cp-sync@v1.0.1
        with:
          leetcode-handle: ${{ vars.LEETCODE_HANDLE }}
          leetcode-session: ${{ secrets.LEETCODE_SESSION }}
          leetcode-csrf-token: ${{ secrets.LEETCODE_CSRF_TOKEN }}
          codeforces-handle: ${{ vars.CF_HANDLE }}
          codeforces-api-key: ${{ secrets.CF_API_KEY }}
          codeforces-api-secret: ${{ secrets.CF_API_SECRET }}
```

Download [`examples/sync.yml`](examples/sync.yml) for this minimal setup or [`examples/sync-all-judges.yml`](examples/sync-all-judges.yml) for a template with every judge, optional repository variables, a manual preview switch, and serialized runs. The examples pin `@v1.0.1`; use `@v1` to follow stable releases in the v1 series after the major tag is promoted. See the [changelog](CHANGELOG.md) for release changes.

## Setup

1. Follow the [judge-by-judge instructions](docs/judges.md#repository-variables-and-secrets) to find your handle and collect any required cookies, API keys, token, or password. Test with one judge first.
2. In the **archive repository**, go to **Settings → Secrets and variables → Actions**. Under **Variables → New repository variable**, save the exact handle name from the table. Under **Secrets → New repository secret**, save each credential separately. Do not put credential values in the workflow, a repository variable, or a screenshot.
3. With the minimal example, add `dry-run: 'true'` under the action's `with:` and commit the workflow to the default branch. Go to **Actions → Sync competitive programming submissions → Run workflow**, choose your archive branch, then open **Competitive Programming Sync** in the job log. With the all-judges example, select **Preview without committing** instead.
4. Look for `Would archive platforms/<judge>/...` for a submission you recognize. A green check or a zero count alone does not verify that judge. See [first-run checks and troubleshooting](docs/judges.md#verify-a-first-run) before removing the dry-run input or unchecking the preview box to enable writes.

### Schedule and timestamps

The example schedules a run at **00:20 UTC every day** on the default branch: shortly after LeetCode's 00:00 UTC daily rollover and off the top of the hour, when GitHub Actions is more likely to delay scheduled runs. Codeforces and AtCoder contests end at different times, so no daily cron matches them all. This workflow archives submissions, not newly published problems with no submissions. To change the schedule, edit `on.schedule[].cron` in your workflow (for example, `'35 15 * * *'` for 15:35 UTC daily), add another cron entry, or use **Run workflow** after a contest. Scheduled runs can start late.

The workflow time does not affect submission dates. Both Git dates use the judge's original UTC instant at Git's whole-second precision (stored with offset `+0000`). New state entries retain the source timestamp as ISO 8601 UTC, including fractional seconds when provided.

The workflow checks out a real branch and uses GitHub's built-in token with `contents: write`. The token must be allowed to push to that branch; if it is protected, use a dedicated archive branch or set `push: 'false'` and run locally. Only run this action with credentials in a trusted workflow and checkout, never on untrusted pull-request contents. Use a private archive unless you intend to publish your solutions and have permission. Set `statements: 'false'` before publishing if you cannot redistribute problem text.

If preview finds no submissions, check that the handle variable is set, that your account has submissions matching the mode and verdict filter, and that the judge exposes their source. Read the judge-specific warnings and [credential refresh instructions](docs/judges.md#collecting-and-refreshing-browser-credentials). A preview that skips a judge is not proof that its credentials work.

## One-time local import

Import existing SPOJ, VNOJ, or DMOJ submissions without setting up recurring sync. The [one-time local import guide](docs/judges.md#one-time-local-import) has commands for Windows (PowerShell) and macOS/Linux (Bash), including how to choose Chrome or Edge for SPOJ and VNOJ sign-in.

## CLI

The package works outside Actions on Python 3.11+ with Git:

```sh
python -m venv /path/outside/archive/venv
/path/outside/archive/venv/bin/pip install 'git+https://github.com/ThanhNguyxnOrg/cp-sync.git'
cd /path/to/archive
/path/outside/archive/venv/bin/python -m cp_sync --config cp-sync.yml --dry-run
/path/outside/archive/venv/bin/python -m cp_sync --config cp-sync.yml
```

Set judge credentials in the environment before invoking the CLI. The archive worktree must be clean before writing. The CLI makes local commits by default, and accepts `--push` to push to the checked-out branch on `origin`. `--workspace` changes the Git workspace; `--config` is relative to the directory where the CLI was invoked. Preview contacts the judges and fetches source but writes no files, commits or refs.

## Options

Add only the options you want beneath the judge inputs in the action step's `with:` block. For example, to keep all available attempts in a custom layout without copying problem statements:

```yaml
          mode: all-accepted
          verdicts: all
          statements: 'false'
          path-template: 'archive/{judge}/{problem_id}/{file}'
```

The [all-judges template](examples/sync-all-judges.yml) also maps these options to optional repository variables.

| Repository variable | Action input | Default and example |
| --- | --- | --- |
| `CP_SYNC_MODE` | `mode` | `best`: one optimal Accepted solution per problem. Set `best-per-language` for one per language, or `all-accepted` for every Accepted submission. Combine `all-accepted` with `CP_SYNC_VERDICTS=all` to keep all completed attempts with accessible source. |
| `CP_SYNC_PATH_TEMPLATE` | `path-template` | The layouts below; e.g. `archive/{judge}/{problem_id}/{file}`. |
| `CP_SYNC_VERDICTS` | `verdicts` | `accepted`; use `all` for all available completed attempts or e.g. `accepted,wrong_answer`. |
| `CP_SYNC_STATEMENTS` | `statements` | `true`; use `false` to skip problem READMEs. |
| — | `statement-image-limit` | Defaults to `100` if not set in YAML. Use `0` to disable image requests or `unlimited` to remove the per-run request cap. |
| `CP_SYNC_SOLUTION_HEADER` | `solution-header` | `false`; use `true` to add problem/submission links, verdict, language, runtime/memory and original date as comments in supported languages. |
| — | `dry-run` | `false`; use `true` to preview without writing commits. |
| — | `push` | `true`; use `false` to keep commits in the local checkout. |
| — | `config` | Reads `cp-sync.yml` if present. Set another path to load it instead. |
| — | `repository-path` | `.`; set the relative path if the archive was checked out into a subdirectory. |
| — | `commit-author-name`, `commit-author-email` | Workflow actor and GitHub noreply email. Override both to keep one account as the author across manual and scheduled runs. |

### Judge input reference

For each judge, pass the listed action input under `with:` using the corresponding `${{ vars.NAME }}` or `${{ secrets.NAME }}` expression. Judge inputs are unset by default: set a handle to enable that judge, or configure it in advanced YAML. The [judge setup guide](docs/judges.md#repository-variables-and-secrets) explains how to obtain the values.

| Judge | Handle input → repository variable | Credential inputs → repository secrets |
| --- | --- | --- |
| LeetCode | `leetcode-handle` → `vars.LEETCODE_HANDLE` | `leetcode-session` → `secrets.LEETCODE_SESSION`<br>`leetcode-csrf-token` → `secrets.LEETCODE_CSRF_TOKEN` |
| Codeforces / Gym | `codeforces-handle` → `vars.CF_HANDLE` | `codeforces-api-key` → `secrets.CF_API_KEY`<br>`codeforces-api-secret` → `secrets.CF_API_SECRET` |
| AtCoder | `atcoder-handle` → `vars.ATCODER_HANDLE` | None |
| HackerRank | `hackerrank-handle` → `vars.HR_USERNAME` | `hackerrank-cookie` → `secrets.HR_COOKIE` |
| DMOJ | `dmoj-handle` → `vars.DMOJ_HANDLE` | `dmoj-token` → `secrets.DMOJ_TOKEN` or `dmoj-cookie` → `secrets.DMOJ_COOKIE` |
| VNOJ ([self-hosted runner recommended](docs/judges.md#optional-self-hosted-runner-for-spoj-and-vnoj)) | `vnoj-handle` → `vars.VNOJ_HANDLE` | `vnoj-cookie` → `secrets.VNOJ_COOKIE` |
| CSES | `cses-handle` → `vars.CSES_HANDLE` | `cses-cookie` → `secrets.CSES_COOKIE` |
| Aizu Online Judge | `aizu-handle` → `vars.AIZU_HANDLE` | None |
| Library Checker | `library-checker-handle` → `vars.LIBRARY_CHECKER_HANDLE` | None |
| yukicoder | `yukicoder-handle` → `vars.YUKICODER_HANDLE` | None |
| [Kattis](docs/judges.md#kattis-experimental) | `kattis-handle` → `vars.KATTIS_HANDLE` | `kattis-cookie` → `secrets.KATTIS_COOKIE` (tried first), `kattis-password` → `secrets.KATTIS_PASSWORD`; legacy `kattis-token` → `secrets.KATTIS_TOKEN` is ignored |
| [Timus](docs/judges.md#timus-experimental) | `timus-handle` → `vars.TIMUS_HANDLE` (numeric author ID) | `timus-judge-id` → `secrets.TIMUS_JUDGE_ID` (full Judge ID)<br>`timus-password` → `secrets.TIMUS_PASSWORD` |
| SPOJ ([self-hosted runner recommended](docs/judges.md#optional-self-hosted-runner-for-spoj-and-vnoj)) | `spoj-handle` → `vars.SPOJ_HANDLE` | `spoj-cookie` → `secrets.SPOJ_COOKIE` (preferred), or `spoj-password` → `secrets.SPOJ_PASSWORD` |
| CodeChef | `codechef-handle` → `vars.CODECHEF_HANDLE` | `codechef-cookie` → `secrets.CODECHEF_COOKIE` |
| [Kilonova](docs/judges.md#kilonova-experimental) | `kilonova-handle` → `vars.KILONOVA_HANDLE` | `kilonova-session` → `secrets.KILONOVA_SESSION` |

For problems submitted on NeetCode, see [NeetCode's own GitHub sync](docs/judges.md#neetcode). Problems submitted on LeetCode still sync through the LeetCode adapter.

SPOJ and VNOJ can return a Cloudflare challenge on GitHub-hosted runners. If submission history is blocked, cp-sync skips the judge for that run. In the [local one-time importer](docs/judges.md#one-time-local-import), the visible browser tab stays open briefly for verification; complete any check yourself if prompted. Signing in or self-hosting does not guarantee access to SPOJ history or DMOJ source pages.

### Advanced YAML

For per-judge options, put an optional [advanced config](examples/cp-sync.yml) at `cp-sync.yml` in the archive root, or set the action's `config` input to another path. A non-empty handle input replaces YAML's `handle` or `handle_env` and enables that judge even if YAML marks it disabled. Non-empty credential inputs replace just their matching YAML credential mappings. Empty inputs leave YAML unchanged. The CLI still reads YAML by default.

If you check out the archive into a subdirectory (for example, with `actions/checkout` and `path: archive`), pass `repository-path: archive`. Relative `config` paths and automatic `cp-sync.yml` discovery use that checkout root; pushes go to that checkout's `origin`.

### YAML configuration reference

Top-level settings:

| Key | Default | Meaning |
| --- | --- | --- |
| `judges` | Empty | Map of judge names to configuration. At least one judge must be configured through YAML or action handle inputs. See the [judge guide](docs/judges.md#repository-variables-and-secrets) for all names. |
| `defaults` | Empty | Defaults for `mode`, `verdicts`, `languages`, `since`, `max_submissions`, `path_template`, `commit_message`, `write_statement`, and `solution_header`. Judge settings override these. |
| `author_name` | Workflow actor in Actions; `cp-sync[bot]` in the CLI | Git author name. The `commit-author-name` input wins over this setting. |
| `author_email` | `<actor_id>+<actor>@users.noreply.github.com` in Actions; `cp-sync@users.noreply.github.com` in the CLI | Git author email; use your GitHub verified or noreply email for attribution. The `commit-author-email` input wins over this setting. |
| `committer_name`, `committer_email` | Match author | Git committer identity. |
| `state_file` | `.cp-sync/state.json` | Versioned resume state. Commit and retain this file. |
| `stats_readme` | Disabled | Set e.g. `README.md` to create/update only the section delimited by `cp-sync:stats` comments. Counts managed solution slots; excludes adopted legacy files and does not claim to count problems on the judge. |
| `dry_run` | `false` | Always preview even if the CLI/action doesn't request a preview. |
| `fail_on_judge_error` | `false` | Report judge setup, history, or source errors as a nonzero exit after processing other judges and pushing their successful commits. By default these errors warn and defer the affected judge. Git, configuration, and archive conflicts still fail the run. |

Settings on each judge:

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Set to `false` to skip the judge without requiring credentials. Omitted judges are disabled. |
| `handle`, `handle_env` | One required | Literal judge username, or name of an environment variable containing it. CSES also accepts a numeric user ID (quote numeric YAML values). |
| `mode` | `best` for every judge | Choose a mode from the table below. |
| `verdicts` | `accepted` | `all`, a comma-separated list, or a YAML list of verdicts, for example `[accepted, wrong_answer]`. Unjudged/pending submissions are left for later. |
| `languages` | All | Case-insensitive list of normalized language names (`cpp`, `python`), file extensions without the dot, or exact upstream language labels. |
| `since` | Entire available history | Inclusive ISO date/time or Unix timestamp. A date alone means midnight UTC. |
| `max_submissions` | `0` | Maximum new commits per judge per run. Zero is unlimited; use a bounded value for first imports. Applies to archives, not API requests. |
| `path_template` | Judge layout below | Relative solution path; see placeholders below. |
| `commit_message` | `{summary}` | Commit message template. Defaults to the judge, problem ID and title, then available runtime and memory. |
| `write_statement` | `true` | Write `README.md` next to the solution if available. Include title, problem link, and limits/tags/difficulty when available. LeetCode statement bodies are converted to Markdown. Existing READMEs are never overwritten. |
| `solution_header` | `false` | Add metadata in language-appropriate comments. Unknown or unsupported languages retain unmodified source; existing managed solutions are not rewritten just to add headers. |
| `credentials` | Judge defaults | Map credential keys to **environment variable names**, never values (e.g. `credentials: {session: PERSONAL_LC_SESSION}`). Keys and default names are listed in the [judge guide](docs/judges.md). |
| `browser_profile` | Disabled | SPOJ, VNOJ and DMOJ only: opt in to a dedicated browser profile for [local or self-hosted runs](docs/judges.md#optional-browser-profile-for-spoj-and-vnoj-local-or-self-hosted). |
| `browser_channel` | Bundled Chromium | With `browser_profile`, choose an installed `chrome`, `chrome-beta`, `msedge`, or `msedge-beta`. |
| `browser_cdp_url` | Disabled | SPOJ, VNOJ and DMOJ only: attach to a local browser you started with `--remote-debugging-port` ([guide](docs/judges.md#attaching-to-a-browser-you-started)). Cannot be combined with `browser_profile` or `browser_channel`. |
| `browser_headless` | `true` | In browser-profile mode, set to `false` to show the browser window during sync. |
| `base_url` | Judge default | HTTPS origin with no path. Intended for trusted DMOJ-family installations; never send a session cookie to an origin you do not control or trust. |
| `contests` | `[]` | Additional HackerRank contest slugs. Practice (`master`) is always included. |
| `timezone` | `UTC`; Timus: `Asia/Yekaterinburg`; CodeChef: `Asia/Kolkata` | IANA zone for timezone-less timestamps from CSES, Kattis, Timus, SPOJ, and CodeChef. Match the judge's displayed timezone; explicit offsets take precedence. AtCoder uses Unix time, and yukicoder's timezone-less timestamps are interpreted as Japan Standard Time. |
| `legacy_commit_prefix` | Disabled | LeetCode-only migration in a latest mode. See below. |
| `public_only` | `false` | Codeforces-only, requires dry-run. Uses unsigned public APIs and previews accepted submission metadata; never downloads or writes code. |

### How a solution is selected

| Mode | What is kept |
| --- | --- |
| `best` (default) | One primary Accepted solution per problem. Programming-language submissions take priority over plain-text answers; then lower runtime, lower memory, and the earliest submission win. Missing metrics rank below known ones. A displaced plain-text file is removed only if its contents match the Text submission. |
| `best-per-language` | One Accepted solution per problem and normalized language, ranked by runtime, memory, and submission time within each language. |
| `all-accepted` | Every matching submission, with its own ID-named source file and commit. With `verdicts: all`, this keeps all completed attempts whose source is accessible. |
| `latest` | The newest matching submission per problem and verdict. |
| `latest-per-language` | The newest matching submission per problem, verdict and normalized language. |

Modes keep separate state. Changing modes alone does not migrate earlier archives. If a custom template would reuse a path across modes, use a distinct path such as `platforms/{judge}/{mode}/{problem_id}/{file}`. Include a distinct problem directory to keep each statement separate; switching on statements does not by itself revisit archived submissions.

The latest/best modes replace the *managed* previous file when a better match becomes available. Solutions preserved by layout migration also retain their own archived path. An inaccessible or missing winning source is not marked archived and retries later.

### Migrating an existing archive

Set the top-level `migrate_layout: true` and check out full Git history. This runs reconciliation instead of normal sync. Start with a dry-run; it reports renames, verified superseded text-answer removals, paths left unmatched, state remaps, and actual statement availability without writing files or committing. Reconciliation keeps tracked program sources in their existing problem folders and leaves ambiguous matches unchanged. For older LeetCode folders with multiple solutions, it checks authenticated submission content, language and, when needed to distinguish identical sources, the Git author timestamp.

`migration_statement_limit` (default 25 per judge) and `migration_match_limit` (default 600 source lookups per judge for LeetCode and Timus) bound each run; use 0 to disable that work. A write run checkpoints its progress so subsequent runs can resume. Missing statements are retried. To refresh generated HackerRank HTML from a specific earlier import, set `migration_refresh_from` to the full SHA just before that import: only HackerRank READMEs added after that commit that still contain the legacy challenge HTML wrapper are eligible for replacement. Migration also repairs affected example blocks in generated Codeforces READMEs when they match the original statement. Both repairs share the per-judge limit and take priority over missing READMEs. Disable migration to resume normal sync.

New problem READMEs save supported remote images under the problem's `images/` directory. In migration mode, existing problem READMEs are also processed after statement replacement and backfill. Set `statement_image_limit: unlimited` to attempt the whole eligible image backlog in one run. The default is 100 image HTTP requests per run; use 0 to disable requests. The optional Action input `statement-image-limit` overrides the YAML setting.

Downloads are paced, back off from blocked hosts, and only store supported raster images and validated SVG files up to 5 MiB. Raster signatures determine the saved extension even if a server advertises a different supported raster type or `application/octet-stream`. SVG must be served as SVG and parse as XML with an SVG root, no scripts, event attributes, or foreign objects, and only fragment or embedded raster references in `href` attributes. The standard external SVG 1.1 declaration is removed before validation; other document type declarations are rejected. Unavailable or unsupported images retain their remote links, and migration can retry them on a later run.

### Layout and templates

```text
platforms/leetcode/0001-two-sum/<file>
platforms/codeforces/contests/1234-codeforces-round/A-problem-title/<file>
platforms/hackerrank/master/30-arrays/<file>
platforms/{judge}/<problem-id>-<title-slug>/<file>  # Other judges
```

`{file}` is `solution.<ext>` in best mode and `solution-<submission-id>.<ext>` in every other mode. New default problem folders for other judges use the ID and title slug without repeating a title that already matches the ID; existing ID-only folders are reused. A problem README includes its title, original link, and available limits, difficulty, and tags. An optional solution header adds title, links, submission ID, verdict, language, metrics, and UTC date using the source language's comment syntax.

Use `{file}` unless you need another naming convention. Include `{submission_id}` or `{file}` in all-accepted mode to keep paths distinct. `{ext}` has no leading dot. With custom templates, non-Accepted files get an automatic verdict suffix, e.g. `123-wrong_answer.cpp`, so they never replace accepted solutions.

Both templates accept `judge`, `handle`, `mode`, `contest_id`, `contest_slug`, `contest_folder`, `problem_id`, `problem_index`, `problem_slug`, `problem_name`, `problem_folder`, `submission_id`, `verdict`, `language`, `lang`, `ext`, `file`, `url`, `problem_url`, `date`, `timestamp`, `score`, `runtime`, and `memory`. Use slugs/IDs rather than display labels and URLs in file paths. Exact score/runtime/memory units, where available, are judge-specific.

`{title}` aliases `{problem_name}`, and `{runtime_percentile}` and `{memory_percentile}` expose the raw percentiles when available. The commit-only `{summary}` renders subjects such as `[LeetCode] 3860. Resulting String After Adjacent Removals - Runtime 432 ms (22.80%), Memory 22.2 MB (98.08%)`. It omits unavailable metrics and percentiles, and adds the verdict before the metrics for non-Accepted attempts.

Sync state is checked before downloading selected source, and statements are cached per problem during each run. Public history may still be rescanned so older backfills, broadened verdict filters and previously unavailable source can be discovered. If a judge denies a statement, source can usually still be archived. DMOJ requires the statement when `write_statement` is enabled, including in dry runs.

Keep `.cp-sync/state.json` tracked when deleting an archived solution. The same submission will not be downloaded or committed again for the same judge, handle, and mode; a newer eligible submission can still replace it in a latest or best mode. To re-sync a deleted cp-sync solution, remove its matching entry from the state file and commit that change before running sync again. Legacy LeetCode paths also remain recorded in the checkpoint commit, even if their files are later deleted.

If the entire tracked state file is accidentally deleted in a commit, cp-sync restores it from the latest version available in the current branch history without reimporting solutions recorded there. If there are no new submissions, it only commits the restored state. Use a full checkout (`fetch-depth: 0`) for recovery. To deliberately start fresh, commit an empty state (`{"version":1,"archives":{}}`) or use a new state path and archive destination instead of deleting the state file.

The engine orders one run's commits by submission time across judges. Existing submission IDs in the standard Codeforces and HackerRank layouts are recognized without creating duplicate commits. A non-fast-forward push retries once on top of upstream changes without forcing; overlapping archive edits may conflict, in which case rerun from a fresh checkout.

## Migrate the Competitive Programming Archive

For [the reference archive](https://github.com/RealThanhNguyxn/competitive-programming), use [its config](examples/competitive-programming.cp-sync.yml) and [its workflow](examples/competitive-programming.sync.yml). Copy them to `cp-sync.yml` and `.github/workflows/cp-sync.yml`, keep existing secrets and variables, and add the LeetCode account username as the `LEETCODE_HANDLE` variable. Disable the three previous sync workflows before enabling writes. Keep validation if you still maintain those scripts.

This migration keeps the existing layout. Codeforces and HackerRank skip already-tracked numeric submission IDs across their platform directories; when migrating, keep any seeded state entries so those IDs remain known after file deletion. LeetCode has no submission IDs in legacy paths, so the migration checks solution paths and the timestamp in the latest legacy `[LeetCode Archive Sync]` commit (`fetch-depth: 0` required). The checkpoint tree also covers paths deleted since that commit. It preserves older tracked solutions and continues keeping the newest solution per language, not historical versions already overwritten by the old tool. It writes new commits under a different prefix, so the legacy checkpoint does not move. Existing platform READMEs and old metadata are untouched.

## Development

```sh
python -m pip install -e '.[test]'
python -m ruff check .
python -m unittest discover -s tests -v
```

[MIT License](LICENSE)

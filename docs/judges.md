# Judge setup and coverage

Only use credentials for **your own account**. Session cookies can act as your account while valid. Do not paste credentials into a terminal command, a chat, a screenshot, or version control. Keep them limited to the HTTPS judge origin and store them only as Actions secrets.

## Repository variables and secrets

With the [minimal workflow](../examples/sync.yml), add the [action inputs](../README.md#judge-input-reference) for each judge you use. You can also copy the [all-judges template](../examples/sync-all-judges.yml) with those inputs already listed. Add a repository **variable** for each handle and repository **secrets** only for judges you enable. Leave unused names unset; no separate YAML file is required.

| Judge (YAML key) | Repository variable and where to find its value | Repository secrets and where to get them |
| --- | --- | --- |
| LeetCode (`leetcode`) | `LEETCODE_HANDLE`: your profile username | `LEETCODE_SESSION`, `LEETCODE_CSRF_TOKEN`: [browser cookies](#leetcode) |
| Codeforces, including Gym (`codeforces`) | `CF_HANDLE`: your profile handle | `CF_API_KEY`, `CF_API_SECRET`: [Codeforces API settings](#codeforces) |
| AtCoder (`atcoder`) | `ATCODER_HANDLE`: your [AtCoder user ID](#atcoder) | None |
| HackerRank (`hackerrank`) | `HR_USERNAME`: your community username | `HR_COOKIE`: [community session cookie](#hackerrank-experimental) |
| DMOJ (`dmoj`) | `DMOJ_HANDLE`: your DMOJ username | `DMOJ_TOKEN`: [DMOJ API token](#dmoj-and-vnoj-vnoj-experimental), or `DMOJ_COOKIE`: signed-in Cookie header value |
| VNOJ (`vnoj`) | `VNOJ_HANDLE`: your VNOJ username | `VNOJ_COOKIE`: [VNOJ Cookie header value](#dmoj-and-vnoj-vnoj-experimental) |
| CSES (`cses`) | `CSES_HANDLE`: the [account name or numeric user ID](#cses-experimental) shown by CSES | `CSES_COOKIE`: [CSES Cookie header value](#cses-experimental) |
| Aizu Online Judge (`aizu`) | `AIZU_HANDLE`: your [Aizu user ID](#aizu-online-judge) | None |
| Library Checker (`library-checker`) | `LIBRARY_CHECKER_HANDLE`: your [Library Checker username](#library-checker) | None |
| yukicoder (`yukicoder`) | `YUKICODER_HANDLE`: the [numeric ID in your profile URL](#yukicoder-experimental) | None |
| Kattis (`kattis`) | `KATTIS_HANDLE`: your [Open Kattis username](#kattis-experimental) | `KATTIS_COOKIE`: signed-in cookie; alternatively, `KATTIS_PASSWORD`: your Open Kattis password |
| Timus (`timus`) | `TIMUS_HANDLE`: your numeric author ID | `TIMUS_JUDGE_ID`: private full [Judge ID](#timus-experimental); `TIMUS_PASSWORD`: your Timus account password |
| SPOJ (`spoj`) | `SPOJ_HANDLE`: your [SPOJ username](#spoj-experimental) | `SPOJ_COOKIE`: signed-in source request [Cookie header value](#spoj-experimental); alternatively, `SPOJ_PASSWORD`: your SPOJ account password |
| CodeChef (`codechef`) | `CODECHEF_HANDLE`: your [CodeChef username](#codechef-experimental) | `CODECHEF_COOKIE`: [CodeChef Cookie header value](#codechef-experimental) |
| Kilonova (`kilonova`) | `KILONOVA_HANDLE`: your [Kilonova username](#kilonova-experimental) | `KILONOVA_SESSION`: [signed-in `kn-sessionid` cookie value](#kilonova-experimental) |

## Credential keys for advanced YAML and CLI use

| Judge | Credential keys → default environment variables | History and source |
| --- | --- | --- |
| LeetCode | `session` → `LEETCODE_SESSION`; `csrf` → `LEETCODE_CSRF_TOKEN` | Authenticated GraphQL, listing via `submissionList`, code via `submissionDetails`. |
| Codeforces | `api_key` → `CF_API_KEY`; `api_secret` → `CF_API_SECRET` | Signed `user.status` lists history without source, then requests source for selected submissions with `includeSources=true`. |
| AtCoder | None | AtCoder Problems index for history, official public submission pages for code. |
| HackerRank | `cookie` → `HR_COOKIE` | Undocumented authenticated community REST history and per-submission detail. |
| DMOJ | `token` → `DMOJ_TOKEN`; `cookie` → `DMOJ_COOKIE` (fallback) | DMOJ API v2 with user/verdict filters and authenticated raw code. |
| VNOJ | `cookie` → `VNOJ_COOKIE` | DMOJ-family API v2 and authenticated raw code. |
| CSES | `cookie` → `CSES_COOKIE` | Undocumented logged-in task and result pages. |
| Aizu Online Judge | None | Public submission records and public source reviews. |
| Library Checker | None | Official v3 API for history and public source. |
| yukicoder | None | Public HTML submission list and linked raw source. |
| Kattis | `cookie` → `KATTIS_COOKIE`; `password` → `KATTIS_PASSWORD` | Web session, user submission tab, and raw download links. |
| Timus | `judge_id` → `TIMUS_JUDGE_ID`, `password` → `TIMUS_PASSWORD` | Author status pages and authenticated source form. |
| SPOJ | `cookie` → `SPOJ_COOKIE`; `password` → `SPOJ_PASSWORD` | User status pages and authenticated source downloads. The password form is used only when no Cookie header is supplied. |
| CodeChef | `cookie` → `CODECHEF_COOKIE` | Account-scoped problem status pages and plaintext source. |
| Kilonova | `session` → `KILONOVA_SESSION` | Signed-in user lookup, paginated API history, and per-submission source. |

### Collecting and refreshing browser credentials

In the archive repository, go to **Settings → Secrets and variables → Actions**. Under **Variables**, choose **New repository variable**, enter the exact name from the table and the handle, then choose **Add variable**. Under **Secrets**, choose **New repository secret**, enter the exact secret name and credential, then choose **Add secret**. To rotate a credential, edit its existing secret and run another preview.

1. Sign in to the judge in Chrome or Firefox. Open DevTools with **Inspect** from the page context menu.
2. **For a named cookie:** in Chrome, select **Application → Storage → Cookies**; in Firefox, select **Storage → Cookies**. Select the judge's exact HTTPS domain. Search for the cookie name and copy only its **Value**, not the name or the whole row. Do not use `document.cookie`: it omits HttpOnly cookies.
3. **For a Cookie header value:** select **Network**, reload the authenticated page named in the judge's instructions, and open its request to that same judge hostname. Under **Headers → Request Headers**, copy only the value after `Cookie:` (the semicolon-separated `name=value` pairs). Do not copy `Cookie:` itself, a `Set-Cookie` response, or cookies for a different host. If no Cookie header appears, select a request for the signed-in page rather than an asset or a redirect. DMOJ, VNOJ, CSES, and CodeChef accept the full header value; the adapter does not specify a single cookie name for those sites.

Sessions, tokens, and API keys can expire or be revoked; there is no shared expiry interval. If authentication stops working, verify the handle, then obtain a fresh credential for the same account. Replace both LeetCode values or both Codeforces key values together. Update Timus and SPOJ secrets if you change the corresponding account password. If a credential was exposed, revoke it or invalidate the session at the judge first, then replace it in GitHub. Do not attempt to bypass a judge's access challenge.

### LeetCode

1. Sign in at [leetcode.com](https://leetcode.com/). Open your profile from the account menu and put the URL's username, not the display name, in `LEETCODE_HANDLE`.
2. Use the [named-cookie steps](#collecting-and-refreshing-browser-credentials) for `https://leetcode.com`. Copy the value of `LEETCODE_SESSION` to its namesake secret, and the value of `csrftoken` to `LEETCODE_CSRF_TOKEN`. Both must come from the same signed-in browser session.
3. The action checks that the session belongs to `LEETCODE_HANDLE` before it reads history. Private or locked source that cannot be retrieved remains unarchived.

The adapter follows the [original Action's GraphQL flow](https://github.com/joshcai/leetcode-sync) without requiring the workflow to force-update the branch. LeetCode Global is the supported origin; the schema of other deployments is not covered.

### Codeforces

1. Sign in to Codeforces and open your profile; `CF_HANDLE` is the name in `/profile/<handle>`. Open [API settings](https://codeforces.com/settings/api) on that account and choose **Add API key** (complete any confirmation the site prompts for).
2. Save the displayed key and secret as `CF_API_KEY` and `CF_API_SECRET`; set `CF_HANDLE` to that account's handle. If you revoke or lose the key, create a new pair and replace both secrets.
3. The [Codeforces signature](https://codeforces.com/apiHelp) is generated for each request. The importer only accepts submissions owned by the handle and defers contests whose public contest metadata is not finished. It will not substitute a public code scrape if the authorized source is not present.

For a metadata-only preview without credentials, use `public_only: true` with dry-run. The action queries the public submission history without requesting any source. CI uses this setting to run the composite action from a GitHub-hosted runner.

**Codeforces Gym** uses the same `codeforces` entry, not a second adapter. The adapter loads both normal and Gym contest metadata using [`contest.list`](https://codeforces.com/apiHelp/methods#contest.list) and imports Gym records when [`user.status`](https://codeforces.com/apiHelp/methods#user.status) returns them for your account. Gym submissions keep the existing Codeforces archive layout and link back to `/gym/<contest-id>/submission/<id>`. Private or active Gym contests and source omitted by the API are not scraped.

### AtCoder

Open your [AtCoder](https://atcoder.jp/) profile and put the user ID from `/users/<id>` in `ATCODER_HANDLE`. No secret is required. The [AtCoder Problems API](https://github.com/kenkoooo/AtCoderProblems/blob/master/doc/api.md) is unofficial and can lag behind AtCoder. The adapter paces its requests and uses one-second cursor overlap to avoid dropping rows at page boundaries. It reads code from the official submission page when publicly visible. Requests blocked by the judge or unavailable during an active contest aren't bypassed; code remains pending for later runs.

Observed source-page HTTP 403 responses came from CloudFront (`Server: CloudFront`, `X-Cache: Error from cloudfront`); a public task page worked at the same time. This confirms an edge block on the tested source pages, not that it depends on IP alone. A recognized edge block or persistent rate limit pauses source lookups for the rest of that run. Other judges continue. A plain 403 skips only that submission. No blocked submission is marked archived.

### HackerRank (experimental)

1. Sign in at [hackerrank.com](https://www.hackerrank.com/) and visit [your community submission history](https://www.hackerrank.com/submissions/all). This adapter does not archive company assessments.
2. Use the [named-cookie steps](#collecting-and-refreshing-browser-credentials) for `https://www.hackerrank.com`: copy the value of `_hrank_session` into `HR_COOKIE`. Alternatively, use the Network steps from the same guide and copy the whole Cookie header value, which must include `_hrank_session=`.
3. Set `HR_USERNAME` to the username on your community profile, not the display name. Practice is included; optionally name other contests with `contests: [projecteuler]`. If the endpoint returns 403/404 for an optional contest, that scope is skipped with a warning.
4. Dry-run first and confirm the listed paths match your submissions. If you cannot read your submission history, refresh the cookie and try again.

The [observed community REST endpoints](https://github.com/muhammadali382/hackersync/blob/main/docs/hackerrank-api-notes.md) are not an official API. The adapter verifies account ownership, rejects mismatched details/assessments, validates pagination, and treats an unexpectedly empty history as a session/feed problem. It does not use solved challenge summaries as submissions or invent timestamps for incomplete records.

Custom assessments and valid detail responses without usable code are skipped for 30 days. These outcomes are saved in the archive checkpoint, scoped by account and contest, and rechecked after expiry. They are not archived solutions. Dry-runs report checkpoint updates without writing them; a normal run can make a state-only commit even when it archives no code. History is still scanned for gaps: an older archived ID does not prove the rest of the feed is already backed up.

Selected source candidates are processed oldest first. Detail calls start four seconds apart and slow down after repeated HTTP 429 responses. HTTP 429 and 5xx responses use bounded retries, honoring `Retry-After` when it fits the remaining budget or backing off with jitter if the server gives no delay. Transient failures are eligible again next run. Set `detail_budget_seconds` under `judges.hackerrank` to change the default 1,800-second budget, measured from the first detail lookup (including lookups needed for missing history metadata). When the next request or cooldown would exceed the budget, cp-sync stops requesting details for this run without discarding sources already fetched.

### DMOJ and VNOJ (VNOJ experimental)

1. Sign in at [DMOJ](https://dmoj.ca/) or [VNOJ](https://oj.vnoi.info/) with the account whose submissions you want to archive. Use the username in your profile URL (not your display name) for `DMOJ_HANDLE` or `VNOJ_HANDLE`.
2. For DMOJ, generate an API token in [Edit Profile](https://dmoj.ca/edit/profile/) and save only the token as the Actions secret `DMOJ_TOKEN`. Alternatively, use `DMOJ_COOKIE` containing a signed-in `sessionid=<value>` cookie (or the full Cookie header); follow the [Cookie header steps](#collecting-and-refreshing-browser-credentials) for your own DMOJ submission source. If both are configured, the token takes precedence.
3. For VNOJ use the [Cookie header steps](#collecting-and-refreshing-browser-credentials) on your own submission at `oj.vnoi.info` and save it as `VNOJ_COOKIE`. Do not reuse credentials across sites. For a trusted compatible instance, set `base_url: https://your-judge.example` and use credentials from that instance.

The [DMOJ server implementation](https://github.com/DMOJ/online-judge) exposes `/api/v2/submissions`, `/api/v2/problem/<code>`, and `/src/<id>/raw`, with source visibility subject to the site's access rules. Its Bearer token middleware authenticates normal site requests, including source requests. The problem API does not include the statement; cp-sync reads the rendered problem page. Compatible instances can differ in pagination, visibility, or access from GitHub runners.

VNOJ returned HTTP 403 and `CF-Mitigated: challenge` for both its API and home page in development. This confirms a Cloudflare challenge, but does not identify the trigger or prove that every GitHub runner IP is blocked. If VNOJ's inventory is challenged, forbidden or still rate limited after retries, the action warns and skips that judge for the run without checkpointing partial history. A challenge on source downloads instead pauses those downloads. Subsequent runs can retry normally; the action does not attempt to bypass challenges.

For scheduled VNOJ sync, a [self-hosted runner is recommended](#optional-self-hosted-runner-for-spoj-and-vnoj).

### CSES (experimental)

1. Sign in at [CSES](https://cses.fi/) and open the [Problem Set](https://cses.fi/problemset/). Follow the [Cookie header steps](#collecting-and-refreshing-browser-credentials) for `cses.fi` and save the header value as `CSES_COOKIE`.
2. Click the account link in the page header. Set `CSES_HANDLE` to the link's account name or the numeric ID from `/user/<id>` (quote the ID if using YAML). If a result's displayed submission time does not contain a UTC offset, match `timezone` to the display.
3. Start with a dry run. CSES exposes no official bulk history API: the adapter visits solved task pages and reads the linked verdict, timestamp, language and code from individual result pages. Only results exposed in those pages can be imported. This method is slower and sensitive to markup changes.

### Aizu Online Judge

Open your [Aizu](https://onlinejudge.u-aizu.ac.jp/) account profile or one of your submission records and put the submitting user ID in `AIZU_HANDLE`, not the numeric submission ID. No secret is required. The [official API](https://onlinejudge.u-aizu.ac.jp/api-docs) exposes zero-based pages at `/api/submission_records/users/<handle>` and review details at `/api/reviews/<judgeId>`. The adapter archives records owned by that user that match your verdict filter and have a public source review. The source can be unavailable even if the result is public. Timestamps come from the API's submission timestamp in milliseconds.

### Library Checker

Open your user page on [Library Checker](https://judge.yosupo.jp/) and put the username from `/user/<username>` in `LIBRARY_CHECKER_HANDLE`. No secret is required. The [official v3 API](https://judge.yosupo.jp/api/swagger/index.html) lists submissions filtered by username with offset pagination. The adapter checks the detail's submission ID, owner, problem and verdict before archiving public source. It uses the original `submission_time`.

### yukicoder (experimental)

Open your profile on [yukicoder](https://yukicoder.me/) and put the numeric ID from `/users/<id>` in `YUKICODER_HANDLE` (not your display name). No secret is required. The adapter reads your [public submissions listing](https://yukicoder.me/submissions), paginates the `submitter` filter, and downloads source only from the judge's public raw source route. This uses website markup rather than the [documented API](https://yukicoder.me/wiki/api), so markup changes can require an adapter update. Unless a timestamp contains an explicit offset, it is interpreted as Japan Standard Time. Result visibility can vary by submission.

For Aizu, Library Checker and yukicoder, an authentication/access error or persistent rate limit on history defers the whole judge rather than using partial history. A challenge or persistent rate limit on source defers remaining source requests for that judge; an individual unavailable source remains pending. Aizu's public English description can be missing for some tasks. Library Checker reads the same [versioned statement as the frontend](https://github.com/yosupo06/library-checker-frontend), and yukicoder uses the statement displayed on the task page.

### Kattis (experimental)

Set the repository variable `KATTIS_HANDLE` to your [Open Kattis](https://open.kattis.com/) username (the handle in `/users/<handle>`, not the display name) and pass it as `kattis-handle`. Set one of these Actions secrets:

- `KATTIS_COOKIE` (action input `kattis-cookie`): sign in and use the [browser credential steps](#collecting-and-refreshing-browser-credentials) to copy the Cookie request header for `open.kattis.com`, or copy just the value of `KattisSiteCookie`. Refresh the secret if the session expires.
- `KATTIS_PASSWORD` (action input `kattis-password`): your Open Kattis account password for the [email login form](https://open.kattis.com/login/email). The adapter fetches the form's CSRF token and keeps the resulting session. This option does not use a third-party sign-in flow.

If both are set, the adapter tries the cookie first. If the cookie is rejected or the history is logged out, the adapter warns and retries the history using the password. Store credentials only as secrets, not in repository variables, YAML files, or chat. The legacy `kattis-token` input remains accepted but is ignored: `KATTIS_TOKEN` from `.kattisrc` can authenticate the submission CLI but cannot read web submission history.

By default, `best` mode archives a single Accepted solution per problem as `platforms/kattis/<problem-folder>/solution.<ext>`. The problem folder normally includes the problem ID and title slug. The adapter requires a single accessible source file and writes a statement `README.md` and any downloadable images alongside the solution when available.

### Timus (experimental)

Put the number in `author.aspx?id=...` (the public author ID, not your display name) in the repository variable `TIMUS_HANDLE`. Store the full Judge ID, including its two-letter suffix, in the repository secret `TIMUS_JUDGE_ID`, and the password for that account in `TIMUS_PASSWORD`. Do not put the full Judge ID in a repository variable: Timus's submission form accepts it without a password. No browser cookie is needed. Follow the [Timus FAQ](https://acm.timus.ru/faq.aspx?locale=en) to recover your credentials or confirm that your accepted submissions have source links. The adapter uses only the numeric author ID for public history and the full Judge ID and password for the HTTPS source form, following the [TimusSave form flow](https://github.com/pengw0048/TimusSave). It defaults to one best accepted solution per problem and interprets status times in `Asia/Yekaterinburg`; confirm the displayed timezone before enabling writes. Contest history outside the main archive is not included.

### SPOJ (experimental)

Sign in at [SPOJ](https://www.spoj.com/) as the owner of the submissions. Set the repository variable `SPOJ_HANDLE` to your SPOJ username (the handle in `/status/<handle>/`, not your email or GitHub username).

Open or download the source of one of your accepted submissions. In DevTools → **Network**, select the successful source request to `www.spoj.com` and copy the **Request Headers → Cookie** value (the complete `name=value; name=value` string, without the `Cookie:` prefix, not a response `Set-Cookie`). Save it directly in the archive repository's Actions secret `SPOJ_COOKIE`; do not paste it in an issue or chat. Use the actual header rather than assuming a particular session cookie name. Refresh it if the session expires. No password is needed with this method. Alternatively, leave `SPOJ_COOKIE` unset and set the Actions secret `SPOJ_PASSWORD` to your SPOJ site password; the adapter uses the same-origin login form and does not support third-party sign-in.

The adapter reads your status history, downloads accessible sources, and defaults to one best accepted solution per problem with a Markdown statement. Set the judge's `timezone` to the IANA zone used by SPOJ's displayed status times if they are not UTC. See the [community status-page downloader](https://github.com/dipta007/spoj-code-downloader) and [source-download route](https://github.com/sanchitnarula/SPOJ-Solution-Downloader). A browser verification challenge is not bypassed.

For scheduled SPOJ sync, a [self-hosted runner is recommended](#optional-self-hosted-runner-for-spoj-and-vnoj).

### CodeChef (experimental)

Sign in at [CodeChef](https://www.codechef.com/) and put the username from `/users/<username>` in `CODECHEF_HANDLE`. Open one of your accepted submissions and follow the [Cookie header steps](#collecting-and-refreshing-browser-credentials) for `www.codechef.com`; save the full value as `CODECHEF_COOKIE`. There is no fixed cookie name or separate password, API key, or CSRF token input. The adapter uses account-scoped profile status links when present, or the profile's paginated Recent Activity feed otherwise, and requests `viewplaintext` for the submission IDs. It uses the problem page's JSON endpoint for titles and Markdown statements. Recent Activity can expose only part of an account's history; the adapter never infers dates from solved summaries. Refresh the session if the site denies access.

For a relative Recent Activity label such as `21 min ago`, the adapter reads the original timestamp from CodeChef's submission details and checks that the submission ID, problem, and account match. It skips the row if it cannot verify the timestamp instead of estimating a commit date. Links to problems in practice courses are preserved in the archived statement.

When CodeChef provides structured statement sections, the adapter uses those sections rather than the legacy response body, which can contain the editor's example problem. Existing archive READMEs are not overwritten.

The adapter also checks attempted problems in practice and learning paths linked from the profile, using the signed-in account's syllabus and per-problem submission lists. For accepted-only sync it queries solved problems. It verifies submission ownership, deduplicates IDs across history sources, and warns when the exposed accepted problems fall short of the profile's solved count. In that case it also reports how many distinct solves the linked syllabuses exposed and lists up to ten solved course entries without a verified accepted submission, including their exercise types. Exercises that do not expose an archiveable submission and problems outside the available history sources can still be missing.

For these four adapters, start with dry-run and confirm the timestamp timezone and expected paths. History access errors and unexpected login responses skip that judge without committing partial history. A challenge or persistent rate limit on source defers remaining source requests; denied or unavailable source is never marked archived. Problem statements are best effort: access controls or markup changes on these sites can prevent copying them.

The `verdicts` filter applies only to completed submissions exposed by the judge's history and source routes. In particular, CodeChef covers only results exposed by its profile or Recent Activity, CSES only results linked by its task pages, and public judges may hide the source of failed attempts.

### Kilonova (experimental)

1. Sign in at [kilonova.ro](https://kilonova.ro/) and set `KILONOVA_HANDLE` to the username in your `/profile/<username>` URL.
2. Follow the [named-cookie steps](#collecting-and-refreshing-browser-credentials) for `https://kilonova.ro` and save only the value of `kn-sessionid` as `KILONOVA_SESSION`, not a full Cookie header. Replace it if the session expires.
3. Dry-run first and look for a known submission. cp-sync verifies the signed-in account before listing submissions and does not archive inaccessible source.

The [Kilonova server](https://github.com/KiloProjects/Kilonova) exposes completed submissions through its API. cp-sync treats a classic score of 100 or an explicit ICPC Accepted verdict as accepted. For classic failures the history provides a score, not a specific verdict: cp-sync reports positive scores below 100 as `partial` and zero as `failed`, except for compilation errors. The original timestamp comes from the submission's `created_at` field. Source comes from the API's single-source field (first file if a run contains multiple files). When the judge renders an HTML statement, cp-sync converts it to Markdown; PDF-only statements are not converted.

### NeetCode

NeetCode has its own on-site judge and submission history. To back up code submitted on NeetCode itself, sign in and go to [Profile → GitHub Accounts](https://neetcode.io/profile/github). NeetCode can sync selected submissions and auto-commit accepted code to a connected repo. That is a separate integration, not a cp-sync adapter, and doesn't promise cp-sync's archive layout or original Git timestamps. If you followed the NeetCode roadmap but submitted on LeetCode, use [cp-sync's LeetCode adapter](#leetcode).

NeetCode's web client uses internal authenticated calls for daily activity and per-problem submission history. We did not verify a supported account-wide history and source export for unattended imports, so cp-sync does not expose NeetCode credentials or a judge input.

## Optional self-hosted runner for SPOJ and VNOJ

GitHub-hosted runners can receive a Cloudflare challenge (HTTP 403) for SPOJ or VNOJ. If history is blocked, the action warns and skips that judge without archiving partial history. A self-hosted runner is an opt-in deployment option, not a guarantee of access.

1. In your archive repository, go to **Settings → Actions → Runners → New self-hosted runner**. Follow GitHub's setup instructions on a dedicated Linux or macOS machine or VM. Add the custom label `cp-sync` and confirm the runner is online before enabling it. Use only credentials the judge permits for automation; do not copy Cloudflare clearance cookies to the runner.
2. In the existing daily workflow, keep only `schedule` and `workflow_dispatch` triggers. Keep workflow-level concurrency with `cancel-in-progress: false` so runs targeting the same branch do not write concurrently, plus `permissions: contents: write` for archive commits. Add a boolean `dry_run` manual input defaulting to `true` if you do not already have one. On any existing hosted SPOJ or VNOJ step, add `vars.CP_SYNC_SELF_HOSTED != 'true'` to its existing condition so the jobs do not process the same judge twice.
3. Add the following job under `jobs:`, alongside the existing hosted `archive` job. Set up the two config files at the archive root, each with only its corresponding judge (for example, `judges: {spoj: {mode: best}}` in `cp-sync-spoj.yml`). Omit a judge's step and config if you do not use it. `needs: archive` makes the new job check out the branch only after the hosted job finishes successfully.

```yaml
  archive-self-hosted:
    if: ${{ vars.CP_SYNC_SELF_HOSTED == 'true' }}
    needs: archive
    runs-on: [self-hosted, cp-sync]
    steps:
      - uses: actions/checkout@v5
        with:
          ref: ${{ github.ref_name }}
          fetch-depth: 0
      - name: Archive SPOJ submissions
        if: ${{ vars.SPOJ_HANDLE != '' }}
        uses: ThanhNguyxnOrg/cp-sync@v1
        with:
          config: cp-sync-spoj.yml
          dry-run: ${{ github.event_name == 'workflow_dispatch' && inputs.dry_run }}
          spoj-handle: ${{ vars.SPOJ_HANDLE }}
          spoj-cookie: ${{ secrets.SPOJ_COOKIE }}
      - name: Archive VNOJ submissions
        if: ${{ vars.VNOJ_HANDLE != '' }}
        uses: ThanhNguyxnOrg/cp-sync@v1
        with:
          config: cp-sync-vnoj.yml
          dry-run: ${{ github.event_name == 'workflow_dispatch' && inputs.dry_run }}
          vnoj-handle: ${{ vars.VNOJ_HANDLE }}
          vnoj-cookie: ${{ secrets.VNOJ_COOKIE }}
```

4. Add the repository Actions variable `CP_SYNC_SELF_HOSTED=true` and dispatch the daily workflow with `dry_run: true`. Look for a `Would archive platforms/<judge>/...` line for a known submission. Unset the variable or set it to `false` if the runner is offline. If the runner still receives a challenge or HTTP 403, stop automated sync for that judge and archive your submissions manually through the official site.

**Public repositories:** Do not run untrusted workflows or pull requests on a self-hosted runner. A schedule/dispatch-only workflow avoids fork PR triggers, but anyone who can modify workflows or their dependencies can still put the machine at risk. Use an isolated runner with least privilege and no personal browser profile, files, or credentials on the machine.

<a id="optional-browser-profile-for-spoj-and-vnoj-local-or-self-hosted"></a>

## Optional browser profile for SPOJ, VNOJ and DMOJ (local or self-hosted)

Off by default. Instead of a copied Cookie header, cp-sync can load SPOJ, VNOJ or DMOJ pages through your own signed-in browser profile with [Playwright](https://playwright.dev/python/). Use it only on your own machine or self-hosted runner; it refuses to run on GitHub-hosted runners. It does not solve challenges or change browser fingerprints. Check the judge's rules before automating your account.

1. Install the extra and a browser: `pip install "cp-sync[browser] @ git+https://github.com/ThanhNguyxnOrg/cp-sync@v1"` then `python -m playwright install chromium`.
2. Create a dedicated profile and sign in by hand (a window opens; press Enter in the terminal after signing in): `python -m cp_sync.browser ~/.cp-sync/spoj-profile https://www.spoj.com/login/`. Use a separate directory per judge, not your everyday browser profile, which is locked while that browser is open.
3. Point the judge at it in YAML:

```yaml
judges:
  spoj:
    handle: your-spoj-username
    browser_profile: ~/.cp-sync/spoj-profile
    browser_headless: true   # set false to show the window
```

No `SPOJ_COOKIE`, `SPOJ_PASSWORD`, or `VNOJ_COOKIE` is needed in this mode. Sign in again with step 2 if the session expires.

For DMOJ, use `https://dmoj.ca/accounts/login/` and the `dmoj` judge key. If set, `DMOJ_TOKEN` is sent as a Bearer credential with the browser context's request client, not as a page header. Otherwise cp-sync uses the browser session without a copied `DMOJ_COOKIE`.

To use installed Chrome or Edge instead, add `--channel chrome` or `--channel msedge` to the sign-in command and set `browser_channel` to the same value in YAML. The beta channels are `chrome-beta` and `msedge-beta`. Use a new profile directory when switching browsers. Skip the Chromium download when selecting an installed browser, but still install the Playwright extra.

<a id="windows-one-time-import-for-spoj-and-vnoj"></a>
<a id="windows-one-time-import"></a>

## One-time local import

Import existing SPOJ, VNOJ, or DMOJ submissions on your own machine without setting up the daily workflow, a self-hosted runner, or repository secrets. SPOJ and VNOJ use a dedicated browser profile. The DMOJ importer uses an API token and opens a browser for DMOJ only when you explicitly pass a browser or CDP option. Both scripts preview the import and create local commits. If you confirm publishing, they push a new `cp-sync/import-<yyyyMMdd-HHmmss>` branch for a pull request rather than pushing directly to the base branch.

Install Python 3.11+ and Git, then configure your Git author name and email. Use a desktop session for SPOJ or VNOJ sign-in. Replace the example repository and usernames, and pass only the handles you want to import.

### Windows (PowerShell)

Install Python with its `py` launcher and use Git for Windows. Use [`import-once.ps1`](../scripts/import-once.ps1):

```powershell
Invoke-WebRequest 'https://raw.githubusercontent.com/ThanhNguyxnOrg/cp-sync/v1/scripts/import-once.ps1' -OutFile import-once.ps1
powershell -ExecutionPolicy Bypass -File .\import-once.ps1 -Archive 'owner/archive-repo' -SpojHandle 'spoj-username' -VnojHandle 'vnoj-username' -DmojHandle 'dmoj-username'
```

### macOS or Linux (Bash)

Download [`import-once.sh`](../scripts/import-once.sh) from the stable `v1` tag:

```bash
curl -fsSLo import-once.sh https://raw.githubusercontent.com/ThanhNguyxnOrg/cp-sync/v1/scripts/import-once.sh
bash import-once.sh --archive owner/archive-repo --spoj-handle spoj-username --vnoj-handle vnoj-username --dmoj-handle dmoj-username
```

<a id="choosing-a-browser-for-spoj-or-vnoj"></a>

### Choosing a browser

Bundled Chromium is the default for SPOJ and VNOJ. When you import either judge interactively and the importer finds Chrome or Edge in its standard installation location, it offers a numbered menu; press Enter to keep Chromium. You can also append `-Browser chrome` (PowerShell) or `--browser chrome` (Bash). The other choices are `chromium`, `chrome-beta`, `msedge` and `msedge-beta`. Selecting an installed browser skips the bundled Chromium download. Selecting a browser from the menu does not opt DMOJ in; pass the flag explicitly to use a browser for DMOJ.

Each judge and browser gets its own cp-sync profile. Selecting the same browser you use every day does not reuse its signed-in session: browsers can lock the active profile, Chrome restricts automation of its default data directory, and stored cookies may be encrypted for a specific browser installation. Sign in to the dedicated profile the first time.

### Attaching to a browser you started

Instead of a cp-sync profile, the importers can attach to a Chrome or Edge window you start yourself with remote debugging, and use the sign-in in that window. Chrome 136 and later ignore `--remote-debugging-port` on the default data directory, so always pass a separate `--user-data-dir`. Close the window when the import finishes; anyone on this machine can control a browser while its debugging port is open.

```powershell
& "$env:ProgramFiles\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="$env:LOCALAPPDATA\cp-sync\attached"
powershell -ExecutionPolicy Bypass -File .\import-once.ps1 -Archive owner/archive -SpojHandle alice -CdpUrl http://127.0.0.1:9222
```

```bash
google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.cache/cp-sync/attached" &
bash import-once.sh --archive owner/archive --spoj-handle alice --cdp-url http://127.0.0.1:9222
```

On macOS, start `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` with the same flags; for Edge, use `msedge.exe` or `Microsoft Edge`. The importer asks you to sign in to each selected judge in that window and press Enter. For DMOJ, the script still requires your API token. cp-sync opens and closes only its own tab and never closes your browser. `-CdpUrl` / `--cdp-url` cannot be combined with `-Browser` / `--browser`, accepts only `localhost`, `127.0.0.1` or `[::1]`, and is refused on GitHub-hosted runners. It does not solve or work around access challenges; a judge that still returns a challenge is skipped. In YAML, the same mode is `browser_cdp_url: http://127.0.0.1:9222` instead of `browser_profile`.

### Credentials and publishing

For DMOJ, use the username from your profile URL and generate an API token for that account in [Edit Profile](https://dmoj.ca/edit/profile/). Paste only the token (no `Bearer` prefix) at the masked prompt, or use an existing `DMOJ_TOKEN` environment variable. Do not include the token on the command line or commit it. No DMOJ cookie is needed.

The pull request targets `main` by default; use `-Branch` (PowerShell) or `--branch` (Bash) to choose another target. If GitHub CLI (`gh`) cannot open the pull request, the script prints a comparison URL instead. Pass `-NoPush` or `--no-push` to keep the import branch local and get instructions for publishing it later. Neither script merges pull requests; review the changes and checks before merging.

If Cloudflare challenges a page (for example, SPOJ history or a DMOJ source download), an interactive import with a visible browser waits up to 30 seconds. If prompted, complete the check yourself, then press Enter in the terminal within two minutes. For SPOJ in CDP mode, after Enter the importer can read the requested status table if it is already visible in another tab in the same browser context. It does not read other URLs or navigate or close your tabs. cp-sync does not click, solve, or reload the challenge. A headless or unattended run still defers blocked work without waiting for input.

The scripts archive only judges whose previews verified new accessible submissions. If verification does not succeed or the site still denies access, the importer skips that judge's blocked work. If you can still view your own submissions on the official site, you can add them manually. For recurring runs instead of a one-time import, see the [optional self-hosted setup](#optional-self-hosted-runner-for-spoj-and-vnoj).

SPOJ source import tries the site's plaintext view first. If the browser receives a source file attachment instead, cp-sync reads it and removes its temporary copy; there is nothing to open or move from Chrome's Downloads list.

If SPOJ or VNOJ cannot parse a history page, or VNOJ cannot find a statement in a loaded problem page, the importer prints the path of a redacted HTML snapshot in its local `debug` directory. A blocked request does not reach the parser and does not produce a snapshot. The snapshot keeps structural markup but removes cookies, HTTP headers, link targets and account or submission text. Review it before sharing. To enable the same diagnostic when running cp-sync directly, set `CP_SYNC_DEBUG_DIR` to a local directory outside the archive.

## Verify a first run

1. Enable just one judge and pick a known Accepted submission whose code you can view. A fresh test archive is useful because already archived submissions will not appear again.
2. Use **Actions → Sync competitive programming submissions → Run workflow** with preview enabled (see [Setup](../README.md#setup)). Expand **Competitive Programming Sync** in the job log.
3. Find a `Would archive platforms/<judge>/...` line and check that the path matches your known submission. For a judge that requires credentials, previewing source-dependent output is evidence the configured flow fetched code for that submission. Codeforces `Would archive public metadata ... (source not requested)` does **not** verify the signed API or source access. Preview does not fetch statements, commit, or test push permissions.
4. Repeat for other judges before enabling them together. Then run once without preview on your chosen archive branch and inspect the commit and statement file (if available).

| What you see | What to check |
| --- | --- |
| No judge configured or a missing credential | Check the action input is present under `with:`, the handle exists in **Variables**, and the exact credential name exists in **Secrets** in the archive repository. An empty handle usually leaves the judge disabled. |
| LeetCode session/CSRF error, HackerRank empty history, or CSES account mismatch | Confirm the variable matches the signed-in account. Recapture the named cookie(s) or header from the correct hostname; replace both LeetCode values from the same session. |
| Codeforces API failure or metadata but no source | Verify the handle and both values against the account's API settings. Try an owned submission from a finished contest; the API may omit source. |
| Kattis login returns a non-200 status | Re-download `.kattisrc` from Open Kattis and verify that the variable and secret contain the exact `[user]` values from the same account. If login succeeds but source is unavailable, confirm that the Accepted submission has a single downloadable source file while signed into that account. |
| SPOJ source unavailable or login rejected | Recheck the SPOJ username and Cookie header (or site password if no cookie is configured). Confirm the same submission has viewable code in the browser. |
| SPOJ status table missing or unrecognized | Open `https://www.spoj.com/status/<username>/` and verify that it shows the expected account's submission history, not a sign-in page or another page. An empty recognized table can mean there are no submissions; existing records may also be excluded by verdict filters. |
| VNOJ history unavailable | If `/api/v2/submissions` returns HTTP 404, cp-sync tries the user's HTML submission history. If that page is also missing, check the exact profile username rather than the display name. |
| `Timus rejected the Judge ID or password for source access` | Verify the full Judge ID (including its suffix) and password belong to the same account as the numeric author ID. Update the repository secrets if needed. |
| `Timus returned the authentication form after source login` | Timus returned the form without a recognized credential error. Verify that you can open the same submission's source on Timus; this warning alone does not identify a bad password. |
| `Timus returned an unexpected response format instead of raw source` | If the submission's source opens on Timus, report the warning and submission link to cp-sync without sharing credentials or downloaded source. This warning alone does not indicate rejected credentials. |
| DMOJ/VNOJ/CodeChef source denied, `HTTP 403`, an edge challenge, or `HTTP 429` | Confirm signed-in browser access first. Refresh an expired session if needed. For a runner challenge or rate limit, retry later; do not bypass it. Some judges or submissions may remain unavailable. |
| `Would archive 0 submission(s)` or `source unavailable` | Check warnings, account, verdict/mode/language filters, `since`, visibility, and whether state already includes the submission. A green job or an empty result alone does not verify credentials. |
| HackerRank reports moving or unstable submission history | The feed changed during offset pagination. cp-sync rechecks it once, deduplicates owned submissions, and retries any unseen records on a later run. |
| Preview works but push fails | Keep `permissions: contents: write` and a real branch checkout. Check branch protection and repository policy; try an authorized dedicated archive branch. |

## Other judges assessed

These are research findings, not claims that a service has no API or that it is inaccessible from every runner. A history-only or solved-problem feed is not enough to archive original code with its submission timestamp.

| Judge | Status and reason |
| --- | --- |
| [UVa / Online Judge](https://onlinejudge.org/) | Deferred. The [uHunt API](https://uhunt.onlinejudge.org/api) documents submission IDs, timestamps and verdicts, but not source downloads. The tested username lookup returned HTTP 502, and the Online Judge site returned an offline page. No current community implementation was found that verifies retrieving the original code by submission ID through a normal authenticated account. |
| [LightOJ](https://lightoj.com/) | Deferred. The tested documentation/probe did not establish a reliable API for both account history and source. |
| [LQDOJ](https://lqdoj.edu.vn/) | No preset. The live API probe received a Cloudflare challenge. The public [project](https://github.com/lqdoj/LQDOJ) did not establish that the deployed site accepts DMOJ v2/raw routes. Set a custom DMOJ origin only after verifying your instance's compatibility. |
| QHOJ | No preset. No live endpoint or compatible DMOJ API was established. A known, trusted DMOJ-compatible deployment can use the custom-origin option. |
| [Topcoder](https://community.topcoder.com/tc?module=MatchList) | Deferred. The match list loaded, but no account-level history with timestamped downloadable code was verified. |
| [CSAcademy](https://csacademy.com/) | Deferred. No verifiable history/source endpoint pair was established. |
| [e-olymp](https://eolymp.com/) | Deferred. A public user page loaded, but did not establish account-level code access. |
| [beecrowd](https://www.beecrowd.com.br/) | Deferred. The profile probe was challenged with HTTP 403; no supported source flow was verified. |
| [Toph](https://toph.co/submissions) | Deferred. A public submissions page loaded, but account history pagination and source access were not verified. |
| [HackerEarth](https://www.hackerearth.com/) | Deferred. A public profile loaded, but no reliable history/source pair was established. |
| [omegaUp](https://omegaup.com/) | Deferred. The global run listing requires a system administrator. The ordinary recent-submissions feed only covers the last 24 hours and excludes private activity. |
| [CodeAbbey](https://www.codeabbey.com/) | Deferred. Its public site lists solved tasks with dates, but a new submission in the same language can overwrite source without updating the stored date. The resulting record does not reliably represent the original accepted submission. |
| [Codewars](https://www.codewars.com/) | Deferred. The public API returns completed kata, languages, and a completion date, not separately dated, downloadable submissions. |
| [QOJ](https://qoj.ac/) and [OJ.uz](https://oj.uz/) | Deferred. The submission-list probes returned HTTP 403 with a Cloudflare challenge. |
| [Luogu](https://www.luogu.com.cn/) | Deferred. The submission-list probe returned HTTP 403; a reliable history and source flow was not established. |
| [HDU](https://acm.hdu.edu.cn/) | Deferred. Public status and statement pages responded, but source prompted for login and retrieval for the signed-in submitter was not verified. |

## Verification boundary

Public checks confirmed Codeforces `user.status` and normal/gym contest lists, AtCoder Problems history and its inclusive cursor, DMOJ's public API v2 profile, filtered submission listing and problem metadata, and the public CSES task and list pages. VNOJ API and an AtCoder source page returned HTTP 403 from the development environment; the DMOJ raw source and HTML problem page returned HTTP 403 with `CF-Mitigated: challenge`. Authenticated LeetCode, Codeforces source, HackerRank, DMOJ/VNOJ source, and CSES results were tested with fixtures, not a real logged-in session.

The [live archive workflow](../.github/workflows/e2e.yml) checks GitHub-hosted access to selected public Aizu, Library Checker, and yukicoder submissions. It writes and pushes to runner-local Git repositories without publishing the test archives. It also checks Codeforces public metadata in preview mode and separately exercises the published `@v1` with public Aizu data. These checks do not cover private source or access from every region.

Timus public status pagination and the source authentication form were checked live. Public SPOJ probes received a Cloudflare challenge, and the public Kattis probe did not expose an authenticated submission table. For CodeChef, the public profile, Recent Activity, problem JSON, and a public plaintext submission responded from the development environment; a status-page request returned HTTP 403. These are observations from development, not global availability claims. Authenticated access was tested with fixtures, not with real credentials or on a hosted runner.

Kilonova's public history pagination, submission details, and rendered problem statements responded from the development environment. Signed-in history and source were tested with fixtures and checked against the server implementation, not with a live account or on a hosted runner.

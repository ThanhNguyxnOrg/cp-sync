# Judge setup and coverage

Use your **own account** and a session you already have. Copy values in the browser's developer tools directly into **Settings → Secrets and variables → Actions → New repository secret**. Do not paste them into a terminal command, a chat, or version control. Keep credentials limited to the HTTPS judge origin, and refresh an expired session in your browser. The tool does not log raw HTTP responses or secret values.

## Repository variables and secrets

With the [minimal workflow](../examples/sync.yml), add the [action inputs](../README.md#judge-input-reference) for each judge you use. You can also copy the [all-judges template](../examples/sync-all-judges.yml) with those inputs already listed. Add a repository **variable** for each handle and repository **secrets** only for judges you enable. Leave unused names unset; no separate YAML file is required.

| Judge (YAML key) | Repository variable and where to find its value | Repository secrets and where to get them |
| --- | --- | --- |
| LeetCode (`leetcode`) | `LEETCODE_HANDLE`: your profile username | `LEETCODE_SESSION`, `LEETCODE_CSRF_TOKEN`: [browser cookies](#leetcode) |
| Codeforces, including Gym (`codeforces`) | `CF_HANDLE`: your profile handle | `CF_API_KEY`, `CF_API_SECRET`: [Codeforces API settings](#codeforces) |
| AtCoder (`atcoder`) | `ATCODER_HANDLE`: your [AtCoder user ID](#atcoder) | None |
| HackerRank (`hackerrank`) | `HR_USERNAME`: your community username | `HR_COOKIE`: [community session cookie](#hackerrank-experimental) |
| DMOJ (`dmoj`) | `DMOJ_HANDLE`: your DMOJ username | `DMOJ_COOKIE`: [DMOJ Cookie header value](#dmoj-and-vnoj-vnoj-experimental) |
| VNOJ (`vnoj`) | `VNOJ_HANDLE`: your VNOJ username | `VNOJ_COOKIE`: [VNOJ Cookie header value](#dmoj-and-vnoj-vnoj-experimental) |
| CSES (`cses`) | `CSES_HANDLE`: the [account name or numeric user ID](#cses-experimental) shown by CSES | `CSES_COOKIE`: [CSES Cookie header value](#cses-experimental) |
| Aizu Online Judge (`aizu`) | `AIZU_HANDLE`: your [Aizu user ID](#aizu-online-judge) | None |
| Library Checker (`library-checker`) | `LIBRARY_CHECKER_HANDLE`: your [Library Checker username](#library-checker) | None |
| yukicoder (`yukicoder`) | `YUKICODER_HANDLE`: the [numeric ID in your profile URL](#yukicoder-experimental) | None |
| Kattis (`kattis`) | `KATTIS_HANDLE`: the username in [your `.kattisrc`](#kattis-experimental) | `KATTIS_TOKEN`: token from the same file |
| Timus (`timus`) | `TIMUS_HANDLE`: your numeric [JUDGE_ID](#timus-experimental) | `TIMUS_PASSWORD`: your Timus account password |
| SPOJ (`spoj`) | `SPOJ_HANDLE`: your [SPOJ username](#spoj-experimental) | `SPOJ_PASSWORD`: your SPOJ account password |
| CodeChef (`codechef`) | `CODECHEF_HANDLE`: your [CodeChef username](#codechef-experimental) | `CODECHEF_COOKIE`: [CodeChef Cookie header value](#codechef-experimental) |

## Credential keys for advanced YAML and CLI use

| Judge | Credential keys → default environment variables | History and source |
| --- | --- | --- |
| LeetCode | `session` → `LEETCODE_SESSION`; `csrf` → `LEETCODE_CSRF_TOKEN` | Authenticated GraphQL, listing via `submissionList`, code via `submissionDetails`. |
| Codeforces | `api_key` → `CF_API_KEY`; `api_secret` → `CF_API_SECRET` | Signed `user.status` with `includeSources=true`; reads source from the API response. |
| AtCoder | None | AtCoder Problems index for history, official public submission pages for code. |
| HackerRank | `cookie` → `HR_COOKIE` | Undocumented authenticated community REST history and per-submission detail. |
| DMOJ / VNOJ | `cookie` → `DMOJ_COOKIE` / `VNOJ_COOKIE` | DMOJ API v2 with user/verdict filters and authenticated raw code. |
| CSES | `cookie` → `CSES_COOKIE` | Undocumented logged-in task and result pages. |
| Aizu Online Judge | None | Public submission records and public source reviews. |
| Library Checker | None | Official v3 API for history and public source. |
| yukicoder | None | Public HTML submission list and linked raw source. |
| Kattis | `token` → `KATTIS_TOKEN` | Script login, user submission tab, and raw download links. |
| Timus | `password` → `TIMUS_PASSWORD` | Author status pages and authenticated source form. |
| SPOJ | `password` → `SPOJ_PASSWORD` | Session login, user status pages, and source downloads. |
| CodeChef | `cookie` → `CODECHEF_COOKIE` | Account-scoped problem status pages and plaintext source. |

### Collecting and refreshing browser credentials

Create values under **Settings → Secrets and variables → Actions → Secrets → New repository secret** in the archive repository. Use the **Variables** tab for handles. Never paste credentials into YAML, commit them, or share browser screenshots that include them.

For a guide that asks for a **Cookie header value**, stay signed in to the named judge, open DevTools → **Network**, reload the linked page, and select its authenticated request to the judge's own hostname. Under **Headers → Request Headers**, copy the value after `Cookie:` (the semicolon-separated `name=value` pairs), not the header name, a `Set-Cookie` response, or cookies for a different host. The HackerRank single-cookie option below is the exception.

Browser sessions can expire or be revoked, and their lifetime depends on the judge and account. If preview reports an authentication error or cannot see submissions that the same signed-in account can see, verify the handle and then sign in again and replace the repository secret. Replace LeetCode's two values together from the same session. Do not attempt to bypass an access challenge: a valid credential does not make a blocked runner or a private submission accessible.

### LeetCode

1. Sign in at [leetcode.com](https://leetcode.com/). In DevTools, open **Application/Storage → Cookies** for that site.
2. Copy the value of `LEETCODE_SESSION` to its namesake secret. Copy the value of `csrftoken` to `LEETCODE_CSRF_TOKEN`. Do not include the cookie names in either secret.
3. Set `LEETCODE_HANDLE` to your LeetCode username, not your display name. The action checks the login before it reads history. Private/locked source that cannot be retrieved remains unarchived.

The adapter follows the [original Action's GraphQL flow](https://github.com/joshcai/leetcode-sync) without requiring the workflow to force-update the branch. LeetCode Global is the supported origin; the schema of other deployments is not covered.

### Codeforces

1. At [Codeforces API settings](https://codeforces.com/settings/api), create a key while signed in as the account to archive.
2. Save the displayed key and secret as `CF_API_KEY` and `CF_API_SECRET`; set `CF_HANDLE` to that account's handle. If you revoke or lose the key, create a new pair and replace both secrets.
3. The [Codeforces signature](https://codeforces.com/apiHelp) is generated for each request. The importer only accepts submissions owned by the handle and defers contests whose public contest metadata is not finished. It will not substitute a public code scrape if the authorized source is not present.

For a metadata-only preview without credentials, use `public_only: true` with dry-run. The action queries the public submission history without requesting any source. CI uses this setting to run the composite action from a GitHub-hosted runner.

**Codeforces Gym** uses the same `codeforces` entry, not a second adapter. The adapter loads both normal and Gym contest metadata using [`contest.list`](https://codeforces.com/apiHelp/methods#contest.list) and imports Gym records when [`user.status`](https://codeforces.com/apiHelp/methods#user.status) returns them for your account. Gym submissions keep the existing Codeforces archive layout and link back to `/gym/<contest-id>/submission/<id>`. Private or active Gym contests and source omitted by the API are not scraped.

### AtCoder

Set `handle` to your AtCoder user ID. No token is required for public submissions. The [AtCoder Problems API](https://github.com/kenkoooo/AtCoderProblems/blob/master/doc/api.md) is unofficial and can lag behind AtCoder. The adapter paces its requests and uses one-second cursor overlap to avoid dropping rows at page boundaries. It reads code from the official submission page when publicly visible. Requests blocked by the judge or unavailable during an active contest aren't bypassed; code remains pending for later runs.

Observed source-page HTTP 403 responses came from CloudFront (`Server: CloudFront`, `X-Cache: Error from cloudfront`); a public task page worked at the same time. This confirms an edge block on the tested source pages, not that it depends on IP alone. A recognized edge block or persistent rate limit pauses source lookups for the rest of that run. Other judges continue. A plain 403 skips only that submission. No blocked submission is marked archived.

### HackerRank (experimental)

1. Sign in at [hackerrank.com](https://www.hackerrank.com/) and visit [your community submission history](https://www.hackerrank.com/submissions/all). This adapter does not archive company assessments.
2. In DevTools, use **Application/Storage → Cookies** to copy the `_hrank_session` value or **Network → Request Headers** to copy the whole Cookie header **value** into `HR_COOKIE`. This HttpOnly cookie is not available from `document.cookie`.
3. Set `HR_USERNAME` to your username. Practice is included; optionally name other contests with `contests: [projecteuler]`. If the endpoint returns 403/404 for an optional contest, that scope is skipped with a warning.
4. Dry-run first and confirm the listed paths match your submissions. If submissions appear in the browser but the run fails on the history feed or reports missing code, refresh the cookie and try again.

The [observed community REST endpoints](https://github.com/muhammadali382/hackersync/blob/main/docs/hackerrank-api-notes.md) are not an official API. The adapter verifies account ownership, rejects mismatched details/assessments, validates pagination, and treats an unexpectedly empty history as a session/feed problem. It does not use solved challenge summaries as submissions or invent timestamps for incomplete records.

### DMOJ and VNOJ (VNOJ experimental)

1. Sign in at [DMOJ](https://dmoj.ca/) or [VNOJ](https://oj.vnoi.info/) and open a result whose source you can view. In DevTools **Network**, copy the Cookie header **value** for a request to that judge.
2. Put the value in `DMOJ_COOKIE` or `VNOJ_COOKIE` and set `DMOJ_HANDLE` or `VNOJ_HANDLE`. For a trusted compatible instance, set `base_url: https://your-judge.example` and use a separate same-origin cookie.

The [DMOJ server implementation](https://github.com/DMOJ/online-judge) exposes `/api/v2/submissions` and `/src/<id>/raw`, with source visibility subject to the site's access rules. Compatible instances can differ in pagination, visibility, or access from GitHub runners.

VNOJ returned HTTP 403 and `CF-Mitigated: challenge` for both its API and home page in development. This confirms a Cloudflare challenge, but does not identify the trigger or prove that every GitHub runner IP is blocked. If VNOJ's inventory is challenged, forbidden or still rate limited after retries, the action warns and skips that judge for the run without checkpointing partial history. A challenge on source downloads instead pauses those downloads. Subsequent runs can retry normally; the action does not attempt to bypass challenges.

### CSES (experimental)

1. Sign in at [CSES](https://cses.fi/) and open its Problem Set. In DevTools **Network**, copy the Cookie header **value** to `CSES_COOKIE`.
2. Set `CSES_HANDLE` to the account name shown in the header, or to the numeric ID in your account URL (quote the ID if using YAML). If a result's displayed submission time does not contain a UTC offset, match `timezone` to the display.
3. Start with a dry run. CSES exposes no official bulk history API: the adapter visits solved task pages and reads the linked verdict, timestamp, language and code from individual result pages. Only results exposed in those pages can be imported. This method is slower and sensitive to markup changes.

### Aizu Online Judge

Use `aizu` and set `handle` to your Aizu user ID. The [official API](https://onlinejudge.u-aizu.ac.jp/api-docs) exposes zero-based pages at `/api/submission_records/users/<handle>` and review details at `/api/reviews/<judgeId>`. Only accepted records owned by that user and source with a public review policy are archived. The source can be unavailable even if the result is public. Timestamps come from the API's submission timestamp in milliseconds.

### Library Checker

Use `library-checker` and set `handle` to your exact username on [Library Checker](https://judge.yosupo.jp/). The [official v3 API](https://judge.yosupo.jp/api/swagger/index.html) lists accepted submissions filtered by username with offset pagination. The adapter checks the detail's submission ID, owner, problem and verdict before archiving public source. It uses the original `submission_time`.

### yukicoder (experimental)

Use `yukicoder` and set `handle` to the quoted numeric ID from your `/users/<id>` profile URL, not your display name. The adapter reads your [public submissions listing](https://yukicoder.me/submissions), paginates the `submitter` filter, and downloads source only from the judge's public raw source route. This uses website markup rather than the [documented API](https://yukicoder.me/wiki/api), so markup changes can require an adapter update. Unless a timestamp contains an explicit offset, it is interpreted as Japan Standard Time. Result visibility can vary by submission.

For Aizu, Library Checker and yukicoder, an authentication/access error or persistent rate limit on history defers the whole judge rather than using partial history. A challenge or persistent rate limit on source defers remaining source requests for that judge; an individual unavailable source remains pending. Aizu's public English description can be missing for some tasks. Library Checker reads the same [versioned statement as the frontend](https://github.com/yosupo06/library-checker-frontend), and yukicoder uses the statement displayed on the task page.

### Kattis (experimental)

Sign in at [Open Kattis](https://open.kattis.com/) and download [your `.kattisrc`](https://open.kattis.com/download/kattisrc). In the `[user]` section, copy the `username` value to `KATTIS_HANDLE` and the `token` value to `KATTIS_TOKEN`. Do not upload the file or copy its server URLs into the workflow. If the token stops working, download the file again and check that you used the current token for the same account. The adapter uses the [official CLI's script login](https://github.com/Kattis/kattis-cli/blob/master/submit.py), [AutoKattis's paginated submissions tab](https://github.com/RussellDash332/autokattis), and the [community downloader's source links](https://github.com/0xecho/KattisSubmissionsDownloader). It defaults to Accepted and only archives submissions with a single accessible source file.

### Timus (experimental)

Find the numeric JUDGE_ID assigned to your account (also the `id` in your Timus author profile URL). Put it in `TIMUS_HANDLE` and save the Timus account password as `TIMUS_PASSWORD`. Follow the [Timus FAQ](https://acm.timus.ru/faq.aspx?locale=en) to recover your credentials or confirm that your recent submissions have code links. The adapter reads the main archive status pages filtered by author and follows the server's next cursor. It sends credentials in the HTTPS source form body, not as query parameters, following the [TimusSave form flow](https://github.com/pengw0048/TimusSave). The example uses `Asia/Yekaterinburg`; confirm it matches the status page's displayed time before enabling writes. Contest history outside the main archive is not included.

### SPOJ (experimental)

Confirm that you can sign in at [SPOJ](https://www.spoj.com/) with your SPOJ username and password. Set `SPOJ_HANDLE` to that username and put the site password in `SPOJ_PASSWORD`. The adapter submits the same-origin password login form; it does not run a third-party sign-in flow. See the [community status-page downloader](https://github.com/dipta007/spoj-code-downloader) and the [community source-download route](https://github.com/sanchitnarula/SPOJ-Solution-Downloader). If the expected source route returns 404, the adapter tries the documented community download variant. A browser verification challenge is not bypassed.

### CodeChef (experimental)

Sign in at [CodeChef](https://www.codechef.com/), open one of your accepted submissions, and copy the Cookie header **value** for the same origin to `CODECHEF_COOKIE`. Set `CODECHEF_HANDLE` to your username. The adapter follows account-scoped status links in the solved-problems section, reads accepted rows with original timestamps, and requests `viewplaintext` for those IDs. It follows the [community history scraper](https://github.com/th3c0d3br34ker/submissions-scraper-selenium) and [CodeSync plaintext source flow](https://github.com/rithikg24/CodeSync). Only submissions reachable from the rendered profile links are covered; the adapter does not infer dates from solved summaries. Refresh the session if the site denies access.

For these four adapters, start with dry-run and confirm the timestamp timezone and expected paths. History access errors and unexpected login responses skip that judge without committing partial history. A challenge or persistent rate limit on source defers remaining source requests; denied or unavailable source is never marked archived. Problem statements are best effort: access controls or markup changes on these sites can prevent copying them.

The `verdicts` filter applies only to completed submissions exposed by the judge's history and source routes. In particular, CodeChef covers only problems linked by its profile, CSES only results linked by its task pages, and public judges may hide the source of failed attempts.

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

## Verification boundary

Public checks confirmed Codeforces `user.status` and normal/gym contest lists, AtCoder Problems history and its inclusive cursor, DMOJ's filtered API v2 submission listing, and the public CSES task and list pages. VNOJ API and an AtCoder source page returned HTTP 403 from the development environment. DMOJ source without a signed-in session returned HTTP 403. Authenticated LeetCode, Codeforces source, HackerRank, DMOJ/VNOJ source, and CSES results were tested with fixtures, not a real logged-in session.

The [live archive workflow](../.github/workflows/e2e.yml) checks GitHub-hosted access to selected public Aizu, Library Checker, and yukicoder submissions. It writes and pushes to runner-local Git repositories without publishing the test archives. It also checks Codeforces public metadata in preview mode and separately exercises the published `@v1` with public Aizu data. These checks do not cover private source or access from every region.

Timus public status pagination and the source authentication form were checked live. Public SPOJ probes received a Cloudflare challenge, CodeChef requests returned HTTP 403, and the public Kattis probe did not expose an authenticated submission table. These are observations from development, not global availability claims. The four new authenticated flows were tested with fixtures, not with real credentials or on a hosted runner.

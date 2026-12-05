# Judge setup and coverage

Use your **own account** and a session you already have. Copy values in the browser's developer tools directly into **Settings → Secrets and variables → Actions → New repository secret**. Do not paste them into a terminal command, a chat, or version control. Keep credentials limited to the HTTPS judge origin, and refresh an expired session in your browser. The tool does not log raw HTTP responses or secret values.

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

### LeetCode

1. Sign in at [leetcode.com](https://leetcode.com/). In DevTools, open **Application/Storage → Cookies** for that site.
2. Copy the value of `LEETCODE_SESSION` to its namesake secret. Copy the value of `csrftoken` to `LEETCODE_CSRF_TOKEN`. Do not include the cookie names in either secret.
3. Set `handle` to your LeetCode username, not your display name. The action checks the login before it reads history. Private/locked source that cannot be retrieved remains unarchived.

The adapter follows the [original Action's GraphQL flow](https://github.com/joshcai/leetcode-sync) without requiring the workflow to force-update the branch. LeetCode Global is the supported origin; the schema of other deployments is not covered.

### Codeforces

1. At [Codeforces API settings](https://codeforces.com/settings/api), create a key while signed in as the account to archive.
2. Save the key and secret as `CF_API_KEY` and `CF_API_SECRET`; set `handle` to that account's handle.
3. The [Codeforces signature](https://codeforces.com/apiHelp) is generated for each request. The importer only accepts submissions owned by the handle and defers contests whose public contest metadata is not finished. It will not substitute a public code scrape if the authorized source is not present.

For a metadata-only preview without credentials, use `public_only: true` with dry-run. The action queries the public submission history without requesting any source. CI uses this setting to run the composite action from a GitHub-hosted runner.

**Codeforces Gym** uses the same `codeforces` entry, not a second adapter. The adapter loads both normal and Gym contest metadata using [`contest.list`](https://codeforces.com/apiHelp/methods#contest.list) and imports Gym records when [`user.status`](https://codeforces.com/apiHelp/methods#user.status) returns them for your account. Gym submissions keep the existing Codeforces archive layout and link back to `/gym/<contest-id>/submission/<id>`. Private or active Gym contests and source omitted by the API are not scraped.

### AtCoder

Set `handle` to your AtCoder user ID. No token is required for public submissions. The [AtCoder Problems API](https://github.com/kenkoooo/AtCoderProblems/blob/master/doc/api.md) is unofficial and can lag behind AtCoder. The adapter paces its requests and uses one-second cursor overlap to avoid dropping rows at page boundaries. It reads code from the official submission page when publicly visible. Requests blocked by the judge or unavailable during an active contest aren't bypassed; code remains pending for later runs.

Observed source-page HTTP 403 responses came from CloudFront (`Server: CloudFront`, `X-Cache: Error from cloudfront`); a public task page worked at the same time. This confirms an edge block on the tested source pages, not that it depends on IP alone. A recognized edge block or persistent rate limit pauses source lookups for the rest of that run. Other judges continue. A plain 403 skips only that submission. No blocked submission is marked archived.

### HackerRank (experimental)

1. Sign in at [hackerrank.com](https://www.hackerrank.com/) and visit [your community submission history](https://www.hackerrank.com/submissions/all). This adapter does not archive company assessments.
2. In DevTools, use **Application/Storage → Cookies** to copy the `_hrank_session` value or **Network → Request Headers** to copy the whole Cookie header **value** into `HR_COOKIE`. This HttpOnly cookie is not available from `document.cookie`.
3. Set `handle` to your username. Practice is included; optionally name other contests with `contests: [projecteuler]`. If the endpoint returns 403/404 for an optional contest, that scope is skipped with a warning.
4. Dry-run first and confirm the listed paths match your submissions. If submissions appear in the browser but the run fails on the history feed or reports missing code, refresh the cookie and try again.

The [observed community REST endpoints](https://github.com/muhammadali382/hackersync/blob/main/docs/hackerrank-api-notes.md) are not an official API. The adapter verifies account ownership, rejects mismatched details/assessments, validates pagination, and treats an unexpectedly empty history as a session/feed problem. It does not use solved challenge summaries as submissions or invent timestamps for incomplete records.

### DMOJ and VNOJ (VNOJ experimental)

1. Sign in at [DMOJ](https://dmoj.ca/) or [VNOJ](https://oj.vnoi.info/) and open a result whose source you can view. In DevTools **Network**, copy the Cookie header **value** for a request to that judge.
2. Put the value in `DMOJ_COOKIE` or `VNOJ_COOKIE` and set the corresponding judge handle. For a trusted compatible instance, set `base_url: https://your-judge.example` and use a separate same-origin cookie.

The [DMOJ server implementation](https://github.com/DMOJ/online-judge) exposes `/api/v2/submissions` and `/src/<id>/raw`, with source visibility subject to the site's access rules. Compatible instances can differ in pagination, visibility, or access from GitHub runners.

VNOJ returned HTTP 403 and `CF-Mitigated: challenge` for both its API and home page in development. This confirms a Cloudflare challenge, but does not identify the trigger or prove that every GitHub runner IP is blocked. If VNOJ's inventory is challenged, forbidden or still rate limited after retries, the action warns and skips that judge for the run without checkpointing partial history. A challenge on source downloads instead pauses those downloads. Subsequent runs can retry normally; the action does not attempt to bypass challenges.

### CSES (experimental)

1. Sign in at [CSES](https://cses.fi/) and open its Problem Set. In DevTools **Network**, copy the Cookie header **value** to `CSES_COOKIE`.
2. Set `handle` to the account name shown in the header, or to the numeric ID in your account URL (quoted). If a result's displayed submission time does not contain a UTC offset, match `timezone` to the display.
3. Start with a dry run. CSES exposes no official bulk history API: the adapter visits solved task pages and reads the linked verdict, timestamp, language and code from individual result pages. Only results exposed in those pages can be imported. This method is slower and sensitive to markup changes.

### Aizu Online Judge

Use `aizu` and set `handle` to your Aizu user ID. The [official API](https://onlinejudge.u-aizu.ac.jp/api-docs) exposes zero-based pages at `/api/submission_records/users/<handle>` and review details at `/api/reviews/<judgeId>`. Only accepted records owned by that user and source with a public review policy are archived. The source can be unavailable even if the result is public. Timestamps come from the API's submission timestamp in milliseconds.

### Library Checker

Use `library-checker` and set `handle` to your exact username on [Library Checker](https://judge.yosupo.jp/). The [official v3 API](https://judge.yosupo.jp/api/swagger/index.html) lists accepted submissions filtered by username with offset pagination. The adapter checks the detail's submission ID, owner, problem and verdict before archiving public source. It uses the original `submission_time`.

### yukicoder (experimental)

Use `yukicoder` and set `handle` to the quoted numeric ID from your `/users/<id>` profile URL, not your display name. The adapter reads your [public submissions listing](https://yukicoder.me/submissions), paginates the `submitter` filter, and downloads source only from the judge's public raw source route. This uses website markup rather than the [documented API](https://yukicoder.me/wiki/api), so markup changes can require an adapter update. Unless a timestamp contains an explicit offset, it is interpreted as Japan Standard Time. Result visibility can vary by submission.

Aizu, Library Checker, and yukicoder do not download problem statements. For these adapters, an authentication/access error or persistent rate limit on history defers the whole judge rather than using partial history. A challenge or persistent rate limit on source defers remaining source requests for that judge; an individual unavailable source remains pending.

## Other judges assessed

These are research findings, not claims that a service has no API or that it is inaccessible from every runner. A history-only or solved-problem feed is not enough to archive original code with its submission timestamp.

| Judge | Status and reason |
| --- | --- |
| [CodeChef](https://www.codechef.com/) | Deferred. The public site/API probe returned HTTP 403; no current, reliable account-history and source pair was verified. |
| [SPOJ](https://www.spoj.com/tutorials/) | Deferred. Public requests were blocked with HTTP 403; no supported access path for the user's code was verified. |
| [Kattis](https://open.kattis.com/) | Deferred. Public profile worked, but the tested public history route did not yield a submission table. [AutoKattis](https://github.com/RussellDash332/autokattis) shows a community scraping approach; authenticated history and code were not verified. |
| [Timus](https://acm.timus.ru/faq.aspx) | Deferred. Status pages expose timestamps and verdicts, but the judge requires the competitor's JUDGE_ID and password for source access. The authenticated flow was not verified. |
| [UVa / Online Judge](https://onlinejudge.org/) | Deferred. The [uHunt API](https://uhunt.onlinejudge.org/api) documents user and submission history; the tested username lookup returned HTTP 502, and the published methods don't provide source. |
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

Aizu page 0 and page 1, a public Aizu review, filtered Library Checker history and source detail, and two filtered yukicoder pages plus a raw source response were checked live without credentials. Private sources, other regions, and hosted-runner reachability for these endpoints were not verified.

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

## Verification boundary

Public checks confirmed Codeforces `user.status` and normal/gym contest lists, AtCoder Problems history and its inclusive cursor, DMOJ's filtered API v2 submission listing, and the public CSES task and list pages. VNOJ API and an AtCoder source page returned HTTP 403 from the development environment. DMOJ source without a signed-in session returned HTTP 403. Authenticated LeetCode, Codeforces source, HackerRank, DMOJ/VNOJ source, and CSES results were tested with fixtures, not a real logged-in session.

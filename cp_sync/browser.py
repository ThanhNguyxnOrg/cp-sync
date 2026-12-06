import argparse
import atexit
import os
import re
import sys
from functools import partial
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit, urlunsplit

import requests
from requests.structures import CaseInsensitiveDict

from .config import BROWSER_CHANNELS
from .http import HTTP, HTTPError, access_block
from .model import SyncError

BROWSER_JUDGES = ("spoj", "vnoj", "dmoj")
CHALLENGE_TITLE = re.compile(rb"<title[^>]*>\s*just a moment(?:\.{3}|\xe2\x80\xa6)?\s*</title>", re.I)
SPOJ_STATUS_DOM = """(html, url) => {
    if (location.href.split("#", 1)[0] !== url) return null;
    return [...html.querySelectorAll("table")].some(table => {
        const header = [...table.rows].find(row => [...row.cells].some(cell => cell.tagName === "TH"));
        const headings = header ? [...header.cells].map(cell => cell.textContent.trim().toLowerCase()) : [];
        return ["id", "date", "problem", "result"].every(name => headings.includes(name)) &&
            (headings.includes("lang") || headings.includes("language"));
    }) ? html.outerHTML : null;
}"""


class BrowserResponse:
    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = CaseInsensitiveDict(headers)
        self.content = body
        self.text = body.decode("utf-8", errors="replace")

    def json(self):
        import json
        return json.loads(self.text)

    def cloudflare_challenge(self):
        return (access_block(self) == "Cloudflare challenge"
                or ("text/html" in self.headers.get("Content-Type", "").lower()
                    and bool(CHALLENGE_TITLE.search(self.content[:32768]))))


def navigation_response(response):
    headers = CaseInsensitiveDict(response.all_headers())
    if headers.get("CF-Mitigated", "").lower() == "challenge":
        return BrowserResponse(response.status, headers, b"")
    return BrowserResponse(response.status, headers, response.body())


def with_params(url, params):
    if not params:
        return url
    parts = urlsplit(url)
    query = "&".join(filter(None, (parts.query, urlencode(params))))
    return urlunsplit(parts._replace(query=query))


def github_hosted():
    return os.environ.get("RUNNER_ENVIRONMENT", "").strip().lower() == "github-hosted"


def is_spoj_status(url):
    parts = urlsplit(url)
    return parts.hostname in ("www.spoj.com", "spoj.com") and parts.path.startswith("/status/")


def wait_for_enter(timeout):
    if sys.platform == "win32":
        import msvcrt

        deadline = monotonic() + timeout
        while monotonic() < deadline:
            if msvcrt.kbhit() and msvcrt.getwch() in ("\r", "\n"):
                return True
            sleep(0.05)
        return False

    from select import select

    if not select([sys.stdin], [], [], timeout)[0]:
        return False
    return bool(sys.stdin.readline())


class BrowserSession:
    """Requests-like session backed by the user's own persistent browser profile."""

    def __init__(self, profile="", *, headless=True, channel="", cdp_url="", launcher=None):
        if github_hosted():
            raise SyncError("browser_profile is for local or self-hosted runs only")
        self.cdp_url = cdp_url
        self.profile = None
        if not cdp_url:
            self.profile = Path(os.path.expandvars(profile)).expanduser()
            if not self.profile.is_dir():
                raise SyncError(f"browser profile directory not found: {self.profile}")
        self.headless = headless
        self.launcher = launcher or (partial(attach_browser, cdp_url) if cdp_url
                                     else partial(launch_profile, channel=channel))
        self.context = None
        self.page = None
        self.headers = {}

    def open(self):
        if self.context is None:
            self.context = self.launcher(self.profile, self.headless)
            if self.cdp_url:
                self.page = self.context.new_page()
            else:
                self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            atexit.register(self.close)
        return self.context

    def close(self):
        context, self.context = self.context, None
        if context is not None:
            try:
                if self.cdp_url:
                    self.page.close()
                    context.detach()
                else:
                    context.close()
            except Exception:
                pass

    def request(self, method, url, *, timeout=35, allow_redirects=False, headers=None, params=None,
                data=None, json=None):
        context = self.open()
        url = with_params(url, params)
        extra = {key: value for key, value in (headers or {}).items()
                 if key.lower() not in ("cookie", "user-agent")}
        # Page headers also reach subresources; keep credentials on a single request.
        authorized = "Authorization" in CaseInsensitiveDict(extra)
        try:
            if method == "GET" and not authorized:
                self.page.set_extra_http_headers(extra)
                return self.navigate(url, timeout)
            response = context.request.fetch(
                url, method=method, headers=extra, form=data, data=json,
                max_redirects=0 if authorized or not allow_redirects else 20, timeout=timeout * 1000,
            )
            return BrowserResponse(response.status, response.headers, response.body())
        except (requests.RequestException, HTTPError):
            raise
        except Exception as error:
            raise requests.ConnectionError(str(error)) from None

    def navigate(self, url, timeout):
        interactive = ((self.cdp_url or not self.headless)
                       and os.environ.get("CP_SYNC_INTERACTIVE") == "1" and sys.stdin.isatty())
        spoj_status = interactive and is_spoj_status(url)
        candidates = []

        def verified_navigation(response):
            request = response.request
            return (response.url == url and 200 <= response.status < 300 and request.method == "GET"
                    and request.is_navigation_request() and request.frame == self.page.main_frame
                    and response.headers.get("cf-mitigated", "").lower() != "challenge")

        def record(response):
            if verified_navigation(response):
                candidates.append(response)

        if interactive:
            self.page.on("response", record)
        try:
            first, blocked = self.goto(url, timeout)
            if not blocked.cloudflare_challenge():
                return blocked
            if interactive:
                final = self.wait_for_verified_response(url, verified_navigation, candidates, first, 30000,
                                                        spoj_status=spoj_status)
                if final is not None:
                    return final
                instruction = ("Once the requested SPOJ status table is visible in this browser, press Enter"
                               if spoj_status else
                               "Complete the check in the cp-sync tab in your browser, then press Enter")
                print(f"{instruction} (within 2 minutes; Ctrl+C to cancel).", file=sys.stderr, flush=True)
                if wait_for_enter(120):
                    final = self.wait_for_verified_response(url, verified_navigation, candidates, first, 5000,
                                                            spoj_status=spoj_status, include_user_tabs=True)
                    if final is not None:
                        return final
            raise HTTPError(urlsplit(url).hostname, blocked.status_code, "Cloudflare challenge", response=blocked)
        finally:
            if interactive:
                self.page.remove_listener("response", record)

    def goto(self, url, timeout):
        responses = []
        downloads = []
        deadline = monotonic() + timeout

        def record(response):
            request = response.request
            if not request.is_navigation_request() or request.frame != self.page.main_frame:
                return
            while request.redirected_from is not None:
                request = request.redirected_from
            if request.url == url:
                responses.append(response)

        def record_download(download):
            downloads.append(download)

        self.page.on("response", record)
        self.page.on("download", record_download)
        try:
            try:
                response = self.page.goto(url, wait_until="load", timeout=timeout * 1000)
            except Exception as error:
                if "Download is starting" not in str(error) or not responses:
                    raise
                response = responses[-1]
                headers = CaseInsensitiveDict(response.all_headers())
                if not 200 <= response.status < 300 or headers.get("CF-Mitigated", "").lower() == "challenge":
                    return response, BrowserResponse(response.status, headers, b"")
                download = next((item for item in downloads if item.url == response.url), None)
                if download is None:
                    remaining = (deadline - monotonic()) * 1000
                    if remaining <= 0:
                        raise
                    download = self.page.wait_for_event(
                        "download", predicate=lambda item: item.url == response.url, timeout=remaining,
                    )
                headers.setdefault("Content-Type", "text/plain")
                try:
                    return response, BrowserResponse(response.status, headers, Path(download.path()).read_bytes())
                finally:
                    download.delete()
            if response is None:
                raise requests.ConnectionError("browser returned no response")
            return response, navigation_response(response)
        finally:
            self.page.remove_listener("download", record_download)
            self.page.remove_listener("response", record)

    def read_spoj_status(self, url, *, deadline, include_user_tabs):
        from playwright.sync_api import Error as PlaywrightError

        pages = [self.page]
        if include_user_tabs and self.cdp_url:
            pages.extend(page for page in self.context.pages if page is not self.page)
        for page in pages:
            if page.url.split("#", 1)[0] != url:
                continue
            remaining = (deadline - monotonic()) * 1000
            if remaining <= 0:
                return None
            try:
                html = page.locator("html").evaluate(SPOJ_STATUS_DOM, url, timeout=min(750, remaining))
            except PlaywrightError:
                continue
            if html:
                return BrowserResponse(200, {"Content-Type": "text/html"}, html.encode("utf-8"))
        return None

    def wait_for_verified_response(self, url, predicate, candidates, first, timeout, *,
                                   spoj_status=False, include_user_tabs=False):
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        deadline = monotonic() + timeout / 1000
        while True:
            while candidates:
                response = candidates.pop(0)
                if response is not first:
                    result = navigation_response(response)
                    if not result.cloudflare_challenge():
                        return result
            if spoj_status:
                result = self.read_spoj_status(url, deadline=deadline, include_user_tabs=include_user_tabs)
                if result is not None:
                    return result
            remaining = (deadline - monotonic()) * 1000
            if remaining <= 0:
                return None
            try:
                self.page.wait_for_event("response", predicate=predicate,
                                         timeout=min(250, remaining) if spoj_status else remaining)
            except PlaywrightTimeout:
                if not spoj_status:
                    return None


def launch_profile(profile, headless, *, channel=""):
    if github_hosted():
        raise SyncError("browser_profile is for local or self-hosted runs only")
    if channel and channel not in BROWSER_CHANNELS:
        raise SyncError(f"browser_channel must be one of {', '.join(BROWSER_CHANNELS)}")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SyncError("browser_profile needs Playwright: pip install 'cp-sync[browser]'") from None
    playwright = sync_playwright().start()
    try:
        options = {"channel": channel} if channel else {}
        return playwright.chromium.launch_persistent_context(str(profile), headless=headless, **options)
    except Exception:
        playwright.stop()
        install = f"confirm {channel} is installed" if channel else "run python -m playwright install chromium"
        raise SyncError(f"could not open the browser profile; {install} and close other browsers using it") from None


class AttachedContext:
    """The default context of a browser the user started; cp-sync only opens and closes its own tab."""

    def __init__(self, playwright, browser):
        self.playwright = playwright
        self.browser = browser
        self.context = browser.contexts[0] if browser.contexts else browser.new_context()
        self.request = self.context.request

    def new_page(self):
        return self.context.new_page()

    @property
    def pages(self):
        return self.context.pages

    def detach(self):
        self.playwright.stop()


def attach_browser(cdp_url, profile=None, headless=None):
    if github_hosted():
        raise SyncError("browser_cdp_url is for local or self-hosted runs only")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SyncError("browser_cdp_url needs Playwright: pip install 'cp-sync[browser]'") from None
    playwright = sync_playwright().start()
    try:
        browser = playwright.chromium.connect_over_cdp(cdp_url)
    except Exception:
        playwright.stop()
        raise SyncError(f"could not attach to the browser at {cdp_url}; start it with --remote-debugging-port") from None
    return AttachedContext(playwright, browser)


def browser_http(judge, interval, launcher=None):
    http = HTTP(interval)
    http.session = BrowserSession(judge.browser_profile, headless=judge.browser_headless,
                                  channel=judge.browser_channel, cdp_url=judge.browser_cdp_url,
                                  launcher=launcher)
    return http


def installed_channels():
    if sys.platform == "win32":
        roots = [Path(os.environ[key]) for key in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)")
                 if os.environ.get(key)]
        locations = ("Google/Chrome/Application/chrome.exe", "Google/Chrome Beta/Application/chrome.exe",
                     "Microsoft/Edge/Application/msedge.exe", "Microsoft/Edge Beta/Application/msedge.exe")
    elif sys.platform == "darwin":
        roots = [Path("/Applications")]
        names = ("Google Chrome", "Google Chrome Beta", "Microsoft Edge", "Microsoft Edge Beta")
        locations = [f"{name}.app/Contents/MacOS/{name}" for name in names]
    else:
        roots = [Path("/opt")]
        locations = ("google/chrome/chrome", "google/chrome-beta/chrome",
                     "microsoft/msedge/msedge", "microsoft/msedge-beta/msedge")
    return [channel for channel, location in zip(BROWSER_CHANNELS, locations)
            if any((root / location).is_file() for root in roots)]


def login(argv=None):
    """Open the profile in a visible window so the user can sign in to the judge by hand."""
    parser = argparse.ArgumentParser(description=login.__doc__)
    parser.add_argument("profile_dir", nargs="?")
    parser.add_argument("judge_url", nargs="?")
    parser.add_argument("--channel", choices=BROWSER_CHANNELS, default="")
    parser.add_argument("--list-channels", action="store_true", help="list detected Chrome and Edge installations")
    args = parser.parse_args(argv)
    if args.list_channels:
        for channel in installed_channels():
            print(channel)
        return 0
    if not args.profile_dir or not args.judge_url:
        parser.error("profile_dir and judge_url are required")
    profile = Path(os.path.expandvars(args.profile_dir)).expanduser()
    try:
        if github_hosted():
            raise SyncError("browser_profile is for local or self-hosted runs only")
        profile.mkdir(parents=True, exist_ok=True)
        context = launch_profile(profile, headless=False, channel=args.channel)
    except SyncError as error:
        print(f"cp-sync: {error}", file=sys.stderr)
        return 1
    try:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(args.judge_url)
        input("Sign in in the browser window, then press Enter here to save the profile... ")
    finally:
        context.close()
    return 0


if __name__ == "__main__":
    sys.exit(login())

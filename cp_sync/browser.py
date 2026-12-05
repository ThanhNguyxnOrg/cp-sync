import atexit
import os
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit

import requests
from requests.structures import CaseInsensitiveDict

from .http import HTTP
from .model import SyncError

BROWSER_JUDGES = ("spoj", "vnoj")


class BrowserResponse:
    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = CaseInsensitiveDict(headers)
        self.content = body
        self.text = body.decode("utf-8", errors="replace")

    def json(self):
        import json
        return json.loads(self.text)


def with_params(url, params):
    if not params:
        return url
    parts = urlsplit(url)
    query = "&".join(filter(None, (parts.query, urlencode(params))))
    return urlunsplit(parts._replace(query=query))


def github_hosted():
    return os.environ.get("RUNNER_ENVIRONMENT", "").strip().lower() == "github-hosted"


class BrowserSession:
    """Requests-like session backed by the user's own persistent browser profile."""

    def __init__(self, profile, *, headless=True, launcher=None):
        if github_hosted():
            raise SyncError("browser_profile is for local or self-hosted runs only")
        self.profile = Path(os.path.expandvars(profile)).expanduser()
        if not self.profile.is_dir():
            raise SyncError(f"browser profile directory not found: {self.profile}")
        self.headless = headless
        self.launcher = launcher or launch_profile
        self.context = None
        self.page = None
        self.headers = {}

    def open(self):
        if self.context is None:
            self.context = self.launcher(self.profile, self.headless)
            self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
            atexit.register(self.close)
        return self.context

    def close(self):
        context, self.context = self.context, None
        if context is not None:
            try:
                context.close()
            except Exception:
                pass

    def request(self, method, url, *, timeout=35, allow_redirects=False, headers=None, params=None,
                data=None, json=None):
        context = self.open()
        url = with_params(url, params)
        extra = {key: value for key, value in (headers or {}).items()
                 if key.lower() not in ("cookie", "user-agent")}
        try:
            if method == "GET":
                self.page.set_extra_http_headers(extra)
                response = self.page.goto(url, wait_until="load", timeout=timeout * 1000)
                if response is None:
                    raise requests.ConnectionError("browser returned no response")
                return BrowserResponse(response.status, response.all_headers(), response.body())
            response = context.request.fetch(
                url, method=method, headers=extra, form=data, data=json,
                max_redirects=0 if not allow_redirects else 20, timeout=timeout * 1000,
            )
            return BrowserResponse(response.status, response.headers, response.body())
        except requests.RequestException:
            raise
        except Exception as error:
            raise requests.ConnectionError(str(error)) from None


def launch_profile(profile, headless):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SyncError("browser_profile needs Playwright: pip install 'cp-sync[browser]' "
                        "and python -m playwright install chromium") from None
    playwright = sync_playwright().start()
    try:
        return playwright.chromium.launch_persistent_context(str(profile), headless=headless)
    except Exception:
        playwright.stop()
        raise SyncError("could not open the browser profile; close other browsers using it") from None


def browser_http(judge, interval, launcher=None):
    http = HTTP(interval)
    http.session = BrowserSession(judge.browser_profile, headless=judge.browser_headless, launcher=launcher)
    return http


def login(argv=None):
    """Open the profile in a visible window so the user can sign in to the judge by hand."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -m cp_sync.browser <profile-dir> <judge-url>", file=sys.stderr)
        return 2
    profile = Path(os.path.expandvars(args[0])).expanduser()
    profile.mkdir(parents=True, exist_ok=True)
    context = launch_profile(profile, headless=False)
    page = context.pages[0] if context.pages else context.new_page()
    page.goto(args[1])
    input("Sign in in the browser window, then press Enter here to save the profile... ")
    context.close()
    return 0


if __name__ == "__main__":
    sys.exit(login())

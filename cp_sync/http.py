import time
from urllib.parse import urlsplit

import requests

from .model import SyncError


class HTTPError(SyncError):
    def __init__(self, host, status, blocked_by=None):
        super().__init__(f"{host}: HTTP {status}")
        self.status = status
        self.blocked_by = blocked_by


def access_block(response):
    if response.headers.get("CF-Mitigated", "").lower() == "challenge":
        return "Cloudflare challenge"
    if (response.status_code == 403
            and response.headers.get("Server", "").lower() == "cloudfront"
            and response.headers.get("X-Cache", "").lower() == "error from cloudfront"):
        return "CloudFront block"
    return None


class HTTP:
    def __init__(self, interval=1.1):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "cp-sync/0.1 (competitive programming archive)"
        self.interval = interval
        self.last = 0.0

    def request(self, method, url, **kwargs):
        host = urlsplit(url).hostname
        for attempt in range(3):
            time.sleep(max(0, self.last + self.interval - time.monotonic()))
            self.last = time.monotonic()
            try:
                response = self.session.request(
                    method, url, timeout=35, allow_redirects=False, **kwargs
                )
            except requests.RequestException:
                if attempt == 2:
                    raise SyncError(f"{host}: request failed") from None
            else:
                if block := access_block(response):
                    raise HTTPError(host, response.status_code, block)
                if 200 <= response.status_code < 300:
                    return response
                if response.status_code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise HTTPError(host, response.status_code)
                retry = response.headers.get("Retry-After", "")
                if retry.isdecimal():
                    if int(retry) > 120:
                        raise HTTPError(host, response.status_code)
                    time.sleep(int(retry))
                    continue
            time.sleep(2 ** attempt)

    def json(self, url, **kwargs):
        method = "POST" if "json" in kwargs else "GET"
        try:
            return self.request(method, url, **kwargs).json()
        except ValueError:
            raise SyncError(f"{urlsplit(url).hostname}: invalid JSON response") from None

    def text(self, url, **kwargs):
        return self.request("GET", url, **kwargs).text

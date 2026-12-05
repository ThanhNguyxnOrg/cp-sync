import time
from datetime import UTC
from email.utils import parsedate_to_datetime
from random import uniform
from urllib.parse import urlsplit

import requests

from .model import SyncError

MAX_RETRY_AFTER = 120


class HTTPError(SyncError):
    def __init__(self, host, status, blocked_by=None, *, retry_after=None):
        super().__init__(f"{host}: HTTP {status}")
        self.status = status
        self.blocked_by = blocked_by
        self.retry_after = retry_after


def retry_after_seconds(value):
    value = value.strip()
    if value.isascii() and value.isdecimal():
        try:
            return int(value)
        except ValueError:
            return MAX_RETRY_AFTER + 1
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return max(0, date.timestamp() - time.time())
    except (ValueError, OverflowError, OSError):
        return None


def retryable_status(status):
    return status == 429 or 500 <= status < 600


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

    def request(self, method, url, *, min_interval=0, **kwargs):
        host = urlsplit(url).hostname
        for attempt in range(3):
            time.sleep(max(0, self.last + max(self.interval, min_interval) - time.monotonic()))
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
                if not retryable_status(response.status_code):
                    raise HTTPError(host, response.status_code)
                retry = retry_after_seconds(response.headers.get("Retry-After", ""))
                if attempt == 2 or (retry is not None and retry > MAX_RETRY_AFTER):
                    raise HTTPError(host, response.status_code, retry_after=retry)
                if retry is not None:
                    time.sleep(retry)
                    continue
            time.sleep(2 ** attempt + uniform(0, 1))

    def json(self, url, **kwargs):
        method = "POST" if "json" in kwargs else "GET"
        try:
            return self.request(method, url, **kwargs).json()
        except ValueError:
            raise SyncError(f"{urlsplit(url).hostname}: invalid JSON response") from None

    def text(self, url, **kwargs):
        return self.request("GET", url, **kwargs).text

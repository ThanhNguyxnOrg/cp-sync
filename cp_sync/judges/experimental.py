import re
from datetime import datetime, time, timedelta
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bs4 import BeautifulSoup

from ..model import timestamp
from .base import PublicArchiveAdapter


class Unavailable(Exception):
    pass


class ExperimentalWebAdapter(PublicArchiveAdapter):
    access_label = "experimental"
    history_access_statuses = (301, 302, 303, 307, 308, 401, 403, 404, 429)
    source_access_statuses = (301, 302, 303, 307, 308, 401, 403, 404)
    interval = 2.1

    def list_submissions(self):
        try:
            return super().list_submissions()
        except Unavailable as error:
            self.warn_once("history", f"{error}; skipping this judge without writing partial history")
            return []

    def original_time(self, cell, formats=(), *, display_zone=None, reference=None):
        if cell is None:
            self.warn_once("timestamp", "submission has no original timestamp column; skipping it")
            return None
        tag = cell.select_one("[datetime], [data-timestamp]")
        raw = ((tag.get("datetime") or tag.get("data-timestamp")) if tag else
               cell.get("datetime") or cell.get("data-timestamp") or cell.get("title"))
        for value in filter(None, (raw, cell.get_text(" ", strip=True))):
            value = " ".join(value.split())
            if re.fullmatch(r"[0-9]{10}", value):
                return timestamp(value)
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                continue
            if reference is not None and re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}", value):
                try:
                    when = datetime.combine(reference.date(), time.fromisoformat(value), reference.tzinfo)
                except ValueError:
                    continue
                if when > reference:
                    when -= timedelta(days=1)
                return timestamp(when)
            try:
                when = datetime.fromisoformat(value)
            except ValueError:
                for fmt in formats:
                    try:
                        when = datetime.strptime(value, fmt)
                        break
                    except ValueError:
                        continue
                else:
                    continue
            try:
                return timestamp(when, default_timezone=when.tzinfo or display_zone or ZoneInfo(self.config.timezone))
            except ZoneInfoNotFoundError:
                raise Unavailable(f"could not load timezone {self.config.timezone!r}; "
                                  "check the IANA timezone name and that tzdata is installed") from None
        self.warn_once("timestamp", "submission has no recognizable original timestamp; skipping it")
        return None

    def local_url(self, url, href):
        target = urljoin(url, href)
        if urlsplit(target).netloc == urlsplit(self.base).netloc and target.startswith(self.base + "/"):
            return target
        return None

    def next_page(self, page, current, path):
        for link in page.select("a[href]"):
            label = link.get_text(" ", strip=True).casefold()
            if ("next" not in link.get("rel", []) and not label.startswith("next")
                    and label not in ("›", "»", ">") and link.get("aria-label", "").casefold() != "next"):
                continue
            target = self.local_url(current, link["href"])
            if target and urlsplit(target).path.rstrip("/") == path.rstrip("/"):
                return target
        return None

    def download(self, url, *, method="GET", html_selector=None, **kwargs):
        response = self.http.request(method, url, headers=self.headers, **kwargs)
        mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if mime in ("text/plain", "application/octet-stream"):
            return response.text if "\x00" not in response.text else None
        if mime == "text/html" and html_selector:
            node = BeautifulSoup(response.text, "html.parser").select_one(html_selector)
            return node.get_text() if node else None
        return None

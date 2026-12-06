import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment

from ..files import write_text
from ..http import HTTP, HTTPError
from ..model import ProblemStatement, SyncError
from ..statement import statement_markdown


class Adapter:
    base_url = ""
    interval = 1.1
    custom_origin = False
    statements_paused = False

    def __init__(self, config, http=None):
        self.config = config
        self.http = http or HTTP(self.interval)
        self.base = (config.base_url or self.base_url).rstrip("/")
        if not self.custom_origin and self.base != self.base_url:
            raise SyncError(f"{config.name}: custom base_url is not supported")
        url = urlsplit(self.base)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or url.fragment or url.query or url.path):
            raise SyncError(f"{config.name}: base_url must be an HTTPS origin")
        self.handle = config.handle
        self.headers = {}
        self.warnings = set()

    def json(self, path, **kwargs):
        return self.http.json(self.base + path, headers=self.headers, **kwargs)

    def page(self, url, **kwargs):
        return BeautifulSoup(self.http.text(url, **kwargs), "html.parser")

    def source(self, submission):
        return submission.code

    def statement(self, submission):
        return None

    def warn_once(self, kind, message):
        if kind not in self.warnings:
            self.warnings.add(kind)
            print(f"WARNING: {self.config.name}: {message}")

    def save_parse_debug(self, page):
        directory = os.environ.get("CP_SYNC_DEBUG_DIR")
        if not directory:
            return
        snapshot = BeautifulSoup(str(page), "html.parser")
        for node in snapshot.select("script, style, form, iframe, template"):
            node.decompose()
        headers = {"id", "date", "problem", "result", "status", "time", "mem", "lang", "language"}
        for node in snapshot.find_all(string=True):
            if isinstance(node, Comment) or node.parent.name != "th" or node.strip().casefold() not in headers:
                node.extract()
        classes = {"problems", "submission-row", "name", "sub-info", "state", "status", "language", "time",
                   "bottom-pagination-bar", "content-description", "problem-content", "statusres", "slang",
                   *(f"kol{i}" for i in range(1, 8))}
        for node in snapshot.find_all(True):
            if node.name not in {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "div", "span",
                                  "input", "a", "strong", "b", "br", "time"}:
                node.unwrap()
                continue
            attrs = {}
            if kept := [value for value in node.get("class", []) if value in classes]:
                attrs["class"] = kept
            if node.get("id") in {"submissions-table", "content-left", "problem-content"}:
                attrs["id"] = node["id"]
            if node.name == "a" and node.has_attr("href"):
                attrs["href"] = "#redacted"
            if node.name == "input" and node.get("type") == "checkbox":
                attrs["type"] = "checkbox"
            if node.name in ("th", "td") and node.get("colspan") in ("2", "3", "4", "5", "6", "7", "8"):
                attrs["colspan"] = node["colspan"]
            node.attrs = attrs
        try:
            Path(directory).mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(prefix=f"{self.config.name}-",
                                    suffix=".html", dir=directory, delete=False) as output:
                write_text(output, str(snapshot))
                print(f"WARNING: {self.config.name}: redacted parse diagnostics saved to {output.name}")
        except OSError:
            self.warn_once("parse-debug", "could not save parse diagnostics")

    def read_statement(self, url, selector, *, metadata=None, fragment=False, inline_math=None, **kwargs):
        if self.statements_paused:
            return None
        try:
            return self.statement_from_page(self.page(url, **kwargs), url, selector, metadata=metadata,
                                            fragment=fragment, inline_math=inline_math)
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.statements_paused = True
                self.warn_once("statements", f"{error.blocked_by or error}; deferring remaining statement requests")
            elif error.status not in (301, 302, 303, 307, 308, 401, 403, 404):
                raise
        return None

    @staticmethod
    def statement_from_page(page, url, selector, *, metadata=None, fragment=False, inline_math=None):
        node = page.select_one(selector)
        if node:
            fields = {key: value.get_text(" ", strip=True) for key, css in (metadata or {}).items()
                      if (value := page.select_one(css))}
            body = statement_markdown(str(page) if fragment else str(node), url, inline_math=inline_math)
            return ProblemStatement(body, fields) if body else None
        return None


class PublicArchiveAdapter(Adapter):
    source_paused = False
    access_label = "public"
    history_access_statuses = (401, 403, 429)
    source_access_statuses = (302, 401, 403, 404)

    def list_submissions(self):
        try:
            return list(self.history())
        except HTTPError as error:
            if not error.blocked_by and error.status not in self.history_access_statuses:
                raise
            self.warn_once("history", f"{self.access_label} history unavailable ({error.blocked_by or error}); "
                           "skipping this judge without writing partial history; will retry next run")
            return []

    def source(self, submission):
        if self.source_paused:
            return None
        try:
            return self.public_source(submission)
        except HTTPError as error:
            if error.blocked_by or error.status == 429:
                self.source_paused = True
                self.warn_once("source-paused", f"{error.blocked_by or error}; "
                               "source downloads are paused for this run and will retry next time")
            elif error.status in self.source_access_statuses:
                self.warn_once("source", f"{self.access_label} source unavailable ({error}); "
                               "inaccessible submissions will retry next run")
            else:
                raise
            return None


def unique_pages():
    seen = set()

    def check(batch):
        signature = tuple(str(item["id"]) for item in batch)
        if not signature or signature in seen:
            raise SyncError("pagination returned an empty or repeated page")
        seen.add(signature)
    return check

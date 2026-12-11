import base64
import binascii
import hashlib
import html
import ipaddress
import re
import socket
import ssl
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import PurePosixPath
from urllib.parse import unquote_to_bytes, urljoin, urlsplit
from xml.etree import ElementTree

from .model import SyncError

MAX_IMAGE_BYTES = 5 * 1024 * 1024
RASTER_TYPES = {
    "image/png": ("png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    "image/jpeg": ("jpg", lambda data: data.startswith(b"\xff\xd8\xff")),
    "image/gif": ("gif", lambda data: data.startswith((b"GIF87a", b"GIF89a"))),
    "image/webp": ("webp", lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP"),
    "image/avif": ("avif", lambda data: data[4:12] == b"ftypavif"),
}
IMAGE_MIMES = RASTER_TYPES.keys() | {"application/octet-stream", "image/svg+xml"}
SVG_11_DOCTYPE = re.compile(
    rb"""\A((?:\xef\xbb\xbf)?(?:<\?xml[ \t\r\n][^?]*\?>)?[ \t\r\n]*)"""
    rb"""<!DOCTYPE[ \t\r\n]+svg[ \t\r\n]+PUBLIC[ \t\r\n]+"""
    rb"""(['"])-//W3C//DTD SVG 1\.1//EN\2[ \t\r\n]+"""
    rb"""(['"])http://www\.w3\.org/Graphics/SVG/1\.1/DTD/svg11\.dtd\3[ \t\r\n]*>""",
)


class SVGTreeBuilder(ElementTree.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("SVG document type declarations are not allowed")

    def pi(self, target, text):
        raise ValueError("SVG processing instructions are not allowed")


def svg_href_allowed(value):
    value = value.strip()
    if value.startswith("#"):
        return True
    header, sep, payload = value.partition(",")
    if not sep or not header.lower().startswith("data:"):
        return False
    mime, *encoding = header[5:].lower().split(";")
    if mime not in RASTER_TYPES or encoding not in ([], ["base64"]):
        return False
    data = unquote_to_bytes(payload)
    if encoding:
        try:
            data = base64.b64decode(data, validate=True)
        except binascii.Error:
            return False
    return RASTER_TYPES[mime][1](data)


def validated_svg(data):
    data = SVG_11_DOCTYPE.sub(rb"\1", data, count=1)
    try:
        root = ElementTree.fromstring(data, parser=ElementTree.XMLParser(target=SVGTreeBuilder()))
    except (ElementTree.ParseError, ValueError, LookupError):
        return None
    if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
        return None
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1].lower() in ("script", "foreignobject"):
            return None
        for key, value in node.attrib.items():
            name = key.rsplit("}", 1)[-1].lower()
            if name.startswith("on") or key == "{http://www.w3.org/XML/1998/namespace}base":
                return None
            if name == "href" and not svg_href_allowed(value):
                return None
            if name == "attributename" and value.strip().rsplit(":", 1)[-1].lower() == "href":
                return None
    return data


def image_content(mime, data):
    if mime == "image/svg+xml":
        if svg := validated_svg(data):
            return "svg", svg
    else:
        for extension, valid in RASTER_TYPES.values():
            if valid(data):
                return extension, data
    return None


IMAGE_LINK = re.compile(
    r"(?P<code>^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|(?P<ticks>`+)[^\n]*?(?P=ticks))"
    r"|(?<!\\)!\[[^\]\n]*\]\(\s*(?:<(?P<angle>[^<>\n]+)>"
    r"|(?P<md>(?:[^\s()<>]+|\([^\s()<>]*\))+))"
    r"|<img\b(?:[^<>'\"]|\"[^\"]*\"|'[^']*')*>",
    re.I | re.M | re.S,
)
HTML_SRC = re.compile(r"""\s(?P<name>[^\s=/>]+)(?:\s*=\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<bare>[^\s>]+)))?""")
ORIGINAL = re.compile(r"^\[Original problem\]\((https?://[^\s)]+)\)$", re.M | re.I)


def image_links(text, base=""):
    if not base and (link := ORIGINAL.search(text)):
        base = link[1]
    for match in IMAGE_LINK.finditer(text):
        start, end = -1, -1
        if match["code"]:
            continue
        if group := next((name for name in ("angle", "md") if match[name]), None):
            start, end = match.span(group)
        else:
            for attribute in HTML_SRC.finditer(match[0], 4):
                if attribute["name"].lower() == "src":
                    if group := next((name for name in ("double", "single", "bare") if attribute[name]), None):
                        start, end = (match.start() + index for index in attribute.span(group))
                    break
        if start < 0:
            continue
        value = html.unescape(text[start:end])
        if not value.startswith(("http://", "https://", "//")):
            if not base or not value.startswith("/"):
                continue
        if url := urljoin(base, value):
            if url.startswith(("http://", "https://")):
                yield start, end, url


@contextmanager
def open_image(url, timeout):
    target = urlsplit(url)
    secure = target.scheme == "https"
    port = 443 if secure else 80
    if (target.scheme not in ("https", "http") or not target.hostname or target.username is not None
            or target.password is not None or target.port not in (None, port)):
        raise ValueError("unsupported image URL")
    host = target.hostname.encode("idna").decode("ascii")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = {ipaddress.ip_address(addr[4][0]) for addr in addresses}
    if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
        raise ValueError("image URL must resolve only to public addresses")
    connection = (HTTPSConnection(host, port, timeout=timeout) if secure
                  else HTTPConnection(host, port, timeout=timeout))
    try:
        for address in dict.fromkeys(row[4][0] for row in addresses):
            try:
                connection.sock = socket.create_connection((address, port), timeout)
                break
            except OSError:
                continue
        if connection.sock is None:
            raise OSError("image connection failed")
        if secure:
            connection.sock = ssl.create_default_context().wrap_socket(connection.sock, server_hostname=host)
        path = target.path or "/"
        if target.query:
            path += "?" + target.query
        connection.request("GET", path, headers={"Accept": "image/*", "User-Agent": "cp-sync/0.1"})
        yield connection.getresponse()
    finally:
        connection.close()


class StatementImages:
    def __init__(self, limit):
        self.remaining = None if limit == "unlimited" else limit
        self.last = 0.0
        self.blocked = set()
        self.downloads = {}

    def fetch(self, url):
        deadline = time.monotonic() + 30
        for _ in range(4):
            host = urlsplit(url).hostname
            if host in self.blocked or self.remaining == 0:
                return None
            time.sleep(max(0, self.last + 2.1 - time.monotonic()))
            self.last = time.monotonic()
            if self.remaining is not None:
                self.remaining -= 1
            with open_image(url, 7) as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        return None
                    url = urljoin(url, location)
                    continue
                if response.status in (403, 429):
                    self.blocked.add(host)
                mime = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if response.status != 200 or mime not in IMAGE_MIMES:
                    return None
                size = response.getheader("Content-Length")
                if size is not None and not 0 < int(size) <= MAX_IMAGE_BYTES:
                    return None
                data = bytearray()
                while len(data) <= MAX_IMAGE_BYTES and time.monotonic() < deadline:
                    chunk = response.read1(min(65536, MAX_IMAGE_BYTES + 1 - len(data)))
                    if not chunk:
                        if size is None or len(data) == int(size):
                            return image_content(mime, bytes(data))
                        return None
                    data.extend(chunk)
                return None
        return None

    def localize(self, git, readme, text, base=""):
        parts = []
        changed = set()
        pos = 0
        for start, end, url in image_links(text, base):
            if url not in self.downloads:
                if self.remaining == 0:
                    continue
                try:
                    self.downloads[url] = self.fetch(url)
                except (OSError, ValueError, HTTPException):
                    self.downloads[url] = None
            if not (result := self.downloads[url]):
                continue
            extension, data = result
            filename = f"{hashlib.sha256(data).hexdigest()}.{extension}"
            link = PurePosixPath("images", filename)
            relative = (PurePosixPath(readme).parent / link).as_posix()
            try:
                path = git.path(relative)
                if path.exists():
                    if not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
                        continue
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with path.open("xb") as file:
                        file.write(data)
                    changed.add(relative)
            except (OSError, SyncError):
                continue
            parts.extend((text[pos:start], link.as_posix()))
            pos = end
        return "".join((*parts, text[pos:])), changed

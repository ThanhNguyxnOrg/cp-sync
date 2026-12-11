import io
import socket
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from cp_sync.images import MAX_IMAGE_BYTES, StatementImages, image_links, open_image


class ImageTests(unittest.TestCase):
    @staticmethod
    def image_response(mime, body, status=200):
        response = Mock(status=status, read1=io.BytesIO(body).read1)
        response.getheader.side_effect = lambda key, default=None: {
            "Content-Type": mime, "Content-Length": str(len(body)),
        }.get(key, default)
        return nullcontext(response)

    def test_only_image_destinations_outside_code_are_selected(self):
        text = (
            "[Original problem](https://example.com/tasks/a)\n"
            "![diagram](<https://example.com/image(1).png> \"A diagram\")\n"
            "<img alt=' src=ignored' data-src='ignore' src='/images/x.png?a=1&amp;b=2'>\n"
            "`![inline](https://example.com/ignore)`\n"
            "```text\n![fenced](https://example.com/ignore)\n```\n"
            "![local](images/already-local.png)"
        )
        self.assertEqual([url for _, _, url in image_links(text)],
                         ["https://example.com/image(1).png", "https://example.com/images/x.png?a=1&b=2"])

    def test_rejects_private_addresses_without_opening_a_connection(self):
        rows = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with patch("cp_sync.images.socket.getaddrinfo", return_value=rows), patch(
            "cp_sync.images.socket.create_connection",
        ) as connect:
            with self.assertRaisesRegex(ValueError, "public addresses"):
                with open_image("https://example.com/image.png", 7):
                    self.fail("opened private address")
            connect.assert_not_called()

    def test_enforces_mime_size_and_binary_signature(self):
        url = "https://example.com/image.png"
        for mime, size, body in (
            ("text/html", None, b"\x89PNG\r\n\x1a\n"),
            ("image/png", str(MAX_IMAGE_BYTES + 1), b"\x89PNG\r\n\x1a\n"),
            ("image/png", None, b"<html>not an image</html>"),
            ("image/png", None, b"\x89PNG\r\n\x1a\n" + b"x" * MAX_IMAGE_BYTES),
        ):
            with self.subTest(mime=mime, size=size, bytes=len(body)):
                response = Mock(status=200, read1=io.BytesIO(body).read1)
                response.getheader.side_effect = lambda key, default=None: {
                    "Content-Type": mime, "Content-Length": size,
                }.get(key, default)
                with patch("cp_sync.images.open_image", return_value=nullcontext(response)):
                    images = StatementImages(1)
                    self.assertIsNone(images.fetch(url))
                    self.assertEqual(images.remaining, 0)

    def test_unlimited_does_not_disable_pacing_or_host_backoff(self):
        url = "https://example.com/image.png"
        other = "https://other.example.com/image.png"
        png = b"\x89PNG\r\n\x1a\n"
        with patch("cp_sync.images.open_image", side_effect=[
            self.image_response("image/png", b"", status=429),
            self.image_response("image/png", png),
            self.image_response("image/png", png),
        ]) as request, patch("cp_sync.images.time.sleep") as sleep:
            images = StatementImages("unlimited")
            self.assertIsNone(images.fetch(url))
            self.assertIsNone(images.fetch(url))
            self.assertEqual(images.fetch(other), ("png", png))
            self.assertEqual(images.fetch(other), ("png", png))
            self.assertIsNone(images.remaining)
            self.assertEqual(request.call_count, 3)
            self.assertEqual(sleep.call_count, 3)

    def test_svg_accepts_fragments_and_embedded_raster_data(self):
        svg = (
            b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            b'<path id="shape" d="M0 0h10v10z"/><use href="#shape"/>'
            b'<image xlink:href="data:image/png;base64,iVBORw0KGgo="/>'
            b'<image href="data:image/gif,GIF89a%01%00%01%00%00%00%00%3b"/></svg>'
        )
        with patch("cp_sync.images.open_image", return_value=self.image_response("image/svg+xml", svg)):
            self.assertEqual(StatementImages(1).fetch("https://example.com/image.svg"), ("svg", svg))

    def test_svg_rejects_invalid_xml_and_unsafe_content(self):
        for svg in (
            b"<svg>",
            b"<html/>",
            b'<svg xmlns="https://example.com/not-svg"/>',
            b'<svg><script>example()</script></svg>',
            b'<svg xmlns:s="http://www.w3.org/2000/svg"><s:script/></svg>',
            b'<svg onLoad="example()"/>',
            b'<svg><foreignObject/></svg>',
            b'<svg><a href="https://example.com/"/></svg>',
            b'<svg><image href="&#x68;ttps://example.com/image.png"/></svg>',
            b'<svg xmlns:x="http://www.w3.org/1999/xlink"><image x:href="//example.com/image.png"/></svg>',
            b'<svg><image href="data:image/svg+xml,%3Csvg%2F%3E"/></svg>',
            b'<svg><image href="data:image/png;base64,PGh0bWw%2B"/></svg>',
            b'<!DOCTYPE svg [<!ENTITY example "example">]><svg>&example;</svg>',
            b'<?xml-stylesheet href="https://example.com/external.css"?><svg/>',
            b'<svg xml:base="https://example.com/"><use href="#example"/></svg>',
            b'<svg><use href="#example"><set attributeName="href" to="https://example.com/"/></use></svg>',
        ):
            with self.subTest(svg=svg), patch(
                "cp_sync.images.open_image", return_value=self.image_response("image/svg+xml", svg),
            ):
                self.assertIsNone(StatementImages(1).fetch("https://example.com/image.svg"))

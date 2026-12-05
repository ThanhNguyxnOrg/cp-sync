import io
import socket
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from cp_sync.images import MAX_IMAGE_BYTES, StatementImages, image_links, open_image


class ImageTests(unittest.TestCase):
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

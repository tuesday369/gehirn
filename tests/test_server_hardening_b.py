# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round B of the server: the framing of a request body.

WHAT: an unreadable Content-Length, one of 5000 digits (over int()'s digit limit) and a chunked body used to be read as an empty body with status
      200. Now the length is checked BEFORE a byte of the body is read: Transfer-Encoding 411 (400 next to a Content-Length: two framings of one
      body), several or unreadable lengths 400, a negative length or one over MAX_BODY 413 (counted in digits first, so no huge int() is built).
WHY SO: a request that cannot be framed is refused, never read as "nothing".
USAGE:  python3 -m unittest tests.test_server_hardening_b -v
PITFALLS: the direct test builds the header object with email.message.Message, the type the stock parser produces.
"""
import unittest
from email.message import Message
from unittest import mock

from gehirn import server
from tests.support_server import Environment, task


def headers(**values):
    m = Message()
    for k, v in values.items():
        m[k.replace("_", "-")] = v
    return m


class TestB4Koerperrahmung(unittest.TestCase):
    def test_b4_koerper_laenge_direkt(self):
        self.assertEqual(server.body_length(headers(Content_Length="65536")), 65536)
        self.assertEqual(server.body_length(headers(), missing=0), 0)
        for h, expected in ((headers(Content_Length="65537"), 413), (headers(Content_Length="-1"), 413), (headers(), 411),
                            (headers(Transfer_Encoding="chunked"), 411), (headers(Transfer_Encoding="chunked", Content_Length="2"), 400),
                            (headers(Content_Length=" 5 x"), 400), (headers(Content_Length="٥"), 400), (headers(Content_Length="9" * 5000), 413),
                            (headers(Content_Length="0" * 4000 + "65537"), 413)):
            with self.subTest(h=list(h.items())[:1]):
                with self.assertRaises(server.Rejection) as caught:
                    server.body_length(h)
                self.assertEqual(caught.exception.status, expected)
        twice = headers(Content_Length="2")
        twice["Content-Length"] = "3"
        with self.assertRaises(server.Rejection) as caught:
            server.body_length(twice)
        self.assertEqual(caught.exception.status, 400)


class TestHeaderBlock(unittest.TestCase):
    """Extra tests (not in the manifest). A header block the parser could not read to its end proves nothing -- the Origin header of a browser may be
    the part that is gone -- so it is refused before the gate. Twins: the same request without the defect is answered."""

    def setUp(self):
        self.env = Environment([task("a-build", "- x", 1, 1)])
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def raw(self, *lines):
        head = "GET /arms HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n" % self.cookie
        return self.env.raw_request((head + "".join(lines) + "\r\n").encode())

    def test_a_bare_cr_in_the_header_block_is_refused(self):
        self.assertTrue(self.raw("X-A: a\r\n").startswith(b"HTTP/1.0 200 "))  # twin: a clean block is answered
        refused = self.raw("X-A: a\rOrigin: http://evil.example\r\n")  # Python 3.11 reads this as TWO clean header lines
        self.assertTrue(refused.startswith(b"HTTP/1.0 400 "), refused[:40])
        self.assertNotIn(b"a-build", refused)

    def test_a_broken_header_line_is_refused(self):
        refused = self.raw("this line has no colon\r\nOrigin: http://evil.example\r\n")
        self.assertTrue(refused.startswith(b"HTTP/1.0 400 "), refused[:40])
        self.assertNotIn(b"a-build", refused)

    def test_the_token_is_compared_in_constant_time(self):
        auth = server.Auth("t" * 24)
        with mock.patch.object(server.hmac, "compare_digest", wraps=server.hmac.compare_digest) as spy:
            self.assertTrue(auth.token_ok("t" * 24))
            self.assertFalse(auth.token_ok("u" * 24))
        self.assertEqual(spy.call_count, 2)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Follow-up tests of the boards: a foreign origin cannot post to the server.

WHAT: the only POST of the server is the login form. A foreign Origin or a cross-site fetch is refused before the token is looked at, and
  before the page builds anything; our own origin, a client without browser headers and the loopback origin work.
WHY SO: a foreign page in the browser must not be able to steer the control room, nor count wrong tokens against the real owner.
USAGE: python3 -m unittest tests.test_boards_followup
PITFALLS: the test starts a real loopback server (tests/support_server.py).
"""
import unittest
from urllib.parse import urlencode


class TestN2Herkunft(unittest.TestCase):
    def setUp(self):
        from tests.support_server import Environment  # the loopback harness of the server tests
        self.env = Environment()
        self.addCleanup(self.env.close)

    def post(self, headers=None, token=None, path="/login", method="POST"):
        return self.env.req(method, path, urlencode({"token": token or self.env.token}), headers=headers)

    def test_n2_fremde_herkunft_wird_abgelehnt(self):
        for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
            self.assertEqual(self.post(h)[0], 403, h)
            self.assertEqual(self.post(h, token="wrong-token-0123456789")[0], 403, h)  # refused BEFORE the token is counted or checked
        self.assertEqual(self.env.fetches, 0)  # the page built nothing for a foreign origin
        # twins: no browser headers (curl), and the own origins all work
        self.assertEqual(self.post()[0], 303)
        self.assertEqual(self.post({"Origin": "http://127.0.0.1:%d" % self.env.port, "Sec-Fetch-Site": "same-origin"})[0], 303)
        self.assertEqual(self.post({"Origin": "http://localhost:%d" % self.env.port})[0], 303)

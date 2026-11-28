# SPDX-License-Identifier: AGPL-3.0-or-later
"""The graph page and its content security policy: one nonce per answer, the looser policy only on that answer.

WHAT: the graph page is the ONE page with JavaScript. Its answer carries `script-src 'nonce-...'` (one fresh nonce per answer, on exactly the two script
      tags); every other answer keeps the strict default (`default-src 'none'`, no script at all). The nonce is checked for its shape before it is
      written into a header and an attribute.
WHY SO: `script-src 'self'` would let any script of a sibling page on the same origin run if one tag landed in this page; SRI pins the two wanted
        tags but does not forbid further ones. A nonce is new with each answer, so a tag the page did not render carries none and is blocked.
USAGE:  python3 -m unittest tests.test_server_core -v
PITFALLS: the graph modules are replaced by stand-ins (support_server.graph_stand_ins); this file tests the server's routing, headers and escaping.
"""
import re
import unittest

from gehirn import server
from tests.support_server import Environment, graph_stand_ins, task

GRAPH = {"stand": "2026-10-03 15:00:00", "tafeln": {"countdown": None}, "countdown_auftraege": []}


class TestA8Csp(unittest.TestCase):
    SCRIPT_TAG = r'<script src="gehirn/([^"]+)" integrity="(sha384-[A-Za-z0-9+/=]+)" nonce="([A-Za-z0-9_-]+)"></script>'

    def setUp(self):
        self.env = Environment([task("a-build", "- x", 1, 1)], graph=GRAPH)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def test_a8_lockere_csp_nur_fuer_die_gehirn_seite(self):
        with graph_stand_ins():
            _s, text, h = self.env.req("GET", "/gehirn", cookie=self.cookie)
            csp = h["content-security-policy"]
            nonce = re.search(r"script-src 'nonce-([A-Za-z0-9_-]+)'", csp).group(1)
            self.assertEqual(csp, server.csp(nonce))
            self.assertIn("connect-src 'self'", csp)
            self.assertIn("default-src 'none'", csp)
            parts = {t.split()[0]: t for t in csp.split("; ")}
            self.assertNotIn("unsafe-inline", parts["script-src"])
            self.assertNotIn("'unsafe-eval'", csp)  # the quoted source; 'wasm-unsafe-eval' is a different, narrower one (tests/test_w3d_csp_wasm.py)
            tags = re.findall(self.SCRIPT_TAG, text)
            self.assertEqual([t[0] for t in tags], list(server.GRAPH_SCRIPTS))  # the library first
            self.assertEqual({t[2] for t in tags}, {nonce})  # the header and both tags carry the same nonce
            nonce2 = re.search(r"script-src 'nonce-([A-Za-z0-9_-]+)'", self.env.req("GET", "/gehirn", cookie=self.cookie)[2]["content-security-policy"]).group(1)
            self.assertNotEqual(nonce, nonce2)  # a new one with each answer
            for path in ("/", "/arms", "/countdown", "/gehirn/data.json", "/gehirn/file/p000000000007", "/gehirn/gehirn.js", "/gehirn/doesnotexist", "/nope"):
                h = self.env.req("GET", path, cookie=self.cookie)[2]
                self.assertEqual(h["content-security-policy"], server.CSP_STANDARD, path)
            self.assertEqual(self.env.req("GET", "/gehirn")[2]["content-security-policy"], server.CSP_STANDARD)  # login page (401)
            # twin: the data and the file routes answer for real, so the strict policy above was not read off an error page
            self.assertEqual(self.env.req("GET", "/gehirn/data.json", cookie=self.cookie)[0], 200)
            self.assertEqual(self.env.req("GET", "/gehirn/file/p000000000007", cookie=self.cookie)[0], 200)
            self.assertEqual(self.env.req("GET", "/gehirn/file/x000000000007", cookie=self.cookie)[0], 404)  # not a point id

    def test_b1_nonce_form_wird_erzwungen(self):
        good = server.new_nonce()
        self.assertRegex(good, r"^[A-Za-z0-9_-]{22}$")
        self.assertIn("script-src 'nonce-%s' 'wasm-unsafe-eval';" % good, server.csp(good))  # twin: a right one goes through
        with graph_stand_ins():
            self.assertEqual(server.graph_page(GRAPH, None, good).count('nonce="%s"' % good), 2)
            for bad in ("", "short", "x" * 15, "x" * 65, "a" * 20 + "'", "a" * 20 + ";", "a" * 20 + " 'unsafe-inline'", "a" * 20 + "\n",
                        "a" * 20 + "\"><script>", "a" * 20 + "*", None, 1234567890123456789012, b"a" * 22):
                with self.assertRaises(ValueError, msg=repr(bad)):
                    server.csp(bad)
                with self.assertRaises(ValueError, msg=repr(bad)):
                    server.graph_page(GRAPH, None, bad)


class TestGraphRoutesOnlyRead(unittest.TestCase):
    """Extra test (not in the manifest): the graph routes have no write path, whatever the method."""

    def test_graph_routes_answer_405_to_everything_but_get(self):
        env = Environment([task("a-build", "- x", 1, 1)], graph=GRAPH)
        self.addCleanup(env.close)
        cookie = env.login()
        with graph_stand_ins():
            for path in ("/gehirn", "/gehirn/data.json", "/gehirn/file/p000000000007", "/gehirn/gehirn.js"):
                self.assertEqual(env.req("GET", path, cookie=cookie)[0], 200, path)  # twin: reading works
                for method in ("POST", "PUT", "DELETE", "PATCH"):
                    status, _t, h = env.req(method, path, "a=1", cookie=cookie)
                    self.assertEqual((status, h.get("allow")), (405, "GET"), (method, path))


if __name__ == "__main__":
    unittest.main()

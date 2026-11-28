# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests of the boards, group F: free text is hidden whole when a table may hold a secret, on every way the graph page shows it.

WHAT: the graph page shows free text (the card, the needs-you list, labels in the data). A table row under a marker line (`Token:` / `| abc value |`)
  is hidden whole; the same row under a harmless line (`Note:`) is shown, so the way itself works. The cell-exact redaction of the wall would
  leave the value in this form.
WHY SO: each negative has a twin in the same test that must show the text.
USAGE: python3 -m unittest tests.test_boards_hardening_f
PITFALLS: the tests start a real loopback server (tests/support_server.py) with a fixed graph snapshot.
"""
import unittest

from tests.test_graph_hardening_b import WERT
from tests.test_graph_truncation import basis_snap


class TestA2Regel2Wege(unittest.TestCase):
    """Free text: a table that may hold a secret is hidden whole -- on the main page (card, needs-you) and in the data of the graph."""

    B4 = "Token:\n| abc %s |" % WERT

    ZWILLING = "Note:\n| abc %s |" % WERT

    def umgebung(self, snap):
        from tests.support_server import Environment  # the loopback harness of the server tests
        env = Environment(graph=snap)
        self.addCleanup(env.close)
        return env, env.login()

    def test_a2_hauptseite_karte_heute(self):
        def html(marke):
            karte = "# Card\n%s\n| What | State |\n|---|---|\n| abc %s | open |\n" % (marke, WERT)
            tafeln = {"karte": {"ziel": "today.md", "datum": "2026-10-22", "mtime": "2026-10-22 09:00", "text": karte, "gekuerzt": False}}
            env, c = self.umgebung(basis_snap(tafeln=tafeln))
            st, text, _h = env.req("GET", "/gehirn", cookie=c)
            self.assertEqual(st, 200)
            return text
        self.assertIn(WERT, html("Note:"))  # twin: without a label the row is on the page (the way works)
        self.assertNotIn(WERT, html("Token:"))  # the row under a marker line is not

    def test_a2_hauptseite_braucht_dich(self):
        """An item is ONE line, so the B4 form (marker line, then the row) cannot occur; the single line `Token: | abc WERT |` is hidden by the
        cell-exact redaction too. This test pins that the item is hidden and the list stays."""
        def html(marke):
            tafeln = {"braucht": {"mtime": "2026-10-22 09:00", "text": "1. %s | abc %s |\n2. two\n" % (marke, WERT)}}
            env, c = self.umgebung(basis_snap(tafeln=tafeln))
            st, text, _h = env.req("GET", "/gehirn", cookie=c)
            self.assertEqual(st, 200)
            self.assertIn("two", text)
            return text
        self.assertIn(WERT, html("Note:"))  # twin
        self.assertNotIn(WERT, html("Token:"))

    def test_a2_daten_json(self):
        def text(info):
            snap = basis_snap()
            snap["punkte"] = {"g000000000001": {"id": "g000000000001", "sorte": "g", "name": "alder", "bereich": "", "ring": 2, "x": 1.0, "y": 2.0, "grad": 0,
                                                 "info": info, "kurz": [], "commit": None, "worktrees": None}}
            env, c = self.umgebung(snap)
            st, t, _h = env.req("GET", "/gehirn/data.json", cookie=c)
            self.assertEqual(st, 200)
            return t
        self.assertIn(WERT, text(self.ZWILLING))  # twin: the field is in the answer
        rot = text(self.B4)
        self.assertNotIn(WERT, rot)
        self.assertIn("hidden]", rot)  # not just missing: replaced (the placeholder itself is run through the marker rule once: `[table` follows `Token:`)

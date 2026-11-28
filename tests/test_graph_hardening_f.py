# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests, group F: keys with table syntax in a JSON tree, and a marker followed by a long run of colons.

WHAT: `is_label` puts a key into a probe row `| <key> | x |`; a key with `|` made that row three cells and the probe answered for another
  structure. Now a key with table or line syntax is a label (its value hidden) and is hidden itself. `Token:` followed by n colons took
  quadratic time in the redaction; the file view of a 64 KiB text must stay fast.
WHY SO: a probe that asks about another structure than the key hides nothing.
USAGE: python3 -m unittest tests.test_graph_hardening_f
PITFALLS: none known.
"""
import json
import time
import unittest

from gehirn import boards, graph
from gehirn import redact as rd
from tests.test_graph_hardening_b import WERT


class TestB5JsonSchluessel(unittest.TestCase):
    """B5: a key with `|` made the probe row three cells and the probe answered for another structure."""

    def baum(self, d):
        return json.dumps(graph.redact_tree(d, rd.redact), ensure_ascii=False)

    def test_b5_schluessel_mit_strich_oder_umbruch(self):
        for schluessel in ("token | x", "x | token", "x\ntoken", "token\nx", "x\r\ntoken", "x token", "token \\| x", "a\tb | c"):
            aus = self.baum({schluessel: WERT})
            self.assertNotIn(WERT, aus, repr(schluessel))
            self.assertTrue(graph.is_label(schluessel, rd.redact), repr(schluessel))
        self.assertNotIn(WERT, self.baum({"Token\n" + WERT: 1}))  # the key itself: `Token` / value over a line break, no `:` the marker rule sees
        self.assertNotIn(WERT, self.baum({"outer": {"inner | token": [WERT]}}))  # at any depth
        # twins in the same test: a harmless key keeps key and value, a plain label still hides only the value
        self.assertEqual(graph.redact_tree({"title": "free", "Token-Budget": "free"}, rd.redact), {"title": "free", "Token-Budget": "free"})
        self.assertEqual(graph.redact_tree({"token": WERT}, rd.redact), {"token": graph.REDACTED})
        self.assertFalse(graph.is_label("title", rd.redact))
        self.assertFalse(graph.key_has_structure("Token-Budget"))


class TestA3MarkerLinear(unittest.TestCase):
    """A3: `Token:` followed by n colons took quadratic time (8/16/32/64 Ki: 0.1/0.4/1.6/6.3 s) -- the separator gave back one character at a time
    and each step scanned the rest. The separator is possessive now. The page stands still meanwhile."""

    def test_a3_datei_ansicht_64_ki_und_zwilling(self):
        punkt = {"id": "p000000000008", "sorte": "p", "name": "PLAN-test.md", "bereich": "", "ring": 1, "x": 0.0, "y": 0.0, "grad": 0,
                 "info": "Plan", "kurz": [], "commit": "", "mtime": "", "status": ""}
        snap = {"stand": "2026-10-22 10:00:00", "punkte": {punkt["id"]: punkt},
                "texte": {punkt["id"]: [("PLAN-test.md", "Token:" + ":" * (graph.FILE_MAX - 6), False)]}}
        t = time.perf_counter()
        html_ = boards.file_html(snap, punkt["id"], rd.display_text_free)
        self.assertLess(time.perf_counter() - t, 1.0)
        self.assertIn("Token:", html_)
        snap["texte"][punkt["id"]] = [("PLAN-test.md", "Token: %s\n" % WERT, False)]  # twin: the redaction still works on a normal line
        rot = boards.file_html(snap, punkt["id"], rd.display_text_free)
        self.assertNotIn(WERT, rot)
        self.assertIn("[redacted]", rot)

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests of the wall collector, group C: zero-width characters and the copies of their character class.

WHAT: the collector's `context_piece` and its twin in graph.py count invisible-only lines as no context; all copies of the character class
  (collector, graph, redaction) remove exactly the same code points.
WHY SO: see tests/test_graph_hardening_c.py.
USAGE: python3 -m unittest tests.test_collect_wall_hardening_c
PITFALLS: none known.
"""
import random

from gehirn import collect_wall, graph
from gehirn import redact as rd
from tests.test_graph_hardening_c import UNSICHTBAR, WERT, Ansichten


class TestA1Nullbreit(Ansichten):
    def test_a1_kontext_zaehlt_unsichtbare_zeilen_nicht(self):
        """The collector's `context_piece` and its graph twin, directly: the window reaches over the invisible-only lines to two real lines."""
        for zw in UNSICHTBAR:
            zeilen = ["a", "Token:", zw, zw, WERT]
            for f in (collect_wall.context_piece, graph.context_piece):
                stueck, start = f(zeilen, [4], False, False)
                self.assertEqual((start, stueck["anfang_fehlt"]), (0, False), (f.__module__, zw))

    def test_a1_drei_kopien_der_zeichenklasse_gleich(self):
        """The collector keeps its own copy of the class; all three copies remove exactly the same characters (every code point)."""
        kopien = {"collector": collect_wall._ZERO_WIDTH, "graph": graph._ZERO_WIDTH, "redact": rd._ZERO_WIDTH}
        abweichend = [hex(c) for c in range(0x110000)
                      if len({bool(rx.fullmatch(chr(c))) for rx in kopien.values()}) != 1]
        self.assertEqual(abweichend, [])
        self.assertTrue(all(rx.fullmatch(zw) for rx in kopien.values() for zw in UNSICHTBAR))  # twin: the class is not empty

    def test_a1_kontext_zwillinge_mit_unsichtbaren_zeilen(self):
        zufall = random.Random(22102026 + 4)
        for _ in range(600):
            zeilen = [zufall.choice(["", " ", "a", "# k", "Token:", "\u200b", "\ufeff \u200e", "x" * 4001]) for _ in range(zufall.randint(1, 12))]
            noetig = sorted(zufall.sample(range(len(zeilen)), zufall.randint(1, len(zeilen))))
            for af, ef in ((False, False), (True, False), (False, True)):
                self.assertEqual(collect_wall.context_piece(zeilen, noetig, af, ef), graph.context_piece(zeilen, noetig, af, ef), (zeilen, noetig))

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests of the wall collector, group D: every line the page shows from a piece is the line of the redacted WHOLE text.

WHAT: a property test over random lines (markers, separators, coordinates, prose), and the cap: collector and graph hand over the whole capped
  piece, with an overlong line as None.
WHY SO: see tests/test_graph_hardening_d.py.
USAGE: python3 -m unittest tests.test_collect_wall_hardening_d
PITFALLS: the helpers come from tests/test_graph_hardening_d.py.
"""
import random
import unittest

from gehirn import collect_wall, graph
from gehirn import redact as rd
from tests.test_graph_hardening_d import WERT, ganz_zeilen


class TestR1Pfade(unittest.TestCase):
    def test_r1_zufall_jede_zeile_wie_ganzer_text(self):
        """Property: every line the page shows from a piece of the collector or of the graph is the line of the redacted WHOLE text (or None)."""
        zufall = random.Random(22102026 + 5)
        gezeigt = 0
        for _ in range(400):
            zeilen = [zufall.choice(["", "Token:", "Token", ":", "token =", "Password:", WERT, "free", "- prose", "52.520008,", "13.404954"])
                      for _ in range(zufall.randint(1, 30))]
            text = "\n".join(zeilen)
            ganz = ganz_zeilen(text)
            for i in range(len(zeilen)):
                for st, start in (collect_wall.context_piece(zeilen, [i], False, False), graph.context_piece(zeilen, [i], False, False)):
                    z = rd.context_line(st, i - start)
                    if z is not None:
                        gezeigt += 1
                        self.assertIsNotNone(ganz, zeilen)
                        self.assertEqual(z, ganz[i].strip(), (zeilen, i))
        self.assertGreater(gezeigt, 1000)


class TestR1Deckel(unittest.TestCase):
    def test_r1_sammler_und_gehirn_geben_das_ganze_gedeckelte_stueck(self):
        zeilen = ["- line %d" % i for i in range(40)] + ["x" * 4001]
        for f in (collect_wall.context_piece, graph.context_piece):
            st, start = f(zeilen, [20], True, False)
            self.assertEqual((start, len(st["zeilen"]), st["zeilen"][-1], st["anfang_fehlt"], st["ende_fehlt"]), (0, 41, None, True, False), f.__module__)

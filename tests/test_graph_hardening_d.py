# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests, group D: a chain of marker lines, and a redaction that depends on a line far away.

WHAT: n `Token:` markers in a row, then a value: the window of a shown status line redacted differently from the whole text. Now the page
  redacts the WHOLE piece (the whole capped text the collector read) and only then takes lines out of it. The tests check four views, the three
  paths a piece can take, and a stand-in redaction whose result for a line depends on a line far above it (only "redact whole, then cut" passes).
WHY SO: no window of fixed size can know what a far marker does to the lines below it.
USAGE: python3 -m unittest tests.test_graph_hardening_d
PITFALLS: the helpers come from tests/test_graph_hardening_c.py.
"""
import unittest
from unittest import mock

from gehirn import graph, collect_wall
from gehirn import redact as rd
from tests.test_graph_hardening_c import Ansichten

WERT = "wertnurkleinbuchstaben"  # synthetic value, no real data

NS = range(1, 9)

FORMEN = {
    "zeilen": lambda n: "Token:\n" * n + WERT,
    "eine-zeile": lambda n: "Token: " * n + WERT,
    "gemischt": lambda n: "".join(("Password:\n", "token = ", "API key:\n", "Bearer=\n")[i % 4] for i in range(n)) + WERT,
    "trenner-zeile": lambda n: "Token\n:\n" * n + WERT,
}


def ganz_zeilen(text):
    """The lines of the WHOLE text as the redaction gives them (None if a match ate a line break)."""
    rot = rd.redact(text).split("\n")
    return rot if len(rot) == len(text.split("\n")) else None


def fern(text):
    """A stand-in redaction whose result for a line depends on a line FAR before it: every non-blank line after a line `FROM HERE SECRET` is
    redacted. No window of fixed size can know it -- only "redact the whole text, then cut" passes (the structure, not one rule)."""
    out, an = [], False
    for z in text.split("\n"):
        out.append("[redacted]" if an and z.strip() else z)
        an = an or z.strip() == "FROM HERE SECRET"
    return "\n".join(out)


class TestR1Ansichten(Ansichten):
    def test_r1_status_in_allen_ansichten(self):
        """A chain of markers in all forms: wall tile, file view, countdown over the wall collector, countdown over the graph -- n = 1..8."""
        nr = 0
        for form, f in FORMEN.items():
            for n in NS:
                nr += 1
                status = "- ALIVE 2026-10-22 10:00\n- first line\n" + f(n) + "\n"
                leck = sorted(v for v, t in self.sichten(auftrag="# Title\n", status=status, name="r%d" % nr).items() if WERT in t)
                self.assertEqual(leck, [], (form, n))

    def test_r1_titel(self):
        for n in NS:
            leck = sorted(v for v, t in self.sichten(auftrag="Token:\n" * n + "#" + WERT + "\n\nText\n", name="t%d" % n).items() if WERT in t)
            self.assertEqual(leck, [], n)

    def test_r1_zwilling_harmlose_kette_kommt_ganz(self):
        status = "- first line\n" + "Note:\n" * 5 + "- harmless at the end\n"
        a = self.eintrag(status=status)
        self.assertEqual(self.kachel(a)["line"], "- harmless at the end")
        self.assertIn("Note:", self.detail(a))
        self.assertEqual(self.countdown(a)["line"], "- harmless at the end")
        self.assertEqual(self.countdown_gehirn(status)["line"], "- harmless at the end")


class TestR1Pfade(unittest.TestCase):
    """The three paths a piece can take, each line against the line of the WHOLE text."""

    def pfade(self, text):
        zeilen = text.split("\n")
        lk = graph.last_context(text, False)
        out = {"graph-last_context": (rd.context_lines(lk["status_kontext"], [lk["letzte_i"]])[0], lk["status_kontext"], lk["letzte_i"])}
        st, start = collect_wall.context_piece(zeilen, [len(zeilen) - 1], False, False)
        i = len(zeilen) - 1 - start
        out["collector-lines"] = (rd.context_lines(st, [i])[0], st, i)
        out["collector-line"] = (rd.context_line(st, i), st, i)
        return out

    def test_r1_pfade_wie_ganzer_text(self):
        for form, f in FORMEN.items():
            for n in NS:
                for vorn in ("", "- prose before\n" * 6):
                    text = vorn + f(n)
                    ganz = ganz_zeilen(text)
                    for name, (z, _st, _i) in self.pfade(text).items():
                        self.assertIsNotNone(z, (form, n, name))  # twin: the line IS shown (a None everywhere would also be "tight")
                        self.assertNotIn(WERT, z, (form, n, name, bool(vorn)))
                        self.assertEqual(z, ganz[-1].strip(), (form, n, name))


class TestR1Bauform(Ansichten):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(rd, "redact", fern)
        p.start()
        self.addCleanup(p.stop)

    def test_r1_ferne_regel_in_allen_ansichten(self):
        status = "FROM HERE SECRET\n" + "".join("- line %d\n" % i for i in range(12)) + WERT + "\n"
        leck = sorted(v for v, t in self.sichten(auftrag="FROM HERE SECRET\n\n" + "text\n" * 9 + "#" + WERT + "\n", status=status).items()
                      if WERT in t)
        self.assertEqual(leck, [])

    def test_r1_ferne_regel_pfade(self):
        text = "FROM HERE SECRET\n" + "- line\n" * 12 + WERT
        for name, (z, _st, _i) in TestR1Pfade.pfade(self, text).items():
            self.assertEqual(z, "[redacted]", name)

    def test_r1_zwilling_ohne_regelzeile(self):
        status = "- line\n" * 12 + WERT + "\n"
        a = self.eintrag(status=status)
        self.assertEqual(self.kachel(a)["line"], WERT)
        self.assertEqual(self.countdown_gehirn(status)["line"], WERT)

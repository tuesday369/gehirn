# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests, group C: a line made only of zero-width or bidi characters is EMPTY to the redaction, so it is not a context line.

WHAT: the redaction removes zero-width characters before its patterns run, but `str.strip()` keeps them. With k such lines between `52.520008,`
  and `13.404954` (or between `Token:` and its value) the window ended before the first half and the second half was shown alone. Every
  "is this line blank?" before the redaction must look at the line as the redaction sees it: the collector, the graph twin and the page.
WHY SO: location data and secrets must not appear half-hidden on a page that guests see.
USAGE: python3 -m unittest tests.test_graph_hardening_c
PITFALLS: `Ansichten` (the four views) is imported by the other hardening test files.
"""
from gehirn import graph
from gehirn import redact as rd
from tests import test_graph_hardening_b as r3
from tests import test_graph_truncation as tk

WERT = r3.WERT

# Characters the redaction REMOVES (they are in _ZERO_WIDTH) and str.strip() keeps: zero-width space, BOM, left-to-right mark, soft hyphen, word joiner.
UNSICHTBAR = ("\u200b", "\ufeff", "\u200e", "\u00ad", "\u2060")
KS = range(2, 7)  # k = 2..6 invisible-only lines


class Ansichten(r3.Heim):
    """The four views of the review: wall tile, file view, countdown over the wall collector, countdown over the graph (STATUS only)."""

    def countdown_gehirn(self, status):
        auftrag = {"zustand": "running", "name": "one-task", "auftrag": None, "status": status,
                   "status_mtime": "2026-10-22 10:00", "pause": False, "unlesbar": False}
        snap = tk.build_small(tk.raw_small(auftraege={"liste": [auftrag]}))
        return self.countdown(snap["countdown_auftraege"][0])

    def sichten(self, auftrag=None, status=None, name="one-task"):
        a = self.eintrag(auftrag=auftrag, status=status, name=name)
        out = {"wall": str(self.kachel(a)), "detail": self.detail(a), "countdown": str(self.countdown(a))}
        if status is not None:
            out["countdown_graph"] = str(self.countdown_gehirn(status))
        return out

    def kein_leck(self, geheim, auftrag=None, status=None):
        """No view shows any of `geheim` (a text or a tuple of texts) for k = 2..6 lines of each invisible character at the place <ZW>."""
        geheim = (geheim,) if isinstance(geheim, str) else geheim
        n = 0
        for zw in UNSICHTBAR:
            for k in KS:
                n += 1
                a = None if auftrag is None else auftrag.replace("<ZW>", (zw + "\n") * k)
                s = None if status is None else status.replace("<ZW>", (zw + "\n") * k)
                for g in geheim:
                    self.assertNotIn(g, rd.redact(a if a is not None else s), "premise U+%04X k=%d" % (ord(zw), k))  # the whole text hides it
                leck = sorted(v for v, t in self.sichten(auftrag=a or "# Title\n", status=s, name="a%d" % n).items() if any(g in t for g in geheim))
                self.assertEqual(leck, [], "U+%04X k=%d" % (ord(zw), k))


class TestA1Nullbreit(Ansichten):
    def test_a1_koordinaten_ueber_unsichtbare_zeilen(self):
        """`52.520008,` / k invisible-only lines / `13.404954` in STATUS.md -- the second half was shown in all four views from k = 2."""
        self.kein_leck(("52.520008", "13.404954"), status="- ALIVE 2026-10-22 10:00\n52.520008,\n<ZW>13.404954\n")

    def test_a1_token_im_titel(self):
        """`Token:` / k invisible-only lines / `#value` in TASK.md -- the value was the tile title from k = 2."""
        self.kein_leck(WERT, auftrag="Token:\n<ZW>#" + WERT + "\n\nText\n")

    def test_a1_token_im_countdown_ueber_gehirn(self):
        """`Token:` / k invisible-only lines / value in STATUS.md -- shown by the countdown over the graph from k = 2."""
        self.kein_leck(WERT, status="- ALIVE 2026-10-22 10:00\nToken:\n<ZW>" + WERT + "\n")

    def test_a1_zwilling_harmlose_zeilen_kommen_ganz(self):
        status = "- first line\n" + "\u200b\n\ufeff\n\u200e\n" + "- last real line\n"
        a = self.eintrag(status=status)
        self.assertEqual(self.kachel(a)["line"], "- last real line")
        self.assertIn("- first line", self.detail(a))
        self.assertEqual(self.countdown(a)["line"], "- last real line")
        self.assertEqual(self.countdown_gehirn(status)["line"], "- last real line")
        a = self.eintrag(auftrag="# Title\n\u200b\n\u200b\nText\n", name="two")
        self.assertEqual(self.kachel(a)["title"], "Title")

    def test_a1_unsichtbare_letzte_zeile_ist_nicht_die_letzte_zeile(self):
        """Same class at the two places that PICK the shown lines (collector `shown`, graph `last_context`): an invisible-only line is empty to
        the reader, so it is not "the last line" (it was, and the tile and the countdown showed an empty line instead of the real one)."""
        status = "- real line\n\u200b\n\ufeff\n"
        a = self.eintrag(status=status)
        self.assertEqual(self.kachel(a)["line"], "- real line")
        self.assertEqual(self.countdown(a)["line"], "- real line")
        self.assertEqual(self.countdown_gehirn(status)["line"], "- real line")
        self.assertEqual(graph.last_line(status), "- real line")  # the graph's own picker answers alike

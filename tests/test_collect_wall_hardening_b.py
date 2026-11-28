# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests of the wall collector, group B: the byte limit of the reads.

WHAT: `read_head` reports a cut and drops the half line; a heading whose context after it was cut away is not shown; a value behind the cut of the
  read limit is not shown, because its marker line is the fragment the cut dropped.
WHY SO: "sk-" + 40 letters cut after 12 bytes is a stump no rule recognises, and it was shown as the title.
USAGE: python3 -m unittest tests.test_collect_wall_hardening_b
PITFALLS: the helper `Heim` comes from tests/test_graph_hardening_b.py.
"""
from gehirn import collect_wall
from tests.test_graph_hardening_b import WERT, Heim


class TestB1Bytegrenze(Heim):
    def test_b1_lies_meldet_den_schnitt_und_wirft_die_halbe_zeile_weg(self):
        p = self.home / "f.txt"
        p.write_bytes(b"one\ntwo\n" + b"x" * 20)
        self.assertEqual(collect_wall.read_head(str(p), 13), ("one\ntwo\n", False))  # the cut line "xxxxx" is gone, the text is marked as not whole
        p.write_bytes(b"one\ntwo\n")
        self.assertEqual(collect_wall.read_head(str(p), 8), ("one\ntwo\n", True))  # exactly at the limit: whole (twin)
        self.assertEqual(collect_wall.read_head(str(p), 7), ("one\n", False))

    def test_b1_ueberschrift_kurz_vor_dem_schnitt_ohne_nachkontext_wird_nicht_gezeigt(self):
        """A heading that IS read whole but whose next lines were cut away: its context after is missing, so it is not shown (never a guess)."""
        a = self.eintrag(auftrag="\n" * 8100 + "# Title 52.520008,\n" + "13.404954 " + "x" * 200 + "\n")
        titel = self.kachel(a)["title"]
        self.assertNotIn("52.520008", titel)
        self.assertEqual(titel, collect_wall.TOO_LONG)


class TestB3Kontext(Heim):
    def test_b3_wert_hinter_dem_schnitt_der_lesegrenze(self):
        """STATUS longer than the 64 KiB read: the marker line is the fragment the cut drops, its value the first line kept -- no context, not shown."""
        rest = "".join("ALIVE 2026-10-22 10:%02d\n" % (i % 60) for i in range(2800))
        kopf = "x" * 70000 + " Token:\n" + WERT + "\n"
        a = self.eintrag(status=kopf + rest)
        self.assertGreater(len(rest.encode()) + len(WERT) + 1, 60000)
        self.assertLess(len(rest.encode()) + len(WERT) + 1, 65536)  # premise: the cut falls into the marker line
        k = self.kachel(a)
        self.assertNotIn(WERT, k["line"])
        self.assertEqual(k["line"], collect_wall.TOO_LONG)

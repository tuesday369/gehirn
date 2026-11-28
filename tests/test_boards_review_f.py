# SPDX-License-Identifier: AGPL-3.0-or-later
"""Review tests, group F, of the boards: the stand line of the log and the card are redacted whole, before they are cut or split.

WHAT: the collector used to PICK the last stand line and the page redacted that line alone, so the table header above it (`Note | Token`) was
  gone. Now the window travels with the line. A window cut at its START (a table whose header is cut off) fails closed. A card cut at its end
  shows nothing of its content, and says why.
WHY SO: the stump of a key at a cut is shorter than any rule needs, and a header that is gone cannot hide its column.
USAGE: python3 -m unittest tests.test_boards_review_f
PITFALLS: none known.
"""
import unittest

from gehirn import boards, wall
from gehirn import redact as rd
from tests import test_graph_truncation as tk

WERT = "wertnurkleinbuchstaben"  # no rule recognises it by itself: only a marker makes it secret


class TestA2StandZeileVorSchwaerzung(unittest.TestCase):
    def html(self, ls):
        snap = tk.basis_snap(tafeln={"log": ls})
        return boards.today_board_html(snap, rd.display_text, wall.duration, wall.wall_row, 0, rd.redact)

    def test_a2_gekuerztes_fenster_tabellenkopf_abgeschnitten(self):
        """The window of the log is cut at its START (the file is a long log). A table whose header is cut off reaches the first line of the
        window; its data row was shown unredacted. Fail closed when a `|` block runs from the window start to the stand line."""
        text = "|---|---|\n- 2026-10-23 12:00 | " + WERT + "\n"
        for gekuerzt in (True, False):
            ls = {"pfad": "x", "mtime": "2026-10-23 12:00", "zeile": "- 2026-10-23 12:00 | " + WERT, "text": text, "stand_i": 1, "gekuerzt": gekuerzt}
            self.assertNotIn(WERT, self.html(ls), "gekuerzt=%s" % gekuerzt)
        # a header that is cut, a block that does not reach the start of the window: the line is shown (twin)
        ls = {"pfad": "x", "mtime": "2026-10-23 12:00", "zeile": "- 2026-10-23 12:00 No.2: all good", "gekuerzt": True,
              "text": "- 2026-10-22 09:00 No.1: calm\n- 2026-10-23 12:00 No.2: all good\n", "stand_i": 1}
        self.assertIn("all good", self.html(ls))
        ls["text"] = "| a | b |\n\n- 2026-10-23 12:00 No.2: all good\n"
        ls["stand_i"] = 2
        ls["gekuerzt"] = False
        self.assertIn("all good", self.html(ls))  # whole file: the block ends at a blank line before the stand line


class TestN1KarteGekuerzt(unittest.TestCase):
    SK_STUMPF = "sk-aaaaaaa"  # 3 + 7 characters: below every recognition length

    VOLL = "sk-" + "a" * 40

    def html(self, text, gekuerzt):
        snap = tk.basis_snap(tafeln={"karte": {"ziel": "today.md", "datum": "2026-10-23", "mtime": "2026-10-23 09:00", "text": text, "gekuerzt": gekuerzt}})
        return boards.today_board_html(snap, rd.display_text, wall.duration, wall.wall_row, 0, rd.redact)

    def test_n1_abgeschnittene_karte_zeigt_keinen_schluesselanfang(self):
        text = "x\n\n\n\n# " + self.SK_STUMPF
        html = self.html(text, True)
        self.assertNotIn(self.SK_STUMPF, html)
        self.assertNotIn("sk-aaa", html)
        # and the premise: the same text is shown when the card is whole (nothing hides the title by itself) -- twin
        self.assertIn("sk-aaaaaaa", self.html(text, False))

    def test_n1_zwilling_vollstaendige_karte_bleibt(self):
        text = "# Day card\n| What | Who |\n|---|---|\n| Build | Arm |\n"
        html = self.html(text, False)
        self.assertIn("Day card", html)
        self.assertIn("Build", html)
        html2 = self.html(text, True)  # cut: nothing of the content, but the page does not break and says why
        self.assertNotIn("Day card", html2)
        self.assertIn("file cut", html2)

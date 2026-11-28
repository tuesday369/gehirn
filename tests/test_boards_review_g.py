# SPDX-License-Identifier: AGPL-3.0-or-later
"""Review tests, group G, of the boards: the stand line behind blank lines, and a needs-you list that was cut at its end.

WHAT: when the 32 KiB cut of the log falls on a blank line, the label above (`| Token |`) is gone while the page's table parser would keep it
  open over the blank line: the stand line must not be shown. A needs-you list cut at its end shows nothing of its content.
WHY SO: fail closed where the header that names the secret column may be missing; the twins show that whole files and real text above stay visible.
USAGE: python3 -m unittest tests.test_boards_review_g
PITFALLS: none known.
"""
import unittest

from gehirn import boards, wall
from gehirn import redact as rd
from tests import test_graph_truncation as tk

WERT = "wertnurkleinbuchstaben"  # no rule recognises it by itself: only a marker makes it secret


class TestG2B1StandZeileHinterLeerzeilen(unittest.TestCase):
    def html(self, text, stand_i, gekuerzt):
        ls = {"pfad": "x", "mtime": "2026-10-23 12:00", "zeile": "- 2026-10-23 12:00 | " + WERT, "text": text, "stand_i": stand_i, "gekuerzt": gekuerzt}
        snap = tk.basis_snap(tafeln={"log": ls})
        return boards.today_board_html(snap, rd.display_text, wall.duration, wall.wall_row, 0, rd.redact)

    def test_schnitt_faellt_auf_leerzeile_stand_zeile_ist_erste_textzeile(self):
        """The 32-KiB cut leaves line 0 blank; the label `| Token |` above is gone; the page's table parser would keep it open over the blank line."""
        self.assertNotIn(WERT, self.html("\n\n- 2026-10-23 12:00 | " + WERT + "\n", 2, True))
        self.assertNotIn(WERT, self.html("| a | b |\n\n- 2026-10-23 12:00 | " + WERT + "\n", 2, True))

    def test_stand_zeile_ist_zeile_0_ohne_pipe_im_gekuerzten_fenster(self):
        """Line 0 without `|` directly under a label that was cut off stays open (the next line is hidden)."""
        self.assertNotIn(WERT, self.html("- 2026-10-23 12:00 " + WERT + "\n", 0, True))
        self.assertIn(WERT, self.html("- 2026-10-23 12:00 " + WERT + "\n", 0, False))  # whole file: nothing above

    def test_zwillinge_ungekuerzt_oder_text_davor_bleibt_sichtbar(self):
        self.assertIn(WERT, self.html("\n\n- 2026-10-23 12:00 | " + WERT + "\n", 2, False))  # whole file: nothing was cut off
        self.assertIn(WERT, self.html("- 2026-10-22 09:00 No.1: calm\n\n- 2026-10-23 12:00 | " + WERT + "\n", 2, True))  # real text above: no open label


class TestG2B2AbgeschnittenBrauchtCountdown(unittest.TestCase):
    STUMPF = "1. Decision open: sk-abcdefg"  # a key cut below every recognition length

    def test_braucht_gekuerzt_zeigt_nichts(self):
        for gek, soll in ((True, False), (False, True)):
            b = {"text": self.STUMPF + "\n", "mtime": "2026-10-23 12:00", "gekuerzt": gek}
            snap = tk.basis_snap(tafeln={"braucht": b})
            html = boards.needs_board_html(snap, rd.display_text, wall.duration, 0, rd.redact)
            self.assertEqual("Decision open" in html, soll, "gekuerzt=%s" % gek)

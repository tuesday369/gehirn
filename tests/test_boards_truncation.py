# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the order "redact first, then cut" on the boards: a point of the needs-you list and the list of failed parts.

WHAT: a made-up key is planted so that a cut at the board's limit would leave a stump of it; the board must show the key redacted, whole.
WHY SO: see tests/test_graph_truncation.py (the helpers come from there).
USAGE: python3 -m unittest tests.test_boards_truncation
PITFALLS: none known.
"""
from gehirn import boards, wall
from gehirn import redact as rd
from tests.test_graph_truncation import COLLECTOR_NOW, Tmp, basis_snap, fragmente, plant


class TestS(Tmp):
    def test_s7_braucht_punkt(self):
        snap = basis_snap(tafeln={"braucht": {"mtime": "2026-10-22 09:00", "text": "1. %s\n2. two\n" % plant(149)}})
        html = boards.needs_board_html(snap, rd.display_text, wall.duration, 0, rd.redact)
        self.assertEqual(fragmente(html), [], html)
        self.assertIn("[key]", html)
        self.assertIn("two", html)

    def test_s9_teilfehler(self):
        snap = basis_snap(teilfehler=["collector: " + plant(300 - len("collector: "))])
        html = boards.page_html(snap, rd.display_text, wall.duration, wall.wall_row, {}, 0, COLLECTOR_NOW, True, rd.redact)
        self.assertEqual(fragmente(html), [], html)
        self.assertIn("Part failed: collector:", html)
        self.assertIn("[key]", html)

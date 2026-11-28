# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round E of the wall: the countdown list is redacted as a whole before it is split into cells.

WHAT: a label cell or a labelled header hides the neighbouring value, in every consumer that splits a table row into cells. The cells a row SHOWS
      come from the WHOLE list redacted first; the raw cells only find the task folder. When the redaction changes the number of cells of a row
      (a rule ate a `|`), every non-empty cell of that row is hidden -- never shifted under another header.
WHY SO: a shifted row would show redacted cells under the wrong header: no leak, but a guess. Hiding is the only honest answer.
USAGE:  python3 -m unittest tests.test_wall_hardening_e -v
PITFALLS: values are invented.
"""
import unittest
from unittest import mock

from gehirn import redact, wall
from tests.support_server import countdown_part

VALUE = "valueonlylowercase"
VALUE2 = "secondvaluesmall"

LIST = ("Target: 2026-10-25 12:00\n\n| Item | Token | Next step |\n|---|---|---|\n| alpha-item | %s | build on |\n"
        "| Token: | %s | also build on |\n| family-plan | x | Password: %s |\n" % (VALUE, VALUE2, VALUE))


class TestH1Pfade(unittest.TestCase):
    def test_h1_parse_quelle(self):
        cd = wall.parse_countdown(LIST)
        self.assertEqual(len(cd["items"]), 3)
        for p in cd["items"]:
            for w in (VALUE, VALUE2):
                self.assertNotIn(w, str(p), p["label"])

    def test_h1_zellzahl_geaendert_alles_verdeckt(self):
        """A rule may eat a `|`: the redacted row then has other cells than the raw one -- every cell is hidden, never shifted."""
        def eat_pipe(text):
            return text.replace("k-|", "k-")

        lines = ["| Item | A | Token |", "|---|---|---|", "| t | k-| %s |" % VALUE]
        with mock.patch.object(wall, "redact", eat_pipe):
            red = wall.rows_redacted(lines)
            raw_cells, red_cells = wall.cells_raw_and_red(lines[2], red[2])
        self.assertNotIn(VALUE, str(red_cells))
        self.assertEqual(red_cells, [redact.REDACTED] * len(raw_cells))
        self.assertEqual(raw_cells[0], "t")  # the row is still there
        _raw, same = wall.cells_raw_and_red("| a | b |", "| a | b |")  # twin: the same number of cells passes through
        self.assertEqual(same, ["a", "b"])

    def test_h1_countdown(self):
        for row in ("| Token: | %s |" % VALUE, "| P | Token: | %s |" % VALUE, "| Token | %s |" % VALUE):
            text = "Target: 2026-10-25 12:00\n| Item | Task |\n|---|---|\n%s\n" % row
            cd = wall.parse_countdown(text)
            self.assertNotIn(VALUE, str(cd), row)
            html = wall.countdown_page({"stand": "2026-10-22 10:00:00", "countdown": wall.build_countdown({"countdown": countdown_part(text), "auftraege": []})}, None)
            self.assertNotIn(VALUE, html, row)
        cd = wall.parse_countdown("Target: 2026-10-25 12:00\n| Item | Token |\n|---|---|\n| P | %s |\n" % VALUE)
        self.assertNotIn(VALUE, str(cd))
        cd = wall.parse_countdown("Target: 2026-10-25 12:00\nDuration: Token:\n| Item | Task |\n|---|---|\n| P | x-build |\n")
        self.assertEqual(cd["items"][0]["task"], "x-build")  # twin


if __name__ == "__main__":
    unittest.main()

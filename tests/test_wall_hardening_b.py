# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round B of the wall: a coordinate pair over two lines.

WHAT: STATUS lines used to be split and picked BEFORE the redaction ("Token:" and its value on the next line were two harmless texts). Now the
      collector hands the lines over WITH context and the wall redacts the whole piece first. A match across a line break (the redaction eats the
      break) means the line cannot be found again in the redacted piece -- it is not shown, never shown raw.
WHY SO: the twin proves the rule itself still works on one line, so the absence of the value is not an effect of an empty page.
USAGE:  python3 -m unittest tests.test_wall_hardening_b -v
PITFALLS: the coordinates are invented.
"""
import unittest

from gehirn import redact, wall
from tests.support_server import piece


def tile_of(lines, last):
    entry = {"name": "a-task", "zustand": "running", "status_kontext": piece(lines), "status_i": [], "letzte_i": last, "status_alter_min": 1}
    return wall.build_arms({"auftraege": [entry]}, [])[0]


class TestB3Kontext(unittest.TestCase):
    def test_b3_koordinaten_ueber_zwei_zeilen(self):
        """A match across a line break: the line cannot be found again in the redacted piece -- not shown, never raw."""
        tile = tile_of(["- 52.520008,", "13.404954"], 1)
        self.assertNotIn("13.404954", tile["line"])
        self.assertEqual(tile["line"], redact.TOO_LONG)
        single = wall.wall_row("- 52.520008, 13.404954")  # twin: on one line the rule works as before
        self.assertEqual(single, "- [position]")
        self.assertEqual(tile_of(["- 52.520008, 13.404954"], 0)["line"], "- [position]")


if __name__ == "__main__":
    unittest.main()

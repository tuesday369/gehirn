# SPDX-License-Identifier: AGPL-3.0-or-later
"""The class "cut BEFORE the redaction", closed on the wall: tile line and countdown label.

WHAT: a cut of raw foreign text before the redaction leaves a stump of a secret ("sk-" plus nine characters) that is shorter than any rule needs.
      One door for everything the wall shortens: `redact_then_truncate`. One test per site plants an invented key so that the OLD cut would end
      inside it, and demands that no piece of it reaches the page; each has a twin that demands that the redacted text IS there.
WHY SO: the old cut positions are the wall's own limits (WALL_LINE_MAX, COUNT_ITEM_MAX); `plant` puts the key so that a cut at that limit
        would leave twelve characters of it.
USAGE:  python3 -m unittest tests.test_wall_truncation -v
PITFALLS: the key is invented, never a real credential.
"""
import unittest

from gehirn import wall
from gehirn.redact import display_text
from tests.support_server import countdown_list

SECRET = "sk-" + "Qz7Lm9Xp" * 5  # an invented key of the vendor shape; windows of 8 characters never occur by chance in the filler


def plant(limit, distance=12):
    """A text in which SECRET begins `distance` characters before the position `limit`: a cut at `limit` leaves a stump of the key that no rule
    recognises (3 + 9 characters, a rule needs `sk-` + 16)."""
    n = limit - distance - 1
    raw = "w" * n + " " + SECRET
    assert raw[:limit].count("Qz7L") >= 1 and "Qz7Lm9XpQz7Lm9Xp" not in raw[:limit], "premise: the old cut leaves an unrecognised stump"
    return raw


def fragments(text, n=8):
    """Windows of n characters of SECRET that stand in text (empty = nothing of the key leaks)."""
    return [SECRET[i:i + n] for i in range(len(SECRET) - n + 1) if SECRET[i:i + n] in text]


class TestS(unittest.TestCase):
    def test_s12_wand_zeile(self):
        shown = display_text(wall.wall_row(plant(wall.WALL_LINE_MAX - 1)))
        self.assertEqual(fragments(shown), [], shown)
        self.assertIn("[key]", shown)
        self.assertEqual(wall.wall_row("short"), "short")
        self.assertTrue(wall.wall_row("x" * 300).endswith("…"))
        self.assertEqual(len(wall.wall_row("x" * 300)), wall.WALL_LINE_MAX)

    def test_s13_countdown_punkt(self):
        text = countdown_list((plant(wall.COUNT_ITEM_MAX - 1), "x-task"))
        label = wall.parse_countdown(text)["items"][0]["label"]
        self.assertEqual(fragments(display_text(label, False)), [], label)
        self.assertIn("[key]", label)


if __name__ == "__main__":
    unittest.main()

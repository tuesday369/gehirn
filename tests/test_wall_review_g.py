# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings of the security review: a countdown list that was cut at its end is no source.

WHAT: a countdown.md cut at the read limit was parsed before the redaction (a key stump at the cut stays); an incomplete source shows nothing.
WHY SO: the twin proves that the same list, whole, is a source: the rule is about the cut, not about the content.
USAGE:  python3 -m unittest tests.test_wall_review_g -v
PITFALLS: the key stump is invented.
"""
import unittest

from gehirn import wall


class TestG2B2AbgeschnittenBrauchtCountdown(unittest.TestCase):
    def test_countdown_gekuerzt_ist_keine_quelle(self):
        q = {"pfad": "x", "mtime": "2026-10-23 12:00", "text": "Target: 2026-11-01 12:00\n- Item sk-abcdefg\n", "gekuerzt": True}
        self.assertIsNone(wall.build_countdown({"countdown": q, "auftraege": []})["source"])
        q["gekuerzt"] = False
        self.assertIsNotNone(wall.build_countdown({"countdown": q, "auftraege": []})["source"])


if __name__ == "__main__":
    unittest.main()

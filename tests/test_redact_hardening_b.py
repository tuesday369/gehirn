# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round B of the redaction: a cut heading at the read limit, and the linear key rule.

WHAT: (1) a heading that the collector cut at its byte limit must never reach a page as a stump of a secret ("sk-" plus a few characters);
      (2) the 32+ character key rule starts only at the start of a run, so a run of `_-` is linear, and it finds the SAME matches as the old form.
WHY SO: a rule cannot recognise a stump below its minimum length, so the fix is structural: a line whose context was cut away is not shown at all.
        Every absence test has a presence twin in the same test (an empty page would pass an absence test).
USAGE:  python3 -m unittest tests.test_redact_hardening_b -v
PITFALLS: the timing bound is generous (0.5 s for 32000 characters; the quadratic form needed about 8 s).
"""
import random
import re
import time
import unittest

from gehirn import redact, wall
from gehirn.redact import display_text
from tests.support_server import piece

SK = "sk-" + "a" * 40  # invented key shape


def fragments(text, secret=SK, n=8):
    """Windows of n characters of the secret that stand in text (empty = nothing of the key leaks)."""
    return [secret[i:i + n] for i in range(len(secret) - n + 1) if secret[i:i + n] in text]


def entry_with_title(lines, index, end_missing):
    return {"name": "a-task", "zustand": "running", "titel_kontext": piece(lines, False, end_missing), "titel_i": index,
            "status_alter_min": 1, "lebt_alter_min": 1}


class TestB1Bytegrenze(unittest.TestCase):
    def test_b1_codex_ueberschrift_an_der_bytegrenze(self):
        """A heading cut inside the key by the read limit: 8178 blank lines, then `# sk-aaaaaaaaa` and nothing after it."""
        cut = ["" for _ in range(8178)] + ["# " + SK[:12]]
        tile = wall.build_arms({"auftraege": [entry_with_title(cut, len(cut) - 1, end_missing=True)]}, [])[0]
        self.assertEqual(fragments(display_text(tile["title"])), [], tile["title"])
        self.assertEqual(tile["title"], redact.TOO_LONG)  # the heading is not shown at all
        # twin: the same heading read WHOLE, with its context, is shown and redacted
        whole = ["", "# Title " + SK, "", "Text"]
        tile = wall.build_arms({"auftraege": [entry_with_title(whole, 1, end_missing=False)]}, [])[0]
        self.assertEqual(tile["title"], "Title [key]")


class TestH6LineareSchluesselregel(unittest.TestCase):
    OLD = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9_\-]*[A-Z])(?=[A-Za-z0-9_\-]*[a-z])(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9])")

    def rule(self):
        hits = [rx for rx, _e in redact._DENY_RULES if "{32,}" in rx.pattern]
        self.assertEqual(len(hits), 1)
        return hits[0]

    def test_h6_lauf_aus_unterstrich_und_strich_ist_linear(self):
        t0 = time.perf_counter()
        self.rule().sub("X", "_-" * 16000)  # 32000 characters: the old pattern needed several seconds
        self.assertLess(time.perf_counter() - t0, 0.5)

    def test_h6_gleiche_treffer_wie_vorher(self):
        new = self.rule()
        rnd = random.Random(6)
        alphabet = "Aa1_- .٣@"  # U+0663: a non-ASCII digit, which `\d` in the lookahead also sees after a run
        for _ in range(3000):
            t = "".join(rnd.choice(alphabet) if rnd.random() < 0.3 else rnd.choice("Aa1_-") for _ in range(rnd.randint(0, 120)))
            self.assertEqual(new.sub("X", t), self.OLD.sub("X", t), t)
        key = "Ab3dEf5hIj7lMn9pQr1tUv3xYz5bCd7fGh9jKl"
        self.assertEqual(new.sub("X", "a_" + key + " b"), "X b")  # twin: a key is still found


if __name__ == "__main__":
    unittest.main()

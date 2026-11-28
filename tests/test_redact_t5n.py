# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding N2 of the T5N review: the rule for two coordinates was quadratic after `1.2345` followed by a long run of white space.

WHAT: (1) the rule `number, separator, number` takes 16 KiB / 256 KiB of `1.2345` plus spaces (and plus a mix of white space and a separator) in well under
  a tenth / half a second, on the rule alone and through `redact.redact`; (2) it finds exactly what the earlier rule found: same matches (spans) and same
  result on a million-fold small alphabet of texts (exhaustive up to length 7, random up to 40) and on targeted cases.
WHY SO: the old middle part `\\s*[,;/ ]\\s*` can split a run of n white-space characters in n ways, and for each way the second `\\s*` scans the rest. The
  middle part is a run of white space with at least one real space, or a run of white space with ONE of `, ; /` in it: `(?:[^\\S ]*[ ]|\\s*[,;/])\\s*` says
  that without a choice point. The reference rule is kept here as text, so that the equivalence is checked against the old behaviour and not against itself.
USAGE: python3 -m unittest tests.test_redact_t5n
PITFALLS: the old rule needs seconds on the 16 KiB case, so the timing test stops at the first overrun instead of walking on to 256 KiB (minutes).
"""
import itertools
import random
import re
import time
import unicodedata
import unittest

from gehirn import redact

OLD_POSITION = re.compile(r"[-+]?\d{1,3}\.\d{4,}\s*[,;/ ]\s*[-+]?\d{1,3}\.\d{4,}")
LIMITS = ((16 * 1024, 0.1), (256 * 1024, 0.5))


def position_rule():
    rules = [rx for rx, rep in redact._DENY_RULES if rep == "[position]"]
    assert len(rules) == 1
    return rules[0]


def shapes(n):
    """Texts of about n characters that made the old rule scan a run of white space once per way of splitting it."""
    return {
        "spaces": "1.2345" + " " * n,
        "newlines": "1.2345" + "\n" * n,
        "space-newline": "1.2345" + " \n" * (n // 2),
        "tabs": "1.2345" + "\t" * n + "x",
        "ideographic": "1.2345" + "　" * n,
        "separator-in-run": "1.2345" + " " * (n // 2) + "," + " " * (n // 2),
        "no-break": "1.2345 " + " " * n,
        "many-numbers": "1.2345" + " " * 40 + "x" + ("1.2345" + " " * 40 + "x") * (n // 50),
    }


class TestPositionRuleIsLinear(unittest.TestCase):
    def test_the_rule_alone_and_redact_stay_fast(self):
        rule = position_rule()
        for n, limit in LIMITS:
            for shape, text in shapes(n).items():
                for what, call in (("rule", lambda t: rule.sub("[position]", t)), ("redact", redact.redact)):
                    t = time.perf_counter()
                    call(text)
                    took = time.perf_counter() - t
                    self.assertLess(took, limit, "%s on %s of %d characters took %.2f s" % (what, shape, n, took))

    def test_twin_the_old_rule_is_slow_on_the_same_shape(self):
        """If this stops being slow, the timing test above proves nothing: the shape must still hurt the old rule."""
        text = shapes(2048)["spaces"]
        t = time.perf_counter()
        OLD_POSITION.sub("[position]", text)
        self.assertGreater(time.perf_counter() - t, 0.005)  # 2 KiB: the quadratic rule needs ~60 ms here, a linear one ~0.1 ms


class TestPositionRuleMeansTheSame(unittest.TestCase):
    def same(self, text):
        new = position_rule()
        a = [m.span() for m in OLD_POSITION.finditer(text)]
        b = [m.span() for m in new.finditer(text)]
        self.assertEqual(a, b, repr(text))
        self.assertEqual(OLD_POSITION.sub("[position]", text), new.sub("[position]", text), repr(text))
        return a

    def test_exhaustive_on_a_small_alphabet(self):
        # tokens, not characters: a number of the right shape, the separators, the white-space kinds, signs and a digit run that is too short
        tokens = ["1.2345", " ", "\n", ",", "/", "-"]
        hits = 0
        for length in range(1, 8):
            for combo in itertools.product(tokens, repeat=length):
                hits += bool(self.same("".join(combo)))
        self.assertGreater(hits, 1000)  # twin: the alphabet does produce matches, so equality is not the equality of two empty lists

    def test_random_texts_with_more_kinds(self):
        rng = random.Random(75)
        alphabet = ["1.2345", "12.34567", "123.4567", "1234.5678", "1.23", "-", "+", " ", " ", "\t", "\n", "\r", "　", " ", " ", ",", ";", "/", ":", "x", "7", "."]
        hits = 0
        for _ in range(40000):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 14)))
            hits += bool(self.same(text))
        self.assertGreater(hits, 2000)

    def test_targeted_cases(self):
        cases = [
            "1.2345 1.2345", "1.2345,1.2345", "1.2345 , 1.2345", "1.2345;\n1.2345", "1.2345\n1.2345", "1.2345\t1.2345", "1.2345　1.2345",
            "1.2345\n\n 1.2345", "1.2345 \n 1.2345", "1.2345/ -1.2345", "1.2345 ,, 1.2345", "1.2345\n,\n1.2345", "1.2345 1.2345", "1.2345   1.2345",
            "-12.3456 +123.4567", "1.2345  1.234", "1.2345 1.2345 1.2345", "x1.2345 1.2345y", "1234.5678 1234.5678", "1.2345" + " " * 500 + "1.2345",
            "1.2345" + "\n" * 500 + "1.2345", "1.2345" + "\n" * 500 + " 1.2345", "1.2345" + " " * 500 + "x1.2345", "1.2345" + "\n" * 50 + "," + "\n" * 50 + "1.2345",
        ]
        hit = [bool(self.same(c)) for c in cases]
        self.assertIn(True, hit)  # twin: some of them match ...
        self.assertIn(False, hit)  # ... and some do not (a run of line breaks without a real space or separator is no separator)

    def test_redact_hides_the_pair_and_keeps_the_neighbours(self):
        out = redact.redact("at 52.12345, 13.23456 and 1.2345 alone, then 9.87654\n\n7.65432 end")
        self.assertIn("[position]", out)
        self.assertNotIn("13.23456", out)
        self.assertIn("alone", out)
        self.assertIn("end", out)


def space_separators():
    """Every character the database calls a space separator (Zs) except the plain space, and the tab: all that can sit between the groups of a number."""
    return ["\t"] + [chr(c) for c in range(0x110000) if unicodedata.category(chr(c)) == "Zs" and chr(c) != " "]


class TestPhoneSeparators(unittest.TestCase):
    """Finding N4 of the T5N review: SECURITY.md said "whatever space joins the groups", but a tab and U+1680 (ogham space mark) were not hidden."""

    def test_every_space_character_between_the_groups_is_hidden(self):
        missed = []
        for sep in space_separators() + [" "]:
            text = "call +49%s151%s23456789 now" % (sep, sep)
            out = redact.redact(text)
            if "23456789" in out or "[phone]" not in out:
                missed.append("U+%04X" % ord(sep))
        self.assertEqual(missed, [])
        self.assertGreaterEqual(len(space_separators()), 17)  # twin: the list is not empty (tab + NBSP, U+1680, U+2000..U+200A, U+202F, U+205F, U+3000)

    def test_a_line_break_between_the_groups_is_no_separator(self):
        """Mutant M05 of the T5N review: `\\s` in the class swallowed line breaks (the redaction must not change how many lines a text has)."""
        for sep in ("\n", "\r\n"):
            text = "x +49 1%s23456789 y" % sep
            self.assertEqual(redact.redact(text), text, repr(sep))
        self.assertEqual(redact.redact("x +49 176 04069002 y"), "x [phone] y")  # twin: the same number on one line is hidden


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding A3 of the T5 security review: a hostile folder must not stall a page, neither through a pattern in `topics.txt` nor through a
long line with an opening quote that never closes.

WHAT: (1) `topics.txt` patterns are accepted only from a fixed subset (literals, `.`, character classes, anchors, alternation, groups without
  a quantifier, at most two quantifiers of which one may be unbounded, no look-around, no back-reference) and only up to a length and a number
  of lines; everything else is ignored like a broken pattern. `^(a+)+$` on 27 characters took 5 s; now the line is ignored. (2) The rule
  that cuts quoted passages out of the last status line is linear: 64 KiB of an opening quote without a closing one took 6 s, now it is a single
  pass. Its result equals the earlier regular expression on every short text of a small alphabet (differential check).
WHY SO: Python's `re` cannot be interrupted, so the only safe pattern is one that cannot back-track exponentially, and the cheapest proof is
  a short list of what is allowed. The quote rule is a plain scan because a regular expression with an open-ended class from every opener is
  quadratic.
USAGE: python3 -m unittest tests.test_wall_t5
PITFALLS: the timing limits are generous (a quarter of the measured stall), the structure checks (what is accepted, what is refused) carry the
  proof. The worst accepted pattern is measured over many long task names in test_worst_accepted_pattern_is_cheap.
"""
import itertools
import os
import random
import re
import tempfile
import time
import unittest

from gehirn import wall

HOSTILE = ["^(a+)+$", "(a|a)*b", "(a*)*b", "(a?){20}a{20}", "a*a*a*b", "(a{1,5}){1,5}x", "(?=a)b", "(?:a|b)+", "(a)\\1", "a*+b", "(?i)abc",
           "a{1000}", "a{2,1}", "[abc", "(abc", "abc)", "a**", "x" * (wall.TOPIC_PATTERN_MAX + 1), "(?P<n>a)", "a+b+c+", "(.*)(.*)(.*)x",
           "(a|b)(a|b)(a|b)(a|b)x", "\\1", "(?<=a)b", "(?#c)a", "a{1,21}", "\\p{L}", "\\x41+", "\\Aab", "\\Z"]
FINE = ["physics|ballistics", "^(alder|danube)-", "farm", "^data-.*", "\\d+", "[a-z]+-x", "^a?b", "x.*y", "^coding-[a-z0-9]{1,8}$", "(wall|board)-.", "^(a|b)(c|d)$",
        "a\\.b", "[^-]+-lever", "\\w+-b0", "\\bmoon", "\u00f6|\u00e4", "{literal brace", "a{,3}"]


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "topics.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return wall.load_topics(path)


class TestTopicPatterns(unittest.TestCase):
    def test_every_hostile_pattern_is_ignored(self):
        for pattern in HOSTILE:
            with self.subTest(pattern=pattern[:40]):
                self.assertEqual(load("bad: %s\n" % pattern), [])

    def test_twin_every_fine_pattern_is_kept(self):
        for pattern in FINE:
            with self.subTest(pattern=pattern):
                topics = load("good: %s\n" % pattern)
                self.assertEqual([sl for sl, _lb, _rx in topics], ["good"])

    def test_a_hostile_line_does_not_block_the_good_lines_around_it(self):
        topics = load("first: ^a\nbad: ^(a+)+$\nlast: ^b\n")
        self.assertEqual([sl for sl, _lb, _rx in topics], ["first", "last"])
        self.assertEqual(wall.topic_of("b-x", topics), "last")

    def test_the_catastrophic_pattern_does_not_stall_the_snapshot(self):
        topics = load("bad: ^(a+)+$\n")
        t = time.perf_counter()
        for name in ("a" * 23 + "b", "a" * 25 + "b", "a" * 26 + "b"):  # 0.3 s, 1.3 s and 2.6 s with the pattern compiled; longer names would hang a run that goes wrong
            wall.topic_of(name, topics)
        self.assertLess(time.perf_counter() - t, 0.5)

    def test_at_most_a_fixed_number_of_topics(self):
        topics = load("".join("t%d: ^x%d\n" % (i, i) for i in range(wall.TOPICS_MAX + 30)))
        self.assertEqual(len(topics), wall.TOPICS_MAX)
        self.assertEqual(topics[0][0], "t0")  # the first lines count

    def test_worst_accepted_pattern_is_cheap(self):
        """Every pattern the checker lets through, tried on 2,000 names of 255 characters that make it back-track as much as possible."""
        names = ["a" * 254 + "b", "a" * 255, "ab" * 127 + "a", "a-" * 127 + "x", "x" * 255]
        names = [names[i % len(names)] for i in range(2000)]
        worst = ["a*a?b", "a?a*b", ".*a?x", "a*b?c?$", "(a|ab|aba)(a|b|ab)a*c", "[ab]*a?b?c", ".*(a|b)c", "^.*a.{0,20}c$", "a.{0,20}a*c", "a.{0,20}a.{0,20}c", "(a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a)(a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a|a)x"]
        slow = []
        for pattern in worst:
            topics = load("w: %s\n" % pattern)
            if not topics:
                continue  # refused: even better
            t = time.perf_counter()
            for name in names:
                wall.topic_of(name, topics)
            took = time.perf_counter() - t
            if took > 1.5:
                slow.append((pattern, round(took, 2)))
        self.assertEqual(slow, [])

    def test_a_pattern_sees_the_first_characters_of_the_name_only(self):
        topics = load("p: physics\n")
        self.assertEqual(wall.topic_of("physics-b0", topics), "p")
        self.assertEqual(wall.topic_of("x" * wall.TOPIC_NAME_MAX + "physics", topics), "other")  # twin above: the same word, past the limit
        self.assertEqual(wall.topic_of("x" * (wall.TOPIC_NAME_MAX - 7) + "physics", topics), "p")  # ... and just inside it

    def test_the_checker_itself_is_fast_on_a_long_line(self):
        t = time.perf_counter()
        for text in ("(" * 60000, "[" * 60000, "a{" * 30000, "\\" * 60000, "(?" * 30000):
            self.assertFalse(wall.safe_topic_pattern(text))
        self.assertLess(time.perf_counter() - t, 0.5)


# the rule as it was before: the differential reference
OLD_QUOTE_RE = re.compile("\u201e[^\u201c]*\u201c|\"[^\"]*\"|\u00bb[^\u00ab]*\u00ab|\u201a[^\u2018]*\u2018|\u201c[^\u201d]*\u201d")


class TestQuoteRule(unittest.TestCase):
    OPEN = ["\u201e", "\"", "\u00bb", "\u201a", "\u201c"]
    CLOSE = ["\u201c", "\"", "\u00ab", "\u2018", "\u201d"]

    def test_same_result_as_the_regular_expression_on_short_texts(self):
        alphabet = ["\u201e", "\u201c", "\"", "\u00bb", "\u00ab", "\u201a", "\u2018", "\u201d", "a", "\n"]
        checked = 0
        for length in range(0, 6):
            for combo in itertools.product(alphabet, repeat=length):
                text = "".join(combo)
                self.assertEqual(wall.cut_quotes(text), OLD_QUOTE_RE.sub("\u201c\u2026\u201d", text), repr(text))
                checked += 1
        self.assertGreater(checked, 100_000)
        rnd = random.Random(25102026)
        for _ in range(20000):
            text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(6, 40)))
            self.assertEqual(wall.cut_quotes(text), OLD_QUOTE_RE.sub("\u201c\u2026\u201d", text), repr(text))

    def test_known_cases(self):
        self.assertEqual(wall.cut_quotes("he said \u201etop secret\u201c and left"), "he said \u201c\u2026\u201d and left")
        self.assertEqual(wall.cut_quotes("\"a\" and \"b\""), "\u201c\u2026\u201d and \u201c\u2026\u201d")
        self.assertEqual(wall.cut_quotes("open \u00bb never closed"), "open \u00bb never closed")  # twin: no closing character, no cut
        self.assertEqual(wall.cut_quotes("no quotes here"), "no quotes here")

    def test_linear_on_an_opening_quote_without_a_close(self):
        slow = []
        for ch in self.OPEN:
            for size, limit in ((64 * 1024, 0.1), (256 * 1024, 0.5)):
                for shape in (ch * size, (ch + "a") * (size // 2), (ch + " ") * (size // 2)):
                    t = time.perf_counter()
                    wall.cut_quotes(shape)
                    took = time.perf_counter() - t
                    if took >= limit:
                        slow.append((ch, size, round(took, 3)))
        self.assertEqual(slow, [])

    def test_linear_when_many_quotes_do_close(self):
        text = "\u201ea\u201c " * 40000
        t = time.perf_counter()
        out = wall.cut_quotes(text)
        self.assertLess(time.perf_counter() - t, 0.3)
        self.assertEqual(out.count("\u201c\u2026\u201d"), 40000)

    def test_wall_row_uses_it(self):
        self.assertEqual(wall.wall_row("said \u201etoken: hunter2\u201c ok"), "said \u201c\u2026\u201d ok")
        t = time.perf_counter()
        wall.wall_row("\u00bb" * 4000)
        self.assertLess(time.perf_counter() - t, 0.1)


if __name__ == "__main__":
    unittest.main()

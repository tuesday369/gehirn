# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding N1 of the T5N review: the allowed subset of `topics.txt` patterns was still a brake for hours, and SECURITY.md promised "about a second".

WHAT: (1) the reported pattern (two groups, two quantifiers, one unbounded, 75 characters: 55-66 ms per task name and topic) is refused now: the subset
  allows a group OR a quantifier, never both, at most one quantifier and at most eight alternatives; (2) the work of one snapshot is capped by a time
  budget (`wall.Topics`): the SUM of the time spent inside the pattern calls; when it is used up, the remaining task names go to the
  catch-all topic; a name that was answered once stays answered; time spent anywhere else (cutting and redacting the status lines) does not count
  (T5N-delta B1);
  (3) the end-to-end cases of the review: 3 task folders with 50 hostile lines build in under half a second, 200 names against 50 topics take under
  two seconds.
WHY SO: a regular expression cannot be interrupted, so the subset keeps ONE call small (measured in worst_patterns() below) and the budget keeps the
  SUM small. The budget is a clock, not a count of trials: a count that is safe against a hostile folder would also cut a legitimate folder with
  thousands of tasks, whose patterns cost microseconds.
USAGE: python3 -m unittest tests.test_wall_t5n
PITFALLS: the time limits are limits for a loaded machine (the measured values are in the report and in SECURITY.md), the structure tests carry the
  proof. Both end-to-end tests stop at the first overrun, so a regression fails after the limit instead of running for minutes.
"""
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from gehirn import collect, graph, wall

# the pattern of the review (N1): 75 characters, two groups without quantifier, two quantifiers, one unbounded
REPORTED = "[a-z]*[a-z]{0,20}(a|Aa|aAa|AaAa|aAaAa|AaAaAa)(a|Aa|aAa|AaAa|aAaAa|AaAaAa)$x"
G = "(a|Aa|aAa|AaAa|aAaAa|AaAaAa)"


def worst_patterns():
    """Patterns the checker accepts (or accepted) that cost most per call on a name of 80 characters, found by a hill-climbing search over the
    allowed grammar (tools are in the report); the first two are the reported one and a variant of it."""
    return [REPORTED, "a*" + G + G + "$x", "[a-z]*[a-z]{0,20}" + G + "x"] + ACCEPTED_WORST


# found by the hill-climbing search (tools in the report): the accepted patterns with the highest cost per call, 0.25-0.65 ms on 80 characters
ACCEPTED_WORST = [
    r"a.aa*aAaAaa[ab]aaaA[a-z]a.aa\wA[a-z0-9-]Aa\waa.aa[a-z0-9-]-\b\baba|a-aaaab^aaaaaba\d",
    r".a+A\w\waAa\wA\w.Aaaaaa-aAxaa^aa.^^xA^A\baAa|A-b|\dab$a$Aaa$",
    r"a*aaaA\w\w\waaAaa\waaaaa^a\b^babaab|$\da\bAaaa-aa.$a\waa^|aaab|^x.-\waA|bx$a$-|.a-$-\s\dx.a|aAAb^.a$",
    r"a\w*aaaa[ab]aa[a-z0-9-]\waa.$aaba-\b.$Abab\w-aaa|a\saaaaaxaa",
    r"aaa*\waaaaa.aAAaaaaA..^\saabaaAa-b\sa.a^\wx|aaAa^\waAa.\sbba",
    r"\waaa*aaa\wA..\waa\w\wa$b-^a\s|$|a[ab]b\sab\dab-[ab]x\waab",
]


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "topics.txt")
        write(path, text)
        return wall.load_topics(path)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class TestSubset(unittest.TestCase):
    def test_the_reported_pattern_is_refused(self):
        self.assertEqual(load("bad: %s\n" % REPORTED), [])
        self.assertFalse(wall.safe_topic_pattern(REPORTED))

    def test_a_group_and_a_quantifier_never_go_together(self):
        for pattern in ("(a|b)x*", "x*(a|b)", "(a|b)x{1,5}", "x?(a|b)c", "(a|b)(c|d)e+", "^x{0,3}(a|b)"):
            with self.subTest(pattern=pattern):
                self.assertFalse(wall.safe_topic_pattern(pattern))
        for pattern in ("(a|b)x", "x*y", "(a|b)(c|d)e", "^coding-[a-z0-9]{1,8}$"):  # twins: the same parts, not together
            with self.subTest(twin=pattern):
                self.assertTrue(wall.safe_topic_pattern(pattern))

    def test_at_most_one_quantifier(self):
        for pattern in ("a*b*", "a?b?", "a{0,3}b{0,3}c", "\\d+\\w+", "a*b|c*d"):
            with self.subTest(pattern=pattern):
                self.assertFalse(wall.safe_topic_pattern(pattern))
        for pattern in ("a*b", "a?b", "a{0,3}bc", "\\d+x", "a*b|cd"):
            with self.subTest(twin=pattern):
                self.assertTrue(wall.safe_topic_pattern(pattern))

    def test_the_length_limit_is_one_hundred_characters(self):
        """Mutant M16 of the T5N review (limit 100 -> 1000) lived because the old test measured against the constant itself."""
        self.assertTrue(wall.safe_topic_pattern("a" * 100))
        self.assertFalse(wall.safe_topic_pattern("a" * 101))
        self.assertEqual(wall.TOPIC_PATTERN_MAX, 100)

    def test_at_most_eight_alternatives(self):
        nine = "|".join("abcdefghi")  # nine alternatives = eight bars
        ten = "|".join("abcdefghij")
        self.assertTrue(wall.safe_topic_pattern(nine))
        self.assertFalse(wall.safe_topic_pattern(ten))
        self.assertTrue(wall.safe_topic_pattern("(%s)-x" % nine))
        self.assertFalse(wall.safe_topic_pattern("(%s)-x" % ten))
        self.assertTrue(wall.safe_topic_pattern("[|||||||||||]x"))  # bars inside a class are members, not alternatives
        self.assertTrue(wall.safe_topic_pattern("a\\|b\\|c\\|d\\|e\\|f\\|g\\|h\\|i\\|j"))  # escaped bars neither


class TestWorstList(unittest.TestCase):
    def test_the_worst_accepted_patterns_are_really_accepted(self):
        """Twin of the two timing tests: they would prove nothing if the list were refused (then the topics would be empty and fast)."""
        for pattern in ACCEPTED_WORST:
            with self.subTest(pattern=pattern[:30]):
                self.assertTrue(wall.safe_topic_pattern(pattern))
                self.assertEqual(len(load("w: %s\n" % pattern)), 1)

    def test_the_old_variants_are_refused(self):
        for pattern in worst_patterns()[:3]:
            with self.subTest(pattern=pattern[:30]):
                self.assertEqual(load("w: %s\n" % pattern), [])


class SlowRx:
    """A stand-in for a compiled pattern: each `search` takes `cost` seconds on the fake clock, and finds the name if `hit` is true."""

    def __init__(self, clock, cost, hit=False):
        self.clock, self.cost, self.hit = clock, cost, hit

    def search(self, text):
        self.clock.t += self.cost
        return self.hit


class TestBudget(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        orig = wall._clock
        wall._clock = self.clock
        self.addCleanup(setattr, wall, "_clock", orig)

    def topics(self, *costs, budget=1.0):
        """Topics `s0`, `s1` ... that never match and cost `costs` each, then `p`, which matches and costs nothing."""
        items = [("s%d" % i, "S", SlowRx(self.clock, c)) for i, c in enumerate(costs)]
        return wall.Topics(items + [("p", "P", SlowRx(self.clock, 0.0, hit=True))], budget_s=budget)

    def test_the_budget_ends_in_the_catch_all_topic(self):
        topics = self.topics(0.4, 0.4, 0.4)
        self.assertEqual(wall.topic_of("first", topics), "other")  # 1.2 s spent after the third trial: `p` is not tried any more
        before = self.clock.t
        self.assertEqual(wall.topic_of("second", topics), "other")  # used up: not a single trial for a new name
        self.assertEqual(self.clock.t, before)

    def test_twin_inside_the_budget_the_name_is_answered(self):
        topics = self.topics(0.4, 0.4)
        self.assertEqual(wall.topic_of("first", topics), "p")  # 0.8 s spent: still inside
        self.assertEqual(wall.topic_of("second", topics), "other")  # 1.2 s spent after this name's trials: the next name is cut after one trial
        self.assertEqual(wall.topic_of("third", topics), "other")

    def test_the_budget_is_checked_after_every_trial_not_once_per_name(self):
        """Mutant MC of the T5N-delta review (the clock was read once per name) lived: a single name against many slow topics must stop in the
        middle of its own list."""
        topics = self.topics(*([0.3] * 10))
        self.assertEqual(wall.topic_of("only", topics), "other")  # `p` comes last and would match
        self.assertLess(self.clock.t, 1.5)  # four trials (1.2 s) and no more; ten would be 3.0 s
        self.assertGreater(self.clock.t, 1.0)

    def test_time_outside_the_pattern_calls_does_not_count(self):
        """T5N-delta B1: the budget was counted from the first answer on the wall clock, so the work around the calls used it up."""
        topics = self.topics()
        for i in range(60):
            self.clock.t += 5.0  # work of the caller between two answers (cutting and redacting a status line)
            self.assertEqual(wall.topic_of("name-%d" % i, topics), "p", "name %d was cut" % i)
        self.assertEqual(topics.spent, 0.0)

    def test_a_name_answered_once_stays_answered(self):
        topics = wall.Topics([("p", "P", SlowRx(self.clock, 0.6, hit=True))])
        self.assertEqual(wall.topic_of("a", topics), "p")  # 0.6 s
        self.assertEqual(wall.topic_of("b", topics), "p")  # 1.2 s
        self.assertEqual(wall.topic_of("c", topics), "other")  # used up
        self.assertEqual(wall.topic_of("a", topics), "p")  # the graph asks several times for the same name: the first answer holds
        self.assertEqual(wall.topic_of("c", topics), "other")
        self.assertEqual(wall.topic_of("d", topics), "other")  # twin: a new name is cut

    def test_a_loaded_file_carries_a_fresh_budget_each_time(self):
        a, b = load("p: physics\n"), load("p: physics\n")
        self.assertIsInstance(a, wall.Topics)
        self.assertIsNot(a, b)
        a.spent = 99.0
        self.assertEqual(b.spent, 0.0)
        self.assertEqual(wall.load_topics(None), [])  # no file, no topics

    def test_a_plain_list_still_works(self):
        plain = [("p", "P", re.compile("physics"))]
        self.assertEqual(wall.topic_of("physics-1", plain), "p")
        self.assertEqual(wall.topic_of("farm-1", plain), "other")


class TestEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-t5n-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_three_tasks_and_fifty_hostile_lines_build_in_half_a_second(self):
        hostile = ("aA" * 40, "a" * 80, ("aAa" * 27)[:80])
        for name in hostile:
            write(self.tmp / "tasks" / "running" / name / "TASK.md", "# task\n")
        worst = worst_patterns()
        write(self.tmp / "topics.txt", "".join("t%d: %s\n" % (i, worst[i % len(worst)]) for i in range(wall.TOPICS_MAX)))
        t = time.perf_counter()
        topics = wall.load_topics(str(self.tmp / "topics.txt"))
        snap = graph.build(collect.collect(self.tmp), topics, wall.topic_of)
        took = time.perf_counter() - t
        self.assertLess(took, 0.5, "graph.build took %.2f s" % took)
        self.assertGreaterEqual(sum(1 for p in snap["punkte"].values() if p["sorte"] == "a"), 3)  # twin: the tasks were really built

    def test_two_hundred_names_against_fifty_topics_take_under_two_seconds(self):
        worst = worst_patterns()
        topics = load("".join("t%d: %s\n" % (i, worst[i % len(worst)]) for i in range(wall.TOPICS_MAX)))
        names = ["".join("aA"[(i >> k) & 1] for k in range(7)) * 12 for i in range(200)]  # 200 different names of 84 characters
        t = time.perf_counter()
        for name in names:
            wall.topic_of(name, topics)
            self.assertLess(time.perf_counter() - t, 2.0, "over two seconds")
        took = time.perf_counter() - t
        self.assertLess(took, 2.0)

    def test_five_thousand_names_stop_after_about_a_second_of_pattern_work(self):
        """The hostile case: the budget still ends the work, and it counts the pattern calls only."""
        worst = worst_patterns()
        topics = load("".join("t%d: %s\n" % (i, worst[i % len(worst)]) for i in range(wall.TOPICS_MAX)))
        names = ["".join("aA"[(i >> k) & 1] for k in range(13)) * 6 for i in range(5000)]
        t = time.perf_counter()
        answers = []
        for name in names:
            answers.append(wall.topic_of(name, topics))
            if time.perf_counter() - t > 8.0:
                self.fail("the budget did not stop the work")
        took = time.perf_counter() - t
        self.assertGreater(topics.spent, wall.TOPIC_BUDGET_S)  # the budget was really used up (twin: else this proves nothing)
        self.assertLess(topics.spent, wall.TOPIC_BUDGET_S + 0.5)
        self.assertLess(took, 3.0)
        self.assertEqual(answers[-1], "other")

    def build_wall_tiles(self, count, line_cost_s, topics):
        """`count` running tasks, each with a long status line, through `wall.build_arms`; `wall_row` costs `line_cost_s` on the fake clock."""
        clock = FakeClock()
        raw = {"auftraege": [{"name": "x-%05d-job" % i, "system": "s", "zustand": wall.RUNNING, "titel": "t",
                              "letzte_zeile": "progress report " + "word " * 480} for i in range(count)]}
        real_row, real_clock = wall.wall_row, wall._clock

        def slow_row(text, *args, **kwargs):
            clock.t += line_cost_s  # the work around the topic calls: cutting and redacting the line
            return real_row(text, *args, **kwargs)

        wall.wall_row, wall._clock = slow_row, clock
        try:
            return wall.build_arms(raw, topics)
        finally:
            wall.wall_row, wall._clock = real_row, real_clock

    def test_a_harmless_folder_with_long_status_lines_loses_no_topic(self):
        """T5N-delta B1: 1 039 of 2 000 tiles landed under `other` because the cutting and redacting of the lines used up the budget."""
        topics = load("x: ^x-\n")
        tiles = self.build_wall_tiles(2000, 0.005, topics)  # 10 s of work around the calls on the fake clock, not a microsecond in the patterns
        self.assertEqual(len(tiles), 2000)
        self.assertEqual(sum(1 for t in tiles if t["topic"] == "other"), 0)
        self.assertEqual(sum(1 for t in tiles if t["topic"] == "x"), 2000)

    def test_a_harmless_folder_on_the_real_clock_loses_no_topic(self):
        """The reproduction of the review with the real clock (long lines of about 2.4 KB): 0 of 2 000, as before the budget existed."""
        topics = load("x: ^x-\n")
        raw = {"auftraege": [{"name": "x-%05d-job" % i, "system": "s", "zustand": wall.RUNNING, "titel": "t",
                              "letzte_zeile": "progress report " + "word " * 480} for i in range(2000)]}
        tiles = wall.build_arms(raw, topics)
        self.assertEqual(sum(1 for t in tiles if t["topic"] == "other"), 0)

    def test_twin_a_harmless_file_answers_every_name(self):
        topics = load("".join("t%d: ^x%d-\n" % (i, i) for i in range(wall.TOPICS_MAX)))
        for i in range(wall.TOPICS_MAX):
            self.assertEqual(wall.topic_of("x%d-name" % i, topics), "t%d" % i)  # 50 of 50 answered, none cut by the budget
        self.assertEqual(wall.topic_of("zz", topics), "other")


if __name__ == "__main__":
    unittest.main()

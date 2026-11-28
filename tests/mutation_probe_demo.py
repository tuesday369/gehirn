# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the demo mode: every mutant must turn at least one demo test red.

WHAT: runs the demo tests once unchanged (all must be green), then once per mutant with one piece of
      gehirn.demo / gehirn.redact broken on purpose; each mutant must make its target test red.
      The mutant "redaction off" must turn exactly the six canary checks red (6 of 6).
WHY SO: a test that was never seen red proves nothing. A mutant that changes nothing would also prove nothing,
        so every patch is applied through mock.patch.object (an attribute that does not exist raises) and the
        baseline run just before it must be green: "green before, red after" is the evidence.
USAGE: python3 -m tests.mutation_probe_demo      (exit 0 only when every mutant is red as expected)
PITFALLS: runs in-process; the patches are undone after each mutant. Needs the real gehirn.redact module.
"""
import getpass
import re
import sys
import time
import unittest
from contextlib import ExitStack
from unittest import mock

from gehirn import demo, redact
from tests import test_demo

EXPECTED_CANARY_FAILURES = 6


def _identity(text, *_args, **_kwargs):
    return text


def _forced_seed(original):
    def build(root, seed=demo.DEFAULT_SEED, now=None):
        return original(root, demo.DEFAULT_SEED, now)  # the seed is ignored
    return build


def _clock_leak(original):
    def write(self, rel, text, mtime=None):
        if rel == "RULES.md":
            text += "built at %d\n" % time.time_ns()
        return original(self, rel, text, mtime)
    return write


def _escape(original):
    def write(self, rel, text, mtime=None):
        (self.root.parent / "escape.txt").write_text("x", encoding="utf-8")  # a write outside the demo folder
        return original(self, rel, text, mtime)
    return write


def _sibling(original):
    def write(self, rel, text, mtime=None):
        (self.root.parent / (self.root.name + "-leak")).write_text("x", encoding="utf-8")  # next to the demo folder, same name prefix
        return original(self, rel, text, mtime)
    return write


def _own_identity(original):
    def git_env(when):
        env = original(when)
        env["GIT_AUTHOR_NAME"] = getpass.getuser()  # the identity of whoever runs the demo
        return env
    return git_env


def _diff_count_off(original):
    def diff_text(task_name, seed):
        return re.sub(r"^(@@ -\d+,)(\d+)", lambda m: m.group(1) + str(int(m.group(2)) + 1), original(task_name, seed), count=1, flags=re.M)
    return diff_text


def _no_op_method(_original):
    return lambda self, *args, **kwargs: None


def _always_the_silent_one(original):
    def append_events(self, chosen):
        silent = next(t for t in self.info.tasks if t.agent == demo.SILENT_AGENT)
        return original(self, list(chosen) + [silent])
    return append_events


# (name, target test, list of (object, attribute, replacement factory taking the original or None))
MUTANTS = [
    ("redaction off", "test_all_canaries_are_redacted",
     [(redact, "redact_free", lambda _o: _identity), (redact, "redact", lambda _o: _identity)]),
    ("seed ignored", "test_different_seed_gives_different_hash", [(demo, "build", _forced_seed)]),
    ("wall clock in the tree", "test_same_seed_gives_same_hash", [(demo._Writer, "write", _clock_leak)]),
    ("lamp ages all fresh", "test_four_alive_lamps_are_present",
     [(demo, "AGE_RANGES", lambda _o: {"fresh": (1, 5), "quiet": (1, 5), "old": (1, 5)})]),
    ("silent agent never stops", "test_live_ticker_appends_alive_lines_and_one_agent_dies",
     [(demo.LiveTicker, "_kill", lambda _o: lambda self, elapsed: None)]),
    ("write outside the folder", "test_demo_never_writes_outside_its_temp_folder", [(demo._Writer, "write", _escape)]),
    ("write next to the folder", "test_demo_never_writes_outside_its_temp_folder", [(demo._Writer, "write", _sibling)]),
    ("git identity of the runner", "test_no_hit_against_the_invented_blocklist", [(demo, "_git_env", _own_identity)]),
    ("bait in the streams without redaction", "test_every_new_file_holds_a_bait_and_the_redaction_hides_it",
     [(redact, "redact_free", lambda _o: _identity), (redact, "redact", lambda _o: _identity)]),
    ("no bait in the streams", "test_every_new_file_holds_a_bait_and_the_redaction_hides_it", [(demo, "BAIT_PLACEMENT", lambda _o: {})]),
    ("only two agent types", "test_eight_of_twelve_tasks_have_a_valid_stream_with_every_kind_and_four_agent_types",
     [(demo, "STREAM_AGENTS", lambda o: {name: ("codex" if number % 2 else "claude-code") for number, name in enumerate(o)})]),
    ("diff hunk count wrong", "test_six_tasks_have_a_well_formed_diff", [(demo, "_diff_text", _diff_count_off)]),
    ("live round never commits", "test_live_round_makes_events_every_round_a_commit_after_three_and_a_gate_flip_after_six",
     [(demo.LiveTicker, "_commit", _no_op_method)]),
    ("live round never flips a gate", "test_live_round_makes_events_every_round_a_commit_after_three_and_a_gate_flip_after_six",
     [(demo.LiveTicker, "_flip_gate", _no_op_method)]),
    ("live round writes no events", "test_live_round_makes_events_every_round_a_commit_after_three_and_a_gate_flip_after_six",
     [(demo.LiveTicker, "_append_events", _no_op_method)]),
    ("live events without bait", "test_live_events_carry_baits_and_stay_hidden", [(demo, "LIVE_BAIT_EVERY", lambda _o: 10 ** 6)]),
    ("dead agent keeps getting events", "test_the_silent_agent_gets_no_event_after_it_died",
     [(demo.LiveTicker, "_append_events", _always_the_silent_one)]),
]


def run_test(method, patches=()):
    """Run one test method with the patches applied; returns (failed_checks, canary_failures, first_reason)."""
    result = unittest.TestResult()
    with ExitStack() as stack:
        for target, attribute, factory in patches:
            stack.enter_context(mock.patch.object(target, attribute, factory(getattr(target, attribute))))
        case = next(c for c in (test_demo.TestDemo, test_demo.TestDemoActivity) if hasattr(c, method))
        unittest.TestSuite([case(method)]).run(result)
    problems = result.failures + result.errors
    canary = sum(1 for test, _trace in problems if "canary=" in str(test))
    reason = problems[0][1].strip().splitlines()[-1][:90] if problems else ""
    return len(problems), canary, reason


def main():
    ok = True
    for name, method, patches in MUTANTS:
        before, _, _ = run_test(method)
        after, canary, reason = run_test(method, patches)
        expected = canary == EXPECTED_CANARY_FAILURES if name == "redaction off" else after > 0
        detail = " canary checks red %d of %d" % (canary, EXPECTED_CANARY_FAILURES) if name == "redaction off" else ""
        print("%-28s %-62s before: %s  after: %s%s  %s" % (name, method, "green" if before == 0 else "RED",
              "red (%d)" % after if after else "GREEN", detail, "ok" if before == 0 and expected else "NOT AS EXPECTED"))
        if reason:
            print("    first reason: %s" % reason)
        ok = ok and before == 0 and expected
    print("mutants red as expected: %s" % ("all" if ok else "NOT ALL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

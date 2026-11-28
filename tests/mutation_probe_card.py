# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the plan card: every mutant must turn its target test red, and must be seen to DO something.

WHAT: eight mutants, each breaks one piece of gehirn.collect / gehirn.card / gehirn/static/plan-panel.js on purpose:
      1 collect reads the content of the input files    -> test_no_input_text
      2 an origin is made up from the file name         -> test_nothing_invented
      3 a withheld plan stays in the snapshot           -> test_withheld_absent
      4 the route answers a withheld id differently     -> test_withheld_route_like_unknown
      5 the text is cut before it is redacted           -> test_redact_before_cut
      6 a conflict is dropped                           -> test_states_matrix
      7 a proof older than its source stays known       -> test_states_matrix
      8 the renderer writes markup (innerHTML)          -> the JS cases of plan-panel.test.mjs (img element, forbidden write)
WHY SO: a test that was never seen red proves nothing, and a mutant that changes nothing proves nothing either. So for every mutant the probe
        (a) runs the target test unchanged first - it must be green, (b) counts the HITS of the mutation: for the Python mutants how often the
        mutated code path deviated from the original in the very run that follows, for the JS mutant how often the pattern stands in the file
        before (1) and after (0), (c) runs the target test with the mutation - it must be red. Zero hits means the mutant is void and fails the probe.
USAGE: python3 -m tests.mutation_probe_card      (or python3 tests/mutation_probe_card.py; exit 0 only when all eight mutants are effective and red)
PITFALLS: runs in-process; the patches are undone after each mutant. Needs node on PATH for mutant 8. Takes about a minute (the demo is rebuilt per run).
"""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # so that `python3 tests/mutation_probe_card.py` finds gehirn and tests

from gehirn import card, collect, graph  # noqa: E402
from tests import test_card  # noqa: E402

PANEL = ROOT / "gehirn" / "static" / "plan-panel.js"
NODE_TEST = ROOT / "tests" / "js" / "plan-panel.test.mjs"
HITS = [0]


def hit():
    HITS[0] += 1


# ---- the mutations (each factory takes the original and returns the broken replacement; `hit()` is called where it deviates)
def read_input_content(original):
    def read_inputs(root):
        out = original(root)
        for path in Path(root, "inputs").glob("*/*.md"):
            path.read_text(encoding="utf-8")  # the broken collector opens the file and could keep what it reads
            hit()
        return out
    return read_inputs


def origin_from_file_name(original):
    def derive(snapshot, point, lines, file, task_progress, stand):
        fields = original(snapshot, point, lines, file, task_progress, stand)
        if fields["origin"]["state"] == "unknown":
            fields["origin"] = card._field(stand, "known", {"kind": "other", "quote": point["name"], "reading": None}, [file + ":1"])
            hit()
        return fields
    return derive


def withheld_stays(original):
    def is_withheld(text):
        if original(text):
            hit()
        return False  # the plan stays in the snapshot ...
    return is_withheld


def card_hides_withheld(original):
    def build_card(snapshot, point_id, redact):
        if "mekong" in (snapshot.get("punkte") or {}).get(point_id, {}).get("name", ""):
            return None  # ... and only the card is blended out
        return original(snapshot, point_id, redact)
    return build_card


def withheld_id_answers_differently(original):
    def card_json(snapshot, point_id, redact):
        if point_id == graph.point_id("p", test_card.HIDDEN_NAME):
            hit()
            raise graph.GraphError("this id is known")  # the server turns it into a 500, not into the 404 of an invented id
        return original(snapshot, point_id, redact)
    return card_json


def cut_before_redaction(original):
    def prepare(text, redact):
        lines = text.split("\n")
        cut = [line[:card.VALUE_MAX + len("Goal: ")] for line in lines]
        hit_count = sum(1 for a, b in zip(lines, cut) if a != b)
        for _ in range(hit_count):
            hit()
        return original("\n".join(cut), redact)
    return prepare


def conflict_dropped(original):
    def conflicts(plan_progress, plan_source, task_progress):
        if original(plan_progress, plan_source, task_progress):
            hit()
        return []
    return conflicts


def stale_stays_known(original):
    def is_stale(updated, checked):
        if original(updated, checked):
            hit()
        return False
    return is_stale


MUTANTS = [  # (name, test class, target test, [(object, attribute, factory)])
    ("input content is read", test_card.TestCard, "test_no_input_text", [(collect, "read_inputs", read_input_content)]),
    ("origin from the file name", test_card.TestCard, "test_nothing_invented", [(card, "_derive", origin_from_file_name)]),
    ("withheld plan stays, card hides", test_card.TestCard, "test_withheld_absent",
     [(collect, "is_withheld", withheld_stays), (card, "build_card", card_hides_withheld)]),
    ("withheld id answers differently", test_card.TestCard, "test_withheld_route_like_unknown", [(card, "card_json", withheld_id_answers_differently)]),
    ("cut before redaction", test_card.TestCardCut, "test_redact_before_cut", [(card, "_prepare", cut_before_redaction)]),
    ("conflict dropped", test_card.TestCard, "test_states_matrix", [(card, "_conflicts", conflict_dropped)]),
    ("checked before updated stays known", test_card.TestCard, "test_states_matrix", [(card, "_is_stale", stale_stays_known)]),
]


def run_test(case, method, patches=()):
    """Runs one test method with the patches applied. Returns (failed checks, hits of the mutation, first reason)."""
    HITS[0] = 0
    result = unittest.TestResult()
    with ExitStack() as stack:
        for target, attribute, factory in patches:
            stack.enter_context(mock.patch.object(target, attribute, factory(getattr(target, attribute))))
        unittest.TestSuite([case(method)]).run(result)
    problems = result.failures + result.errors
    reason = problems[0][1].strip().splitlines()[-1][:100] if problems else ""
    return len(problems), HITS[0], reason


def node_run(panel_path):
    """(tests, passed, failed names) of the node tests against the given copy of plan-panel.js."""
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1", "PLAN_PANEL_PATH": str(panel_path)}
    out = subprocess.run([shutil.which("node"), "--test", "--test-reporter=tap", str(NODE_TEST)], cwd=ROOT, capture_output=True, text=True, timeout=120, env=env)
    counts = {k: int(v) for k, v in re.findall(r"^# (tests|pass|fail) (\d+)$", out.stdout, re.M)}
    failed = re.findall(r"^not ok \d+ - (.*)$", out.stdout, re.M)
    return counts.get("tests", 0), counts.get("pass", 0), failed


def js_mutant():
    """The renderer writes the text of the card as markup. Returns (name, hits before, hits after, baseline pass, mutant failed names)."""
    pattern = "e.textContent = String(text);"
    source = PANEL.read_text(encoding="utf-8")
    before = source.count(pattern)
    broken = source.replace(pattern, "e.innerHTML = String(text);")
    after = broken.count(pattern)
    with tempfile.TemporaryDirectory(prefix="gh-mut-") as tmp:
        copy = Path(tmp) / "plan-panel.js"
        copy.write_text(broken, encoding="utf-8")
        _t, base_pass, _f = node_run(PANEL)
        _t2, mutant_pass, failed = node_run(copy)
    return before, after, base_pass, failed


def main():
    ok = True
    for name, case, method, patches in MUTANTS:
        before, _h0, _r0 = run_test(case, method)
        after, hits, reason = run_test(case, method, patches)
        good = before == 0 and after > 0 and hits > 0
        print("%-34s %-36s before: %s  hits: %d  after: %s  %s" % (name, method, "green" if before == 0 else "RED(%d)" % before, hits,
                                                                  "red (%d)" % after if after else "GREEN", "ok" if good else "NOT AS EXPECTED"))
        if reason:
            print("    first reason: %s" % reason)
        ok = ok and good
    before, after, base_pass, failed = js_mutant()
    good = before == 1 and after == 0 and base_pass == 10 and len(failed) >= 2
    print("%-34s %-36s before: %d of 10 green  pattern hits: %d -> %d  after: red (%d)  %s" % (
        "renderer writes markup", "plan-panel.test.mjs", base_pass, before, after, len(failed), "ok" if good else "NOT AS EXPECTED"))
    for title in failed:
        print("    red: %s" % title[:100])
    ok = ok and good
    print("mutants effective and red: %s" % ("all 8 of 8" if ok else "NOT ALL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

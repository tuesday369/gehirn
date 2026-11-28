# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the collective nodes (GH3b / A63): a crowded topic is condensed to ONE node that carries the working numbers.

WHAT: the Python side (`graph.sammelknoten`, the points' `sg` mark, the `sammel` list of `data_json`) and, through node, the pure functions of
  brain3d.js (`sammelPoints`, `hiddenMembers`, `hiddenByFold`). Seven tests here (the last runs the four tests of tests/js/sammelknoten.test.mjs). The part of the
  view that lives inside `boot` (folding, the link in the panel, the line-type filter, the gate rings) is checked by `tools/brain3d_probe.py --only fold`.
WHY SO: the numbers are decided by the server (one place, redacted data, ages shifted by the page's minutes offset); the browser only draws
  what it is told and refuses numbers that cannot be true. Every absence ("no node below the threshold") has a twin where the node MUST appear.
USAGE: python3 -m unittest tests.test_sammelknoten -v
PITFALLS: node must be on PATH; without it the runner test FAILS (never skips). The count of node tests is pinned to 4.
"""
import json
import re
import shutil
import subprocess
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from gehirn import graph
from gehirn import redact as rd
from tests.test_graph_core import topic_of, topics

ROOT = Path(__file__).resolve().parent.parent
NODE_TESTS = ROOT / "tests" / "js" / "sammelknoten.test.mjs"
NOW = datetime(2026, 10, 29, 12, 0, 0)


def stamp(minutes_ago):
    return (NOW - timedelta(minutes=minutes_ago)).strftime(graph.CLOCK_FORMAT)


def task(name, state="running", alive=None, last=None):
    """One collected task. alive = minutes since its ALIVE line (None = no heartbeat), last = the last real STATUS line."""
    lines = ["- started"]
    if alive is not None:
        lines.append("ALIVE %s working" % stamp(alive))
    if last:
        lines.append(last)
    return {"zustand": state, "name": name, "auftrag": "# %s\n" % name, "status": "\n".join(lines) + "\n", "pause": False}


def snapshot(tasks):
    raw = {"stand": NOW.strftime(graph.CLOCK_FORMAT), "auftraege": {"liste": tasks, "ausgelassen": 0}}
    return graph.build(raw, topics(), topic_of)


def crowded(count, prefix="ops-"):
    return [task("%s%03d" % (prefix, i), alive=5) for i in range(count)]


class TestSammelknoten(unittest.TestCase):
    def test_node_only_above_the_threshold(self):
        at = snapshot(crowded(graph.SAMMEL_MIN))
        self.assertEqual(graph.sammelknoten(at["punkte"]), [])
        over = snapshot(crowded(graph.SAMMEL_MIN + 1))  # the twin: one more task and the node MUST appear
        groups = graph.sammelknoten(over["punkte"])
        self.assertEqual([(g["b"], g["n"]) for g in groups], [("ops", graph.SAMMEL_MIN + 1)])
        self.assertEqual(len(groups[0]["m"]), graph.SAMMEL_MIN + 1)

    def test_working_numbers_blocked_wins_and_other_topics_stay_single(self):
        tasks = ([task("ops-run-%d" % i, alive=5) for i in range(4)]  # 4 alive
                 + [task("ops-quiet", alive=90)]  # quiet counts as active
                 + [task("ops-blocked-1", alive=5, last="- blocked: waiting for the key"), task("ops-blocked-2", alive=400, last="BLOCKED by review")]
                 + [task("ops-old", alive=400), task("ops-nohb")]  # running, but no sign of life: neither
                 + [task("ops-ready-%d" % i, state="ready", alive=5) for i in range(2)]  # not running: neither
                 + [task("ops-done-%d" % i, state="done", alive=5) for i in range(2)]
                 + [task("site-%d" % i, alive=5) for i in range(3)])
        snap = snapshot(tasks)
        groups = graph.sammelknoten(snap["punkte"])
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual((g["n"], g["a"], g["x"]), (13, 5, 2))  # 4 alive + 1 quiet; blocked wins over a fresh heartbeat
        marked = {snap["punkte"][i]["name"] for i in g["m"]}
        self.assertEqual(len(marked), 13)
        self.assertFalse(any(n.startswith("site-") for n in marked))
        self.assertTrue(re.fullmatch(r"k[0-9a-f]{12}", g["id"]))

    def test_finished_and_ready_tasks_never_count_as_blocked(self):
        tasks = crowded(13) + [task("ops-done-old", state="done", alive=5, last="- blocked: long ago"),
                               task("ops-ready-old", state="ready", alive=5, last="- blocked: not started"),
                               task("ops-run-stuck", alive=5, last="- blocked: waiting")]  # the twin: a RUNNING blocked task MUST count
        g = graph.sammelknoten(snapshot(tasks)["punkte"])[0]
        self.assertEqual((g["n"], g["a"], g["x"]), (16, 13, 1))

    def test_only_the_last_status_line_decides_and_the_german_word_counts(self):
        resumed = task("ops-resumed", alive=5)
        resumed["status"] = "- blocked: key missing\n- key arrived, working again\nALIVE %s step\n" % stamp(5)  # an old line must not block it
        german = task("ops-german", alive=5, last="- blockiert: wartet auf den Schluessel")
        g = graph.sammelknoten(snapshot(crowded(12) + [resumed, german])["punkte"])[0]
        self.assertEqual((g["n"], g["x"], g["a"]), (14, 1, 13))  # only the German one is blocked; the resumed one is active

    def test_the_page_clock_ages_the_numbers(self):
        snap = snapshot([task("ops-%02d" % i, alive=10) for i in range(14)])
        self.assertEqual(graph.sammelknoten(snap["punkte"], minutes_offset=0)[0]["a"], 14)
        self.assertEqual(graph.sammelknoten(snap["punkte"], minutes_offset=60)[0]["a"], 14)  # still quiet
        self.assertEqual(graph.sammelknoten(snap["punkte"], minutes_offset=200)[0]["a"], 0)  # old now: no longer counted as active

    def test_browser_data_carries_node_and_marks_and_nothing_foreign(self):
        tasks = crowded(13) + [task("ops-secret-name", alive=5, last="blocked on SECRET-WORD-Q")]
        snap = snapshot(tasks)
        data = json.loads(graph.data_json(snap, rd.redact).decode("ascii"))
        self.assertEqual(len(data["sammel"]), 1)
        g = data["sammel"][0]
        self.assertEqual(set(g), {"id", "b", "n", "a", "x"})
        self.assertEqual((g["n"], g["a"], g["x"]), (14, 13, 1))
        marked = [p for p in data["punkte"] if p.get("sg") == g["id"]]
        self.assertEqual(len(marked), 14)
        self.assertNotIn("SECRET-WORD-Q", json.dumps(g))
        small = json.loads(graph.data_json(snapshot(crowded(3)), rd.redact).decode("ascii"))
        self.assertEqual(small["sammel"], [])  # the key is always there, empty below the threshold
        self.assertFalse(any("sg" in p for p in small["punkte"]))

    def test_node_tests_all_pass_and_the_count_is_pinned(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the collective-node checks")
        out = subprocess.run([node, "--test", "--test-reporter=tap", str(NODE_TESTS)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env={"PATH": "/usr/bin:/bin:/usr/local/bin"})
        self.assertEqual(out.returncode, 0, out.stdout[-2000:] + out.stderr[-1000:])
        self.assertRegex(out.stdout, r"# pass 4\b")
        self.assertRegex(out.stdout, r"# fail 0\b")


if __name__ == "__main__":
    unittest.main()

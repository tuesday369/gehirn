# SPDX-License-Identifier: AGPL-3.0-or-later
"""The numbers of the graph against an independent count, and the finding place of every line.

WHAT: (A1) the number of points per sort equals what a second, different code path counts in the fixture folder (glob / scandir, the same rules
      written out by hand); (A2) every line of the graph names the file and line where one file mentions another, and the text at that place
      really mentions it; the expected lines of five sources are listed exactly.
WHY SO: a count read out of the code that is under test proves nothing. The fixture is the graph arm's invented root folder (`make_root`), so these
        three tests run in a tree that holds the graph modules and its test helpers; on a branch without them they are skipped, loudly.
USAGE:  python3 -m unittest tests.test_wall_core -v
PITFALLS: the skip is not a pass. The target count of the arm counts these three tests only when they ran.
"""
import os
import re
import unittest

try:
    from tests.test_graph_core import Fixtur, topics
    HAVE_GRAPH = True
except ImportError:  # a tree without the graph arm's modules and test helpers
    HAVE_GRAPH = False
    Fixtur = unittest.TestCase

needs_graph = unittest.skipUnless(HAVE_GRAPH, "needs the graph modules and tests.test_graph_core (integration tree)")


def independent(root):
    """Different code path than the collector: glob / scandir, the same rules written out by hand."""
    plans = [f for f in (root / "plans").glob("PLAN-*.md") if f.is_file() and not f.is_symlink()]
    tasks = []
    for state in ("ready", "running", "done"):
        q = root / "tasks" / state
        if q.is_dir() and not q.is_symlink():
            tasks += [e.name for e in os.scandir(q) if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")]
    rules = [f for f in os.listdir(root / "rules") if f.endswith(".md") and not (root / "rules" / f).is_symlink()]
    return {"p": len(plans), "a": len(tasks), "r": len(rules)}


@needs_graph
class TestA1Zahlen(Fixtur):
    def test_a1_punktzahl_je_sorte_fixture(self):
        expected = independent(self.root)
        self.assertEqual(expected, {"p": 3, "a": 7, "r": 2})  # counted by hand from make_root: the independent count itself is checked
        z = self.snap["zahlen"]
        for sort in ("p", "a", "r"):
            self.assertEqual(z[sort], expected[sort], sort)  # N of N
        self.assertEqual(z["g"], 2)  # alder, alder-main ("bad name" is not a name)
        self.assertEqual(z["t"], len(topics()) + 1)  # every topic + "other"
        self.assertEqual(z["m"], 1)
        states = sorted(p["zustand"] for p in self.snap["punkte"].values() if p["sorte"] == "a")
        self.assertEqual(states, sorted(["ready", "running", "running", "running", "done", "done", "done"]))


@needs_graph
class TestA2Linien(Fixtur):
    def file_path(self, name):
        if name == "RULES.md" or name.startswith("rules/"):
            return self.root / name
        if name.startswith("PLAN-"):
            return self.root / "plans" / name
        return self.root / "tasks" / name

    def check_line(self, line):
        points, short = self.snap["punkte"], self.roh["kurzlinks"]
        target = points[line["z"]]
        if line["art"] == "topic":
            self.assertEqual(target["sorte"], "t")
            self.assertTrue(re.search({sl: rx for sl, _lb, rx in topics()}[line["wort"]], points[line["q"]]["name"]), line)
            return
        name, number = line["f"].rsplit(":", 1)
        self.assertEqual((name, int(number)), (line["datei"], line["zeile"]))
        text = self.file_path(name).read_text(encoding="utf-8").split("\n")[int(number) - 1]
        if target["sorte"] == "p":
            wanted = target["name"] + ".md"
            self.assertTrue(wanted in text or any("plans/" + k in text for k, v in short.items() if v == wanted), (line["f"], text))
        else:
            self.assertIn(target["name"], text, (line["f"], text))

    def test_a2_jede_linie_hat_fundstelle_und_sie_stimmt(self):
        self.assertGreaterEqual(len(self.snap["linien"]), 12)
        for line in self.snap["linien"]:
            self.assertTrue(line["f"], line)
            self.check_line(line)

    def test_a2_erwartete_linien_genau(self):
        def pairs(name, sort):
            p = self.punkt(sort, name)
            return sorted((self.snap["punkte"][l["z"]]["name"], l["f"]) for l in self.linien_von(p["id"]))
        self.assertEqual(pairs("RULES.md", "m"), [("PLAN-alpha", "RULES.md:4"), ("alder", "RULES.md:3"), ("review", "RULES.md:2"), ("safety", "RULES.md:2")])
        self.assertEqual(pairs("PLAN-alpha", "p"), [("PLAN-beta", "PLAN-alpha.md:2"), ("safety", "PLAN-alpha.md:3")])
        self.assertEqual(pairs("build-one", "a"), [("PLAN-alpha", "ready/build-one/TASK.md:2"), ("alder", "ready/build-one/TASK.md:3")])
        self.assertEqual(pairs("four", "a"), [("PLAN-beta", "done/four/TASK.md:3")])
        self.assertEqual(pairs("safety", "r"), [("review", "rules/safety.md:2")])


if __name__ == "__main__":
    unittest.main()

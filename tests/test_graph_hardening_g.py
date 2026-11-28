# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests, group G: family and place words on every page, and clean comments in the graph modules.

WHAT: the page layer `display_text` (redact, then escape) is the ONLY protection for the folder names, the arms, the countdown labels and the whole
  text of every file view. A mutant "display_text without redact" must be seen: the family and place words are put into EVERY kind of input here
  (invented identifiers, no real names) and every page is read: start, arms, countdown, graph, data, every file page. Twin: the placeholder
  `[private]` must stand on the pages (else 0 hits prove nothing).
  The second class keeps the comments of the graph modules free of operator names and mail-like text.
WHY SO: a guard that only has family words in one table would not see the other layers.
USAGE: python3 -m unittest tests.test_graph_hardening_g
PITFALLS: the tests start a real loopback server (tests/support_server.py) with a fixed graph snapshot and a fake wall collector.
"""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from gehirn import collect, graph
from tests import support_blocklist
from tests import test_graph_core as tg

ROOT = Path(__file__).resolve().parent.parent
MODULES = ("gehirn/graph.py", "gehirn/boards.py", "gehirn/collect.py", "gehirn/collect_wall.py", "gehirn/static/gehirn.js")


class TestB3FamilieAufVierSeiten(unittest.TestCase):
    VERBOTEN = re.compile(r"(?i)daughter|location|residence|wife|grandchild")  # words of the block list; no `\b`: compounds count too

    @classmethod
    def setUpClass(cls):
        from tests.support_server import Environment, countdown_list, countdown_part, task  # the harness of the server tests
        cls.tmp = Path(tempfile.mkdtemp(prefix="b3-family-"))
        k = tg.make_root(cls.tmp / "root")
        a = k / "tasks/running/location-daughter-build"
        tg.schreibe(a / "TASK.md", "# Location of the daughter\nDaughter lives at Example Street 3\n")
        tg.schreibe(a / "STATUS.md", "- Wife and daughter at the location\nALIVE %s Daughter\n" % tg.stempel(3))
        tg.schreibe(k / "plans/PLAN-daughter-location.md", "# Plan daughter\nLocation: Example Street 3, residence of the grandchild\n")
        tg.schreibe(k / "boards/countdown.md", countdown_list(("Pick up the daughter", "location-daughter-build")))
        tg.schreibe(k / "boards/needs-you.md", "# NEEDS YOU\n\n1. Clarify the location of the daughter\n")
        tg.schreibe(k / "boards/log.md", "# Log\n- 2026-10-09 14:39 No.46: Daughter location Example Street\n")
        snap = graph.build(collect.collect(k), tg.topics(), tg.topic_of)
        wall_task = task("location-daughter-build", "- Wife and daughter at the location", status_age=5, heartbeat=3)
        wall_task["titel"] = "Location of the daughter"
        cls.env = env = Environment(tasks=[wall_task], countdown=countdown_part(countdown_list(("Pick up the daughter", "location-daughter-build"))),
                                    graph=snap)
        c = env.login()
        cls.seiten = {}
        for p in ("/", "/arms", "/countdown", "/gehirn", "/gehirn/data.json"):
            cls.seiten[p] = env.req("GET", p, cookie=c)
        for punkt in json.loads(cls.seiten["/gehirn/data.json"][1]).get("punkte", []):
            if isinstance(punkt, dict) and re.fullmatch(r"[mrtgpa][0-9a-f]{12}", str(punkt.get("id"))):
                cls.seiten["/gehirn/file/" + punkt["id"]] = env.req("GET", "/gehirn/file/" + punkt["id"], cookie=c)

    @classmethod
    def tearDownClass(cls):
        cls.env.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_b3_kein_familien_oder_standortwort_auf_irgendeiner_seite(self):
        self.assertGreaterEqual(len(self.seiten), 12, sorted(self.seiten))
        for pfad, (status, text, _h) in sorted(self.seiten.items()):
            self.assertIn(status, (200, 404) if pfad.startswith("/gehirn/file/") else (200,), pfad)  # a point without a text has no file page (404)
            m = self.VERBOTEN.search(text)
            self.assertIsNone(m, (pfad, text[max(0, (m.start() if m else 0) - 40):(m.end() if m else 0) + 40]))

    def test_b3_zwilling_auf_den_vier_seiten_steht_der_platzhalter(self):
        """The pages that only `display_text` protects show the placeholder where the words stood (so they were really in the input)."""
        arms = self.seiten["/arms"][1]
        self.assertIn("[private]", arms)  # folder name / title / line of the tile
        self.assertIn("-build", arms)
        data = self.seiten["/gehirn/data.json"][1]
        self.assertIn("[private]", data)  # the names of points
        dateien = {p: t for p, (s, t, _h) in self.seiten.items() if p.startswith("/gehirn/file/") and s == 200 and "Example Street" in t}
        self.assertGreaterEqual(len(dateien), 2, sorted(self.seiten))  # plan AND task text
        for p, t in dateien.items():
            self.assertIn("[private]", t, p)


class TestA3Datenhygiene(unittest.TestCase):
    """The comments and strings of the graph modules hold no mail-like text. The comparison with the private block list is the tool
    tools/blocklist_scan.py (proved with an invented list in tests/test_blocklist_decoy.py); no real word stands in this file."""

    @staticmethod
    def lies(rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_a3_detector_sees_an_invented_word(self):
        words = {"zyxqw"}
        self.assertEqual(support_blocklist.hits("a line with ZyxQw inside", words), ["zyxqw"])  # twin: the detector can hit
        self.assertEqual(support_blocklist.hits("a clean line", words), [])

    def test_a3_kein_mailartiger_text_in_den_kommentaren_der_mail_regel(self):
        mail = re.compile(r"[A-Za-z0-9._+\-]+@[A-Za-z0-9\-]+\.[A-Za-z]{2,}")
        planted = "# write to someone" + "@" + "example.org"
        self.assertIsNotNone(mail.search(planted))  # twin: the pattern sees a mail-like text
        for rel in MODULES:
            for z in self.lies(rel).split("\n"):
                if z.lstrip().startswith(("#", "//")):
                    self.assertIsNone(mail.search(z), (rel, z))

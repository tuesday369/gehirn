# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests, group B: the title and the status lines arrive with their context, so a marker line above hides the value below.

WHAT: the collector reads a title or a status line, cut at a byte limit; the page redacts a window around each shown line as ONE text. A
  `Token:` line above a value must hide that value in every view: the wall tile, the file view, the countdown over the wall collector, and the
  countdown over the graph. The twins show that harmless lines still arrive whole.
WHY SO: status lines were split and picked BEFORE the redaction, so "Token:" and its value on the next line were two harmless texts.
USAGE: python3 -m unittest tests.test_graph_hardening_b
PITFALLS: `Heim` is the helper the other hardening test files build on; it needs the wall and the redaction of the server side.
"""
import json
import os
import random
import tempfile
import unittest
from pathlib import Path

from gehirn import boards, collect, collect_wall, graph, wall
from gehirn import redact as rd
from tests import test_graph_truncation as tk

# Invented test data only, never a credential.
SK = "sk-" + "a" * 40
WERT = "wertnurkleinbuchstaben"  # a value no rule recognises on its own: only the marker on the line before makes it secret


def fragmente(text, geheim=SK, n=8):
    return [geheim[i:i + n] for i in range(len(geheim) - n + 1) if geheim[i:i + n] in text]


class Heim(unittest.TestCase):
    """A root folder with tasks/ for the collectors; every test goes collector -> plain data like the server does -> page function."""

    def setUp(self):
        t = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or "/var/tmp")
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)

    def ordner(self, name="one-task", zustand="running"):
        d = self.home / "tasks" / zustand / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    def eintrag(self, auftrag=None, status=None, name="one-task"):
        d = self.ordner(name)
        if auftrag is not None:
            (d / "TASK.md").write_bytes(auftrag.encode("utf-8"))
        if status is not None:
            (d / "STATUS.md").write_bytes(status.encode("utf-8"))
        return json.loads(json.dumps(collect_wall.clean(collect_wall.read_task("running", name, str(d))), ensure_ascii=True))

    def kachel(self, a):
        return wall.build_arms({"auftraege": [a]}, [])[0]

    def detail(self, a):
        """The text view of the same task in the graph: the file view by point id (TASK.md and the end of STATUS.md)."""
        snap = graph.build(collect.collect(self.home), [], lambda name, topics: "other")
        pid = next(i for i, p in snap["punkte"].items() if p["sorte"] == "a" and p["name"] == a["name"])
        return boards.file_html(snap, pid, rd.display_text_free) or ""

    def countdown(self, a):
        roh = {"countdown": {"pfad": "boards/countdown.md", "mtime": "m", "text": "Target: 2026-10-25 12:00\n| Item | Task |\n|---|---|\n| P | one-task |\n"},
               "auftraege": [a]}
        return wall.build_countdown(roh)["items"][0]


class TestB1Bytegrenze(Heim):
    def test_b1_zwilling_ganze_ueberschrift_wird_gezeigt_und_geschwaerzt(self):
        k = self.kachel(self.eintrag(auftrag="\n" * 10 + "# Title " + SK + "\n\nText\n"))
        self.assertEqual(k["title"], "Title [key]")
        self.assertEqual(self.kachel(self.eintrag(auftrag="# Short\n", name="two"))["title"], "Short")


class TestB3Kontext(Heim):
    STATUS = "- ALIVE 2026-10-22 10:00\nToken:\n" + WERT + "\n"

    def test_b3_codex_wand(self):
        k = self.kachel(self.eintrag(status=self.STATUS))
        self.assertNotIn(WERT, k["line"])
        self.assertIn("[redacted]", k["line"])  # twin: the line is there, redacted

    def test_b3_codex_detailseite(self):
        html = self.detail(self.eintrag(status=self.STATUS))
        self.assertNotIn(WERT, html)
        self.assertIn("Token:", html)  # twin: the other lines are shown
        self.assertIn("[redacted]", html)

    def test_b3_countdown_ueber_den_sammler(self):
        p = self.countdown(self.eintrag(status=self.STATUS))
        self.assertNotIn(WERT, p["line"])
        self.assertIn("[redacted]", p["line"])

    def test_b3_countdown_ueber_gehirn(self):
        """The graph half (graph.build -> countdown_auftraege -> the countdown board) picked the same bare line."""
        auftrag = {"zustand": "running", "name": "one-task", "auftrag": None, "status": self.STATUS,
                   "status_mtime": "2026-10-22 10:00", "pause": False, "unlesbar": False}
        snap = tk.build_small(tk.raw_small(auftraege={"liste": [auftrag]}))
        p = self.countdown(snap["countdown_auftraege"][0])
        self.assertNotIn(WERT, p["line"])
        self.assertIn("[redacted]", p["line"])

    def test_b3_zwilling_harmlose_zeilen_kommen_ganz(self):
        a = self.eintrag(status="Token: x\n- first line\n- ALIVE 2026-10-22 10:00\n- last real line\n- ALIVE 2026-10-22 10:05\n")
        self.assertEqual(self.kachel(a)["line"], "- last real line")
        html = self.detail(a)
        self.assertIn("- first line", html)
        self.assertIn("Token: [redacted]", html)

    def test_b3_kontext_zwillinge_sammler_gehirn_seite(self):
        """The collector's `context_piece` and the twin in graph.py answer alike (random lines), and all copies use the same CONTEXT and length limit."""
        self.assertEqual((collect_wall.CONTEXT, graph.CONTEXT, rd.CONTEXT), (2, 2, 2))
        self.assertEqual((collect_wall.ROH_MAX, graph.LINE_MAX, rd.RAW_MAX), (4000, 4000, 4000))
        zufall = random.Random(22102026)
        for _ in range(400):
            zeilen = [zufall.choice(["", " ", "a", "# k", "Token:", "x" * 4001]) for _ in range(zufall.randint(1, 12))]
            noetig = sorted(zufall.sample(range(len(zeilen)), zufall.randint(1, len(zeilen))))
            for af, ef in ((False, False), (True, False), (False, True)):
                self.assertEqual(collect_wall.context_piece(zeilen, noetig, af, ef), graph.context_piece(zeilen, noetig, af, ef), (zeilen, noetig))

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Review tests, group F, of the collector: the log window travels with the stand line, and a branch is matched by its whole ref name.

WHAT: `read_log` hands over the last stand line AND the window it stands in, so the board redacts the table header above it first. A packed-refs
  entry is matched by the WHOLE ref name: `refs/heads/main-old` is not `refs/heads/main`, in both orders of the file.
WHY SO: a prefix match found the commit of another branch and showed it as the current one.
USAGE: python3 -m unittest tests.test_collect_review_f
PITFALLS: none known.
"""
import json
import tempfile
import unittest
import os
from pathlib import Path

from gehirn import boards, collect, wall
from gehirn import redact as rd
from tests import test_graph_truncation as tk

WERT = "wertnurkleinbuchstaben"  # no rule recognises it by itself: only a marker makes it secret

LS_TEXT = "- 2026-10-22 09:00 No.1: all calm\n\n| Note | Token |\n|---|---|\n- 2026-10-23 12:00 | " + WERT + "\n"


class TestA2StandZeileVorSchwaerzung(unittest.TestCase):
    """The collector PICKED the last stand line and the page redacted that line alone; the table header above it (`Note | Token`) was gone."""

    def datei(self, inhalt):
        t = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or "/var/tmp")
        self.addCleanup(t.cleanup)
        d = Path(t.name)
        (d / "boards").mkdir()
        (d / "boards" / "log.md").write_text(inhalt, encoding="utf-8")
        self.root = str(d)

    def html(self, ls):
        snap = tk.basis_snap(tafeln={"log": ls})
        return boards.today_board_html(snap, rd.display_text, wall.duration, wall.wall_row, 0, rd.redact)

    def test_a2_tabelle_vor_der_stand_zeile(self):
        self.datei(LS_TEXT)
        ls = json.loads(json.dumps(collect.read_log(self.root)))
        html = self.html(ls)
        self.assertNotIn(WERT, html)
        self.assertIn("Last stand line", html)

    def test_a2_zwilling_gewoehnliche_zeile_kommt(self):
        self.datei("- 2026-10-22 09:00 No.1: all calm\n- 2026-10-23 12:00 No.2: all good\n")
        ls = json.loads(json.dumps(collect.read_log(self.root)))
        html = self.html(ls)
        self.assertIn("No.2: all good", html)
        self.assertNotIn("all calm", html)  # the LAST stand line, not an earlier one


class TestN6PackedRefs(tk.Tmp):
    def repo(self, packed, head="ref: refs/heads/main\n"):
        self.datei("r/.git/HEAD", head)
        self.datei("r/.git/packed-refs", packed)
        return collect.git_info(str(self.home), str(self.home / "r"))

    def test_n6_praefix_kollision_beide_reihenfolgen(self):
        a, b = "1" * 40, "2" * 40
        for packed in ("%s refs/heads/main-old\n%s refs/heads/main\n" % (a, b), "%s refs/heads/main\n%s refs/heads/main-old\n" % (b, a)):
            info = self.repo(packed)
            self.assertEqual(info["branch"], "main")
            self.assertEqual(info["commit"], "22222222", packed)

    def test_n6_zwilling_einzelner_eintrag_und_kommentare(self):
        info = self.repo("# pack-refs with: peeled\n%s refs/heads/main\n^%s\n" % ("3" * 40, "4" * 40))
        self.assertEqual(info["commit"], "33333333")
        self.assertIsNone(self.repo("%s refs/heads/other\n" % ("5" * 40))["commit"])  # ref not there at all: no commit, no guess

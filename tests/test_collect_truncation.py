# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the collector side of "redact first, then cut": the last stand line travels whole, and a commit id is only taken if it is one.

WHAT: the collector cannot redact, so it must hand over whole texts (or nothing); the board redacts and cuts. A ref file that is not a commit id
  gives no commit at all (a cut of it could leave the stump of a key).
WHY SO: see tests/test_graph_truncation.py (the helpers come from there).
USAGE: python3 -m unittest tests.test_collect_truncation
PITFALLS: none known.
"""
from gehirn import boards, collect, wall
from gehirn import redact as rd
from tests.test_graph_truncation import GEHEIM, Tmp, basis_snap, fragmente, plant


class TestS(Tmp):
    def test_s1_leitstelle_zeile(self):
        kopf = "- 2026-10-22 12:00 "
        zeile = kopf + plant(600 - len(kopf), schrumpfen=True)
        self.assertGreater(len(zeile), 600)
        self.datei("boards/log.md", "# Log\n- 2026-10-01 09:00 old\n" + zeile + "\n")
        ls = collect.read_log(str(self.home))
        self.assertEqual(ls["zeile"], zeile)  # the collector hands the line over WHOLE (no cut before the redaction)
        snap = basis_snap(tafeln={"log": ls})
        html = boards.today_board_html(snap, rd.display_text, wall.duration, wall.wall_row, 0, rd.redact)
        self.assertEqual(fragmente(html), [], html)
        self.assertIn("[key]", html)  # twin: the line IS on the page, redacted
        self.assertIn("2026-10-22 12:00", html)

    def test_s11_sammler_commit(self):
        root = str(self.home)
        repo = self.home / "repo"
        for ref, inhalt in (("refs/heads/main", plant(8) + "\n"), ):
            self.datei("repo/.git/" + ref, inhalt)
        self.datei("repo/.git/HEAD", "ref: refs/heads/main\n")
        info = collect.git_info(root, str(repo))
        self.assertIsNone(info["commit"], info)  # not a commit id: no stump of it
        self.datei("repo/.git/refs/heads/main", "0123456789abcdef0123456789abcdef01234567\n")
        self.assertEqual(collect.git_info(root, str(repo))["commit"], "01234567")  # twin
        self.datei("repo/.git/HEAD", plant(40) + "\n")  # detached HEAD with foreign text
        self.assertIsNone(collect.git_info(root, str(repo))["commit"])
        self.datei("repo/.git/HEAD", "89abcdef0123456789abcdef0123456789abcdef\n")
        self.assertEqual(collect.git_info(root, str(repo))["commit"], "89abcdef")
        # packed-refs: the ref file is missing, the first word of the line is taken
        packed = self.home / "packed"
        self.datei("packed/.git/HEAD", "ref: refs/heads/main\n")
        self.datei("packed/.git/packed-refs", "# pack-refs\n%s refs/heads/main\n" % GEHEIM)
        self.assertIsNone(collect.git_info(root, str(packed))["commit"])
        self.datei("packed/.git/packed-refs", "# pack-refs\nfedcba9876543210fedcba9876543210fedcba98 refs/heads/main\n")
        self.assertEqual(collect.git_info(root, str(packed))["commit"], "fedcba98")
        # HEAD names a branch that is gone: the collector falls back to another branch and reads ITS ref file
        gone = self.home / "gone"
        self.datei("gone/.git/HEAD", "ref: refs/heads/gone\n")
        self.datei("gone/.git/refs/heads/main", GEHEIM + "\n")
        self.assertIsNone(collect.git_info(root, str(gone))["commit"])
        self.datei("gone/.git/refs/heads/main", "1234567890abcdef1234567890abcdef12345678\n")
        self.assertEqual(collect.git_info(root, str(gone))["commit"], "12345678")

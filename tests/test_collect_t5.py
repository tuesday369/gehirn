# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding A4 of the T5 security review: two guards that no test watched (the third, M13, is in tests/test_demo.py).

WHAT: (M11) a file text longer than FILE_MAX is shown as the cut notice and never as text, also when the snapshot says it was not cut;
  (M17) the wall collector hands the ROOT to the file layer when it reads a head or a tail, so a link in the middle of the path is refused.
WHY SO: both were mutants of the review that survived the whole suite. M11 hides behind the collector, which already cuts at the same size,
  so only a hand-made snapshot reaches the guard. M17 is a race in the field (a folder swapped for a link between two calls); the
  deterministic test is the same property without the race: a path through a link below the root must fail with the root given, and the
  twin (root not given) opens it, which is what the mutant would do.
USAGE: python3 -m unittest tests.test_collect_t5
PITFALLS: the M17 test replaces `fsafe.open_regular` by a recorder for one call; it restores it in a cleanup.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gehirn import boards, collect_wall, fsafe, graph
from gehirn import redact as rd

POINT = "p0123456789ab"


def snapshot(text, cut):
    return {"punkte": {POINT: {"sorte": "p", "name": "PLAN-big.md", "info": ""}}, "texte": {POINT: [("plans/PLAN-big.md", text, cut)]},
            "stand": "2026-10-25 12:00"}


class TestFileOverTheLimit(unittest.TestCase):
    """M11: `cut = bool(cut) or len(text) > FILE_MAX` in boards.file_html."""

    def test_a_text_over_the_limit_is_never_shown_even_when_it_is_not_marked_as_cut(self):
        text = "visible-line\n" * (graph.FILE_MAX // 12)
        self.assertGreater(len(text), graph.FILE_MAX)
        page = boards.file_html(snapshot(text, False), POINT, rd.display_text)
        self.assertNotIn("visible-line", page)
        self.assertIn("cut after %d KB" % (graph.FILE_MAX // 1024), page)
        self.assertIn(graph.SOURCE_CUT, page)

    def test_twin_a_text_at_the_limit_is_shown(self):
        text = ("visible-line\n" * (graph.FILE_MAX // 12))[:graph.FILE_MAX]
        self.assertEqual(len(text), graph.FILE_MAX)
        page = boards.file_html(snapshot(text, False), POINT, rd.display_text)
        self.assertIn("visible-line", page)
        self.assertNotIn("cut after", page)

    def test_twin_a_text_marked_as_cut_is_hidden_whatever_its_size(self):
        page = boards.file_html(snapshot("visible-line\n", True), POINT, rd.display_text)
        self.assertNotIn("visible-line", page)
        self.assertIn(graph.SOURCE_CUT, page)


class TestCollectorConfinesTheMiddleOfThePath(unittest.TestCase):
    """M17: `fsafe.open_regular(path, root)` in collect_wall.read_head / read_tail."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-m17-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "root"
        self.outside = self.tmp / "outside"
        (self.root / "tasks").mkdir(parents=True)
        self.outside.mkdir()
        (self.outside / "STATUS.md").write_text("OUTSIDE-CANARY\nsecond\n", encoding="utf-8")
        os.symlink(self.outside, self.root / "tasks" / "linked")  # a folder in the middle of the path that leads out of the root
        (self.root / "tasks" / "real").mkdir()
        (self.root / "tasks" / "real" / "STATUS.md").write_text("inside\nsecond\n", encoding="utf-8")
        self.through_link = str(self.root / "tasks" / "linked" / "STATUS.md")
        self.real = str(self.root / "tasks" / "real" / "STATUS.md")

    def test_a_link_in_the_middle_of_the_path_is_refused_when_the_root_is_given(self):
        for name, read in (("read_head", collect_wall.read_head), ("read_tail", collect_wall.read_tail)):
            with self.subTest(read=name):
                with self.assertRaises(OSError):
                    read(self.through_link, 100, str(self.root))

    def test_twin_the_same_path_is_opened_without_the_root(self):
        """Without a root only the last component is confined: this is what the mutant `open_regular(path, None)` does."""
        for name, read in (("read_head", collect_wall.read_head), ("read_tail", collect_wall.read_tail)):
            with self.subTest(read=name):
                self.assertIn("OUTSIDE-CANARY", read(self.through_link, 100)[0])

    def test_twin_a_real_path_below_the_root_is_read(self):
        for name, read in (("read_head", collect_wall.read_head), ("read_tail", collect_wall.read_tail)):
            with self.subTest(read=name):
                self.assertEqual(read(self.real, 100, str(self.root))[0], "inside\nsecond\n")

    def test_the_root_is_handed_to_the_file_layer_unchanged(self):
        """The recorder form of the same property: whatever the layer does with it, the collector must pass the root on."""
        for name, read in (("read_head", collect_wall.read_head), ("read_tail", collect_wall.read_tail)):
            with self.subTest(read=name):
                with mock.patch.object(fsafe, "open_regular", wraps=fsafe.open_regular) as spy:
                    read(self.real, 100, str(self.root))
                spy.assert_called_once_with(self.real, str(self.root))


if __name__ == "__main__":
    unittest.main()

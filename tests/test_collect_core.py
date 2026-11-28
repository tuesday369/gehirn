# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core tests of the graph collector: it changes no file, and it reads the log from its end only.

WHAT: a run of `collect` changes no file of the root folder (mtime, size, sha-256, link targets before and after); the stand line of the log is
  taken from the END of the file, never by reading the whole file.
WHY SO: the viewer is read-only; a log can grow without bound and must not be read whole.
USAGE: python3 -m unittest tests.test_collect_core
PITFALLS: none known.
"""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from gehirn import collect
from tests.test_graph_core import Fixtur


class TestA6NurLesen(Fixtur):
    def test_a6_sammler_aendern_keine_datei(self):
        def fingerabdruck(wurzel):
            out = {}
            for root, dirs, files in os.walk(wurzel):
                for f in files + dirs:
                    p = os.path.join(root, f)
                    st = os.lstat(p)
                    inhalt = hashlib.sha256(Path(p).read_bytes()).hexdigest() if os.path.isfile(p) and not os.path.islink(p) else os.path.islink(p) and os.readlink(p)
                    out[p] = (st.st_mtime_ns, st.st_size, inhalt)
            return out
        vorher = fingerabdruck(self.root)
        roh = collect.collect(self.root)
        self.assertEqual(fingerabdruck(self.root), vorher)
        self.assertEqual(len(roh["plaene"]), 3)  # twin: the collector did read


class TestA11Last(Fixtur):
    def test_a11_spur_nur_vom_ende(self):
        tmp = Path(tempfile.mkdtemp(prefix="gehirn-log-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        zeilen = ["- 2026-10-%02d 00:%02d job%d done" % (1 + i // 40000, i % 60, i) for i in range(60000)]
        (tmp / "boards").mkdir()
        (tmp / "boards" / "log.md").write_text("FIRST-LINE\n" + "\n".join(zeilen) + "\n- 2026-10-31 23:59 LAST-LINE\n")
        size = (tmp / "boards" / "log.md").stat().st_size
        self.assertGreater(size, 2 * collect.MAX_LOG_END)
        log = collect.read_log(str(tmp))
        self.assertLessEqual(len(log["text"].encode("utf-8")), collect.MAX_LOG_END)
        self.assertNotIn("FIRST-LINE", log["text"])
        self.assertIn("LAST-LINE", log["zeile"])  # twin: the end is there
        self.assertTrue(log["gekuerzt"])
        self.assertRegex(log["text"], r"^- 2026-10-\d\d 00:\d\d job\d+ done")  # the cut first line was dropped: the piece starts with a whole line

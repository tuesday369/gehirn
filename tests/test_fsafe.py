# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of `fsafe`, the confined reads: below the root only, no link at any step, no hang on a FIFO.

WHAT: each function is tried on (a) a plain path below the root (must work: the twin of every refusal), (b) a link at the end, (c) a link in the
  MIDDLE of the path (the case `O_NOFOLLOW` alone does not cover), (d) a path that leaves the root by `..` or by an absolute name, (e) a FIFO.
WHY SO: the collectors trust these functions for "nothing outside --root is read"; the claim is checked here at its source, and the collector tests
  check it again through the whole run.
USAGE: python3 -m unittest tests.test_fsafe
PITFALLS: the FIFO check runs in a thread with a timeout, the failure it looks for is a hang.
"""
import os
import shutil
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from gehirn import fsafe
from tests.test_collect_confined import put, release


class TestConfinedReads(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-fsafe-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = str(self.tmp / "root")
        self.out = self.tmp / "outside"
        put(Path(self.root) / "d" / "f.txt", "inside\n")
        put(Path(self.root) / "d" / "sub" / "g.txt", "deeper\n")
        put(self.out / "d" / "f.txt", "OUTSIDE\n")
        os.symlink(self.out / "d", Path(self.root) / "linked")  # a link to a folder outside
        os.symlink(Path(self.root) / "d", Path(self.root) / "linked-in")  # a link to a folder INSIDE the root: refused as well
        os.symlink(self.out / "d" / "f.txt", Path(self.root) / "d" / "flink")
        os.mkfifo(Path(self.root) / "d" / "fifo")

    def p(self, *names):
        return os.path.join(self.root, *names)

    def test_twin_plain_paths_work(self):
        self.assertEqual(fsafe.read_head(self.p("d", "f.txt"), 100, self.root)[0], "inside\n")
        self.assertEqual(fsafe.read_tail(self.p("d", "sub", "g.txt"), 100, self.root)[0], "deeper\n")
        self.assertEqual([n for n, _st in fsafe.scan(self.p("d"), self.root)], ["f.txt", "fifo", "flink", "sub"])
        self.assertTrue(fsafe.is_folder(self.p("d", "sub"), self.root))
        self.assertTrue(fsafe.is_regular(self.p("d", "f.txt"), self.root))
        self.assertEqual(sorted(fsafe.regular_files(self.p("d"), self.root)), ["f.txt", "sub/g.txt"])
        self.assertTrue(stat.S_ISLNK(fsafe.lstat(self.p("d", "flink"), self.root).st_mode))
        self.assertEqual(fsafe.readlink(self.p("d", "flink"), self.root), str(self.out / "d" / "f.txt"))
        self.assertEqual(fsafe.read_head(self.p("d", "f.txt"), 100)[0], "inside\n")  # no root given: the folder of the file is the root

    def test_a_link_at_the_end_is_refused(self):
        self.assertRaises(OSError, fsafe.read_head, self.p("d", "flink"), 100, self.root)
        self.assertRaises(OSError, fsafe.read_head, self.p("d", "flink"), 100)
        self.assertRaises(OSError, fsafe.scan, self.p("linked"), self.root)
        self.assertFalse(fsafe.is_folder(self.p("linked"), self.root))
        self.assertFalse(fsafe.is_regular(self.p("d", "flink"), self.root))

    def test_a_link_in_the_middle_is_refused(self):
        for name in ("linked", "linked-in"):
            with self.subTest(link=name):
                self.assertRaises(OSError, fsafe.read_head, self.p(name, "f.txt"), 100, self.root)
                self.assertRaises(OSError, fsafe.scan, self.p(name), self.root)
                self.assertRaises(OSError, fsafe.lstat, self.p(name, "f.txt"), self.root)
                self.assertRaises(OSError, fsafe.readlink, self.p(name, "f.txt"), self.root)
                self.assertRaises(OSError, fsafe.regular_files, self.p(name), self.root)
                self.assertFalse(fsafe.is_regular(self.p(name, "f.txt"), self.root))

    def test_a_path_that_leaves_the_root_is_refused(self):
        for path in (str(self.out / "d" / "f.txt"), self.p("..", "outside", "d", "f.txt"), self.p("d", "..", "..", "outside", "d", "f.txt"), "/etc/passwd"):
            with self.subTest(path=path):
                self.assertRaises(fsafe.OutsideRoot, fsafe.read_head, path, 100, self.root)
                self.assertRaises(fsafe.OutsideRoot, fsafe.lstat, path, self.root)
                self.assertFalse(fsafe.contains(self.root, path))
        self.assertTrue(fsafe.contains(self.root, self.p("d", "..", "d", "f.txt")))  # twin: a detour that stays inside is fine

    def test_a_bad_name_is_an_oserror(self):
        self.assertRaises(OSError, fsafe.read_head, self.p("d", "f\x00.txt"), 100, self.root)
        self.assertFalse(fsafe.is_regular(self.p("d", "f\x00.txt"), self.root))

    def test_a_fifo_is_refused_and_does_not_hang(self):
        done = threading.Event()
        errors = []

        def run():
            try:
                fsafe.read_head(self.p("d", "fifo"), 100, self.root)
            except OSError as e:
                errors.append(e)
            done.set()

        threading.Thread(target=run, daemon=True).start()
        finished = done.wait(3)
        if not finished:
            release(self.p("d", "fifo"))
        self.assertTrue(finished, "read_head hangs on a FIFO")
        self.assertEqual(len(errors), 1)
        self.assertFalse(fsafe.is_regular(self.p("d", "fifo"), self.root))

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "the leak check counts descriptors in /proc")
    def test_no_descriptor_is_left_open(self):
        before = len(os.listdir("/proc/self/fd"))
        for _ in range(50):
            for call in (lambda: fsafe.read_head(self.p("d", "f.txt"), 10, self.root), lambda: fsafe.read_head(self.p("linked", "f.txt"), 10, self.root),
                         lambda: fsafe.scan(self.p("d"), self.root), lambda: fsafe.scan(self.p("linked"), self.root),
                         lambda: fsafe.lstat(self.p("d", "f.txt"), self.root), lambda: fsafe.read_head(self.p("d", "fifo"), 10, self.root),
                         lambda: fsafe.regular_files(self.p("d"), self.root)):
                try:
                    call()
                except OSError:
                    pass
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)


if __name__ == "__main__":
    unittest.main()

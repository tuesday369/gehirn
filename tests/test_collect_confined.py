# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings M-1 and N4 of the T2 review: nothing outside `--root` is read, not even through a linked layout folder; every open refuses a link.

WHAT: (1) a layout folder that is a LINK to a folder outside the root (plans, rules, boards, tasks, tasks/<state>, repos, the refs of a repo) gives
  nothing to either collector, while the same files in real folders do arrive (twin); (2) the wall collector opens a file without following a
  link and without hanging on a FIFO.
WHY SO: `O_NOFOLLOW` protects only the LAST path component. `root/plans -> /elsewhere` was walked into by a plain `open(root/plans/PLAN-x.md)`. The
  claim "a path that resolves outside root is never opened" (collect.py head) needs a test that plants a canary behind every such door.
USAGE: python3 -m unittest tests.test_collect_confined
PITFALLS: the FIFO tests run the read in a thread with a timeout, because the failure they look for is a hang; the thread is released at the end.
"""
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from gehirn import collect, collect_wall

CANARY = "OUTSIDE-CANARY-T2-FIX"
SHA = "0123456789abcdef0123456789abcdef01234567"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build_layout(base):
    """A root-shaped tree under `base` whose every text carries the canary (the layout the collectors read)."""
    put(base / "RULES.md", "# centre %s\n" % CANARY)
    put(base / "plans" / "PLAN-out.md", "# PLAN-out\n%s\n" % CANARY)
    put(base / "rules" / "leak.md", "# leak\n%s\n" % CANARY)
    for name in ("today.md", "needs-you.md"):
        put(base / "boards" / name, "# Board\n\n1. %s\n" % CANARY)
    put(base / "boards" / "log.md", "# Log\n- 2030-01-01 10:00 %s\n" % CANARY)
    put(base / "boards" / "countdown.md", "Target: 2030-01-01 10:00\n\n| Item | Task |\n|---|---|\n| %s | evil |\n" % CANARY)
    put(base / "tasks" / "running" / "evil" / "TASK.md", "# %s\n" % CANARY)
    put(base / "tasks" / "running" / "evil" / "STATUS.md", "a\nb\n%s\nc\nd\n" % CANARY)
    git = base / "repos" / "r1" / ".git"
    put(git / "HEAD", "ref: refs/heads/main\n")
    (git / "objects").mkdir(parents=True)
    put(git / "refs" / "heads" / "main", SHA + "\n")
    put(git / "refs" / "heads" / "other", SHA + "\n")
    put(git / "worktrees" / "wt1" / "gitdir", "x\n")
    return base


def release(fifo):
    """Open the write end of a FIFO so that a thread blocked in open() for reading ends (a failing test must not leave the process hanging)."""
    try:
        os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
    except OSError:
        pass


def everything(root):
    return repr(collect.collect(root)) + repr(collect_wall.collect(root))


class TestLinkedLayoutFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-confined-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.outside = build_layout(self.tmp / "outside")
        self.root = self.tmp / "root"
        self.root.mkdir()

    def test_twin_real_folders_do_arrive(self):
        """The canary arrives when the folders are REAL: the tests below would otherwise pass on an empty collector."""
        build_layout(self.root)
        text = everything(self.root)
        self.assertGreaterEqual(text.count(CANARY), 6, text[:300])
        repo = [r for r in collect.collect(self.root)["repos"] if r["name"] == "r1"][0]
        self.assertEqual((repo["zweige"], repo["worktrees"], repo["commit"]), (2, 2, SHA[:8]))

    def test_linked_layout_folder_gives_nothing(self):
        for name in ("plans", "rules", "boards", "tasks", "repos"):
            with self.subTest(linked=name):
                shutil.rmtree(self.root)
                self.root.mkdir()
                os.symlink(self.outside / name, self.root / name)
                text = everything(self.root)
                self.assertNotIn(CANARY, text)
                self.assertNotIn("r1", text)  # not even a repo name from behind the link
                self.assertNotIn("evil", text)
                self.assertNotIn("PLAN-out", text)

    def test_linked_state_folder_and_task_folder_give_nothing(self):
        (self.root / "tasks").mkdir()
        os.symlink(self.outside / "tasks" / "running", self.root / "tasks" / "running")
        self.assertNotIn(CANARY, everything(self.root))
        (self.root / "tasks" / "running").unlink()
        (self.root / "tasks" / "running").mkdir()
        os.symlink(self.outside / "tasks" / "running" / "evil", self.root / "tasks" / "running" / "evil")
        self.assertNotIn(CANARY, everything(self.root))
        # a link in place of a task folder is no task at all, not even an empty row carrying the name from behind the link
        self.assertNotIn("evil", repr(collect_wall.collect(self.root)))
        self.assertNotIn("evil", repr(collect.collect(self.root)))

    def test_linked_parts_inside_a_repo_give_nothing(self):
        for name in ("refs", "worktrees"):
            with self.subTest(linked=name):
                shutil.rmtree(self.root)
                (self.root / "repos" / "r1" / ".git").mkdir(parents=True)
                put(self.root / "repos" / "r1" / ".git" / "HEAD", "ref: refs/heads/main\n")
                (self.root / "repos" / "r1" / ".git" / "objects").mkdir()
                os.symlink(self.outside / "repos" / "r1" / ".git" / name, self.root / "repos" / "r1" / ".git" / name)
                repo = [r for r in collect.collect(self.root)["repos"] if r["name"] == "r1"][0]
                self.assertEqual((repo["zweige"], repo["worktrees"], repo["commit"]), (0, 1, None))

    def test_linked_git_folder_in_a_repo_gives_nothing(self):
        (self.root / "repos" / "r2").mkdir(parents=True)
        os.symlink(self.outside / "repos" / "r1" / ".git", self.root / "repos" / "r2" / ".git")
        self.assertEqual(collect.collect(self.root)["repos"], [])


class TestOpenWithoutFollowing(unittest.TestCase):
    """N4: the wall collector used `isfile` / `islink` and then a plain `open()` (a race, and a FIFO hangs)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-nofollow-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        put(self.tmp / "real.md", "line one\n" + CANARY + "\n")
        os.symlink(self.tmp / "real.md", self.tmp / "link.md")

    def test_twin_a_real_file_is_read(self):
        self.assertEqual(collect_wall.read_head(str(self.tmp / "real.md"), 100), ("line one\n" + CANARY + "\n", True))
        self.assertEqual(collect_wall.read_tail(str(self.tmp / "real.md"), 100), ("line one\n" + CANARY + "\n", True))

    def test_a_link_is_refused_at_the_open(self):
        for read in (collect_wall.read_head, collect_wall.read_tail):
            with self.subTest(read=read.__name__):
                with self.assertRaises(OSError):
                    read(str(self.tmp / "link.md"), 100)

    def _hangs(self, call):
        done = threading.Event()

        def run():
            try:
                call()
            except OSError:
                pass
            done.set()

        threading.Thread(target=run, daemon=True).start()
        finished = done.wait(3)
        if not finished:
            release(self.tmp / "fifo")
        return not finished

    def test_a_fifo_does_not_hang_the_wall_collector(self):
        os.mkfifo(self.tmp / "fifo")
        self.assertFalse(self._hangs(lambda: collect_wall.read_head(str(self.tmp / "fifo"), 100)))
        self.assertFalse(self._hangs(lambda: collect_wall.read_tail(str(self.tmp / "fifo"), 100)))

    def test_a_fifo_as_status_file_marks_the_entry_and_does_not_hang(self):
        folder = self.tmp / "task"
        folder.mkdir()
        put(folder / "TASK.md", "# a task\n")
        os.mkfifo(folder / "STATUS.md")
        result = []
        done = threading.Event()

        def run():
            result.append(collect_wall.read_task("running", "task", str(folder)))
            done.set()

        threading.Thread(target=run, daemon=True).start()
        finished = done.wait(3)
        if not finished:
            release(folder / "STATUS.md")
        self.assertTrue(finished, "read_task hangs on a FIFO named STATUS.md")
        self.assertIsNone(result[0]["status_kontext"])


if __name__ == "__main__":
    unittest.main()

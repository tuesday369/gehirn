# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the collector contract: everything comes from `root`, nothing outside it is read, nothing is changed.

WHAT: (1) the repo points come from git folders under root/repos; (2) a run of `collect` opens, lists and starts nothing outside the root folder
  (an audit hook records every file open, directory listing and process start while it runs; links that point outside are not followed);
  (3) a run changes no file: mtime and sha-256 of every file and the target of every link are the same before and after.
WHY SO: the viewer is read-only by construction, and the invented demo and a real folder take the same path. A test that wants an absence has a
  twin that wants the presence: the run did read the files inside the root.
USAGE: python3 -m unittest tests.test_collect_root
PITFALLS: an audit hook cannot be removed, so it records only while a test switches it on.
"""
import hashlib
import os
import shutil
import sys
import sysconfig
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gehirn import collect, collect_wall
from tests import test_graph_core as tg

RECORD = {"on": False, "events": []}


def _where(fd):
    """The folder a file descriptor stands for (Linux: /proc), so a listing through a handle is recorded with its real place."""
    return os.readlink("/proc/self/fd/%d" % fd)


_real_open = os.open


def _spy_open(path, flags, mode=0o777, *, dir_fd=None):
    """`os.open` with a directory handle names only the last component; the audit event cannot say where. Record the real place."""
    if RECORD["on"] and dir_fd is not None:
        RECORD["events"].append(("open", os.path.join(_where(dir_fd), os.fsdecode(path))))
    return _real_open(path, flags, mode, dir_fd=dir_fd)


def _hook(event, args):
    if not RECORD["on"]:
        return
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        if os.path.isabs(os.fsdecode(args[0])):  # a relative name is an open below a directory handle: `_spy_open` records it with its place
            RECORD["events"].append((event, os.fsdecode(args[0])))
    elif event in ("os.listdir", "os.scandir") and args and args[0] is not None:
        RECORD["events"].append((event, os.fsdecode(args[0]) if not isinstance(args[0], int) else _where(args[0])))
    elif event in ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.fork"):
        RECORD["events"].append((event, ""))


sys.addaudithook(_hook)


def fingerprint(base):
    out = {}
    for folder, dirs, files in os.walk(base):
        for name in files + dirs:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            if os.path.islink(path):
                content = os.readlink(path)
            elif os.path.isfile(path):
                content = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            else:
                content = ""
            out[path] = (st.st_mtime_ns, st.st_size, content)
    return out


class TestCollectNew(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-root-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = tg.make_root(self.tmp / "root")

    def test_repos_come_from_git_folders_under_root(self):
        (self.root / "repos" / "notes").mkdir()  # a folder that is no git folder
        (self.root / "repos" / "notes" / "readme.txt").write_text("x", encoding="utf-8")
        os.symlink(self.root / "repos" / "alder", self.root / "repos" / "linked")  # a link to a git folder: not followed
        raw = collect.collect(self.root)
        self.assertEqual(raw["repos"], [{"name": "alder", "worktrees": 3, "zweige": 2, "commit": tg.REPO_SHA[:8]},
                                        {"name": "alder-main", "worktrees": 1, "zweige": 1, "commit": tg.REPO_SHA[:8]}])
        self.assertEqual(raw["teilfehler"], [])
        # the repo points of the graph are exactly these
        from gehirn import graph
        snap = graph.build(raw, tg.topics(), tg.topic_of)
        self.assertEqual(sorted(p["name"] for p in snap["punkte"].values() if p["sorte"] == "g"), ["alder", "alder-main"])

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "the places of directory handles are read from /proc")
    def test_collect_never_reads_outside_root(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "SENTINEL.txt").write_text("OUTSIDE-SENTINEL\n", encoding="utf-8")
        (outside / "SENTINEL-DIR").mkdir()
        # links inside the root that point at things outside it: none of them may be followed
        os.symlink(outside / "SENTINEL.txt", self.root / "plans" / "PLAN-out.md")
        os.symlink(outside / "SENTINEL.txt", self.root / "rules" / "out.md")
        os.symlink(outside / "SENTINEL-DIR", self.root / "tasks" / "ready" / "out-folder")
        (self.root / "boards" / "needs-you.md").unlink()
        os.symlink(outside / "SENTINEL.txt", self.root / "boards" / "needs-you.md")
        (self.root / "tasks" / "running" / "linked-task").mkdir()
        os.symlink(outside / "SENTINEL.txt", self.root / "tasks" / "running" / "linked-task" / "STATUS.md")
        allowed = [os.path.realpath(self.root)] + sorted({sysconfig.get_paths()[k] for k in ("stdlib", "platstdlib", "purelib", "platlib")}
                                                         | {sys.prefix, sys.base_prefix, sys.exec_prefix})
        RECORD["events"].clear()
        RECORD["on"] = True
        try:
            with mock.patch.object(os, "open", _spy_open):
                raw = collect.collect(self.root)
                wall_raw = collect_wall.collect(self.root)
        finally:
            RECORD["on"] = False
        events = list(RECORD["events"])
        inside = [e for e in events if e[1].startswith(os.path.realpath(self.root)) or e[1].startswith(str(self.root))]
        self.assertGreater(len(inside), 30, events[:5])  # twin: the run did read the files inside the root
        stray = [e for e in events if not any(os.path.realpath(e[1]).startswith(a) for a in allowed) and not e[1].startswith(str(self.root))]
        self.assertEqual(stray, [], stray[:5])
        processes = [e for e in events if e[0] not in ("open", "os.listdir", "os.scandir")]
        self.assertEqual(processes, [])  # no process is started
        self.assertNotIn("OUTSIDE-SENTINEL", repr(raw))
        self.assertNotIn("OUTSIDE-SENTINEL", repr(wall_raw))
        self.assertIn("PLAN-alpha", repr(raw))  # twin: what IS inside arrives

    def test_collect_leaves_every_file_unchanged(self):
        before = fingerprint(self.root)
        self.assertGreater(len(before), 30)
        raw = collect.collect(self.root)
        wall_raw = collect_wall.collect(self.root)
        self.assertEqual(fingerprint(self.root), before)  # mtime, size and sha-256 of every file, target of every link, same before and after
        self.assertEqual(len(raw["plaene"]), 3)  # twin: the collectors did read
        self.assertGreaterEqual(len(wall_raw["auftraege"]), 7)

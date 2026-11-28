# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the repo reader: git folders under repos/ are read as plain files, without a git process.

WHAT: a standard repository (branches, worktrees, current branch, short commit), a bare repository, a folder that is no repository, a missing
  folder, and a `.git` file that points outside the root. The numbers come from files only.
WHY SO: the collector must run anywhere and read nothing but the root; a pointer out of the root is not followed.
USAGE: python3 -m unittest tests.test_collect_extras
PITFALLS: none known.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from gehirn import collect


class TestExtras(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-repos-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "root"
        (self.root / "repos").mkdir(parents=True)

    def std_repo(self, name, branch, commit, worktrees=()):
        repo = self.root / "repos" / name
        (repo / ".git" / "refs" / "heads").mkdir(parents=True)
        (repo / ".git" / "HEAD").write_text("ref: refs/heads/" + branch + "\n", encoding="utf-8")
        (repo / ".git" / "refs" / "heads" / branch).write_text(commit + "\n", encoding="utf-8")
        for w in worktrees:
            (repo / ".git" / "worktrees" / w).mkdir(parents=True)
        return repo

    def bare_repo(self, name, branch, commit):
        bare = self.root / "repos" / name
        (bare / "objects").mkdir(parents=True)
        (bare / "refs" / "heads" / Path(branch).parent).mkdir(parents=True, exist_ok=True)
        (bare / "HEAD").write_text("ref: refs/heads/" + branch + "\n", encoding="utf-8")
        (bare / "refs" / "heads" / branch).write_text(commit + "\n", encoding="utf-8")
        return bare

    def test_sammler_repositories_erfassen_lokal(self):
        self.std_repo("alder", "main", "aaaaaaaa11112222", worktrees=("wt-one", "wt-two"))
        self.std_repo("birch", "master", "bbbbbbbb11112222")
        self.bare_repo("danube.git", "build/ready", "cccccccc11112222")
        repos = collect.read_repos(str(self.root))
        self.assertEqual([r["name"] for r in repos], ["alder", "birch", "danube.git"])
        by_name = {r["name"]: r for r in repos}
        self.assertEqual(by_name["alder"], {"name": "alder", "worktrees": 3, "zweige": 1, "commit": "aaaaaaaa"})  # the main checkout counts, plus two
        self.assertEqual(by_name["birch"]["commit"], "bbbbbbbb")
        self.assertEqual(by_name["danube.git"], {"name": "danube.git", "worktrees": 0, "zweige": 1, "commit": "cccccccc"})  # a bare repository has no checkout
        info = collect.git_info(str(self.root), str(self.root / "repos" / "danube.git"))
        self.assertTrue(info["bare"])
        self.assertIn("build/ready", info["branches"])
        self.assertEqual(collect.git_info(str(self.root), str(self.root / "repos" / "birch"))["branch"], "master")

    def test_sammler_repositories_erfassen_mock(self):
        self.std_repo("alder", "main", "abcdef1234567890")
        (self.root / "repos" / "notes").mkdir()  # a folder that is no repository
        (self.root / "repos" / "notes" / "readme.txt").write_text("x", encoding="utf-8")
        (self.root / "repos" / ".hidden").mkdir()
        os.symlink(self.root / "repos" / "alder", self.root / "repos" / "linked")  # a link to a folder is not followed
        outside = self.tmp / "outside-git"
        (outside / "refs" / "heads").mkdir(parents=True)
        (outside / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (outside / "refs" / "heads" / "main").write_text("1234567890abcdef\n", encoding="utf-8")
        pointer = self.root / "repos" / "pointer"
        pointer.mkdir()
        (pointer / ".git").write_text("gitdir: " + str(outside) + "\n", encoding="utf-8")  # points out of the root: not followed
        repos = collect.read_repos(str(self.root))
        self.assertEqual(repos, [{"name": "alder", "worktrees": 1, "zweige": 1, "commit": "abcdef12"}])
        self.assertIsNone(collect.git_info(str(self.root), str(pointer)))
        self.assertEqual(collect.read_repos(str(self.tmp / "no-such-root")), [])  # a missing root gives nothing, no crash

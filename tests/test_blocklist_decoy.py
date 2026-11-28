# SPDX-License-Identifier: AGPL-3.0-or-later
"""Decoy tests of the private block list check: without a list it says "not checked", with a list it finds a word, and it never prints the word.

WHAT: tools/blocklist_scan.py compares five source files with a word list that lives OUTSIDE the repository (GEHIRN_BLOCKLIST). A clone has no
      such list. These tests run the tool in a child process with an INVENTED list in a temporary folder and prove: (1) no list, an empty list
      or an unreadable source file -> exit 2 "not checked", never "clean"; (2) a list whose word is in no file -> exit 0, all files clean;
      (3) a list whose word is in every file -> exit 1, every file named with its number, and the output does not contain the word;
      (4) a word planted into ONE file of a copy -> exit 1 and only that file is named. They also test the reader (`load_blocklist`) and the
      counter (`count_hits`) with made-up words.
WHY SO: the real list stays private, so the claim "the check still bites when the maintainer runs it" needs its own evidence; this invented
        list is that evidence and carries no real name. The decoy word of (3) is the licence marker that heads every source file, so it is
        present in all checked files without touching them. The check is a tool and not a test on purpose, see tests/support_blocklist.py.
USAGE:  python3 -m unittest tests.test_blocklist_decoy
PITFALLS: the child process gets the environment of this run MINUS GEHIRN_BLOCKLIST, so a real list set by the maintainer cannot change the
          outcome here. The word of a finding must stay out of the output, otherwise a public log could carry it.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import support_blocklist

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "blocklist_scan.py"
FILES = ("gehirn/graph.py", "gehirn/boards.py", "gehirn/collect.py", "gehirn/collect_wall.py", "gehirn/card.py", "gehirn/demo.py", "gehirn/static/gehirn.js",
         "gehirn/static/plan-panel.js")
IN_NO_FILE = "zyxqwdecoy"  # invented: occurs nowhere in the repository
IN_EVERY_FILE = "spdx-license-identifier"  # the licence marker in the first line of every checked file


def write_list(folder, *lines):
    path = Path(folder) / "words.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run_tool(list_path=None, root=None):
    """Run the tool in a child process; it sees GEHIRN_BLOCKLIST only if `list_path` is given. Returns (exit code, all output)."""
    env = {k: v for k, v in os.environ.items() if k != "GEHIRN_BLOCKLIST"}
    if list_path is not None:
        env["GEHIRN_BLOCKLIST"] = str(list_path)
    command = [sys.executable, str(TOOL)] + (["--root", str(root)] if root else [])
    done = subprocess.run(command, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout + done.stderr


class TestReaderAndCounter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gehirn-decoy-")
        self.addCleanup(self.tmp.cleanup)

    def test_reader_lowercases_and_ignores_comments_blank_lines_and_short_words(self):
        path = write_list(self.tmp.name, "# a comment", "", "ZyxQwDecoy", "  PlughDecoy  ", "ab")
        self.assertEqual(support_blocklist.load_blocklist({"GEHIRN_BLOCKLIST": str(path)}), {"zyxqwdecoy", "plughdecoy"})

    def test_reader_joins_several_files_and_skips_an_unreadable_one(self):
        first = write_list(self.tmp.name, "zyxqwdecoy")
        second = Path(self.tmp.name) / "more.txt"
        second.write_text("plughdecoy\n", encoding="utf-8")
        missing = Path(self.tmp.name) / "missing.txt"
        value = os.pathsep.join([str(first), str(missing), str(second)])
        self.assertEqual(support_blocklist.load_blocklist({"GEHIRN_BLOCKLIST": value}), {"zyxqwdecoy", "plughdecoy"})

    def test_reader_without_the_variable_gives_an_empty_list(self):
        self.assertEqual(support_blocklist.load_blocklist({}), set())
        self.assertEqual(support_blocklist.load_blocklist({"GEHIRN_BLOCKLIST": ""}), set())

    def test_counter_counts_different_words_not_occurrences(self):
        words = {"zyxqwdecoy", "plughdecoy", "xyzzydecoy"}
        self.assertEqual(support_blocklist.count_hits("ZyxQwDecoy zyxqwdecoy and PlughDecoy", words), 2)  # twin: it can count
        self.assertEqual(support_blocklist.count_hits("nothing listed here", words), 0)


class TestTheToolWithAnInventedList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="gehirn-decoy-")
        self.addCleanup(self.tmp.cleanup)

    def test_without_a_list_it_says_not_checked(self):
        code, out = run_tool()
        self.assertEqual(code, 2, out)
        self.assertIn("not checked", out)
        self.assertIn(support_blocklist.NOT_CHECKED_REASON, out)
        self.assertNotIn("clean", out)

    def test_with_an_empty_list_it_says_not_checked(self):
        for path in (write_list(self.tmp.name, "# only a comment", "ab"), Path(self.tmp.name) / "missing.txt"):
            code, out = run_tool(path)
            self.assertEqual(code, 2, (path, out))
            self.assertIn("not checked", out)

    def test_a_source_file_that_cannot_be_read_is_not_checked_and_not_clean(self):
        path = write_list(self.tmp.name, IN_NO_FILE)
        empty_root = Path(self.tmp.name) / "empty"
        empty_root.mkdir()
        code, out = run_tool(path, empty_root)
        self.assertEqual(code, 2, out)
        self.assertIn("not checked", out)
        self.assertNotIn("clean", out)

    def test_with_a_list_that_matches_nothing_every_file_is_clean(self):
        code, out = run_tool(write_list(self.tmp.name, IN_NO_FILE))
        self.assertEqual(code, 0, out)
        self.assertIn("block list: %d of %d files clean" % (len(FILES), len(FILES)), out)
        self.assertNotIn("found", out)  # twin of the test below: here nothing is found

    def test_with_a_list_that_matches_every_file_each_file_is_named_and_the_word_is_not_printed(self):
        code, out = run_tool(write_list(self.tmp.name, IN_EVERY_FILE))
        self.assertEqual(code, 1, out)
        for rel in FILES:
            self.assertIn("found: %s contains 1 listed word(s)" % rel, out)
        self.assertIn("block list: %d of %d files contain a listed word" % (len(FILES), len(FILES)), out)
        self.assertNotIn(IN_EVERY_FILE, out.casefold())  # the word itself is not

    def test_a_word_planted_into_one_file_names_only_that_file(self):
        root = Path(self.tmp.name) / "copy"
        for rel in FILES:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, root / rel)
        target = root / "gehirn/collect.py"
        target.write_text(target.read_text(encoding="utf-8") + "\n# a note about " + IN_NO_FILE + "\n", encoding="utf-8")
        code, out = run_tool(write_list(self.tmp.name, IN_NO_FILE), root)
        self.assertEqual(code, 1, out)
        self.assertIn("found: gehirn/collect.py contains 1 listed word(s)", out)
        self.assertEqual(out.count("found:"), 1, out)  # the other files are not accused
        self.assertNotIn(IN_NO_FILE, out.casefold())


if __name__ == "__main__":
    unittest.main()

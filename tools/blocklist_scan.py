#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Compare the viewer's source files with a private word list that lives outside the repository.

WHAT: reads the list named by the environment variable GEHIRN_BLOCKLIST (one word per line, see tests/support_blocklist.py) and looks for every
      word, ignoring case, in the files of FILES (the graph, the boards, the two collectors, the plan card, the demo generator and the two browser scripts). Per file it prints how
      many different listed words occur, never a word. Exit 0: every file clean. Exit 1: at least one listed word occurs. Exit 2: not
      checked (no list, an empty list, or a file that cannot be read).
WHY SO: the maintainer keeps names out of the public tree, so the names live in a private file and the code only knows how to read it. This was
        a pair of tests that skipped themselves on a clone without the list; a skipped test is not a pass, and a clone has no list. As a
        tool the answer for a clone is an honest "not checked" and the test suite needs no list at all. tests/test_blocklist_decoy.py runs
        this tool with an invented list, so that "a listed word is found, the file and a number are named, the word is not printed" is
        proved without any real name.
USAGE:  GEHIRN_BLOCKLIST=/absolute/path/words.txt python3 tools/blocklist_scan.py [--root DIR]
        --root names another source tree to read (the tests use it); the default is this repository.
PITFALLS: the output must stay free of list words (logs may be public): only paths and numbers are printed. A missing or unreadable file is
          "not checked", never "clean". Case-insensitive substring match, so a word inside a longer word counts.
"""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from tests import support_blocklist  # noqa: E402

FILES = ("gehirn/graph.py", "gehirn/boards.py", "gehirn/collect.py", "gehirn/collect_wall.py", "gehirn/card.py", "gehirn/demo.py", "gehirn/static/gehirn.js",
         "gehirn/static/plan-panel.js")


def scan(root, words):
    """[(relative path, number of different listed words in the file)] for every file of FILES; OSError when a file cannot be read."""
    rows = []
    for rel in FILES:
        text = (Path(root) / rel).read_text(encoding="utf-8")
        rows.append((rel, support_blocklist.count_hits(text, words)))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=str(REPO), help="source tree to read (default: this repository)")
    args = parser.parse_args(argv)
    words = support_blocklist.load_blocklist()
    if not words:
        print("not checked: " + support_blocklist.NOT_CHECKED_REASON)
        return 2
    try:
        rows = scan(args.root, words)
    except (OSError, UnicodeDecodeError) as exc:
        print("not checked: a source file cannot be read (%s)" % type(exc).__name__)
        return 2
    dirty = [(rel, count) for rel, count in rows if count]
    for rel, count in dirty:
        print("found: %s contains %d listed word(s)" % (rel, count))
    if dirty:
        print("block list: %d of %d files contain a listed word" % (len(dirty), len(rows)))
        return 1
    print("block list: %d of %d files clean (%d list words)" % (len(rows), len(rows), len(words)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

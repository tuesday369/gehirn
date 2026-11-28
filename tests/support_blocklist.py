# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared helper of the block list check: the words are read at run time from files OUTSIDE the repository.

WHAT: `load_blocklist()` reads the files named in the environment variable GEHIRN_BLOCKLIST (separated like PATH) and returns the words as a
      lower-case set; `hits(text, words)` returns the sorted words found in a text; `count_hits(text, words)` returns only how many. All are
      pure and invented-word safe: the self-test of the detector uses a made-up word. tools/blocklist_scan.py and the detector test use them.
WHY SO: a test that carries real names (even split into pieces) puts them into the public tree. The words live in a private file; the code only
        knows how to read it. The comparison itself is a TOOL (tools/blocklist_scan.py) and not a test: a test would have to be skipped on
        a clone that has no list, and a skipped test is not a pass. The tool says "not checked" (exit 2) instead, and the suite needs no list.
        tests/test_blocklist_decoy.py proves with an invented list that the tool finds a listed word, names the file and a number, and never
        prints the word.
USAGE:  GEHIRN_BLOCKLIST=/absolute/path/words.txt python3 tools/blocklist_scan.py
        (give an absolute path; the shell expands a leading ~ in an unquoted assignment, the helper does not read the home folder itself)
        File format: one word per line, lines starting with `#` and words shorter than 3 characters are ignored.
PITFALLS: a finding reports the file and the NUMBER of hits, never the word itself (logs and CI output may be public). Compare `count_hits(...)`
          with 0; an assertion on `hits(...)` would print the word in its failure message.
"""
import os

NOT_CHECKED_REASON = "GEHIRN_BLOCKLIST is not set or names no readable word list; the check against the private block list was not run"


def load_blocklist(environ=None):
    environ = os.environ if environ is None else environ
    words = set()
    for path in filter(None, environ.get("GEHIRN_BLOCKLIST", "").split(os.pathsep)):
        try:
            with open(path, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip().casefold()
            if len(line) >= 3 and not line.startswith("#"):
                words.add(line)
    return words


def hits(text, words):
    low = text.casefold()
    return sorted(w for w in words if w in low)


def count_hits(text, words):
    """How many listed words occur in the text. Use this in anything that gets printed: the number is safe, the words are not."""
    return len(hits(text, words))

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run the documented cases of the redaction and fail when the documentation and the code disagree.

WHAT: reads docs/evidence/redaction-cases.tsv (invented samples; `hidden` = the redaction must remove the named text, `shown` = it is a
      known gap and the text must survive) and runs each sample through gehirn.redact.redact_free.
WHY SO: SECURITY.md lists what the redaction does not recognise. A list like that goes stale in the good direction too: when a gap is
        closed, the sentence "this is not hidden" becomes false. Here both directions turn the check red, so the list is either true
        or the build tells you which row to move.
USAGE:  python3 tools/redaction_cases.py [--file CASES.tsv]      exit 0 only when every row behaves as documented
PITFALLS: it measures `redact_free`, the function used for free text (plans, task files, boards). The wall uses a cell-exact variant
          for its own tables; the cases do not cover it.
"""
import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT = REPO / "docs" / "evidence" / "redaction-cases.tsv"


def decode(text):
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    return text.replace("\\n", "\n")


def load(path):
    rows = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#") or line.startswith("expected\t"):
            continue
        parts = line.split("\t")
        if len(parts) != 4 or parts[0] not in ("hidden", "shown"):
            raise ValueError("%s:%d: expected 4 tab-separated columns starting with hidden or shown" % (path, number))
        rows.append((number, parts[0], decode(parts[1]), parts[2], decode(parts[3])))
    return rows


def run(path):
    sys.path.insert(0, str(REPO))
    from gehirn.redact import redact_free
    results = []
    for number, expected, text, kind, sample in load(path):
        if text not in sample:
            results.append((number, kind, "the named text is not in the sample (the row tests nothing)"))
            continue
        survives = text in redact_free(sample)
        if survives != (expected == "shown"):
            results.append((number, kind, "documented as %s but the redaction %s it" % (expected, "left" if survives else "removed")))
        else:
            results.append((number, kind, None))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--file", default=str(DEFAULT))
    args = ap.parse_args(argv)
    results = run(args.file)
    wrong = [r for r in results if r[2]]
    for number, kind, problem in wrong:
        print("PROBLEM line %d (%s): %s" % (number, kind, problem))
    print("redaction cases: %d of %d behave as documented" % (len(results) - len(wrong), len(results)))
    return 1 if wrong or not results else 0


if __name__ == "__main__":
    sys.exit(main())

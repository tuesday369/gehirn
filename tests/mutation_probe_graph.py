# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the graph side: break the code one defect at a time; the tests must turn red for each.

WHAT: a test that was never red proves nothing. Each mutant below is ONE realistic defect of the collector, the graph, the boards or the graph
  script: a path that leaves the root folder, a link that is followed, a write, a process, a missing redaction, a cut before the redaction, a
  weakened limit, an HTML sink in the script, a lost template argument. For each one the probe makes a throw-away copy of the repository, applies ONLY
  that substitution, runs the graph tests there and requires a failure. A baseline run of the unmutated copy must be green first.
  For every mutant the probe counts the hits of the replaced text BEFORE (must be exactly 1) and AFTER (must be 0, or the new text must stand
  exactly as often as planned) and checks that the file really changed. A mutant that changes nothing is reported as "no effect" and fails the run.
WHY SO: exact string substitution in a copy, nothing to install, the repository itself is never written to. The probe tests itself first: a
  planted mutant whose anchor text does not exist must be refused as "no effect".
USAGE: python3 tests/mutation_probe_graph.py [--jobs 4] [--only id1,id2] [--list]      (from the repository root; about 15 s per mutant)
PITFALLS: every `old` text must occur EXACTLY ONCE in its file (else the run fails: the code moved and the mutant would test nothing). The tests it
  runs need the whole package (redaction, wall, server), so the probe belongs on the integrated repository. A mutant of a Python file that no longer
  compiles does not count as red.
"""
import argparse
import concurrent.futures
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COLLECT, COLLECT_WALL, GRAPH, BOARDS = "gehirn/collect.py", "gehirn/collect_wall.py", "gehirn/graph.py", "gehirn/boards.py"
FSAFE = "gehirn/fsafe.py"
JS = "gehirn/static/gehirn.js"
TEST_GLOBS = ("tests/test_graph_*.py", "tests/test_boards_*.py", "tests/test_collect*.py")

# id -> (description, [(file, old, new), ...])
MUTANTS = {
    "plans-folder-leaves-root": ("the plans folder is a path above the root", [(COLLECT, '"plans": "plans",', '"plans": "../outside",')]),
    "rules-folder-absolute": ("the rules folder is an absolute path", [(COLLECT, '"rules": "rules",', '"rules": "/etc",')]),
    "links-are-followed": ("files are opened without O_NOFOLLOW",
                           [(FSAFE, "flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC", "flags = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC")]),
    "collector-writes": ("the collector writes a cache file into the root", [(COLLECT, "    return clean(data)\n", '    open(os.path.join(root, ".cache"), "w").write("x")\n    return clean(data)\n')]),
    "collector-starts-process": ("the collector starts a process", [(COLLECT, "    return clean(data)\n", '    os.system("true")\n    return clean(data)\n')]),
    "folder-links-followed": ("a link to a folder counts as a folder", [(FSAFE, "        return stat.S_ISDIR(lstat(path, root).st_mode)", "        return stat.S_ISDIR(lstat(path, root).st_mode) or os.path.isdir(path)")]),
    "plan-allow-list-open": ("every .md file in plans/ is a plan",
                             [(COLLECT, 'PLAN_RE = re.compile(r"PLAN-[A-Za-z0-9][A-Za-z0-9._-]{0,100}\\.md", re.ASCII)',
                               'PLAN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}\\.md", re.ASCII)')]),
    "git-pointer-leaves-root": ("a .git pointer out of the root is followed", [(COLLECT, "    if not contains(root, git_dir):", "    if False:")]),
    "zero-width-class-differs": ("the collector's character class misses U+FEFF",
                                 [(COLLECT_WALL, "\\ufe00-\\ufe0f\\ufeff\\uffa0", "\\ufe00-\\ufe0f\\uffa0")]),
    "file-limit-belt-off": ("a file text over FILE_MAX is shown when the snapshot does not say it was cut",
                            [(BOARDS, "cut = bool(cut) or len(text) > FILE_MAX", "cut = bool(cut)")]),
    "wall-head-unconfined": ("the wall collector opens the head of a file without the root",
                             [(COLLECT_WALL, '    fd, _st = fsafe.open_regular(path, root)\n    with os.fdopen(fd, "rb") as f:\n        raw = f.read(maxbytes + 1)',
                               '    fd, _st = fsafe.open_regular(path, None)\n    with os.fdopen(fd, "rb") as f:\n        raw = f.read(maxbytes + 1)')]),
    "wall-tail-unconfined": ("the wall collector opens the tail of a file without the root",
                             [(COLLECT_WALL, '    fd, _st = fsafe.open_regular(path, root)\n    with os.fdopen(fd, "rb") as f:\n        size = f.seek',
                               '    fd, _st = fsafe.open_regular(path, None)\n    with os.fdopen(fd, "rb") as f:\n        size = f.seek')]),
    "excerpt-not-redacted": ("the excerpt of a line is not redacted", [(GRAPH, "    red = redact(line if context_line is None else context_line)", "    red = line")]),
    "cut-before-redaction": ("redact_then_truncate cuts first",
                             [(GRAPH, "    red = redact(raw)\n    if len(red) <= n:\n        return red\n    return red[:max(0, n - len(mark))] + mark",
                               "    if len(raw) <= n:\n        return redact(raw)\n    return redact(raw[:max(0, n - len(mark))]) + mark")]),
    "long-line-guard-off": ("an overlong line is redacted instead of refused", [(GRAPH, "    if not line or len(line) > LINE_MAX:", "    if not line:")]),
    "raw-window-back": ("an overlong line is windowed on raw text again",
                        [(GRAPH, '    if len(line) > LINE_MAX:\n        return "", 0, False, False',
                          "    if len(line) > LINE_MAX:\n        line, column = line[max(0, column - 800):column + 800], min(column, 800)")]),
    "point-names-not-redacted": ("the name of a point is not redacted", [(GRAPH, '"n": redact(p["name"]),', '"n": p["name"],')]),
    "stale-context-memory": ("the context memory serves another redaction function",
                             [(GRAPH, "key = (id(redact), hashlib.blake2b(", "key = (0, hashlib.blake2b("), (GRAPH, "hit[0] is redact", "True")]),
    "future-heartbeat-trusted": ("a heartbeat from far in the future is trusted", [(GRAPH, "        if m_age < -5:", "        if m_age < -5000:")]),
    "fresh-boundary-off": ("a heartbeat of exactly 30 minutes is no longer fresh", [(GRAPH, "    if age <= FRESH_MIN:", "    if age < FRESH_MIN:")]),
    "other-topic-gets-a-line": ("the catch-all topic is tied to every task", [(GRAPH, 'if sl in topic_ids and sl != "other":', "if sl in topic_ids:")]),
    "cut-margin-off": ("the safety margin at a cut end is gone", [(GRAPH, "    lo = CUT_MARGIN if front else 0", "    lo = 0")]),
    "point-id-carries-name": ("the point id carries the name", [(GRAPH, '    return sort + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]', "    return sort + key")]),
    "tree-values-not-redacted": ("a string of a JSON tree is not redacted", [(GRAPH, "return TOO_LONG_SHORT if len(x) > LINE_MAX else redact(x)", "return TOO_LONG_SHORT if len(x) > LINE_MAX else x")]),
    "data-json-angle-brackets": ("< > & are not escaped in the browser data",
                                 [(GRAPH, 'out = raw.replace("<", "\\\\u003c").replace(">", "\\\\u003e").replace("&", "\\\\u0026").encode("ascii")', 'out = raw.encode("ascii")')]),
    "library-pin-off": ("a changed library is served", [(BOARDS, "(STATIC[name] is not None and hashlib.sha256(raw).hexdigest() != STATIC[name])", "False")]),
    "cut-card-shown": ("a card cut at its end is shown", [(BOARDS, '    if card.get("gekuerzt"):', "    if False:")]),
    "cut-needs-list-shown": ("a needs-you list cut at its end is shown", [(BOARDS, '    if (snapshot["tafeln"].get("braucht") or {}).get("gekuerzt"):', "    if False:")]),
    "cut-file-text-shown": ("the text of a source cut at its end is shown", [(BOARDS, "        safe = t(lang, \"file.cut\") if cut else text", "        safe = text")]),
    "page-template-argument-lost": ("an argument of the page template is lost (the 500 on /gehirn)",
                                    [(BOARDS, "                 DATA_URL, FILE_URL, CARD_URL, legend, no_js,", "                 CARD_URL, legend, no_js,")]),
    "script-html-tooltip": ("the library's HTML tooltip is switched on", [(JS, ".nodeLabel(function () { return null; })", ".nodeLabel(function (p) { return p.n; })")]),
    "script-inner-html": ("the side panel writes a name with innerHTML",
                          [(JS, '      info.appendChild(el("h3", p.n));', '      var h3 = document.createElement("h3"); h3.innerHTML = p.n; info.appendChild(h3);')]),
    "script-starts-in-rings": ("the script starts in the rings view", [(JS, 'var START_VIEW = "links";', 'var START_VIEW = "rings";')]),
}


class NoEffect(Exception):
    """The substitution changed nothing, or its anchor text does not occur exactly once."""


def apply_mutant(tree, edits):
    """Apply the edits in `tree`. Returns [(file, hits before, hits after)]. Raises NoEffect when an anchor is not unique or nothing changed."""
    report = []
    for file, old, new in edits:
        path = tree / file
        text = path.read_text(encoding="utf-8")
        before = text.count(old)
        if before != 1:
            raise NoEffect("%s: the replaced text occurs %d times (must be exactly 1): %r" % (file, before, old[:70]))
        mutated = text.replace(old, new)
        after = mutated.count(old)
        if hashlib.sha256(mutated.encode()).digest() == hashlib.sha256(text.encode()).digest():
            raise NoEffect("%s: the file did not change" % file)
        path.write_text(mutated, encoding="utf-8")
        report.append((file, before, after))
    return report


def copy_repo(dest):
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc", "gehirn-demo-*"))


def test_modules(tree):
    return sorted(p.relative_to(tree).with_suffix("").as_posix().replace("/", ".") for g in TEST_GLOBS for p in Path(tree).glob(g))


def run_tests(tree):
    r = subprocess.run([sys.executable, "-m", "unittest", *test_modules(tree)], cwd=str(tree), capture_output=True, text=True, timeout=900,
                       env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"})
    m = re.search(r"FAILED \((?:failures=(\d+))?(?:, )?(?:errors=(\d+))?\)", r.stderr)
    bad = sum(int(x or 0) for x in m.groups()) if m else 0
    return r.returncode, bad, r.stderr


def compiles(tree, edits):
    for file, _old, _new in edits:
        if file.endswith(".py"):
            try:
                compile((tree / file).read_text(encoding="utf-8"), file, "exec")
            except SyntaxError:
                return False
        elif file.endswith(".js"):
            if subprocess.run(["node", "--check", str(tree / file)], capture_output=True).returncode != 0:
                return False
    return True


def run_one(mutant_id):
    description, edits = MUTANTS[mutant_id]
    work = Path(tempfile.mkdtemp(prefix="gehirn-mut-"))
    try:
        copy_repo(work / "repo")
        tree = work / "repo"
        try:
            report = apply_mutant(tree, edits)
        except NoEffect as e:
            return mutant_id, "NO EFFECT", str(e), 0
        if not compiles(tree, edits):
            return mutant_id, "NOT COMPILABLE", "the mutant is a syntax error and does not count", 0
        code, bad, _err = run_tests(tree)
        hits = ", ".join("%s %d->%d" % (f.split("/")[-1], b, a) for f, b, a in report)
        return mutant_id, "RED" if code != 0 else "SURVIVED", hits, bad
    finally:
        shutil.rmtree(work, ignore_errors=True)


def self_test():
    """A planted mutant whose anchor does not exist must be refused as 'no effect'."""
    work = Path(tempfile.mkdtemp(prefix="gehirn-mut-self-"))
    try:
        copy_repo(work / "repo")
        try:
            apply_mutant(work / "repo", [(GRAPH, "this text does not occur anywhere in the module", "x")])
        except NoEffect:
            pass
        else:
            return False
        try:  # an anchor that occurs more than once is refused too
            apply_mutant(work / "repo", [(GRAPH, "def ", "def  ")])
        except NoEffect:
            return True
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", default="", help="comma separated mutant ids")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        for k, (d, edits) in MUTANTS.items():
            print("%-30s %s (%s)" % (k, d, ", ".join(sorted({e[0].split("/")[-1] for e in edits}))))
        return 0
    if not self_test():
        print("probe self-test FAILED: a mutant without effect was not refused", file=sys.stderr)
        return 3
    print("probe self-test: a mutant without effect is refused (1 of 1)")
    ids = [i for i in (args.only.split(",") if args.only else MUTANTS) if i]
    unknown = [i for i in ids if i not in MUTANTS]
    if unknown:
        print("unknown mutant ids: %s" % unknown, file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="gehirn-mut-base-"))
    try:
        copy_repo(work / "repo")
        code, bad, err = run_tests(work / "repo")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if code != 0:
        print("baseline is NOT green (%d failing); fix that first:\n%s" % (bad, err[-1500:]), file=sys.stderr)
        return 1
    print("baseline green; %d mutants" % len(ids))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(run_one, ids))
    for mutant_id, verdict, detail, bad in results:
        print("%-30s %-14s hits %-28s failing tests %s" % (mutant_id, verdict, detail, bad if verdict == "RED" else "-"))
    red = sum(1 for r in results if r[1] == "RED")
    print("mutants red: %d of %d" % (red, len(results)))
    return 0 if red == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

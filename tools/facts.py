# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure the numbers the documentation quotes, and keep every number in the docs tied to a measurement.

WHAT: `measure` runs the test suite (and, on request, the mutation probes), counts files, lines and imports, and writes
      docs/evidence/facts.json. `sync` copies the numbers from that file into the marked places of the Markdown files.
      `check` fails (exit 1) unless the recorded facts still describe the code in this folder AND every marked number in the
      docs equals the recorded one. The German pages (README.de.md, docs/de/*) carry the same markers; their values are written the
      German way ("383 von 383", "3.999", "3.11, 3.13 und 3.14"), and `check` also runs tools/twins.py, which compares each German
      page with its English twin (structure, numbers, literal text, links).
WHY SO: a number typed into a README is a claim nobody can check, and it goes stale with the next commit. Here a number in the
        docs is written by this program from a measurement, and the measurement is bound to the code by a hash of gehirn/ and
        tests/. Change the code and `check` turns red until `measure` ran again; change a number by hand and `check` turns red.
        The markers look like <!--fact:tests-->339 of 339<!--/fact--> and are invisible when the page is rendered.
USAGE:
  python3 tools/facts.py measure [--probes | --probe-log demo=FILE --probe-log graph=FILE --probe-log server=FILE]
                                 [--pythons python3.11,python3.13]   (the suite takes about a minute per interpreter;
                                                                      the probes take about half an hour)
  python3 tools/facts.py sync
  python3 tools/facts.py check
PITFALLS: `measure` without --probes keeps the earlier probe results only while the code hash is unchanged, otherwise they are dropped
          and `check` fails until you run it with --probes. Interpreters that are not on PATH are skipped and not claimed.
          The hash covers only files under gehirn/ and tests/ (not caches); a change anywhere else cannot stale a measurement.
"""
import argparse
import ast
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import time
import unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EVIDENCE = REPO / "docs" / "evidence" / "facts.json"
DOC_FILES_EN = ("README.md", "SECURITY.md", "CHANGELOG.md", "docs/METHOD.md", "docs/ARCHITECTURE.md", "docs/DEMO.md")
DOC_FILES_DE = ("README.de.md", "docs/de/SECURITY.md", "docs/de/CHANGELOG.md", "docs/de/METHOD.md", "docs/de/ARCHITECTURE.md",
                "docs/de/DEMO.md")
DOC_FILES = DOC_FILES_EN + DOC_FILES_DE
MARKER_RE = re.compile(r"<!--fact:([a-z_]+)-->(.*?)<!--/fact-->")
PROBES = {  # name -> (module that lists the mutants in MUTANTS, arguments of the command that runs the probe)
    "demo": ("tests.mutation_probe_demo", ["-m", "tests.mutation_probe_demo"]),
    "graph": ("tests.mutation_probe_graph", ["tests/mutation_probe_graph.py", "--jobs", "2"]),
    "server": ("tests.mutation_probe_server", ["tests/mutation_probe_server.py", "--all-failures"]),
}


# ---------------------------------------------------------------- measuring
def code_files():
    files = []
    for top in ("gehirn", "tests"):
        for path in sorted((REPO / top).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                files.append(path)
    return files


def code_hash():
    digest = hashlib.sha256()
    for path in code_files():
        digest.update(path.relative_to(REPO).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def discover():
    sys.path.insert(0, str(REPO))
    return unittest.TestLoader().discover(str(REPO), pattern="test*.py", top_level_dir=str(REPO))


def case_ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from case_ids(item)
        else:
            yield item.id()


def ids_hash(ids):
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def third_party_imports():
    """Top-level modules imported anywhere in gehirn/ or tests/ that are neither the standard library nor this repository."""
    local = {"gehirn", "tests"}
    found = set()
    for path in code_files():
        if path.suffix != ".py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in sys.stdlib_module_names and top not in local:
                    found.add(top)
    return sorted(found)


def line_count(path):
    return len(path.read_text(encoding="utf-8").splitlines())


def static_facts():
    import importlib
    sys.path.insert(0, str(REPO))
    ids = list(case_ids(discover()))
    mutants = {name: len(importlib.import_module(module).MUTANTS) for name, (module, _cmd) in PROBES.items()}
    package = sorted((REPO / "gehirn").glob("*.py"))
    return {
        "tests_discovered": len(ids),
        "test_ids_sha256": ids_hash(ids),
        "test_files": len(list((REPO / "tests").glob("test_*.py"))),
        "python_files": len(package),
        "python_lines": sum(line_count(p) for p in package),
        "javascript_lines": line_count(REPO / "gehirn" / "static" / "gehirn.js"),
        "mutants": mutants,
        "third_party_imports": third_party_imports(),
    }


def run_suite(json_out):
    """Child mode: run the whole suite in this interpreter and write the outcome as JSON to `json_out`."""
    suite = discover()
    ids = list(case_ids(suite))
    started = time.time()
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    failed, errors, skipped = len(result.failures), len(result.errors), len(result.skipped)
    odd = len(result.expectedFailures) + len(result.unexpectedSuccesses)
    outcome = {"python": "%d.%d.%d" % sys.version_info[:3], "ran": result.testsRun,
               "ok": result.testsRun - failed - errors - skipped - odd, "failed": failed, "errors": errors, "skipped": skipped,
               "seconds": round(time.time() - started), "test_ids_sha256": ids_hash(ids)}
    Path(json_out).write_text(json.dumps(outcome), encoding="utf-8")
    return 0


def measure_suite(python):
    out = REPO / "docs" / "evidence" / ("suite-%d.tmp" % time.time())
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        code = subprocess.run([python, str(Path(__file__).resolve()), "suite", "--json-out", str(out)], cwd=str(REPO),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        if not out.exists():
            raise RuntimeError("the suite run under %s produced no result (exit %d)" % (python, code))
        return json.loads(out.read_text(encoding="utf-8"))
    finally:
        out.unlink(missing_ok=True)


def parse_probe(name, text, code):
    """(red, total) from the output of one probe, or an error that shows the end of the output."""
    # the server probe prints "required mutants red: 5 of 5 | all mutants red: 45 of 45"; the last pair is the whole run
    match = (re.search(r"all mutants red: (\d+) of (\d+)", text) or re.search(r"mutants red: (\d+) of (\d+)", text)
             or re.search(r"(\d+) of (\d+) mutants red", text))
    if match:
        return int(match.group(1)), int(match.group(2))
    if "mutants red as expected: all" in text:  # the demo probe prints one line per mutant and then this
        total = len(re.findall(r"\bbefore: green\b", text))
        return total, total
    raise RuntimeError("probe %s printed no verdict (exit %s):\n%s" % (name, code, text[-800:]))


def run_probe(name):
    """Run one mutation probe and return (red, total) from its own verdict line."""
    _module, command = PROBES[name]
    done = subprocess.run([sys.executable] + command, cwd=str(REPO), capture_output=True, text=True)
    return parse_probe(name, done.stdout + done.stderr, done.returncode)


def read_probe_log(name, path):
    """The result of a probe run that was done earlier by the same command, read from its log. The log must be newer than every source
    file, or it describes other code."""
    log = Path(path)
    newest = max(p.stat().st_mtime for p in code_files())
    if log.stat().st_mtime < newest:
        raise RuntimeError("%s is older than the newest source file; run the probe again" % log)
    return parse_probe(name, log.read_text(encoding="utf-8", errors="replace"), "?")


def measure(args):
    previous = json.loads(EVIDENCE.read_text(encoding="utf-8")) if EVIDENCE.exists() else {}
    current_hash = code_hash()
    facts = {"schema": 1, "code_hash": current_hash, "measured": date.today().isoformat(), "static": static_facts()}
    runs = [measure_suite(sys.executable)]
    for name in [p for p in args.pythons.split(",") if p]:
        path = shutil.which(name)
        if path:
            runs.append(measure_suite(path))
        else:
            print("skipped: %s is not on PATH, not claimed" % name)
    facts["suite_runs"] = runs
    logs = dict(item.split("=", 1) for item in args.probe_log)
    if args.probes:
        facts["probe_runs"] = {name: dict(zip(("red", "of"), run_probe(name))) for name in PROBES}
    elif logs:
        facts["probe_runs"] = {name: dict(zip(("red", "of"), read_probe_log(name, logs[name]))) for name in PROBES}
    elif previous.get("code_hash") == current_hash and "probe_runs" in previous:
        facts["probe_runs"] = previous["probe_runs"]
    else:
        print("note: no probe results for this code; run with --probes")
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("wrote %s" % EVIDENCE.relative_to(REPO))
    return 0


# ---------------------------------------------------------------- the numbers of the docs
LANGUAGES = {  # how each language writes the same measured numbers: "N of M", the thousands separator, the word before the last version
    "en": {"of": "of", "and": "and", "none": "none", "thousands": ",", "links": "%(dead)d dead of %(checked)d"},
    "de": {"of": "von", "and": "und", "none": "keine", "thousands": ".", "links": "%(dead)d von %(checked)d tot"},
}


def is_german(rel):
    """True for the German twins of the documentation (README.de.md and everything under docs/de/)."""
    return rel in DOC_FILES_DE or rel.startswith("docs/de/")


def rendered(facts, lang="en"):
    """name -> text for every marker the docs may use, written the way `lang` ('en' or 'de') writes it."""
    words = LANGUAGES[lang]
    static, runs = facts["static"], facts["suite_runs"]
    main_run = runs[0]

    def number(value):
        return "{:,}".format(value).replace(",", words["thousands"])

    passing = {".".join(r["python"].split(".")[:2]) for r in runs if r["ok"] == r["ran"] == static["tests_discovered"]}
    values = {
        "tests": "%d %s %d" % (main_run["ok"], words["of"], static["tests_discovered"]),
        "tests_total": str(static["tests_discovered"]),
        "test_files": str(static["test_files"]),
        "pythons": _join_versions(sorted(passing), words),
        "python_lines": number(static["python_lines"]),
        "python_files": str(static["python_files"]),
        "javascript_lines": number(static["javascript_lines"]),
        "third_party": str(len(static["third_party_imports"])),
    }
    sys.path.insert(0, str(REPO / "tools"))
    import check_links  # the link count is measured live: a documentation edit must not stale the measurement of the code
    # each language counts the links written in its own files, so a German page never changes the English number and vice versa
    checked, dead, _external, _unused = check_links.check(REPO, only=lambda rel: is_german(rel) == (lang == "de"))
    values["links"] = words["links"] % {"dead": len(dead), "checked": checked}
    probes = facts.get("probe_runs")
    if probes:
        values["mutants"] = "%d %s %d" % (sum(p["red"] for p in probes.values()), words["of"], sum(p["of"] for p in probes.values()))
        values["mutants_total"] = str(sum(static["mutants"].values()))
    return values


def _join_versions(versions, words):
    if not versions:
        return words["none"]
    return versions[0] if len(versions) == 1 else ", ".join(versions[:-1]) + " " + words["and"] + " " + versions[-1]


def doc_paths():
    return [REPO / name for name in DOC_FILES if (REPO / name).exists()]


def language_of(path):
    return "de" if is_german(path.relative_to(REPO).as_posix()) else "en"


def sync(_args):
    facts = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    values_of = {lang: rendered(facts, lang) for lang in LANGUAGES}
    changed = 0
    for path in doc_paths():
        text = path.read_text(encoding="utf-8")
        values = values_of[language_of(path)]

        def put(match):
            if match.group(1) not in values:
                raise SystemExit("%s: unknown fact marker '%s'" % (path.relative_to(REPO).as_posix(), match.group(1)))
            return "<!--fact:%s-->%s<!--/fact-->" % (match.group(1), values[match.group(1)])

        new = MARKER_RE.sub(put, text)
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed += 1
    print("synced %d file(s)" % changed)
    return 0


def check(_args):
    problems = []
    if not EVIDENCE.exists():
        print("PROBLEM: %s does not exist; run `measure`" % EVIDENCE.relative_to(REPO))
        return 1
    facts = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    if facts.get("code_hash") != code_hash():
        problems.append("the code changed after the last measurement (hash differs); run `measure --probes`")
    static = static_facts()
    if facts.get("static") != static:
        problems.append("the recorded static facts differ from the code: " + ", ".join(
            k for k in sorted(set(static) | set(facts.get("static", {}))) if static.get(k) != facts.get("static", {}).get(k)))
    for run in facts.get("suite_runs", []):
        if not (run["ok"] == run["ran"] == static["tests_discovered"] and run["test_ids_sha256"] == static["test_ids_sha256"]):
            problems.append("a recorded suite run (Python %s) is not N of N on the current test list" % run["python"])
    if not facts.get("suite_runs"):
        problems.append("no suite run recorded")
    probes = facts.get("probe_runs") or {}
    for name, count in static["mutants"].items():
        got = probes.get(name)
        if not got or got["of"] != count or got["red"] != count:
            problems.append("mutation probe '%s' is not recorded as %d of %d red" % (name, count, count))
    values_of = {lang: rendered(facts, lang) for lang in LANGUAGES} if not problems else {}
    seen = 0
    for path in doc_paths():
        rel = path.relative_to(REPO).as_posix()
        values = values_of.get(language_of(path), {})
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in MARKER_RE.finditer(line):
                seen += 1
                name, shown = match.groups()
                if name not in values:
                    if not problems:
                        problems.append("%s:%d unknown fact marker '%s'" % (rel, number, name))
                elif shown != values[name]:
                    problems.append("%s:%d says '%s' for '%s', the measurement says '%s'" % (rel, number, shown, name, values[name]))
    sys.path.insert(0, str(REPO / "tools"))
    import twins  # the German pages must say what the English pages say, with the same numbers
    problems.extend(twins.problems(REPO))
    for problem in problems:
        print("PROBLEM: " + problem)
    if not problems:
        print("facts ok: %d marked number(s) match the measurement of this code" % seen)
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    m = sub.add_parser("measure")
    m.add_argument("--probes", action="store_true", help="also run the three mutation probes (about half an hour)")
    m.add_argument("--probe-log", action="append", default=[], metavar="NAME=FILE",
                   help="take a probe result from the log of an earlier run instead of running it (all three names are needed)")
    m.add_argument("--pythons", default="python3.11,python3.13", help="more interpreters to run the suite with (those on PATH)")
    sub.add_parser("sync")
    sub.add_parser("check")
    s = sub.add_parser("suite")  # internal: the child of `measure`
    s.add_argument("--json-out", required=True)
    args = ap.parse_args(argv)
    if args.command == "suite":
        return run_suite(args.json_out)
    return {"measure": measure, "sync": sync, "check": check}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the firing logic and the pulse collector (3D view, strand S-B): break the code in a throw-away copy, one defect at a time.

WHAT: for each mutant it copies the package and the tests into a temporary folder, applies ONE text replacement, and runs the pulse and firing tests
      there (the node tests included). A mutant is "red" when at least one test fails. The four REQUIRED mutants are the safety properties of the strand:
      redaction off, rate limiter off, reduced motion ignored, TTL off. The EXTRA mutants cover the other protections.
WHY SO: a test that was never red proves nothing. Each replacement is counted BEFORE (the old text must hit exactly as often as the mutant says) and
        AFTER (the old text must be gone): a mutant whose replacement hits 0 places changes nothing and is reported as "NO EFFECT", never as red.
        The unmutated copy is run first and must be green, or the table means nothing.
USAGE:  python3 tests/mutation_probe_pulse.py [--required-only]      (exit 0 only if the baseline is green and every mutant is red)
PITFALLS: needs node on PATH (the node tests are part of the run). Runs in a copy under the system temp folder, never in the working tree.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ("tests.test_w3d_pulse", "tests.test_w3d_firing")

# (name, required, file, old text, new text, number of places the old text must hit)
MUTANTS = [
    ("redaction off", True, "gehirn/pulse.py", "graph.redact_then_truncate(raw, TEXT_MAX, redact)", "str(raw)[:TEXT_MAX]", 1),
    ("rate limiter off", True, "gehirn/static/firing.js", "const room = Math.max(0, MAX_FLASHES_PER_SECOND - recent.length);", "const room = spikes.length;", 1),
    ("reduced motion ignored", True, "gehirn/static/firing.js", "const still = o.reduced === true || o.firing === false;", "const still = o.firing === false;", 1),
    ("TTL off", True, "gehirn/pulse.py", 'or not 0 <= now - entry["at"] < TTL:', "or True:", 1),
    # ---- extra
    ("cut before redacting", False, "gehirn/pulse.py", "graph.redact_then_truncate(raw, TEXT_MAX, redact)", "redact(raw[:TEXT_MAX])", 1),
    ("future events counted", False, "gehirn/pulse.py", "        if at > horizon:", "        if False:", 1),
    ("answer size not capped", False, "gehirn/pulse.py", "ANSWER_MAX = 64 * 1024", "ANSWER_MAX = 64 * 1024 * 1024", 1),
    ("flash window open instead of closed", False, "gehirn/static/firing.js", "t >= nowMs - WINDOW_MS && t <= nowMs", "t > nowMs - WINDOW_MS && t <= nowMs", 1),
    ("no baseline: first answer fires", False, "gehirn/static/firing.js", "    if (!p) continue;\n", "    if (!p) { out.push({ id: t.id, type: 'alive', kind: 'alive', label: 'alive', color: '#fff' }); continue; }\n", 1),
    ("age falling is not a heartbeat", False, "gehirn/static/firing.js", "|| (isNum(t.la) && isNum(p.la) && t.la < p.la)", "", 1),
    ("pulse cap off", False, "gehirn/static/firing.js", "return live.slice(0, max);", "return live;", 1),
    ("idle still draws a frame", False, "gehirn/static/firing.js", "return activePulses(flashes, nowMs, 1).length > 0;", "return true;", 1),
    ("done tasks listed", False, "gehirn/pulse.py", 'p.get("zustand") == RUNNING and isinstance(name, str)', 'isinstance(name, str)', 1),
    ("tip of every repo, also not in the snapshot", False, "gehirn/pulse.py", 'if r["name"] in repos_wanted and r.get("commit"):', 'if r.get("commit"):', 1),
]


def copy_tree(dest):
    for name in ("gehirn", "tests", "tools", "docs"):
        shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def run_tests(folder):
    out = subprocess.run([sys.executable, "-m", "unittest", "-f", *TESTS], cwd=folder, capture_output=True, text=True, timeout=600)
    return out.returncode, out.stdout[-600:] + out.stderr[-1500:]


def main(argv):
    required_only = "--required-only" in argv
    work = Path(tempfile.mkdtemp(prefix="gh-mut-pulse-"))
    try:
        base = work / "base"
        copy_tree(base)
        code, tail = run_tests(base)
        print("baseline: %s" % ("green" if code == 0 else "RED (the table means nothing)\n" + tail))
        if code != 0:
            return 2
        bad = 0
        shown = [m for m in MUTANTS if m[1] or not required_only]
        for i, (name, required, rel, old, new, hits) in enumerate(shown):
            folder = work / ("m%d" % i)
            copy_tree(folder)
            path = folder / rel
            text = path.read_text(encoding="utf-8")
            before = text.count(old)
            if before != hits:
                print("%-45s NO EFFECT (old text hits %d places, expected %d)" % (name, before, hits))
                bad += 1
                continue
            path.write_text(text.replace(old, new), encoding="utf-8")
            after = path.read_text(encoding="utf-8").count(old)
            code, tail = run_tests(folder)
            verdict = "red" if code != 0 else "STILL GREEN"
            if after != 0 and old not in new:
                verdict = "NO EFFECT (old text still there)"
            print("%-45s %-10s hits before/after %d/%d  %s" % (name, "required" if required else "extra", before, after, verdict))
            bad += verdict != "red"
            shutil.rmtree(folder, ignore_errors=True)
        total = len(shown)
        print("mutants red: %d of %d" % (total - bad, total))
        return 0 if bad == 0 else 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

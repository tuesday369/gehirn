# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the coding window (strand S-C): break the code in a throw-away copy, one defect at a time; the tests must turn red.

WHAT: for each mutant it copies the package and the tests into a temporary folder, applies ONE text replacement, and runs the tests of strand S-C
      (test_w3d_events, test_w3d_activity, test_w3d_workwin). A mutant is "red" when at least one test fails. The five REQUIRED mutants are the plan's:
      cut before redacting, link followed, path instead of id, HTML written into the window, prefix match for the gates. The EXTRA ones cover the other
      protections of the reader, the diff parser and the script.
WHY SO: a test that was never red proves nothing. Each replacement is counted BEFORE (it must hit exactly as often as the mutant says) and AFTER (the old
        text must be gone): a mutant whose replacement hits 0 places is reported as "NO EFFECT", never as red. The unmutated copy is run first and must
        be green, or the table means nothing.
USAGE:  python3 tests/mutation_probe_w3d_c.py [--required-only]      (exit 0 only if the baseline is green and every mutant is red)
PITFALLS: runs the node tests too (about 8 s per mutant); a red baseline under heavy machine load stops the probe and says so.
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ("tests.test_w3d_events", "tests.test_w3d_activity", "tests.test_w3d_workwin")

# (name, required, file, old text, new text, number of places the old text must hit)
MUTANTS = [
    # ---- the five of the plan
    ("1a cut before redacting (steps)", True, "gehirn/events.py", 'step = {"at": e["at"], "kind": e["kind"], "art": art_of(e), "text": one_line(step_text(e), TEXT_MAX)}',
     'step = {"at": e["at"], "kind": e["kind"], "art": art_of(e), "text": " ".join(redact(step_text(e)[:TEXT_MAX - 1]).split())}', 1),
    ("1b cut before redacting (diff)", True, "gehirn/activity.py", 'lines = redact("\\n".join(lines)).split("\\n")',
     'lines = redact("\\n".join(_clip(l, DIFF_LINE_SHOW + 1) for l in lines)).split("\\n")', 1),
    ("2a link followed (event stream)", True, "gehirn/events.py", "    fd, _st = fsafe.open_regular(path, root)\n", "    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)\n", 1),
    ("2b link followed (diff)", True, "gehirn/activity.py", "raw, _st = fsafe.read_raw(os.path.join(folder, DIFF_FILE), DIFF_MAX, root)",
     'raw = open(os.path.join(folder, DIFF_FILE), "rb").read(DIFF_MAX + 1)', 1),
    ("2c link followed (gate file)", True, "gehirn/activity.py", "text = fsafe.read_text(os.path.join(root, GATES_DIR, \"gates-build-%s.json\" % name), GATE_FILE_MAX, root)",
     'text = (lambda p: open(p, errors="replace").read() if os.path.exists(p) else None)(os.path.join(root, GATES_DIR, "gates-build-%s.json" % name))', 1),
    ("2d link in the middle followed (stream)", True, "gehirn/activity.py", "stream = read_events(os.path.join(folder, EVENTS_FILE), root, redact, now)",
     "stream = read_events(os.path.join(folder, EVENTS_FILE), None, redact, now)", 1),
    ("3 path instead of id", True, "gehirn/activity.py",
     '    if not isinstance(point_id, str) or not ID_RE.fullmatch(point_id):\n        return None\n    p = (snap.get("punkte") or {}).get(point_id)\n',
     '    if not isinstance(point_id, str):\n        return None\n    p = (snap.get("punkte") or {}).get(point_id) or ({"sorte": "a", "zustand": point_id.split("/")[0], "name": point_id.split("/")[-1]} if "/" in point_id else None)\n', 1),
    ("4 HTML written into the window", True, "gehirn/static/workwin.js", "function setText(node, text) { node.textContent = String(text); }",
     "function setText(node, text) { node.innerHTML = String(text); }", 1),
    ("5 prefix match for the gates", True, "gehirn/activity.py", 'data.get("branch") != "build/" + name', 'not str(data.get("branch")).startswith("build/" + name)', 1),
    # ---- extra: the other protections
    ("redaction off for steps", False, "gehirn/events.py", 'step = {"at": e["at"], "kind": e["kind"], "art": art_of(e), "text": one_line(step_text(e), TEXT_MAX)}',
     'step = {"at": e["at"], "kind": e["kind"], "art": art_of(e), "text": step_text(e)[:TEXT_MAX]}', 1),
    ("redaction off for the diff", False, "gehirn/activity.py", 'lines = redact("\\n".join(lines)).split("\\n")', 'lines = "\\n".join(lines).split("\\n")', 1),
    ("diff redacted line by line", False, "gehirn/activity.py", 'lines = redact("\\n".join(lines)).split("\\n")', "lines = [redact(l) for l in lines]", 1),
    ("gate count not redacted", False, "gehirn/activity.py", 'count = " ".join(redact_then_truncate(count, COUNT_MAX, redact, "…").split()) if isinstance(count, str) and count else None',
     "count = count[:COUNT_MAX] if isinstance(count, str) and count else None", 1),
    ("stream gate count not redacted", False, "gehirn/events.py", 'gates[e["gate"]] = {"result": e["result"], "count": one_line(e["count"], COUNT_MAX) if "count" in e else None}',
     'gates[e["gate"]] = {"result": e["result"], "count": e["count"] if "count" in e else None}', 1),
    ("gate step count not redacted", False, "gehirn/events.py", 'count=one_line(e["count"], COUNT_MAX) if "count" in e else None)', 'count=e["count"] if "count" in e else None)', 1),
    ("long diff line kept whole", False, "gehirn/activity.py", 'if len(l) > LINE_MAX else l for l in raw_lines]', "if False else l for l in raw_lines]", 1),
    ("diff size cap off", False, "gehirn/activity.py", "    if len(raw) > DIFF_MAX:", "    if False:", 1),
    ("gate file size cap off", False, "gehirn/activity.py", "text = fsafe.read_text(os.path.join(root, GATES_DIR, \"gates-build-%s.json\" % name), GATE_FILE_MAX, root)",
     "text = fsafe.read_text(os.path.join(root, GATES_DIR, \"gates-build-%s.json\" % name), 10 ** 12, root)", 1),
    ("line cap of the stream off", False, "gehirn/events.py", "        if len(line) >= LINE_MAX:", "        if False:", 1),
    ("cut first line of the window kept", False, "gehirn/events.py", '        raw = raw.partition(b"\\n")[2]', "        pass", 1),
    ("future lines shown", False, "gehirn/events.py", "        if limit is not None and clock_time(value[\"at\"]) > limit:", "        if False:", 1),
    ("window of lines not capped", False, "gehirn/events.py", "    window_cut = len(lines) > WINDOW_LINES_MAX", "    window_cut = False", 1),
    ("steps not limited to the newest 200", False, "gehirn/events.py", "    shown = events[-STEPS_MAX:]", "    shown = events", 1),
    ("impossible dates accepted", False, "gehirn/events.py", "AT_RE.fullmatch(at) and clock_time(at) is not None", "AT_RE.fullmatch(at)", 1),
    ("answer bytes not escaped", False, "gehirn/activity.py", '    return raw.replace("<", "\\\\u003c").replace(">", "\\\\u003e").replace("&", "\\\\u0026").encode("ascii")', '    return raw.encode("ascii")', 1),
    ("answer size not bounded", False, "gehirn/activity.py", "    if len(body) >= WORK_MAX:  # then the diff is what is big", "    if False:", 1),
    ("proof guessed from a green result", False, "gehirn/activity.py", '    return table["words"].get(_norm_word(red_probe), table["default"])',
     '    return table["words"].get(_norm_word(red_probe), "proven")', 1),
    ("stream gates counted as proven", False, "gehirn/activity.py", 'items.append(gate_item(gate, s["result"], s["count"]))', 'items.append(gate_item(gate, s["result"], s["count"], "proven"))', 1),
    ("unknown gate from the file wins over the stream", False, "gehirn/activity.py", 'if f is not None and f["result"] != "unknown":', "if f is not None:", 1),
    ("hunks not bounded", False, "gehirn/activity.py", "            if hunks_kept < DIFF_HUNKS_MAX:", "            if True:", 1),
    ("hunk headers outside the row budget of the window", False, "gehirn/static/workwin.js", "          budget -= 1;  // a hunk header is a row, too\n", "", 1),
    ("hidden table line loses its sign", False, "gehirn/activity.py", 'lines = [sg + l if l == TABLE_HIDDEN and sg in ("+", "-", " ") else l for sg, l in zip(signs, lines)]', "pass", 1),
    ("hunk end by header instead of counts", False, "gehirn/activity.py", "        if hunk is not None and (old_left > 0 or new_left > 0):", "        if False:", 1),
    ("task state not checked", False, "gehirn/activity.py", "    if state not in STATES or not isinstance(name, str)", "    if not isinstance(name, str)", 1),
    ("point of another sort accepted", False, "gehirn/activity.py", '    if not isinstance(p, dict) or p.get("sorte") != "a":', "    if not isinstance(p, dict):", 1),
    ("old answer drawn after a new request", False, "gehirn/static/workwin.js", "if (ticket === latest) { show(data); }", "{ show(data); }", 1),
    ("prototype names accepted as art", False, "gehirn/static/workwin.js",
     'function own(table, key, fallback) { return typeof key === "string" && Object.prototype.hasOwnProperty.call(table, key) ? table[key] : fallback; }',
     'function own(table, key, fallback) { return typeof key === "string" && key in table ? table[key] : fallback; }', 1),
    ("diff lines not bounded in the window", False, "gehirn/static/workwin.js", "if (budget <= 0) { diff.cut = true; return; }", "", 2),
    ("a key missing in the German table", False, "gehirn/static/workwin.js", '"result.fail": "durchgefallen", ', "", 1),
    ("language event not listened to", False, "gehirn/static/workwin.js", 'win.addEventListener("gehirn:langchange", onLang);', "void 0;", 1),
    ("language ignored by the page", False, "gehirn/static/workwin.js", 'function langOf(lang) { var l = lang || (root && root.gehirnLang); return l === "de" ? "de" : "en"; }',
     'function langOf(lang) { return "en"; }', 1),
    ("privacy switch ignored for step texts", False, "gehirn/static/workwin.js", 'var text = hide ? "" : stepText(s, lang);', "var text = stepText(s, lang);", 1),
]


def make_copy(dest):
    shutil.copytree(ROOT / "gehirn", dest / "gehirn", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "tests", dest / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "tools", dest / "tools", ignore=shutil.ignore_patterns("__pycache__"))  # the verdict test of the browser probe reads it
    shutil.copytree(ROOT / "docs", dest / "docs", ignore=shutil.ignore_patterns("__pycache__"))  # activity.py reads the table of proof levels from docs/evidence at import


def run_tests(tree, timeout=240):
    """(exit code, stderr). A run that does not end within `timeout` seconds counts as red ("HANG"): a mutant that makes a read block (a link or a FIFO
    followed) must not stall the probe, and the hang IS the defect the test was written for."""
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", "-f", *TESTS], cwd=tree, capture_output=True, text=True, timeout=timeout,
                           env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(tree)})
    except subprocess.TimeoutExpired:
        return 124, "FAIL: HANG after %d s (timeout)" % timeout
    return r.returncode, r.stderr


def first_failure(stderr):
    for line in stderr.splitlines():
        if line.startswith(("FAIL:", "ERROR:")):
            return line.split(" (", 1)[0]
    return ""


def main(argv):
    required_only = "--required-only" in argv
    results = []
    with tempfile.TemporaryDirectory(prefix="gh-mutc-") as tmp:
        base = Path(tmp) / "base"
        base.mkdir()
        make_copy(base)
        code, err = run_tests(base)
        print("unmutated copy: %s" % ("green" if code == 0 else "RED -- the table below means nothing"))
        if code != 0:
            print(err[-2000:])
            return 2
        for name, required, filename, old, new, expected in MUTANTS:
            if required_only and not required:
                continue
            tree = Path(tmp) / "m"
            shutil.rmtree(tree, ignore_errors=True)
            tree.mkdir()
            make_copy(tree)
            path = tree / filename
            text = path.read_text(encoding="utf-8")
            before = text.count(old)
            mutated = text.replace(old, new)
            after = mutated.count(old) if old not in new else 0
            path.write_text(mutated, encoding="utf-8")
            t0 = time.time()
            if before != expected or mutated == text or after != 0:
                status, detail = "NO EFFECT", ""
            else:
                code, err = run_tests(tree)
                status, detail = ("red", first_failure(err)) if code != 0 else ("STILL GREEN", "")
            results.append((name, required, status))
            print("%-48s %-11s hits before %d / after %d  %5.1f s  %s" % (name + (" *" if required else ""), status, before, after, time.time() - t0, detail))
    red = sum(1 for _n, _r, s in results if s == "red")
    req = [(n, s) for n, r, s in results if r]
    print("required mutants red: %d of %d | all mutants red: %d of %d" % (sum(1 for _n, s in req if s == "red"), len(req), red, len(results)))
    return 0 if red == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

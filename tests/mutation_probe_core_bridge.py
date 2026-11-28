# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the Rust core connection: every mutant must turn at least one check red; the unchanged copy must be green.

WHAT: for each mutant it copies the working tree (without .git) to a temp folder, replaces ONE piece of text in ONE file (the hit count of the old text is 1
      before and 0 after: a mutant that changes nothing is an error), and runs the checks that must catch it. Groups: the fallback and the pin check of the bridge,
      the engine (the core must really be called, an error must fall back), the serving (pin, content type, allow list), the policy string (the one added source,
      nothing else), the policy in Chrome, and with --browser the real page (the fallback must still work). Exit 0 only when the baseline is green and every mutant is red.
WHY SO: "green" counts only when the test has been seen red; the mutants are the failure modes the task names: fallback broken, hash check off, CSP commit reverted
        or widened, plus the ones that guard the claim "the core really does the work".
USAGE:  python3 -m tests.mutation_probe_core_bridge [--browser] [--only NAME] [--json FILE]
PITFALLS: --browser needs Chrome and about three minutes per page mutant; the Chrome policy group takes about 45 s. Without --browser those mutants are listed as
          "browser (skipped)" and the run is NOT complete. An edit that changes a mutant's anchor text turns the run red with "anchor not found": adjust the mutant.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = "gehirn/static/core-bridge.js"
PAGE = "gehirn/static/brain3d.js"
BOARDS = "gehirn/boards.py"
SERVER = "gehirn/server.py"
PY = sys.executable
CHECKS = {
    "bridge": ((PY, "-m", "unittest", "tests.test_w3d_core_bridge"),),
    "csp": ((PY, "-m", "unittest", "tests.test_w3d_csp_wasm.TestPolicyString", "tests.test_boards_core.TestA8Csp", "tests.test_server_core"),),
    "csp-chrome": ((PY, "-m", "unittest", "tests.test_w3d_csp_wasm.TestBrowserPolicy"),),
    "page": ((PY, "-I", "tools/core_page_probe.py", "--out", "{out}", "--json", "{json}", "--debug-port", "9372"),),
}

# (name, file, old text, new text, check group)
MUTANTS = [
    ("pin check off: a changed file is compiled", BRIDGE, 'if (sha256Bytes(bytes) !== expected) { return fail("hash"); }', "if (false) { return fail(\"hash\"); }", "bridge"),
    ("sha256 over bytes wrong by one in the round sum", BRIDGE, "h[0] += a;", "h[0] += a + 1;", "bridge"),
    ("the pin in the page is not the file's hash", BRIDGE, 'CORE_WASM_SHA256 = "8ebf92bd5daab76350ba089090a75b13', 'CORE_WASM_SHA256 = "8ebf92bd5daab76350ba089090a75b14', "bridge"),
    ("self test dropped: a core that answers wrong is used", BRIDGE, 'if (core.sha256(SELFTEST_INPUT) !== SELFTEST_SHA256) { return fail("selftest"); }', "", "bridge"),
    ("no fallback when the core throws", BRIDGE, "catch (e) { engine.fallbacks++; engine.lastError = String(e && e.message).slice(0, 120); }", "catch (e) { throw e; }", "bridge"),
    ("the core is never called (JavaScript answers everything)", BRIDGE, "      if (core) {\n        try { return viaCore(...args); }", "      if (false) {\n        try { return viaCore(...args); }", "bridge"),
    ("core layout drops the sector", BRIDGE, "sector.set(p.id, placed[i].sector);", "sector.set(p.id, 0);", "bridge"),
    ("the page uses the JavaScript layout, not the engine", PAGE, "const layout = engine.layoutAll(points, areas);", "const layout = layoutAll(points, areas);", "bridge"),
    ("server serves the wasm without its pin", BOARDS, '"gehirn-core.wasm": CORE_WASM_SHA256,', '"gehirn-core.wasm": None,', "bridge"),
    ("server sends the wasm as JavaScript", SERVER, 'else "application/wasm" if rest.endswith(".wasm") else', 'else "text/javascript; charset=utf-8" if rest.endswith(".wasm") else', "bridge"),
    ("server allow list forgets .wasm", SERVER, r"\.(?:js|css|wasm)", r"\.(?:js|css)", "bridge"),
    ("CSP commit reverted: the source is gone from the policy", SERVER, "script-src 'nonce-%s' 'wasm-unsafe-eval'; %s", "script-src 'nonce-%s'; %s", "csp"),
    ("CSP widened: unsafe-eval instead of the narrow source", SERVER, "script-src 'nonce-%s' 'wasm-unsafe-eval'; %s", "script-src 'nonce-%s' 'unsafe-eval'; %s", "csp"),
    ("CSP widened: the source also on every other page", SERVER, "CSP_STANDARD = \"default-src 'none'; style-src", "CSP_STANDARD = \"default-src 'none'; script-src 'wasm-unsafe-eval'; style-src", "csp"),
    ("CSP commit reverted: Chrome refuses the core", SERVER, "script-src 'nonce-%s' 'wasm-unsafe-eval'; %s", "script-src 'nonce-%s'; %s", "csp-chrome"),
    ("CSP widened: Chrome would run eval()", SERVER, "script-src 'nonce-%s' 'wasm-unsafe-eval'; %s", "script-src 'nonce-%s' 'wasm-unsafe-eval' 'unsafe-eval'; %s", "csp-chrome"),
    ("the page has no fallback when the engine cannot be built", PAGE, "        } catch (e) {\n          return plain;\n        }", "        } catch (e) {\n          throw e;\n        }", "page"),
    ("a failed core load is reported as a loaded core", BRIDGE, '({ core: null, state: "js", reason, detail:', '({ core: {}, state: "wasm", reason, detail:', "page"),
]


def run(cmd, cwd, timeout=900):
    out = subprocess.run(list(cmd), cwd=str(cwd), capture_output=True, text=True, timeout=timeout)
    return out.returncode, (out.stdout + out.stderr)


def copy_tree(dest):
    shutil.copytree(ROOT, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".plan-aktiv", "target"))


def check(kind, work):
    out = Path(tempfile.mkdtemp(prefix="cb-mut-out-"))
    cmds = [[a.format(out=out / "shots", json=out / "page.json") for a in c] for c in CHECKS[kind]]
    code, text = 0, ""
    for cmd in cmds:
        c, t = run(cmd, work)
        code, text = code or c, text + t
    if kind == "page" and (out / "page.json").exists():
        rows = json.loads((out / "page.json").read_text())["results"]
        code = 0 if all(r["passed"] == r["total"] for r in rows) else 1
    shutil.rmtree(out, ignore_errors=True)
    return code, text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--only", default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    results, bad = [], 0
    needs_browser = ("csp-chrome", "page")
    base = Path(tempfile.mkdtemp(prefix="cb-mut-base-")) / "w"
    copy_tree(base)
    for kind in CHECKS:
        if kind in needs_browser and not args.browser:
            continue
        code, text = check(kind, base)
        print("BASELINE %-10s exit=%d" % (kind, code), flush=True)
        if code != 0:
            print(text[-800:])
            bad += 1
    for name, rel, old, new, kind in MUTANTS:
        if args.only and args.only not in name:
            continue
        if kind in needs_browser and not args.browser:
            results.append({"name": name, "status": "browser (skipped)"})
            print("MUTANT %-66s browser (skipped)" % name, flush=True)
            bad += 1
            continue
        work = Path(tempfile.mkdtemp(prefix="cb-mut-")) / "w"
        copy_tree(work)
        path = work / rel
        text = path.read_text(encoding="utf-8")
        before = text.count(old)
        path.write_text(text.replace(old, new), encoding="utf-8")
        after = path.read_text(encoding="utf-8").count(old)
        if before != 1 or after != 0:
            print("MUTANT %-66s ANCHOR NOT FOUND exactly once (hits %d -> %d)" % (name, before, after), flush=True)
            results.append({"name": name, "status": "anchor", "hits": [before, after]})
            bad += 1
        else:
            code, out = check(kind, work)
            status = "red" if code != 0 else "STAYED GREEN"
            print("MUTANT %-66s %s (%s) hits %d->%d" % (name, status, kind, before, after), flush=True)
            results.append({"name": name, "status": status, "kind": kind, "hits": [before, after]})
            if code == 0:
                bad += 1
        shutil.rmtree(work.parent, ignore_errors=True)
    shutil.rmtree(base.parent, ignore_errors=True)
    total = len(MUTANTS) if not args.only else len(results)
    red = sum(1 for r in results if r["status"] == "red")
    print("MUTANTS %d of %d red, baseline problems/stayed green/skipped/anchor: %d" % (red, total, bad))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1) + "\n")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

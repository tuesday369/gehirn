#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browser run of the REAL /gehirn page with the Rust core: active under the page policy, and the JavaScript fallback in every way the core can fail.

WHAT: starts the real demo server (`python3 -m gehirn demo --live`) and headless Chrome, opens the 3D view and checks, per scenario: which engine the page
      uses (`data-core` and `data-core-reason` on #gh-3d), the CSP violations and page errors the page itself recorded, the number of neurons, the picture
      (the screen position of every neuron) and the firing feed. Scenarios: (1) the repository as it is: the core is ACTIVE, 0 violations, eval() and
      new Function are refused; (2) a changed wasm file, pins untouched: the server refuses it (404), the page falls back (reason fetch); (3) a changed file the
      server serves (its pin edited) but the page refuses: reason hash, nothing is compiled; (4) a file that is not WebAssembly, both pins edited so the hash
      passes: the browser's CompileError, reason compile; (5) the page policy WITHOUT 'wasm-unsafe-eval': CompileError by the policy, reason compile, one
      violation; (6) the bridge file itself is missing: reason bridge, no firing feed (its logic comes with the bridge), same picture. In 2 to 6 the picture must
      equal the picture of 1 exactly.
WHY SO: a core that only works when everything is right would be a risk; the page must show the same brain whichever way it fails. The variants are made in
        throw-away copies of the tree (the repository is never touched), and each one is checked to have changed exactly what it should.
USAGE:  python3 tools/core_page_probe.py --out DIR [--json FILE] [--chrome BIN] [--debug-port N] [--only NAME]
        Exit 0 only when every check passed completely. Lines: `CHECK <name> <passed> von <total> [detail]`.
PITFALLS: needs Chrome/Chromium and one free debug port (default 9371). Software rendering (SwiftShader): nothing here says anything about a graphics card.
"""
import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
_spec = importlib.util.spec_from_file_location("gehirn_brain3d_probe", REPO / "tools" / "brain3d_probe.py")
bp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bp)
shots = bp.shots

SEED = 7


def make_tree(kind):
    """A throw-away copy of the tree with one change; returns (path, what_changed)."""
    tmp = Path(tempfile.mkdtemp(prefix="gehirn-core-tree-"))
    tree = tmp / "tree"
    shutil.copytree(REPO, tree, ignore=shutil.ignore_patterns(".git", "__pycache__", "target", "*.log"))
    static = tree / "gehirn" / "static"
    wasm = static / "gehirn-core.wasm"
    boards = tree / "gehirn" / "boards.py"
    bridge = static / "core-bridge.js"
    server = tree / "gehirn" / "server.py"

    def edit(path, old, new):
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise RuntimeError("the pattern must hit exactly once in %s: %d" % (path.name, text.count(old)))
        path.write_text(text.replace(old, new), encoding="utf-8")

    original = hashlib.sha256(wasm.read_bytes()).hexdigest()
    if kind in ("tampered-404", "tampered-hash"):
        raw = bytearray(wasm.read_bytes())
        raw[len(raw) // 2] ^= 1
        wasm.write_bytes(bytes(raw))
        if kind == "tampered-hash":  # the server is told to serve it; the page still holds the old pin
            edit(boards, original, hashlib.sha256(bytes(raw)).hexdigest())
    elif kind == "broken-file":
        raw = b"this is not a WebAssembly module"
        wasm.write_bytes(raw)
        new = hashlib.sha256(raw).hexdigest()
        edit(boards, original, new)
        edit(bridge, original, new)  # both pins agree with the file, so only the browser's own check can refuse it
    elif kind == "bridge-missing":  # the loader file itself is gone: the dynamic import fails and the page must run on its own JavaScript
        (static / "core-bridge.js").unlink()
    elif kind == "policy-without-token":
        edit(server, "script-src 'nonce-%s' 'wasm-unsafe-eval'; %s", "script-src 'nonce-%s'; %s")
    elif kind != "as-is":
        raise ValueError(kind)
    return (tree if kind != "as-is" else REPO), tmp


def start_demo(cwd):
    proc = subprocess.Popen([sys.executable, "-m", "gehirn", "demo", "--seed", str(SEED), "--live"], cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    port = token = None
    deadline = time.time() + 40
    while time.time() < deadline and not (port and token):
        line = proc.stdout.readline()
        if not line:
            break
        found = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        if found:
            port = int(found.group(1))
        found = re.search(r"enter it on the login page\): (\S+)", line)
        if found:
            token = found.group(1)
    if not (port and token):
        proc.terminate()
        raise RuntimeError("the demo did not print its address and token")
    return proc, port, tuple(shots.login(port, token))


class CoreProbe(bp.Probe):
    def scenario(self, name, kind, expect):
        """expect: dict with core ('wasm'|'js'), reason, violations ('zero'|'one-wasm-eval'). Returns the picture (list of screen positions)."""
        tree, tmp = make_tree(kind)
        proc, port, cookie = start_demo(tree)
        try:
            self.start_chrome()
            self.goto(port, cookie, "/gehirn", "#brain3d")
            # data-feed is the last attribute build() sets before the ready event: the engine is chosen and the neurons are placed
            opened = self.wait_for("(function(){var r=document.getElementById('gh-3d');return !!r&&r.getAttribute('data-state')==='open'&&r.getAttribute('data-feed')!==null})()", 60)
            self.check(name + ": the 3D view opens", 1 if opened else 0, 1)
            if not opened:
                return None
            attrs = self.ev("(function(){var r=document.getElementById('gh-3d');return {core:r.getAttribute('data-core'),reason:r.getAttribute('data-core-reason')||'',"
                            "fallbacks:r.getAttribute('data-core-fallbacks'),feed:r.getAttribute('data-feed')}})()")
            self.check(name + ": engine is " + expect["core"] + (" (reason " + expect["reason"] + ")" if expect["reason"] else ""),
                       (attrs["core"] == expect["core"]) + (attrs["reason"] == expect["reason"]), 2, json.dumps(attrs))
            violations = self.ev("window.__v.slice()")
            errors = self.ev("window.__err.slice()")
            want = [] if expect["violations"] == "zero" else ["script-src wasm-eval"]
            self.check(name + ": CSP violations as expected", 1 if violations == want else 0, 1, json.dumps(violations))
            self.check(name + ": no page errors", 1 if not errors else 0, 1, json.dumps(errors)[:200])
            ids = self.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){return d.punkte.map(function(p){return p.id})})")
            screens = self.ev("(function(ids){return ids.map(function(i){var s=window.gehirn3d.screenOf(i);return s?[Math.round(s.x*1000)/1000,Math.round(s.y*1000)/1000]:null})})(%s)" % json.dumps(ids))
            drawn = sum(1 for s in screens if s)
            self.check(name + ": neurons are placed on the screen", 1 if drawn > 10 and drawn == len(ids) else 0, 1, "%d of %d" % (drawn, len(ids)))
            if expect["core"] == "wasm":
                res = self.ev("performance.getEntriesByType('resource').map(function(e){return e.name.split('/').pop()}).filter(function(n){return /^(core-bridge|gehirn-core)\\./.test(n)})")
                self.check(name + ": the core files came from the same origin", 1 if sorted(res) == ["core-bridge.js", "gehirn-core.js", "gehirn-core.wasm"] else 0, 1, json.dumps(res))
                ctype = self.ev("fetch('gehirn/gehirn-core.wasm',{credentials:'same-origin'}).then(function(r){return r.headers.get('content-type')})")
                self.check(name + ": served as application/wasm", 1 if ctype == "application/wasm" else 0, 1, str(ctype))
                self.check(name + ": the core answered every call (no fallback)", 1 if attrs["fallbacks"] == "0" else 0, 1, str(attrs["fallbacks"]))
            # the firing feed: the live demo writes events; the view polls pulse.json every 5 s (not without the bridge: the engine of the firing logic is part of it)
            if expect.get("feed") == "off":
                self.check(name + ": no firing feed without the bridge, the page still works", 1 if attrs["feed"] == "off" else 0, 1)
                return {"screens": screens, "n": len(ids)}
            polled = self.wait_for("parseInt(document.getElementById('gh-3d').getAttribute('data-feed-polls')||'0')>=2", 40)
            self.check(name + ": the firing feed polls pulse.json", 1 if polled and attrs["feed"] == "on" else 0, 1)
            # the live demo changes a task about every 20 s on a quiet machine, much slower under load: wait up to 150 s and say what the page counted if it fails
            fired = self.wait_for("parseInt(document.getElementById('gh-3d').getAttribute('data-feed-fired')||'0')>=1", 150)
            counted = self.ev("[document.getElementById('gh-3d').getAttribute('data-feed-polls'),document.getElementById('gh-3d').getAttribute('data-feed-fired')]")
            self.check(name + ": at least one neuron fired in the live demo", 1 if fired else 0, 1, "polls %s, fired %s" % tuple(counted))
            if expect["core"] == "wasm":  # the policy keeps refusing eval and new Function while the core runs
                # Runtime.evaluate normally bypasses the page policy; allowUnsafeEvalBlockedByCSP=False makes eval() and new Function obey it like page code
                answer = self.cdp.call("Runtime.evaluate", expression="(function(){var r={};try{(0,eval)('1+1');r.eval=true}catch(e){r.eval=false}try{new Function('return 1')();r.fn=true}catch(e){r.fn=false}"
                                       "return {eval:r.eval,fn:r.fn,v:window.__v.length}})()", returnByValue=True, allowUnsafeEvalBlockedByCSP=False)
                probe = answer["result"].get("value") or {"eval": True, "fn": True}
                self.check(name + ": eval() and new Function are refused", (probe["eval"] is False) + (probe["fn"] is False), 2, json.dumps(probe))
                # twin: the same expression WITHOUT the flag runs (DevTools bypasses the policy), so the check above can tell the difference
                free = self.cdp.call("Runtime.evaluate", expression="(function(){try{(0,eval)('1+1');return true}catch(e){return false}})()", returnByValue=True)
                self.check(name + ": the eval check is able to fail (DevTools bypass lets the same eval run)", 1 if free["result"].get("value") is True else 0, 1)
            return {"screens": screens, "n": len(ids)}
        finally:
            self.stop_chrome()
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            if kind != "as-is":
                shutil.rmtree(tmp, ignore_errors=True)


SCENARIOS = (
    ("core-active", "as-is", {"core": "wasm", "reason": "", "violations": "zero"}),
    ("fallback-changed-file-404", "tampered-404", {"core": "js", "reason": "fetch", "violations": "zero"}),
    ("fallback-changed-file-served", "tampered-hash", {"core": "js", "reason": "hash", "violations": "zero"}),
    ("fallback-not-webassembly", "broken-file", {"core": "js", "reason": "compile", "violations": "zero"}),
    ("fallback-policy-without-token", "policy-without-token", {"core": "js", "reason": "compile", "violations": "one"}),
    ("fallback-bridge-missing", "bridge-missing", {"core": "js", "reason": "bridge", "violations": "zero", "feed": "off"}),
)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--json", default=None)
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9371)
    ap.add_argument("--only", default=None)
    args = ap.parse_args(argv)
    args.gl = "swiftshader"
    args.shots = str(Path(args.out) / "shots")
    args.seed = SEED
    Path(args.out).mkdir(parents=True, exist_ok=True)
    probe = CoreProbe(args)
    reference = None
    try:
        for name, kind, expect in SCENARIOS:
            if args.only and args.only != name and name != "core-active":
                continue
            got = probe.scenario(name, kind, expect)
            if name == "core-active":
                reference = got
            elif got is not None and reference is not None:
                same = got["screens"] == reference["screens"]
                probe.check(name + ": the picture equals the picture of the core (every neuron, 0.001 px)", 1 if same and got["n"] == reference["n"] else 0, 1,
                            "%d neurons" % got["n"])
    finally:
        probe.stop_chrome()
    bad = [r for r in probe.results if r["passed"] != r["total"]]
    print("CORE-PAGE-PROBE %d checks, %d not complete" % (len(probe.results), len(bad)))
    if args.json:
        Path(args.json).write_text(json.dumps({"results": probe.results}, indent=1) + "\n")
    return 0 if not bad and reference is not None else 1


if __name__ == "__main__":
    sys.exit(main())

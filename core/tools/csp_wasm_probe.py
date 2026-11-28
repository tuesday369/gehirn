#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure whether WebAssembly loads under the CSP of the graph page and which is the smallest loosening that makes it load.

WHAT: starts a loopback server that answers with the REAL header `gehirn.server.csp(nonce)` (as it is, or with the source `'wasm-unsafe-eval'`
      taken out, or with another source in its place), serves a nonce'd module page that loads gehirn-core.wasm through gehirn-core.js, opens each variant
      in headless Chrome over the DevTools protocol and counts the page's own `securitypolicyviolation` events.
WHY SO: WebAssembly compilation is governed by `script-src`: without `'wasm-unsafe-eval'` (or the far broader `'unsafe-eval'`) Chrome refuses to
        compile a module. That the real policy of the page (nonce + `'wasm-unsafe-eval'`) lets the module run, that the same policy WITHOUT the token blocks
        it (the control) and that the token does not re-enable eval() and new Function is a browser fact, so it is measured (pattern: tools/csp_probe.py of
        strand S0). The measurement came first (core/README.md, decision template); since the policy has the token, the "real" variants run the real header.
USAGE:  python3 core/tools/csp_wasm_probe.py --wasm FILE.wasm [--chrome BIN] [--debug-port N] [--json OUT] [--rot]
        Exit 0 = every "works" variant ran with 0 violations and the right answers, every "blocked" variant had >= 1 violation and no result.
        --rot: red proof of the probe itself: the "real-policy" variant loses its token while still expected to work; the verdict must be NOT OK (exit 1).
PITFALLS: needs Google Chrome or Chromium (tested with 156). The expected answers are fixed constants of the contract (place of the first golden
          point, sha256 of "abc"). A "works" result next to blind controls proves nothing: the controls (no nonce, no token) must show violations.
"""
import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parent
REPO = CORE.parent


sys.path.insert(0, str(REPO))
from gehirn import server as gserver  # noqa: E402  the real CSP builder

_spec = importlib.util.spec_from_file_location("gehirn_screenshots", REPO / "tools" / "screenshots.py")
shots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shots)

RECORDER = ("window.__v=[];document.addEventListener('securitypolicyviolation',function(e){window.__v.push("
            "e.violatedDirective+' '+(e.blockedURI||'inline'))});")
MODULE = """import { loadCore } from './gehirn-core.js';
const mode = new URLSearchParams(location.search).get('m') || 'wasm';
try {
  const core = await loadCore(mode === 'wasm-wrong-mime' ? '/core/gehirn-core.wasm.txt' : '/core/gehirn-core.wasm');
  window.__r = { place: core.place('a', 0, 0, 5), sha: core.sha256('abc') };
} catch (e) { window.__r = null; window.__e = String(e).slice(0, 240); }
"""
EVAL_PAGE = """const r = {};
try { (0, eval)('1+1'); r.eval = true; } catch (e) { r.eval = false; }
try { new Function('return 1')(); r.fn = true; } catch (e) { r.fn = false; }
window.__r = r;
"""
WANT_PLACE = [-0.489193037, 0.180105298, 0.902867914]  # golden point 6 (task-frontal-left-first), checked to 1e-6; the sha is exact
WANT_SHA = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

REAL = "<the real policy, unchanged>"
# (name, extra script-src source or REAL, expectation, page kind)
#   works   -> 0 violations and the right answers
#   blocked -> >= 1 violation and no result
#   eval-blocked -> the page ran, eval() and new Function were refused (result.eval == false, result.fn == false) and violations were recorded
VARIANTS = (
    ("real-policy", REAL, "works", "wasm"),
    ("real-policy-wrong-mime", REAL, "works", "wasm-wrong-mime"),
    ("real-policy-keeps-eval-blocked", REAL, "eval-blocked", "eval"),
    ("policy-without-token", "", "blocked", "wasm"),
    ("strict-dynamic-instead-of-token", "'strict-dynamic'", "blocked", "wasm"),
    ("unsafe-eval-instead-of-token-too-broad", "'unsafe-eval'", "works", "wasm"),
    ("control-no-nonce", REAL, "blocked", "wasm-nonce-less"),
)


def header(nonce, extra):
    value = gserver.csp(nonce)
    if extra == REAL:
        return value
    value = value.replace(" 'wasm-unsafe-eval'", "")  # the control: the policy as it was before the source was added
    if extra:
        value = value.replace("script-src 'nonce-%s'" % nonce, "script-src 'nonce-%s' %s" % (nonce, extra))
    return value


def page(kind, nonce):
    head = '<script nonce="%s">%s</script>' % (nonce, RECORDER)
    if kind == "eval":
        return head + '<script nonce="%s">%s</script>' % (nonce, EVAL_PAGE)
    if kind == "wasm-nonce-less":
        return head + '<script type="module" src="/m.js?m=wasm"></script>'
    return head + '<script type="module" nonce="%s" src="/m.js?m=%s"></script>' % (nonce, kind)


def make_handler(wasm_path, variants):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            name, _, query = self.path.partition("?")
            name = name.lstrip("/")
            if name.startswith("page/"):
                index = int(name[5:])
                vname, extra, _expect, kind = variants[index]
                nonce = gserver.new_nonce()
                body = ("<!doctype html><title>probe</title>" + page(kind, nonce)).encode()
                return self._send(body, "text/html; charset=utf-8", header(nonce, extra))
            if name == "m.js":
                return self._send(MODULE.encode(), "text/javascript; charset=utf-8")
            if name == "core/gehirn-core.js":
                return self._send((CORE / "gehirn-core.js").read_bytes(), "text/javascript; charset=utf-8")
            if name == "gehirn-core.js":
                return self._send((CORE / "gehirn-core.js").read_bytes(), "text/javascript; charset=utf-8")
            if name == "core/gehirn-core.wasm":
                return self._send(Path(wasm_path).read_bytes(), "application/wasm")
            if name == "core/gehirn-core.wasm.txt":
                return self._send(Path(wasm_path).read_bytes(), "text/plain")
            self.send_response(404)
            self.end_headers()

        def _send(self, body, ctype, csp=None):
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if csp:
                self.send_header("Content-Security-Policy", csp)
            self.end_headers()
            self.wfile.write(body)
    return H


def right_answers(result):
    return bool(result) and result.get("sha") == WANT_SHA and all(abs(a - b) <= 1e-6 for a, b in zip(result.get("place", []), WANT_PLACE)) and len(result.get("place", [])) == 3


def verdict(results):
    problems = []
    for r in results:
        if r["expect"] == "works":
            if r["violations"]:
                problems.append("%s: %d violation(s): %s" % (r["name"], len(r["violations"]), r["violations"][0]))
            if not right_answers(r["result"]):
                problems.append("%s: module did not give the right answers (%s)" % (r["name"], r["error"]))
        elif r["expect"] == "blocked":
            if not r["violations"]:
                problems.append("%s: control shows 0 violations (counter blind or policy too loose)" % r["name"])
            if r["result"]:
                problems.append("%s: the module ran although it should be blocked" % r["name"])
        elif r["expect"] == "eval-blocked":
            if not (r["result"] and r["result"].get("eval") is False and r["result"].get("fn") is False and r["violations"]):
                problems.append("%s: eval() and new Function were not both refused with recorded violations (%s)" % (r["name"], r["result"]))
    return (not problems), "; ".join(problems) or "all variants as expected"


def run(args):
    variants = list(VARIANTS)
    if args.rot:  # red proof of the probe: the real-policy variant loses its token but is still expected to work
        variants = [(n, "" if n == "real-policy" else e, x, k) for n, e, x, k in variants]
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(args.wasm, variants))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    profile = tempfile.mkdtemp(prefix="gehirn-csp-wasm-")
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                               "--user-data-dir=" + profile, "--remote-debugging-port=%d" % args.debug_port, "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        cdp = shots.Cdp(args.debug_port)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        for index, (name, extra, expect, _kind) in enumerate(variants):
            cdp.call("Page.navigate", url="http://127.0.0.1:%d/page/%d" % (port, index))
            cdp.wait(3)
            got = cdp.call("Runtime.evaluate", expression="JSON.stringify({v:window.__v||null,r:window.__r||null,e:window.__e||null})", returnByValue=True)
            data = json.loads(got["result"]["value"])
            results.append({"name": name, "extra_source": extra, "expect": expect, "violations": data["v"] or [], "result": data["r"], "recorder": data["v"] is not None,
                            "error": data["e"]})
    finally:
        chrome.terminate()
        httpd.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--wasm", required=True)
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9367)
    ap.add_argument("--json", default=None)
    ap.add_argument("--rot", action="store_true")
    args = ap.parse_args(argv)
    results = run(args)
    ok, text = verdict(results)
    for r in results:
        print("%-40s extra=%-24s expect=%-12s violations=%d result=%s error=%s" % (r["name"], (r["extra_source"] or "-")[:24], r["expect"], len(r["violations"]), json.dumps(r["result"]), r["error"]))
        for v in r["violations"][:3]:
            print("    violation: %s" % v)
    print("CSP-WASM-PROBE%s verdict=%s: %s" % (" (rot proof)" if args.rot else "", "OK" if ok else "NOT OK", text))
    if args.json:
        Path(args.json).write_text(json.dumps({"ok": ok, "text": text, "results": results}, indent=1) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

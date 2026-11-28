# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measure whether three.js loads as an ES module under the CSP of the graph page (script-src 'nonce-...' only).

WHAT: starts a tiny loopback server that answers with the REAL header `gehirn.server.csp(nonce)`, serves pages that load a vendored three.js
      (a directory with three.module.js, three.core.js and OrbitControls.js) through a nonce'd `<script type="module">`, opens each page in
      headless Chrome over the DevTools protocol and counts the `securitypolicyviolation` events the page itself records.
WHY SO: the graph page may only run scripts that carry its per-answer nonce, and we do not want to weaken that. ES modules pull more files
        in with `import`; whether the nonce carries over to those imports (and to an import map) is a browser fact, so it is measured, not
        assumed. Uses the DevTools client of tools/screenshots.py, standard library only.
USAGE:  python3 tools/csp_probe.py --three-dir DIR [--chrome BIN] [--debug-port N] [--csp-mode current|strict-dynamic] [--json OUT]
        DIR holds three.module.js, three.core.js, OrbitControls.js (the vendored files, nothing else is read).
        Exit 0 = the verdict holds: every "works" variant had 0 violations and every control variant had at least 1.
PITFALLS: needs Google Chrome or Chromium. A "works" result with a control variant that also shows 0 violations proves nothing (the counter would
          be blind), so the verdict demands the controls. WebGL is reported separately and does NOT decide the CSP verdict (headless Chrome
          without a GPU may have none).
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

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from gehirn import server as gserver  # noqa: E402  the real CSP builder

NEEDED = ("three.module.js", "three.core.js", "OrbitControls.js")
# The recorder is a classic inline script WITH the nonce; it must run before any module so no event is missed.
RECORDER = ("window.__v=[];document.addEventListener('securitypolicyviolation',function(e){window.__v.push("
            "e.violatedDirective+' '+(e.blockedURI||'inline'))});")
MODULE_RELATIVE = """import * as THREE from './three.module.js';
const scene = new THREE.Scene();
scene.add(new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial()));
let late = false;
try { await import('./three.core.js'); late = true; } catch (e) { late = false; }
let gl = false;
try { const r = new THREE.WebGLRenderer({canvas: document.createElement('canvas')}); gl = !!r.getContext(); r.dispose(); } catch (e) { gl = false; }
window.__r = {rev: THREE.REVISION, scene: scene.children.length, dynamic_import: late, webgl: gl};
"""
MODULE_ORBIT = """try {
  const THREE = await import('three');
  const {OrbitControls} = await import('./OrbitControls.js');
  const c = new OrbitControls(new THREE.PerspectiveCamera(50, 1, 0.1, 100), document.createElement('div'));
  window.__r = {rev: THREE.REVISION, orbit: typeof c.update === 'function'};
} catch (e) { window.__r = null; window.__e = String(e).slice(0, 200); }
"""
VARIANTS = (  # (name, expectation, page body builder key)
    ("module-relative", "works"),
    ("module-importmap-orbit", "works"),
    ("control-no-nonce", "blocked"),  # the same module script WITHOUT its nonce: the policy must refuse it
    ("control-importmap-no-nonce", "blocked"),  # an import map WITHOUT its nonce: the policy must refuse it, the bare import then fails
)


def page(variant, nonce):
    """HTML of one variant. The recorder always carries the nonce; the control variants drop exactly one nonce."""
    head = '<script nonce="%s">%s</script>' % (nonce, RECORDER)
    if variant == "module-relative":
        return head + '<script type="module" nonce="%s" src="/m1.js"></script>' % nonce
    if variant == "module-importmap-orbit":
        return (head + '<script type="importmap" nonce="%s">{"imports":{"three":"/three.module.js","/build/three.module.js":"/three.module.js"}}</script>' % nonce
                + '<script type="module" nonce="%s" src="/m2.js"></script>' % nonce)
    if variant == "control-no-nonce":
        return head + '<script type="module" src="/m1.js"></script>'
    if variant == "control-importmap-no-nonce":
        return (head + '<script type="importmap">{"imports":{"three":"/three.module.js","/build/three.module.js":"/three.module.js"}}</script>'
                + '<script type="module" nonce="%s" src="/m2.js"></script>' % nonce)
    raise ValueError(variant)


def csp_header(nonce, mode):
    """The policy under test: the real one, or the real one plus 'strict-dynamic' (only if the plain one fails)."""
    value = gserver.csp(nonce)
    if mode == "strict-dynamic":
        value = value.replace("script-src 'nonce-%s'" % nonce, "script-src 'nonce-%s' 'strict-dynamic'" % nonce)
    elif mode != "current":
        raise ValueError(mode)
    return value


def verdict(results):
    """(ok, text). ok only if every 'works' variant has 0 violations and a result, and every 'blocked' control has >= 1 violation."""
    problems = []
    for r in results:
        if r["expect"] == "works":
            if r["violations"]:
                problems.append("%s: %d violation(s): %s" % (r["name"], len(r["violations"]), r["violations"][0]))
            if not r.get("result"):
                problems.append("%s: module did not run" % r["name"])
        elif not r["violations"]:
            problems.append("%s: control shows 0 violations (counter blind or policy too loose)" % r["name"])
    return (not problems), "; ".join(problems) or "all variants as expected"


def make_handler(three_dir, mode, state):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            name = self.path.split("?")[0].lstrip("/")
            if name.startswith("page/"):
                nonce = gserver.new_nonce()
                body = ("<!doctype html><title>probe</title>" + page(name[5:], nonce)).encode()
                return self._send(body, "text/html; charset=utf-8", csp_header(nonce, mode))
            files = {"m1.js": MODULE_RELATIVE.encode(), "m2.js": MODULE_ORBIT.encode()}
            if name in files:
                return self._send(files[name], "text/javascript; charset=utf-8")
            if name in NEEDED:
                return self._send((Path(three_dir) / name).read_bytes(), "text/javascript; charset=utf-8")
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


def run(args):
    spec = importlib.util.spec_from_file_location("gehirn_screenshots", REPO / "tools" / "screenshots.py")
    shots = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shots)
    for n in NEEDED:
        if not (Path(args.three_dir) / n).is_file():
            raise SystemExit("missing %s in %s" % (n, args.three_dir))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(args.three_dir, args.csp_mode, {}))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    profile = tempfile.mkdtemp(prefix="gehirn-csp-")
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                               "--user-data-dir=" + profile, "--remote-debugging-port=%d" % args.debug_port, "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        cdp = shots.Cdp(args.debug_port)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        for name, expect in VARIANTS:
            cdp.call("Page.navigate", url="http://127.0.0.1:%d/page/%s" % (port, name))
            cdp.wait(3)
            got = cdp.call("Runtime.evaluate", expression="JSON.stringify({v:window.__v||null,r:window.__r||null,e:window.__e||null})", returnByValue=True)
            data = json.loads(got["result"]["value"])
            results.append({"name": name, "expect": expect, "violations": data["v"] or [], "result": data["r"], "recorder": data["v"] is not None, "error": data["e"]})
    finally:
        chrome.terminate()
        httpd.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--three-dir", required=True)
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9351)
    ap.add_argument("--csp-mode", default="current", choices=("current", "strict-dynamic"))
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    results = run(args)
    ok, text = verdict(results)
    for r in results:
        print("%-28s expect=%-7s violations=%d result=%s error=%s" % (r["name"], r["expect"], len(r["violations"]), json.dumps(r["result"]), r["error"]))
        for v in r["violations"][:3]:
            print("    violation: %s" % v)
    print("CSP-PROBE mode=%s verdict=%s: %s" % (args.csp_mode, "OK" if ok else "NOT OK", text))
    if args.json:
        Path(args.json).write_text(json.dumps({"mode": args.csp_mode, "ok": ok, "text": text, "results": results}, indent=1) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real-browser probe of the coding window: hostile answer under the real CSP, with a counter that is proven not blind.

WHAT: starts a loopback server that answers with the REAL header `gehirn.server.csp(nonce)`, serves a small page that loads gehirn/static/workwin.js
      (script tag with the nonce), fetches a hostile work answer from a route shaped like /gehirn/work/<id>.json and draws it with the window's own
      `mount`. Headless Chrome opens the page over the DevTools protocol; the probe reads what happened: policy violations, whether any payload ran
      (`window.__x`), elements and event-handler attributes the payloads could have produced, and the page text. Variants: `english`, `german`
      (language switch by the `gehirn:langchange` event), `privacy`, and `mutant` (a copy of the script whose text setter writes HTML; the SAME payloads).
WHY SO: the fake DOM of the unit tests is no browser. Here the real HTML parser and the real CSP are in play. The mutant must produce hits, or the
        counters are blind and the other variants prove nothing.
USAGE:  python3 tools/workwin_browser_probe.py [--chrome BIN] [--debug-port N] [--json OUT]       exit 0 only if the verdict holds
PITFALLS: needs Google Chrome or Chromium; the variants share one browser. Everything is invented; no file of the host is read besides the script.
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

SCRIPT = REPO / "gehirn" / "static" / "workwin.js"
SETTER = "function setText(node, text) { node.textContent = String(text); }"
POINT = "a1b2c3d4e5f60"
PAYLOADS = ["<script>window.__x=1</script>", "<img src=x onerror=\"window.__x=1\">", "\"><svg onload=\"window.__x=1\">", "<a href=\"javascript:window.__x=1\">go</a>",
            "</style><script>window.__x=1</script>", "<iframe srcdoc=\"<script>parent.__x=1</script>\"></iframe>", "<details open ontoggle=\"window.__x=1\">"]
VARIANTS = (("english", "works"), ("german", "works"), ("privacy", "works"), ("mutant", "blocked"))
RECORDER = ("window.__v=[];document.addEventListener('securitypolicyviolation',function(e){window.__v.push(e.violatedDirective+' '+(e.blockedURI||'inline'))});")


def hostile_answer():
    steps = [{"at": "2026-10-25T20:30:%02d" % i, "kind": "step", "art": "step", "text": PAYLOADS[i % len(PAYLOADS)]} for i in range(len(PAYLOADS))]
    diff = {"cut": False, "unrecognised_lines": 0, "files": [{"path": PAYLOADS[1], "hunks": [{"old": [1, 1], "new": [1, 2], "lines": [[" ", PAYLOADS[0]], ["+", PAYLOADS[3]]]}]}]}
    gates = {"branch": None, "items": [{"gate": "T%d" % (i + 1), "result": "pass", "count": PAYLOADS[i % len(PAYLOADS)], "proof": "unknown"} for i in range(6)]}
    return {"v": 1, "id": POINT, "name": PAYLOADS[1], "agent": PAYLOADS[2], "l": "fresh", "la": 1, "stand": "2026-10-25T20:38:00", "observed": [PAYLOADS[5]],
            "not_observed": [PAYLOADS[6]], "steps": steps, "steps_unrecognised": 0, "steps_too_long": 0, "steps_future": 0, "steps_cut": False,
            "files": [{"path": PAYLOADS[1], "add": 1, "del": 0}], "diff": diff, "gates": gates, "has_stream": True}


def page(variant, nonce):
    start = "window.__x=0;"
    if variant == "german":
        start += "window.gehirnLang='en';"
    run = ("var w=GehirnWorkWin.mount(window,document.getElementById('box'),{privacy:%s});" % ("true" if variant == "privacy" else "false") +
           "w.load('%s').then(function(){%s window.__done=1;});" % (POINT, "window.gehirnLang='de';window.dispatchEvent(new Event('gehirn:langchange'));" if variant == "german" else ""))
    return ('<!doctype html><title>probe</title><div id="box"></div><script nonce="%s">%s%s</script><script nonce="%s" src="/workwin.js"></script>'
            '<script nonce="%s">%s</script>' % (nonce, RECORDER, start, nonce, nonce, run))


def read_state(cdp):
    expr = ("JSON.stringify({v:window.__v||null,x:window.__x,done:window.__done||0,text:document.getElementById('box').textContent,"
            "bad:document.querySelectorAll('#box script,#box img,#box iframe,#box svg,#box a,#box details,#box object,#box embed').length,"
            "handlers:Array.from(document.querySelectorAll('#box *')).filter(function(e){return Array.from(e.attributes).some(function(a){return /^on/i.test(a.name)})}).length,"
            "nodes:document.querySelectorAll('#box *').length})")
    return json.loads(cdp.call("Runtime.evaluate", expression=expr, returnByValue=True)["result"]["value"])


def hits(state):
    """Every sign that foreign text became markup or code: violations, a payload that ran, elements and handler attributes made from payloads."""
    return len(state["v"] or []) + (1 if state["x"] else 0) + state["bad"] + state["handlers"]


def verdict(results):
    """(ok, text). Every 'works' variant: done, 0 hits and the payload visible as TEXT (except privacy); the 'blocked' mutant: at least 1 hit."""
    problems = []
    for r in results:
        s = r["state"]
        if r["expect"] == "works":
            if not s["done"]:
                problems.append("%s: the window did not finish" % r["name"])
            if hits(s):
                problems.append("%s: %d hit(s)" % (r["name"], hits(s)))
            if r["name"] != "privacy" and PAYLOADS[1] not in s["text"]:
                problems.append("%s: the payload is not visible as text (nothing was drawn?)" % r["name"])
            if r["name"] == "german" and ("Schritt" not in s["text"] or "frisch" not in s["text"]):
                problems.append("german: the language switch did not redraw")
        elif not hits(s):
            problems.append("%s: the mutant shows 0 hits (counter blind)" % r["name"])
    return (not problems), "; ".join(problems) or "all variants as expected"


def make_handler(state):
    mutant = SCRIPT.read_text(encoding="utf-8")
    if mutant.count(SETTER) != 1:
        raise SystemExit("the mutation must hit exactly one place in workwin.js")
    mutant = mutant.replace(SETTER, "function setText(node, text) { node.innerHTML = String(text); }")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if path.endswith("/gehirn/work/%s.json" % POINT):  # the script asks relative to the page, like the real page does
                return self._send(json.dumps(hostile_answer()).encode(), "application/json")
            if path.startswith("/page/"):
                nonce = gserver.new_nonce()
                return self._send(page(path[6:], nonce).encode(), "text/html; charset=utf-8", gserver.csp(nonce))
            if path == "/workwin.js":
                variant = self.headers.get("Referer", "")
                return self._send((mutant if variant.endswith("/page/mutant") else SCRIPT.read_text(encoding="utf-8")).encode(), "text/javascript; charset=utf-8")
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
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler({}))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    profile = tempfile.mkdtemp(prefix="gehirn-ww-")
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--user-data-dir=" + profile, "--remote-debugging-port=%d" % args.debug_port, "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    results = []
    try:
        cdp = shots.Cdp(args.debug_port)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        for name, expect in VARIANTS:
            cdp.call("Page.navigate", url="http://127.0.0.1:%d/page/%s" % (port, name))
            cdp.wait(2.5)
            results.append({"name": name, "expect": expect, "state": read_state(cdp)})
    finally:
        chrome.terminate()
        httpd.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9362)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    results = run(args)
    ok, text = verdict(results)
    for r in results:
        s = r["state"]
        print("%-8s expect=%-7s done=%s hits=%d (violations=%d ran=%s bad=%d handlers=%d) nodes=%d" % (r["name"], r["expect"], s["done"], hits(s), len(s["v"] or []), s["x"], s["bad"], s["handlers"], s["nodes"]))
        for v in (s["v"] or [])[:2]:
            print("    violation: %s" % v)
    print("WORKWIN-PROBE verdict=%s: %s" % ("OK" if ok else "NOT OK", text))
    if args.json:
        Path(args.json).write_text(json.dumps({"ok": ok, "text": text, "results": results}, indent=1) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

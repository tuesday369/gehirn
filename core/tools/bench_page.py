#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Speed of `layoutAll` in headless Chrome: the JavaScript layout of brain3d.js against the Rust core, under the REAL page policy.

WHAT: starts a loopback server that sends the real header `gehirn.server.csp(nonce)`, serves a module page that imports gehirn/static/brain3d.js, core-bridge.js,
      gehirn-core.js, firing.js and the shared measuring code core/tools/layout_bench.mjs, loads the pinned wasm file, and runs the same measurement as the node tool
      (50 / 500 / 2000 points, 40 runs per case, median and P90, plus the start cost). Prints the table and saves the JSON.
WHY SO: the page runs in the browser, not in node; Chrome's V8 and its timer coarsening are what a user gets. It is a HINT only: headless Chrome with the software renderer
        (SwiftShader), one machine, no GPU involved in layoutAll -- the numbers say nothing about a graphics card or other devices.
USAGE:  python3 core/tools/bench_page.py [--out FILE.json] [--runs N] [--chrome BIN] [--debug-port N]
PITFALLS: needs Chrome/Chromium; the wasm file must be the vendored one (the page checks the pin and refuses to measure otherwise). Do not run on a loaded machine.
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
REPO = HERE.parent.parent
STATIC = REPO / "gehirn" / "static"
sys.path.insert(0, str(REPO))
from gehirn import server as gserver  # noqa: E402  the real policy

_spec = importlib.util.spec_from_file_location("gehirn_screenshots", REPO / "tools" / "screenshots.py")
shots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(shots)

MODULE = """import * as B from '/static/brain3d.js';
import * as CB from '/static/core-bridge.js';
import * as F from '/static/firing.js';
import * as BENCH from '/tools/layout_bench.js';
try {
  const SHELL = await import('/static/gehirn-core.js');
  const wasm = new Uint8Array(await (await fetch('/static/gehirn-core.wasm', { credentials: 'same-origin' })).arrayBuffer());
  const loaded = await CB.loadCoreVerified({ fetchBytes: async () => wasm, importShell: async () => SHELL });
  if (loaded.state !== 'wasm') { throw new Error('core did not load: ' + loaded.reason); }
  const js = { layoutAll: B.layoutAll, firing: F };
  const engine = CB.createEngine(loaded.core, js);
  const now = () => performance.now();
  const runs = parseInt(new URLSearchParams(location.search).get('runs') || '40', 10);
  const layout = BENCH.measureLayout({ js, engine, now, runs });
  const start = await BENCH.measureStart({ CB, shell: SHELL, wasm, now });
  window.__bench = { layout, start, wasm_bytes: wasm.length, agent: navigator.userAgent, cores: navigator.hardwareConcurrency };
} catch (e) { window.__bench = { error: String(e).slice(0, 300) }; }
"""
RECORDER = ("window.__v=[];document.addEventListener('securitypolicyviolation',function(e){window.__v.push("
            "e.violatedDirective+' '+(e.blockedURI||'inline'))});")


def make_handler(runs):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            name = self.path.split("?")[0]
            if name == "/bench":
                nonce = gserver.new_nonce()
                body = ("<!doctype html><title>bench</title><script nonce=\"%s\">%s</script><script type=\"module\" nonce=\"%s\" src=\"/m.js?runs=%d\"></script>"
                        % (nonce, RECORDER, nonce, runs)).encode()
                return self._send(body, "text/html; charset=utf-8", gserver.csp(nonce))
            if name == "/m.js":
                return self._send(MODULE.encode(), "text/javascript; charset=utf-8")
            if name == "/tools/layout_bench.js":
                return self._send((HERE / "layout_bench.mjs").read_bytes(), "text/javascript; charset=utf-8")
            if name.startswith("/static/") and "/" not in name[8:] and (STATIC / name[8:]).is_file():
                data = (STATIC / name[8:]).read_bytes()
                return self._send(data, "application/wasm" if name.endswith(".wasm") else "text/javascript; charset=utf-8")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=None)
    ap.add_argument("--runs", type=int, default=40)
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9377)
    args = ap.parse_args(argv)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(args.runs))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    profile = tempfile.mkdtemp(prefix="gehirn-bench-")
    chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--user-data-dir=" + profile,
                               "--remote-debugging-port=%d" % args.debug_port, "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        cdp = shots.Cdp(args.debug_port)
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Page.navigate", url="http://127.0.0.1:%d/bench" % httpd.server_address[1])
        result = None
        for _ in range(120):
            cdp.wait(1)
            got = cdp.call("Runtime.evaluate", expression="JSON.stringify({b:window.__bench||null,v:window.__v||null})", returnByValue=True)
            data = json.loads(got["result"]["value"])
            if data["b"]:
                result = data
                break
    finally:
        chrome.terminate()
        httpd.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    if not result or "error" in result["b"]:
        print("bench failed:", result)
        return 1
    b = result["b"]
    load = Path("/proc/loadavg").read_text().split()[0] if Path("/proc/loadavg").exists() else "?"
    print("layoutAll in headless Chrome (software renderer; a HINT, not a statement about a graphics card), %d runs per case, median / P90 in ms, load %s" % (args.runs, load))
    for row in b["layout"]:
        print("%5d points: JS %.3f / %.3f   core %.3f / %.3f   ratio of medians %.2f   same answer: %s" % (
            row["points"], row["js"]["median"], row["js"]["p90"], row["core"]["median"], row["core"]["p90"], row["ratio_of_medians"], row["equal"]))
    s = b["start"]
    print("start cost: pin check %.2f ms, whole load %.2f ms (medians of 30); CSP violations: %s" % (
        s["sha256_pin_check_ms"]["median"], s["whole_load_ms_with_pin_check_compile_selftest"]["median"], result["v"]))
    if args.out:
        Path(args.out).write_text(json.dumps({"load_average_1min": load, "csp_violations": result["v"], **b}, indent=1) + "\n")
    return 0 if all(r["equal"] for r in b["layout"]) and not result["v"] else 1


if __name__ == "__main__":
    sys.exit(main())

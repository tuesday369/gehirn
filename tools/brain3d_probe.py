# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browser probe of the "Brain 3D" view: the page loads under the nonce CSP, the canvas draws, the view reacts to drag, wheel, keys and taps.

WHAT: starts the REAL demo (`python3 -m gehirn demo`) or a big synthetic folder (`serve --root`), opens /gehirn in headless Chrome over the DevTools
      protocol, presses the "Brain 3D" button and checks: 0 `securitypolicyviolation` events and 0 page errors (and, as a control, >= 1 violation when the
      module tag loses its nonce); the canvas draws (pixel statistics read in the same task as the render); a drag, a wheel step and the keys change the
      picture, `0` brings the first picture back; a tap selects the neuron under it (also 10 px beside it); the list holds the same neurons (N of N);
      the privacy view leaves 0 real names in the view; reduced motion draws no animation frames; the 412 x 915 phone viewport (touch, DPR 2.625) is
      usable; a big graph is cut by the level of detail; collective nodes (scenario fold: ONE node for a crowded topic, its tasks folded away, the status line,
      the link in the panel, the line-type filter, the search, the gate ring and the firing of a folded task); the frame times of a 10 s turn are
      measured. Saves screenshots.
WHY SO: the canvas cannot be read like the DOM, so the view keeps test hooks (`window.gehirn3d.pixelStats`, `.screenOf`, `.cameraInfo`) and writes its
        state as data-* attributes. Every absence check has a twin that proves the thing CAN happen (names found with the privacy view off, violations
        with the nonce removed, a changed hash after a drag while two reads without input are equal).
USAGE:  python3 tools/brain3d_probe.py --out DIR [--json FILE] [--shots DIR] [--chrome BIN] [--gl swiftshader|gpu] [--big N] [--skip-big] [--only demo|big|fold]
        Exit 0 only when every check passed completely. Lines: `CHECK <name> <passed> von <total> [detail]`.
PITFALLS: needs Chrome/Chromium and a free port pair (9361, 9362). Without a GPU, headless Chrome renders WebGL with SwiftShader (software): the frame
          times then say nothing about a graphics card -- the probe prints the renderer string next to them. The screenshots are made from invented
          demo data; look at every one of them before it is used anywhere.
"""
import argparse
import base64
import http.client
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
spec = importlib.util.spec_from_file_location("gehirn_screenshots", REPO / "tools" / "screenshots.py")
shots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shots)

RECORDER = """
window.__v=[];window.__err=[];
document.addEventListener('securitypolicyviolation',function(e){window.__v.push(e.violatedDirective+' '+(e.blockedURI||'inline'))});
window.addEventListener('error',function(e){window.__err.push(String(e.message))});
var __ce=console.error;console.error=function(){window.__err.push('console.error '+Array.prototype.map.call(arguments,String).join(' ').slice(0,160));return __ce.apply(console,arguments)};
window.addEventListener('unhandledrejection',function(e){window.__err.push('rejection '+String(e.reason))});
"""


# the text of the 3D view without the name labels and the tooltip (they are rebuilt with every frame and depend on timing), plus the label of the view button
TEXT_WITHOUT_LABELS = ("(function(){var c=document.getElementById('gh-3d').cloneNode(true);Array.prototype.forEach.call(c.querySelectorAll('.b3-labels,.b3-tip'),"
                       "function(e){e.remove()});return c.textContent+' '+document.getElementById('gh-3d-open').textContent})()")


class Probe:
    def __init__(self, args):
        self.args = args
        self.results = []
        self.profile = tempfile.mkdtemp(prefix="gehirn-b3-")
        self.chrome = None
        self.cdp = None

    # ---------------------------------------------------------------- chrome
    def start_chrome(self, width=1440, height=900, dpr=1, mobile=False, reduced=False, mode=None):
        self.stop_chrome()
        flags = ["--headless=new", "--no-sandbox", "--hide-scrollbars", "--user-data-dir=" + self.profile, "--remote-debugging-port=%d" % self.args.debug_port,
                 "--window-size=%d,%d" % (width, height)]
        if self.args.gl == "gpu":
            flags += ["--use-gl=angle", "--use-angle=gl", "--ignore-gpu-blocklist", "--enable-gpu-rasterization", "--enable-zero-copy"]
        else:
            flags += ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        self.chrome = subprocess.Popen([self.args.chrome] + flags + ["about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.cdp = shots.Cdp(self.args.debug_port)
        c = self.cdp
        c.call("Page.enable")
        c.call("Network.enable")
        c.call("Runtime.enable")
        c.call("Page.addScriptToEvaluateOnNewDocument", source=RECORDER)
        c.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=dpr, mobile=mobile)
        if mobile:
            c.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        if reduced:
            c.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])

    def stop_chrome(self):
        if self.chrome is not None:
            self.chrome.terminate()
            try:
                self.chrome.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.chrome.kill()
            self.chrome = None
            time.sleep(0.5)
            shutil.rmtree(self.profile, ignore_errors=True)
            self.profile = tempfile.mkdtemp(prefix="gehirn-b3-")

    def ev(self, expression):
        r = self.cdp.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError("page script failed: %s" % json.dumps(r["exceptionDetails"])[:300])
        return r["result"].get("value")

    def wait_for(self, expression, timeout=40.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.ev(expression):
                    return True
            except RuntimeError:
                pass
            self.cdp.wait(0.4)
        return False

    def goto(self, port, cookie, route, hash_=""):
        name, value = cookie
        self.cdp.call("Network.setCookie", name=name, value=value, url="http://127.0.0.1:%d/" % port)
        # the page follows the language of the browser since the language switch; the checks read English labels
        self.cdp.call("Network.setCookie", name="gehirn_lang", value="en", url="http://127.0.0.1:%d/" % port)
        self.cdp.call("Page.navigate", url="http://127.0.0.1:%d%s%s" % (port, route, hash_))
        self.wait_for("document.readyState==='complete'", 20)

    # ---------------------------------------------------------------- input
    def mouse(self, kind, x, y, **kw):
        params = {"type": kind, "x": x, "y": y, "button": kw.get("button", "none"), "buttons": kw.get("buttons", 0), "clickCount": kw.get("click", 0)}
        if "dy" in kw:
            params.update(deltaX=0, deltaY=kw["dy"])
        self.cdp.call("Input.dispatchMouseEvent", **params)

    def click(self, x, y):
        self.mouse("mouseMoved", x, y)
        self.mouse("mousePressed", x, y, button="left", buttons=1, click=1)
        self.mouse("mouseReleased", x, y, button="left", buttons=0, click=1)

    def drag(self, x0, y0, x1, y1, steps=12):
        self.mouse("mouseMoved", x0, y0)
        self.mouse("mousePressed", x0, y0, button="left", buttons=1, click=1)
        for i in range(1, steps + 1):
            self.mouse("mouseMoved", x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps, button="left", buttons=1)
            self.cdp.wait(0.02)
        self.mouse("mouseReleased", x1, y1, button="left", buttons=0, click=1)

    def key(self, key, code=None, vk=0, text=None):
        base = {"key": key, "code": code or key, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        self.cdp.call("Input.dispatchKeyEvent", type="keyDown", **base, **({"text": text} if text else {}))
        self.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)

    def touch(self, kind, points):
        self.cdp.call("Input.dispatchTouchEvent", type=kind, touchPoints=[{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)])

    def tap(self, x, y):
        self.touch("touchStart", [(x, y)])
        self.touch("touchEnd", [])

    def touch_drag(self, x0, y0, x1, y1, steps=10):
        self.touch("touchStart", [(x0, y0)])
        for i in range(1, steps + 1):
            self.touch("touchMove", [(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)])
            self.cdp.wait(0.02)
        self.touch("touchEnd", [])

    # ---------------------------------------------------------------- results
    def check(self, name, passed, total, detail=""):
        self.results.append({"name": name, "passed": passed, "total": total, "detail": detail})
        print("CHECK %s %s von %s %s" % (name, passed, total, detail), flush=True)

    def shot(self, name, clip_to=None):
        out = Path(self.args.shots)
        out.mkdir(parents=True, exist_ok=True)
        params = {"format": "png"}
        if clip_to:
            params["clip"] = dict(clip_to, scale=1)
        data = shots.strip_png(base64.b64decode(self.cdp.call("Page.captureScreenshot", **params)["data"]))
        (out / name).write_bytes(data)
        return name

    def rect(self, selector):
        return self.ev("(function(){var e=document.querySelector(%s);if(!e){return null}var r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}})()" % json.dumps(selector))

    def stats(self):
        return self.ev("window.gehirn3d.pixelStats()")


def first_difference(a, b):
    """'same', or the text around the first place where two strings differ (for the report of a failed check)."""
    if a == b:
        return "same"
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return "at %d: %r vs %r" % (i, a[max(0, i - 25):i + 25], b[max(0, i - 25):i + 25])


def sig_diff(a, b):
    """Mean absolute difference (0..255) of two 32 x 32 signatures of the canvas (pixelStats): zero for the same picture, small for a sub-pixel shift."""
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))


def start_server(args, kind, big=0):
    """Returns (process, port, cookie, tmp). kind 'demo' = the real demo command; 'big' / 'fold' = `serve --root` on a synthetic folder."""
    if kind == "demo":
        proc, port, token = shots.start_demo(args.seed)
        return proc, port, tuple(shots.login(port, token)), None
    tmp = Path(tempfile.mkdtemp(prefix="gehirn-big-"))
    (make_fold_root if kind == "fold" else make_big_root)(tmp, big)
    proc = subprocess.Popen([sys.executable, "-m", "gehirn", "serve", "--root", str(tmp)], cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    port = token = None
    end = time.time() + 40
    while time.time() < end and not (port and token):
        line = proc.stdout.readline()
        if not line:
            break
        m = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        if m:
            port = int(m.group(1))
        m = re.search(r"enter it on the login page\): (\S+)", line)
        if m:
            token = m.group(1)
    if not (port and token):
        proc.terminate()
        raise RuntimeError("serve did not print its address and token")
    return proc, port, tuple(shots.login(port, token)), tmp


def make_big_root(root, n_tasks):
    """A folder in the documented layout with invented names: rules, plans, repos and `n_tasks` tasks that mention some of them (so lines exist)."""
    def write(rel, text):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    rules = ["safety", "review", "style", "naming", "testing", "release"]
    plans = ["PLAN-%s" % w for w in ("alpha", "beta", "gamma", "delta", "omega", "sigma", "kappa", "theta", "lambda", "zeta", "eta", "iota")]
    repos = ["alder", "birch", "cedar", "elm", "fir", "hazel", "larch", "maple"]
    write("RULES.md", "# Rules\n" + "".join("rule `%s`\n" % r for r in rules))
    for r in rules:
        write("rules/%s.md" % r, "# %s\nsee rule `review`\n" % r)
    for i, pl in enumerate(plans):
        write("plans/%s.md" % pl, "# %s\nrule `%s` and Repo %s\n" % (pl, rules[i % len(rules)], repos[i % len(repos)]))
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for i in range(n_tasks):
        topic = ("ops", "site", "docs", "ml", "web", "data")[i % 6]
        name = "%s-task-%04d" % (topic, i)
        body = "# %s\nPlan: %s.md and %s.md\nrule `%s`\nRepo: %s\n" % (name, plans[i % len(plans)], plans[(i * 7 + 3) % len(plans)], rules[i % len(rules)], repos[i % len(repos)])
        write("tasks/running/%s/TASK.md" % name, body)
        write("tasks/running/%s/STATUS.md" % name, "# STATUS\nALIVE %s step %d\n" % (now, i))
    for r in repos:
        git = root / "repos" / r / ".git"
        (git / "refs" / "heads").mkdir(parents=True, exist_ok=True)
        (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (git / "refs" / "heads" / "main").write_text("9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b\n", encoding="utf-8")


def make_fold_root(root, n_ops):
    """Invented folder for the collective-node checks: `n_ops` tasks of the topic ops (a crowd: 2 running ones blocked, the last 2 ready, the last 2 done --
    one of those done ones has an old 'blocked' line that must NOT count) and 3 loose tasks of the topic site. Two plans, so panel links exist."""
    def write(rel, text):
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    write("RULES.md", "# Rules\nrule `review`\n")
    write("rules/review.md", "# review\n")
    write("topics.txt", "ops: ^ops-\nsite: ^site-\n")
    write("plans/PLAN-alpha.md", "# PLAN-alpha\nrule `review`\n")
    write("plans/PLAN-beta.md", "# PLAN-beta\nrule `review`\n")
    for i in range(n_ops):
        state = "running" if i < n_ops - 4 else "ready" if i < n_ops - 2 else "done"
        name = "ops-task-%04d" % i
        write("tasks/%s/%s/TASK.md" % (state, name), "# %s\nPlan: PLAN-alpha.md%s\n" % (name, " and PLAN-beta.md" if i < 3 else ""))
        blocked = "- blocked: key\n" if (n_ops - 6 <= i < n_ops - 4) or i == n_ops - 1 else ""
        write("tasks/%s/%s/STATUS.md" % (state, name), "# STATUS\nALIVE %s step\n%s" % (now, blocked))
    for i in range(3):
        name = "site-task-%04d" % i
        write("tasks/running/%s/TASK.md" % name, "# %s\nPlan: PLAN-beta.md\n" % name)
        write("tasks/running/%s/STATUS.md" % name, "# STATUS\nALIVE %s step\n" % now)


class NonceStripper(threading.Thread):
    """A loopback proxy in front of the demo that removes the nonce from the module tag of /gehirn (the control of the CSP check)."""

    def __init__(self, upstream_port, cookie):
        super().__init__(daemon=True)
        up, ck = upstream_port, "%s=%s" % cookie

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                c = http.client.HTTPConnection("127.0.0.1", up, timeout=30)
                c.request("GET", self.path, headers={"Host": "127.0.0.1:%d" % up, "Cookie": ck})
                r = c.getresponse()
                body = r.read()
                if self.path.split("?")[0] == "/gehirn":
                    body = re.sub(rb'(<script type="module"[^>]*?) nonce="[^"]*"', rb"\1", body)
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("content-length", "transfer-encoding", "connection"):
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]

    def run(self):
        self.httpd.serve_forever()

    def stop(self):
        self.httpd.shutdown()


# -------------------------------------------------------------------- scenarios
def open_3d(p, port, cookie, wait=True):
    p.goto(port, cookie, "/gehirn")
    p.ev("document.getElementById('gh-3d-open').click()")
    ok = p.wait_for("document.getElementById('gh-3d').getAttribute('data-state')==='open'", 40)
    if ok and wait:
        p.wait_for("document.getElementById('gh-3d').getAttribute('data-frames')!==null", 30)
        p.cdp.wait(0.8)
    return ok


def scenario_demo(p, args):
    proc, port, cookie, _tmp = start_server(args, "demo")
    stripper = NonceStripper(port, cookie)
    stripper.start()
    try:
        # ---- A: CSP, loading, drawing
        p.start_chrome()
        p.goto(port, cookie, "/gehirn")
        has_button = p.ev("!!document.getElementById('gh-3d-open')")
        p.ev("document.getElementById('gh-3d-open').click()")
        opened = p.wait_for("document.getElementById('gh-3d').getAttribute('data-state')==='open'", 40)
        p.wait_for("document.getElementById('gh-3d').getAttribute('data-frames')!==null", 30)
        p.cdp.wait(1.0)
        viol, errs = p.ev("window.__v"), p.ev("window.__err")
        p.check("page under the nonce CSP: 0 violations, 0 page errors, view opens", int(has_button) + int(opened) + int(not viol) + int(not errs), 4, "violations=%s errors=%s" % (viol, errs))
        # control: the same page without the nonce on the module tag
        p.goto(stripper.port, ("x", "y"), "/gehirn")
        p.cdp.wait(1.5)
        cviol = p.ev("window.__v")
        cbutton = p.ev("!!document.getElementById('gh-3d-open')")
        p.check("control: module tag without nonce is blocked", int(len(cviol) >= 1) + int(not cbutton), 2, "violations=%s" % cviol[:2])
        p.goto(port, cookie, "/gehirn")
        p.ev("document.getElementById('gh-3d-open').click()")
        p.wait_for("document.getElementById('gh-3d').getAttribute('data-state')==='open'", 40)
        p.wait_for("document.getElementById('gh-3d').getAttribute('data-frames')!==null", 30)
        p.cdp.wait(1.0)
        webgl = p.ev("document.getElementById('gh-3d').getAttribute('data-webgl')")
        gl = p.ev("window.gehirn3d.glInfo()") if webgl == "1" else None
        print("WEBGL", webgl, json.dumps(gl), flush=True)
        n_points = int(p.ev("document.getElementById('gh-3d').getAttribute('data-points')"))
        n_nodes = int(p.ev("document.getElementById('gh-3d').getAttribute('data-nodes')"))  # collective nodes stand next to the points of data.json
        n_folded = int(p.ev("document.getElementById('gh-3d').getAttribute('data-folded')"))  # tasks folded away into them at the start
        data_n = p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){return d.punkte.length})")
        rows = p.ev("document.querySelectorAll('#gh-3d tbody tr').length")
        listed = p.ev("document.querySelector('#gh-3d .b3-count').textContent")
        p.check("Brain 3D has WebGL and the points of data.json (and the collective nodes) are the neurons (N von N)",
                int(webgl == "1") + int(n_points - n_nodes == data_n) + int(rows == data_n + n_nodes)
                + int(listed.startswith("%d of %d" % (data_n + n_nodes - n_folded, data_n + n_nodes))), 4,
                "points=%s nodes=%s folded=%s rows=%s count=%r" % (data_n, n_nodes, n_folded, rows, listed))
        p.ev("window.gehirn3d.lockQuality(0)")  # a software renderer is slow; the governor would change the picture between two reads
        s0 = p.stats()
        s0b = p.stats()
        p.check("canvas draws (lit pixels) and two reads without input are equal", int(s0["lit"] > 500) + int(s0["hash"] == s0b["hash"]), 2, "lit=%s hash=%s" % (s0["lit"], s0["hash"]))
        p.shot("01-brain3d-desktop-start.png")
        # ---- H: the work mode is the default; the immersive-mode button switches to the hologram and back (spec Neural Command UI 4: opt-in);
        # selection and filter stay; only the hologram dresses the side boards as glass HUD and names the knowledge graph
        board_bg = "getComputedStyle(document.querySelector('.gh-board')).backgroundImage"
        style_btn = "document.querySelector('#gh-3d .b3-bar button[title^=\\\"Immersive mode\\\"]')"
        work0 = p.ev("[document.getElementById('gh-3d').getAttribute('data-style')," + style_btn + ".getAttribute('aria-pressed')]")
        hud_work = p.ev(board_bg)
        halo_work = p.ev("document.querySelectorAll('#gh-3d .b3-halo').length")
        keep_id = p.ev("(function(){var b=Array.prototype.find.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return /^a/.test(b.getAttribute('data-id'))});return b.getAttribute('data-id')})()")
        p.ev("window.gehirn3d.select(%s)" % json.dumps(keep_id))
        keep_name = p.ev("document.querySelector('#gh-3d tbody .b3-rowbtn[data-id=\\'%s\\']').textContent" % keep_id)
        p.ev("document.getElementById('gh-search').value=%s;document.getElementById('gh-search').dispatchEvent(new Event('input'))" % json.dumps(keep_name))  # a filter that keeps the selection
        p.cdp.wait(0.4)
        listed_before = p.ev("document.getElementById('gh-3d').getAttribute('data-listed')")
        p.ev(style_btn + ".click()")
        p.cdp.wait(1.0)
        holo = p.ev("[document.getElementById('gh-3d').getAttribute('data-style'),document.getElementById('gh-3d').getAttribute('data-selected'),document.getElementById('gh-3d').getAttribute('data-listed')," + style_btn + ".getAttribute('aria-pressed')]")
        hud_holo = p.ev(board_bg)
        p.ev("window.gehirn3d.select(null)")
        p.ev("document.getElementById('gh-search').value='';document.getElementById('gh-search').dispatchEvent(new Event('input'))")
        p.cdp.wait(0.8)
        s_holo = p.stats()
        halo_n = p.ev("document.querySelectorAll('#gh-3d .b3-halo').length")
        p.ev(style_btn + ".click()")
        p.cdp.wait(1.0)
        back = p.ev("document.getElementById('gh-3d').getAttribute('data-style')")
        p.check("work mode is the default; the immersive-mode button switches to the hologram (glass HUD, knowledge-graph names, other picture) and back; selection and filter stay",
                int(work0 == ["classic", "false"] and hud_work == "none" and halo_work == 0) + int(holo[0] == "holo" and holo[3] == "true" and "gradient" in hud_holo) +
                int(holo[1] == keep_id and holo[2] == listed_before and listed_before != "29") + int(halo_n >= 3 and s_holo["hash"] != s0["hash"]) + int(back == "classic"), 5,
                "start=%s hud=%r | holo=%s hud=%r names=%d | back=%s keep=%s listed=%s" % (work0, hud_work[:20], holo, hud_holo[:30], halo_n, back, keep_id, listed_before))
        viol_h, errs_h, shaders = p.ev("window.__v"), p.ev("window.__err"), p.ev("window.gehirn3d.shaderInfo()")
        p.check("switching the style: still 0 CSP violations, 0 page errors, every shader program of both styles links (twin: >= 8 programs built)",
                int(not viol_h) + int(not errs_h) + int(shaders["failed"] == 0 and shaders["programs"] >= 8), 3, "violations=%s errors=%s shaders=%s" % (viol_h, errs_h, shaders))
        p.ev("document.querySelector('#gh-3d canvas').focus()")
        p.key("0", code="Digit0", vk=48, text="0")  # the reset also sets the rings back
        p.cdp.wait(0.6)
        s0 = p.stats()  # the picture the reset check compares with: after the style round trip
        cam0 = p.ev("window.gehirn3d.cameraInfo()")
        view = p.rect("#gh-3d canvas")
        cx, cy = view["x"] + view["w"] / 2, view["y"] + view["h"] / 2
        # ---- C: interaction
        p.drag(cx - 120, cy, cx + 60, cy - 30)
        p.cdp.wait(1.2)
        s1 = p.stats()
        p.check("drag turns the brain (picture differs)", int(s1["hash"] != s0["hash"]), 1)
        # labels: every name in the picture stands free (no two boxes overlap); twin: there are names at all
        boxes = p.ev("Array.prototype.map.call(document.querySelectorAll('#gh-3d .b3-label,#gh-3d .b3-region,#gh-3d .b3-halo'),function(e){var r=e.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom]})")
        overlaps = sum(1 for i in range(len(boxes)) for j in range(i + 1, len(boxes))
                       if boxes[i][0] < boxes[j][2] - 0.5 and boxes[j][0] < boxes[i][2] - 0.5 and boxes[i][1] < boxes[j][3] - 0.5 and boxes[j][1] < boxes[i][3] - 0.5)
        p.check("labels stand free: 0 overlapping name boxes (twin: >= 3 names shown)", int(overlaps == 0) + int(len(boxes) >= 3), 2, "labels=%d overlaps=%d" % (len(boxes), overlaps))
        # firing: three pulses start, the fourth within the same second is refused; the sparks run along their arcs
        fired = p.ev("""(function(){var ids=Array.prototype.map.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return b.getAttribute('data-id')}).filter(function(i){return /^a/.test(i)});
          var ok=[];for(var k=0;k<4;k++){ok.push(window.gehirn3d.pulse(ids[k*3]))}return ok})()""")
        p.cdp.wait(0.05)
        spark0 = p.ev("window.gehirn3d.sparkInfo()")
        p.cdp.wait(0.1)
        spark1 = p.ev("window.gehirn3d.sparkInfo()")
        p.shot("02-brain3d-turned-firing.png")
        p.check("firing: 3 pulses start, the 4th in the same second is refused; sparks run along the arcs", int(fired[:3] == [True, True, True]) + int(fired[3] is False) +
                int(spark0["n"] >= 3 and spark1["n"] >= 3 and spark0["first"] != spark1["first"]), 3, "accepted=%s sparks=%s -> %s" % (fired, spark0, spark1))
        p.cdp.wait(1.4)
        cam1 = p.ev("window.gehirn3d.cameraInfo()")
        p.mouse("mouseMoved", cx, cy)
        p.mouse("mouseWheel", cx, cy, dy=-400)
        p.cdp.wait(1.0)
        s2, cam2 = p.stats(), p.ev("window.gehirn3d.cameraInfo()")
        p.check("wheel zooms (picture differs, camera nearer)", int(s2["hash"] != s1["hash"]) + int(cam2["distance"] < cam1["distance"] - 0.05), 2, "distance %.2f -> %.2f" % (cam1["distance"], cam2["distance"]))
        p.ev("document.querySelector('#gh-3d canvas').focus()")
        before = p.stats()["hash"]
        p.key("ArrowLeft", vk=37)
        p.cdp.wait(0.5)
        after_arrow = p.stats()["hash"]
        d_before = p.ev("window.gehirn3d.cameraInfo().distance")
        p.key("+", code="Equal", vk=187, text="+")
        p.cdp.wait(0.5)
        d_plus = p.ev("window.gehirn3d.cameraInfo().distance")
        p.key("-", code="Minus", vk=189, text="-")
        p.cdp.wait(0.5)
        d_minus = p.ev("window.gehirn3d.cameraInfo().distance")
        p.key("0", code="Digit0", vk=48, text="0")
        p.cdp.wait(0.8)
        p.mouse("mouseMoved", view["x"] + 3, view["y"] + 3)  # off every neuron: no hover highlight in the picture
        p.cdp.wait(0.4)
        s_reset = p.stats()
        cam_reset = p.ev("window.gehirn3d.cameraInfo()")
        p.check("keyboard: arrow turns, + zooms in, minus out, 0 resets to the first picture", int(after_arrow != before) + int(d_plus < d_before) + int(d_minus > d_plus) + int(abs(cam_reset["distance"] - cam0["distance"]) < 1e-3 and sig_diff(s_reset["sig"], s0["sig"]) < 1.0), 4,
                "dist %.2f -> %.2f -> %.2f, reset %.2f, picture difference reset-vs-start %.3f (of 255), cam0=%s reset=%s" % (d_before, d_plus, d_minus, cam_reset["distance"], sig_diff(s_reset["sig"], s0["sig"]), [round(cam0[k], 4) for k in "xyz"], [round(cam_reset[k], 4) for k in "xyz"]))
        # taps: five isolated task neurons, exact and 10 px beside
        pts = p.ev("""(function(){var ids=Array.prototype.map.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return b.getAttribute('data-id')});
          var all=ids.map(function(id){var s=window.gehirn3d.screenOf(id);return s?{id:id,x:s.x,y:s.y,r:s.r}:null}).filter(Boolean);
          var out=all.filter(function(a){return /^a/.test(a.id)&&all.every(function(b){return b===a||Math.hypot(a.x-b.x,a.y-b.y)>50})&&a.x>40&&a.y>40});
          return {n:all.length,minr:Math.min.apply(null,all.map(function(a){return a.r})),iso:out.slice(0,5)}})()""")
        view = p.rect("#gh-3d canvas")
        hits_exact = hits_off = 0
        for t in pts["iso"]:
            p.click(view["x"] + t["x"], view["y"] + t["y"])
            p.cdp.wait(0.3)
            if p.ev("document.getElementById('gh-3d').getAttribute('data-selected')") == t["id"]:
                hits_exact += 1
            p.click(view["x"] + 5, view["y"] + 5)  # empty corner: clears
            p.cdp.wait(0.2)
            p.click(view["x"] + t["x"] + 10, view["y"] + t["y"])
            p.cdp.wait(0.3)
            if p.ev("document.getElementById('gh-3d').getAttribute('data-selected')") == t["id"]:
                hits_off += 1
            p.click(view["x"] + 5, view["y"] + 5)
            p.cdp.wait(0.2)
        far = pts["iso"][0] if pts["iso"] else {"x": 0, "y": 0, "id": ""}
        p.click(view["x"] + far["x"] + 40, view["y"] + far["y"] + 40)
        p.cdp.wait(0.3)
        not_far = p.ev("document.getElementById('gh-3d').getAttribute('data-selected')") != far["id"]
        total = len(pts["iso"])
        p.check("tap selects the neuron under the finger (exact and 10 px beside), 40 px away does not; every hit area >= 12 px radius",
                hits_exact + hits_off + int(not_far) + int(pts["minr"] >= 12), 2 * total + 2, "isolated=%d minr=%.1f" % (total, pts["minr"]))
        # selection through the list
        first = p.ev("document.querySelector('#gh-3d tbody .b3-rowbtn').getAttribute('data-id')")
        p.ev("document.querySelector('#gh-3d tbody .b3-rowbtn').click()")
        p.cdp.wait(0.6)
        sel = p.ev("document.getElementById('gh-3d').getAttribute('data-selected')")
        panel = p.ev("(function(){var e=document.querySelector('#gh-3d .b3-panel');return !e.hidden&&e.textContent.length>10})()")
        p.check("list row selects the neuron and opens the panel", int(sel == first) + int(bool(panel)), 2)
        # pulse + select screenshot
        task_id = p.ev("(function(){var b=Array.prototype.find.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return /^a/.test(b.getAttribute('data-id'))});return b?b.getAttribute('data-id'):null})()")
        p.ev("window.gehirn3d.setActivity(%s,{gates:[{id:'T1',result:'pass',red_probe:'seen'},{id:'T2',result:'pass',red_probe:'seen'},{id:'T3',result:'fail',red_probe:'not-shown'},{id:'T4',result:'pass'}],lastStep:'edited a file'})" % json.dumps(task_id))
        p.ev("window.gehirn3d.select(%s)" % json.dumps(task_id))
        p.cdp.wait(1.0)
        gates_text = p.ev("document.querySelector('#gh-3d .b3-gates')?document.querySelector('#gh-3d .b3-gates').textContent:''")
        p.check("gate ring data: panel shows form + evidence for six gates", int("T1 ●" in gates_text) + int("T3 ✕" in gates_text) + int("◆" in gates_text and "◇" in gates_text and "○" in gates_text), 3, gates_text[:80])
        p.shot("03-brain3d-selected-with-gates.png")
        # frames: a pulse animates (twin of the reduced-motion check)
        f0 = p.ev("window.gehirn3d.cameraInfo().frames")
        p.ev("window.gehirn3d.pulse(%s)" % json.dumps(task_id))
        p.cdp.wait(1.8)
        animated_frames = p.ev("window.gehirn3d.cameraInfo().frames") - f0
        p.check("a pulse animates when motion is allowed (frames drawn >= 8)", int(animated_frames >= 8), 1, "frames=%d" % animated_frames)
        # animations off (spec 11): the switch makes a pulse still (twin: the check above, >= 8 frames with motion); a system setting changed while the page is open is followed
        motion_btn = "document.querySelector('#gh-3d .b3-bar button[title^=\\\"Stops turning\\\"]')"
        p.ev(motion_btn + ".click()")
        p.cdp.wait(0.3)
        fm0 = p.ev("window.gehirn3d.cameraInfo().frames")
        p.ev("window.gehirn3d.pulse(%s)" % json.dumps(task_id))
        p.cdp.wait(1.8)
        still_frames = p.ev("window.gehirn3d.cameraInfo().frames") - fm0
        off_state = p.ev("[document.getElementById('gh-3d').getAttribute('data-reduced'),window.gehirn3d.cameraInfo().damping]")
        p.ev(motion_btn + ".click()")
        p.cdp.wait(0.3)
        on_state = p.ev("[document.getElementById('gh-3d').getAttribute('data-reduced'),window.gehirn3d.cameraInfo().damping]")
        p.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        p.cdp.wait(0.5)
        sys_state = p.ev("[document.getElementById('gh-3d').getAttribute('data-reduced'),window.gehirn3d.cameraInfo().damping]")
        p.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "no-preference"}])
        p.cdp.wait(0.5)
        p.check("animations off: the switch stills a pulse (<= 4 frames) and the damping, switching back restores both; a system setting changed during the session is followed",
                int(still_frames <= 4 and off_state == ["1", False]) + int(on_state == ["0", True]) + int(sys_state == ["1", False]), 3,
                "frames=%d off=%s on=%s system=%s" % (still_frames, off_state, on_state, sys_state))
        # quality: auto -> high -> medium -> low -> auto; the level follows; the renderer never uses more than 2 device pixels per CSS pixel on the desktop
        q_btn = "document.querySelector('#gh-3d .b3-bar button[title^=\\\"Picture quality\\\"]')"
        seen = []
        for _k in range(4):
            p.ev(q_btn + ".click()")
            p.cdp.wait(0.5)
            seen.append(p.ev("[document.getElementById('gh-3d').getAttribute('data-quality-choice'),document.getElementById('gh-3d').getAttribute('data-quality')]"))
        p.ev("window.gehirn3d.lockQuality(0)")
        p.cdp.wait(0.3)
        dpr_used = p.ev("window.gehirn3d.pixelStats().w / document.querySelector('#gh-3d canvas').clientWidth")
        p.check("quality button: auto -> high -> medium -> low -> auto pins the level 0 / 1 / 2 and hands it back; at most 2 device pixels per CSS pixel",
                int(seen[:3] == [["high", "0"], ["medium", "1"], ["low", "2"]]) + int(seen[3][0] == "auto") + int(dpr_used <= 2.001), 3, "seen=%s dpr=%.2f" % (seen, dpr_used))
        # idle: no frames while nothing moves
        f1 = p.ev("window.gehirn3d.cameraInfo().frames")
        p.cdp.wait(2.0)
        idle = p.ev("window.gehirn3d.cameraInfo().frames") - f1
        p.check("rendering on demand: 0 frames while nothing moves", int(idle == 0), 1, "frames=%d" % idle)
        # ---- E: privacy view with twin
        names = p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){return d.punkte.map(function(x){return x.n})})")
        base = p.ev("(function(){var t=[document.querySelector('#gh-3d .b3-bar'),document.querySelector('#gh-3d .b3-help'),document.querySelector('#gh-3d .b3-legend')].map(function(e){return e.textContent}).join(' ');return t.toLowerCase()})()")
        names = [n for n in names if len(n) >= 4 and n.lower() not in base]
        collect = "(function(){var r=document.getElementById('gh-3d');var t=r.textContent+' '+Array.prototype.map.call(r.querySelectorAll('[title],[aria-label],[data-selected]'),function(e){return (e.getAttribute('title')||'')+' '+(e.getAttribute('aria-label')||'')}).join(' ')+' '+r.getAttribute('data-selected');return t.toLowerCase()})()"
        p.ev("window.gehirn3d.select(null)")
        p.cdp.wait(0.3)
        off_text = p.ev(collect)
        found_off = sum(1 for n in names if n.lower() in off_text)
        p.ev("document.querySelector('#gh-3d .b3-bar button[title^=\"Replace names\"]').click()")
        p.cdp.wait(0.5)
        p.ev("window.gehirn3d.select(%s)" % json.dumps(task_id))
        p.cdp.wait(0.8)
        on_text = p.ev(collect)
        found_on = sum(1 for n in names if n.lower() in on_text)
        p.check("privacy view: 0 real names in the view (twin: every name is in the list with the view off)", int(found_off == len(names)) + int(found_on == 0), 2,
                "names=%d found_off=%d found_on=%d leaked=%s" % (len(names), found_off, found_on, [n for n in names if n.lower() in on_text]))
        p.shot("04-brain3d-privacy-view.png")
        # the screen-reader live region must not keep the real name of a selection made before the privacy view went on (twin: with the view off it holds it)
        live = "document.querySelector(\"#gh-3d .b3-announce\").textContent"
        p.ev("window.gehirn3d.setPrivacy(false)")
        p.ev("window.gehirn3d.select(%s)" % json.dumps(task_id))
        p.cdp.wait(0.5)
        live_off = p.ev(live)
        p.ev("window.gehirn3d.setPrivacy(true)")
        p.cdp.wait(0.5)
        live_on = p.ev(live)
        p.check("privacy view clears the screen-reader live region (twin: with the view off it names the selection)", int(len(live_off) > 0) + int(live_on == ""), 2,
                "off=%r on=%r" % (live_off[:60], live_on[:60]))
        graph_names = p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){return (d.bereiche||[]).map(function(b){return String(b[1]||b[0])}).concat(d.punkte.filter(function(x){return x.s==='g'||x.s==='r'}).map(function(x){return x.n}))})")
        graph_names = [n.lower() for n in graph_names if len(n) >= 4]
        halo_text = "Array.prototype.map.call(document.querySelectorAll('#gh-3d .b3-halo'),function(e){return e.textContent}).join(' | ').toLowerCase()"
        p.ev("window.gehirn3d.select(null)")
        p.ev("window.gehirn3d.setStyle('holo')")
        p.ev("document.querySelector('#gh-3d canvas').focus()")
        p.key("0", code="Digit0", vk=48, text="0")  # the home view: the ring of the knowledge graph beside the brain (a zoomed view may hide it)
        p.cdp.wait(0.8)
        on_halo = p.ev(halo_text)
        p.ev("window.gehirn3d.setPrivacy(false)")
        p.cdp.wait(0.8)
        off_halo = p.ev(halo_text)
        p.ev("window.gehirn3d.setStyle('classic')")
        p.check("privacy view in the hologram: the knowledge-graph labels name no topic, repo or rule (twin: with the view off they do)",
                int(sum(1 for n in graph_names if n in off_halo) >= 1) + int(sum(1 for n in graph_names if n in on_halo) == 0 and len(on_halo) > 0), 2,
                "names=%d off=%r on=%r" % (len(graph_names), off_halo[:80], on_halo[:80]))
        # ---- language switch (window.gehirnLang + event gehirn:langchange): no reload, every visible text of the view changes
        p.ev("window.gehirn3d.select(%s)" % json.dumps(task_id))
        english = p.ev(TEXT_WITHOUT_LABELS)
        p.ev("window.gehirnLang='de';window.dispatchEvent(new Event('gehirn:langchange'))")
        p.cdp.wait(0.8)
        german = p.ev(TEXT_WITHOUT_LABELS)
        label_de = p.ev("document.querySelector('#gh-3d canvas').getAttribute('aria-label')")
        markers_en = ["neurons listed", "Reset view", "Privacy view", "All lines", "Last step", "Drag to turn", "Gates", "Close selection"]
        markers_de = ["Neuronen aufgelistet", "Ansicht zurücksetzen", "Blickschutz", "Alle Linien", "Letzter Schritt", "Ziehen zum Drehen", "Tore", "Gehirn 3D"]
        left_en = [m for m in markers_en if m in german]
        have_de = [m for m in markers_de if m in german]
        p.shot("10-brain3d-german.png")
        p.ev("window.gehirnLang='en';window.dispatchEvent(new Event('gehirn:langchange'))")
        p.cdp.wait(0.6)
        back = p.ev(TEXT_WITHOUT_LABELS)
        p.check("language switch de/en without reload: German texts in, English markers out, and back", int(not left_en) + int(len(have_de) == len(markers_de)) + int("Neuronen" in label_de) + int(back == english), 4,
                "english left over in de: %s; missing german: %s; back-vs-english: %s" % (left_en, [m for m in markers_de if m not in german], first_difference(english, back)))
        # ---- switching between the flat views and the 3D view (only one button pressed at a time, the flat graph and its controls come back)
        state = "JSON.stringify({pressed:Array.prototype.filter.call(document.querySelectorAll('[data-view],#gh-3d-open'),function(b){return b.getAttribute('aria-pressed')==='true'}).map(function(b){return b.textContent}),turn:getComputedStyle(document.getElementById('gh-turn')).display,view3d:document.getElementById('gh-3d').hidden,flat:document.getElementById('gh-graph').style.display})"
        on1 = json.loads(p.ev(state))
        p.ev("document.querySelector('[data-view=topics]').click()")
        p.cdp.wait(1.0)
        off = json.loads(p.ev(state))
        p.ev("document.getElementById('gh-3d-open').click()")
        p.cdp.wait(1.0)
        on2 = json.loads(p.ev(state))
        p.check("view switch: 3D alone pressed and flat controls hidden; flat view back with its controls; 3D again", int(on1["pressed"] == ["Brain 3D"] and on1["turn"] == "none" and on1["view3d"] is False) +
                int(off["pressed"] == ["Topics"] and off["turn"] != "none" and off["view3d"] is True and off["flat"] != "none") + int(on2 == on1), 3, "%s | %s" % (on1, off))
        # ---- G: frame times
        bench = p.ev("window.gehirn3d.benchmark(10000)")
        print("BENCH demo %s gl=%s" % (json.dumps(bench), json.dumps(gl)), flush=True)
        p.ev("window.gehirn3d.setStyle('holo')")
        p.cdp.wait(0.5)
        bench_h = p.ev("window.gehirn3d.benchmark(10000)")
        p.ev("window.gehirn3d.setStyle('classic')")
        print("BENCH demo-immersive %s" % json.dumps(bench_h), flush=True)
        p.check("frame budget measured over 10 s (hint, not a pass/fail of the card)", int(bench["frames"] > 30), 1,
                "frames=%d interval p50=%.1f p95=%.1f ms, render-call p50=%.2f p95=%.2f ms, points=%d lines=%d, renderer=%s" % (
                    bench["frames"], bench["intervalP50"], bench["intervalP95"], bench["cpuP50"], bench["cpuP95"], bench["points"], bench["lines"], (gl or {}).get("renderer")))
        # ---- themes: black and white mode
        p.goto(port, cookie, "/gehirn?mode=bw")
        p.ev("document.getElementById('gh-3d-open').click()")
        p.wait_for("document.getElementById('gh-3d').getAttribute('data-frames')!==null", 30)
        p.cdp.wait(1.0)
        bws = p.stats()
        p.check("black-and-white mode draws", int(bws["lit"] > 500), 1, "lit=%s" % bws["lit"])
        bw_style = p.ev("[document.getElementById('gh-3d').getAttribute('data-style'),document.querySelector('#gh-3d .b3-bar button[title^=\"Black-and-white\"]')?document.querySelector('#gh-3d .b3-bar button[title^=\"Black-and-white\"]').disabled:null,document.body.classList.contains('b3-holo')]")
        p.check("black-and-white mode has precedence: the work mode is drawn, the immersive-mode button is off, no glass HUD (twin: the hologram outside B/W, check H)",
                int(bw_style[0] == "classic") + int(bw_style[1] is True) + int(bw_style[2] is False), 3, "%s" % bw_style)
        p.shot("05-brain3d-bw-mode.png")
        # ---- D: reduced motion
        p.start_chrome(reduced=True)
        open_3d(p, port, cookie)
        red = p.ev("document.getElementById('gh-3d').getAttribute('data-reduced')")
        damp = p.ev("window.gehirn3d.cameraInfo().damping")
        tid = p.ev("(function(){var b=Array.prototype.find.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return /^a/.test(b.getAttribute('data-id'))});return b.getAttribute('data-id')})()")
        p.cdp.wait(1.0)
        f0 = p.ev("window.gehirn3d.cameraInfo().frames")
        p.ev("window.gehirn3d.pulse(%s)" % json.dumps(tid))
        p.cdp.wait(2.5)
        still = p.ev("window.gehirn3d.cameraInfo().frames") - f0
        p.check("reduced motion: no inertia, a pulse costs <= 4 frames (twin: >= 8 with motion)", int(red == "1") + int(damp is False) + int(still <= 4), 3, "frames=%d" % still)
        p.shot("06-brain3d-reduced-motion.png")
        # ---- F: phone
        p.start_chrome(width=412, height=915, dpr=2.625, mobile=True)
        open_3d(p, port, cookie)
        if p.ev("document.getElementById('gh-3d').getAttribute('data-software-gl')") == "1":
            p.ev("window.gehirn3d.lockQuality(0)")  # the pictures show what a phone with a graphics chip draws; the software renderer would start lean
        p.ev("window.scrollTo(0, document.querySelector('#gh-3d .b3-view').getBoundingClientRect().top + window.scrollY - 150)")
        p.cdp.wait(0.6)
        p.shot("07a-brain3d-phone-start.png")
        centre0 = p.ev("window.gehirn3d.centreOnScreen()")
        overflow = p.ev("document.documentElement.scrollWidth-document.documentElement.clientWidth")
        small = p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d .b3-bar button'),function(b){return b.getBoundingClientRect().height<43.5}).length")
        view = p.rect("#gh-3d canvas")
        p.touch_drag(view["x"] + view["w"] * 0.7, view["y"] + view["h"] * 0.5, view["x"] + view["w"] * 0.3, view["y"] + view["h"] * 0.45)
        p.cdp.wait(1.0)
        m0 = p.stats()
        p.touch_drag(view["x"] + view["w"] * 0.3, view["y"] + view["h"] * 0.5, view["x"] + view["w"] * 0.7, view["y"] + view["h"] * 0.4)
        p.cdp.wait(1.0)
        m1 = p.stats()
        pts = p.ev("""(function(){var ids=Array.prototype.map.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return b.getAttribute('data-id')});
          var all=ids.map(function(id){var s=window.gehirn3d.screenOf(id);return s?{id:id,x:s.x,y:s.y}:null}).filter(Boolean);
          return all.filter(function(a){return all.every(function(b){return b===a||Math.hypot(a.x-b.x,a.y-b.y)>36})&&a.x>30&&a.y>30}).slice(0,1)})()""")
        view = p.rect("#gh-3d canvas")
        tapped = 0
        for t in pts:
            p.tap(view["x"] + t["x"], view["y"] + t["y"])
            p.cdp.wait(0.5)
            tapped += int(p.ev("document.getElementById('gh-3d').getAttribute('data-selected')") == t["id"])
        panel_rect = p.rect("#gh-3d .b3-panel")
        inside = panel_rect is not None and panel_rect["x"] >= -1 and panel_rect["x"] + panel_rect["w"] <= 413 and panel_rect["h"] > 20
        p.cdp.wait(0.6)
        canvas_rect = p.rect("#gh-3d canvas")
        centre1 = p.ev("window.gehirn3d.centreOnScreen()")
        below = panel_rect is not None and canvas_rect["y"] + canvas_rect["h"] <= panel_rect["y"] + 1
        centred = all(c is not None and 0.38 <= c["fx"] <= 0.62 and 0.38 <= c["fy"] <= 0.62 for c in (centre0, centre1))
        p.check("phone: the brain is centred in its canvas; the detail sheet sits below the brain, not over it", int(centred) + int(below), 2,
                "centre before=%s after=%s canvas=%s sheet=%s" % (centre0, centre1, canvas_rect, panel_rect))
        phone_dpr = p.ev("window.gehirn3d.pixelStats().w / document.querySelector('#gh-3d canvas').clientWidth")
        p.check("phone: the renderer uses at most 1.5 device pixels per CSS pixel (emulated DPR 2.625; spec 10 start value)", int(phone_dpr <= 1.501), 1, "dpr=%.3f" % phone_dpr)
        p.check("phone 412 x 915 @2.625 with touch: no sideways scroll, buttons >= 44 px, drag turns, tap selects, panel fits", int(overflow <= 1) + int(small == 0) + int(m1["hash"] != m0["hash"]) + int(tapped == len(pts) and len(pts) >= 1) + int(inside), 5,
                "overflow=%s small_buttons=%s tapped=%d/%d" % (overflow, small, tapped, len(pts)))
        p.ev("window.scrollTo(0, document.querySelector('#gh-3d .b3-view').getBoundingClientRect().top + window.scrollY - 150)")
        p.cdp.wait(0.6)
        p.shot("07-brain3d-phone-detail.png")
        p.ev("window.scrollTo(0, document.getElementById('gh-3d').getBoundingClientRect().top + window.scrollY + 480)")
        p.cdp.wait(0.5)
        p.shot("08-brain3d-phone-list.png")
        # ---- pictures for the critic: the desktop at device pixel ratio 2 (headless SwiftShader has no multisampling; a desktop with a graphics card
        # smooths its edges with MSAA, a 2x screen by its pixels) -- the same two views as 01 and 02, no checks
        p.start_chrome(dpr=2)
        open_3d(p, port, cookie)
        p.ev("window.gehirn3d.lockQuality(0)")
        p.cdp.wait(1.0)
        p.shot("11-brain3d-desktop-start-dpr2.png")
        view = p.rect("#gh-3d canvas")
        cx, cy = view["x"] + view["w"] / 2, view["y"] + view["h"] / 2
        p.drag(cx - 120, cy, cx + 60, cy - 30)
        p.cdp.wait(1.5)
        p.mouse("mouseMoved", view["x"] + 3, view["y"] + 3)
        p.ev("""(function(){var ids=Array.prototype.map.call(document.querySelectorAll('#gh-3d tbody .b3-rowbtn'),function(b){return b.getAttribute('data-id')}).filter(function(i){return /^a/.test(i)});
          for(var k=0;k<3;k++){window.gehirn3d.pulse(ids[k*3])}})()""")
        p.cdp.wait(0.35)
        p.shot("12-brain3d-turned-firing-dpr2.png")
    finally:
        stripper.stop()
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def scenario_big(p, args):
    proc, port, cookie, tmp = start_server(args, "big", args.big)
    try:
        p.start_chrome()
        ok = open_3d(p, port, cookie)
        # no topics.txt: all tasks are ONE topic, hence one collective node with every task folded away; this check is about the lines of a big graph, so unfold it
        for gid in p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){return (d.sammel||[]).map(function(g){return g.id})})"):
            p.ev("window.gehirn3d.toggleNode(%s)" % json.dumps(gid))
        p.cdp.wait(1.0)
        n_points = int(p.ev("document.getElementById('gh-3d').getAttribute('data-points')")) - int(p.ev("document.getElementById('gh-3d').getAttribute('data-nodes')"))
        data = p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){return {p:d.punkte.length,l:d.linien.length}})")
        lod = p.ev("document.getElementById('gh-3d').getAttribute('data-lod')")
        drawn = int(p.ev("document.getElementById('gh-3d').getAttribute('data-lines-drawn')"))
        status = p.ev("document.querySelector('#gh-3d .b3-status').textContent")
        p.ev("Array.prototype.find.call(document.querySelectorAll('#gh-3d .b3-bar button'),function(b){return b.textContent==='All lines'}).click()")
        p.cdp.wait(1.0)
        drawn_all = int(p.ev("document.getElementById('gh-3d').getAttribute('data-lines-drawn')"))
        p.check("big graph (%d points, %d lines): level of detail cuts the lines and says so; 'All lines' shows more" % (data["p"], data["l"]),
                int(ok and n_points == data["p"]) + int(lod == "1" and drawn < data["l"]) + int("big graph" in status) + int(drawn_all > drawn), 4, "drawn=%d all=%d status=%r" % (drawn, drawn_all, status[:80]))
        p.ev("Array.prototype.find.call(document.querySelectorAll('#gh-3d .b3-bar button'),function(b){return b.textContent==='All lines'}).click()")
        p.cdp.wait(0.5)
        bench = p.ev("window.gehirn3d.benchmark(10000)")
        gl = p.ev("window.gehirn3d.glInfo()")
        print("BENCH big %s gl=%s" % (json.dumps(bench), json.dumps(gl)), flush=True)
        p.ev("window.gehirn3d.setStyle('holo')")
        p.cdp.wait(0.5)
        print("BENCH big-immersive %s" % json.dumps(p.ev("window.gehirn3d.benchmark(10000)")), flush=True)
        p.ev("window.gehirn3d.setStyle('classic')")
        p.check("frame budget at %d points measured over 10 s (hint)" % bench["points"], int(bench["frames"] > 10), 1,
                "frames=%d interval p50=%.1f p95=%.1f ms, render-call p50=%.2f p95=%.2f ms, points=%d lines=%d, renderer=%s" % (
                    bench["frames"], bench["intervalP50"], bench["intervalP95"], bench["cpuP50"], bench["cpuP95"], bench["points"], bench["lines"], gl.get("renderer")))
        p.shot("09-brain3d-big-graph.png")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def scenario_fold(p, args):
    """Collective nodes in the real page. Invented folder: 20 tasks of the topic ops (one node, folded) and 3 loose tasks of the topic site.
    Every absence has a twin where the thing MUST happen (the loose site tasks, the unfolded node, the shown task, the search)."""
    n_ops = 20
    proc, port, cookie, tmp = start_server(args, "fold", n_ops)
    try:
        p.start_chrome()
        ok = open_3d(p, port, cookie)
        view = "document.getElementById('gh-3d')"
        data = p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()})")

        def attr(name):
            return p.ev(view + ".getAttribute('%s')" % name)

        def rows(word):  # listed rows (not hidden) that carry the word
            return p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d tbody tr'),function(r){return !r.hidden && r.textContent.indexOf(%s)>=0}).length" % json.dumps(word))

        def search(text):
            p.ev("(function(){var s=document.getElementById('gh-search')||document.querySelector('input[type=search]');s.value=%s;s.dispatchEvent(new Event('input',{bubbles:true}))})()" % json.dumps(text))
            p.cdp.wait(0.6)
        by_name = {x["n"]: x["id"] for x in data["punkte"]}
        ops_ids = {x["id"] for x in data["punkte"] if x["n"].startswith("ops-task")}
        site_ids = {x["id"] for x in data["punkte"] if x["n"].startswith("site-task")}
        groups = data.get("sammel") or []
        node = groups[0] if len(groups) == 1 else {}
        kid = node.get("id")
        member = by_name["ops-task-0000"]
        site = by_name["site-task-0000"]
        p.check("fold: a crowded topic is ONE node with the working numbers, its tasks are folded, loose tasks stay (N von N)",
                int(ok) + int(len(groups) == 1) + int((node.get("n"), node.get("a"), node.get("x")) == (n_ops, n_ops - 6, 2)) + int(attr("data-nodes") == "1")
                + int(attr("data-folded") == str(n_ops)) + int(rows("ops-task") == 0) + int(rows("site-task") == 3) + int(int(attr("data-points")) - 1 == len(data["punkte"])), 8,
                "node=%s folded=%s rows ops=%s site=%s" % (node, attr("data-folded"), rows("ops-task"), rows("site-task")))

        # the status line names what the picture shows: folded tasks and the lines that touch them are left out, and it says so
        status = p.ev("document.querySelector('#gh-3d .b3-status').textContent")
        folded_lines = sum(1 for l in data["linien"] if l["q"] in ops_ids or l["z"] in ops_ids)
        want = "%d neurons \u00b7 %d lines" % (len(data["punkte"]) + 1 - n_ops, len(data["linien"]) - folded_lines)
        p.ev("window.gehirn3d.toggleNode(%s)" % json.dumps(kid))
        p.cdp.wait(0.6)
        status_open = p.ev("document.querySelector('#gh-3d .b3-status').textContent")
        want_open = "%d neurons \u00b7 %d lines" % (len(data["punkte"]) + 1, len(data["linien"]))
        p.ev("window.gehirn3d.toggleNode(%s)" % json.dumps(kid))
        p.cdp.wait(0.6)
        p.check("fold: the status line counts what is shown and says how many tasks are folded; unfolded it counts all (N von N)",
                int(status.startswith(want)) + int("%d tasks folded" % n_ops in status) + int(status_open.startswith(want_open)) + int("folded" not in status_open), 4,
                "folded=%r open=%r" % (status[:90], status_open[:90]))

        # the link in the panel: a folded task opens its node and is selected; twin: a task that is not folded
        def link(word):
            p.ev("window.gehirn3d.select(%s)" % json.dumps(by_name["PLAN-beta"]))
            p.cdp.wait(0.4)
            clicked = p.ev("(function(){var b=Array.prototype.find.call(document.querySelectorAll('#gh-3d .b3-panel li button'),function(b){return b.textContent.indexOf(%s)>=0});if(!b){return false}b.click();return true})()" % json.dumps(word))
            p.cdp.wait(0.5)
            return clicked, attr("data-selected")
        site_clicked, site_sel = link("site-task")
        ops_clicked, ops_sel = link("ops-task")
        opened = attr("data-folded")
        p.ev("window.gehirn3d.select(null)")
        p.ev("window.gehirn3d.toggleNode(%s)" % json.dumps(kid))  # fold it again for the next checks
        p.cdp.wait(0.5)
        p.check("fold: a panel link to a folded task opens its node and selects the task (twin: a task that is not folded) (N von N)",
                int(site_clicked) + int(site_sel in site_ids) + int(ops_clicked) + int(ops_sel in ops_ids) + int(opened == "0") + int(attr("data-folded") == str(n_ops)), 6,
                "site=%s/%r ops=%s/%r folded after link=%s" % (site_clicked, site_sel, ops_clicked, ops_sel, opened))

        # the line-type filter shows the tasks that have such a line, folded or not
        kinds = {}
        for l in data["linien"]:
            if member in (l["q"], l["z"]):
                kinds[l["k"]] = kinds.get(l["k"], 0) + 1
        kind = sorted(kinds, key=lambda k: -kinds[k])[0]

        def has_kind(ids):
            return len({i for l in data["linien"] if l["k"] == kind for i in (l["q"], l["z"]) if i in ids})
        want_ops, want_site = has_kind(ops_ids), has_kind(site_ids)
        flip = "(function(){var b=document.querySelector('[data-type=\"%s\"]');if(!b){return false}b.click();return b.getAttribute('aria-pressed')})()" % kind
        pressed = p.ev(flip)
        p.cdp.wait(0.6)
        rows_folded, rows_site = rows("ops-task"), rows("site-task")
        p.ev("window.gehirn3d.toggleNode(%s)" % json.dumps(kid))
        p.cdp.wait(0.6)
        rows_open = rows("ops-task")
        p.ev("window.gehirn3d.toggleNode(%s)" % json.dumps(kid))
        p.ev(flip)
        p.cdp.wait(0.6)
        p.check("fold: the line-type filter reaches the folded tasks, unfolded or not alike (N von N)",
                int(pressed == "true") + int(want_ops > 0) + int(rows_folded == want_ops) + int(rows_site == want_site) + int(rows_open == want_ops) + int(rows("ops-task") == 0), 6,
                "kind=%s want ops=%s site=%s got folded=%s site=%s open=%s" % (kind, want_ops, want_site, rows_folded, rows_site, rows_open))

        # a folded task has no place in the picture: no gate ring, no firing; twin: the same on a task that is shown
        p.ev("window.gehirn3d.setStyle('classic')")
        p.ev("window.gehirn3d.lockQuality(0)")
        p.cdp.wait(1.0)
        def snap():  # the whole page as pixels: the hash of pixelStats is too coarse to see a small ring
            return p.cdp.call("Page.captureScreenshot", format="png")["data"]
        s0, s1 = snap(), snap()
        gates = '[{"id":"T1","result":"pass","red_probe":"seen"},{"id":"T2","result":"fail"}]'
        p.ev("window.gehirn3d.setActivity(%s,{gates:%s})" % (json.dumps(member), gates))
        p.cdp.wait(1.0)
        s2 = snap()
        pulse_folded = p.ev("window.gehirn3d.pulse(%s)" % json.dumps(member))
        p.cdp.wait(1.2)
        p.ev("window.gehirn3d.setActivity(%s,{gates:%s})" % (json.dumps(site), gates))
        p.cdp.wait(1.0)
        s3 = snap()
        p.cdp.wait(1.2)
        pulse_shown = p.ev("window.gehirn3d.pulse(%s)" % json.dumps(site))
        p.check("fold: no gate ring and no firing for a folded task (twin: a shown task gets both) (N von N)",
                int(s0 == s1) + int(s2 == s1) + int(pulse_folded is False) + int(s3 != s2) + int(pulse_shown is True), 5,
                "control=%s ring on folded unchanged=%s pulse folded=%s ring on shown changed=%s pulse shown=%s" % (s0 == s1, s2 == s1, pulse_folded, s3 != s2, pulse_shown))

        # the search of two letters shows folded tasks again, clearing it hides them again
        search("ops-task")
        found = rows("ops-task")
        search("")
        p.check("fold: a search shows the folded tasks and clearing it folds them away again (N von N)",
                int(found == n_ops) + int(rows("ops-task") == 0) + int(attr("data-folded") == str(n_ops)), 3, "found=%s after clearing=%s" % (found, rows("ops-task")))
        errors = p.ev("window.__err ? window.__err.length : -1")
        violations = p.ev("window.__v ? window.__v.length : -1")
        p.check("fold: 0 page errors, 0 CSP violations", int(errors == 0) + int(violations == 0), 2, "errors=%s violations=%s" % (errors, violations))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=tempfile.gettempdir())
    ap.add_argument("--json", default=None)
    ap.add_argument("--shots", default=str(Path(tempfile.gettempdir()) / "brain3d-shots"))
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=int(os.environ.get("B3_DEBUG_PORT", "9361")))  # parallel runs (mutants of another arm) need their own port
    ap.add_argument("--gl", default="swiftshader", choices=("swiftshader", "gpu"))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--big", type=int, default=1000)
    ap.add_argument("--skip-big", action="store_true")
    ap.add_argument("--only", default=None, choices=("demo", "big", "fold"))
    args = ap.parse_args(argv)
    p = Probe(args)
    try:
        if args.only in (None, "demo"):
            scenario_demo(p, args)
        if args.only in (None, "big") and not args.skip_big:
            scenario_big(p, args)
        if args.only in (None, "fold"):
            scenario_fold(p, args)
    finally:
        p.stop_chrome()
        shutil.rmtree(p.profile, ignore_errors=True)
    bad = [r for r in p.results if r["passed"] != r["total"]]
    print("PROBE %d of %d checks complete, %d not" % (len(p.results) - len(bad), len(p.results), len(bad)))
    if args.json:
        Path(args.json).write_text(json.dumps(p.results, indent=1) + "\n", encoding="utf-8")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())

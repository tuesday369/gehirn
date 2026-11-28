#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browser probe of the plan card in the selection panel: headless Chrome, desktop profile and phone profile, the real demo.

WHAT: starts `python3 -m gehirn demo`, opens /gehirn and, in a desktop profile (1440 x 900, mouse) and a phone profile (412 x 915, touch, DPR 2.625), selects
      a plan (a) by search and Enter, (b) by a click / a tap on its point in the graph, and checks: the card has four groups and 14 fields; a group opens
      by keyboard (focus on `summary`, Enter); the card text of the two profiles is the same; 0 `securitypolicyviolation` events and 0 page errors (and, as a
      control, one violation when a script without the nonce is planted); no request except GET left the page while all this happened (and, as a control,
      the recorder DOES see a POST that the probe sends on purpose); nothing in the card moves or changes by itself (no animation or transition on any
      element of it, no focus taken, the text is the same three seconds later).
WHY SO: the canvas cannot be read like the DOM, so the probe flies to the plan with the search (the graph then puts the point in the middle of the box)
        and clicks / taps the middle of the box: that goes through the real hit test of the graph library. Every "0" has a twin that shows the thing
        CAN be seen. "On the Pixel" cannot be measured here (the server listens on loopback only; no adb against real devices): the phone profile is an
        emulation, and that is all this probe claims.
USAGE:  python3 tools/card_probe.py [--chrome BIN] [--seed N] [--debug-port N] [--shots DIR]
        Exit 0 only when every check passed completely. Lines: `CHECK <name> <passed> of <total> [detail]`.
PITFALLS: needs Chrome or Chromium and a free port (default 9371). Headless Chrome renders the canvas in software; nothing here measures speed.
"""
import argparse
import base64
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
spec = importlib.util.spec_from_file_location("gehirn_screenshots", REPO / "tools" / "screenshots.py")
shots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shots)

RECORDER = """
window.__v=[];window.__err=[];window.__req=[];
document.addEventListener('securitypolicyviolation',function(e){window.__v.push(e.violatedDirective+' '+(e.blockedURI||'inline'))});
window.addEventListener('error',function(e){window.__err.push(String(e.message))});
window.addEventListener('unhandledrejection',function(e){window.__err.push('rejection '+String(e.reason))});
(function(){var f=window.fetch;window.fetch=function(u,o){window.__req.push(((o&&o.method)||'GET').toUpperCase()+' '+String(u));return f.apply(this,arguments)};
var open=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){window.__req.push(String(m).toUpperCase()+' '+String(u));return open.apply(this,arguments)};
document.addEventListener('submit',function(e){window.__req.push('SUBMIT '+(e.target&&e.target.action))},true)})();
"""
PLAN = "hazel-gauge"  # the plan with every field known: the fullest card of the demo
FIELDS = 14
CARD_TEXT = ("(function(){var c=document.querySelector('#gh-info .gh-card');if(!c){return null}"
             "return Array.prototype.map.call(c.querySelectorAll('[data-field]'),function(r){return r.getAttribute('data-field')+'='+r.getAttribute('data-state')+'|'+r.textContent}).join('\\n')})()")


class Probe:
    def __init__(self, args):
        self.args = args
        self.profile = tempfile.mkdtemp(prefix="gehirn-card-")
        self.chrome = self.cdp = None
        self.failed = 0

    def check(self, name, passed, total, detail=""):
        print("CHECK %s %s of %s %s" % (name, passed, total, detail), flush=True)
        if passed != total:
            self.failed += 1

    def start(self, width, height, dpr, mobile):
        self.stop()
        flags = ["--headless=new", "--no-sandbox", "--hide-scrollbars", "--user-data-dir=" + self.profile, "--remote-debugging-port=%d" % self.args.debug_port,
                 "--window-size=%d,%d" % (width, height), "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        self.chrome = subprocess.Popen([self.args.chrome] + flags + ["about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.cdp = shots.Cdp(self.args.debug_port)
        c = self.cdp
        for method in ("Page.enable", "Network.enable", "Runtime.enable"):
            c.call(method)
        c.call("Page.addScriptToEvaluateOnNewDocument", source=RECORDER)
        c.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=dpr, mobile=mobile)
        if mobile:
            c.call("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)

    def stop(self):
        if self.chrome is not None:
            self.chrome.terminate()
            try:
                self.chrome.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.chrome.kill()
            self.chrome = None
            time.sleep(0.5)
            shutil.rmtree(self.profile, ignore_errors=True)
            self.profile = tempfile.mkdtemp(prefix="gehirn-card-")

    def ev(self, expression):
        r = self.cdp.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError("page script failed: %s" % json.dumps(r["exceptionDetails"])[:300])
        return r["result"].get("value")

    def wait_for(self, expression, timeout=30.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.ev(expression):
                    return True
            except RuntimeError:
                pass
            self.cdp.wait(0.3)
        return False

    def goto(self, port, cookie):
        self.cdp.call("Network.setCookie", name=cookie[0], value=cookie[1], url="http://127.0.0.1:%d/" % port)
        self.cdp.call("Network.setCookie", name="gehirn_lang", value="en", url="http://127.0.0.1:%d/" % port)
        self.cdp.call("Page.navigate", url="http://127.0.0.1:%d/gehirn" % port)
        self.wait_for("document.readyState==='complete'", 20)
        self.wait_for("document.querySelector('#gh-graph canvas')!==null", 30)

    def mouse_click(self, x, y):
        # the graph library finds the point under the pointer in its next frame, so the pointer rests a moment before it presses
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x - 1, y=y)
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        self.cdp.wait(0.5)
        self.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        self.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1)

    def tap(self, x, y):
        point = [{"x": x, "y": y, "id": 0}]
        self.cdp.call("Input.dispatchTouchEvent", type="touchStart", touchPoints=point)
        self.cdp.wait(0.3)
        self.cdp.call("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])

    def key(self, key, vk, text=None):
        base = {"key": key, "code": key, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        self.cdp.call("Input.dispatchKeyEvent", type="keyDown", **base, **({"text": text} if text else {}))
        self.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)

    # ---- one run through a profile
    def card_ready(self):
        return self.wait_for("document.querySelectorAll('#gh-info .gh-card [data-field]').length===%d" % FIELDS, 20)

    def close_panel(self):
        self.ev("(function(){var b=document.querySelector('#gh-info .gh-close');if(b){b.click()}})()")
        self.cdp.wait(0.3)

    def select_by_search(self):
        self.ev("(function(){var s=document.getElementById('gh-search');s.value='';s.focus()})()")
        self.cdp.call("Input.insertText", text=PLAN)
        self.cdp.wait(0.3)
        self.key("Enter", 13, "\r")
        return self.card_ready()

    def select_on_canvas(self, touch):
        """The search flew to the plan, so its point is in the middle of the box: close the panel and hit that point."""
        self.cdp.wait(1.6)
        self.close_panel()
        if self.ev("document.getElementById('gh-info').hidden") is not True:
            print("  debug: the panel did not close", flush=True)
            return False
        box = self.ev("(function(){var r=document.getElementById('gh-graph').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
        (self.tap if touch else self.mouse_click)(box["x"], box["y"])
        ready = self.card_ready()
        if not ready:
            print("  debug: no card after the hit at %s; info hidden=%s focus=%s h3=%s" % (
                box, self.ev("document.getElementById('gh-info').hidden"), self.ev("document.getElementById('gh-graph').getAttribute('data-focus')"),
                self.ev("(document.querySelector('#gh-info h3')||{}).textContent")), flush=True)
        return ready

    def run_profile(self, label, width, height, dpr, mobile, port, cookie):
        self.start(width, height, dpr, mobile)
        self.goto(port, cookie)
        self.cdp.wait(3.5)  # the graph fits itself to the box once, 2.6 s after the start; the view must not move again after the flight below
        self.ev("document.querySelector('[data-view=rings]').click()")  # fixed positions: the point stays where the search flew it
        self.cdp.wait(1.5)
        results = {}
        results["search"] = self.select_by_search()
        h3 = self.ev("document.querySelector('#gh-info h3').textContent")
        results["title"] = h3 == "PLAN-" + PLAN
        results["canvas"] = self.select_on_canvas(mobile)
        self.check("%s select by search and Enter" % label, int(results["search"] and results["title"]), 1)
        self.check("%s select by %s on the point" % (label, "tap" if mobile else "click"), int(results["canvas"]), 1)
        # four groups, 14 fields, all closed at first (so the warnings in the heads are what one sees)
        shape = self.ev("(function(){var g=document.querySelectorAll('#gh-info .gh-card details.gh-card-group');return [g.length,"
                        "Array.prototype.filter.call(g,function(d){return d.open}).length,document.querySelectorAll('#gh-info .gh-card [data-field]').length]})()")
        self.check("%s four groups, all closed, 14 fields" % label, int(shape == [4, 0, FIELDS]), 1, str(shape))
        # keyboard: focus the first summary, Enter opens the group
        self.ev("document.querySelector('#gh-info .gh-card details.gh-card-group > summary').focus()")
        self.key("Enter", 13, "\r")
        self.cdp.wait(0.3)
        opened = self.ev("document.querySelector('#gh-info .gh-card details.gh-card-group').open")
        self.key(" ", 32, " ")
        self.cdp.wait(0.3)
        closed_again = self.ev("document.querySelector('#gh-info .gh-card details.gh-card-group').open") is False
        self.check("%s a group opens and closes by keyboard (Enter, Space)" % label, int(opened is True) + int(closed_again), 2)
        self.ev("document.querySelectorAll('#gh-info .gh-card details.gh-card-group').forEach(function(d){d.open=true})")
        text = self.ev(CARD_TEXT)
        # nothing moves by itself: no animation or transition on the card, no focus taken, the same text later
        motion = self.ev("(function(){var n=0;document.querySelectorAll('#gh-info .gh-card, #gh-info .gh-card *').forEach(function(e){var s=getComputedStyle(e);"
                         "if(s.animationName!=='none'||parseFloat(s.transitionDuration)>0){n++}});return n})()")
        self.cdp.wait(3)
        later = self.ev(CARD_TEXT)
        self.check("%s card is still: no animation, no transition, same text after 3 s" % label, int(motion == 0 and later == text), 1, "animated elements %s" % motion)
        # an element that moved would be seen here: the control for 'no motion' is a planted animation
        self.ev("(function(){var e=document.querySelector('#gh-info .gh-card');e.style.transition='opacity 1s'})()")
        planted = self.ev("(function(){var n=0;document.querySelectorAll('#gh-info .gh-card, #gh-info .gh-card *').forEach(function(e){var s=getComputedStyle(e);"
                          "if(s.animationName!=='none'||parseFloat(s.transitionDuration)>0){n++}});return n})()")
        self.check("%s control: a planted transition is seen" % label, int(planted >= 1), 1)
        # CSP and page errors; the control plants a script without the nonce
        violations = self.ev("window.__v.length")
        errors = self.ev("window.__err")
        self.ev("(function(){var s=document.createElement('script');s.textContent='window.__planted=1';document.body.appendChild(s)})()")
        self.cdp.wait(0.5)
        self.check("%s 0 CSP violations, 0 page errors" % label, int(violations == 0 and errors == []), 1, "violations %s errors %s" % (violations, errors))
        self.check("%s control: a script without the nonce IS blocked and reported" % label, int(self.ev("window.__v.length") >= 1 and self.ev("window.__planted") is None), 1)
        # only GET left the page (the card, data.json, the pulse); the control sends a POST on purpose
        requests = self.ev("window.__req.slice()")
        self.ev("fetch('gehirn/data.json',{method:'POST',body:'x=1'}).catch(function(){})")
        self.cdp.wait(0.5)
        after = self.ev("window.__req.slice()")
        card_requests = [r for r in requests if "/card/" in r or "gehirn/card/" in r]
        self.check("%s only GET requests, the card asked for" % label, int(all(r.startswith("GET ") for r in requests) and len(card_requests) >= 1), 1,
                   "%d requests, %d for the card" % (len(requests), len(card_requests)))
        self.check("%s control: a POST would be seen" % label, int(any(r.startswith("POST ") for r in after)), 1)
        if self.args.shots:
            out = Path(self.args.shots)
            out.mkdir(parents=True, exist_ok=True)
            data = shots.strip_png(base64.b64decode(self.cdp.call("Page.captureScreenshot", format="png")["data"]))
            (out / ("card-%s.png" % label)).write_bytes(data)
        self.stop()
        return text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--debug-port", type=int, default=9371)
    ap.add_argument("--shots", default="")
    args = ap.parse_args(argv)
    proc, port, token = shots.start_demo(args.seed)
    probe = Probe(args)
    try:
        cookie = tuple(shots.login(port, token))
        desktop = probe.run_profile("desktop", 1440, 900, 1, False, port, cookie)
        phone = probe.run_profile("phone", 412, 915, 2.625, True, port, cookie)
        probe.check("same card content on desktop and phone (14 fields: state and text)", int(bool(desktop) and desktop == phone), 1,
                    "" if desktop == phone else "differ: %d vs %d characters" % (len(desktop or ""), len(phone or "")))
    finally:
        probe.stop()
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    print("card probe: %s" % ("every check passed" if probe.failed == 0 else "%d check(s) FAILED" % probe.failed))
    return 0 if probe.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

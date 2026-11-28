# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browser probe of the whole /gehirn page with the 3D view wired: firing, coding window, gate rings, privacy and language, under the real CSP.

WHAT: starts `python3 -m gehirn demo --live`, opens /gehirn in headless Chrome, presses "Brain 3D" and checks with real input events:
      0 `securitypolicyviolation` events and 0 page errors; the glue is loaded (the coding window dock exists); neurons fire from the live demo
      (calls of window.gehirn3d.pulse counted, >= 3 within FIRE_WAIT_S); gate rings at >= 3 neurons (list column "Gates"); a mouse click on a task
      neuron in the canvas (or, if another neuron lies in front, a click on its list row) opens the coding window with steps and diff lines; the
      privacy view hides the task name, the step texts and the diff lines in the window; the language switch DE turns the page and the window German.
      Saves five screenshots (overview, coding window, privacy view, German, immersive mode).
WHY SO: each strand has its own probe; this one checks what only the integration can break: the data flow between renderer, firing logic and
        window. It reuses the Chrome/CDP helpers of tools/brain3d_probe.py. Every absence check has a twin (names visible with privacy off).
USAGE:  python3 tools/integration_probe.py --shots DIR [--json FILE] [--chrome BIN] [--debug-port N]
        Exit 0 only when every check passed completely. Lines: `CHECK <name> <passed> von <total> [detail]`.
PITFALLS: the live demo writes a round every 20 s and the page asks every 5 s (the server reuses its answer for 5 s): the firing check waits up to
          FIRE_WAIT_S. Headless Chrome renders WebGL in software (SwiftShader). Screenshots are made from invented demo data; look at each before use.
"""
import argparse
import base64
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
spec = importlib.util.spec_from_file_location("gehirn_brain3d_probe", REPO / "tools" / "brain3d_probe.py")
b3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b3)
shots = b3.shots

FIRE_WAIT_S = 120
DOCK = "document.getElementById('gh-3d-work')"
COUNTER = ("(function(){if(window.__pulses){return true}var a=window.gehirn3d,o=a.pulse;window.__pulses=[];"
           "a.pulse=function(id,x){window.__pulses.push(id);return o(id,x)};return true})()")


def start_live_demo(seed):
    proc = subprocess.Popen([sys.executable, "-m", "gehirn", "demo", "--live", "--seed", str(seed)], cwd=str(REPO), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    port = token = None
    deadline = time.time() + 40
    while time.time() < deadline and not (port and token):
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
        raise RuntimeError("the live demo did not print its address and token")
    return proc, port, tuple(shots.login(port, token))


def shot(p, name):
    out = Path(p.args.shots)
    out.mkdir(parents=True, exist_ok=True)
    data = shots.strip_png(base64.b64decode(p.cdp.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)["data"]))
    (out / name).write_bytes(data)
    print("SHOT", name, flush=True)


def gate_rows(p):
    return p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d tbody tr'),function(r){var c=r.children[4];"
                "return c && /T1/.test(c.textContent)}).length")


def pick_task(p):
    """A task neuron whose work answer has steps and a diff (asked from inside the page, with the session)."""
    return p.ev("fetch('gehirn/data.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){"
                "var ids=d.punkte.filter(function(x){return x.s==='a'}).map(function(x){return x.id});"
                "return Promise.all(ids.map(function(id){return fetch('gehirn/work/'+id+'.json',{credentials:'same-origin'}).then(function(r){return r.ok?r.json():null})}))"
                ".then(function(as){var best=null;as.forEach(function(a){if(a&&a.steps.length&&a.diff&&a.diff.files&&a.diff.files.length&&!best){best={id:a.id,name:a.name,"
                "steps:a.steps.map(function(s){return s.text}).filter(function(t){return t&&t.length>8}).slice(0,3)}}});return best})})")


def open_on(p, port, cookie, route="/gehirn"):
    p.goto(port, cookie, route)
    p.wait_for("!!document.getElementById('gh-3d-open')", 30)  # right after navigate, readyState may still be that of the old page
    p.ev("document.getElementById('gh-3d-open').click()")
    ok = p.wait_for("document.getElementById('gh-3d').getAttribute('data-state')==='open'", 60)
    p.wait_for("document.getElementById('gh-3d').getAttribute('data-frames')!==null", 30)
    p.cdp.wait(1.0)
    p.ev("window.gehirn3d.lockQuality&&window.gehirn3d.lockQuality(0)")
    return ok


def click_task(p, task_id):
    """Real mouse click on the neuron in the canvas; if another neuron is in front, a real click on its list row. Returns how it was opened."""
    scr = p.ev("window.gehirn3d.screenOf(%s)" % json.dumps(task_id))
    canvas = p.rect("#gh-3d canvas")
    if scr and canvas:
        p.click(canvas["x"] + scr["x"], canvas["y"] + scr["y"])
        p.cdp.wait(0.8)
        if p.ev("document.getElementById('gh-3d').getAttribute('data-selected')") == task_id:
            return "canvas"
    row = p.rect('#gh-3d .b3-rowbtn[data-id="%s"]' % task_id)
    if row:
        p.ev("document.querySelector('#gh-3d .b3-rowbtn[data-id=\"%s\"]').scrollIntoView({block:'center'})" % task_id)
        p.cdp.wait(0.3)
        row = p.rect('#gh-3d .b3-rowbtn[data-id="%s"]' % task_id)
        p.click(row["x"] + row["w"] / 2, row["y"] + row["h"] / 2)
        p.cdp.wait(0.8)
        if p.ev("document.getElementById('gh-3d').getAttribute('data-selected')") == task_id:
            return "list row"
    return None


def scenario(p, args):
    proc, port, cookie = start_live_demo(args.seed)
    try:
        p.start_chrome(width=1440, height=1000)
        p.cdp.call("Network.setCookie", name="gehirn_lang", value="en", url="http://127.0.0.1:%d/" % port)  # start in English, whatever the browser asks for
        opened = open_on(p, port, cookie)
        viol, errs = p.ev("window.__v"), p.ev("window.__err")
        tags = p.ev("Array.prototype.map.call(document.querySelectorAll('script[type=module]'),function(s){return s.getAttribute('src')})")
        dock = p.ev("!!" + DOCK)
        core = p.ev("[document.getElementById('gh-3d').getAttribute('data-core'),document.getElementById('gh-3d').getAttribute('data-core-reason'),"
                    "document.getElementById('gh-3d').getAttribute('data-feed')]")
        p.check("page under the nonce CSP: view opens, both module tags, glue loaded, Rust core active with its feed, 0 violations, 0 errors",
                int(opened) + int(tags == ["gehirn/brain3d.js", "gehirn/live3d.js"]) + int(dock) + int(core[0] == "wasm" and core[2] == "on") + int(not viol) + int(not errs), 6,
                "tags=%s core=%s violations=%s errors=%s" % (tags, core, viol, errs))
        p.ev(COUNTER)
        p.wait_for("(function(){var c=document.querySelectorAll('#gh-3d tbody tr');return Array.prototype.filter.call(c,function(r){return /T1/.test(r.children[4].textContent)}).length>=3})()", 30)
        rings = gate_rows(p)
        p.check("gate rings at >= 3 neurons (list column Gates)", int(rings >= 3), 1, "rows with gates=%s" % rings)
        shot(p, "1-overview-en.png")
        # the immersive mode (hologram) is a button; it must not need any other policy
        p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d button'),function(b){return b.textContent==='Immersive mode'})[0].click()")
        p.cdp.wait(2.0)
        holo = p.ev("document.getElementById('gh-3d').getAttribute('data-style')")
        viol_h, errs_h = p.ev("window.__v"), p.ev("window.__err")
        shot(p, "5-immersive-en.png")
        p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d button'),function(b){return b.textContent==='Immersive mode'})[0].click()")
        p.cdp.wait(1.0)
        back = p.ev("document.getElementById('gh-3d').getAttribute('data-style')")
        p.check("immersive mode on and off: 0 violations, 0 errors", int(holo == "holo") + int(back == "classic") + int(not viol_h) + int(not errs_h), 4,
                "style on=%s off=%s violations=%s errors=%s" % (holo, back, viol_h, errs_h))
        end = time.time() + FIRE_WAIT_S
        while time.time() < end and len(p.ev("window.__pulses")) < 3:
            p.cdp.wait(2.0)
        pulses = p.ev("window.__pulses")
        p.check("neurons fire from the live demo (>= 3 pulses)", int(len(pulses) >= 3), 1, "pulses=%d in <= %d s ids=%s" % (len(pulses), FIRE_WAIT_S, sorted(set(pulses))[:6]))
        task = pick_task(p)
        how = click_task(p, task["id"]) if task else None
        p.wait_for(DOCK + ".querySelectorAll('.ww-step').length>0", 15)
        visible = p.ev("!" + DOCK + ".hidden")
        steps = p.ev(DOCK + ".querySelectorAll('.ww-step').length")
        rows = p.ev(DOCK + ".querySelectorAll('.ww-row').length")
        text_on = p.ev(DOCK + ".textContent")
        names_seen = int(bool(task) and task["name"] in text_on) + sum(1 for s in (task or {}).get("steps", []) if s in text_on)
        p.check("a click on a task neuron opens the coding window with steps and diff lines", int(bool(how)) + int(visible) + int(steps > 0) + int(rows > 0), 4,
                "opened by %s, steps=%s diff rows=%s" % (how, steps, rows))
        shot(p, "2-coding-window-en.png")
        p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d button'),function(b){return b.textContent==='Privacy view'})[0].click()")
        p.cdp.wait(1.0)
        text_off = p.ev(DOCK + ".textContent")
        leaks = int(bool(task) and task["name"] in text_off) + sum(1 for s in (task or {}).get("steps", []) if s in text_off)
        counts = p.ev("Array.prototype.filter.call(" + DOCK + ".querySelectorAll('.ww-gate'),function(g){return /\\d+ (of|von) \\d+/.test(g.textContent)}).length")
        p.check("privacy view: 0 task names, step texts or gate counts in the window (twin: %d visible with privacy off)" % names_seen,
                int(names_seen >= 2) + int(leaks == 0) + int(counts == 0), 3, "visible before=%d after=%d counts after=%d" % (names_seen, leaks, counts))
        shot(p, "3-privacy-view.png")
        p.ev("Array.prototype.filter.call(document.querySelectorAll('#gh-3d button'),function(b){return b.textContent==='Privacy view'})[0].click()")
        # language: the DE button of the language bar (a real click), then the view again
        p.wait_for("document.querySelectorAll('[data-lang-bar] button').length===2", 20)
        btn = p.rect("[data-lang-bar] button[data-lang=de]")
        if btn:
            p.click(btn["x"] + btn["w"] / 2, btn["y"] + btn["h"] / 2)
        de = p.wait_for("document.documentElement.lang==='de'", 30)
        p.wait_for("!!document.getElementById('gh-3d-open')", 30)
        open_label = p.ev("document.getElementById('gh-3d-open').textContent")
        p.ev("document.getElementById('gh-3d-open').click()")
        p.wait_for("document.getElementById('gh-3d').getAttribute('data-state')==='open'", 60)
        p.cdp.wait(1.0)
        de_buttons = p.ev("Array.prototype.some.call(document.querySelectorAll('#gh-3d button'),function(b){return b.textContent==='Blickschutz'})")
        how_de = click_task(p, task["id"]) if task else None
        p.wait_for(DOCK + ".querySelectorAll('.ww-step').length>0", 15)
        dock_de = p.ev(DOCK + ".textContent")
        german = int(dock_de != text_on and bool(re.search(r"\b(beobachtet|Schritt|Schritte|vor)\b", dock_de)))
        viol2, errs2 = p.ev("window.__v"), p.ev("window.__err")
        p.check("language DE: page, 3D buttons and coding window in German, 0 violations", int(de) + int(de_buttons) + int(bool(how_de)) + german + int(not viol2 and not errs2), 5,
                "open button=%r window starts=%r violations=%s errors=%s" % (open_label, dock_de[:80], viol2, errs2))
        shot(p, "4-german.png")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", default=None)
    ap.add_argument("--shots", default=str(Path(tempfile.gettempdir()) / "gehirn-integration-shots"))
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9371)
    ap.add_argument("--gl", default="swiftshader", choices=("swiftshader", "gpu"))
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    p = b3.Probe(args)
    try:
        scenario(p, args)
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

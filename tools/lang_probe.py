# SPDX-License-Identifier: AGPL-3.0-or-later
"""Browser probe of the language switch: the graph page in headless Chrome, a click on DE, the keyboard, the memory of the choice.

WHAT: starts the REAL demo (`python3 -m gehirn demo`), opens /gehirn in headless Chrome over the DevTools protocol and checks: the page starts in English
      with the buttons DE and EN (aria-pressed); a real mouse click on DE reloads the page in German (boards, legend, controls), sets <html lang>,
      `window.gehirnLang`, the cookie and the storage, fires `gehirn:langchange` once; the choice survives a new visit and also rules the pages without script
      (/arms); the keyboard (Enter, Space) switches back; the German side panel of the graph script opens on a search hit; 0 CSP violations and 0 page
      errors in all of it; as a control, a violation IS counted when the recorder sees one.
WHY SO: the switch is a script, a cookie and a server-rendered page working together; only a browser shows that they agree. Every absence check has a twin.
USAGE:  python3 tools/lang_probe.py [--shots DIR] [--chrome BIN] [--debug-port N] [--seed N]
        Exit 0 only when every check passed completely. Lines: `CHECK <name> <passed> von <total> [detail]`.
PITFALLS: needs Chrome/Chromium and a free debugging port (default 9371). The screenshots come from invented demo data; look at them before use.
"""
import argparse
import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import screenshots as shots  # noqa: E402  (the minimal DevTools client and the demo starter live there)

RECORDER = """
(function () {
  function bump(k) { try { sessionStorage.setItem(k, String(Number(sessionStorage.getItem(k) || 0) + 1)); } catch (e) {} }
  document.addEventListener("securitypolicyviolation", function () { bump("rec_csp"); });
  window.addEventListener("error", function () { bump("rec_err"); });
  window.addEventListener("unhandledrejection", function () { bump("rec_err"); });
  window.addEventListener("gehirn:langchange", function (e) {
    bump("rec_events");
    try { sessionStorage.setItem("rec_last", JSON.stringify(e.detail)); } catch (x) {}
  });
})();
"""


class Probe:
    def __init__(self, args):
        self.args = args
        self.results = []
        self.profile = tempfile.mkdtemp(prefix="gehirn-lang-")
        self.chrome = None
        self.cdp = None

    def start_chrome(self):
        flags = ["--headless=new", "--no-sandbox", "--hide-scrollbars", "--user-data-dir=" + self.profile, "--remote-debugging-port=%d" % self.args.debug_port,
                 "--window-size=1440,900", "--lang=en-US"]
        self.chrome = subprocess.Popen([self.args.chrome] + flags + ["about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.cdp = shots.Cdp(self.args.debug_port)
        for method in ("Page.enable", "Network.enable", "Runtime.enable"):
            self.cdp.call(method)
        self.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=RECORDER)
        # the machine's own locale must not decide the start language of the probe: the header is set here (the server reads Accept-Language)
        ua = self.ev("navigator.userAgent")
        self.cdp.call("Emulation.setUserAgentOverride", userAgent=ua, acceptLanguage="en-US,en;q=0.9")
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)

    def stop_chrome(self):
        if self.chrome is not None:
            self.chrome.terminate()
            try:
                self.chrome.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.chrome.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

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

    def goto(self, port, cookie, route):
        self.cdp.call("Network.setCookie", name=cookie[0], value=cookie[1], url="http://127.0.0.1:%d/" % port)
        self.cdp.call("Page.navigate", url="http://127.0.0.1:%d%s" % (port, route))
        self.cdp.wait(0.5)
        self.wait_for("document.readyState==='complete'", 20)

    def center(self, selector):
        r = self.ev("(function(){var e=document.querySelector(%s);if(!e){return null}var r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()" % json.dumps(selector))
        if not r:
            raise RuntimeError("no element " + selector)
        return r["x"], r["y"]

    def click(self, selector):
        x, y = self.center(selector)
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="none", buttons=0, clickCount=0)
        self.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        self.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)

    def key(self, key, vk, text=None):
        base = {"key": key, "code": key, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        self.cdp.call("Input.dispatchKeyEvent", type="keyDown", **base, **({"text": text} if text else {}))
        self.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)

    def check(self, name, passed, total, detail=""):
        self.results.append({"name": name, "passed": passed, "total": total, "detail": detail})
        print("CHECK %s %s von %s %s" % (name, passed, total, detail), flush=True)

    def verdict(self):
        return all(r["passed"] == r["total"] for r in self.results)

    def counts(self):
        return self.ev("({csp:Number(sessionStorage.getItem('rec_csp')||0),err:Number(sessionStorage.getItem('rec_err')||0),events:Number(sessionStorage.getItem('rec_events')||0),"
                       "last:sessionStorage.getItem('rec_last')})")

    def state(self):
        return self.ev("({lang:document.documentElement.lang,g:window.gehirnLang,store:(function(){try{return localStorage.getItem('gehirn_lang')}catch(e){return 'x'}})(),"
                       "cookie:document.cookie,buttons:Array.prototype.map.call(document.querySelectorAll('[data-lang-bar] button'),function(b){return b.textContent+':'+b.getAttribute('aria-pressed')}),"
                       "text:document.body.innerText})")

    def shot(self, name):
        out = Path(self.args.shots)
        out.mkdir(parents=True, exist_ok=True)
        data = shots.strip_png(base64.b64decode(self.cdp.call("Page.captureScreenshot", format="png")["data"]))
        (out / name).write_bytes(data)


def run(args):
    p = Probe(args)
    proc, port, token = shots.start_demo(args.seed)
    try:
        cookie = tuple(shots.login(port, token))
        p.start_chrome()
        # 1. English start
        p.goto(port, cookie, "/gehirn")
        p.wait_for("document.querySelectorAll('[data-lang-bar] button').length===2", 20)
        s = p.state()
        ok = [s["lang"] == "en", s["g"] == "en", s["buttons"] == ["DE:false", "EN:true"], "Needs you" in s["text"], "Eingreifen nötig" not in s["text"], s["store"] is None]
        p.check("starts in English with the buttons DE and EN", sum(ok), len(ok), json.dumps(s["buttons"]))
        # 2. a real click on DE
        p.click("[data-lang-bar] button[data-lang=de]")
        p.wait_for("document.documentElement.lang==='de' && document.querySelectorAll('[data-lang-bar] button').length===2", 30)
        p.cdp.wait(1.5)
        s = p.state()
        c = p.counts()
        ok = [s["lang"] == "de", s["g"] == "de", s["buttons"] == ["DE:true", "EN:false"], "Eingreifen nötig" in s["text"], "Needs you" not in s["text"],
              "Nächste 14 Tage" in s["text"], "Drehen" in s["text"], s["store"] == "de", "gehirn_lang=de" in s["cookie"], c["events"] == 1,
              json.loads(c["last"] or "{}") == {"lang": "de", "previous": "en"}]
        p.check("a click on DE shows the page in German and keeps the choice", sum(ok), len(ok), "events=%s last=%s" % (c["events"], c["last"]))
        p.shot("gehirn-de.png")
        # 3. the choice survives a new visit, and rules the page without script
        p.goto(port, cookie, "/gehirn")
        p.wait_for("document.querySelectorAll('[data-lang-bar] button').length===2", 20)
        s1 = p.state()
        p.goto(port, cookie, "/arms")
        s2 = p.state()
        ok = [s1["lang"] == "de", "Eingreifen nötig" in s1["text"], s2["lang"] == "de", "Aktiv (höchstens" in s2["text"], "Wand" in s2["text"], "Needs you" not in s2["text"]]
        p.check("the choice is kept for a new visit and for the pages without script", sum(ok), len(ok))
        # 4. the side panel of the graph script in German
        p.goto(port, cookie, "/gehirn")
        p.wait_for("document.getElementById('gh-search')!==null", 20)
        p.cdp.wait(3.0)
        p.ev("(function(){var f=document.getElementById('gh-search');f.focus();f.value='alder';f.dispatchEvent(new Event('input',{bubbles:true}));})()")
        p.cdp.wait(0.5)
        p.key("Enter", 13, "\r")
        opened = p.wait_for("(function(){var i=document.getElementById('gh-info');return !!i && !i.hidden && i.textContent.length>0})()", 15)
        panel = p.ev("document.getElementById('gh-info').textContent") if opened else ""
        ok = [opened, "Verknüpfte Dokumente" in panel, "Abhängigkeiten" in panel, "Linked documents" not in panel, "Auswahl schließen" in (p.ev("(document.querySelector('#gh-info .gh-close')||{getAttribute:function(){return ''}}).getAttribute('aria-label')") or "")]
        p.check("the side panel of the graph script speaks German", sum(ok), len(ok), panel[:80].replace("\n", " "))
        p.shot("gehirn-de-panel.png")
        # 5. the keyboard: Enter on the EN button, Space on the DE button
        p.ev("document.querySelector('[data-lang-bar] button[data-lang=en]').focus()")
        p.key("Enter", 13, "\r")
        back = p.wait_for("document.documentElement.lang==='en' && document.querySelectorAll('[data-lang-bar] button').length===2", 30)
        p.cdp.wait(1.0)
        s = p.state()
        ok = [back, s["g"] == "en", "Needs you" in s["text"], s["buttons"] == ["DE:false", "EN:true"]]
        p.ev("document.querySelector('[data-lang-bar] button[data-lang=de]').focus()")
        p.key(" ", 32, " ")
        de_again = p.wait_for("document.documentElement.lang==='de' && document.querySelectorAll('[data-lang-bar] button').length===2", 30)
        ok.append(de_again)
        p.check("the keyboard switches the language (Enter, Space)", sum(ok), len(ok))
        p.cdp.wait(1.0)
        # 6. no violation, no error anywhere in this run; the control: the recorder does count one
        c = p.counts()
        before = c["csp"]
        p.ev("document.dispatchEvent(new Event('securitypolicyviolation'))")
        after = p.counts()["csp"]
        p.check("0 CSP violations and 0 page errors in the whole run", int(c["csp"] == 0) + int(c["err"] == 0), 2, "csp=%s err=%s" % (c["csp"], c["err"]))
        p.check("control: the recorder counts a violation", int(after == before + 1), 1)
    finally:
        p.stop_chrome()
        proc.terminate()
    ok = p.verdict()
    print("RESULT %s (%d checks)" % ("all passed completely" if ok else "NOT ALL PASSED", len(p.results)))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--shots", default=str(Path(tempfile.gettempdir()) / "gehirn-lang-shots"))
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9371)
    ap.add_argument("--seed", type=int, default=7)
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core tests of the boards and the graph page, against a real loopback server with a fixed graph snapshot.

WHAT: reading only by point id (paths, unknown ids, sorts without a file give 404); every board says how old it is and says "unknown" when its
  source is missing; only GET; foreign text never becomes markup; the page's content security policy and script tags (one nonce per answer, a
  pinned hash for the library); the start view; the controls; the colours of every line type; the countdown board.
WHY SO: the graph page is the one page with JavaScript, so its server half must be checked on the wire.
USAGE: python3 -m unittest tests.test_boards_core
PITFALLS: the tests start a real loopback server (tests/support_server.py) with a fixed graph snapshot and a fake wall collector.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gehirn import boards, graph
from tests.test_graph_core import Fixtur, STATIC


class ServerBasis(Fixtur):
    def setUp(self):
        from tests.support_server import Environment  # the loopback harness of the server tests
        self.env = Environment(graph=self.snap)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def get(self, pfad, **kw):
        return self.env.req("GET", pfad, cookie=self.cookie, **kw)

    def pid(self, sorte, name):
        return self.punkt(sorte, name)["id"]

    def alles_unter_tmp(self):
        out = {}
        for folder, dirs, files in os.walk(self.env.tmp):
            for f in files + dirs:
                p = os.path.join(folder, f)
                out[p] = os.lstat(p).st_mtime_ns
        return out


class TestA4Lesen(ServerBasis):
    def test_a4_lesen_nur_per_id(self):
        st, text, _h = self.get("/gehirn/file/" + self.pid("p", "PLAN-beta"))
        self.assertEqual(st, 200)  # the case in which something MUST come
        self.assertIn("Repo alder is being built", text)
        st, text, _h = self.get("/gehirn/file/" + self.pid("a", "build-one"))
        self.assertEqual(st, 200)
        self.assertIn("TASK.md", text)
        self.assertIn("STATUS.md (end)", text)
        self.assertIn("Plan: plans/al.md read", text)
        boese = ["/gehirn/file/../../.keys/key_file", "/gehirn/file/%2e%2e%2f%2e%2e%2f.keys%2fkey_file", "/gehirn/file//etc/hostname",
                 "/gehirn/file/" + str(self.root / ".keys/key_file"), "/gehirn/file/p000000000000", "/gehirn/file/" + self.pid("g", "alder"),
                 "/gehirn/file/" + self.pid("t", "Site"), "/gehirn/file/" + self.pid("p", "PLAN-beta").upper(), "/gehirn/../b/J1"]
        ergebnis = [(p, self.get(p)[0]) for p in boese]
        self.assertEqual([p for p, st in ergebnis if st != 404], [], ergebnis)  # paths, absolute paths, unknown id, repo, topic: all 404
        for p in boese:
            self.assertNotIn("SECRET-KEY", self.get(p)[1])


class TestA5Alter(ServerBasis):
    def test_a5_alter_je_tafel_und_graph(self):
        st, text, _h = self.get("/gehirn")
        self.assertEqual(st, 200)
        tafeln = [(h2, re.findall(r'<p class="leise">(.*?)</p>', rest, re.S)[-1])  # the LAST quiet line of a board is its footer
                  for h2, rest in re.findall(r'<section class="gh-board"><h2>(.*?)</h2>(.*?)</section>', text, re.S)]
        self.assertEqual([t[0].split(" (")[0] for t in tafeln], ["Today", "Next 14 days", "Needs you"])
        for titel, fuss in tafeln:
            self.assertTrue(re.search(r"\d+ (min|h|d) ago|unknown", fuss), (titel, fuss))  # every board says how old it is
        self.assertIn("collected", text)  # the graph too
        d = json.loads(self.get("/gehirn/data.json")[1])
        self.assertIn("stand", d)
        self.assertIn("alter_min", d)
        self.assertNotIn("stale: card", text)  # the card of today is not stale ...

    def test_a5_fehlende_quellen_heissen_unbekannt_und_alte_karte_veraltet(self):
        snap = self.env.app.graph.get()
        snap["tafeln"] = {"karte": dict(snap["tafeln"]["karte"], datum="2020-01-01"), "countdown": None, "braucht": None, "log": None}
        _st, text, _h = self.get("/gehirn")
        self.assertIn("stale: card from 2020-01-01", text)  # ... the card of another day is
        for wort in ("countdown.md: unknown", "needs-you.md: unknown", "log.md: unknown"):
            self.assertIn(wort, text)


class TestA6NurLesen(ServerBasis):
    def test_a6_nur_get(self):
        vorher = self.alles_unter_tmp()
        for methode in ("POST", "PUT", "DELETE", "PATCH"):
            for pfad in ("/gehirn", "/gehirn/data.json", "/gehirn/file/" + self.pid("p", "PLAN-beta"), "/gehirn/gehirn.js"):
                st, _t, h = self.env.req(methode, pfad, "a=b", cookie=self.cookie)
                self.assertEqual((st, h.get("allow")), (405, "GET"), (methode, pfad))
        self.assertEqual(self.alles_unter_tmp(), vorher)
        self.assertEqual(self.get("/gehirn")[0], 200)  # twin: GET works


class TestA7Markup(ServerBasis):
    def test_a7_fremdtext_wird_nie_markup(self):
        _st, text, _h = self.get("/gehirn")
        for roh in ("<script>alert('needs')", "<img src=x onerror=alert(2)>", "<img src=x onerror=alert(3)>", "<b>bold</b>"):
            self.assertNotIn(roh, text)
        self.assertIn("&lt;script&gt;alert(&#x27;needs&#x27;)&lt;/script&gt; first point", text)  # twin: the text is there, as text
        self.assertIn("&lt;img src=x onerror=alert(2)&gt;", text)
        self.assertNotIn("quote by the owner", text)  # somebody's quoted words are cut out of the stand line (wall_row)
        self.assertEqual(len(re.findall(r"<script\b", text)), 6)  # exactly i18n.js first, the plan card script, the two graph scripts and the two module tags of the 3D view (renderer, then its glue), nothing else
        self.assertEqual(len(re.findall(r'<script type="module" src="gehirn/brain3d.js"', text)), 1)
        self.assertEqual(len(re.findall(r'<script type="module" src="gehirn/live3d.js"', text)), 1)
        self.assertLess(text.index('src="gehirn/brain3d.js"'), text.index('src="gehirn/live3d.js"'))  # the glue needs window.gehirn3d of the renderer
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)", text), [])  # and none inline

    def test_a7_daten_json_ohne_spitze_klammern(self):
        snap = self.env.app.graph.get()
        pid = self.pid("p", "PLAN-gamma")
        snap["punkte"][pid]["name"] = "<img src=x onerror=alert(1)>"
        roh = self.get("/gehirn/data.json")[1]
        self.assertNotIn("<img", roh)
        self.assertIn("\\u003cimg src=x onerror=alert(1)\\u003e", roh)
        self.assertIn("<img src=x onerror=alert(1)>", [p["n"] for p in json.loads(roh)["punkte"]])  # twin: the browser gets the same text back


class TestA8Csp(ServerBasis):
    SCRIPT_TAG = r'<script src="gehirn/([^"]+)" integrity="(sha384-[A-Za-z0-9+/=]+)" nonce="([A-Za-z0-9_-]+)"></script>'

    def test_b1_script_src_ohne_self_nur_die_nonce_dieser_antwort(self):
        """'self' in script-src lets ANY script of a sibling service on the shared origin run once a tag for it is injected.
        script-src is exactly one nonce, and that nonce is the one on both script tags of this very answer."""
        _st, text, h = self.get("/gehirn")
        csp = h["content-security-policy"]
        teile = {t.split()[0]: t.split()[1:] for t in csp.split("; ")}
        self.assertEqual(len(teile["script-src"]), 2, teile["script-src"])  # the nonce and the one source 'wasm-unsafe-eval' (the Rust core); no 'self', no https:, no host
        self.assertEqual(teile["script-src"][1], "'wasm-unsafe-eval'")
        m = re.fullmatch(r"'nonce-([A-Za-z0-9_-]{16,64})'", teile["script-src"][0])
        self.assertIsNotNone(m, teile["script-src"])
        self.assertNotIn("'self'", teile["script-src"])
        tags = re.findall(self.SCRIPT_TAG, text)
        self.assertEqual([t[0] for t in tags], ["i18n.js", "plan-panel.js", "force-graph.min.js", "gehirn.js"])  # twin: the page DOES carry its four classic tags ...
        self.assertEqual({t[2] for t in tags}, {m.group(1)})  # ... all with the nonce of the header, no other
        self.assertEqual(len(re.findall(r"<script\b", text)), 6)  # the four classic tags and the two module tags of the 3D view; no further tag that would need a nonce (or run without)
        self.assertEqual(len(re.findall(r"\bnonce=", text)), 6)
        self.assertEqual(re.findall(r'<script type="module"[^>]* nonce="([^"]+)"', text), [m.group(1)] * 2)  # the module tags carry the nonce of the header too

    def test_b1_nonce_je_antwort_neu(self):
        nonces = []
        for _ in range(6):
            _st, text, h = self.get("/gehirn")
            kopf = re.search(r"script-src 'nonce-([A-Za-z0-9_-]+)'", h["content-security-policy"]).group(1)
            self.assertEqual({t[2] for t in re.findall(self.SCRIPT_TAG, text)}, {kopf})  # each answer matches itself
            nonces.append(kopf)
        self.assertEqual(len(set(nonces)), 6, nonces)  # never twice (22 characters of 16 random bytes)
        self.assertTrue(all(len(n) >= 22 for n in nonces), nonces)

    def test_a8_skripte_mit_sri_und_gepinnter_bibliothek(self):
        text = self.get("/gehirn")[1]
        tags = re.findall(self.SCRIPT_TAG, text)
        self.assertEqual([t[0] for t in tags], ["i18n.js", "plan-panel.js", "force-graph.min.js", "gehirn.js"])
        for name, sri, _nonce in tags:
            st, _t, h = self.get("/gehirn/" + name)
            self.assertEqual(st, 200)
            roh = (STATIC / name).read_bytes()
            self.assertEqual(sri, "sha384-" + base64.b64encode(hashlib.sha384(roh).digest()).decode())
            self.assertEqual(h["content-type"], "text/javascript; charset=utf-8")
        self.assertEqual(hashlib.sha256((STATIC / "force-graph.min.js").read_bytes()).hexdigest(), boards.FORCE_GRAPH_SHA256)
        summen = dict(reversed(z.split()) for z in (STATIC / "SHA256SUMS").read_text().splitlines() if z.strip())
        self.assertEqual(summen["force-graph.min.js"], boards.FORCE_GRAPH_SHA256)

    def test_a8_veraenderte_bibliothek_wird_nicht_ausgeliefert(self):
        kopie = Path(tempfile.mkdtemp(prefix="gehirn-static-"))
        self.addCleanup(shutil.rmtree, kopie, True)
        for f in STATIC.iterdir():
            shutil.copy(f, kopie / f.name)
        with open(kopie / "force-graph.min.js", "ab") as f:
            f.write(b"\n;fetch('https://evil.example/')\n")
        with mock.patch.object(boards, "STATIC_DIR", kopie), mock.patch.dict(boards._static_cache, clear=True):
            self.assertEqual(self.get("/gehirn/force-graph.min.js")[0], 404)
            text = self.get("/gehirn")[1]
            self.assertEqual(re.findall(r"<script src=", text), [])  # no classic script tag at all (the 3D module tag does not need the flat graph library)
            self.assertIn("The graph library is not available", text)
            self.assertEqual(self.get("/gehirn/gehirn.js")[0], 200)  # twin: the unchanged own file still comes
        boards._static_cache.clear()


class TestEinheiten(unittest.TestCase):
    def test_tafeln_karte_und_braucht(self):
        k = boards.card_data({"ziel": "today.md", "datum": "2026-10-08", "mtime": "2026-10-08 12:26",
                              "text": "# CARD 08.10.\n\n| Task | What | When |\n|---|---|---|\n| a1 | does | x |\n| a2 | does2 | y |\n\n## 2\n| b | c |\n|---|---|\n| z | z |\n"},
                             datetime(2026, 10, 9, 12, 0))
        self.assertEqual((k["titel"], k["zeilen"], k["veraltet"]), ("CARD 08.10.", ["a1 · does", "a2 · does2"], True))
        self.assertFalse(boards.card_data(dict(k, text="# x\n", ziel="", mtime=""), datetime(2026, 10, 8, 23, 0))["veraltet"])
        b = boards.needs_data({"mtime": "x", "text": "1. one\n   more\n2. two\n10. ten\nno point\n"})
        self.assertEqual((b["punkte"], b["gesamt"]), (["one", "two", "ten"], 3))
        self.assertEqual(boards.card_data(None, None), {"da": False})

    def test_nav_und_ansicht_ohne_gehirn_modul(self):
        from tests.support_server import Environment  # the loopback harness of the server tests
        env = Environment()
        self.addCleanup(env.close)
        c = env.login()
        self.assertIn('<a href="gehirn">', env.req("GET", "/", cookie=c)[1])  # the navigation offers the graph
        env.app.graph.builder = mock.Mock(side_effect=RuntimeError("graph source broken"))
        st, text, _h = env.req("GET", "/gehirn", cookie=c)
        self.assertEqual(st, 503)  # without data for the graph: the view says so ...
        self.assertEqual(env.req("GET", "/", cookie=c)[0], 200)  # ... and the rest is unchanged


class TestStartansicht(ServerBasis):
    """The graph page opens in "links" (free forces, the points move), not in "rings". The server half (which button is pressed before the script
    runs) and the script half (the view it switches to at start) must agree; the browser half is checked separately."""

    def test_startansicht_links(self):
        text = self.get("/gehirn")[1]
        knoepfe = re.findall(r'<button type="button" data-view="(\w+)" aria-pressed="(true|false)">', text)
        self.assertEqual([k[0] for k in knoepfe], ["rings", "topics", "links"])  # twin: all three views are still offered ...
        self.assertEqual([k[0] for k in knoepfe if k[1] == "true"], ["links"])  # ... and exactly one is pressed: Links
        js = (STATIC / "gehirn.js").read_text(encoding="utf-8")
        code = "\n".join(z for z in js.split("\n") if not z.lstrip().startswith("//"))
        self.assertEqual(re.findall(r'\bSTART_VIEW = "(\w+)"', code), ["links"])
        self.assertIn("var view = START_VIEW,", code)  # the state before the first switch is the start view ...
        self.assertEqual(re.findall(r"setView\(([^)]*)\);\n  \}\n\}\)\(\);", code), ["START_VIEW"])  # ... and start() ends by switching to it
        self.assertEqual(re.findall(r'setView\("', code), [])  # no second start call with a literal view


class TestS1Seite(ServerBasis):
    """The server half of the legend: the colour variables and swatches exist, and the controls sit where the script expects them."""

    def test_dreh_steuerung_im_steuerbalken_nach_dem_namen_knopf(self):
        """360 degree turn: slider + auto button sit in .gh-controls right after "Names"; the auto turn never starts by itself."""
        text = self.get("/gehirn")[1]
        namen = text.index('id="gh-names"')
        regler = text.index('<input type="range" id="gh-turn" min="0" max="360" step="1" value="0" aria-label="Rotation in degrees"')
        auto = text.index('<button type="button" id="gh-turn-auto" aria-pressed="false"')
        self.assertLess(namen, regler)
        self.assertLess(regler, auto)
        self.assertLess(auto, text.index('id="gh-flow"'))
        self.assertEqual(text.count('id="gh-turn"'), 1)
        self.assertEqual(text.count('id="gh-turn-auto"'), 1)
        self.assertIn('>Rotate</button>', text[auto:auto + 200])
        self.assertNotIn('onclick=', text[regler:auto + 200])  # CSP: no inline handlers

    def test_s1_farben_und_striche_fuer_jeden_typ_in_jedem_modus(self):
        for k in graph.LINE_TYPES:
            self.assertEqual(boards.CSS.count("--g-k-%s:" % k), 3, k)  # dark (default), light (day/paper/retro), black-and-white
            self.assertEqual(len(re.findall(r"\.gk-%s\{background:" % re.escape(k), boards.CSS)), 1, k)
        self.assertEqual(len(re.findall(r"--g-k-[\w-]+:#[0-9a-f]{3,6}", boards.CSS)), 3 * len(graph.LINE_TYPES))  # all hex: the script turns them into rgba()
        text = self.get("/gehirn")[1]
        self.assertIn("--g-k-builds-on:#3987e5", text)  # twin: the CSS really is in the page


class TestVierzehnTage(ServerBasis):
    def test_14_tage_nutzt_die_countdown_regel(self):
        text = self.get("/gehirn")[1]
        tafel = text.split("<h2>Next 14 days</h2>")[1].split("</section>")[0]
        self.assertRegex(tafel, r'<li class="l-green"><i class="punkt"></i><b>One</b> · ALIVE \d+ min ago')  # build-one: ALIVE 5 min ago
        self.assertIn('<li class="l-gray"><i class="punkt"></i><b>Two</b>', tafel)  # site-two: ALIVE 3 h ago
        self.assertIn("target time 2031-01-01 12:00", tafel)
        self.assertIn("Outside the next 14 days", tafel)

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the graph script and the page around it: pinned hash, no HTML sinks, colour coding, filters, search, side panel.

WHAT: reads the served script and the style sheet as text and checks the rules the page lives by: the script is served with an SRI hash and writes
  foreign text only as text; nodes get a status colour and particles flow along lines of active nodes; the legend filters by sort and type; a
  search hit is focused at once; the side panel shows status, updated date, commit, linked documents and dependencies.
WHY SO: the canvas cannot be read by a test, so the script's own source is the thing to pin; the browser behaviour is checked separately.
USAGE: python3 -m unittest tests.test_boards_extras
PITFALLS: none known.
"""
import unittest

from gehirn import boards


def script_text():
    res = boards.static_asset("gehirn.js")
    assert res is not None
    return res[0].decode("utf-8")


class TestExtras(unittest.TestCase):
    def test_statisch_gehirn_js_sri(self):
        res = boards.static_asset("gehirn.js")
        self.assertIsNotNone(res)
        roh, sri = res
        self.assertIsInstance(roh, bytes)
        self.assertTrue(sri.startswith("sha384-"))
        # strict invariant: no code assignment to innerHTML or insertAdjacentHTML
        code = "\n".join(z for z in roh.decode("utf-8").splitlines() if not z.strip().startswith("//"))
        self.assertNotIn("innerHTML", code)
        self.assertNotIn("insertAdjacentHTML", code)
        self.assertIn("rotatePositions", code)  # twin: the file is the real script
        self.assertIn("flowAllowed", code)
        self.assertIn('l.k === "repo"', code)

    def test_gehirn_farbcodierung_status_und_partikelfluss(self):
        text = script_text()
        # status colours: one per state of a point
        for colour in ('"#2ecc71"', '"#f1c40f"', '"#3498db"', '"#e74c3c"'):  # green: active, yellow: quiet, blue: plan / idle, red: old
            self.assertIn(colour, text)
        self.assertIn("nodeStatus", text)
        self.assertIn("st.active", text)
        # particle flow along relevant dependencies and active nodes
        for hook in ("linkDirectionalParticles", "linkDirectionalParticleSpeed", "linkDirectionalParticleWidth", "linkDirectionalParticleColor"):
            self.assertIn(hook, text)
        self.assertIn("qs.active || zs.active", text)

    def test_gehirn_schnellfilter_und_suche_sofortiger_fokus(self):
        snap = {"stand": "2026-10-20 20:30:00", "punkte": {}, "linien": [], "bereiche": [], "zahlen": {"r": 0, "t": 0, "g": 0, "p": 0, "a": 0},
                "teilfehler": [], "tafeln": {}}
        html = boards.page_html(snap, lambda s, r=True: s, lambda m: "%d min" % m, lambda t, n=110: t, {}, 0, 1_790_000_000.0, True, lambda t: t)
        # filters in the HTML: one button per sort and per line type, and the topic select
        self.assertIn('data-sort="m"', html)
        self.assertIn('data-type="builds-on"', html)
        self.assertIn('id="gh-topic"', html)
        # filters and search in the script
        text = script_text()
        self.assertIn("data-sort", text)
        self.assertIn("data-f-sort", text)
        # instant highlight and camera focus on a search match
        self.assertIn("hoverPoint = top.id", text)
        self.assertIn("fly(top)", text)

    def test_gehirn_detail_sidebar_und_css(self):
        text = script_text()
        # detail side panel content
        for part in ("gh-sb-badges", "gh-sb-st-", "gh-sb-updated", "gh-sb-commit", "Linked documents", "gh-sb-doc-link", "Dependencies & connections"):
            self.assertIn(part, text)
        # style classes present
        for rule in (".gh-legend", ".gh-sb-badges", ".gh-sb-st-green", ".gh-sb-st-yellow", ".gh-sb-st-blue", ".gh-sb-st-red", ".gh-sb-updated",
                     ".gh-sb-commit", ".gh-sb-section", ".gh-sb-doc-link"):
            self.assertIn(rule, boards.CSS)

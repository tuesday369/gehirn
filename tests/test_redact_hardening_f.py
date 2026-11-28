# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round F of the redaction: free text hides a labelled table whole; linear markers and e-mail rule.

WHAT: (Rule 2) FREE text -- task files, plans, board texts, the file view of the graph -- hides a table that holds a label WHOLE; the wall keeps the
      cell-exact redaction. (B3) a second `|---|` inside a block does not lift the column protection. (A3) `Token:` followed by n colons is linear.
      (A5) the e-mail rule starts once per run and hides the same characters as the old, quadratic form.
WHY SO: six rounds of cell surgery each found new holes; in free text a table that carries a label is hidden whole instead. Doubling the input
        must not quadruple the time: the page stands still otherwise.
USAGE:  python3 -m unittest tests.test_redact_hardening_f -v
PITFALLS: timing bounds are absolute AND relative (about x2 per doubling when linear, x4 when not); the absolute bound is asked first so a
          slow pattern ends the test after one run.
"""
import json
import random
import re
import time
import unittest

from gehirn import redact, wall
from tests.support_server import Environment, graph_stand_ins, countdown_list

VALUE = "valueonlylowercase"


class TestRegel2Freitext(unittest.TestCase):
    HARMLESS = "| Name | State |\n|---|---|\n| alpha | free |"

    def test_regel2_nur_freitext_wand_bleibt_zellgenau(self):
        text = countdown_list(("alpha-item", "alpha-task"), ("beta-item", "beta-task")).replace("| beta-item | beta-task |", "| Token rotate | beta-task |")
        cd = wall.parse_countdown(text)
        self.assertEqual([p["label"] for p in cd["items"]], ["alpha-item", "Token rotate"])  # the wall: cell-exact, a label word hides no whole table
        self.assertIn(redact.TABLE_HIDDEN, redact.redact_free(text))  # the same table as free text: hidden whole
        self.assertNotIn(redact.TABLE_HIDDEN, redact.redact(text))

    def test_regel2_gehirn_ansichten(self):
        """The graph routes use the free-text redaction: the file view hides a labelled table, a harmless table stays."""
        plan = "# Plan\n\n| Field | Value |\n|---|---|\n| Password | %s |\n\n%s\n" % (VALUE, self.HARMLESS)
        self.assertNotIn(VALUE, redact.display_text_free(plan))
        self.assertIn(redact.TABLE_HIDDEN, redact.display_text_free(plan))
        self.assertIn("| alpha | free |", redact.display_text_free(plan))
        env = Environment(graph={"stand": "2026-10-03 15:00:00", "tafeln": {}, "countdown_auftraege": []})
        self.addCleanup(env.close)
        cookie = env.login()
        with graph_stand_ins(file_html=lambda snap, pid, display, lang="en": display(plan)):
            status, html_, _h = env.req("GET", "/gehirn/file/p000000000007", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertNotIn(VALUE, html_)
        self.assertIn(redact.TABLE_HIDDEN, html_)
        self.assertIn("| alpha | free |", html_)

    def test_regel2_linear(self):
        """Doubling the input must not quadruple the time."""
        def timed(n):
            text = "| Token: " * n + "\n" + "| a | b |\n" * n
            t = time.perf_counter()
            redact._hide_tables(text)
            return time.perf_counter() - t
        timed(2000)
        a, b = min(timed(20000) for _ in range(3)), min(timed(40000) for _ in range(3))
        self.assertLess(b, 3.0 * a + 0.01, (a, b))


class TestB3Wand(unittest.TestCase):
    def test_b3_zweite_trennzeile_hebt_spalte_nicht_auf(self):
        red = redact.redact("| Name | Token |\n|---|---|\n| a | %s |\n|---|---|" % VALUE)
        self.assertNotIn(VALUE, red)
        self.assertNotIn(VALUE, redact.redact("| Name | Token |\n|---|---|\n| a | x |\n|---|---|\n| b | %s |" % VALUE))  # after the 2nd header too
        cd = wall.parse_countdown("Target: 2026-10-25 12:00\n| Item | Token |\n|---|---|\n| a | %s |\n|---|---|\n" % VALUE)
        self.assertNotIn(VALUE, json.dumps(cd))  # what is SHOWN
        # twins: a harmless table with two separator rows keeps its cells, and the labelled one keeps its labels
        self.assertIn("| a | free |", redact.redact("| Name | Note |\n|---|---|\n| a | free |\n|---|---|"))
        self.assertEqual(cd["items"][0]["label"], "a")


class TestA3MarkerLinear(unittest.TestCase):
    """`Token:` followed by n colons took quadratic time once -- the separator gave back one character at a time and each step scanned the rest.
    The separator is possessive now."""

    @staticmethod
    def timed(f, text):
        t = time.perf_counter()
        f(text)
        return time.perf_counter() - t

    # Two input forms: a run of colons behind ONE marker only goes through the separator after the marker; a run behind a CHAIN of markers
    # goes through the separator inside the chain, a different part of the pattern.
    FORMS = {"one-marker": lambda k: "Token:" + ":" * k, "chain": lambda k: "Token: Token:" + ":" * k}

    def test_a3_verdoppelung_vervierfacht_nicht(self):
        n = 32 * 1024
        for name, text in self.FORMS.items():
            with self.subTest(form=name):
                redact.redact(text(2000))
                a = min(self.timed(redact.redact, text(n)) for _ in range(3))
                b = min(self.timed(redact.redact, text(2 * n)) for _ in range(3))
                self.assertLess(b, 3.0 * a + 0.05, (a, b))  # linear: about x2 (old pattern: x4)
                self.assertLess(b, 1.0, b)  # absolute guard for 64 Ki

    def test_a3_marker_wirkung_bleibt(self):
        """The possessive separator changes no real value: every form of a value behind a marker is still hidden."""
        for text in ("Token: %s" % VALUE, "Token:: %s" % VALUE, "Token:\n| %s |" % VALUE, "token = %s" % VALUE, "Password:\n\n%s" % VALUE,
                     "Token:\nToken:\n%s" % VALUE, "| Token: | %s |" % VALUE, "api_key:= %s" % VALUE, "Bearer: %s" % VALUE):
            self.assertNotIn(VALUE, redact.redact(text), text)
        self.assertEqual(redact.redact("Token: x"), "Token: [redacted]")
        self.assertEqual(redact.redact("Token-Budget: open"), "Token-Budget: open")  # twin: no marker, no change


class TestA5MailLinear(unittest.TestCase):
    """The e-mail rule once started at every character of a run of local-part characters: 64 Ki of `x` took 14 s. It starts at the beginning of a
    run now (lookbehind) and takes a chain `a@b.c+d@e.fg` in one match. Both halves are tested by behaviour: the time, and the same hidden characters
    as the old form."""

    OLD_FORM = re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")

    @staticmethod
    def best(text, repeat=3):
        """Fastest of up to `repeat` runs of `display_text_free`; a run over a second is not repeated (a slow pattern would take minutes)."""
        best = None
        for _ in range(repeat):
            t = time.perf_counter()
            redact.display_text_free(text)
            d = time.perf_counter() - t
            best = d if best is None else min(best, d)
            if d > 1.0:
                break
        return best

    def test_a5_anzeige_frei_64_ki_linear(self):
        redact.display_text_free("x" * 2000)
        b = self.best("x" * 65536)
        self.assertLess(b, 0.2, b)  # absolute: old pattern 14 s, new one a few ms. Asked FIRST so a slow pattern ends the test after one run
        a = self.best("x" * 32768)
        self.assertLess(b, 3.0 * a + 0.05, (a, b))  # doubling 32 -> 64 Ki: linear is about x2, the old pattern x3.2 to x4

    def test_a5_andere_laeufe_und_kette(self):
        """Other runs of local-part characters that the old pattern walked quadratically (dots, plus signs, a dash run, a chain)."""
        for name, block in (("dot-dash", ".-"), ("plus", "a+"), ("at", "a@"), ("chain", "a@b.c+"), ("chain-broken", "a@b.c+z")):
            with self.subTest(form=name):
                self.assertLess(self.best(block * (65536 // len(block))), 0.2, name)

    def test_a5_gleiche_treffer_wie_die_alte_form(self):
        """Same hidden characters as the old form on random text over the characters that matter (`@ . + - _`, letters, a non-ASCII letter). A chain is
        ONE placeholder here and one per address in the old form, so adjacent placeholders are counted as one on the old side. Twin: the fuzz has hits."""
        rnd = random.Random(4711)
        alphabet = ["a", "b", "Z", "1", "_", ".", "-", "+", "@", "@", ".", "+", "ü", " ", ":"]
        rules = [rx for rx, replacement in redact._DENY_RULES if replacement == "[email]"]
        self.assertEqual(len(rules), 1)
        hits = 0
        for _ in range(20000):
            text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 24)))
            old = re.sub(r"(?:\[email\])+", "[email]", self.OLD_FORM.sub("[email]", text))
            new = rules[0].sub("[email]", text)
            self.assertEqual(new, old, repr(text))
            hits += new != text
        self.assertGreater(hits, 1000, hits)
        for chain in ("a@b.c+d@e.fg", "a@b.c+d+e@f.gh", "a@b.c+d@e.fg+h@i.jk"):  # the chain: no second address stays readable
            self.assertEqual(rules[0].sub("[email]", chain), "[email]", chain)

    def test_a5_wirkung_bleibt(self):
        for text, address in (("Mail: max@example.test", "max@example.test"), ("max.muster+tag@sub.example.test!", "max.muster+tag@sub.example.test"),
                              ("<max@example.test>", "max@example.test"), ("(a_b-c@x.yz)", "a_b-c@x.yz")):
            out = redact.redact(text)
            self.assertIn("[email]", out, text)
            self.assertNotIn(address.split("@")[0], out, text)
        self.assertEqual(redact.redact("no at: max.example.test"), "no at: max.example.test")  # twin: no address, no change
        self.assertEqual(redact.redact("a@b"), "a@b")  # no dot in the domain: not an address


if __name__ == "__main__":
    unittest.main()

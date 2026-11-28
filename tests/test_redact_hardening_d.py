# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round D of the redaction: chains of markers, the whole-piece rule, and its memory.

WHAT: n marker lines in a row, then a value. (a) The marker rule eats a CHAIN of markers and redacts the value after the last one; (b) a shown
      line comes from the redaction of the WHOLE piece the collector read, never from a window cut before the redaction; (c) the whole-piece
      redaction is remembered by content, without ever serving a stale result.
WHY SO: with an odd number of markers the whole text hid the value while every window showed it; with an even number the marker rule itself left
        the value (a marker took the next marker as its value). Which marker starts a match must not depend on the text before it.
USAGE:  python3 -m unittest tests.test_redact_hardening_d -v
PITFALLS: the memory tests patch the module's own cache; they must restore it (patch + addCleanup).
"""
import time
import unittest
from collections import OrderedDict
from unittest import mock

from gehirn import redact
from tests.support_server import piece

VALUE = "valueonlylowercase"  # synthetic value, no real data
COUNTS = range(1, 9)
# marker chains: one marker per line, all on one line, mixed markers and separators, the separator on its own line
FORMS = {
    "lines": lambda n: "Token:\n" * n + VALUE,
    "one-line": lambda n: "Token: " * n + VALUE,
    "mixed": lambda n: "".join(("Password:\n", "token = ", "API key:\n", "Bearer=\n")[i % 4] for i in range(n)) + VALUE,
    "separator-line": lambda n: "Token\n:\n" * n + VALUE,
}


class TestR1Markerkette(unittest.TestCase):
    def test_r1_ganzer_text_dicht_fuer_jede_markerzahl(self):
        """The whole text hides the value after 1..8 markers in every form."""
        for form, f in FORMS.items():
            for n in COUNTS:
                self.assertNotIn(VALUE, redact.redact(f(n)), (form, n))

    def test_r1_zwilling_marker_bleiben_und_harmloses_kommt(self):
        """Twin: the markers themselves stay visible, a harmless line after a closed chain is shown, harmless words in a row are not eaten."""
        self.assertEqual(redact.redact("Token:\nToken:\n" + VALUE), "Token:\nToken:\n[redacted]")
        self.assertEqual(redact.redact("Token: a\nfree"), "Token: [redacted]\nfree")
        self.assertEqual(redact.redact("Note:\nNote:\nfree"), "Note:\nNote:\nfree")
        self.assertEqual(redact.redact("Token: Token:"), "Token: [redacted]")  # a chain without a value: the last marker is the value
        self.assertEqual(redact.redact("access_token=" + VALUE), "access_token=[redacted]")

    def test_r1_kette_linear(self):
        """A chain over the whole capped piece (64 KiB of markers) stays linear."""
        text = "Token:\n" * (64 * 1024 // 7)
        t = time.perf_counter()
        redact.redact(text + VALUE)
        redact.redact(text + "   ")  # no value at the end: the chain backtracks one link, not all of them
        self.assertLess(time.perf_counter() - t, 2.0)


class TestR1Deckel(unittest.TestCase):
    def test_r1_stueck_ueber_dem_deckel_wird_nicht_gezeigt(self):
        lines = ["- a" * 10] * (redact.PIECE_MAX // 30 + 10)
        self.assertGreater(len("\n".join(lines)), redact.PIECE_MAX)
        self.assertEqual(redact.context_lines(piece(lines), [0, len(lines) - 1]), [None, None])
        self.assertEqual(redact.context_line(piece(lines[:100]), 99), "- a" * 10)  # twin: under the cap it is shown

    def test_r1_ueberlange_zeile_sperrt_das_stueck(self):
        """A line over RAW_MAX (sent as None, or as text by an older sender) cannot be redacted whole: no line of that piece is shown."""
        for long_line in (None, "x" * (redact.RAW_MAX + 1)):
            self.assertEqual(redact.context_lines(piece(["Token:", long_line, "free", "a", "b"]), [2, 4]), [None, None], repr(long_line)[:10])
        self.assertEqual(redact.context_lines(piece(["Token:", "short", "free", "a", "b"]), [2, 4]), ["free", "b"])  # twin

    def test_r1_fehlender_anfang_bleibt_verborgen(self):
        self.assertEqual(redact.context_lines(piece([VALUE, "a", "b", "c"], start_missing=True), [0, 1, 2, 3]), [None, None, "b", "c"])
        self.assertEqual(redact.context_lines(piece(["a", "b", "c", VALUE], end_missing=True), [0, 1, 2, 3]), ["a", "b", None, None])


class TestR5Gedaechtnis(unittest.TestCase):
    """The whole-piece redaction is remembered by content: a second snapshot with the same piece does not redact again, a changed piece or
    another redaction function is never served a stale result, and the memory stays bounded."""

    def setUp(self):
        for name, value in (("_remembered", OrderedDict()), ("_remembered_chars", [0])):
            p = mock.patch.object(redact, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_r5_gleiches_stueck_einmal_geschwaerzt(self):
        calls = []
        real = redact.redact

        def count(t):
            calls.append(1)
            return real(t)
        with mock.patch.object(redact, "redact", count):
            k = piece(["Token:", "Token:", VALUE])
            self.assertEqual(redact.context_lines(k, [2]), ["[redacted]"])
            self.assertEqual(redact.context_lines(dict(k), [0, 2]), ["Token:", "[redacted]"])
            self.assertEqual(len(calls), 1)
            k2 = piece(["Note:", "Token:", VALUE])
            self.assertEqual(redact.context_lines(k2, [0, 2]), ["Note:", "[redacted]"])  # twin: another piece is redacted anew
            self.assertEqual(len(calls), 2)

    def test_r5_andere_funktion_nie_veraltet(self):
        k = piece(["free", VALUE])
        self.assertEqual(redact.context_line(k, 1), VALUE)
        with mock.patch.object(redact, "redact", lambda t: t.replace(VALUE, "[gone]")):
            self.assertEqual(redact.context_line(k, 1), "[gone]")

    def test_r5_gedaechtnis_begrenzt(self):
        with mock.patch.object(redact, "REMEMBERED_MAX", 5), mock.patch.object(redact, "REMEMBERED_CHARS", 40):
            for i in range(30):
                redact.context_line(piece(["line %d" % i]), 0)
                self.assertLessEqual(len(redact._remembered), 5)
                self.assertEqual(redact._remembered_chars[0], sum(e[2] for e in redact._remembered.values()))
                self.assertLessEqual(redact._remembered_chars[0], 40)


if __name__ == "__main__":
    unittest.main()

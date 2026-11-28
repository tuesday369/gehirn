# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round E of the redaction: table cells.

WHAT: a table cell is a value for the cell next to it, or for the column under its header. The marker rule used to take `|` as the value of
      `| Token: | <value> |`, a header `Token` with the value in a data row was never seen, and consumers split rows into cells BEFORE the redaction.
      Now `redact` reads table rows first: a label cell hides the rest of its own cell after `:`/`=` and the next non-empty cell (across empty
      cells and into the next row); a label in a header hides that column; two halves of a coordinate pair in neighbouring cells are hidden;
      a row with an escaped `\\|` next to a label is hidden whole.
WHY SO: the redaction of the whole text comes first and the split into cells second; otherwise each cell is redacted alone and sees no neighbour.
USAGE:  python3 -m unittest tests.test_redact_hardening_e -v
PITFALLS: harmless tables must stay unchanged (the twins in TestH1Zwillinge), or a filter that blanks everything would pass every test here.
"""
import time
import unittest

from gehirn import redact

VALUE = "valueonlylowercase"  # synthetic values, no real data
VALUE2 = "secondvaluesmall"

# a value next to a label cell, in every shape a table row can take
NEIGHBOUR = {
    "colon": "| Token: | %s |" % VALUE,
    "no-separator": "| Token | %s |" % VALUE,
    "api-key": "| API-Key | %s |" % VALUE,
    "password-empty-cell": "| Password: | | %s |" % VALUE,
    "no-edge-pipe": "Token: | %s" % VALUE,
    "tight": "|Token:|%s|" % VALUE,
    "next-row": "| Token: |\n| %s |" % VALUE,
    "prose-after": "| Token: |\n%s" % VALUE,
    "prose-after-no-separator": "| a | Token |\n\n%s" % VALUE,
    "prose-before": "Token:\n| %s |" % VALUE,
    "access-token-middle": "| a | access_token | %s | b |" % VALUE,
    "bearer-equals": "| Bearer= | %s |" % VALUE,
    "escaped": "| Token: \\| %s |" % VALUE,
}


class TestH1Zellen(unittest.TestCase):
    def test_h1_r5_beleg_wortgleich(self):
        """`| Token: | <value> |` used to become `| Token: [redacted] <value> |`: the `|` was taken as the value."""
        self.assertNotIn(VALUE, redact.redact("| Token: | %s |" % VALUE))

    def test_h1_wert_in_nachbarzelle(self):
        for form, text in NEIGHBOUR.items():
            self.assertNotIn(VALUE, redact.redact(text), form)

    def test_h1_mehrere_marker_in_zellen(self):
        """1..8 label cells in a row (and one per row), then the value: the chain of markers, now across cells."""
        for n in range(1, 9):
            self.assertNotIn(VALUE, redact.redact("| " + "Token: | " * n + VALUE + " |"), n)
            self.assertNotIn(VALUE, redact.redact("| Password | " + "API-Key | " * n + VALUE + " |"), n)
            self.assertNotIn(VALUE, redact.redact("| Token: |\n" * n + "| " + VALUE + " |"), n)
            self.assertNotIn(VALUE, redact.redact("| Token: | | |\n" * n + "|  | " + VALUE + " |"), n)
            self.assertNotIn(VALUE, redact.redact("| Token: |\n" + "| | |\n" * n + "| " + VALUE + " |"), n)  # rows of empty cells between

    def test_h1_ganze_zelle_nach_dem_marker(self):
        """A value in the label's own cell is the rest of the cell, not one word (`| Token: abc def |` left `def`)."""
        for text in ("| Token: %s %s |" % (VALUE, VALUE2), "| x | Password = %s, %s | y |" % (VALUE, VALUE2)):
            red = redact.redact(text)
            self.assertNotIn(VALUE, red, text)
            self.assertNotIn(VALUE2, red, text)

    def test_h1_marker_im_kopf_wert_in_der_datenzeile(self):
        for header in ("| Name | Token |", "| Name | Token: |", "| Name | API key |", "| Name | Password |", "Name | Secret", "| Name | Access-Token |"):
            for data in ("| a | %s |" % VALUE, "| b | %s |\n| c | %s |" % (VALUE2, VALUE), "a | " + VALUE):
                text = "%s\n|---|---|\n%s\n" % (header, data)
                self.assertNotIn(VALUE, redact.redact(text), (header, data))
        # three columns: only the labelled one is hidden (twin in TestH1Zwillinge)
        text = "| Name | Token | Note |\n|---|---|---|\n| a | %s | free |\n" % VALUE
        self.assertNotIn(VALUE, redact.redact(text))

    def test_h1_kopf_mit_maskiertem_strich(self):
        """`\\|` inside the header: the wall (escape-aware) and the collectors (plain split) number the columns differently -- the row is hidden whole."""
        text = "| a\\|b | Token |\n|---|---|\n| x | %s |\n" % VALUE
        self.assertNotIn(VALUE, redact.redact(text))
        text = "| Name | Token |\n|---|---|\n| a\\|b | %s |\n" % VALUE  # the escape in the DATA row: plain split puts the value in column 2
        self.assertNotIn(VALUE, redact.redact(text))

    def test_h1_linear(self):
        """64 KiB of label cells, of empty cells and of pipes stay linear."""
        for text in ("| Token: " * (64 * 1024 // 9), "|" * (64 * 1024), "| Token |\n|---|\n" + "| a |\n" * (64 * 1024 // 6),
                     "| Token: | | | | |" * (64 * 1024 // 18) + VALUE):
            t = time.perf_counter()
            redact.redact(text)
            self.assertLess(time.perf_counter() - t, 2.0, text[:30])


class TestH1Zwillinge(unittest.TestCase):
    def test_h1_harmlose_tabellen_unveraendert(self):
        for text in ("| Name | State |\n|---|---|\n| a | running |", "| doctor-token-encryption | running |", "| Token-Budget | 500 |",
                     "| Tokens | 5 |", "| a \\| b | c |", "| Note: | free |", "| x | 1.5 | 2.25 |", "| token_budget | 500 |"):
            self.assertEqual(redact.redact(text), text)

    def test_h1_nur_die_markierte_spalte(self):
        red = redact.redact("| Name | Token | Note |\n|---|---|---|\n| a | %s | free |\n\n| Name | Note |\n|---|---|\n| b | also free |\n" % VALUE)
        self.assertIn("| a |", red)
        self.assertIn("free", red)
        self.assertIn("also free", red)  # a new table (after a blank line) does not inherit the hidden column
        self.assertIn("| Name | Token | Note |", red)  # the header itself stays: a label without `:` names a column, it is no key/value pair

    def test_h1_text_mit_marker_kein_schluessel_fuer_die_naechste_zeile(self):
        """Only a row that ENDS with a label carries into the next row: a text cell that merely mentions a token left the next row without its
        title once; the twin of `| Token: |` / `| <value> |` in TestH1Zellen."""
        text = "| a | Token renewed, test green |\n| title-after | x |\n"
        self.assertEqual(redact.redact(text), text)
        self.assertEqual(redact.redact("| a | Token renewed |\nmore"), "| a | Token renewed |\nmore")

    def test_h1_trennzeile_bleibt(self):
        """A label at the end of a header must not take the `|---|` under it as its value: consumers find the table by that line."""
        for header in ("| What | Token |", "| What | Token: |", "| What | Password = |"):
            red = redact.redact("%s\n|---|---|\n| a | %s |\n| free | b |\n" % (header, VALUE))
            self.assertIn("\n|---|---|\n", red, header)
            self.assertIn("| free |", red, header)
            self.assertNotIn(VALUE, red, header)

    def test_h1_marker_bleibt_sichtbar(self):
        self.assertEqual(redact.redact("| Token: | %s |" % VALUE), "| Token: | [redacted] |")
        self.assertEqual(redact.redact("| Token: %s |" % VALUE), "| Token: [redacted] |")
        self.assertEqual(redact.redact("Token: %s" % VALUE), "Token: [redacted]")  # prose unchanged


if __name__ == "__main__":
    unittest.main()

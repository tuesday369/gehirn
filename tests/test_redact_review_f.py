# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings of the second review: a phone number under a table label, and `Token: =`.

WHAT: (A3) `| Token |` followed by `+13 579 2468013` on the next line hid only the first word; the rest of the number stayed because the number
      rule never saw the plus sign. (A7) `Token: =` and `Token: ==` carry no value, so nothing is hidden; `Token: = <value>` hides <value>.
WHY SO: a value behind a label in a table is not "one word" of the next prose line; and the separator rule is possessive on purpose -- the test
        says so, so that nobody makes the pattern backtracking by accident.
USAGE:  python3 -m unittest tests.test_redact_review_f -v
PITFALLS: numbers and names are invented.
"""
import unittest

from gehirn import redact

VALUE = "valueonlylowercase"


class TestA3TelefonHinterEtikett(unittest.TestCase):
    def test_a3_telefon_nach_tabellenetikett(self):
        for text in ("| Token |\n+13 579 2468013", "| Token |\n+49 171 3920001", "| Name | Phone |\n+49 171 3920001 and more"):
            red = redact.redact(text)
            for part in ("579", "2468013", "3920001", "171"):
                self.assertNotIn(part, red, red)

    def test_a3_zwilling_ohne_etikett_bleibt_text(self):
        self.assertEqual(redact.redact("| Name | City |\na sentence behind the table"), "| Name | City |\na sentence behind the table")
        self.assertIn("sentence", redact.redact("| Name | Note |\n|---|---|\n| a | b |\na sentence after"))


class TestA7TokenGleichheitszeichen(unittest.TestCase):
    def test_a7_nur_trennzeichen_ist_kein_wert(self):
        for text in ("Token: =", "Token: ==", "Token = :"):
            self.assertEqual(redact.redact(text), text)

    def test_a7_zwilling_echter_wert_dahinter_wird_verdeckt(self):
        for text in ("Token: = " + VALUE, "Token: == " + VALUE, "Token:\n= " + VALUE):
            red = redact.redact(text)
            self.assertNotIn(VALUE, red, red)
            self.assertIn("[redacted]", red)


if __name__ == "__main__":
    unittest.main()

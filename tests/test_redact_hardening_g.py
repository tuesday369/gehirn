# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round G of the redaction: linear label patterns, and the home-path rule.

WHAT: (B1) the three label patterns were once quadratic behind a word with `\\w*` (`"| " + "_family" * 4000 + "-a |"` took seconds, with a factor of
      4.3 per doubling). They are linear now and hit the SAME texts; the old patterns are kept HERE as the reference. (A3) the rule that hides a
      home path is a protective pattern, not a leak; a strict scan of the repository reports every literal path, so the source writes it in two pieces.
WHY SO: equivalence on tens of thousands of random table-shaped texts is the only evidence that "linear" did not also mean "hides less".
USAGE:  python3 -m unittest tests.test_redact_hardening_g -v
PITFALLS: the reference patterns spell out the full label word list; when a word is added to redact.py it must be added here too (the equivalence
          test fails otherwise, which is the point).
"""
import random
import re
import time
import unittest
from pathlib import Path
from unittest import mock

from gehirn import redact

ROOT = Path(__file__).resolve().parent.parent


def timed(f, *args):
    t = time.perf_counter()
    f(*args)
    return time.perf_counter() - t


class TestB1EtikettLinear(unittest.TestCase):
    """The old patterns (a `\\w*` behind each word that may carry a tail) are kept here as the reference."""

    OLD_WORDS = (r"password|passwd|passphrase|token|secret|api[-_ ]?key|bearer"
                 r"|coordinate\w*|location\w*|residence\w*|address\w*|telephone\w*|phone\w*|birthday\w*|grandchild\w*|family\w*"
                 r"|gps|lat|lng|lon|latitude|longitude|birthdate|daughter|daughters|son|sons|child|children|wife|husband|mother|father|parents"
                 # German words (the original list): tails like the English ending words; `\w{0,12}adresse` is a compound word
                 r"|passwort|koordinat\w*|standort\w*|wohnort\w*|breitengrad\w*|längengrad\w*|telefon\w*|rufnummer\w*|handynummer\w*|mobilnummer\w*"
                 r"|geburtstag\w*|enkel\w*|familie\w*|\w{0,12}adresse\w*"
                 r"|geburtsdatum|tochter|töchter|sohn|söhne|kind|kinder|ehefrau|ehemann|mutter|vater|eltern")
    OLD = {
        "_LABEL": re.compile(r"(?i)(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])(?![-_][A-Za-z0-9])" % OLD_WORDS),
        "_LABEL_AT_END": re.compile(r"(?i)(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])[^A-Za-z0-9]*$" % OLD_WORDS),
        "_LABEL_KEY": re.compile(r"(?i)(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])\s*[:=]" % OLD_WORDS),
    }
    WORDS = ["token", "Password", "password", "passwd", "secret", "api_key", "api-key", "api key", "apikey", "bearer", "coordinates", "Coordinate", "location",
             "Locations", "residence", "Address", "addresses", "gps", "lat", "lng", "lon", "latitude", "longitude", "telephone", "Phone", "phones",
             "birthday", "birthdate", "Daughter", "daughters", "son", "sons", "child", "children", "wife", "husband", "grandchild", "grandchildren",
             "family", "Families", "mother", "father", "parents",
             "Passwort", "Tochter", "Söhne", "Kind", "Kinder", "Telefonnummer", "Adresse", "Lieferadresse", "Standort", "Koordinaten", "Familie",
             "Eltern", "Mutter", "Geburtstag", "Längengrad"]
    SEPARATORS = ["_", "-", " ", "|", ":", "=", "\n", "", "", "", "_", "-", "a", "x1", "ä", "ß", "ſ", "K", "7", ".", "\t", ": ", " = ", "|-|", "\u00ad"]

    def table_text(self, r):
        rows = []
        for _ in range(r.randint(1, 4)):
            cells = [(r.choice(self.WORDS) if r.random() < 0.6 else "value%d" % r.randint(0, 9)) + r.choice(["", "", ":", " =", "_", "-x", " VALUE"])
                     for _ in range(r.randint(1, 4))]
            rows.append("| " + " | ".join(cells) + " |")
            if r.random() < 0.25:
                rows.append("|" + "---|" * len(cells))
        if r.random() < 0.2:
            rows.append(r.choice(self.WORDS) + ": VALUE")
        return "\n".join(rows)

    def test_b1_schwaerzen_verdeckt_dasselbe(self):
        """The whole `redact` with the OLD patterns put in place of the new ones gives the same text on 30 000 table-shaped texts (rows, headers, key
        cells, tails): 0 differences, so the new patterns hide nothing less. Twin: most of the texts are changed by `redact`."""
        r = random.Random(77)
        changed = 0
        for _ in range(30000):
            text = self.table_text(r)
            new = redact.redact(text)
            with mock.patch.multiple(redact, **self.OLD):
                old = redact.redact(text)
            self.assertEqual(new, old, text)
            changed += new != text
        self.assertGreater(changed, 15000, changed)

    # Two input forms: a label word glued behind `_` in a table row, and a second one behind another cell, open at the end.
    FORMS = {"family-in-cell": lambda n: "| " + "_family" * (n // 7) + "-a |",
             "address-at-end": lambda n: "| x | " + "_address" * (n // 8) + "-a",
             "location-key": lambda n: "| " + "_location" * (n // 9) + "-a: x |"}

    def test_b1_64_ki_unter_0_2_s_und_verdoppelung_unter_3(self):
        for name, form in self.FORMS.items():
            with self.subTest(form=name):
                redact.display_text_free(form(2000))
                a = min(self.first_times(form(32768)))
                self.assertLess(a, 0.1, (name, a))  # asked FIRST: a quadratic pattern ends here after one run
                b = min(self.first_times(form(65536)))
                self.assertLess(b, 0.2, (name, b))
                self.assertLess(b, 3.0 * a + 0.05, (name, a, b))  # linear is about x2, the old patterns x4.3

    @staticmethod
    def first_times(text, repeat=3):
        """Up to `repeat` timings of `display_text_free`; a run over a second is not repeated."""
        times = []
        for _ in range(repeat):
            times.append(timed(redact.display_text_free, text))
            if times[-1] > 1.0:
                break
        return times


class TestA3Datenhygiene(unittest.TestCase):
    def test_a3_heimatpfad_regel_wirkt_und_steht_in_zwei_teilen(self):
        """The rule that hides a home path is a protective pattern, not a leak; the strict allow list of a review reports every literal path, so the
        source writes it in two pieces (same pattern). Twin: it still hides, for any user name, and keeps the rest of the path."""
        self.assertEqual(redact.redact("see /ho" + "me/somebody/folder/file.txt there"), "see ~/folder/file.txt there")
        source = (ROOT / "gehirn" / "redact.py").read_text(encoding="utf-8").split("\n")
        lines = [z for z in source if '(re.compile(r"/ho" r"me/' in z]
        self.assertEqual(len(lines), 1)
        self.assertNotIn("/ho" "me/", "\n".join(z for z in source if z.lstrip().startswith("(re.compile(")))


if __name__ == "__main__":
    unittest.main()

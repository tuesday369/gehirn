# SPDX-License-Identifier: AGPL-3.0-or-later
"""German category words in the redaction: the deny list is not weaker than the original it was cut from.

WHAT: the redaction knows English AND German category words (password, daughter, son, address, phone, ...). One German example per
      category must be hidden, harmless German sentences must stay untouched (twin), and no single rule may be slow on 64 KiB.
WHY SO: "English only for code" is about identifiers, not about data. The documents the tool reads are written in German; a deny
        list that only knows English hides less than the original did. Only general category words are listed, no names.
USAGE:  python3 -m unittest tests.test_redact_german -v
PITFALLS: the synthetic values (ZETA777 ...) must not look like words of a list. The timing test measures each compiled rule alone
          (a slow rule is hidden in the sum of the others); the limit is the same on every machine only while it is idle.
"""
import time
import unittest

from gehirn import redact

VALUE = "ZETA777"

# category -> words in a sentence (free text, the deny rules)
FREE_TEXT_WORDS = {
    "family": ["Tochter", "Töchter", "Ehefrau", "Ehemann", "Kinder", "Kind", "Sohn", "Söhne", "Enkel", "Enkelin", "Familie", "Familienfoto", "Geburtstag"],
    "place": ["Standort", "Wohnort", "Wohnadresse", "Koordinaten", "GPS"],
}
# words that label the neighbouring table cell
LABEL_WORDS = ["Passwort", "Tochter", "Töchter", "Sohn", "Söhne", "Kind", "Kinder", "Ehefrau", "Ehemann", "Mutter", "Vater", "Eltern",
               "Geburtsdatum", "Geburtstag", "Enkel", "Enkelin", "Familie", "Familienname", "Standort", "Wohnort", "Koordinaten",
               "Breitengrad", "Längengrad", "Telefon", "Telefonnummer", "Rufnummer", "Handynummer", "Mobilnummer",
               "Adresse", "Wohnadresse", "Lieferadresse", "Hausadresse"]
HARMLESS = [
    "Der Server startet um zwölf Uhr und schreibt ein Protokoll.",
    "Die Messung dauert zwei Sekunden; danach folgt der nächste Lauf.",
    "Kindle ist ein Lesegerät, kein Mitglied der Werkzeuge.",
    "Der Adressraum ist groß, der Passwortmanager bleibt zu.",
    "Mutterboden und Vaterland sind zusammengesetzte Wörter.",
    "Das Tokenbudget wird am Montag neu berechnet.",
    "Zeile 3: Ergebnis grün, Zeile 4: Ergebnis rot.",
]


class TestGermanWordsAreHidden(unittest.TestCase):
    def test_password_in_free_text(self):
        for text in ("Passwort: %s" % VALUE, "das passwort=%s steht hier" % VALUE, "PASSWORT :\n%s" % VALUE):
            with self.subTest(text=text):
                self.assertNotIn(VALUE, redact.redact(text))

    def test_password_in_table(self):
        self.assertNotIn(VALUE, redact.redact("| Passwort | %s |" % VALUE))
        self.assertNotIn(VALUE, redact.redact("| Name | Passwort |\n|---|---|\n| a | %s |" % VALUE))

    def test_one_example_per_free_text_word(self):
        for category, words in FREE_TEXT_WORDS.items():
            for word in words:
                with self.subTest(category=category, word=word):
                    out = redact.redact("Bitte %s nicht zeigen." % word)
                    self.assertNotIn(word, out)
                    self.assertIn("[private]", out)

    def test_label_hides_the_neighbour_cell(self):
        for word in LABEL_WORDS:
            with self.subTest(word=word):
                self.assertNotIn(VALUE, redact.redact("| %s | %s |" % (word, VALUE)))
                self.assertNotIn(VALUE, redact.redact("| Name | %s |\n|---|---|\n| a | %s |" % (word, VALUE)))
                self.assertNotIn(VALUE, redact.redact("| %s: %s |" % (word, VALUE)))

    def test_label_also_in_free_text_tables(self):
        for word in ("Telefon", "Adresse", "Tochter", "Passwort"):
            with self.subTest(word=word):
                self.assertNotIn(VALUE, redact.redact_free("| a | b |\n| %s | %s |" % (word, VALUE)))

    def test_compound_address_up_to_twelve_letters(self):
        self.assertNotIn(VALUE, redact.redact("| Meldeadresse | %s |" % VALUE))
        self.assertNotIn(VALUE, redact.redact("| %sadresse | %s |" % ("x" * 12, VALUE)))
        self.assertIn(VALUE, redact.redact("| %sadresse | %s |" % ("x" * 13, VALUE)), "the original stopped at 12 letters before the word")

    def test_coordinates_behind_a_german_label(self):
        out = redact.redact("Koordinaten:\n52.520008, 13.404954")
        self.assertNotIn("13.404954", out)
        self.assertNotIn("52.520008", out)

    def test_upper_and_lower_case_and_umlauts(self):
        for text in ("TÖCHTER", "töchter", "SÖHNE", "LÄNGENGRAD"):
            with self.subTest(text=text):
                self.assertNotIn(VALUE, redact.redact("| %s | %s |" % (text, VALUE)))


class TestHarmlessGermanTwin(unittest.TestCase):
    """The twin of the tests above: the same machinery must leave ordinary sentences alone, and the table rule must leave a
    neighbour visible when the word is only part of a longer word."""

    def test_sentences_unchanged(self):
        for text in HARMLESS:
            with self.subTest(text=text):
                self.assertEqual(redact.redact(text), text)

    def test_longer_words_are_no_labels(self):
        for word in ("Passwortmanager", "Mutterboden", "Vaterland", "Adressraum", "Kindle", "Sohnemann", "Elternzeit"):
            with self.subTest(word=word):
                self.assertIn(VALUE, redact.redact("| %s | %s |" % (word, VALUE)))

    def test_the_twin_is_not_a_blind_pass(self):
        """In the same run a real label hides its neighbour: the twin cannot pass because the rule is off."""
        self.assertNotIn(VALUE, redact.redact("| Mutter | %s |" % VALUE))
        self.assertIn(VALUE, redact.redact("| Mutterboden | %s |" % VALUE))


class TestEachRuleIsFastOn64Ki(unittest.TestCase):
    SIZE = 64 * 1024
    LIMIT = 0.1
    WORDS = ("Passwort", "Tochter", "Familie", "Adresse", "Telefon", "Kind", "Sohn", "Standort", "Koordinaten")

    def shapes(self):
        n = self.SIZE
        out = {"a": "a" * n, "blank": " " * n, "umlaut": "ö" * n, "bars": "|" * n, "colons": ": " * (n // 2), "newlines": "\n" * n,
               "digits": "1" * n, "dots": "." * n}
        for w in self.WORDS:
            out["glued_" + w] = ("_" + w) * (n // (len(w) + 1))
            out["dashed_" + w] = ("-" + w) * (n // (len(w) + 1))
            out["spaced_" + w] = (w + " ") * (n // (len(w) + 1))
            out["blank_after_" + w] = w + " " * n + "x"
            out["blank_before_" + w] = " " * n + w
            out["key_" + w] = (w + ": ") * (n // (len(w) + 2))
            out["cell_" + w] = "| " + ("_" + w) * (n // (len(w) + 1)) + "-a |"
            out["row_" + w] = ("| " + w + " ") * (n // (len(w) + 3))
        return out

    def rules(self):
        deny = [("deny%d" % i, (lambda t, rx=rx, rep=rep: rx.sub(rep, t))) for i, (rx, rep) in enumerate(redact._DENY_RULES)]
        label = [(name, (lambda t, rx=getattr(redact, name): sum(1 for _ in rx.finditer(t)))) for name in ("_LABEL", "_LABEL_AT_END", "_LABEL_KEY")]
        return deny + label

    def test_every_rule_on_every_shape(self):
        shapes = self.shapes()
        slow = []
        for name, f in self.rules():
            for shape, text in shapes.items():
                t = time.perf_counter()
                f(text)
                took = time.perf_counter() - t
                if took >= self.LIMIT:
                    slow.append((name, shape, round(took, 3)))
        self.assertEqual(slow, [])

    def test_the_timer_sees_a_slow_rule(self):
        """Twin: a deliberately quadratic pattern on a smaller input is above the limit, so a quiet result above means something."""
        import re
        quadratic = re.compile(r"(?:a|a)*b")
        t = time.perf_counter()
        quadratic.search("a" * 22)
        self.assertGreater(time.perf_counter() - t, TestEachRuleIsFastOn64Ki.LIMIT)

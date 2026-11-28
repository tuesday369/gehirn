# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings A1 and A2 of the T5 security review: the redaction removes control, format and tag characters before its patterns run, and
hides phone numbers whose groups are separated by a non-breaking or narrow space.

WHAT: (A1) `Pass<U+0001>word: <value>` is the word "Password:" to a reader and must hide the value, like the zero-width case that was
  already covered. Every character of the Unicode categories Cc and Cf (except line break, carriage return and tab), the combining grapheme
  joiner, the variation selectors, the tag characters and the Hangul fillers is removed first, in all three copies of the class (redact,
  graph, collector). (A2) A phone number that starts with a plus or a full-width plus is one placeholder whatever space joins its groups.
WHY SO: SECURITY.md and the README promise "control characters ... are removed before the patterns run"; the code removed only the
  zero-width and bidirectional ones. The class is checked against the Unicode database of the running interpreter, so a newer Python that
  adds a format character turns this red instead of leaving a hole.
USAGE: python3 -m unittest tests.test_redact_t5
PITFALLS: values are invented. The speed test uses the same 64 KiB size and 0.1 s limit as TestEachRuleIsFastOn64Ki, with a looser limit for
  whole functions.
"""
import time
import unicodedata
import unittest

from gehirn import collect_wall, graph
from gehirn import redact as rd

VALUE = "hunter2secret"
KEPT = {"\n", "\r", "\t"}
CLASSES = ("Cc", "Cf")
ALL_COPIES = {"redact": rd._ZERO_WIDTH, "graph": graph._ZERO_WIDTH, "collector": collect_wall._ZERO_WIDTH}
EXTRA = [0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0] + list(range(0xFE00, 0xFE10)) + list(range(0xE0100, 0xE01F0)) + list(range(0x180B, 0x1810))


def stripped_code_points():
    return [c for c in range(0x110000) if unicodedata.category(chr(c)) in CLASSES and chr(c) not in KEPT] + EXTRA


class TestControlCharactersAreRemovedFirst(unittest.TestCase):
    def test_a_control_character_inside_the_secret_word_does_not_hide_the_value(self):
        for ch in ("\x01", "\x07", "\x08", "\x0b", "\x0c", "\x1b", "\x7f", "\x85", "\x9b", "\U000e0041", "\U000e007f", "\u034f", "\ufe0f",
                   "\U000e0100", "\u3164", "\u0600", "\ufff9"):
            with self.subTest(code=hex(ord(ch))):
                text = "Pass%sword: %s" % (ch, VALUE)
                for name, f in (("redact", rd.redact), ("redact_free", rd.redact_free), ("display_text", rd.display_text),
                                ("display_text_free", rd.display_text_free)):
                    self.assertNotIn(VALUE, f(text), name)

    def test_the_removed_characters_do_not_reach_the_page(self):
        for ch in ("\x01", "\x1b", "\x7f", "\x9b", "\U000e0041", "\u034f", "\ufe0f"):
            with self.subTest(code=hex(ord(ch))):
                self.assertEqual(rd.display_text("a%sb" % ch), "ab")

    def test_twin_line_break_carriage_return_and_tab_stay(self):
        text = "a\tb\nc\rd\r\ne"
        self.assertEqual(rd.redact(text), text)
        self.assertEqual(rd.display_text(text, False), text)

    def test_every_control_and_format_character_of_this_python_is_removed(self):
        missing = [hex(c) for c in stripped_code_points() if rd.redact("a%sb" % chr(c)) != "ab"]
        self.assertEqual(missing, [])

    def test_the_three_copies_remove_the_same_characters_and_all_of_them(self):
        points = stripped_code_points()
        for name, rx in ALL_COPIES.items():
            with self.subTest(copy=name):
                self.assertEqual([hex(c) for c in points if not rx.fullmatch(chr(c))], [])
                self.assertEqual([c for c in "a\tb\nc\rd 1-\u00e9" if rx.fullmatch(c)], [])  # twin: nothing a reader sees is removed

    def test_a_line_of_only_control_characters_is_empty_for_every_copy(self):
        line = "\x01\x7f\U000e0041\u034f"
        self.assertFalse(rd._is_visible(line))
        self.assertFalse(collect_wall.visible(line))
        self.assertFalse(graph._visible(line))
        self.assertTrue(rd._is_visible("a"))  # twin

    def test_the_rule_is_fast_on_64_ki(self):
        n = 64 * 1024
        shapes = {"controls": "\x01" * n, "tags": "\U000e0041" * n, "mixed": "a\x01" * (n // 2), "secret_spaced": "Pass\x01word: x " * (n // 15),
                  "variation": "a\ufe0f" * (n // 2), "controls_and_newlines": "\x01\n" * (n // 2)}
        slow = []
        for name, text in shapes.items():
            for fname, f in (("redact", rd.redact), ("redact_free", rd.redact_free), ("display_text", rd.display_text)):
                t = time.perf_counter()
                f(text)
                took = time.perf_counter() - t
                if took >= 0.5:
                    slow.append((name, fname, round(took, 3)))
        self.assertEqual(slow, [])

    def test_the_removal_is_linear(self):
        def took(size):
            text = "Pass\x01word: x\x02 " * size
            t = time.perf_counter()
            rd.redact(text)
            return time.perf_counter() - t
        small, big = min(took(2000) for _ in range(3)), min(took(8000) for _ in range(3))
        self.assertLess(big, 12 * max(small, 0.002))  # 4 times the text: a quadratic rule would take 16 times as long


class TestPhoneNumbersWithOddSpaces(unittest.TestCase):
    SPACES = {"no-break space": "\u00a0", "narrow no-break space": "\u202f", "thin space": "\u2009", "figure space": "\u2007",
              "en space": "\u2002", "ideographic space": "\u3000", "plain space": " "}
    PLUSES = {"plus": "+", "full-width plus": "\uff0b"}

    def test_groups_joined_by_any_space_are_one_placeholder(self):
        for pname, plus in self.PLUSES.items():
            for sname, sp in self.SPACES.items():
                with self.subTest(plus=pname, space=sname):
                    text = "call %s49%s151%s1234%s5678 now" % (plus, sp, sp, sp)
                    for f in (rd.redact, rd.redact_free, rd.display_text_free):
                        out = f(text)
                        self.assertNotIn("5678", out, f.__name__)
                        self.assertNotIn("1234", out, f.__name__)
                        self.assertIn("[phone]", out, f.__name__)

    def test_other_digit_forms_after_the_plus(self):
        for digits in ("\u0664\u0669 \u0661\u0665\u0661 \u0661\u0662\u0663\u0664 \u0665\u0666\u0667\u0668", "\uff14\uff19 \uff11\uff15\uff11 \uff11\uff12\uff13\uff14 \uff15\uff16\uff17\uff18"):
            with self.subTest(digits=digits):
                self.assertEqual(rd.redact("call +%s now" % digits), "call [phone] now")

    def test_twin_words_and_short_numbers_are_not_phone_numbers(self):
        for text in ("a +5 b", "2 +3 = 5", "version +1.2.3", "price +10 \u00a0 EUR", "call me\u00a0later"):
            with self.subTest(text=text):
                self.assertEqual(rd.redact(text), text)

    def test_the_old_form_still_works(self):
        self.assertEqual(rd.redact("call +49 176 0406 9000 now"), "call [phone] now")
        self.assertEqual(rd.redact("call +49 (0) 176/0406-9001 now"), "call [phone] now")

    def test_the_rule_is_fast_on_64_ki(self):
        n = 64 * 1024
        for sp in ("\u00a0", "\u202f", "\u2009"):
            for shape in ("+" + sp * n, "+1" + sp * n, ("+1" + sp) * (n // 3), "+" + ("1" + sp) * (n // 2) + "x", "+" + "1" * n):
                t = time.perf_counter()
                rd.redact(shape)
                self.assertLess(time.perf_counter() - t, 0.5, repr(shape[:6]))


if __name__ == "__main__":
    unittest.main()

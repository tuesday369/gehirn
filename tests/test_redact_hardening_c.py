# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening round C of the redaction: invisible-only lines are not context.

WHAT: a line made only of zero-width or bidi characters looks non-blank to str.strip(), but `redact` removes those characters first, so to the
      redaction it is EMPTY. The window around a shown line must not count such lines, or "52.520008," and its second half end up in different
      windows and the second half is shown alone.
WHY SO: every "is this line blank?" before the redaction must look at the line the way the redaction sees it.
USAGE:  python3 -m unittest tests.test_redact_hardening_c -v
PITFALLS: the characters are written as escapes; an editor that strips them would silently turn this test into a no-op.
"""
import unittest

from gehirn import redact
from tests.support_server import piece

VALUE = "valueonlylowercase"  # no rule recognises it by itself: only the marker line before it makes it secret
INVISIBLE = ("\u200b", "\ufeff", "\u200e", "\u00ad", "\u2060")  # zero-width space, BOM, left-to-right mark, soft hyphen, word joiner


class TestA1Nullbreit(unittest.TestCase):
    def test_a1_seite_fenster_zaehlt_unsichtbare_zeilen_nicht(self):
        """The window (`context_line`, `_is_visible`) directly on a piece, one invisible character at a time."""
        for zw in INVISIBLE:
            self.assertNotIn(VALUE, str(redact.context_line(piece(["Token:", zw, zw, VALUE]), 3)), zw)
            self.assertEqual(redact.context_line(piece(["Note:", zw, zw, VALUE]), 3), VALUE, zw)  # twin: a harmless line is shown
            # the invisible lines are no context: text is missing before them
            self.assertIsNone(redact.context_line(piece([zw, zw, VALUE], start_missing=True), 2), zw)


if __name__ == "__main__":
    unittest.main()

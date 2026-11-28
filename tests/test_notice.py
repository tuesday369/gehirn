# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding A5 of the T5 security review: the licence notice names everything that is inside the vendored graph bundle.

WHAT: NOTICE lists force-graph and the 28 packages compiled into `force-graph.min.js` (with version, licence and copyright holder), carries the
  text of each licence kind it names (ISC, MIT, BSD-3-Clause), and names the sha256 that `boards.FORCE_GRAPH_SHA256` pins.
WHY SO: the minified bundle has no licence headers for lodash-es (MIT) or the d3 modules (ISC); the review found that NOTICE said "there are no
  other dependencies". The list was made from the source map of the same npm package (see NOTICE); this test keeps it from drifting away from the
  pin and from the README that quotes the number.
USAGE: python3 -m unittest tests.test_notice
PITFALLS: it cannot see inside the minified file; changing the bundle means redoing the comparison described in NOTICE and `static/README.md`.
"""
import re
import unittest
from pathlib import Path

from gehirn import boards

ROOT = Path(__file__).resolve().parent.parent
NOTICE = (ROOT / "NOTICE").read_text(encoding="utf-8")
ROW = re.compile(r"^    (\S+) (\d+\.\d+\.\d+) -- ", re.M)


class TestNotice(unittest.TestCase):
    def test_the_pin_in_the_notice_is_the_pin_in_the_code(self):
        self.assertIn(boards.FORCE_GRAPH_SHA256, NOTICE)

    def test_lodash_and_d3_are_named_with_their_licences(self):
        rows = dict(ROW.findall(NOTICE))
        self.assertIn("lodash-es", rows)
        self.assertIn("d3-selection", rows)
        sections = dict(re.findall(r"^  (ISC|MIT|BSD-3-Clause):\n((?:    .*\n)+)", NOTICE, re.M))
        self.assertIn("lodash-es", sections["MIT"])
        self.assertIn("d3-selection", sections["ISC"])
        self.assertIn("d3-ease", sections["BSD-3-Clause"])

    def test_every_licence_kind_named_has_its_text(self):
        for marker in ("Permission to use, copy, modify, and/or distribute", "Permission is hereby granted, free of charge",
                       "Redistribution and use in source and binary forms"):
            with self.subTest(marker=marker):
                self.assertIn(marker, NOTICE)

    def test_the_number_the_readmes_quote_is_the_number_of_rows(self):
        rows = ROW.findall(NOTICE)
        self.assertEqual(len(rows), len({name for name, _v in rows}))  # one row per package
        for readme, pattern in (("README.md", r"bundles (\d+) more packages"), ("README.de.md", r"b\u00fcndelt (\d+) weitere Pakete")):
            with self.subTest(readme=readme):
                quoted = re.search(pattern, (ROOT / readme).read_text(encoding="utf-8"))
                self.assertIsNotNone(quoted)
                self.assertEqual(int(quoted.group(1)), len(rows))


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Review tests, group F, of the graph: numbers that are not finite never reach the browser data.

WHAT: `1e309` is valid JSON input and reads as infinity; `json.dumps` would write it as a bare word that no browser parses. `redact_tree` turns
  every non-finite number into None, and keeps the finite ones.
WHY SO: one broken number of a file written elsewhere must never take the whole graph page down.
USAGE: python3 -m unittest tests.test_graph_review_f
PITFALLS: none known.
"""
import json
import unittest

from gehirn import graph
from gehirn import redact as rd


class TestN5NichtEndlicheZahl(unittest.TestCase):
    def test_n5_zwilling_endliche_zahlen_bleiben(self):
        tree = graph.redact_tree({"share": 0.5, "count": 3, "nested": [{"x": -2.25}]}, rd.redact)
        self.assertEqual(tree, {"share": 0.5, "count": 3, "nested": [{"x": -2.25}]})
        self.assertEqual(json.loads(json.dumps(tree, allow_nan=False)), tree)  # strict JSON accepts it

    def test_n5_baum_ersetzt_nicht_endliche_zahlen(self):
        self.assertEqual(graph.redact_tree({"a": [float("inf"), float("-inf"), float("nan"), 1.5, 2]}, rd.redact), {"a": [None, None, None, 1.5, 2]})

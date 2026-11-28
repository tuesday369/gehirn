# SPDX-License-Identifier: AGPL-3.0-or-later
"""Follow-up tests of the graph: the pure module reaches no collector of the repos.

WHAT: `graph.py` is pure (no clock, no files). It may use the heartbeat pattern of the wall collector, but it never imports the graph
  collector `collect`, which reads files.
WHY SO: a pure module that falls back to reading files would make the order "redact, then cut" depend on I/O.
USAGE: python3 -m unittest tests.test_graph_followup
PITFALLS: none known.
"""
import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestN4OhneRueckfall(unittest.TestCase):
    def imports(self, rel):
        out = set()
        for node in ast.walk(ast.parse((ROOT / rel).read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                out.add(("." * node.level) + (node.module or ""))
                out.update(("." * node.level) + (node.module or "") + "." + a.name for a in node.names)
            elif isinstance(node, ast.Import):
                out.update(a.name for a in node.names)
        return out

    def test_n4_kein_import_des_sammlers_in_der_api(self):
        imports = self.imports("gehirn/graph.py")
        self.assertIn(".collect_wall", imports)  # twin: the check sees imports (the heartbeat pattern comes from the wall collector)
        self.assertFalse({i for i in imports if i.split(".")[-1] == "collect" or i.endswith(".collect.read_raw")}, imports)
        self.assertNotIn("subprocess", imports)

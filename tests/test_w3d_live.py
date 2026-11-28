# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts the node tests of gehirn/static/live3d.js (the glue of the 3D view) and checks how the page loads it.

WHAT: runs `node --test tests/js/live3d.test.mjs` and pins the NUMBER of tests (13); checks that live3d.js is own code on the static list, that the
      page writes it as the second module tag (after brain3d.js, so window.gehirn3d exists) and only when firing.js and workwin.js are served, that it
      imports nothing but those two files, and that it builds no markup.
WHY SO: the glue moves data between three strands (renderer, firing logic, coding window); a broken glue looks like a quiet brain, so its pure part
      is tested in node and its loading rules here. The real clicks are checked by the browser probe of the integration.
USAGE:  python3 -m unittest tests.test_w3d_live -v
PITFALLS: node must be on PATH; without it the test FAILS (never skips).
"""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from gehirn import boards, server

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "gehirn" / "static" / "live3d.js"
NODE_TESTS = ROOT / "tests" / "js" / "live3d.test.mjs"
EXPECTED_NODE_TESTS = 13


class TestLiveNode(unittest.TestCase):
    def test_node_tests_all_pass_and_the_count_is_pinned(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the 3D checks")
        out = subprocess.run([node, "--test", "--test-reporter=tap", str(NODE_TESTS)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env={"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1"})
        counts = {k: int(v) for k, v in re.findall(r"^# (tests|pass|fail|skipped|todo) (\d+)$", out.stdout, re.M)}
        self.assertEqual(counts.get("tests"), EXPECTED_NODE_TESTS, out.stdout[-3000:] + out.stderr[-1000:])
        self.assertEqual((counts.get("pass"), counts.get("fail"), counts.get("skipped"), counts.get("todo")), (EXPECTED_NODE_TESTS, 0, 0, 0), out.stdout[-3000:])
        self.assertEqual(out.returncode, 0)


class TestLiveLoading(unittest.TestCase):
    def code(self):
        return re.sub(r"//[^\n]*", "", MODULE.read_text(encoding="utf-8"))  # words in comments do not count

    def test_no_markup_and_no_eval(self):
        found = [w for w in ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "eval(", "new Function", "createContextualFragment") if w in self.code()]
        self.assertEqual(found, [])

    def test_imports_only_the_two_strand_files_next_to_it(self):
        imports = re.findall(r"^import (?:.+? from )?\"([^\"]+)\";", self.code(), re.M)
        self.assertEqual(imports, ["./firing.js", "./workwin.js"])
        self.assertNotIn("import(", self.code())

    def test_own_code_on_the_static_list_and_served(self):
        self.assertIn("live3d.js", boards.STATIC)
        self.assertIsNone(boards.STATIC["live3d.js"])
        boards._static_cache.clear()
        self.assertIsNotNone(boards.static_asset("live3d.js"))

    def test_second_module_tag_after_the_renderer_and_only_with_its_imports(self):
        self.assertEqual(server.MODULE_SCRIPTS, ("brain3d.js", "live3d.js"))
        for name in ("firing.js", "workwin.js"):
            self.assertIn(name, server.MODULE_DEPS)

    def test_the_renderer_finds_the_page_controls_by_structure_not_by_a_translated_label(self):  # in German the 3D button was missing
        code = re.sub(r"//[^\n]*", "", (ROOT / "gehirn" / "static" / "brain3d.js").read_text(encoding="utf-8"))
        self.assertEqual(re.findall(r"querySelector(?:All)?\([^)]*aria-label=", code), [])

    def test_it_asks_only_the_two_routes_of_the_server(self):
        urls = set(re.findall(r"\"(gehirn/[^\"]*)\"", self.code()))
        self.assertEqual(urls, {"gehirn/pulse.json"})  # the work route comes from workwin.workUrl (a point id, never a path)


if __name__ == "__main__":
    unittest.main()

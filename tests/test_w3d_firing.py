# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts the node tests of gehirn/static/firing.js and guards the file against the things a pure module must never contain.

WHAT: runs `node --test tests/js/firing.test.mjs` (node 22) and pins the NUMBER of tests (19) and that all of them pass; greps the module
      for DOM access, clocks, randomness, network and string-built markup; checks that the file is served by the static list.
WHY SO: the logic of the 3D view is plain JavaScript that needs no browser; a Python test starts it so that the one command
      `python3 -m unittest discover -s tests -t .` covers it. A deleted node test turns this red because the count is pinned.
USAGE:  python3 -m unittest tests.test_w3d_firing -v
PITFALLS: node must be on PATH; without it the test FAILS (never skips): a green suite without the JavaScript checked would be a lie.
"""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from gehirn import boards

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "gehirn" / "static" / "firing.js"
NODE_TESTS = ROOT / "tests" / "js" / "firing.test.mjs"
EXPECTED_NODE_TESTS = 19


class TestFiringNode(unittest.TestCase):
    def test_node_tests_all_pass_and_the_count_is_pinned(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the 3D checks")
        out = subprocess.run([node, "--test", "--test-reporter=tap", str(NODE_TESTS)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env={"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1"})
        counts = {k: int(v) for k, v in re.findall(r"^# (tests|pass|fail|skipped|todo) (\d+)$", out.stdout, re.M)}
        self.assertEqual(counts.get("tests"), EXPECTED_NODE_TESTS, out.stdout[-3000:] + out.stderr[-1000:])
        self.assertEqual((counts.get("pass"), counts.get("fail"), counts.get("skipped"), counts.get("todo")), (EXPECTED_NODE_TESTS, 0, 0, 0), out.stdout[-3000:])
        self.assertEqual(out.returncode, 0)


class TestFiringModuleIsPure(unittest.TestCase):
    BANNED = ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.", "window.", "globalThis", "eval(", "new Function", "Math.random", "Date.now", "new Date",
              "performance.now", "setTimeout", "setInterval", "requestAnimationFrame", "fetch(", "XMLHttpRequest", "WebSocket", "localStorage", "import(", "require(")

    def test_no_dom_clock_random_network_or_markup(self):
        text = MODULE.read_text(encoding="utf-8")
        found = [w for w in self.BANNED if w in re.sub(r"//[^\n]*", "", text)]  # words in comments do not count
        self.assertEqual(found, [])

    def test_the_module_exports_the_api(self):
        text = MODULE.read_text(encoding="utf-8")
        for name in ("spikesFrom", "limit", "present", "decay", "halo", "activePulses", "needsFrame", "PULSE_MS", "MAX_PULSES"):
            self.assertRegex(text, r"export (function|const) %s\b" % name)

    def test_the_file_is_on_the_static_list_and_served(self):
        self.assertIn("firing.js", boards.STATIC)
        self.assertIsNone(boards.STATIC["firing.js"])  # own code: no pin, the SRI hash is computed at load
        boards._static_cache.clear()
        asset = boards.static_asset("firing.js")
        self.assertIsNotNone(asset)
        self.assertTrue(asset[1].startswith("sha384-"))


if __name__ == "__main__":
    unittest.main()

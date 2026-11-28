# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts the node tests of gehirn/static/i18n.js and guards the file against what a small language switch must never contain.

WHAT: runs `node --test tests/js/i18n.test.mjs` (node 22) and pins the NUMBER of tests (16) and that all of them pass; greps the script for string-built
      markup, code from text, network and clocks; checks that the script is served (own code, SRI computed at load) and that it keeps the names of the
      contract (`window.gehirnLang`, the event `gehirn:langchange`, the cookie `gehirn_lang`).
WHY SO: the language switch is plain JavaScript with its browser parts handed in, so node runs it without a browser; a Python test starts it so that the
        one command `python3 -m unittest discover -s tests -t .` covers it. A deleted node test turns this red because the count is pinned.
USAGE:  python3 -m unittest tests.test_i18n_js -v
PITFALLS: node must be on PATH; without it the test FAILS (never skips): a green suite without the JavaScript checked would be a lie.
"""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from gehirn import boards, i18n_catalog

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "gehirn" / "static" / "i18n.js"
NODE_TESTS = ROOT / "tests" / "js" / "i18n.test.mjs"
EXPECTED_NODE_TESTS = 16


class TestI18nNode(unittest.TestCase):
    def test_node_tests_all_pass_and_the_count_is_pinned(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the language switch checks")
        out = subprocess.run([node, "--test", "--test-reporter=tap", str(NODE_TESTS)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env={"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1"})
        counts = {k: int(v) for k, v in re.findall(r"^# (tests|pass|fail|skipped|todo) (\d+)$", out.stdout, re.M)}
        self.assertEqual(counts.get("tests"), EXPECTED_NODE_TESTS, out.stdout[-3000:] + out.stderr[-1000:])
        self.assertEqual((counts.get("pass"), counts.get("fail"), counts.get("skipped"), counts.get("todo")), (EXPECTED_NODE_TESTS, 0, 0, 0), out.stdout[-3000:])
        self.assertEqual(out.returncode, 0)


class TestI18nScript(unittest.TestCase):
    BANNED = ("innerHTML", "insertAdjacentHTML", "outerHTML", "document.write", "eval(", "new Function", "fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon",
              "import(", "require(", "Math.random", "Date.now", "new Date", "setTimeout", "setInterval", "location.href", "location.replace", "location.assign")

    def source(self):
        return re.sub(r"//[^\n]*", "", MODULE.read_text(encoding="utf-8"))  # words in comments do not count

    def test_no_markup_from_text_no_code_from_text_no_network(self):
        text = self.source()
        self.assertEqual([w for w in self.BANNED if w in text], [])
        self.assertIn("textContent", text)  # twin: the buttons are built from text

    def test_the_contract_names_are_there(self):
        text = MODULE.read_text(encoding="utf-8")
        for name in ("window.gehirnLang", "gehirn:langchange", "gehirn_lang", "gehirnI18n", "data-lang-bar"):
            self.assertIn(name, text, name)
        self.assertEqual(i18n_catalog.LANG_COOKIE, "gehirn_lang")  # the server and the script name the same cookie
        self.assertIn('var LANGS = ["en", "de"];', text)
        self.assertEqual(list(i18n_catalog.LANGS), ["en", "de"])

    def test_the_script_is_a_classic_script_and_served(self):
        text = MODULE.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"^\s*(import|export)\s", "a classic script has no module syntax")
        self.assertIn("i18n.js", boards.STATIC)
        self.assertIsNone(boards.STATIC["i18n.js"])  # own code: no pin, the SRI hash is computed at load
        boards._static_cache.clear()
        asset = boards.static_asset("i18n.js")
        self.assertIsNotNone(asset)
        self.assertTrue(asset[1].startswith("sha384-"))

    def test_the_cookie_is_not_http_only_and_holds_only_a_language(self):
        text = self.source()
        self.assertNotIn("HttpOnly", text)
        self.assertIn("SameSite=Strict", text)


if __name__ == "__main__":
    unittest.main()

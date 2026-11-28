# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starts the node tests of gehirn/static/plan-panel.js and keeps their card fixture in step with gehirn.card.

WHAT: runs `node --test tests/js/plan-panel.test.mjs` (node 22) and pins the NUMBER of tests (10) and that all pass; checks that the fixture
      tests/fixtures/object-cards.v1.json is exactly what gehirn.card makes of the demo (seed 7, REFERENCE_NOW); checks the script is served and classic.
WHY SO: the browser script is tested against REAL cards, not against hand-made ones; if the card changes, the fixture check goes red and says how to
        write the file again. A deleted node test turns the count red.
USAGE:  python3 -m unittest tests.test_plan_panel_js -v          (rewrite the fixture: python3 -m tests.test_plan_panel_js --write)
PITFALLS: node must be on PATH; without it the test FAILS (never skips).
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gehirn import boards, card, redact
from tests import test_card

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "gehirn" / "static" / "plan-panel.js"
NODE_TESTS = ROOT / "tests" / "js" / "plan-panel.test.mjs"
FIXTURE = ROOT / "tests" / "fixtures" / "object-cards.v1.json"
EXPECTED_NODE_TESTS = 10


def fixture_text():
    """The cards of the demo (seed 7), keyed by plan name, as the fixture file holds them."""
    with tempfile.TemporaryDirectory(prefix="gh-fixture-") as tmp:
        root, _info = test_card.build_demo(tmp)
        named = test_card.by_name(card.cards(test_card.snapshot_of(root), redact.redact_free))
    return json.dumps(named, indent=1, sort_keys=True, ensure_ascii=True) + "\n"


class TestPlanPanelNode(unittest.TestCase):
    def test_node_tests_all_pass_and_the_count_is_pinned(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the plan card checks")
        out = subprocess.run([node, "--test", "--test-reporter=tap", str(NODE_TESTS)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env={"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1"})
        counts = {k: int(v) for k, v in re.findall(r"^# (tests|pass|fail|skipped|todo) (\d+)$", out.stdout, re.M)}
        self.assertEqual(counts.get("tests"), EXPECTED_NODE_TESTS, out.stdout[-3000:] + out.stderr[-1000:])
        self.assertEqual((counts.get("pass"), counts.get("fail"), counts.get("skipped"), counts.get("todo")), (EXPECTED_NODE_TESTS, 0, 0, 0), out.stdout[-3000:])
        self.assertEqual(out.returncode, 0)

    def test_the_fixture_is_what_the_card_makes(self):
        self.assertEqual(FIXTURE.read_text(encoding="utf-8"), fixture_text(), "the card changed: python3 -m tests.test_plan_panel_js --write")


class TestPlanPanelScript(unittest.TestCase):
    def test_classic_script_served_and_pinned_by_hash_at_load(self):
        text = MODULE.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"^\s*(import|export)\s")
        self.assertIn("plan-panel.js", boards.STATIC)
        self.assertIsNone(boards.STATIC["plan-panel.js"])  # own code: the SRI hash is computed at load
        boards._static_cache.clear()
        asset = boards.static_asset("plan-panel.js")
        self.assertIsNotNone(asset)
        self.assertTrue(asset[1].startswith("sha384-"))
        self.assertIn("window.gehirnPlanPanel", text.replace("root.gehirnPlanPanel", "window.gehirnPlanPanel"))


if __name__ == "__main__":
    if "--write" in sys.argv:
        FIXTURE.write_text(fixture_text(), encoding="utf-8")
        print("written", FIXTURE)
    else:
        unittest.main()

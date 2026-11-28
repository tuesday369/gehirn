# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests of the boards, group G: no fixed home path in the collectors; the pure script functions.

WHAT: the collectors build every path from the `root` argument; a fixed home path would read the machine of the person who runs them. The pure
  functions of the script (rotation, repo state, flow switch) run under node when node is installed. The comparison of the collectors and the
  script with the private block list is the tool tools/blocklist_scan.py, not a test: a test would have to skip on a clone that has no list.
WHY SO: a reviewer's strict allow list reports every fixed path; these tests keep the files clean the same way.
USAGE: python3 -m unittest tests.test_boards_hardening_g
PITFALLS: the node test is skipped (loudly) when node is not installed.
"""
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NODE_CHECKS = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[process.argv.length - 1], "utf8");
function between(a, b) { const i = src.indexOf(a), j = src.indexOf(b); if (i < 0 || j < i) { throw new Error("markers missing: " + a); } return src.slice(i, j); }
const code = between("// ROTATION-BEGIN", "// ROTATION-END") + between("// DISPLAY-BEGIN", "// DISPLAY-END");
const f = new Function(code + "; return { rotatePositions, repoActive, flowAllowed };")();
const assert = require("assert");
// repo state: the NUMBER of worktrees decides; the text is read with a digit boundary
assert.strictEqual(f.repoActive(3, ""), true);
assert.strictEqual(f.repoActive(0, "10 worktrees"), false);
assert.strictEqual(f.repoActive(undefined, "10 worktrees"), true);
assert.strictEqual(f.repoActive(undefined, "0 worktrees"), false);
assert.strictEqual(f.repoActive(undefined, "nothing"), false);
// flow: only when switched on and motion is not reduced
assert.strictEqual(f.flowAllowed(true, false), true);
assert.strictEqual(f.flowAllowed(true, true), false);
assert.strictEqual(f.flowAllowed(false, false), false);
assert.strictEqual(f.flowAllowed("yes", false), false);
// rotation: a quarter turn moves (1,0) to (0,1); a null fixed position stays null; the origin stays
const p = { x: 1, y: 0, fx: null, fy: null, rx: 2, ry: 0 }, o = { x: 0, y: 0 }, a = { t: { x: 0, y: 3 } };
f.rotatePositions([p, o], a, Math.PI / 2);
assert.ok(Math.abs(p.x) < 1e-9 && Math.abs(p.y - 1) < 1e-9 && Math.abs(p.ry - 2) < 1e-9);
assert.strictEqual(p.fx, null);
assert.ok(Math.abs(a.t.x + 3) < 1e-9 && Math.abs(a.t.y) < 1e-9);
assert.ok(o.x === 0 && o.y === 0);
console.log("JS OK");
"""


class TestA3Datenhygiene(unittest.TestCase):
    HOME_PATH = re.compile("/ho" + "me/[^/\\s\"']+")

    @staticmethod
    def lies(rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_a3_kein_fester_heimatpfad_im_sammler(self):
        for rel in ("gehirn/collect.py", "gehirn/collect_wall.py", "gehirn/graph.py", "gehirn/boards.py"):
            text = self.lies(rel)
            self.assertEqual(self.HOME_PATH.findall(text), [], rel)
            self.assertNotIn("Path." + "home()", text, rel)
            self.assertNotIn("expanduser", text, rel)
        self.assertIn('os.path.join(root, ', self.lies("gehirn/collect.py"))  # twin: every path comes from the root argument

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a3_aufwand_feld_nach_praefix_node(self):
        r = subprocess.run(["node", "-e", NODE_CHECKS, "--", str(ROOT / "gehirn/static/gehirn.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("JS OK", r.stdout)

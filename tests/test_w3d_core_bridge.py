# SPDX-License-Identifier: AGPL-3.0-or-later
"""The connection of the Rust core to the 3D view: the pinned wasm file, how the server serves it, and the node tests of the bridge.

WHAT: (1) the sha256 of gehirn/static/gehirn-core.wasm is the same in four places (the file, boards.py, core-bridge.js, SHA256SUMS), the shell next to it equals
      core/gehirn-core.js, the module has no imports. (2) The server serves the file as application/wasm under its pin and refuses a changed copy (404), while the
      other static files still come. (3) The node tests of core-bridge.js (tests/core_bridge_node_test.mjs) run with the real wasm: every failure of the loader
      gives the JavaScript fallback with its own reason, a changed file is refused before it is compiled, and the engine with the core answers exactly like the
      engine without it. (4) brain3d.js reaches the core only through dynamic imports (its pure part stays importable on its own) and keeps the JavaScript layout.
WHY SO: the core is an optimisation, never a requirement; each way it can go wrong must end in the JavaScript version giving the same picture.
USAGE:  python3 -m unittest tests.test_w3d_core_bridge -v        (node 22 on PATH)
PITFALLS: node must be on PATH; without it the test FAILS (never skips). The count of node checks is pinned (NODE_CHECKS).
"""
import hashlib
import http.client
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gehirn import boards
from tests import test_boards_core as tb

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "gehirn" / "static"
WASM = STATIC / "gehirn-core.wasm"

NEEDS = "the Rust core module is not in this tree (the public snapshot ships core/ but not the binary); build it with core/vendor.sh"
NODE_SCRIPT = ROOT / "tests" / "core_bridge_node_test.mjs"
NODE_CHECKS = 13


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class TestPins(unittest.TestCase):
    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_the_hash_is_the_same_in_four_places(self):
        digest = sha(WASM)
        self.assertEqual(boards.CORE_WASM_SHA256, digest)
        self.assertEqual(boards.STATIC["gehirn-core.wasm"], digest)
        bridge = (STATIC / "core-bridge.js").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'export const CORE_WASM_SHA256 = "([0-9a-f]{64})"', bridge), [digest])
        sums = dict(reversed(line.split(None, 1)) for line in (STATIC / "SHA256SUMS").read_text().splitlines() if line.strip())
        self.assertEqual(sums["gehirn-core.wasm"], digest)
        self.assertNotEqual(digest, boards.PENDING_PIN)

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_the_file_is_a_small_wasm_module_and_the_shell_is_the_core_one(self):
        raw = WASM.read_bytes()
        self.assertEqual(raw[:4], b"\0asm")
        self.assertLess(len(raw), boards.STATIC_MAX)
        self.assertEqual((STATIC / "gehirn-core.js").read_bytes(), (ROOT / "core" / "gehirn-core.js").read_bytes())

    def test_the_bridge_is_pure_and_the_page_code_imports_it_dynamically_only(self):
        bridge = (STATIC / "core-bridge.js").read_text(encoding="utf-8")
        for banned in ("innerHTML", "insertAdjacentHTML", "document.", "window.", "eval(", "new Function", "Math.random", "Date.now", "localStorage", "XMLHttpRequest", "WebSocket"):
            self.assertNotIn(banned, bridge, banned)
        page = (STATIC / "brain3d.js").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r'^import .*core-bridge', page, re.M), [])  # the pure part of brain3d.js must stay importable on its own
        self.assertEqual(re.findall(r'import\("(\./[a-z0-9.-]+\.js)"\)', page).count("./core-bridge.js"), 1)
        self.assertIn("function getEngine()", page)
        self.assertIn("engine.layoutAll(points, areas)", page)  # the layout goes through the engine ...
        self.assertIn("export function layoutAll(points, areas)", page)  # ... and the JavaScript layout is still there as the fallback

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_the_notice_names_the_binary_and_what_is_inside_it(self):
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn(sha(WASM), notice)
        self.assertIn("Rust standard library", notice)
        self.assertIn("MIT OR Apache-2.0", notice)

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_the_wasm_module_has_no_imports(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the 3D checks")
        out = subprocess.run([node, "-e", 'const m = new WebAssembly.Module(require("fs").readFileSync(process.argv[1])); console.log(JSON.stringify([WebAssembly.Module.imports(m).length, WebAssembly.Module.exports(m).length]))',
                              str(WASM)], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(out.stdout), [0, 6], out.stderr)


class TestServing(tb.ServerBasis):
    def fetch(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.env.port, timeout=60)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.env.port, "Cookie": self.cookie})
        r = c.getresponse()
        body = r.read()
        out = (r.status, body, {k.lower(): v for k, v in r.getheaders()})
        c.close()
        return out

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_the_wasm_file_is_served_as_wasm_under_its_pin(self):
        boards._static_cache.clear()
        st, body, h = self.fetch("/gehirn/gehirn-core.wasm")
        self.assertEqual(st, 200)
        self.assertEqual(h["content-type"], "application/wasm")
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertEqual(body, WASM.read_bytes())
        for name in ("core-bridge.js", "gehirn-core.js"):  # the twin: the two scripts of the bridge come as JavaScript
            st, body, h = self.fetch("/gehirn/" + name)
            self.assertEqual((st, h["content-type"]), (200, "text/javascript; charset=utf-8"), name)

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_a_changed_wasm_file_is_not_served(self):
        folder = Path(tempfile.mkdtemp(prefix="gehirn-static-"))
        self.addCleanup(shutil.rmtree, folder, True)
        for f in STATIC.iterdir():
            shutil.copy(f, folder / f.name)
        raw = bytearray(WASM.read_bytes())
        raw[len(raw) // 2] ^= 1
        (folder / "gehirn-core.wasm").write_bytes(bytes(raw))
        with mock.patch.object(boards, "STATIC_DIR", folder), mock.patch.dict(boards._static_cache, clear=True):
            self.assertEqual(self.fetch("/gehirn/gehirn-core.wasm")[0], 404)
            self.assertEqual(self.fetch("/gehirn/core-bridge.js")[0], 200)  # the unchanged files still come
        boards._static_cache.clear()

    def test_a_tree_without_the_module_serves_the_page_and_answers_404_for_the_module(self):
        # the public snapshot ships core/ (the Rust source) but not the binary: the page must still come, and the fetch of the module must fail cleanly (reason fetch)
        folder = Path(tempfile.mkdtemp(prefix="gehirn-static-"))
        self.addCleanup(shutil.rmtree, folder, True)
        for f in STATIC.iterdir():
            if f.name != "gehirn-core.wasm":
                shutil.copy(f, folder / f.name)
        self.assertFalse((folder / "gehirn-core.wasm").exists())
        with mock.patch.object(boards, "STATIC_DIR", folder), mock.patch.dict(boards._static_cache, clear=True):
            self.assertEqual(self.fetch("/gehirn/gehirn-core.wasm")[0], 404)
            for name in ("core-bridge.js", "gehirn-core.js", "brain3d.js", "firing.js"):
                self.assertEqual(self.fetch("/gehirn/" + name)[0], 200, name)  # the JavaScript fallback and the bridge still come
            status, body, _h = self.fetch("/gehirn")
            self.assertEqual(status, 200)
            self.assertIn(b"gehirn/brain3d.js", body)  # the 3D module tag is written without the binary (it is loaded later, and optional)
        boards._static_cache.clear()

    def test_only_the_listed_wasm_name_is_served(self):
        for path in ("/gehirn/other.wasm", "/gehirn/../gehirn-core.wasm", "/gehirn/gehirn-core.wasm.map"):
            self.assertEqual(self.fetch(path)[0], 404, path)


class TestBridgeNode(unittest.TestCase):
    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_node_checks_all_pass_and_the_count_is_pinned(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the 3D checks")
        out = subprocess.run([node, str(NODE_SCRIPT)], cwd=ROOT, capture_output=True, text=True, timeout=300, env={"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1"})
        rows = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
        self.assertEqual(len(rows), NODE_CHECKS, out.stdout[-2000:] + out.stderr[-1000:])
        for row in rows:
            self.assertEqual(row["passed"], row["total"], row)
            self.assertNotIn("error", row)
        self.assertEqual(out.returncode, 0, out.stderr[-1000:])
        self.assertGreater(sum(r["total"] for r in rows), 200)


class TestBenchTool(unittest.TestCase):
    """The speed measurement is a hint, but its tool must measure what it says: same answers, a median between min and P90, the counts it was asked for."""

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_a_short_run_reports_the_asked_counts_and_the_same_answers(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "node is required for the 3D checks")
        out_dir = Path(tempfile.mkdtemp(prefix="gehirn-bench-test-"))
        self.addCleanup(shutil.rmtree, out_dir, True)
        report = out_dir / "r.json"
        done = subprocess.run([node, str(ROOT / "core" / "tools" / "layout_bench.mjs"), "--runs", "7", "--sizes", "50,120", "--out", str(report)], capture_output=True, text=True,
                              timeout=120, env={"PATH": "/usr/bin:/bin:/usr/local/bin", "NODE_NO_WARNINGS": "1"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        data = json.loads(report.read_text())
        self.assertEqual([r["points"] for r in data["layout"]], [50, 120])
        for row in data["layout"]:
            self.assertTrue(row["equal"])
            self.assertEqual((row["js"]["n"], row["core"]["n"], row["core_fallbacks"]), (7, 7, 0))
            for side in ("js", "core"):
                s = row[side]
                self.assertTrue(s["min"] <= s["median"] <= s["p90"] <= s["max"], s)
        self.assertEqual(data["wasm_bytes"], WASM.stat().st_size)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one addition to the page policy for the Rust core: 'wasm-unsafe-eval' in script-src, and nothing else.

WHAT: pins the exact policy of the graph page (the old policy plus that one source), shows that every other page keeps the strict policy, and (second class,
      headless Chrome) that with the real header the Rust core compiles and runs while eval() and new Function stay blocked, and that the SAME policy without the
      one source refuses the module (CompileError, which is what makes the page fall back to JavaScript). The probe is core/tools/csp_wasm_probe.py.
WHY SO: a CSP that "also allows the new thing" can quietly allow more; the structural test compares the whole string with the old policy so a second change
      would turn it red.
USAGE:  python3 -m unittest tests.test_w3d_csp_wasm -v
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gehirn import server

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "core" / "tools" / "csp_wasm_probe.py"
WASM = ROOT / "gehirn" / "static" / "gehirn-core.wasm"

NEEDS = "the Rust core module is not in this tree (the public snapshot ships core/ but not the binary); build it with core/vendor.sh"

OLD_POLICY = ("default-src 'none'; script-src 'nonce-%s'; connect-src 'self'; style-src 'unsafe-inline'; form-action 'self'; "
              "base-uri 'self'; frame-ancestors 'none'")


class TestPolicyString(unittest.TestCase):
    def test_the_policy_is_the_old_one_plus_exactly_the_one_source(self):
        nonce = server.new_nonce()
        policy = server.csp(nonce)
        self.assertEqual(policy.replace(" 'wasm-unsafe-eval'", "", 1), OLD_POLICY % nonce)
        self.assertEqual(policy.count("'wasm-unsafe-eval'"), 1)
        self.assertEqual(policy.count(";"), 6)  # seven directives, none added
        parts = {p.split()[0]: p.split()[1:] for p in policy.split("; ")}
        self.assertEqual(parts["script-src"], ["'nonce-%s'" % nonce, "'wasm-unsafe-eval'"])
        for forbidden in ("'unsafe-eval'", "'unsafe-inline'", "'strict-dynamic'", "'self'", "https:", "http:", "data:", "blob:", "*"):
            self.assertNotIn(forbidden, parts["script-src"], forbidden)
        self.assertEqual(parts["default-src"], ["'none'"])
        self.assertEqual(parts["connect-src"], ["'self'"])  # the wasm file is fetched from the same origin: no change needed

    def test_every_other_page_keeps_the_strict_policy(self):
        self.assertNotIn("script-src", server.CSP_STANDARD)
        self.assertNotIn("wasm", server.CSP_STANDARD)
        self.assertEqual(server.CSP_STANDARD, "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'")
        self.assertIsNone(re.search(r"wasm", server.CSP_REST))

    def test_the_twin_a_policy_without_the_source_is_what_the_test_would_catch(self):
        nonce = server.new_nonce()
        self.assertNotEqual(OLD_POLICY % nonce, server.csp(nonce))  # the old string is really different from the new one, so the first test can fail


class TestBrowserPolicy(unittest.TestCase):
    """Needs Chrome (the suite runs on the build machine): without it the test FAILS, a green suite without the browser fact would be a lie."""

    @classmethod
    def run_probe(cls, *extra, port):
        chrome = shutil.which("google-chrome") or shutil.which("chromium")
        if chrome is None:
            raise AssertionError("Chrome or Chromium is required for the policy test")
        out = Path(tempfile.mkdtemp(prefix="gehirn-csp-test-")) / "result.json"
        done = subprocess.run([sys.executable, "-I", str(PROBE), "--wasm", str(WASM), "--json", str(out), "--debug-port", str(port), *extra], capture_output=True, text=True, timeout=240)
        data = json.loads(out.read_text()) if out.exists() else {}
        shutil.rmtree(out.parent, ignore_errors=True)
        return done, data

    @unittest.skipUnless(WASM.is_file(), NEEDS)
    def test_the_real_policy_runs_the_core_and_keeps_eval_blocked_and_without_the_source_it_is_refused(self):
        done, data = self.run_probe(port=9373)
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-1000:])
        by_name = {r["name"]: r for r in data["results"]}
        self.assertEqual(len(by_name), 7)
        real = by_name["real-policy"]
        self.assertEqual(real["violations"], [])
        self.assertEqual(real["result"]["sha"], "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        self.assertEqual(by_name["real-policy-wrong-mime"]["violations"], [])
        eval_page = by_name["real-policy-keeps-eval-blocked"]
        self.assertEqual((eval_page["result"]["eval"], eval_page["result"]["fn"]), (False, False))
        self.assertTrue(eval_page["violations"])
        control = by_name["policy-without-token"]  # the "rot" case: without the added source the module is refused
        self.assertTrue(control["violations"] and control["violations"][0].startswith("script-src wasm-eval"), control["violations"])
        self.assertIsNone(control["result"])
        self.assertIn("CompileError", control["error"])
        self.assertIsNone(by_name["control-no-nonce"]["result"])  # the nonce rule is untouched

    def test_the_probe_can_fail(self):
        done, data = self.run_probe("--rot", port=9374)
        self.assertEqual(done.returncode, 1, done.stdout[-2000:])
        self.assertIn("NOT OK", done.stdout)


if __name__ == "__main__":
    unittest.main()

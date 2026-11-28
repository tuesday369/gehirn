# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the 3D renderer (nr75-web3d, strand S-A): the layout against its contract, the vendored three.js, the module tags, the source rules.

WHAT: (1) starts node 22 on `tests/brain3d_node_test.mjs`, which runs the pure part of `gehirn/static/brain3d.js` (layout, projection, picking,
      level of detail, frame-budget governor, privacy names, evidence words) and compares the whole layout pipeline with the Python reference
      `tools/brain_layout_ref.py` (`layout_all`); (2) checks the vendored files: pins, sizes, the licence, the checksum list, the NOTICE entry, the
      grep list of the review (no eval, no new Function, no socket, no storage), the one patched import line; (3) checks that the page writes the
      module tag only for a served, pinned module; (4) checks the rules of the source: no innerHTML, no foreign address, no random numbers.
WHY SO: the layout is a contract shared with the Pi view and the Android app; a JS port that drifts by one digit puts a neuron on the wrong place on
        one device only. The browser itself is tested by `tools/brain3d_probe.py` (it needs Chrome); this file needs only node and runs in the suite.
USAGE:  python3 -m unittest tests.test_w3d_render -v     (node 22 on PATH; the node part is skipped with a visible message when node is missing)
PITFALLS: the number of node checks is pinned (NODE_CHECKS): a check that silently disappears turns the test red, not green.
"""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gehirn import boards, server
from tests.support_server import graph_stand_ins

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "gehirn" / "static"
NODE_SCRIPT = ROOT / "tests" / "brain3d_node_test.mjs"
NODE_CHECKS = 48  # the number of checks the node script prints (a missing one is a failure)
GRAPH = {"stand": "2026-10-03 15:00:00", "tafeln": {"countdown": None}, "countdown_auftraege": []}


def load_ref():
    spec = importlib.util.spec_from_file_location("brain_layout_ref", ROOT / "tools" / "brain_layout_ref.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def full_cases(ref):
    """A data set with every sort, two centre files, nine topics (more than eight: sectors are shared) and points of an unknown topic; the places
    come from the Python reference, so the node test compares the JS pipeline with it."""
    ids = iter("%012x" % (0x1000 + i * 7919) for i in range(10000))
    areas = ["ops", "site", "docs", "ml", "web", "data", "ui", "api", "ci"]
    points = [{"id": "m" + next(ids), "s": "m", "b": ""}, {"id": "m" + next(ids), "s": "m", "b": ""}]
    for sort, count in (("r", 6), ("t", 10), ("g", 14), ("p", 40), ("a", 220)):
        for i in range(count):
            topic = (areas + ["", "elsewhere"])[(i * 5 + count) % (len(areas) + 2)]
            points.append({"id": sort + next(ids), "s": sort, "b": topic})
    placed = ref.layout_all(points, areas)
    return {"golden": ref.golden(), "full": {"areas": areas, "points": points,
                                             "expected": {k: {"xyz": list(v[0]), "sector": v[1]} for k, v in placed.items()}}}


def run_node(cases, module=None, timeout=120):
    work = Path(tempfile.mkdtemp(prefix="b3-cases-"))
    try:
        (work / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
        args = ["node", str(NODE_SCRIPT), str(work / "cases.json")] + ([str(module)] if module else [])
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        rows = [json.loads(line) for line in out.stdout.splitlines() if line.startswith("{")]
        return out.returncode, rows, out.stderr
    finally:
        shutil.rmtree(work, ignore_errors=True)


@unittest.skipUnless(shutil.which("node"), "node is not installed: the layout checks cannot run here")
class TestLayoutInNode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = load_ref()
        cls.cases = full_cases(cls.ref)
        cls.code, cls.rows, cls.err = run_node(cls.cases)

    def test_the_node_script_ran_all_checks_and_every_check_passed_completely(self):
        self.assertEqual(len(self.rows), NODE_CHECKS, self.err)
        bad = [r for r in self.rows if r["passed"] != r["total"] or r.get("error")]
        self.assertEqual(bad, [], bad)
        self.assertEqual(self.code, 0, self.err)

    def test_the_ten_contract_points_match_to_1e6(self):
        row = next(r for r in self.rows if r["name"] == "golden: 10 contract points")
        self.assertEqual((row["passed"], row["total"]), (10, 10))

    def test_the_whole_pipeline_equals_the_python_reference(self):
        row = next(r for r in self.rows if r["name"] == "python reference = js: positions")
        self.assertEqual(row["total"], len(self.cases["full"]["points"]))
        self.assertEqual(row["passed"], row["total"])
        self.assertGreater(row["total"], 250)

    def test_2000_random_ids_are_in_the_form_and_not_in_the_cleft(self):
        for name in ("2000 random ids: inside the form", "2000 random ids: none in the cleft"):
            row = next(r for r in self.rows if r["name"] == name)
            self.assertEqual((row["passed"], row["total"]), (2000, 2000), name)

    def test_a_broken_golden_value_turns_the_node_test_red(self):  # the check must be able to fail
        broken = json.loads(json.dumps(self.cases))
        broken["golden"]["points"][3]["xyz"][0] += 0.01
        code, rows, _err = run_node(broken)
        row = next(r for r in rows if r["name"] == "golden: 10 contract points")
        self.assertEqual((row["passed"], row["total"], code), (9, 10, 1))

    def test_a_broken_python_reference_value_turns_the_pipeline_check_red(self):
        broken = json.loads(json.dumps(self.cases))
        first = next(iter(broken["full"]["expected"]))
        broken["full"]["expected"][first]["xyz"][2] += 0.001
        _code, rows, _err = run_node(broken)
        row = next(r for r in rows if r["name"] == "python reference = js: positions")
        self.assertEqual(row["passed"], row["total"] - 1)


class TestPythonReferenceGlue(unittest.TestCase):
    def test_layout_all_is_independent_of_the_input_order_and_uses_both_sides_for_unknown_topics(self):
        ref = load_ref()
        cases = full_cases(ref)["full"]
        a = ref.layout_all(cases["points"], cases["areas"])
        b = ref.layout_all(list(reversed(cases["points"])), cases["areas"])
        self.assertEqual(a, b)
        unknown = [p for p in cases["points"] if p["s"] == "a" and p["b"] not in cases["areas"]]
        self.assertGreater(len(unknown), 10)
        self.assertEqual({a[p["id"]][1] % 2 for p in unknown}, {0, 1})  # both sides
        self.assertTrue(all(a[p["id"]][1] // 2 == 3 for p in unknown))  # occipital


class TestVendoredThree(unittest.TestCase):
    NAMES = ("three.module.js", "three.core.js", "OrbitControls.js")

    def test_every_vendored_file_is_served_under_its_pin(self):
        boards._static_cache.clear()
        for name in self.NAMES:
            asset = boards.static_asset(name)
            self.assertIsNotNone(asset, name)
            self.assertEqual(hashlib.sha256(asset[0]).hexdigest(), boards.STATIC[name], name)
            self.assertNotEqual(boards.STATIC[name], boards.PENDING_PIN, name)
        self.assertEqual(len(boards.static_asset("three.core.js")[0]), 1403455)
        self.assertEqual(len(boards.static_asset("three.module.js")[0]), 603113)

    def test_the_checksum_list_and_the_notice_name_the_same_hashes(self):
        sums = dict(reversed(line.split(None, 1)) for line in (STATIC / "SHA256SUMS").read_text().splitlines() if line.strip())
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        for name in self.NAMES + ("LICENSE-three.txt",):
            digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()
            self.assertEqual(sums[name], digest, name)
            if name != "LICENSE-three.txt":
                self.assertIn(digest, notice, name)
        self.assertIn("sha512-o+qycAMZrh+TsE01GqWUxUIKR1AL0S8pq7zDkYOQw8GqfX8b8VoCKYUoHbhiX5j+7hr8XsuHDVU6+gkQJQKg9w==", notice)  # the tarball of the registry
        self.assertIn("b97879c748170baadeb3fb84cea1ffdf4674e283dc06042f34e2acb95a76042c", notice)  # the unpatched OrbitControls
        self.assertIn("MIT License", notice)

    def test_the_grep_list_of_the_review(self):  # force-graph's list (static/README.md), applied to three.js; the hits that exist are named
        forbidden = ("eval(", "new Function", "importScripts", "WebSocket", "sendBeacon", "localStorage", "document.cookie", "innerHTML", "Worker(")
        for name in self.NAMES:
            text = (STATIC / name).read_text(encoding="utf-8")
            for word in forbidden:
                self.assertEqual(text.count(word), 0, "%s contains %s" % (name, word))
        core = (STATIC / "three.core.js").read_text(encoding="utf-8")
        # the loaders of three.js (FileLoader, ImageBitmapLoader) name fetch( and XMLHttpRequest; brain3d.js never calls a loader, and the CSP allows
        # connect-src 'self' only. Pinned so that a new copy with more of them is looked at.
        self.assertEqual((core.count("fetch("), core.count("XMLHttpRequest")), (3, 4))
        self.assertEqual(STATIC.joinpath("three.module.js").read_text(encoding="utf-8").count("Function("), 6)  # getTexelEncodingFunction & co: names, not the constructor

    def test_orbit_controls_has_exactly_one_changed_line(self):
        text = (STATIC / "OrbitControls.js").read_text(encoding="utf-8")
        self.assertNotIn("from 'three'", text)
        self.assertEqual(text.count("} from './three.module.js';"), 1)
        original = text.replace("} from './three.module.js';", "} from 'three';")
        self.assertEqual(hashlib.sha256(original.encode("utf-8")).hexdigest(), "b97879c748170baadeb3fb84cea1ffdf4674e283dc06042f34e2acb95a76042c")
        self.assertEqual(len(re.findall(r"^import ", text, re.M)), 1)  # one import statement in the whole file

    def test_the_licence_text_ships_with_the_files(self):
        text = (STATIC / "LICENSE-three.txt").read_text(encoding="utf-8")
        self.assertIn("The MIT License", text)
        self.assertIn("three.js authors", text)

    def test_a_wrong_pin_withholds_the_library_and_the_module_tag(self):  # mutant "pin wrong -> library not served"
        wrong = dict(boards.STATIC, **{"three.module.js": "0" * 63 + "1"})
        names = ("force-graph.min.js", "gehirn.js", "brain3d.js", "live3d.js", "firing.js", "workwin.js") + self.NAMES
        nonce = server.new_nonce()
        with mock.patch.object(boards, "STATIC", wrong), mock.patch.dict(boards._static_cache, clear=True):
            self.assertIsNone(boards.static_asset("three.module.js"))
            served = {n: boards.static_asset(n) for n in names if boards.static_asset(n)}  # what the real server would serve
        self.assertNotIn("three.module.js", served)
        with graph_stand_ins(files=served):
            self.assertNotIn('type="module"', server.graph_page(GRAPH, None, nonce))
        boards._static_cache.clear()
        with graph_stand_ins(files={n: boards.static_asset(n) for n in names}):
            html = server.graph_page(GRAPH, None, nonce)
        self.assertIn('<script type="module" src="gehirn/brain3d.js" integrity="sha384-', html)  # and with all pins right the tag is there


class TestModuleTagOfThePage(unittest.TestCase):
    def test_s_a_fills_the_two_tuples(self):
        self.assertEqual(server.MODULE_SCRIPTS, ("brain3d.js", "live3d.js"))  # the integration adds the glue after the renderer
        self.assertEqual(server.MODULE_DEPS, ("three.module.js", "three.core.js", "OrbitControls.js", "firing.js", "workwin.js"))

    def test_the_module_imports_only_the_vendored_files_next_to_it(self):
        text = (STATIC / "brain3d.js").read_text(encoding="utf-8")
        imports = set(re.findall(r"import\(\s*\"([^\"]+)\"\s*\)", text)) | set(re.findall(r"^import .*? from \"([^\"]+)\"", text, re.M))
        # the three vendored libraries and, for the Rust core connection (core/), the bridge, its shell and the JavaScript firing logic: all dynamic, all same folder
        self.assertEqual(imports, {"./three.module.js", "./OrbitControls.js", "./core-bridge.js", "./gehirn-core.js", "./firing.js"})


class TestSourceRules(unittest.TestCase):
    SOURCE = (STATIC / "brain3d.js").read_text(encoding="utf-8")

    def code(self):  # without comments and strings the rules cannot be fooled by a comment, and a comment cannot trip them
        text = re.sub(r"/\*.*?\*/", "", self.SOURCE, flags=re.S)
        return "\n".join(re.sub(r"^\s*//.*$", "", line) for line in text.splitlines())

    def test_no_markup_is_built_from_strings(self):
        for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "createContextualFragment", "DOMParser"):
            self.assertEqual(self.code().count(word), 0, word)

    def test_no_eval_no_function_constructor_no_foreign_address_no_storage(self):
        code = self.code()
        for pattern in (r"\beval\s*\(", r"new\s+Function", r"https?://", r"\bWebSocket\b", r"\bEventSource\b", r"sendBeacon", r"localStorage", r"sessionStorage",
                        r"document\.cookie", r"XMLHttpRequest", r"importScripts", r"new\s+Worker"):
            self.assertIsNone(re.search(pattern, code), pattern)

    def test_the_only_fetches_are_the_data_and_the_pulse_of_the_graph_box(self):
        self.assertEqual(len(re.findall(r"\bfetch\s*\(", self.code())), 2)  # the wasm file is fetched in core-bridge.js (same origin, pinned), not here
        self.assertIn('fetch(box.getAttribute("data-source")', self.code())
        self.assertIn("fetch(pulseUrl,", self.code())
        self.assertIn('.replace(/[^/]*$/, "pulse.json")', self.code())  # derived from the same attribute: no other address can get in

    def test_the_flat_graph_is_paused_while_the_3d_view_is_open(self):  # measured 25.10.: without it the hidden flat graph left the 3D view 2 frames in 10 s (software GL, 1028 points)
        self.assertIn('window.dispatchEvent(new CustomEvent("gehirn:view3d"', self.code())
        flat = (STATIC / "gehirn.js").read_text(encoding="utf-8")
        self.assertIn('window.addEventListener("gehirn:view3d"', flat)
        self.assertIn("graph.pauseAnimation()", flat)
        self.assertIn("graph.resumeAnimation()", flat)

    def test_no_random_numbers_and_no_clock_in_the_layout_part(self):
        pure = self.SOURCE.split("// PART 2")[0]
        for word in ("Math.random", "Date.now", "new Date", "performance.now"):
            self.assertEqual(pure.count(word), 0, word)


if __name__ == "__main__":
    unittest.main()

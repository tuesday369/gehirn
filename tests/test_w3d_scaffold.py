# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the scaffold of the 3D view (nr75-web3d, strand S0): routes, static places, module tags, the `event` command, the contracts.

WHAT: pins what the strands rely on: the two new routes answer 404 behind the login and nothing without it; the vendored places in
      `boards.STATIC` are not served until they carry a real pin; module tags appear only when the module AND its dependencies pass their pin;
      `gehirn event` exists (strand S-F built the writer; its tests are in test_w3d_event_writer.py); the layout formula, its golden file and docs/BRAIN-LAYOUT.md agree;
      the event schema door accepts and refuses what docs/EVENTS.md says; the fixtures hold the bait secrets and the redaction hides every one.
WHY SO: the five strands build in parallel on new files only. If one of them changes a shared place by accident, one of these fails first.
USAGE:  python3 -m unittest tests.test_w3d_scaffold -v
PITFALLS: a strand that fills its piece deletes or rewrites ONLY the "hull answers 404/2" pin of that piece (marked HULL below); the rest stays.
"""
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gehirn import boards, events, server
from gehirn.redact import redact
from tests.support_server import Environment, graph_stand_ins, task

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
GRAPH = {"stand": "2026-10-03 15:00:00", "tafeln": {"countdown": None}, "countdown_auftraege": []}
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}


def load_ref():
    spec = importlib.util.spec_from_file_location("brain_layout_ref", ROOT / "tools" / "brain_layout_ref.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RoutesBase(unittest.TestCase):
    def setUp(self):
        self.env = Environment([task("a-build", "- x", 1, 1)], graph=GRAPH)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def get(self, path):
        return self.env.req("GET", path, cookie=self.cookie)


class TestRoutes(RoutesBase):
    PATHS = ("/gehirn/pulse.json", "/gehirn/work/a1b2c3d4e5f60.json")

    def test_routes_need_the_login(self):  # the case that must stay: no session, no data (the login form, 401)
        for path in self.PATHS:
            status, text, _h = self.env.req("GET", path)
            self.assertEqual(status, 401, path)
            self.assertIn('name="token"', text)
            self.assertNotIn("alive_n", text)

    def test_routes_after_login_hull_answers_404(self):  # HULL: strand S-C (work) replaces this pin by its own tests; pulse.json is filled by S-B (tests/test_w3d_pulse.py)
        for path in self.PATHS[1:]:
            status, text, _h = self.get(path)
            self.assertEqual(status, 404, path)
            self.assertIn("This data is not available.", text)

    def test_routes_read_only(self):
        for path in self.PATHS:
            for method in ("POST", "PUT", "DELETE"):
                self.assertEqual(self.env.req(method, path, cookie=self.cookie)[0], 405, (method, path))

    def test_work_route_takes_a_point_id_and_nothing_else(self):
        bad = ("/gehirn/work/../../etc/hostname.json", "/gehirn/work/%2e%2e%2fx.json", "/gehirn/work/a1b2c3d4e5f60", "/gehirn/work/A1B2C3D4E5F60.json",
               "/gehirn/work/a1b2c3d4e5f6.json", "/gehirn/work/x1b2c3d4e5f60.json", "/gehirn/work/a1b2c3d4e5f60.json/x", "/gehirn/work/", "/gehirn/pulse.json/x",
               "/gehirn/pulse", "/gehirn/Pulse.json")
        self.assertEqual([p for p in bad if self.get(p)[0] != 404], [], "every other shape stays the plain 404")

    def test_routes_are_called_with_the_snapshot_and_redaction(self):  # the filled strands get what the plan promises
        with mock.patch("gehirn.pulse.pulse_json", return_value=b'{"v":1}') as pulse, \
                mock.patch("gehirn.activity.work_json", return_value=b'{"v":1,"id":"x"}') as work:
            status, text, h = self.get("/gehirn/pulse.json")
            self.assertEqual((status, text, h["content-type"]), (200, '{"v":1}', "application/json; charset=utf-8"))
            self.assertEqual(self.get("/gehirn/work/a1b2c3d4e5f60.json")[0], 200)
        (root, snap, redact_fn, minutes), _kw = pulse.call_args
        self.assertEqual(root, self.env.tmp)
        self.assertIs(redact_fn.__module__, redact.__module__)
        self.assertIn("fetched", snap)
        self.assertEqual(work.call_args[0][2], "a1b2c3d4e5f60")  # the id from the route, never a path


class TestStaticPlaces(unittest.TestCase):
    OWN = ("brain3d.js", "firing.js", "workwin.js")
    VENDORED = ("three.module.js", "three.core.js", "OrbitControls.js")

    def test_pins_have_the_right_shape(self):
        for name, pin in boards.STATIC.items():
            self.assertTrue(pin is None or re.fullmatch(r"[0-9a-f]{64}", pin), name)
        for name in self.OWN:
            self.assertIsNone(boards.STATIC[name], name)
        for name in self.VENDORED:  # a vendored file is never unpinned: pending (matches nothing) or a real sha256
            self.assertIsNotNone(boards.STATIC[name], name)

    def test_files_that_do_not_exist_yet_are_not_served(self):
        for name in self.OWN + self.VENDORED:
            self.assertFalse((boards.STATIC_DIR / name).exists() and boards.STATIC[name] == boards.PENDING_PIN, name)
        boards._static_cache.clear()
        for name in self.OWN:
            if not (boards.STATIC_DIR / name).exists():
                self.assertIsNone(boards.static_asset(name), name)

    def test_a_vendored_file_with_a_pending_pin_is_not_served(self):  # the rot case: any content under a pending pin must be refused
        folder = Path(tempfile.mkdtemp(prefix="gehirn-static-"))
        self.addCleanup(shutil.rmtree, folder, True)
        for name in self.VENDORED:
            (folder / name).write_bytes(b"export const REVISION = 'fake';\n")
        with mock.patch.object(boards, "STATIC_DIR", folder), mock.patch.dict(boards._static_cache, clear=True):
            for name in self.VENDORED:
                self.assertIsNone(boards.static_asset(name), name)

    def test_the_pin_decides_for_vendored_files_and_the_core_may_be_larger(self):
        folder = Path(tempfile.mkdtemp(prefix="gehirn-static-"))
        self.addCleanup(shutil.rmtree, folder, True)
        big = b"x" * (1024 * 1024 + 10)
        (folder / "three.core.js").write_bytes(big)
        (folder / "three.module.js").write_bytes(big)
        pins = dict(boards.STATIC, **{"three.core.js": hashlib.sha256(big).hexdigest(), "three.module.js": hashlib.sha256(big).hexdigest()})
        with mock.patch.object(boards, "STATIC_DIR", folder), mock.patch.object(boards, "STATIC", pins), mock.patch.dict(boards._static_cache, clear=True):
            self.assertIsNotNone(boards.static_asset("three.core.js"))  # over 1 MiB but on the list of larger files
            self.assertIsNone(boards.static_asset("three.module.js"))  # over 1 MiB, not on the list


class TestModuleTags(unittest.TestCase):
    FILES = {"force-graph.min.js": (b"/* lib */", "sha384-AAAA"), "gehirn.js": (b"/* own */", "sha384-BBBB"),
             "brain3d.js": (b"/* 3d */", "sha384-CCCC"), "three.module.js": (b"/* t */", "sha384-DDDD")}

    def page(self, scripts, deps, files=None):
        nonce = server.new_nonce()
        with graph_stand_ins(files=files or self.FILES), mock.patch.object(server, "MODULE_SCRIPTS", scripts), mock.patch.object(server, "MODULE_DEPS", deps):
            return nonce, server.graph_page(GRAPH, None, nonce)

    def test_default_writes_no_module_tag(self):
        _n, text = self.page(server.MODULE_SCRIPTS, server.MODULE_DEPS)
        self.assertNotIn('type="module"', text)
        self.assertEqual(text.count("<script "), 2)

    def test_module_tag_has_sri_and_the_nonce(self):
        nonce, text = self.page(("brain3d.js",), ("three.module.js",))
        self.assertIn('<script type="module" src="gehirn/brain3d.js" integrity="sha384-CCCC" nonce="%s"></script>' % nonce, text)
        self.assertEqual(text.count('nonce="%s"' % nonce), 3)

    def test_a_dependency_that_fails_its_pin_removes_the_module_tag(self):
        _n, text = self.page(("brain3d.js",), ("three.module.js", "three.core.js"))  # three.core.js is not served in FILES
        self.assertNotIn('type="module"', text)
        _n, text = self.page(("brain3d.js", "firing.js"), ())  # a module that is not served
        self.assertNotIn('type="module"', text)


class TestEventCommand(unittest.TestCase):
    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-m", "gehirn", *args], cwd=ROOT, env=env or CLEAN_ENV, capture_output=True, text=True, timeout=30)

    def test_help_lists_event(self):
        out = self.run_cli("--help")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("event", out.stdout)

    def test_options_reach_the_writer(self):
        from gehirn import __main__ as entry
        with mock.patch("gehirn.event.run", return_value=0) as run:
            code = entry.main(["event", "--root", "/r", "--task", "/r/tasks/running/x", "--kind", "test", "--agent", "codex", "--passed", "11",
                               "--total", "12", "--red-probe", "seen"])
        self.assertEqual(code, 0)
        self.assertEqual(run.call_args.kwargs, {"root": "/r", "task": "/r/tasks/running/x", "kind": "test", "agent": "codex", "src": "cli",
                                                  "fields": {"passed": 11, "total": 12, "red_probe": "seen"}})

    def test_task_comes_from_the_environment_when_missing(self):
        from gehirn import __main__ as entry
        with mock.patch("gehirn.event.run", return_value=0) as run, mock.patch.dict("os.environ", {"GEHIRN_TASK_DIR": "/t"}):
            entry.main(["event", "--root", "/r", "--kind", "start"])
        self.assertEqual(run.call_args.kwargs["task"], "/t")

    def test_unknown_kind_and_agent_are_refused_by_the_parser(self):
        for args in (("--kind", "teleport"), ("--kind", "step", "--agent", "gpt")):
            self.assertEqual(self.run_cli("event", "--root", "/r", "--task", "/t", *args).returncode, 2, args)

    def test_the_writer_is_built(self):  # was the HULL pin "not built" (strand S-F); the writer tests are in tests/test_w3d_event_writer.py
        out = self.run_cli("event", "--root", "/nonexistent-root", "--task", "/nonexistent-root/tasks/running/x", "--kind", "step", "--text", "x")
        self.assertEqual(out.returncode, 1)  # refused (no such folder), not "2 = not available"
        self.assertNotIn("not built", out.stderr)
        self.assertIn("refused", out.stderr)

    def test_the_lists_of_the_command_equal_the_schema(self):
        from gehirn import __main__ as entry
        self.assertEqual((entry.EVENT_KINDS, entry.EVENT_AGENTS, entry.EVENT_SRCS), (events.KINDS, events.AGENTS, events.SRCS))


def good(kind, **extra):
    base = {"v": 1, "at": "2026-10-25T20:31:10", "kind": kind, "agent": "claude-code", "src": "hook"}
    base.update(extra)
    return base


class TestEventSchema(unittest.TestCase):
    GOOD = {"start": {}, "end": {"result": "done"}, "step": {"text": "reading"}, "tool": {"name": "Edit", "path": "gehirn/a.py"},
            "commit": {"repo": "alder", "sha": "3f9a2c1", "subject": "Cache"}, "test": {"passed": 11, "total": 12, "red_probe": "seen"},
            "gate": {"gate": "T4", "result": "pass", "count": "12 of 12"}, "error": {"text": "boom"}}

    def test_each_kind_is_accepted(self):
        self.assertEqual(sorted(self.GOOD), sorted(events.KINDS))
        for kind, extra in self.GOOD.items():
            ok, value = events.validate_event(good(kind, **extra))
            self.assertTrue(ok, (kind, value))
            self.assertEqual(value["kind"], kind)

    def test_what_is_refused(self):
        cases = [(good("teleport"), "unknown-kind"), (good("step"), "bad-text"), (good("step", text="x" * 301), "bad-text"), (good("step", text=""), "bad-text"),
                 (good("end", result="paused"), "bad-result"), (good("tool", name="a b"), "bad-name"), (good("tool", name="Edit", path="/etc/x"), "bad-path"),
                 (good("tool", name="Edit", path="a/../b"), "bad-path"), (good("tool", name="Edit", path="C:\\x"), "bad-path"),
                 (good("commit", repo="alder", sha="XYZ1234", subject="s"), "bad-sha"), (good("commit", repo="alder", sha="abc12", subject="s"), "bad-sha"),
                 (good("test", passed=13, total=12, red_probe="seen"), "bad-passed"), (good("test", passed=1, total=2, red_probe="maybe"), "bad-red-probe"),
                 (good("test", passed=True, total=2, red_probe="seen"), "bad-passed"), (good("gate", gate="T7", result="pass"), "bad-gate"),
                 (good("gate", gate="T1", result="green"), "bad-result"), (dict(good("start"), v=2), "bad-version"), (dict(good("start"), v=True), "bad-version"),
                 (dict(good("start"), at="2026-10-25 20:31:10"), "bad-time"), (dict(good("start"), agent="gpt"), "bad-agent"), (dict(good("start"), src="web"), "bad-src"),
                 ([], "bad-shape"), ("x", "bad-shape"), (None, "bad-shape")]
        for obj, reason in cases:
            self.assertEqual(events.validate_event(obj), (False, reason), obj)

    def test_unknown_keys_do_not_travel(self):
        ok, value = events.validate_event(good("step", text="x", command="rm -rf /", secret="s"))
        self.assertTrue(ok)
        self.assertEqual(sorted(value), ["agent", "at", "kind", "src", "text", "v"])


class TestFixtures(unittest.TestCase):
    def lines(self):
        return (FIX / "events.v1.jsonl").read_text(encoding="utf-8").splitlines()

    def test_the_stream_counts_as_promised(self):
        expect = json.loads((FIX / "events.v1.expect.json").read_text(encoding="utf-8"))
        lines = self.lines()
        self.assertEqual(len(lines), expect["lines"])
        ok, reasons = 0, {}
        for text in lines[expect["dropped_first_partial_line"]:]:
            try:
                good_line, value = events.validate_event(json.loads(text))
            except ValueError:
                good_line, value = False, "not-json"
            if good_line:
                ok += 1
            else:
                reasons[value] = reasons.get(value, 0) + 1
        self.assertEqual((ok, reasons), (expect["valid"], expect["reasons"]))
        self.assertEqual(sum(reasons.values()), expect["rejected"])
        self.assertTrue(all(len(t.encode()) + 1 <= events.LINE_MAX for t in lines))

    def test_the_baits_are_in_the_stream_and_the_redaction_hides_each_one(self):
        baits = json.loads((FIX / "w3d-baits.json").read_text(encoding="utf-8"))["baits"]
        self.assertEqual(len(baits), 6)
        raw = "\n".join(self.lines())
        for bait in baits:
            self.assertIn(bait["value"], raw.replace("\\u202e", "\u202e"), bait["name"])  # the case where it must be there
            hidden = redact(bait["value"])
            for fragment in bait["fragments"]:
                self.assertNotIn(fragment, hidden, (bait["name"], fragment))

    def test_the_shape_fixtures_hold_no_bait(self):
        baits = json.loads((FIX / "w3d-baits.json").read_text(encoding="utf-8"))["baits"]
        for name in ("pulse.v1.json", "work.v1.json"):
            text = (FIX / name).read_text(encoding="utf-8")
            json.loads(text)
            for bait in baits:
                for fragment in bait["fragments"]:
                    self.assertNotIn(fragment, text, (name, fragment))

    def test_shapes(self):
        pulse = json.loads((FIX / "pulse.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(pulse["tasks"][0]), ["alive_n", "id", "l", "la", "last_at", "last_kind", "last_text", "steps_n"])
        self.assertTrue(all(len(t["last_text"] or "") <= 160 for t in pulse["tasks"]))
        work = json.loads((FIX / "work.v1.json").read_text(encoding="utf-8"))
        self.assertEqual([g["gate"] for g in work["gates"]["items"]], list(events.GATES))
        self.assertTrue(all(s["kind"] in events.KINDS for s in work["steps"]))
        self.assertLess(len(json.dumps(pulse)), 64 * 1024)


class TestBrainLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = load_ref()
        cls.golden = json.loads((FIX / "brain-layout.v1.json").read_text(encoding="utf-8"))

    def test_golden_file_is_what_the_formula_gives(self):
        self.assertEqual(json.loads(json.dumps(self.ref.golden(), sort_keys=True)), self.golden)
        self.assertEqual(len(self.golden["points"]), 10)

    def test_a_changed_constant_changes_the_golden_numbers(self):  # the rot case: the golden file really depends on the formula
        for name, value in (("GAP", 0.1), ("AX", 0.5), ("FURROW", 0.0), ("GOLDEN_FRACTION", 0.5)):
            with mock.patch.object(self.ref, name, value):
                self.assertNotEqual(json.loads(json.dumps(self.ref.golden(), sort_keys=True)), self.golden, name)

    def test_the_table_of_the_page_equals_the_golden_file(self):
        page = (ROOT / "docs" / "BRAIN-LAYOUT.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| (\d+) \| ([a-z\-]+) \| ([a-z]) \| (\d) \| (\d+) / (\d+) \| (-?[\d.]+) \| (-?[\d.]+) \| (-?[\d.]+) \|$", page, re.M)
        self.assertEqual(len(rows), 10)
        for row, point in zip(rows, self.golden["points"]):
            self.assertEqual((row[1], row[2], int(row[3]), int(row[4]), int(row[5])), (point["name"], point["sort"], point["sector"], point["index"], point["count"]))
            for shown, exact in zip(row[6:], point["xyz"]):
                self.assertAlmostEqual(float(shown), exact, delta=5e-7)
        for text in ("ax = 0.42", "gap = 0.08", "0.6180339887498949"):
            self.assertIn(text, page)
        self.assertEqual((self.ref.GAP, self.ref.AX), (0.08, 0.42))

    def test_the_ten_points_to_1e6(self):
        for point in self.golden["points"]:
            got = self.ref.place(point["sort"], point["sector"], point["index"], point["count"])
            for a, b in zip(got, point["xyz"]):
                self.assertAlmostEqual(a, b, delta=1e-6, msg=point["name"])

    def test_nothing_in_the_cleft_and_the_rings_are_ordered(self):
        depth = {}
        for sector in range(8):
            for sort in ("r", "t", "g", "p", "a"):
                for n in (1, 7, 50):
                    for i in range(n):
                        x, y, z = self.ref.place(sort, sector, i, n)
                        self.assertGreaterEqual(abs(x), 0.02, (sort, sector, i, n))
                        self.assertEqual(x < 0, sector % 2 == 0)  # side 0 = left
                        cx = (self.ref.GAP / 2 + self.ref.AX) * (1 if sector % 2 else -1)
                        depth.setdefault(sort, []).append(((x - cx) ** 2 + y ** 2 + z ** 2) ** 0.5)
        means = {s: sum(v) / len(v) for s, v in depth.items()}
        self.assertEqual(sorted(means, key=means.get), ["r", "t", "g", "p", "a"], means)

    def test_two_thousand_points_stay_in_the_form(self):
        n = 2000
        ids = ["a%012x" % (i * 7919) for i in range(n)]
        sectors = [i % 8 for i in range(n)]
        groups = {}
        for pid, sec in zip(ids, sectors):
            groups.setdefault(sec, []).append(pid)
        count = 0
        for sec, members in groups.items():
            for i, _pid in enumerate(self.ref.rank_in_group(members)):
                x, y, z = self.ref.place("a", sec, i, len(members))
                if abs(x) >= 0.02 and abs(y) <= 0.72 and abs(z) <= 1.04:
                    count += 1
        self.assertEqual(count, n)  # 2000 of 2000

    def test_order_of_the_input_does_not_matter(self):
        ids = ["a%012x" % i for i in range(40)]
        self.assertEqual(self.ref.rank_in_group(ids), self.ref.rank_in_group(list(reversed(ids))))
        self.assertEqual(self.ref.rank_in_group(["a000000000004", "a000000000002", "a000000000001", "a000000000003"]), self.golden["rank"]["ordered"])

    def test_sectors(self):
        areas = ["cache", "search", "ui"]
        self.assertEqual([self.ref.sector_of(a, areas) for a in areas], [0, 1, 2])
        self.assertEqual(self.ref.sector_of("x", ["a%d" % i for i in range(9)] + ["x"]), 1)  # the tenth entry: 9 mod 8
        self.assertEqual({self.ref.sector_of("unknown", areas, r) for r in range(4)}, {6, 7})


class TestProbeTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("csp_probe", ROOT / "tools" / "csp_probe.py")
        cls.probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.probe)

    def result(self, name, expect, violations, ran=True):
        return {"name": name, "expect": expect, "violations": violations, "result": {"rev": "180"} if ran else None}

    def test_verdict_ok_needs_clean_works_and_loud_controls(self):
        ok, _t = self.probe.verdict([self.result("a", "works", []), self.result("c", "blocked", ["script-src-elem x"])])
        self.assertTrue(ok)

    def test_verdict_refuses_each_failure(self):  # the rot cases of the probe itself
        for results in ([self.result("a", "works", ["script-src-elem x"]), self.result("c", "blocked", ["v"])],
                        [self.result("a", "works", [], ran=False), self.result("c", "blocked", ["v"])],
                        [self.result("a", "works", []), self.result("c", "blocked", [])]):  # a blind counter
            self.assertFalse(self.probe.verdict(results)[0], results)

    def test_the_controls_drop_exactly_the_nonce(self):
        nonce = "n" * 22
        self.assertIn('nonce="%s" src="/m1.js"' % nonce, self.probe.page("module-relative", nonce))
        self.assertNotIn('type="module" nonce', self.probe.page("control-no-nonce", nonce))
        self.assertIn('<script type="importmap">', self.probe.page("control-importmap-no-nonce", nonce))
        with self.assertRaises(ValueError):
            self.probe.page("nope", nonce)

    def test_the_policy_under_test_is_the_real_one(self):
        nonce = server.new_nonce()
        self.assertEqual(self.probe.csp_header(nonce, "current"), server.csp(nonce))
        self.assertIn("'strict-dynamic'", self.probe.csp_header(nonce, "strict-dynamic"))


if __name__ == "__main__":
    unittest.main()

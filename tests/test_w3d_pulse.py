# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of gehirn/pulse.py and the route /gehirn/pulse.json (3D view, strand S-B).

WHAT: the collector reads only `tasks/running/<name>/STATUS.md` and `events.jsonl` (tail) and the repo tips, through `fsafe`; the answer has the shape of
      tests/fixtures/pulse.v1.json, stays below 64 KiB, carries no bait secret, is built at most every 5 s (a spy counts the file reads), needs the login.
WHY SO: the browser asks every 5 s; many viewers must not mean many reads. Text of an event is foreign: redacted first, cut after, by the one door.
USAGE:  python3 -m unittest tests.test_w3d_pulse -v
PITFALLS: the collector clock is `gehirn.pulse._now` (naive local time) and the TTL clock is `gehirn.pulse._clock`; tests set both. The snapshot used here is
          hand-made with the point shape of `graph.build` (id, sorte, name, zustand); the last test goes through the real collect + build.
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gehirn import collect, graph, pulse, server
from gehirn.redact import redact_free
from tests.support_server import Environment

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
NOW = datetime(2026, 10, 25, 20, 38, 0)
STREAM = (FIX / "events.v1.jsonl").read_text(encoding="utf-8")
BAITS = json.loads((FIX / "w3d-baits.json").read_text(encoding="utf-8"))["baits"]
TASK_KEYS = {"id", "l", "la", "alive_n", "steps_n", "last_kind", "last_at", "last_text"}


def pid(sort, key):
    return graph.point_id(sort, key)


def snapshot(*tasks, repos=()):
    """tasks: (state, name) pairs; repos: names."""
    points = {}
    for state, name in tasks:
        i = pid("a", "task:%s/%s" % (state, name))
        points[i] = {"id": i, "sorte": "a", "name": name, "zustand": state}
    for name in repos:
        i = pid("g", "repo:" + name)
        points[i] = {"id": i, "sorte": "g", "name": name}
    return {"punkte": points, "fetched": 0.0}


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="gh-pulse-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.clock = [100.0]
        patches = [mock.patch.object(pulse, "_now", lambda: NOW), mock.patch.object(pulse, "_clock", lambda: self.clock[0])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        pulse._cache.clear()

    def task(self, name, status="", events=None, state="running"):
        folder = Path(self.root, "tasks", state, name)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "STATUS.md").write_text(status, encoding="utf-8")
        if events is not None:
            (folder / "events.jsonl").write_text(events, encoding="utf-8")
        return folder

    def answer(self, snap, redact=redact_free, offset=0):
        body = pulse.pulse_json(self.root, snap, redact, offset)
        self.assertIsInstance(body, bytes)
        return json.loads(body)


def alive(minutes_ago, n=1):
    base = NOW.timestamp() - minutes_ago * 60
    return "".join("ALIVE %s step %d\n" % (datetime.fromtimestamp(base - 60 * (n - 1 - i)).strftime("%Y-%m-%d %H:%M:%S"), i) for i in range(n))


class TestCollector(Base):
    def test_shape_and_values_of_one_running_task(self):
        self.task("alder-build", "# s\n" + alive(7, 3), STREAM)
        out = self.answer(snapshot(("running", "alder-build")))
        self.assertEqual(set(out), {"v", "stand", "alter_min", "cut", "tasks", "repos"})
        self.assertEqual((out["v"], out["stand"], out["alter_min"], out["cut"], out["repos"]), (1, "2026-10-25T20:38:00", 0, False, []))
        (t,) = out["tasks"]
        self.assertTrue(TASK_KEYS <= set(t) <= TASK_KEYS | {"gates"}, sorted(t))
        self.assertEqual((t["id"], t["l"], t["la"], t["alive_n"]), (pid("a", "task:running/alder-build"), "fresh", 7, 3))
        # the fixture stream: 16 valid lines after the cut first line and the rejected ones; the line from the future is not counted
        expect = json.loads((FIX / "events.v1.expect.json").read_text(encoding="utf-8"))
        self.assertEqual(t["steps_n"], expect["valid"] - 1)  # minus the "future" line, which is valid in shape but not counted
        self.assertEqual((t["last_kind"], t["last_at"]), ("end", "2026-10-25T20:37:00"))
        self.assertEqual(t["gates"], {"T1": "pass"})

    def test_fixture_expectations_are_what_the_test_above_assumes(self):  # the case that guards the assumption "valid includes the future line"
        expect = json.loads((FIX / "events.v1.expect.json").read_text(encoding="utf-8"))
        self.assertEqual(expect["reasons"].get("future", 0), 0)  # future is decided by the reader, not by the schema door

    def test_only_running_tasks_and_tasks_of_the_snapshot(self):
        self.task("a-run", alive(1), STREAM)
        self.task("a-done", alive(1), STREAM, state="done")
        self.task("a-stray", alive(1), STREAM)  # on disk, not in the snapshot: never listed
        out = self.answer(snapshot(("running", "a-run"), ("done", "a-done")))
        self.assertEqual([t["id"] for t in out["tasks"]], [pid("a", "task:running/a-run")])

    def test_traffic_light_follows_the_heartbeat_age(self):
        for name, age, light in (("t-fresh", 3, "fresh"), ("t-quiet", 47, "quiet"), ("t-old", 310, "old")):
            self.task(name, alive(age))
        self.task("t-none", "no heartbeat here\n")
        out = self.answer(snapshot(*[("running", n) for n in ("t-fresh", "t-quiet", "t-old", "t-none")]))
        got = {t["id"]: (t["l"], t["la"]) for t in out["tasks"]}
        self.assertEqual(got, {pid("a", "task:running/t-fresh"): ("fresh", 3), pid("a", "task:running/t-quiet"): ("quiet", 47),
                               pid("a", "task:running/t-old"): ("old", 310), pid("a", "task:running/t-none"): ("none", None)})

    def test_task_without_events_has_nulls(self):
        self.task("quiet-one", alive(5))
        (t,) = self.answer(snapshot(("running", "quiet-one")))["tasks"]
        self.assertEqual((t["steps_n"], t["last_kind"], t["last_at"], t["last_text"]), (0, None, None, None))
        self.assertNotIn("gates", t)

    def test_unreadable_lines_are_not_counted_and_a_link_is_not_followed(self):
        lines = ['{"v":1,"at":"2026-10-25T20:30:00","kind":"start","agent":"codex","src":"cli"}', "not json", '{"v":1,"kind":"step"}',
                 '{"v":1,"at":"2026-10-25T20:31:00","kind":"step","agent":"codex","src":"cli","text":"ok"}',
                 '{"v":1,"at":"2026-10-25T21:59:00","kind":"step","agent":"codex","src":"cli","text":"future"}']  # more than 5 min ahead
        folder = self.task("lines", alive(1), "\n".join(lines) + "\n")
        (t,) = self.answer(snapshot(("running", "lines")))["tasks"]
        self.assertEqual((t["steps_n"], t["last_kind"], t["last_text"]), (2, "step", "ok"))
        outside = Path(self.root, "outside.jsonl")
        outside.write_text(lines[3] + "\n", encoding="utf-8")
        (folder / "events.jsonl").unlink()
        os.symlink(outside, folder / "events.jsonl")
        pulse._cache.clear()
        (t,) = self.answer(snapshot(("running", "lines")))["tasks"]
        self.assertEqual((t["steps_n"], t["last_kind"]), (0, None), "a link as events.jsonl is not followed")

    def test_only_the_tail_is_read_and_its_cut_first_line_dropped(self):
        line = '{"v":1,"at":"2026-10-25T20:31:00","kind":"step","agent":"codex","src":"cli","text":"%s"}\n' % ("x" * 200)
        n = (256 * 1024) // len(line) + 40
        self.task("big", alive(1), line * n)
        (t,) = self.answer(snapshot(("running", "big")))["tasks"]
        self.assertTrue(0 < t["steps_n"] < n)  # looked at the tail only
        self.assertEqual(t["last_kind"], "step")

    def test_alive_lines_are_counted(self):
        self.task("beats", alive(2, 12))
        (t,) = self.answer(snapshot(("running", "beats")))["tasks"]
        self.assertEqual(t["alive_n"], 12)

    def test_repo_tip_comes_from_the_repo_folder(self):
        repo = Path(self.root, "repos", "alder")
        (repo / "refs" / "heads").mkdir(parents=True)
        (repo / "objects").mkdir()
        (repo / "HEAD").write_text("ref: refs/heads/main\n")
        (repo / "refs" / "heads" / "main").write_text("3f9a2c1d" + "0" * 32 + "\n")
        stray = Path(self.root, "repos", "stray")  # a real repo folder that the snapshot does not know: never listed
        (stray / "refs" / "heads").mkdir(parents=True)
        (stray / "objects").mkdir()
        (stray / "HEAD").write_text("ref: refs/heads/main\n")
        (stray / "refs" / "heads" / "main").write_text("aaaaaaaa" + "0" * 32 + "\n")
        snap = snapshot(repos=("alder", "not-on-disk"))
        out = self.answer(snap)
        self.assertEqual(out["repos"], [{"id": pid("g", "repo:alder"), "commit": "3f9a2c1d"}])
        (repo / "refs" / "heads" / "main").write_text("9d01b7e0" + "0" * 32 + "\n")
        self.clock[0] += 6
        self.assertEqual(self.answer(snap)["repos"][0]["commit"], "9d01b7e0")

    def test_snapshot_without_points_gives_an_empty_answer(self):
        out = self.answer({"stand": "x", "fetched": 1.0})
        self.assertEqual((out["tasks"], out["repos"]), ([], []))

    def test_age_of_the_snapshot_is_reported(self):
        self.assertEqual(self.answer(snapshot(), offset=3)["alter_min"], 3)


class TestSecrets(Base):
    def lines(self):
        return [l for l in STREAM.splitlines() if l.strip()]

    def test_every_bait_is_in_the_file_and_in_no_answer(self):
        raw = "\n".join(self.lines())
        for bait in BAITS:  # the case where it must be there
            self.assertIn(bait["value"], raw.replace("\\u202e", "\u202e"), bait["name"])
        snap = snapshot(("running", "baited"))
        worst = 0
        for i in range(1, len(self.lines()) + 1):  # the stream ends on every line in turn: every text takes the place of "the last text"
            self.task("baited", alive(1), "\n".join(self.lines()[:i]) + "\n")
            pulse._cache.clear()
            body = pulse.pulse_json(self.root, snap, redact_free, 0).decode()
            text = json.loads(body)["tasks"][0]["last_text"]
            worst = max(worst, len(text or ""))
            for bait in BAITS:
                for fragment in bait["fragments"]:
                    self.assertNotIn(fragment, body, (i, bait["name"], fragment))
        self.assertGreater(worst, 0)

    def test_the_text_goes_through_the_redaction_given_by_the_server(self):
        self.task("t", alive(1), '{"v":1,"at":"2026-10-25T20:31:00","kind":"step","agent":"codex","src":"cli","text":"plain words"}\n')
        seen = []
        out = self.answer(snapshot(("running", "t")), redact=lambda s, *a, **k: seen.append(s) or "[hidden]")
        self.assertEqual(out["tasks"][0]["last_text"], "[hidden]")
        self.assertIn("plain words", seen)

    def test_text_is_redacted_first_and_cut_after(self):
        secret = "sk-demo-Zq3Rt7Xk9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2"
        text = "a" * 132 + " Authorization: " + secret  # cut at 160, the secret would be cut in half to "sk-demo-Zq3R" (not recognised) if the cut came first
        self.task("t", alive(1), json.dumps({"v": 1, "at": "2026-10-25T20:31:00", "kind": "error", "agent": "codex", "src": "cli", "text": text}) + "\n")
        got = self.answer(snapshot(("running", "t")))["tasks"][0]["last_text"]
        self.assertLessEqual(len(got), 160)
        self.assertNotIn(secret[:8], got)
        self.assertIn("[key]", got)  # the case where the redaction must have acted
        self.assertNotIn("Authorization: sk", got)

    def test_other_kinds_carry_fixed_words_not_free_text(self):
        events = [{"kind": "tool", "name": "Edit", "path": "gehirn/cache.py"}, {"kind": "test", "passed": 12, "total": 12, "red_probe": "seen"},
                  {"kind": "gate", "gate": "T4", "result": "pass", "count": "12 of 12"}, {"kind": "end", "result": "done"}, {"kind": "start"}]
        want = ["Edit gehirn/cache.py", "12 of 12 tests passed", "T4 pass 12 of 12", "end done", None]
        for e, expect in zip(events, want):
            line = json.dumps(dict({"v": 1, "at": "2026-10-25T20:31:00", "agent": "codex", "src": "cli"}, **e))
            self.task("t", alive(1), line + "\n")
            pulse._cache.clear()
            self.assertEqual(self.answer(snapshot(("running", "t")))["tasks"][0]["last_text"], expect, e["kind"])


class TestLimitsAndTtl(Base):
    def test_the_answer_stays_below_64_kib_and_says_it_was_cut(self):
        names = ["task-%04d" % i for i in range(700)]
        for n in names:
            self.task(n, alive(1), '{"v":1,"at":"2026-10-25T20:31:00","kind":"step","agent":"codex","src":"cli","text":"%s"}\n' % ("w " * 70))
        body = pulse.pulse_json(self.root, snapshot(*[("running", n) for n in names]), redact_free, 0)
        self.assertLessEqual(len(body), 64 * 1024)
        out = json.loads(body)
        self.assertTrue(out["cut"])
        self.assertTrue(0 < len(out["tasks"]) < 700)
        small = self.answer(snapshot(("running", names[0])))
        self.assertFalse(small["cut"])  # control: a small answer is not marked as cut

    def spies(self):
        return (mock.patch.object(pulse.fsafe, "read_tail", wraps=pulse.fsafe.read_tail), mock.patch.object(pulse.collect, "read_repos", wraps=pulse.collect.read_repos))

    def test_no_file_access_within_the_ttl_and_a_new_read_after_it(self):
        self.task("t", alive(1), STREAM)
        snap = snapshot(("running", "t"), repos=("r",))
        with self.spies()[0] as tail, self.spies()[1] as repos:
            first = pulse.pulse_json(self.root, snap, redact_free, 0)
            reads = (tail.call_count, repos.call_count)
            self.assertGreaterEqual(reads[0], 2)  # STATUS.md and events.jsonl
            self.assertEqual(reads[1], 1)
            self.clock[0] += 4.9
            again = pulse.pulse_json(self.root, snap, redact_free, 0)
            self.assertEqual((tail.call_count, repos.call_count), reads, "inside the 5 s nothing is read")
            self.assertEqual(again, first)
            self.clock[0] += 0.2  # 5.1 s after the first read
            pulse.pulse_json(self.root, snap, redact_free, 0)
            self.assertEqual((tail.call_count, repos.call_count), (reads[0] * 2, 2), "after the TTL the files are read again")

    def test_a_task_that_is_new_in_the_snapshot_is_read_at_once(self):
        self.task("a", alive(1), STREAM)
        self.task("b", alive(1), STREAM)
        self.answer(snapshot(("running", "a")))
        out = self.answer(snapshot(("running", "a"), ("running", "b")))
        self.assertEqual(len(out["tasks"]), 2)

    def test_the_answer_is_json_safe_for_a_page(self):
        self.task("t", alive(1), '{"v":1,"at":"2026-10-25T20:31:00","kind":"step","agent":"codex","src":"cli","text":"<b>x</b> & more"}\n')
        body = pulse.pulse_json(self.root, snapshot(("running", "t")), redact_free, 0).decode("ascii")
        self.assertNotIn("<", body)
        self.assertNotIn(">", body)
        self.assertNotIn("&", body)


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.env = Environment([], graph=dict(snapshot(("running", "a-run"), repos=("alder",)), stand="2026-10-03 15:00:00", linien=[], texte={}, bereiche=[]))
        self.addCleanup(self.env.close)
        folder = Path(self.env.tmp, "tasks", "running", "a-run")
        folder.mkdir(parents=True)
        (folder / "STATUS.md").write_text("ALIVE %s\n" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        (folder / "events.jsonl").write_text(STREAM, encoding="utf-8")
        pulse._cache.clear()
        self.cookie = self.env.login()

    def test_login_is_needed_and_only_get_works(self):
        self.assertEqual(self.env.req("GET", "/gehirn/pulse.json")[0], 401)
        for method in ("POST", "PUT", "DELETE"):
            self.assertEqual(self.env.req(method, "/gehirn/pulse.json", cookie=self.cookie)[0], 405, method)

    def test_after_login_the_answer_has_the_fixture_shape(self):
        status, text, headers = self.env.req("GET", "/gehirn/pulse.json", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertLessEqual(len(text.encode()), 64 * 1024)
        out = json.loads(text)
        fixture = json.loads((FIX / "pulse.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(set(out), set(fixture) - {"note"})
        self.assertTrue(TASK_KEYS <= set(out["tasks"][0]))
        self.assertEqual(out["tasks"][0]["id"], pid("a", "task:running/a-run"))
        for bait in BAITS:
            for fragment in bait["fragments"]:
                self.assertNotIn(fragment, text)

    def test_the_fixture_itself_has_the_task_keys(self):  # the contract file and the code agree on the names
        fixture = json.loads((FIX / "pulse.v1.json").read_text(encoding="utf-8"))
        for t in fixture["tasks"]:
            self.assertEqual(set(t), TASK_KEYS)
        for r in fixture["repos"]:
            self.assertEqual(set(r), {"id", "commit"})


class TestRealSnapshot(unittest.TestCase):
    def test_collect_and_build_feed_the_collector(self):
        root = tempfile.mkdtemp(prefix="gh-pulse-real-")
        self.addCleanup(shutil.rmtree, root, True)
        folder = Path(root, "tasks", "running", "alder-build")
        folder.mkdir(parents=True)
        (folder / "TASK.md").write_text("# alder build\n", encoding="utf-8")
        (folder / "STATUS.md").write_text("ALIVE %s\n" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        (folder / "events.jsonl").write_text('{"v":1,"at":"%s","kind":"step","agent":"codex","src":"cli","text":"hello"}\n' % datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), encoding="utf-8")
        from gehirn import wall
        snap = graph.build(collect.collect(root), wall.load_topics(Path(root, "topics.txt")), wall.topic_of)
        pulse._cache.clear()
        out = json.loads(pulse.pulse_json(root, snap, redact_free, 0))
        (t,) = out["tasks"]
        self.assertEqual((t["l"], t["alive_n"], t["steps_n"], t["last_kind"], t["last_text"]), ("fresh", 1, 1, "step", "hello"))
        self.assertEqual(t["id"], [p["id"] for p in snap["punkte"].values() if p["sorte"] == "a"][0])


if __name__ == "__main__":
    unittest.main()

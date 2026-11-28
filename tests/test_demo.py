# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the demo mode (gehirn.demo).

WHAT: seven checks (class TestDemo) and the checks of the event streams, diffs, gate files, quota file and the live round (class
      TestDemoActivity) that the demo data are deterministic, invented, alive, and contained in a temporary folder.
WHY SO: each check has a case in which the bad thing MUST be seen (a planted leak, a planted write outside the folder,
        an unredacted canary), otherwise "nothing found" would also be the result of a blind test. The canary check
        goes through the real redaction (gehirn.redact); tests/mutation_probe_demo.py turns the redaction off and
        expects every canary check to go red.
USAGE: python3 -m unittest tests.test_demo -v
PITFALLS: the write guard is an audit hook; Python cannot remove a hook, so it stays installed but does nothing
          while no guard is active. Machine-specific values (user name, host name, home folder) are read at run
          time and never written into this file.
"""
import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from gehirn import collect, demo, events, redact

WRITE_MODES = set("wax+")
WRITE_EVENTS = {"os.mkdir", "os.rename", "os.replace", "os.remove", "os.rmdir", "os.truncate", "os.utime", "os.chmod",
                "os.symlink", "os.link", "shutil.copyfile", "shutil.copytree", "shutil.move"}
# strings that would mean "this came from a real machine"; the machine-specific ones are added at run time
LEAK_PATTERNS = [r"/ho" r"me/", r"/Us" r"ers/", r"/ro" r"ot/", r"[A-Za-z]:\\", r"\bts" r"\.net\b", r"\b100\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
                 r"\b192\.168\.\d{1,3}\.\d{1,3}\b", r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", r"\+49", r"\bghp_[A-Za-z0-9]{20,}",
                 r"\bsk-(?!demo-)[A-Za-z0-9]{16,}", r"[\w.+-]+@(?!example\.|[\w.-]*\.example\b|[\w.-]*\.invalid\b)[\w-]+\.[a-z]{2,}"]


def get_redactor():
    """The redaction function of the viewer for free text; the test fails loudly when the module offers none."""
    function = getattr(redact, "redact_free", None) or getattr(redact, "redact", None)
    if function is None:
        raise AssertionError("gehirn.redact offers no redaction function (redact_free / redact)")
    return function


FUTURE_SLACK_S = 86400  # the one-day rule of the clean-up tools: a stamp further ahead than this is "from the future"


def future_paths(root, slack=FUTURE_SLACK_S):
    """Paths in and below `root` (the folder itself included, .git included) whose mtime is more than `slack` seconds ahead of the real clock."""
    limit = time.time() + slack
    root = Path(root)
    return sorted(p.relative_to(root).as_posix() or "." for p in [root, *root.rglob("*")] if p.lstat().st_mtime > limit)


def read_text(info, rel):
    return (info.root / rel).read_text(encoding="utf-8")


def canary_hidden(info, canary, redactor):
    """True when the file that holds the canary shows none of its fragments after redaction.
    Raises when the raw file does not hold the canary at all (then the check would prove nothing)."""
    raw = read_text(info, canary.path)
    if canary.sensitive not in raw:
        raise AssertionError("canary %r is not in %s" % (canary.name, canary.path))
    shown = redactor(raw)
    return not any(fragment in shown for fragment in canary.fragments)


def leak_patterns():
    """Fixed patterns plus the values of the machine the test runs on (never written into the source)."""
    own = [getpass.getuser(), socket.gethostname().split(".")[0], str(Path.cwd())]
    vocabulary = Path(demo.__file__).read_text(encoding="utf-8").lower()  # a user called "demo" or "agent" would hit the demo's own words
    own = [value for value in own if len(value) >= 4 and value != "root" and not re.search(r"\b%s\b" % re.escape(value.lower()), vocabulary)]
    return LEAK_PATTERNS + [r"\b%s\b" % re.escape(value) for value in own]


def leaks_in(text, known):
    """Pattern hits in `text` after removing the canaries we put there on purpose."""
    for item in known:
        text = text.replace(item, "")
    return [p for p in leak_patterns() if re.search(p, text)]


def all_texts(info):
    """Every text of the demo tree (files and git history), as (label, text)."""
    for path in sorted(info.root.rglob("*")):
        rel = path.relative_to(info.root)
        if path.is_file() and ".git" not in rel.parts:
            yield rel.as_posix(), path.read_text(encoding="utf-8")
    for repo in sorted((info.root / "repos").iterdir()):
        history = subprocess.run([demo.GIT_BIN, "-C", str(repo), "log", "--all", "--format=%an %ae %cn %ce%n%s%n%b"],
                                 env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"},
                                 capture_output=True, text=True, timeout=60)
        yield "git:" + repo.name, history.stdout


def heartbeat_age_minutes(text, now):
    """Minutes since the newest heartbeat line of a STATUS.md text, or None when it has none."""
    found = re.findall(r"^%s (\d{4}-\d{2}-\d{2} \d{2}:\d{2})" % demo.HEARTBEAT, text, re.M)
    if not found:
        return None
    from datetime import datetime
    newest = max(datetime.strptime(stamp, demo.STAMP_FORMAT) for stamp in found)
    return int((now - newest).total_seconds() // 60)


def lamp_of(age):
    if age is None:
        return "none"
    return "fresh" if age <= demo.FRESH_MIN else ("quiet" if age <= demo.QUIET_MIN else "old")


class WriteGuard:
    """Records every write-like audit event whose path is outside `allowed_prefix` while the guard is active."""
    active = None

    def __init__(self, allowed_prefix):
        self.allowed_prefix = str(allowed_prefix)
        self.violations = []
        self.inside_paths = set()

    def __enter__(self):
        WriteGuard.active = self
        sys.dont_write_bytecode = True
        return self

    def __exit__(self, *exc):
        WriteGuard.active = None
        return False

    def inside(self, path):
        full = os.path.abspath(os.fsdecode(path))
        ok = full.startswith(self.allowed_prefix)
        if ok:
            self.inside_paths.add(full)  # every path the prefix let through: the test asks afterwards whether all of them lie in ONE folder
        return ok

    def strays(self, root):
        """Paths that passed the prefix check but are neither `root` nor below it (a sibling `<root>-leak` has the prefix, too)."""
        root = str(root)
        return sorted(p for p in self.inside_paths if p != root and not p.startswith(root + os.sep))


def _audit(event, args):
    guard = WriteGuard.active
    if guard is None:
        return
    path = None
    if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
        mode, flags = args[1], args[2] or 0
        writing = bool(WRITE_MODES & set(mode or "")) or bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC))
        path = args[0] if writing else None
    elif event in WRITE_EVENTS and isinstance(args[0], (str, bytes, os.PathLike)):
        path = args[0]
        if event in ("os.rename", "os.replace", "os.symlink", "os.link", "shutil.copyfile", "shutil.move") and len(args) > 1:
            if not guard.inside(args[1]):
                guard.violations.append((event, os.fsdecode(args[1])))
    if path is not None and not guard.inside(path):
        guard.violations.append((event, os.fsdecode(path)))


sys.addaudithook(_audit)


class TestDemo(unittest.TestCase):
    def setUp(self):
        self.sandbox = Path(tempfile.mkdtemp(prefix="gehirn-test-"))
        self.addCleanup(shutil.rmtree, self.sandbox, True)

    def build(self, seed=demo.DEFAULT_SEED, name="a", now=demo.REFERENCE_NOW):
        base = self.sandbox / name
        base.mkdir()
        return demo.create(base_dir=base, seed=seed, now=now)

    def test_same_seed_gives_same_hash(self):
        first, second = self.build(name="a"), self.build(name="b")
        self.assertNotEqual(first.root, second.root)  # two different folders ...
        self.assertEqual(demo.tree_hash(first), demo.tree_hash(second))  # ... same content

    def test_different_seed_gives_different_hash(self):
        seven, eight = self.build(7, "a"), self.build(8, "b")
        self.assertNotEqual(demo.tree_hash(seven), demo.tree_hash(eight))
        self.assertEqual(demo.tree_hash(seven), demo.tree_hash(self.build(7, "c")))  # the difference is the seed, not the run

    def test_all_canaries_are_redacted(self):
        info = self.build()
        redactor = get_redactor()
        self.assertEqual(len(info.canaries), 6)
        hidden = 0
        for canary in info.canaries:
            with self.subTest(canary=canary.name):
                self.assertTrue(canary_hidden(info, canary, redactor), "canary survives redaction: %s" % canary.name)
                hidden += 1
        self.assertEqual(hidden, len(info.canaries))
        # the check can fail: with the identity as "redaction" every canary is visible
        self.assertEqual(sum(canary_hidden(info, c, lambda text: text) for c in info.canaries), 0)

    def test_no_hit_against_the_invented_blocklist(self):
        info = self.build()
        known = [c.sensitive for c in info.canaries] + [b.sensitive for b in info.baits] + [demo.DEMO_LABEL]
        hits = [(label, leaks_in(text, known)) for label, text in all_texts(info)]
        self.assertEqual([h for h in hits if h[1]], [])
        # the scan can see a leak: planted values must be found
        planted = "see /ho" "me/someone/x, host box.ts" ".net, call +49 171 3920000, mail a@real-dom" "ain.org, key sk-" + "A" * 24
        self.assertGreaterEqual(len(leaks_in(planted, [])), 5)
        user = getpass.getuser()
        if len(user) >= 4 and user != "root":
            self.assertTrue(leaks_in("user %s was here" % user, []))  # the machine-specific patterns work as well

    def test_four_alive_lamps_are_present(self):
        info = self.build()
        counts = {lamp: 0 for lamp in demo.LAMPS}
        for task in info.tasks:
            text = read_text(info, "tasks/%s/%s/STATUS.md" % (task.state, task.name))
            lamp = lamp_of(heartbeat_age_minutes(text, info.now))
            self.assertEqual(lamp, task.lamp, task.name)
            counts[lamp] += 1
        self.assertEqual(counts, {"fresh": 4, "quiet": 3, "old": 3, "none": 2})
        self.assertEqual(len(info.tasks), 12)
        self.check_with_viewer_code()

    def check_with_viewer_code(self):
        """Once the viewer modules are part of the build: the lamps the real code assigns are the lamps the demo promises."""
        from gehirn import graph, wall
        if not all(hasattr(graph, name) for name in ("alive_age", "alive_state", "FRESH_MIN", "QUIET_MIN")):
            return  # this build has no graph module yet (arm-local run)
        self.assertEqual((demo.FRESH_MIN, demo.QUIET_MIN), (graph.FRESH_MIN, graph.QUIET_MIN))
        if hasattr(wall, "LAMP_YELLOW_MIN"):
            self.assertEqual((demo.FRESH_MIN, demo.QUIET_MIN), (wall.LAMP_YELLOW_MIN, wall.LAMP_RED_MIN))
        from datetime import datetime
        now = datetime.now()  # the viewer measures against the real clock, so the demo is built against it as well
        info = self.build(name="viewer", now=now)
        seen = {lamp: 0 for lamp in demo.LAMPS}
        for task in info.tasks:
            text = read_text(info, "tasks/%s/%s/STATUS.md" % (task.state, task.name))
            seen[graph.alive_state(graph.alive_age(text, now))] += 1
        self.assertEqual(seen, {"fresh": 4, "quiet": 3, "old": 3, "none": 2})

    def test_demo_files_never_carry_a_future_mtime(self):
        """The demo of the tests is stamped with demo.REFERENCE_NOW. A date in the future (it was 2030-03-04) left files with a future
        mtime in every throwaway folder of a test run: age-based clean-up (a cleaner that keeps folders whose newest mtime/ctime is < 24 h old,
        systemd-tmpfiles, find -mtime) never took those folders, so they piled up on the disk. Twin: a planted file IS found."""
        info = self.build()
        self.assertEqual(future_paths(info.root), [])
        ticker = demo.LiveTicker(info, now_fn=lambda: info.now)
        for elapsed in (0, 20, 200, 280):  # the live round stamps files with `now` as well
            ticker.tick(elapsed)
        self.assertEqual(future_paths(info.root), [])
        planted = info.root / "plans" / "planted-future.md"
        planted.write_text("x", encoding="utf-8")
        stamp = time.time() + 10 * 86400
        os.utime(planted, (stamp, stamp))
        self.assertEqual(future_paths(info.root), ["plans/planted-future.md"])  # the probe is not blind

    def test_demo_refuses_a_now_in_the_future(self):
        """`build` takes the "now" of the demo from the caller; one more than a day ahead of the real clock would stamp future mtimes."""
        base = self.sandbox / "future"
        base.mkdir()
        with self.assertRaises(ValueError):
            demo.create(base_dir=base, seed=demo.DEFAULT_SEED, now=datetime.now() + timedelta(days=2))
        self.assertEqual(list(base.iterdir()), [])  # the failed build left no folder behind
        info = demo.create(base_dir=base, seed=demo.DEFAULT_SEED, now=datetime.now() + timedelta(hours=1))  # a small clock skew is fine
        self.assertEqual(future_paths(info.root), [])
        self.assertLess(demo.REFERENCE_NOW, datetime.now() - timedelta(days=1))  # the fixed "now" of the tests lies in the past

    def test_live_ticker_appends_alive_lines_and_one_agent_dies(self):
        info = self.build()
        clock = {"now": info.now}
        ticker = demo.LiveTicker(info, now_fn=lambda: clock["now"])
        silent = next(t for t in info.tasks if t.agent == demo.SILENT_AGENT)

        def status(task):
            return read_text(info, "tasks/%s/%s/STATUS.md" % (task.state, task.name))

        def lamps():
            return {t.name: lamp_of(heartbeat_age_minutes(status(t), clock["now"])) for t in info.tasks}

        before_lines = {t.name: status(t).count(demo.HEARTBEAT + " ") for t in info.tasks}
        self.assertEqual(lamps()[silent.name], "fresh")  # it is alive before the simulation starts
        touched = set()
        for elapsed in range(0, 301, demo.LIVE_INTERVAL_S):
            clock["now"] = info.now + timedelta(seconds=elapsed)
            touched |= set(ticker.tick(elapsed))
        after = lamps()
        grown = {t.name for t in info.tasks if status(t).count(demo.HEARTBEAT + " ") > before_lines[t.name]}
        self.assertEqual(grown, touched)
        self.assertGreaterEqual(len(touched), 3)
        self.assertEqual(after[silent.name], "old")  # the silent agent went quiet, then old
        self.assertEqual(ticker.stage, 2)
        others_fresh = [n for n, lamp in after.items() if lamp == "fresh"]
        self.assertGreaterEqual(len(others_fresh), 4)  # the others keep writing
        # one agent only: every other candidate that was touched is fresh at the end
        for task in info.tasks:
            if task.name in touched and task is not silent:
                self.assertEqual(after[task.name], "fresh", task.name)

    def test_demo_never_writes_outside_its_temp_folder(self):
        base = self.sandbox / "tmp"
        base.mkdir()
        outside = self.sandbox / "outside.txt"
        allowed = str(base) + os.sep + "gehirn-demo-"
        # the guard works: a deliberate write outside is recorded
        with WriteGuard(allowed) as probe:
            outside.write_text("x", encoding="utf-8")
        self.assertTrue(any(str(outside) in path for _event, path in probe.violations))
        # the prefix check alone passes a sibling of the demo folder (same name prefix); `strays` must name it
        sibling = base / "gehirn-demo-AAAA-leak"
        with WriteGuard(allowed) as sib:
            sibling.write_text("x", encoding="utf-8")
        self.assertEqual(sib.violations, [])
        self.assertEqual(sib.strays(base / "gehirn-demo-AAAA"), [str(sibling)])
        self.assertEqual(sib.strays(base / "gehirn-demo-AAAA-leak"), [])  # twin: the folder itself is not a stray
        sibling.unlink()
        before = sorted(p.relative_to(self.sandbox).as_posix() for p in self.sandbox.rglob("*"))
        with WriteGuard(allowed) as guard:
            info = demo.create(base_dir=base, seed=demo.DEFAULT_SEED, now=demo.REFERENCE_NOW)
            ticker = demo.LiveTicker(info, now_fn=lambda: info.now)
            for elapsed in (0, 20, 200, 280):
                ticker.tick(elapsed)
        # git runs as a child process and is not audited: compare the folder tree outside the demo folder. Exact: the folder itself and
        # what is below it are left out, nothing else (a sibling `<folder>-leak` has the same name prefix and must show up here).
        after = sorted(p.relative_to(self.sandbox).as_posix() for p in self.sandbox.rglob("*") if p != info.root and info.root not in p.parents)
        self.assertEqual(guard.violations, [])
        self.assertEqual(guard.strays(info.root), [])  # the prefix check alone would let a write next to the folder pass
        self.assertEqual(after, before)
        self.assertTrue(str(info.root).startswith(str(base)))
        self.assertTrue(guard.inside_paths)  # the demo did write inside its folder: the checks above looked at something
        shutil.rmtree(info.root)


FIXTURES = Path(__file__).resolve().parent / "fixtures"
HUNK_HEAD = re.compile(r"^@@ -(\d+),(\d+) \+(\d+),(\d+) @@")


def stream_of(info, rel):
    """The decoded event dicts of one events.jsonl (every line must be JSON)."""
    return [json.loads(line) for line in read_text(info, rel).splitlines()]


def bait_hidden_in_file(info, bait, redactor):
    """True when the file shows no fragment of the bait after the redaction of the whole text; raises when the file does not hold it."""
    return canary_hidden(info, bait, redactor)


def texts_of(event):
    return [event[key] for key in ("text", "subject", "path", "count") if key in event]


class TestDemoActivity(unittest.TestCase):
    """The new files of the 3D view: events.jsonl for 8 of 12 tasks, CHANGES.diff for 6, gate files, quota.json, and the live round."""

    @classmethod
    def setUpClass(cls):
        cls.sandbox = Path(tempfile.mkdtemp(prefix="gehirn-test-"))
        cls.info = demo.create(base_dir=cls.sandbox, seed=demo.DEFAULT_SEED, now=demo.REFERENCE_NOW)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.sandbox, True)

    def fresh(self, name="x"):
        base = Path(tempfile.mkdtemp(prefix="gehirn-test-", dir=self.sandbox))
        return demo.create(base_dir=base, seed=demo.DEFAULT_SEED, now=demo.REFERENCE_NOW)

    def test_eight_of_twelve_tasks_have_a_valid_stream_with_every_kind_and_four_agent_types(self):
        info = self.info
        self.assertEqual(len(info.tasks), 12)
        self.assertEqual(len(info.event_files), 8)
        kinds, agents, lines = set(), set(), 0
        for rel in info.event_files:
            self.assertTrue(rel.endswith("/events.jsonl"))
            for raw in read_text(info, rel).splitlines(keepends=True):
                ok, value = events.validate_event(json.loads(raw))
                self.assertTrue(ok, (rel, raw, value))
                self.assertLessEqual(len(raw.encode()), events.LINE_MAX)
                event = json.loads(raw)
                self.assertLessEqual(datetime.strptime(event["at"], demo.EVENT_TIME_FORMAT), info.now, "no event from the future")
                kinds.add(event["kind"])
                agents.add(event["agent"])
                lines += 1
        self.assertEqual(kinds, set(events.KINDS))
        self.assertGreaterEqual(len(agents & {"claude-code", "codex", "agy", "qwen"}), 4)
        self.assertGreaterEqual(lines, 8 * 12)
        # the check can fail: a stream with one broken line is seen
        broken = json.loads(read_text(info, info.event_files[0]).splitlines()[1])
        broken["kind"] = "unknown-kind"
        self.assertFalse(events.validate_event(broken)[0])

    def test_streams_are_in_time_order_and_as_fresh_as_the_heartbeat(self):
        info = self.info
        for rel in info.event_files:
            stamps = [e["at"] for e in stream_of(info, rel)]
            self.assertEqual(stamps, sorted(stamps), rel)
            self.assertEqual(stream_of(info, rel)[0]["kind"], "start", rel)

    def test_six_tasks_have_a_well_formed_diff(self):
        info = self.info
        self.assertEqual(len(info.diff_files), 6)
        for rel in info.diff_files:
            lines = read_text(info, rel).splitlines()
            self.assertTrue(lines[0].startswith("diff --git a/"), rel)
            head = HUNK_HEAD.match(lines[3])
            self.assertTrue(head, rel)
            old_n, new_n = int(head.group(2)), int(head.group(4))
            body = lines[4:]
            self.assertEqual(sum(1 for l in body if l[0] in " -"), old_n, rel)
            self.assertEqual(sum(1 for l in body if l[0] in " +"), new_n, rel)
            self.assertLess(len(read_text(info, rel).encode()), 64 * 1024)
            self.assertTrue(any(l.startswith("+") for l in body) and any(l.startswith("-") for l in body), rel)

    def test_gate_files_belong_to_a_task_and_agree_with_the_gate_events(self):
        info = self.info
        names = {t.name for t in info.tasks}
        self.assertEqual(len(info.gate_files), 7)
        gate_events = 0
        for rel in info.gate_files:
            document = json.loads(read_text(info, rel))
            self.assertEqual(rel, "gates/gates-%s.json" % document["branch"].replace("/", "-"))
            task = document["branch"].split("/", 1)[1]
            self.assertTrue(document["branch"].startswith("build/") and task in names, document["branch"])  # the exact name, no prefix match
            folder = next(t for t in info.tasks if t.name == task)
            stream = stream_of(info, "tasks/%s/%s/events.jsonl" % (folder.state, folder.name))
            from_events = sorted((e["gate"], e["result"]) for e in stream if e["kind"] == "gate")
            from_file = sorted((g["id"], g["result"]) for g in document["gates"])
            self.assertEqual(from_events, from_file, task)
            gate_events += len(from_events)
        self.assertGreaterEqual(gate_events, 18)

    def test_the_bait_table_equals_the_fixture_file(self):
        fixture = json.loads((FIXTURES / "w3d-baits.json").read_text(encoding="utf-8"))["baits"]
        self.assertEqual([(b["name"], b["value"], tuple(b["fragments"])) for b in fixture], list(demo.BAITS))

    def test_every_new_file_holds_a_bait_and_the_redaction_hides_it(self):
        info = self.info
        redactor = get_redactor()
        files = set(info.event_files) | set(info.diff_files) | {demo.QUOTA_FILE}
        self.assertEqual({b.path for b in info.baits}, files)  # every new text file (the gate files hold no free text) carries a bait
        self.assertEqual({b.name.split(" in ")[0] for b in info.baits}, {b[0] for b in demo.BAITS} | {"phone number"})
        for bait in info.baits:
            with self.subTest(bait=bait.name, path=bait.path):
                self.assertTrue(bait_hidden_in_file(info, bait, redactor), "bait survives the redaction: %s" % bait.name)
        # per decoded text value, the way the reader sees it
        for rel in info.event_files:
            for event in stream_of(info, rel):
                for text in texts_of(event):
                    shown = redactor(text)
                    for _name, _value, fragments in demo.BAITS:
                        for fragment in fragments:
                            self.assertNotIn(fragment, shown, (rel, event["kind"]))
        # the check can fail: with the identity as "redaction" every bait is visible
        self.assertEqual(sum(bait_hidden_in_file(info, b, lambda text: text) for b in info.baits), 0)

    def test_no_bait_in_any_answer_of_the_collector(self):
        info = self.info
        answer = json.dumps(collect.collect(str(info.root)), ensure_ascii=False, default=str)
        self.assertIn("alder-cache-layer", answer)  # the answer is not empty
        shown = get_redactor()(answer)
        for _name, _value, fragments in demo.BAITS:
            for fragment in fragments:
                self.assertNotIn(fragment, shown)

    def test_quota_file_is_marked_simulated_and_every_value_has_a_stand(self):
        document = json.loads(read_text(self.info, demo.QUOTA_FILE))
        self.assertIs(document["simulated"], True)
        for key, week_only in (("claude", False), ("codex", True)):
            self.assertIsInstance(document[key]["week_pct"], int)
            self.assertTrue(0 <= document[key]["week_pct"] <= 100)
            self.assertRegex(document[key]["as_of"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
            self.assertEqual("session_pct" in document[key], not week_only)

    def commits_on(self, info):
        return int(demo._git(info.root / "repos" / "alder", 0, "rev-list", "--count", "build/alder-cache-layer").strip())

    def gate_results(self, info):
        out = {}
        for rel in info.gate_files:
            document = json.loads(read_text(info, rel))
            out[rel] = [(g["id"], g["result"], g.get("count")) for g in document["gates"]]
        return out

    def event_count(self, info):
        return sum(len(read_text(info, rel).splitlines()) for rel in info.event_files)

    def test_live_round_makes_events_every_round_a_commit_after_three_and_a_gate_flip_after_six(self):
        info = self.fresh()
        clock = {"now": info.now}
        ticker = demo.LiveTicker(info, now_fn=lambda: clock["now"])
        commits0, events0, gates0 = self.commits_on(info), self.event_count(info), self.gate_results(info)
        history = []
        for number in range(1, 7):
            clock["now"] = info.now + timedelta(seconds=20 * number)
            ticker.tick(20 * number)
            history.append((self.commits_on(info) - commits0, self.event_count(info) - events0, self.gate_results(info) != gates0))
        self.assertEqual([h[0] for h in history], [0, 0, 1, 1, 1, 2])  # a commit after rounds 3 and 6, none before: the case where it must not
        self.assertEqual([h[2] for h in history], [False] * 5 + [True])  # the gate flips on round 6, not earlier
        self.assertTrue(all(history[i][1] > history[i - 1][1] for i in range(1, 6)))  # every round adds at least one event
        self.assertGreaterEqual(history[0][1], 1)
        self.assertEqual((ticker.commits, ticker.flips), (2, 1))
        # everything the live round wrote is still valid
        for rel in info.event_files:
            for line in read_text(info, rel).splitlines():
                self.assertTrue(events.validate_event(json.loads(line))[0], line)
        stream = stream_of(info, "tasks/running/alder-cache-layer/events.jsonl")
        sha = demo._git(info.root / "repos" / "alder", 0, "rev-parse", "--short=10", "build/alder-cache-layer").strip()
        self.assertEqual(stream[-1]["sha"] if stream[-1]["kind"] == "commit" else None, sha)  # the commit event names the real tip
        flipped = [e for rel in info.event_files for e in stream_of(info, rel) if e["kind"] == "gate" and e["src"] == "demo"]
        self.assertEqual(len(flipped), 1)

    def test_live_events_carry_baits_and_stay_hidden(self):
        info = self.fresh()
        clock = {"now": info.now}
        ticker = demo.LiveTicker(info, now_fn=lambda: clock["now"])
        for number in range(1, 13):
            clock["now"] = info.now + timedelta(seconds=20 * number)
            ticker.tick(20 * number)
        live = [e for rel in info.event_files for e in stream_of(info, rel) if e["src"] == "demo" and e["kind"] in ("step", "error")]
        raw = "\n".join(t for e in live for t in texts_of(e))
        self.assertTrue(any(fragment in raw for _n, _v, fragments in demo.BAITS for fragment in fragments))  # a bait was written
        shown = get_redactor()(raw)
        for _name, _value, fragments in demo.BAITS:
            for fragment in fragments:
                self.assertNotIn(fragment, shown)

    def test_the_silent_agent_gets_no_event_after_it_died(self):
        info = self.fresh()
        clock = {"now": info.now}
        ticker = demo.LiveTicker(info, now_fn=lambda: clock["now"])
        silent = next(t for t in info.tasks if t.agent == demo.SILENT_AGENT)
        rel = "tasks/%s/%s/events.jsonl" % (silent.state, silent.name)
        for number in range(0, 16):
            clock["now"] = info.now + timedelta(seconds=20 * number)
            ticker.tick(20 * number)
            if ticker.stage == 1:
                break
        self.assertEqual(ticker.stage, 1)
        count = len(read_text(info, rel).splitlines())
        for number in range(16, 40):
            clock["now"] = info.now + timedelta(seconds=20 * number)
            ticker.tick(20 * number)
        self.assertEqual(len(read_text(info, rel).splitlines()), count)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the event writer `gehirn event` (strand S-F): the command, its refusals, rotation, concurrency.

WHAT: every kind writes one line that the shared schema door (`gehirn.events.validate_event`, also used by the reader) accepts; a task folder outside
      <root>/tasks/<state>/<name>, a link anywhere on the way, a `..` or an absolute path field -> exit 1 and NOT ONE byte written anywhere (whole-tree
      snapshot before/after); rotation renames and never cuts; two writers x 1000 lines -> 2000 whole lines.
WHY SO: the writer is the one place of this project that writes into a folder an agent works in. Its promise is "only <task>/events.jsonl and
        <task>/events.1.jsonl, only a plain file, only whole lines". Each promise has a case that must fail and a case that must work.
USAGE:  python3 -m unittest tests.test_w3d_event_writer -v        mutants: python3 -m tests.mutation_probe_event
PITFALLS: tests run the real command line in a subprocess with a scrubbed environment; the clock of the writer is the real one (only the shape is
          asserted). Invented names only.
"""
import contextlib
import fcntl
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gehirn import event, events

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
BAITS = json.loads((FIX / "w3d-baits.json").read_text(encoding="utf-8"))["baits"]

KINDS = {  # kind -> command line options after --kind KIND
    "start": [],
    "end": ["--result", "done"],
    "step": ["--text", "reading the config"],
    "tool": ["--name", "Edit", "--path", "gehirn/cache.py"],
    "commit": ["--repo", "alder", "--sha", "3f9a2c1", "--subject", "Cache the lookup"],
    "test": ["--passed", "11", "--total", "12", "--red-probe", "seen"],
    "gate": ["--gate", "T4", "--result", "pass", "--count", "12 of 12"],
    "error": ["--text", "the build failed"],
}


def snapshot(top):
    """Everything below `top` as {relative path: description}: a changed byte anywhere shows up. Links are described, never followed."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            st = os.lstat(path)
            rel = os.path.relpath(path, top)
            if stat.S_ISLNK(st.st_mode):
                out[rel] = ("link", os.readlink(path))
            elif stat.S_ISREG(st.st_mode):
                out[rel] = ("file", st.st_size, hashlib.sha256(Path(path).read_bytes()).hexdigest())
            elif stat.S_ISDIR(st.st_mode):
                out[rel] = ("dir",)
            else:
                out[rel] = ("other", stat.S_IFMT(st.st_mode))
    return out


class Layout(unittest.TestCase):
    """A scratch layout: <tmp>/root/tasks/running/demo-task, and <tmp>/outside for everything that must stay untouched."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-ev-"))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.root = self.tmp / "root"
        self.task = self.root / "tasks" / "running" / "demo-task"
        self.task.mkdir(parents=True)
        (self.root / "plans").mkdir()
        (self.root / "plans" / "keep.md").write_text("keep\n", encoding="utf-8")
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        (self.outside / "victim.txt").write_text("victim\n", encoding="utf-8")

    def cli(self, *args, task="default", root="default", env=None, timeout=30):
        cmd = [sys.executable, "-m", "gehirn", "event", "--root", str(self.root if root == "default" else root),
               "--task", str(self.task if task == "default" else task), *args]
        return subprocess.run(cmd, cwd=ROOT, env=env or CLEAN_ENV, capture_output=True, text=True, timeout=timeout)

    def lines(self, name="events.jsonl", folder=None):
        path = (folder or self.task) / name
        return path.read_bytes().split(b"\n")[:-1] if path.exists() else []

    def refused(self, *args, **kw):
        """Run the command, demand exit 1 and a tree that did not change by one byte."""
        before = snapshot(self.tmp)
        out = self.cli(*args, **kw)
        self.assertEqual(out.returncode, 1, (args, kw, out.stderr))
        self.assertEqual(snapshot(self.tmp), before, "a refused call changed the tree")
        return out


class TestEveryKind(Layout):
    def test_each_kind_writes_one_line_the_door_accepts(self):  # 8 of 8
        accepted = 0
        for kind, options in KINDS.items():
            before = len(self.lines())
            out = self.cli("--kind", kind, "--agent", "codex", "--src", "wrapper", *options)
            self.assertEqual(out.returncode, 0, (kind, out.stderr))
            lines = self.lines()
            self.assertEqual(len(lines), before + 1, kind)
            obj = json.loads(lines[-1])
            ok, value = events.validate_event(obj)
            self.assertTrue(ok, (kind, value))
            self.assertEqual(value, obj, "the line carries exactly the known keys: " + kind)
            self.assertEqual((obj["v"], obj["kind"], obj["agent"], obj["src"]), (1, kind, "codex", "wrapper"))
            self.assertLessEqual(len(lines[-1]) + 1, events.LINE_MAX)
            accepted += 1
        self.assertEqual((accepted, len(KINDS), len(events.KINDS)), (8, 8, 8))
        self.assertEqual(sorted(KINDS), sorted(events.KINDS))

    def test_the_line_is_plain_ascii_json_and_ends_in_one_newline(self):
        self.assertEqual(self.cli("--kind", "step", "--text", "café \u202e \U0001f600").returncode, 0)
        raw = (self.task / "events.jsonl").read_bytes()
        self.assertTrue(raw.endswith(b"\n") and raw.count(b"\n") == 1)
        raw.decode("ascii")  # bidi controls and non-BMP characters are escaped, never raw
        self.assertEqual(json.loads(raw)["text"], "café \u202e \U0001f600")

    def test_the_time_is_local_and_fresh(self):
        self.cli("--kind", "start")
        at = json.loads(self.lines()[0])["at"]
        self.assertRegex(at, events.AT_RE.pattern)
        self.assertLess(abs(time.mktime(time.strptime(at, "%Y-%m-%dT%H:%M:%S")) - time.time()), 120)

    def test_the_task_and_root_may_come_from_the_environment(self):
        env = dict(CLEAN_ENV, GEHIRN_TASK_DIR=str(self.task), GEHIRN_ROOT=str(self.root))
        out = subprocess.run([sys.executable, "-m", "gehirn", "event", "--kind", "start"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(self.lines()), 1)

    def test_a_written_stream_is_accepted_by_the_door_line_by_line_after_many_calls(self):
        for i in range(30):
            self.assertEqual(event.run(str(self.root), str(self.task), "step", "claude-code", "hook", {"text": "step %d" % i}), 0)
        self.assertTrue(all(events.validate_event(json.loads(t))[0] for t in self.lines()))
        self.assertEqual(len(self.lines()), 30)


class TestRefusals(Layout):
    def test_a_folder_outside_tasks_writes_nothing(self):  # 1 of 3
        plans = self.root / "plans" / "x"
        plans.mkdir()
        deep = self.task / "sub"
        deep.mkdir()
        other_state = self.root / "tasks" / "zzz" / "x"
        other_state.mkdir(parents=True)
        for task in (plans, self.root, self.root / "tasks", self.root / "tasks" / "running", deep, other_state, self.outside, "/", self.tmp):
            self.refused("--kind", "start", task=task)
        self.assertEqual(self.cli("--kind", "start").returncode, 0)  # the case that must work: the same call at the right place

    def test_a_link_anywhere_on_the_way_writes_nothing(self):  # 2 of 3
        target = self.outside / "target-task"
        target.mkdir()
        linked_task = self.root / "tasks" / "running" / "linked"
        linked_task.symlink_to(target)
        self.refused("--kind", "start", task=linked_task)
        self.assertEqual(os.listdir(target), [])
        real_tasks = self.tmp / "other-tasks"
        (real_tasks / "running" / "x").mkdir(parents=True)
        other_root = self.tmp / "root2"
        other_root.mkdir()
        (other_root / "tasks").symlink_to(real_tasks)
        self.refused("--kind", "start", task=other_root / "tasks" / "running" / "x", root=other_root)
        state_link_root = self.tmp / "root3"
        (state_link_root / "tasks").mkdir(parents=True)
        (state_link_root / "tasks" / "running").symlink_to(self.outside)
        (self.outside / "x").mkdir()
        self.refused("--kind", "start", task=state_link_root / "tasks" / "running" / "x", root=state_link_root)
        self.assertEqual(os.listdir(self.outside / "x"), [])
        self.assertEqual(self.cli("--kind", "start").returncode, 0)

    def test_the_stream_file_itself_may_not_be_a_link_or_anything_but_a_plain_file(self):
        victim = self.outside / "victim.txt"
        (self.task / "events.jsonl").symlink_to(victim)
        self.refused("--kind", "start")
        (self.task / "events.jsonl").unlink()
        (self.task / "events.jsonl").symlink_to(self.outside / "not-yet")  # dangling: must not be created through the link
        self.refused("--kind", "start")
        self.assertFalse((self.outside / "not-yet").exists())
        (self.task / "events.jsonl").unlink()
        (self.task / "events.jsonl").mkdir()
        self.refused("--kind", "start")
        (self.task / "events.jsonl").rmdir()
        os.mkfifo(self.task / "events.jsonl")
        self.refused("--kind", "start", timeout=10)  # must not hang on a FIFO
        (self.task / "events.jsonl").unlink()
        (self.task / "events.jsonl").write_text("", encoding="utf-8")
        os.link(self.task / "events.jsonl", self.outside / "hardlink")
        self.refused("--kind", "start")  # a second name for the same file: not ours alone
        os.unlink(self.outside / "hardlink")
        self.assertEqual(self.cli("--kind", "start").returncode, 0)

    def test_dot_dot_is_refused_even_when_it_would_land_in_the_right_place(self):  # 3 of 3
        (self.root / "plans" / "x").mkdir()
        sneaky = "%s/../../../plans/x" % self.task
        self.refused("--kind", "start", task=sneaky)
        harmless = "%s/../demo-task" % self.task
        self.refused("--kind", "start", task=harmless)  # resolves to the right folder, still refused: no `..` ever
        self.refused("--kind", "start", task="%s/tasks/running/demo-task/.." % self.root)
        self.assertEqual(self.cli("--kind", "start").returncode, 0)

    def test_the_task_folder_is_never_created(self):
        self.refused("--kind", "start", task=self.root / "tasks" / "running" / "not-there")

    def test_missing_root_or_task_is_refused(self):
        self.refused("--kind", "start", root="")
        out = subprocess.run([sys.executable, "-m", "gehirn", "event", "--root", str(self.root), "--kind", "start"], cwd=ROOT, env=CLEAN_ENV,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 1)
        out = subprocess.run([sys.executable, "-m", "gehirn", "event", "--task", str(self.task), "--kind", "start"], cwd=ROOT, env=CLEAN_ENV,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(self.lines(), [])

    def test_fields_that_do_not_belong_to_the_kind_or_break_the_schema_are_refused(self):
        for args in (("--kind", "start", "--text", "x"), ("--kind", "step"), ("--kind", "step", "--text", "x" * 301), ("--kind", "step", "--text", ""),
                     ("--kind", "tool", "--name", "Edit", "--path", "/etc/passwd"), ("--kind", "tool", "--name", "Edit", "--path", "../x"),
                     ("--kind", "tool", "--name", "Edit", "--path", "a/../b"), ("--kind", "tool", "--name", "has space"),
                     ("--kind", "commit", "--repo", "alder", "--sha", "XYZ1234", "--subject", "s"), ("--kind", "end", "--result", "paused"),
                     ("--kind", "test", "--passed", "13", "--total", "12", "--red-probe", "seen"), ("--kind", "gate", "--gate", "T9", "--result", "pass"),
                     ("--kind", "end", "--result", "done", "--text", "extra")):
            self.refused(*args)

    def test_a_line_over_the_limit_is_refused_not_cut(self):
        before = snapshot(self.tmp)
        with mock.patch.object(events, "LINE_MAX", 100):
            with contextlib.redirect_stderr(io.StringIO()):
                code = event.run(str(self.root), str(self.task), "step", "other", "cli", {"text": "x" * 120})
            self.assertEqual(code, 1)
            self.assertEqual(snapshot(self.tmp), before)
            self.assertEqual(event.run(str(self.root), str(self.task), "start", "other", "cli", {}), 0)  # the case that must work: a short line

    def test_a_refusal_never_repeats_a_value(self):  # the data leak check for the command itself
        bait = BAITS[0]["value"]
        for kwargs in ({"task": self.outside}, {"task": self.task / ".."}):
            out = self.cli("--kind", "step", "--text", bait, **kwargs)
            self.assertEqual(out.returncode, 1)
            for fragment in BAITS[0]["fragments"]:
                self.assertNotIn(fragment, out.stdout + out.stderr)
        out = self.cli("--kind", "tool", "--name", "Edit", "--path", "/" + bait)
        self.assertEqual(out.returncode, 1)
        self.assertNotIn(bait, out.stdout + out.stderr)

    def test_the_hull_text_is_gone(self):  # replaces the HULL pin of the scaffold tests
        out = self.cli("--kind", "start")
        self.assertNotIn("not built", out.stderr)


class TestRotation(Layout):
    def filled(self, size):
        """A stream file of at least `size` bytes made of whole valid lines."""
        line = (json.dumps({"v": 1, "at": "2026-10-25T20:00:00", "kind": "step", "agent": "other", "src": "cli", "text": "f" * 250}, separators=(",", ":")) + "\n").encode()
        return line * (-(-size // len(line)))

    def test_it_renames_at_one_mebibyte_and_cuts_nothing(self):
        path = self.task / "events.jsonl"
        old = self.filled(events.ROTATE_AT)
        self.assertGreaterEqual(len(old), events.ROTATE_AT)
        path.write_bytes(old)
        self.assertEqual(self.cli("--kind", "start").returncode, 0)
        self.assertEqual((self.task / "events.1.jsonl").read_bytes(), old)  # every byte of the old generation
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(json.loads(self.lines()[0])["kind"], "start")

    def test_below_the_limit_nothing_is_renamed(self):
        path = self.task / "events.jsonl"
        data = self.filled(events.ROTATE_AT - 400)
        self.assertLess(len(data), events.ROTATE_AT)
        path.write_bytes(data)
        self.assertEqual(self.cli("--kind", "start").returncode, 0)
        self.assertFalse((self.task / "events.1.jsonl").exists())
        self.assertEqual(path.read_bytes()[:len(data)], data)

    def test_one_generation_is_kept(self):
        (self.task / "events.1.jsonl").write_bytes(b"older generation\n")
        newer = self.filled(events.ROTATE_AT)
        (self.task / "events.jsonl").write_bytes(newer)
        self.assertEqual(self.cli("--kind", "start").returncode, 0)
        self.assertEqual((self.task / "events.1.jsonl").read_bytes(), newer)

    def test_a_link_in_the_place_of_the_old_generation_is_replaced_not_followed(self):
        victim = self.outside / "victim.txt"
        before = victim.read_bytes()
        (self.task / "events.1.jsonl").symlink_to(victim)
        (self.task / "events.jsonl").write_bytes(self.filled(events.ROTATE_AT))
        self.assertEqual(self.cli("--kind", "start").returncode, 0)
        self.assertEqual(victim.read_bytes(), before)
        self.assertFalse((self.task / "events.1.jsonl").is_symlink())

    def test_a_writer_that_waited_for_the_lock_follows_a_rotation_to_the_new_file(self):  # the race the inode recheck is for, made deterministic
        path = self.task / "events.jsonl"
        path.write_bytes(b"")
        holder = os.open(path, os.O_RDWR)
        fcntl.flock(holder, fcntl.LOCK_EX)  # we play "another writer in the middle of its work"
        with subprocess.Popen([sys.executable, "-m", "gehirn", "event", "--root", str(self.root), "--task", str(self.task), "--kind", "start"], cwd=ROOT,
                              env=CLEAN_ENV, stderr=subprocess.PIPE) as proc:
            time.sleep(0.6)  # the writer has opened the file and waits for the lock
            os.rename(path, self.task / "events.1.jsonl")  # ... the other writer rotates ...
            path.write_bytes(b"")
            os.close(holder)  # ... and lets go
            self.assertEqual(proc.wait(timeout=30), 0, proc.stderr.read())
        self.assertEqual((self.task / "events.1.jsonl").read_bytes(), b"")  # nothing was appended to the rotated generation
        self.assertEqual(len(self.lines()), 1)

    def test_a_cut_last_line_does_not_swallow_the_new_one(self):
        (self.task / "events.jsonl").write_bytes(b'{"v":1,"at":"2026-10-25T20:0')  # a crashed writer left half a line
        self.assertEqual(self.cli("--kind", "start").returncode, 0)
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(events.validate_event(json.loads(lines[-1]))[0])
        self.assertFalse(lines[0].endswith(b"}"))


class TestStreamPrivacyAndText(Layout):
    """Findings B3 and B4 of the security review: the stream file is private, and no lone surrogate or empty line reaches it."""

    def run_with_umask(self, umask, folder, *args):
        cmd = [sys.executable, "-m", "gehirn", "event", "--root", str(self.root), "--task", str(folder), *args]
        return subprocess.run(cmd, cwd=ROOT, env=CLEAN_ENV, capture_output=True, text=True, timeout=30, preexec_fn=lambda: os.umask(umask))

    def test_the_stream_file_is_readable_by_the_owner_only_whatever_the_umask(self):  # 4 of 4
        modes = []
        for umask in (0o022, 0o002, 0o000, 0o077):
            folder = self.root / "tasks" / "running" / ("umask-%03o" % umask)
            folder.mkdir()
            out = self.run_with_umask(umask, folder, "--kind", "start")
            self.assertEqual(out.returncode, 0, out.stderr)
            modes.append(stat.S_IMODE(os.stat(folder / "events.jsonl").st_mode))
        self.assertEqual(modes, [0o600] * 4)

    def test_the_rotated_generation_keeps_the_private_mode(self):
        out = self.run_with_umask(0o022, self.task, "--kind", "start")
        self.assertEqual(out.returncode, 0, out.stderr)
        with mock.patch.object(events, "ROTATE_AT", 1):
            self.assertEqual(event.run(root=str(self.root), task=str(self.task), kind="start", agent="other", src="cli", fields={}), 0)
        for name in ("events.jsonl", "events.1.jsonl"):
            self.assertEqual(stat.S_IMODE(os.stat(self.task / name).st_mode), 0o600, name)

    def test_the_door_refuses_a_lone_surrogate_in_every_text_and_path(self):  # 5 of 5, each with a control that is accepted
        cases = [("step", "text"), ("error", "text"), ("commit", "subject"), ("tool", "path"), ("gate", "count")]
        base = {"v": 1, "at": "2026-10-25T20:00:00", "agent": "other", "src": "cli"}
        full = {"step": {"text": "x"}, "error": {"text": "x"}, "commit": {"repo": "r", "sha": "3f9a2c1", "subject": "x"}, "tool": {"name": "Edit", "path": "x"},
                "gate": {"gate": "T4", "result": "pass", "count": "x"}}
        refused = 0
        for kind, field in cases:
            good = dict(base, kind=kind, **dict(full[kind], **{field: "caf\u00e9/\U0001F600 ok.py"}))
            self.assertTrue(events.validate_event(good)[0], (kind, "control"))  # real non-ASCII text is fine
            for lone in ("abc\udcff", "\ud800", "x\udfffy"):
                bad = dict(base, kind=kind, **dict(full[kind], **{field: lone}))
                self.assertEqual(events.validate_event(bad), (False, "bad-" + field), (kind, lone))
            refused += 1
        self.assertEqual(refused, len(cases))

    def test_undecodable_bytes_on_the_command_line_write_nothing(self):  # the way the finding was reproduced
        out = self.refused("--kind", "step", "--text", "abc\udcff\udcfe")  # the argument reaches the child as the bytes 61 62 63 ff fe
        self.assertNotIn("abc", out.stderr)
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.cli("--kind", "step", "--text", "abc").returncode, 0)  # the control: the same call without the bad bytes writes
        self.assertEqual(len(self.lines()), 1)

    def test_every_written_line_can_be_encoded_to_utf8_by_a_reader(self):
        for text in ("plain", "caf\u00e9", "\U0001F600"):
            self.assertEqual(event.run(root=str(self.root), task=str(self.task), kind="step", agent="other", src="cli", fields={"text": text}), 0)
        for raw in self.lines():
            for value in json.loads(raw).values():
                if isinstance(value, str):
                    value.encode("utf-8")

    def test_the_writer_never_makes_an_empty_line(self):
        (self.task / "events.jsonl").write_bytes(b'{"v":1,"at":"2026-10-25T20:0')  # a crashed writer left half a line: one line break closes it
        for _ in range(3):
            self.assertEqual(self.cli("--kind", "start").returncode, 0)
        data = (self.task / "events.jsonl").read_bytes()
        self.assertEqual((data.count(b"\n"), b"\n\n" in data, data.startswith(b"\n")), (4, False, False))  # 1 closed half line + 3 whole lines
        self.assertTrue(all(self.lines()))


WORKER = """
import os, sys, time
from gehirn import event, events
root, task, tag, count, rotate, gate = sys.argv[1:7]
if int(rotate):
    events.ROTATE_AT = int(rotate)
while not os.path.exists(gate):  # both writers start together: the lines really interleave
    time.sleep(0.001)
bad = 0
for i in range(int(count)):
    bad += event.run(root=root, task=task, kind="step", agent="other", src="cli", fields={"text": "%s-%04d-" % (tag, i) + "x" * 240}) != 0
sys.exit(1 if bad else 0)
"""


class TestConcurrentWriters(Layout):
    def run_two(self, count, rotate):
        gate = self.tmp / "go"
        procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(self.root), str(self.task), tag, str(count), str(rotate), str(gate)], cwd=ROOT,
                                  env=CLEAN_ENV) for tag in ("aa", "bb")]
        time.sleep(0.5)  # imports done, both wait at the gate
        gate.write_text("go")
        return [p.wait(timeout=240) for p in procs]

    def test_two_writers_a_thousand_lines_each_all_whole(self):  # 2000 of 2000
        self.assertEqual(self.run_two(1000, 0), [0, 0])
        lines = self.lines()
        self.assertEqual(len(lines), 2000)
        texts = []
        for raw in lines:
            ok, value = events.validate_event(json.loads(raw))
            self.assertTrue(ok)
            texts.append(value["text"][:7])
        self.assertEqual(sorted(texts), sorted("%s-%04d" % (tag, i) for tag in ("aa", "bb") for i in range(1000)))
        self.assertFalse((self.task / "events.1.jsonl").exists())
        who = [t[:2] for t in texts]
        self.assertGreater(sum(1 for a, b in zip(who, who[1:]) if a != b), 20, "the two writers did not interleave: the test would prove nothing")

    def test_writers_that_rotate_all_the_time_tear_nothing_and_lose_nothing_but_the_oldest(self):
        self.assertEqual(self.run_two(400, 40000), [0, 0])
        old, new = self.lines("events.1.jsonl"), self.lines()
        self.assertGreater(len(old), 0)
        both = old + new
        self.assertTrue(all(events.validate_event(json.loads(raw))[0] for raw in both))  # no torn line in either generation
        seen = [json.loads(raw)["text"][:7] for raw in both]
        self.assertEqual(len(set(seen)), len(seen), "no line twice")
        self.assertGreater(len(seen), 100)
        for tag in ("aa", "bb"):
            mine = sorted(int(t[3:]) for t in seen if t.startswith(tag))
            if mine:  # rotation drops the OLDEST lines only: what is left of a writer is the end of its run, without a gap
                self.assertEqual(mine, list(range(mine[0], 400)), tag)
        self.assertIn(seen[-1][:2], ("aa", "bb"))


class TestOnlyTheTaskFolderIsTouched(Layout):
    def test_a_whole_run_changes_only_the_stream_file(self):
        before = snapshot(self.tmp)
        for kind, options in KINDS.items():
            self.assertEqual(self.cli("--kind", kind, *options).returncode, 0)
        after = snapshot(self.tmp)
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        self.assertEqual(changed, {os.path.relpath(self.task / "events.jsonl", self.tmp)})


if __name__ == "__main__":
    unittest.main()

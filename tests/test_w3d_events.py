# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the event stream reader (nr75-web3d, strand S-C): schema cases, limits, the tail window, links, FIFOs, baits, time behaviour.

WHAT: pins `gehirn.events.read_events` / `parse_lines` / `validate_event`: ten schema cases ("10 of 10"), the 4 KiB line cap, the 256 KiB window,
      the first cut line, the future rule, the redaction of every text BEFORE it is cut, no link followed, no hang on a FIFO, a huge sparse file read
      only at its end, and linear behaviour when the input grows.
WHY SO: the stream is text written by other programs into a folder somebody shares; the reader is a new read path with foreign text (security review).
        Every "nothing happens" test has a twin in which it must happen (the same file without the link, the same line without the bait).
USAGE:  python3 -m unittest tests.test_w3d_events -v
PITFALLS: the timing test compares two sizes of the same input (a ratio), not an absolute time, and retries once under machine load.
"""
import json
import os
import stat
import time
import unittest
from datetime import datetime

from gehirn import events
from gehirn.redact import redact_free
from tests.support_w3d import FIX, Baits, deadline, make_root, write

NOW = datetime(2026, 10, 25, 20, 38, 0)


def line(**kw):
    base = {"v": 1, "at": "2026-10-25T20:30:00", "kind": "step", "agent": "claude-code", "src": "hook", "text": "ok"}
    base.update(kw)
    return json.dumps(base)


def read(root, raw, now=NOW):
    write(root, "tasks/running/t/events.jsonl", raw if isinstance(raw, bytes) else raw.encode("utf-8"))
    return events.read_events(os.path.join(root, "tasks/running/t/events.jsonl"), root, redact_free, now)


class TestSchemaTen(unittest.TestCase):
    """The ten schema cases of the plan (S-C). Each case is a function that returns True when the reader behaved as docs/EVENTS.md says."""

    def setUp(self):
        self.root = make_root(self, ("running", "t"))

    def case_each_kind_valid(self):
        good = [dict(kind="start"), dict(kind="end", result="done"), dict(kind="step", text="x"), dict(kind="tool", name="Edit", path="a/b.py"),
                dict(kind="commit", repo="alder", sha="3f9a2c1", subject="s"), dict(kind="test", passed=1, total=2, red_probe="seen"),
                dict(kind="gate", gate="T1", result="pass", count="1 of 1"), dict(kind="error", text="e")]
        raw = "\n".join(json.dumps(dict({"v": 1, "at": "2026-10-25T20:30:%02d" % i, "agent": "codex", "src": "cli"}, **g)) for i, g in enumerate(good))
        r = read(self.root, raw)
        return [s["kind"] for s in r["steps"]] == [g["kind"] for g in good] and r["unrecognised"] == 0

    def case_unknown_kind(self):
        r = read(self.root, line(kind="teleport"))
        return r["steps"] == [] and r["unrecognised"] == 1 and r["reasons"] == {"unknown-kind": 1}

    def case_missing_field(self):
        r = read(self.root, line(kind="tool") + "\n" + line(kind="commit", repo="a", sha="abcdef1"))
        return r["steps"] == [] and r["unrecognised"] == 2 and r["reasons"] == {"bad-name": 1, "bad-subject": 1}

    def case_four_kib_line(self):
        long_line = line(text="x" * 4200)
        near = line(text="y" * 3900)  # still a valid line (3900 characters of text are over TEXT_MAX: refused by the door, not by the cap)
        ok_line = line(text="z" * 100)
        r = read(self.root, "\n".join((long_line, near, ok_line)))
        return r["too_long"] == 1 and len(r["steps"]) == 1 and "z" * 100 in r["steps"][0]["text"] and "x" * 50 not in json.dumps(r)

    def case_cut_first_line(self):
        filler = line(text="f" * 200) + "\n"
        raw = (filler * (events.TAIL_MAX // len(filler) + 3)).encode() + (line(text="the end") + "\n").encode()
        r = read(self.root, raw)
        return r["steps_cut"] is True and r["unrecognised"] == 0 and r["steps"][-1]["text"] == "the end"

    def case_future(self):
        r = read(self.root, line(at="2026-10-25T23:59:59", text="later") + "\n" + line(at="2026-10-25T20:42:00", text="soon"))
        return r["future"] == 1 and [s["text"] for s in r["steps"]] == ["soon"]

    def case_fixture_stream(self):
        expect = json.loads((FIX / "events.v1.expect.json").read_text(encoding="utf-8"))
        rest = (FIX / "events.v1.jsonl").read_bytes().split(b"\n", 1)[1]  # the first line is cut: a tail read would have dropped it
        p = events.parse_lines(rest, NOW)
        return (p["lines"] + expect["dropped_first_partial_line"], p["valid"], p["rejected"], p["reasons"], p["future"]) == \
            (expect["lines"], expect["valid"], expect["rejected"], expect["reasons"], expect["future"])

    def case_text_over_limit(self):
        r = read(self.root, line(text="t" * 301) + "\n" + line(text="t" * 300))
        return r["reasons"] == {"bad-text": 1} and len(r["steps"]) == 1

    def case_extra_key_dropped(self):
        r = read(self.root, line(secret_extra="LEAKME", nested={"a": 1}))
        return len(r["steps"]) == 1 and "LEAKME" not in json.dumps(r) and set(r["steps"][0]) == {"at", "kind", "art", "text"}

    def case_impossible_date(self):
        r = read(self.root, line(at="2026-13-45T25:61:61") + "\n" + line(at="2026-02-30T10:00:00"))
        return r["steps"] == [] and r["reasons"] == {"bad-time": 2}

    CASES = ("each_kind_valid", "unknown_kind", "missing_field", "four_kib_line", "cut_first_line", "future", "fixture_stream", "text_over_limit",
             "extra_key_dropped", "impossible_date")

    def test_ten_of_ten(self):
        passed = []
        for name in self.CASES:
            with self.subTest(case=name):
                ok = getattr(self, "case_" + name)()
                self.assertTrue(ok, name)
                passed.append(name)
        self.assertEqual(len(self.CASES), 10)
        self.assertEqual(len(passed), 10, "10 of 10 schema cases")


class TestReader(unittest.TestCase):
    def setUp(self):
        self.root = make_root(self, ("running", "t"))
        self.baits = Baits()
        self.path = os.path.join(self.root, "tasks/running/t/events.jsonl")

    def test_fixture_through_the_file_is_redacted_and_leaks_no_bait(self):
        shutil_copy = (FIX / "events.v1.jsonl").read_bytes()
        self.assertTrue(self.baits.leaks(shutil_copy.decode()), "the case where it must be there: the raw stream holds baits")
        r = read(self.root, shutil_copy)
        self.assertEqual(self.baits.leaks(json.dumps(r)), [])
        self.assertEqual(self.baits.leaks(json.dumps(r, ensure_ascii=True)), [])
        self.assertEqual(r["observed"], ["start", "end", "tool", "commit", "test"])
        self.assertEqual(r["not_observed"], [])
        self.assertEqual(r["gates"], {"T1": {"result": "pass", "count": "12 of 12"}})

    def test_every_text_field_is_redacted_gate_count_and_tool_path_too(self):
        phone = self.baits.values["phone number"]
        mail = self.baits.values["email"]
        raw = "\n".join((line(kind="gate", gate="T2", result="fail", count=phone), line(kind="tool", name="Edit", path=mail + "/x.py"),
                        line(kind="commit", repo="alder", sha="abc1234", subject="mail " + mail)))
        r = read(self.root, raw)
        self.assertEqual(len(r["steps"]), 3)
        self.assertEqual(self.baits.leaks(json.dumps(r)), [])
        self.assertIn("[email]", json.dumps(r))

    def test_redact_before_cut_a_secret_at_the_cut_position_leaves_no_stump(self):
        key = self.baits.values["long key"]
        prefix = "alder abc1234 "  # the commit step text is "<repo> <sha> <subject>": 14 characters before the subject
        subject = " " * (events.TEXT_MAX - 31 - len(prefix) + 1 - 1) + key[:45]  # the key starts 31 characters before the cut of the whole text
        self.assertEqual(len(subject), 300)
        r = read(self.root, line(kind="commit", repo="alder", sha="abc1234", subject=subject))
        self.assertEqual(len(r["steps"]), 1)
        self.assertEqual(self.baits.leaks(json.dumps(r)), [])
        self.assertIn("[key]", r["steps"][0]["text"], "the case where it must happen: the key is there and was replaced")

    def test_newest_two_hundred_steps_and_cut_flag(self):
        raw = "\n".join(line(at="2026-10-25T20:%02d:%02d" % (i // 60, i % 60), text="n%d" % i) for i in range(230))
        r = read(self.root, raw)
        self.assertEqual(len(r["steps"]), events.STEPS_MAX)
        self.assertEqual(r["steps"][0]["text"], "n30")
        self.assertEqual(r["steps"][-1]["text"], "n229")
        self.assertTrue(r["steps_cut"])
        self.assertFalse(read(self.root, line())["steps_cut"])

    def test_art_of_a_tool_is_by_name(self):
        raw = "\n".join(line(kind="tool", name=n) for n in ("Read", "Grep", "Edit", "MultiEdit", "Bash", "mcp__x"))
        self.assertEqual([s["art"] for s in read(self.root, raw)["steps"]], ["read", "read", "write", "write", "tool", "tool"])

    def test_gate_lines_beyond_the_shown_steps_still_count(self):
        raw = line(kind="gate", gate="T3", result="pass", count="1 of 1") + "\n" + "\n".join(line(text="s%d" % i) for i in range(210))
        r = read(self.root, raw)
        self.assertNotIn("gate", [s["kind"] for s in r["steps"]])
        self.assertEqual(r["gates"]["T3"]["result"], "pass")

    def test_not_observed_says_what_is_missing(self):
        r = read(self.root, line(kind="start") + "\n" + line(kind="commit", repo="alder", sha="abc1234", subject="s"))
        self.assertEqual((r["observed"], r["not_observed"]), (["start", "commit"], ["tool", "test"]))

    def test_no_future_check_without_a_collector_clock(self):
        r = read(self.root, line(at="2999-01-01T00:00:00"), now=None)
        self.assertEqual((len(r["steps"]), r["future"]), (1, 0))

    def test_no_stream_is_none(self):
        self.assertIsNone(events.read_events(os.path.join(self.root, "tasks/running/t/events.jsonl"), self.root, redact_free, NOW))

    def test_window_line_cap(self):
        raw = ("\n".join(line(text="a%d" % i) for i in range(events.WINDOW_LINES_MAX + 500))).encode()
        p = events.parse_lines(raw, NOW)
        self.assertTrue(p["window_cut"])
        self.assertEqual(p["lines"], events.WINDOW_LINES_MAX)
        self.assertEqual(p["events"][-1]["text"], "a%d" % (events.WINDOW_LINES_MAX + 499))

    def test_odd_bytes_and_shapes_never_raise(self):
        junk = [b"\xff\xfe\x00\x01", b"[" * 5000, b'{"v":1,"at":' + b"9" * 3000 + b"}", b"null", b"[]", b'"str"', b"1e999999", b"\x00" * 100, b"{", b"NaN",
                b'{"v":NaN}', b"\r", b'{"v":1,"at":"2026-10-25T20:30:00","kind":"step","agent":"codex","src":"cli","text":"\\ud800"}']
        r = read(self.root, b"\n".join(junk))
        self.assertIsNotNone(r)
        self.assertEqual(r["unrecognised"] + len(r["steps"]), r["lines"] - 0 if r["lines"] else 0)
        json.dumps(r, ensure_ascii=True)  # whatever came in, the result can be written out

    # ---- links, FIFOs, huge files
    def test_link_to_a_secret_file_is_not_followed_and_the_twin_is_read(self):
        secret = write(self.root, "elsewhere/secret.jsonl", line(text="TOPSECRETLINK") + "\n")
        os.symlink(secret, self.path)
        self.assertIsNone(events.read_events(self.path, self.root, redact_free, NOW))
        os.unlink(self.path)
        os.link(secret, self.path)  # the twin: the same bytes as a real file ARE read
        self.assertIn("TOPSECRETLINK", json.dumps(events.read_events(self.path, self.root, redact_free, NOW)))

    def test_link_in_the_middle_of_the_path_is_not_followed(self):
        write(self.root, "other/running/t/events.jsonl", line(text="MIDDLELINK") + "\n")
        os.rename(os.path.join(self.root, "tasks/running"), os.path.join(self.root, "tasks/running.bak"))
        os.symlink(os.path.join(self.root, "other/running"), os.path.join(self.root, "tasks/running"))
        self.assertIsNone(events.read_events(self.path, self.root, redact_free, NOW))

    def test_fifo_does_not_hang(self):
        os.mkfifo(self.path)
        t0 = time.monotonic()
        with deadline(5):
            self.assertIsNone(events.read_events(self.path, self.root, redact_free, NOW))
        self.assertLess(time.monotonic() - t0, 2)
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.path).st_mode))

    def test_huge_sparse_file_is_read_at_its_end_only(self):
        with open(self.path, "wb") as f:
            f.truncate(6 * 1024 ** 3)  # 6 GiB of holes
            f.seek(0, os.SEEK_END)
            f.write(b"\n" + line(text="the last line").encode() + b"\n")
        t0 = time.monotonic()
        r = events.read_events(self.path, self.root, redact_free, NOW)
        self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual(r["steps"][-1]["text"], "the last line")
        self.assertTrue(r["steps_cut"])
        self.assertEqual(r["unrecognised"], 0, "the window held a cut line of NUL bytes: dropped with the first line, not counted")


class TestLinear(unittest.TestCase):
    def test_time_grows_with_the_input_not_faster(self):
        def run(n):
            good = ("\n".join(line(text="step %d" % i) for i in range(n))).encode()
            bad = (b"x" * 40 + b"\n") * n
            t0 = time.perf_counter()
            events.parse_lines(good + b"\n" + bad, NOW)
            return time.perf_counter() - t0
        for attempt in range(2):
            small, big = min(run(300) for _ in range(3)), min(run(2400) for _ in range(3))
            ratio = big / max(small, 1e-6)
            if ratio < 16:  # 8 times the lines: linear is about 8; quadratic would be 64
                break
        self.assertLess(ratio, 16, "ratio %.1f for 8x input" % ratio)


if __name__ == "__main__":
    unittest.main()

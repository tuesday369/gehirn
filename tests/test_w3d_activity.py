# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the work answer (nr75-web3d, strand S-C): the diff parser, the gates, the answer, the route, links, baits, the size caps.

WHAT: pins `gehirn.activity`: `parse_diff` / `read_diff` (unified diffs, redacted WHOLE before parsing, 64 KiB cap = withheld, never cut),
      `read_gate_file` / `merge_gates` (exact branch name, strength of the proof), `work_json` (shape of tests/fixtures/work.v1.json, point ids
      only, no link followed, bytes safe in any context) and the real route behind the login.
WHY SO: the diff is where secrets live (a key in a config, a token in a test). Every "no bait in the answer" check has its twin in which the bait
        is in the raw file; every "link not followed" check has a twin in which the same bytes as a real file are read.
USAGE:  python3 -m unittest tests.test_w3d_activity -v
PITFALLS: the 6 baits come from tests/fixtures/w3d-baits.json; the leak check also looks at 24-character windows of the long ones.
"""
import json
import os
import time
import unittest

from gehirn import activity, events
from gehirn.redact import redact_free
from tests.support_server import Environment
from tests.support_w3d import FIX, Baits, deadline, make_root, point_id, snapshot, write

GIT_DIFF = """diff --git a/gehirn/cache.py b/gehirn/cache.py
index 1111111..2222222 100644
--- a/gehirn/cache.py
+++ b/gehirn/cache.py
@@ -10,4 +10,8 @@ def expire
 def expire(entries, now):
-    return entries
+    limit = now - 3600
+    return [e for e in entries if e.at >= limit]
 
"""


def parse(text):
    return activity.parse_diff(text, redact_free)


class TestDiffParser(unittest.TestCase):
    def test_git_diff_hunk_lines_and_counts(self):
        diff, files = parse(GIT_DIFF)
        self.assertEqual(files, [{"path": "gehirn/cache.py", "add": 2, "del": 1}])
        hunk = diff["files"][0]["hunks"][0]
        self.assertEqual((hunk["old"], hunk["new"]), ([10, 4], [10, 8]))
        self.assertEqual([l[0] for l in hunk["lines"]], [" ", "-", "+", "+", " "])
        self.assertEqual(hunk["lines"][2], ["+", "    limit = now - 3600"])
        self.assertEqual((diff["cut"], diff["unrecognised_lines"]), (False, 0))

    def test_counts_decide_where_a_hunk_ends_so_dashes_in_the_body_are_not_headers(self):
        text = "--- a/x.sql\n+++ b/x.sql\n@@ -1,3 +1,2 @@\n-- comment line\n--- another removed line\n+++ an added line\n keep\n--- a/y.txt\n+++ b/y.txt\n@@ -1 +1 @@\n-a\n+b\n"
        diff, files = parse(text)
        self.assertEqual([(f["path"], f["add"], f["del"]) for f in files], [("x.sql", 1, 2), ("y.txt", 1, 1)])
        self.assertEqual(diff["unrecognised_lines"], 0)

    def test_new_file_deleted_file_binary_rename_no_newline_marker_crlf(self):
        text = ("diff --git a/new.txt b/new.txt\nnew file mode 100644\n--- /dev/null\n+++ b/new.txt\n@@ -0,0 +1,2 @@\n+one\r\n+two\n\\ No newline at end of file\n"
                "diff --git a/old.txt b/old.txt\ndeleted file mode 100644\n--- a/old.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n"
                "diff --git a/img.png b/img.png\nBinary files a/img.png and b/img.png differ\n"
                "diff --git a/r1.txt b/r2.txt\nsimilarity index 100%\nrename from r1.txt\nrename to r2.txt\n")
        diff, files = parse(text)
        self.assertEqual([(f["path"], f["add"], f["del"]) for f in files], [("new.txt", 2, 0), ("old.txt", 0, 1), ("img.png", 0, 0), ("r2.txt", 0, 0)])
        self.assertTrue(diff["files"][2]["binary"])
        self.assertEqual(diff["files"][0]["hunks"][0]["lines"][0], ["+", "one"])
        self.assertEqual(diff["unrecognised_lines"], 0)

    def test_an_empty_line_inside_a_hunk_is_context(self):
        diff, files = parse("--- a/x\n+++ b/x\n@@ -1,3 +1,3 @@\n a\n\n-b\n+c\n")
        self.assertEqual(diff["files"][0]["hunks"][0]["lines"], [[" ", "a"], [" ", ""], ["-", "b"], ["+", "c"]])

    def test_garbage_is_counted_not_shown(self):
        diff, files = parse("hello world\nthis is not a diff\n@@ nonsense @@\n")
        self.assertEqual((diff["unrecognised_lines"], files), (3, []))
        self.assertNotIn("hello", json.dumps(diff))

    def test_hunk_that_promises_more_than_the_file_holds_ends_cleanly(self):
        diff, files = parse("--- a/x\n+++ b/x\n@@ -1,50 +1,50 @@\n a\n+b\n")
        self.assertEqual(files, [{"path": "x", "add": 1, "del": 0}])

    def test_huge_numbers_and_many_files_are_bounded(self):
        diff, _f = parse("--- a/x\n+++ b/x\n@@ -999999999,999999999 +1,1 @@\n a\n")
        self.assertEqual(diff["files"][0]["hunks"][0]["old"], [999999999, 999999999])
        many = "".join("--- a/f%d\n+++ b/f%d\n@@ -1 +1 @@\n-a\n+b\n" % (i, i) for i in range(activity.DIFF_FILES_MAX + 10))
        diff, files = parse(many)
        self.assertEqual((len(files), len(diff["files"]), diff["cut"]), (activity.DIFF_FILES_MAX, activity.DIFF_FILES_MAX, True))
        body = "--- a/x\n+++ b/x\n@@ -1,%d +1,%d @@\n" % (activity.DIFF_LINES_MAX + 50, activity.DIFF_LINES_MAX + 50) + " l\n" * (activity.DIFF_LINES_MAX + 50)
        diff, _f = parse(body)
        self.assertEqual(sum(len(h["lines"]) for f in diff["files"] for h in f["hunks"]), activity.DIFF_LINES_MAX)
        self.assertTrue(diff["cut"])

    def test_thousands_of_tiny_hunks_are_bounded_but_still_counted(self):
        body = "--- a/x\n+++ b/x\n" + "".join("@@ -%d +%d @@\n-a\n+b\n" % (i, i) for i in range(1, 2 * activity.DIFF_HUNKS_MAX + 1))
        diff, files = parse(body)
        self.assertEqual(sum(len(f["hunks"]) for f in diff["files"]), activity.DIFF_HUNKS_MAX)
        self.assertEqual((files[0]["add"], files[0]["del"]), (2 * activity.DIFF_HUNKS_MAX, 2 * activity.DIFF_HUNKS_MAX), "the counts stay exact")
        self.assertTrue(diff["cut"])

    def test_a_long_line_is_replaced_whole_and_a_shown_line_is_clipped(self):
        long_line = "+" + "A" * 4500
        diff, _f = parse("--- a/x\n+++ b/x\n@@ -0,0 +1,2 @@\n" + long_line + "\n+" + "b" * 500 + "\n")
        lines = diff["files"][0]["hunks"][0]["lines"]
        self.assertEqual(lines[0], ["+", "(too long)"])
        self.assertEqual(len(lines[1][1]), activity.DIFF_LINE_SHOW)
        self.assertTrue(lines[1][1].endswith("…"))


def diff_with_all_baits(baits):
    """A diff that holds all six baits: in the file name, the hunk header, added lines, a context line, and split over two lines."""
    b = baits.values
    lines = ["+key = %s" % b["api key"], "+# ask %s" % b["email"], "+call %s" % b["phone number"], "+at %s" % b["coordinates"],
             "+id = %s" % b["long key"], "+%s" % b["marker word"], "+Password:", "+" + "demo-value-Hq7Zt2Lm", " context %s" % b["email"]]
    return "diff --git a/%s b/%s\n--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,%d @@ %s\n context\n%s\n" % (b["email"], b["email"], len(lines) + 1, b["api key"], "\n".join(lines))


class TestDiffBaits(unittest.TestCase):
    def setUp(self):
        self.baits = Baits()

    def test_all_six_baits_are_in_the_raw_diff_and_none_is_in_the_parsed_one(self):
        raw = diff_with_all_baits(self.baits)
        self.assertEqual(len({p for p in self.baits.leaks(raw)}) > 0, True, "the case where they must be there")
        for b in self.baits.items:
            self.assertTrue(any(f in raw for f in b["fragments"]), b["name"])
        diff, files = parse(raw)
        out = json.dumps([diff, files])
        self.assertEqual(self.baits.leaks(out), [], "6 of 6 bait kinds hidden in the diff")
        self.assertGreater(len(diff["files"][0]["hunks"][0]["lines"]), 5)

    def test_a_secret_split_over_two_lines_is_hidden_because_the_whole_text_is_redacted(self):
        diff, _f = parse("--- a/x\n+++ b/x\n@@ -0,0 +1,2 @@\n+Password:\n+demo-value-Hq7Zt2Lm\n")
        self.assertNotIn("Hq7Zt2Lm", json.dumps(diff))

    def test_a_key_across_the_clip_position_leaves_no_stump(self):
        key = self.baits.values["long key"]
        line = "+" + " " * (activity.DIFF_LINE_SHOW - 31) + key[:60]
        diff, _f = parse("--- a/x\n+++ b/x\n@@ -0,0 +1,1 @@\n" + line + "\n")
        shown = diff["files"][0]["hunks"][0]["lines"][0][1]
        self.assertIn("[key]", shown, "the case where it must happen: the key was there and was replaced")
        self.assertEqual(self.baits.leaks(json.dumps(diff)), [])

    def test_a_hidden_table_keeps_its_lines_in_the_hunk_and_leaks_nothing(self):
        text = ("--- a/notes.md\n+++ b/notes.md\n@@ -1,3 +1,5 @@\n | Name | Token |\n+| build | demo-value-Hq7Zt2Lm |\n+| other | row |\n-| old | gone |\n+plain added line\n context line\n")
        diff, files = parse(text)
        lines = diff["files"][0]["hunks"][0]["lines"]
        self.assertEqual(diff["unrecognised_lines"], 0)
        self.assertEqual([l[0] for l in lines], [" ", "+", "+", "-", "+", " "])
        self.assertEqual(lines[1][1], "[table hidden]")
        self.assertEqual(lines[4], ["+", "plain added line"], "the lines after the table are still read")
        self.assertEqual((files[0]["add"], files[0]["del"]), (3, 1))
        self.assertEqual(self.baits.leaks(json.dumps(diff)), [])
        self.assertNotIn("Hq7Zt2Lm", json.dumps(diff))

    def test_family_and_location_words_in_a_path_are_hidden(self):
        diff, files = parse("--- a/daughter/notes.txt\n+++ b/daughter/notes.txt\n@@ -1 +1 @@\n-a\n+b\n")
        self.assertNotIn("daughter", json.dumps([diff, files]))


class TestReadDiff(unittest.TestCase):
    def setUp(self):
        self.root = make_root(self, ("running", "t"))
        self.folder = os.path.join(self.root, "tasks/running/t")
        self.path = os.path.join(self.folder, "CHANGES.diff")

    def test_over_64_kib_is_withheld_whole_and_exactly_64_kib_is_read(self):
        head = "--- a/x\n+++ b/x\n@@ -0,0 +1,1 @@\n+MARKER_TEXT\n"
        exact = head + "#" * (activity.DIFF_MAX - len(head) - 1) + "\n"
        self.assertEqual(len(exact), activity.DIFF_MAX)
        write(self.root, "tasks/running/t/CHANGES.diff", exact.encode())
        diff, files = activity.read_diff(self.folder, self.root, redact_free)
        self.assertFalse(diff["cut"])
        self.assertIn("MARKER_TEXT", json.dumps(diff))
        write(self.root, "tasks/running/t/CHANGES.diff", (exact + "x").encode())
        diff, files = activity.read_diff(self.folder, self.root, redact_free)
        self.assertEqual((diff, files), ({"cut": True, "unrecognised_lines": 0, "files": []}, []))

    def test_link_is_not_followed_and_the_twin_is_read(self):
        secret = write(self.root, "elsewhere/secret.diff", b"--- a/x\n+++ b/x\n@@ -0,0 +1,1 @@\n+SECRET_LINK_TEXT\n")
        os.symlink(secret, self.path)
        self.assertEqual(activity.read_diff(self.folder, self.root, redact_free), (None, []))
        os.unlink(self.path)
        os.link(secret, self.path)
        self.assertIn("SECRET_LINK_TEXT", json.dumps(activity.read_diff(self.folder, self.root, redact_free)))

    def test_fifo_does_not_hang(self):
        os.mkfifo(self.path)
        t0 = time.monotonic()
        with deadline(5):
            self.assertEqual(activity.read_diff(self.folder, self.root, redact_free), (None, []))
        self.assertLess(time.monotonic() - t0, 2)

    def test_64_kib_of_diff_is_redacted_in_reasonable_time_and_linearly(self):
        def run(lines):
            text = "--- a/x\n+++ b/x\n@@ -0,0 +1,%d @@\n" % lines + "".join("+value_%d = ____----____ aaaaaaaaaaaaaaaa | b\n" % i for i in range(lines))
            t0 = time.perf_counter()
            activity.parse_diff(text, redact_free)
            return time.perf_counter() - t0, len(text)
        small, n_small = run(200)
        big, n_big = run(1350)
        self.assertLess(n_big, activity.DIFF_MAX + 1)
        self.assertLess(big, 4.0, "the largest allowed diff takes %.2f s" % big)
        self.assertLess(big / max(small, 1e-6), 7 * 4, "7x input in %.1fx time" % (big / max(small, 1e-6)))


class TestGates(unittest.TestCase):
    def setUp(self):
        self.root = make_root(self, ("running", "alder"), ("running", "alder-main"))

    def gate_file(self, name, branch=None, gates=None):
        doc = {"branch": branch or "build/" + name, "checked": "2026-10-25 20:00:00", "gates": gates if gates is not None else [
            {"id": "T1", "name": "merge-ready", "result": "pass"},
            {"id": "T4", "name": "suite", "result": "pass", "count": "12 of 12", "red_probe": "seen red"},
            {"id": "T5", "name": "second review", "result": "pass", "count": "5 of 5", "red_probe": "not shown"},
            {"id": "T2", "name": "review", "result": "fail", "count": "1 of 3", "red_probe": "seen"}]}
        write(self.root, "gates/gates-%s.json" % doc["branch"].replace("/", "-"), json.dumps(doc).encode())

    def test_proof_words(self):
        # review S-C-SEC A1: only the two exact words count as proven; "seen nothing" or "seen-not" is no red probe
        self.assertEqual([activity.proof_of(x) for x in ("seen red", "seen", "SEEN", "Seen  Red", "not shown", "not-shown", "Not  Shown", "", None, 5, "unseen",
                                                          "seen-not", "seen nothing", "Seen? no", "seen red not")],
                         ["proven", "proven", "proven", "proven", "reported", "reported", "reported", "unknown", "unknown", "unknown", "unknown",
                          "unknown", "unknown", "unknown", "unknown"])

    def test_file_items_carry_the_strength_of_their_proof(self):
        self.gate_file("alder")
        got = activity.read_gate_file(self.root, "alder", redact_free)
        self.assertEqual({g: (i["result"], i["count"], i["proof"]) for g, i in got.items()},
                         {"T1": ("pass", None, "unknown"), "T4": ("pass", "12 of 12", "proven"), "T5": ("pass", "5 of 5", "reported"), "T2": ("fail", "1 of 3", "proven")})

    def test_exact_branch_name_only_alder_is_not_alder_main(self):
        self.gate_file("alder-main")
        self.assertEqual(activity.read_gate_file(self.root, "alder", redact_free), {}, "a prefix is no match")
        self.assertNotEqual(activity.read_gate_file(self.root, "alder-main", redact_free), {}, "the case where it must match")
        doc = {"branch": "build/alder-main", "gates": [{"id": "T1", "result": "pass"}]}
        write(self.root, "gates/gates-build-alder.json", json.dumps(doc).encode())  # the file of alder, claiming the branch of alder-main
        self.assertEqual(activity.read_gate_file(self.root, "alder", redact_free), {})
        doc["branch"] = "build/alder"  # the twin: the same file with the right branch IS read
        write(self.root, "gates/gates-build-alder.json", json.dumps(doc).encode())
        self.assertEqual(list(activity.read_gate_file(self.root, "alder", redact_free)), ["T1"])
        write(self.root, "gates/gates-build-alder.json", json.dumps(dict(doc, branch="build/alder-main")).encode())
        snap, ids = snapshot(("running", "alder"), ("running", "alder-main"))
        self.assertIsNone(json.loads(activity.work_json(self.root, snap, ids["alder"], redact_free))["gates"])
        self.assertIsNotNone(json.loads(activity.work_json(self.root, snap, ids["alder-main"], redact_free))["gates"])

    def test_bad_files_give_no_ring_and_never_raise(self):
        path = os.path.join(self.root, "gates/gates-build-alder.json")
        for raw in (b"not json", b"[]", b'{"branch":"build/alder"}', b'{"branch":"build/alder","gates":"x"}', b"[" * 5000, b"\xff\xfe", b'{"branch":1,"gates":[]}',
                    b'{"branch":"build/alder","gates":[1,"x",null,{"id":"T9","result":"pass"},{"id":"T1","result":"maybe"}]}'):
            write(self.root, "gates/gates-build-alder.json", raw)
            self.assertEqual(activity.read_gate_file(self.root, "alder", redact_free), {}, raw[:20])
        write(self.root, "gates/gates-build-alder.json", b"{" + b" " * (activity.GATE_FILE_MAX + 5) + b"}")
        self.assertEqual(activity.read_gate_file(self.root, "alder", redact_free), {})

    def test_link_not_followed_and_twin_is_read(self):
        self.gate_file("alder-main")
        target = os.path.join(self.root, "gates/gates-build-alder-main.json")
        os.rename(target, os.path.join(self.root, "elsewhere.json"))
        os.symlink(os.path.join(self.root, "elsewhere.json"), target)
        self.assertEqual(activity.read_gate_file(self.root, "alder-main", redact_free), {})
        os.unlink(target)
        os.link(os.path.join(self.root, "elsewhere.json"), target)
        self.assertNotEqual(activity.read_gate_file(self.root, "alder-main", redact_free), {})

    def test_fifo_in_place_of_the_gate_file_does_not_hang(self):
        os.makedirs(os.path.join(self.root, "gates"))
        os.mkfifo(os.path.join(self.root, "gates/gates-build-alder.json"))
        with deadline(5):
            self.assertEqual(activity.read_gate_file(self.root, "alder", redact_free), {})

    def test_count_text_is_redacted(self):
        phone = Baits().values["phone number"]
        self.gate_file("alder", gates=[{"id": "T1", "result": "pass", "count": phone}])
        self.assertEqual(Baits().leaks(json.dumps(activity.read_gate_file(self.root, "alder", redact_free))), [])

    def test_merge_file_wins_when_known_stream_fills_the_rest_nothing_is_guessed(self):
        file_items = {"T4": activity.gate_item("T4", "pass", "12 of 12", "proven"), "T2": activity.gate_item("T2", "unknown")}
        stream = {"T1": activity.gate_item("T1", "pass", "3 of 3"), "T4": activity.gate_item("T4", "fail", "1 of 9"), "T2": activity.gate_item("T2", "fail", "1 of 3")}
        got = activity.merge_gates("alder", file_items, stream)
        self.assertEqual(got["branch"], "build/alder")
        self.assertEqual([(i["gate"], i["result"], i["proof"]) for i in got["items"]],
                         [("T1", "pass", "unknown"), ("T2", "fail", "unknown"), ("T3", "unknown", "unknown"), ("T4", "pass", "proven"),
                          ("T5", "unknown", "unknown"), ("T6", "unknown", "unknown")])
        self.assertIsNone(activity.merge_gates("alder", {}, {}))
        self.assertIsNone(activity.merge_gates("alder", {}, {})["branch"] if activity.merge_gates("alder", {}, stream) is None else None)
        self.assertIsNone(activity.merge_gates("alder", {}, stream)["branch"])


class TestWorkAnswer(unittest.TestCase):
    def setUp(self):
        self.baits = Baits()
        self.root = make_root(self, ("running", "alder-cache-tests"), ("done", "old-task"))
        self.snap, self.ids = snapshot(("running", "alder-cache-tests", 1), ("done", "old-task", None))
        self.pid = self.ids["alder-cache-tests"]
        self.fixture = json.loads((FIX / "work.v1.json").read_text(encoding="utf-8"))

    def answer(self, pid=None, snap=None):
        body = activity.work_json(self.root, snap or self.snap, pid or self.pid, redact_free)
        return None if body is None else json.loads(body)

    def fill(self):
        write(self.root, "tasks/running/alder-cache-tests/events.jsonl", (FIX / "events.v1.jsonl").read_bytes().split(b"\n", 1)[1])
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", GIT_DIFF.encode())
        write(self.root, "gates/gates-build-alder-cache-tests.json", json.dumps({"branch": "build/alder-cache-tests", "checked": "x", "gates": [
            {"id": "T4", "result": "pass", "count": "12 of 12", "red_probe": "seen"}]}).encode())

    def test_empty_task_gives_an_honest_empty_answer(self):
        a = self.answer()
        self.assertEqual((a["steps"], a["files"], a["diff"], a["gates"], a["has_stream"], a["agent"]), ([], [], None, None, False, None))
        self.assertEqual(a["not_observed"], ["tool", "commit", "test"])
        self.assertEqual((a["id"], a["name"], a["l"], a["la"], a["stand"]), (self.pid, "alder-cache-tests", "fresh", 1, "2026-10-25T20:38:00"))

    def test_shape_matches_the_fixture_at_every_level(self):
        self.fill()
        a = self.answer()
        fx = self.fixture
        self.assertEqual(set(fx) - {"note"}, set(a) - {"steps_too_long", "steps_future", "has_stream"})
        self.assertEqual(set(fx["steps"][0]), set(a["steps"][0]))
        self.assertEqual(set(fx["files"][0]), set(a["files"][0]))
        self.assertEqual(set(fx["diff"]), set(a["diff"]))
        self.assertEqual(set(fx["diff"]["files"][0]), set(a["diff"]["files"][0]))
        self.assertEqual(set(fx["diff"]["files"][0]["hunks"][0]), set(a["diff"]["files"][0]["hunks"][0]))
        self.assertEqual(fx["diff"]["files"][0]["hunks"][0], a["diff"]["files"][0]["hunks"][0])  # the same diff as the fixture's
        self.assertEqual([f["path"] for f in fx["files"]], [f["path"] for f in a["files"]])  # the fixture's +6 -2 are invented; ours count the real lines
        self.assertEqual(set(fx["gates"]), set(a["gates"]))
        self.assertEqual(set(fx["gates"]["items"][0]), set(a["gates"]["items"][0]))
        self.assertEqual([g["gate"] for g in a["gates"]["items"]], [g["gate"] for g in fx["gates"]["items"]])
        self.assertEqual(a["gates"]["items"][3], fx["gates"]["items"][3])  # T4: pass, 12 of 12, proven
        self.assertEqual({k: v for k, v in a["gates"]["items"][0].items() if k != "proof"}, {k: v for k, v in fx["gates"]["items"][0].items() if k != "proof"})  # T1: from the stream; its proof is unknown, the fixture's invented "reported" cannot come from a gate line
        self.assertEqual((a["agent"], a["observed"], a["not_observed"]), (fx["agent"], fx["observed"], fx["not_observed"]))

    def test_six_of_six_baits_in_stream_and_diff_are_hidden_in_the_whole_answer(self):
        self.fill()
        raw_diff = diff_with_all_baits(self.baits)
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", raw_diff.encode())
        body = activity.work_json(self.root, self.snap, self.pid, redact_free)
        self.assertGreater(len(self.baits.leaks(raw_diff + (FIX / "events.v1.jsonl").read_text())), 6, "the case where they must be there")
        self.assertEqual(self.baits.leaks(body), [])
        raw_all = raw_diff + (FIX / "events.v1.jsonl").read_text()
        shown = 0
        for bait in self.baits.items:  # "6 of 6": each kind is in the raw files and in none of the answer
            self.assertTrue(any(f in raw_all for f in bait["fragments"]), bait["name"])
            self.assertFalse(any(f in body.decode() for f in bait["fragments"]), bait["name"])
            shown += 1
        self.assertEqual(shown, 6)
        a = json.loads(body)
        self.assertGreater(len(a["steps"]), 10)
        self.assertGreater(len(a["diff"]["files"][0]["hunks"][0]["lines"]), 5)

    def test_a_bait_in_the_task_name_is_hidden(self):
        email = self.baits.values["email"].replace("@", "")  # a name may hold only letters, digits, . _ -
        for name in ("daughter-notes", "token-" + "a" * 5):
            snap, ids = snapshot(("running", name))
            os.makedirs(os.path.join(self.root, "tasks/running", name))
            self.assertNotIn("daughter", activity.work_json(self.root, snap, ids[name], redact_free).decode())

    def test_only_a_task_point_of_the_snapshot_gives_an_answer(self):
        snap = dict(self.snap, punkte=dict(self.snap["punkte"]))
        snap["punkte"]["pab12cd34ef56"] = {"id": "pab12cd34ef56", "sorte": "p", "name": "alder-cache-tests", "zustand": "running"}
        bad = ["../../etc/hostname", "running/alder-cache-tests", "tasks/running/alder-cache-tests", self.pid + "/..", self.pid + "\n", self.pid[:-1], self.pid.upper(),
               "x" + self.pid[1:], "", None, 5, b"a", "pab12cd34ef56", "a" + "0" * 12, self.pid + "\x00", "a/../" + self.pid[1:], "..", ".", "%2e%2e/%2e%2e"]
        for pid in bad:
            self.assertIsNone(activity.work_json(self.root, snap, pid, redact_free), repr(pid))
        self.assertIsNotNone(activity.work_json(self.root, snap, self.pid, redact_free), "the case where it must answer")

    def test_a_point_with_a_bad_state_or_name_gives_nothing(self):
        for state, name in (("../..", "x"), ("running/../done", "x"), ("elsewhere", "x"), ("running", "../x"), ("running", "a/b"), ("running", ".hidden"), ("running", ""),
                            ("running", "x" * 101), ("running", "a\x00b"), ("running", None), (None, "x")):
            snap = {"stand": "2026-10-25 20:38:00", "punkte": {"a123456789abc": {"sorte": "a", "name": name, "zustand": state}}}
            self.assertIsNone(activity.work_json(self.root, snap, "a123456789abc", redact_free), (state, name))

    def test_task_folder_that_is_a_link_is_not_followed(self):
        write(self.root, "other/linked/events.jsonl", (json.dumps({"v": 1, "at": "2026-10-25T20:30:00", "kind": "step", "agent": "codex", "src": "cli", "text": "LINKED_TASK_TEXT"}) + "\n").encode())
        write(self.root, "other/linked/CHANGES.diff", b"--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+LINKED_TASK_DIFF\n")
        snap, ids = snapshot(("running", "linked"))
        os.symlink(os.path.join(self.root, "other/linked"), os.path.join(self.root, "tasks/running/linked"))
        body = activity.work_json(self.root, snap, ids["linked"], redact_free).decode()
        self.assertNotIn("LINKED_TASK", body)
        self.assertEqual(json.loads(body)["steps"], [])

    def test_state_folder_that_is_a_link_is_not_followed(self):
        os.makedirs(os.path.join(self.root, "other/x"))
        write(self.root, "other/x/events.jsonl", (json.dumps({"v": 1, "at": "2026-10-25T20:30:00", "kind": "step", "agent": "codex", "src": "cli", "text": "LINKED_STATE_TEXT"}) + "\n").encode())
        os.symlink(os.path.join(self.root, "other"), os.path.join(self.root, "tasks/ready"))
        snap, ids = snapshot(("ready", "x"))
        self.assertNotIn("LINKED_STATE_TEXT", activity.work_json(self.root, snap, ids["x"], redact_free).decode())

    def test_bytes_are_safe_in_any_context(self):
        payload = "<img src=x onerror=alert(1)></script><!-- & &amp;  "
        write(self.root, "tasks/running/alder-cache-tests/events.jsonl", (json.dumps({"v": 1, "at": "2026-10-25T20:30:00", "kind": "step", "agent": "codex", "src": "cli", "text": payload}) + "\n").encode())
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", ("--- a/<b>.py\n+++ b/<b>.py\n@@ -0,0 +1,1 @@\n+" + payload + "\n").encode())
        body = activity.work_json(self.root, self.snap, self.pid, redact_free)
        for ch in (b"<", b">", b"&"):
            self.assertNotIn(ch, body)
        body.decode("ascii")
        self.assertIn("onerror=alert(1)", json.loads(body)["steps"][0]["text"], "the text itself is data and stays readable")

    def test_answer_size_is_bounded_even_with_everything_at_the_cap(self):
        write(self.root, "tasks/running/alder-cache-tests/events.jsonl",
              ("\n".join(json.dumps({"v": 1, "at": "2026-10-25T20:30:00", "kind": "commit", "agent": "codex", "src": "git", "repo": "r" * 59, "sha": "a" * 40, "subject": "s" * 300})
                         for _ in range(900))).encode())
        body = "--- a/x\n+++ b/x\n@@ -0,0 +1,300 @@\n" + "".join("+" + "w" * 200 + "\n" for _ in range(300))
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", body.encode())
        out = activity.work_json(self.root, self.snap, self.pid, redact_free)
        self.assertLess(len(out), activity.WORK_MAX)
        self.assertEqual(len(json.loads(out)["steps"]), 200)

    def test_an_answer_over_the_cap_drops_the_diff_and_keeps_the_steps(self):
        steps = [json.dumps({"v": 1, "at": "2026-10-25T20:30:00", "kind": "step", "agent": "codex", "src": "cli", "text": "<" * 290}) for _ in range(250)]
        write(self.root, "tasks/running/alder-cache-tests/events.jsonl", "\n".join(steps).encode())
        line = "+" + "<" * (activity.DIFF_LINE_SHOW - 1)  # six bytes of JSON for each character: 64 KiB of diff grow far beyond the cap
        body = "--- a/x\n+++ b/x\n@@ -0,0 +1,270 @@\n" + "\n".join([line] * 270) + "\n"
        self.assertLess(len(body), activity.DIFF_MAX)
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", body.encode())
        out = activity.work_json(self.root, self.snap, self.pid, redact_free)
        self.assertIsNotNone(out)
        self.assertLess(len(out), activity.WORK_MAX)
        a = json.loads(out)
        self.assertEqual((a["diff"], a["files"]), ({"cut": True, "unrecognised_lines": 0, "files": []}, []))
        self.assertEqual(len(a["steps"]), 200)
        small = "--- a/x\n+++ b/x\n@@ -0,0 +1,2 @@\n+<a>\n+b\n"  # the twin: a small diff is kept
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", small.encode())
        self.assertEqual(len(json.loads(activity.work_json(self.root, self.snap, self.pid, redact_free))["diff"]["files"]), 1)

    def test_a_stream_over_the_cap_halves_the_steps_and_keeps_gates_and_diff(self):  # review S-C-SEC A2: never None/404 because of size
        face = "\U0001F600" * 300  # an astral character escapes to 12 bytes: 200 such steps alone pass WORK_MAX
        steps = [json.dumps({"v": 1, "at": "2026-10-25T20:30:00", "kind": "step", "agent": "codex", "src": "cli", "text": face}, ensure_ascii=False) for _ in range(200)]
        raw = ("\n".join(steps) + "\n").encode("utf-8")  # raw UTF-8 (4 bytes a character): all 200 lines fit the 256 KiB tail window
        self.assertLess(len(raw), events.TAIL_MAX)
        write(self.root, "tasks/running/alder-cache-tests/events.jsonl", raw)
        write(self.root, "tasks/running/alder-cache-tests/CHANGES.diff", b"--- a/x\n+++ b/x\n@@ -0,0 +1,1 @@\n+b\n")
        write(self.root, "gates/gates-build-alder-cache-tests.json", json.dumps({"branch": "build/alder-cache-tests", "checked": "2026-10-25 20:00:00", "gates": [
            {"id": "T4", "name": "suite", "result": "fail", "count": "1 of 3", "red_probe": "seen"}]}).encode())
        out = activity.work_json(self.root, self.snap, self.pid, redact_free)
        self.assertIsNotNone(out)
        self.assertLess(len(out), activity.WORK_MAX)
        a = json.loads(out)
        self.assertTrue(a["steps_cut"])
        self.assertTrue(0 < len(a["steps"]) < 200, len(a["steps"]))
        self.assertEqual([(g["gate"], g["result"]) for g in a["gates"]["items"] if g["gate"] == "T4"], [("T4", "fail")])
        self.assertEqual(len(a["diff"]["files"]), 1)

    def test_future_heartbeat_age_is_no_number(self):
        snap, ids = snapshot(("running", "alder-cache-tests", -3))
        a = self.answer(ids["alder-cache-tests"], snap)
        self.assertEqual((a["l"], a["la"]), ("none", None))


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.baits = Baits()
        self.snap, self.ids = snapshot(("running", "alder"))
        self.env = Environment([], graph=self.snap)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()
        os.makedirs(os.path.join(self.env.tmp, "tasks/running/alder"))
        write(self.env.tmp, "tasks/running/alder/events.jsonl", (FIX / "events.v1.jsonl").read_bytes().split(b"\n", 1)[1])
        write(self.env.tmp, "tasks/running/alder/CHANGES.diff", diff_with_all_baits(self.baits).encode())
        self.url = "/gehirn/work/%s.json" % self.ids["alder"]

    def test_needs_login_then_answers_json_without_baits(self):
        self.assertEqual(self.env.req("GET", self.url)[0], 401)
        status, text, headers = self.env.req("GET", self.url, cookie=self.cookie)
        self.assertEqual((status, headers["content-type"]), (200, "application/json; charset=utf-8"))
        data = json.loads(text)
        self.assertEqual(data["id"], self.ids["alder"])
        self.assertGreater(len(data["steps"]), 5)
        self.assertEqual(self.baits.leaks(text), [])

    def test_other_shapes_and_unknown_ids_are_the_plain_404(self):
        for path in ("/gehirn/work/%s.json" % ("a" + "0" * 12), "/gehirn/work/../../etc/hostname.json", "/gehirn/work/%2e%2e%2fx.json", "/gehirn/work/alder.json",
                     "/gehirn/work/running/alder.json", "/gehirn/work/%s" % self.ids["alder"], "/gehirn/work/%s.json/x" % self.ids["alder"]):
            status, text, _h = self.env.req("GET", path, cookie=self.cookie)
            self.assertEqual(status, 404, path)
            self.assertNotIn("alder", text.replace("alder.json", "")) if "alder.json" not in path else None

    def test_write_methods_are_refused(self):
        for method in ("POST", "PUT", "DELETE"):
            self.assertEqual(self.env.req(method, self.url, cookie=self.cookie)[0], 405)


if __name__ == "__main__":
    unittest.main()

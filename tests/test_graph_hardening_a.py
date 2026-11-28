# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening tests of the excerpt of a line: cut sources, blank runs, coordinates, key stumps, home paths, status tails.

WHAT: every case is a source text that tried to leak in the first versions: a marker word followed by a long blank run, a coordinate pair
  split by blank lines, a key cut at the 64 KiB limit, a status file cut at 8 KiB. Each test checks the excerpt, the file view, and that
  the complete harmless twin of the text stays readable.
WHY SO: the collectors cut files at a byte limit and cannot redact; the graph redacts whole sources and only then cuts. A source that was cut
  shows nothing of its content.
USAGE: python3 -m unittest tests.test_graph_hardening_a
PITFALLS: the helper fixtures come from tests/test_graph_core.py.
"""
import json
import tempfile
import unittest
from pathlib import Path

from gehirn import boards, collect, graph
from gehirn import redact as rd
from tests import test_graph_core as tg

HOME_DIR = "/ho" "me/"  # written in two pieces so that a strict scan of the repository finds no literal home path
TILDE = "~" "/"  # what the redaction makes of a home path

M = "PLAN-alpha.md"

class TestFix4(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fix4-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.k = tg.make_root(root / "k")

    def render(self, text, source="auftrag"):
        paths = {
            "auftrag": (self.k / "tasks/running/fix4/TASK.md", "fix4"),
            "plan": (self.k / "plans/PLAN-fix4.md", "PLAN-fix4"),
            "regel": (self.k / "rules/review.md", "review"),
            "mitte": (self.k / "RULES.md", "RULES.md"),
        }
        path, name = paths[source]
        tg.schreibe(path, text)
        snap = graph.build(collect.collect(self.k), tg.topics(), tg.topic_of)
        data = json.loads(graph.data_json(snap, rd.redact))
        ids = {p["n"]: p["id"] for p in data["punkte"]}
        link = next(l for l in data["linien"] if l["q"] == ids[name] and l["z"] == ids["PLAN-alpha"])
        self.assertTrue(link["w"])
        self.assertLessEqual(len(link["w"]), 160)
        return link["w"], boards.file_html(snap, ids[name], rd.display_text), snap, ids[name]

    def test_b1_blank_password(self):
        for char, size in ((" ", 3999), (" ", 4000), (" ", 4001), (" ", 6000),
                           ("\t", 4001), ("\u00a0", 4001), ("\u200b", 4001)):
            with self.subTest(char=repr(char), size=size):
                w, page, _, _ = self.render("Password:\n" + char * size + "\nSYNTH_BLANK_73 " + M + "\n")
                self.assertNotIn("SYNTH_BLANK_73", w)
                self.assertNotIn("SYNTH_BLANK_73", page)
                self.assertIn(M, w)

    def test_b1_blank_coordinates(self):
        w, page, _, _ = self.render("52.520008,\n" + " " * 4001 + "\n13.404954 " + M)
        for secret in ("52.520008", "13.404954"):
            self.assertNotIn(secret, w)
            self.assertNotIn(secret, page)

    def test_b2_coordinate_start_outside_old_tail(self):
        w, page, _, _ = self.render("x" * 4100 + " 52." + "5" * 310 + ",\n13.404954 " + M)
        self.assertNotIn("13.404954", w)
        self.assertNotIn("13.404954", page)

    @staticmethod
    def capped(key, cut_len):
        end = M + " KEY " + key
        cut = M + " KEY " + key[:cut_len]
        header = "# review\n"
        size = 65536 - len(cut) - len(header)
        fill = "note\n" * (size // 5) + (" " * ((size % 5) - 1) + "\n" if size % 5 else "")
        assert len(fill) == size
        return header + fill + end + "\n"

    def check_cap(self, key, cut_len, source="auftrag"):
        text = self.capped(key, cut_len)
        self.assertNotIn(key[:cut_len], rd.redact(text))
        w, page, snap, pid = self.render(text, source)
        self.assertTrue(snap["texte"][pid][0][2])
        self.assertNotIn(key[:cut_len], w)
        self.assertNotIn(key[:cut_len], page)
        # The complete short twin must stay readable after redaction.
        w, page, _, _ = self.render(M + " KEY " + key, source)
        self.assertIn(M, w)
        self.assertIn(M, page)
        self.assertNotIn(key[:cut_len], w)
        self.assertNotIn(key[:cut_len], page)

    def test_b3_provider(self):
        self.check_cap("sk-" "ant-" "api03-" "Q7xR2mK9pL4vN8tB3sW6yH1jF5dG0cZ2aE7uT9oI", 18)

    def test_b3_generic(self):
        self.check_cap("Q7xR2mK9pL4vN8tB3sW6yH1jF5dG0cZ2aE7uT9oI", 31)

    def test_b3_other_source_types(self):
        for source in ("plan", "regel", "mitte"):
            with self.subTest(source=source):
                self.check_cap("Q7xR2mK9pL4vN8tB3sW6yH1jF5dG0cZ2aE7uT9oI", 31, source)

    def test_b3_exact_cap_and_utf8_boundary(self):
        # Exactly 64 KiB is complete; a byte beyond it makes the source incomplete.
        prefix = "Note " + M + "\n"
        full = prefix + "\n" * (65536 - len(prefix))
        w, page, snap, pid = self.render(full)
        self.assertFalse(snap["texte"][pid][0][2])
        self.assertIn("Note", w)
        self.assertIn("Note", page)
        # Identical collected text, different completeness: a content cache
        # must not reuse the readable answer of the complete source.
        w, page, cut_snap, cut_pid = self.render(full + "x")
        self.assertEqual(cut_snap["texte"][cut_pid][0][1], snap["texte"][pid][0][1])
        self.assertTrue(cut_snap["texte"][cut_pid][0][2])
        self.assertNotIn("Note", w)
        self.assertNotIn("Note", page)
        for suffix in ("x", "ö"):
            with self.subTest(suffix=suffix):
                w, page, snap, pid = self.render(full[:-1] + suffix + "x")
                self.assertTrue(snap["texte"][pid][0][2])
                self.assertNotIn("Note", w)
                self.assertNotIn("Note", page)

    def test_b4_unicode_home(self):
        for user in ("öreview", "reviewperson", "測試", "o\u0308review", "name+test"):
            with self.subTest(user=user):
                w, page, _, _ = self.render(HOME_DIR + user + "/" + M)
                self.assertNotIn(user, w)
                self.assertNotIn(user, page)
                self.assertIn(TILDE + M, w)
                self.assertIn(TILDE + M, page)

    def test_controls_and_explicit_uncertainty(self):
        w, page, _, _ = self.render("Note:\n" + " " * 4001 + "\nHarmless text " + M)
        self.assertIn("Harmless text", w)
        self.assertIn(M, w)
        self.assertIn("Harmless text", page)
        w, _, _, _ = self.render("x" * 4100 + " Note:\nHarmless text " + M)
        self.assertIn("not safe", w)
        self.assertNotIn("Harmless text", w)

    def test_context_cost_is_bounded_without_cutting_raw_text(self):
        calls = []
        def redact(text):
            calls.append(text)
            return rd.redact(text)
        self.assertIsNone(graph.context_lines("a_" * 32000 + " Password:\nWERT\nende", redact))
        self.assertEqual(calls, [])
        self.assertEqual(graph.context_lines(" " * 6000 + "\nNote", redact), ["", "Note"])
        self.assertEqual(calls, ["\nNote"])

class TestStatusTail(unittest.TestCase):
    """B5: real byte-limited collector, public JSON, file HTML and HTTP route.

    STATUS is not an edge source in the graph JSON. Check its absence there
    and positively check the corresponding readable node and Auftrag edge.
    HTTP tests use the loopback server of the server tests.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fix5-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.k = tg.make_root(root / "k")
        self.folder = self.k / "tasks/running/statusprobe"
        tg.schreibe(self.folder / "TASK.md", "Readable task " + M + "\n")

    def collect(self, text):
        tg.schreibe(self.folder / "STATUS.md", text)
        raw = collect.collect(self.k)
        entry = next(a for a in raw["auftraege"]["liste"] if a["name"] == "statusprobe")
        snap = graph.build(raw, tg.topics(), tg.topic_of)
        pid = next(i for i, p in snap["punkte"].items() if p["name"] == "statusprobe")
        return raw, entry, snap, pid

    @staticmethod
    def secret_source(kind, long=True):
        marker, secret = (("Password:", "SYNTH_STATUS_73") if kind == "password"
                          else ("52.520008,", "13.404954"))
        return marker + "\n" + (" " * 9000 if long else "") + "\n" + secret + "\n", secret

    def check_public(self, snap, pid, secret=None, cut=True):
        data = json.loads(graph.data_json(snap, rd.redact))
        node = next(p for p in data["punkte"] if p["id"] == pid)
        self.assertEqual(node["d"], 1)
        self.assertTrue(any(l["q"] == pid and M in l["w"] for l in data["linien"]))
        page = boards.file_html(snap, pid, rd.display_text)
        if secret:
            self.assertNotIn(secret, json.dumps(data))
            self.assertNotIn(secret, page)
        self.assertIn("Readable task", page)
        if cut:
            self.assertIn(graph.SOURCE_CUT, page)
            self.assertIn("8 KiB", page)
            self.assertIn("the start is missing", page)
            self.assertNotIn("64 KB", page)
        else:
            self.assertNotIn(graph.SOURCE_CUT, page)
        return page

    def check_secret(self, kind):
        text, secret = self.secret_source(kind)
        self.assertNotIn(secret, rd.redact(text))
        _raw, entry, snap, pid = self.collect(text)
        # Assert the leak first: this must fail on fix4 for the actual B5 reason.
        self.check_public(snap, pid, secret)
        self.assertIs(entry["status_gekuerzt"], True)
        self.assertIs(snap["texte"][pid][1][2], True)
        short, _ = self.secret_source(kind, long=False)
        _raw, entry, snap, pid = self.collect(short)
        self.assertIs(entry["status_gekuerzt"], False)
        self.check_public(snap, pid, secret, cut=False)

    def test_b5_password(self):
        self.check_secret("password")

    def test_b5_coordinates(self):
        self.check_secret("coordinates")

    def check_boundary(self, size):
        # Count bytes independently of the production constant, including UTF-8
        # and CRLF. The marker is safely within the retained final full line.
        for suffix in ("Harmless status\n", "Harmless status ö測😀\r\n"):
            with self.subTest(size=size, suffix=suffix):
                text = "\n" * (size - len(suffix.encode("utf-8"))) + suffix
                self.assertEqual(len(text.encode("utf-8")), size)
                _raw, entry, snap, pid = self.collect(text)
                self.assertIs(entry.get("status_gekuerzt"), size > 8192)
                self.assertIs(snap["texte"][pid][1][2], size > 8192)
                page = self.check_public(snap, pid, cut=size > 8192)
                if size <= 8192:
                    self.assertEqual(entry["status"], text)
                    self.assertIn("Harmless status", page)
                else:
                    self.assertNotIn("Harmless status", page)

    def test_b5_boundary_8191(self):
        self.check_boundary(8191)

    def test_b5_boundary_8192(self):
        self.check_boundary(8192)

    def test_b5_boundary_8193(self):
        self.check_boundary(8193)

    def test_b5_empty_missing_and_escaped_status(self):
        for text in ("", "Harmless <script>alert('status')</script>\n"):
            with self.subTest(text=text):
                _raw, entry, snap, pid = self.collect(text)
                self.assertIs(entry["status_gekuerzt"], False)
                page = self.check_public(snap, pid, cut=False)
                self.assertNotIn("<script>", page)
                if text:
                    self.assertIn("&lt;script&gt;", page)
        (self.folder / "STATUS.md").unlink()
        raw = collect.collect(self.k)
        entry = next(a for a in raw["auftraege"]["liste"] if a["name"] == "statusprobe")
        self.assertIsNone(entry["status"])
        self.assertIs(entry["status_gekuerzt"], False)

    def test_b5_no_newline_still_reports_truncation(self):
        _raw, entry, snap, pid = self.collect("x" * 8193)
        self.assertEqual(entry["status"], "")
        self.assertIs(entry["status_gekuerzt"], True)
        self.check_public(snap, pid)

    def test_b5_retains_heartbeat_and_last_complete_line(self):
        stamp = tg.stempel(5)
        text = "x" * 9000 + "\nALIVE " + stamp + "\nHarmless status\n"
        _raw, entry, snap, pid = self.collect(text)
        self.assertIs(entry["status_gekuerzt"], True)
        self.assertEqual(entry["status"], "ALIVE " + stamp + "\nHarmless status\n")
        self.assertEqual(snap["punkte"][pid]["lebt_alter_min"], 5)
        self.check_public(snap, pid)

    def test_b5_new_snapshots_do_not_reuse_completeness(self):
        # All three snapshots have byte-identical retained STATUS text.
        short = "Harmless status\n"
        for text, cut in ((short, False), ("x" * 9000 + "\n" + short, True), (short, False)):
            with self.subTest(cut=cut):
                _raw, entry, snap, pid = self.collect(text)
                self.assertEqual(entry["status"], short)
                page = self.check_public(snap, pid, cut=cut)
                self.assertEqual("Harmless status" in page, not cut)

    def check_http(self, kind):
        text, secret = self.secret_source(kind)
        raw, _entry, _snap, pid = self.collect(text)
        from tests.support_server import Environment  # the loopback harness of the server tests
        env = Environment(graph=graph.build(raw, tg.topics(), tg.topic_of))  # a real loopback server with a fixed graph snapshot
        self.addCleanup(env.close)
        cookie = env.login()
        status, page, _headers = env.req("GET", "/gehirn/file/" + pid, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertNotIn(secret, page)
        self.assertIn(graph.SOURCE_CUT, page)
        self.assertIn("8 KiB", page)
        self.assertIn("Readable task", page)
        status, data, _headers = env.req("GET", "/gehirn/data.json", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertNotIn(secret, data)
        self.assertIn(pid, data)
        for path in ("/gehirn/file/" + pid, "/gehirn/data.json"):
            status, body, _headers = env.req("GET", path)
            self.assertEqual(status, 401)
            self.assertNotIn(secret, body)
            self.assertNotIn("Readable task", body)

    def test_b5_http_password(self):
        self.check_http("password")

    def test_b5_http_coordinates(self):
        self.check_http("coordinates")


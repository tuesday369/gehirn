# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the coding window script (nr75-web3d, strand S-C): static guard, XSS probes with a counter that is proven not blind, pure helpers, mount.

WHAT: runs gehirn/static/workwin.js in node against a fake DOM (tests/w3d_workwin_probe.js). Checks: no HTML-string sink and no code-running call in the
      file (comments stripped), foreign text never becomes an element, a handler or a script URL (hits = 0), the same probe on a copy whose text
      setter writes HTML gives hits > 0, the pure helpers (gate ring, proof words, diff rows, answer check), and the loader (newest request wins, a
      failure shows a fixed sentence, no request for a bad id).
WHY SO: the window shows text that strangers wrote (steps, diffs); the page's whole defence on the browser side is "textContent only". A test that
        cannot fail proves nothing, so the same probe is run on a mutant first-class in this file.
USAGE:  python3 -m unittest tests.test_w3d_workwin -v
PITFALLS: needs node (version 22 was used); a missing node makes these tests fail loudly, they are never skipped. The fake DOM is no browser: layout and CSP are
          measured by the integration's browser probe.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gehirn import activity
from gehirn.redact import redact_free
from tests.support_w3d import FIX, Baits, make_root, snapshot, write

ROOT = Path(__file__).resolve().parent.parent
JS = ROOT / "gehirn" / "static" / "workwin.js"
PROBE = ROOT / "tests" / "w3d_workwin_probe.js"
OWN_JS = ("brain3d.js", "firing.js", "workwin.js")  # the new script files of the 3D view; each one that exists is scanned
FORBIDDEN = (r"\binnerHTML\b", r"\bouterHTML\b", r"\binsertAdjacentHTML\b", r"\bdocument\s*\.\s*write", r"\beval\s*\(", r"\bnew\s+Function\b", r"\bsrcdoc\b",
             r"\bcreateContextualFragment\b", r"\bDOMParser\b", r"setAttribute\s*\(\s*[\"']on", r"\bimportScripts\b", r"\bsetTimeout\s*\(\s*[\"'`]",
             r"\bsetInterval\s*\(\s*[\"'`]", r"\bsetAttributeNS\b", r"\bwindow\s*\[", r"\bFunction\s*\(")
PAYLOADS = ["<script>window.__x=1</script>", "<img src=x onerror=alert(1)>", "\"><svg onload=alert(1)>", "javascript:alert(1)", "</style><script>alert(1)</script>",
            "' onmouseover='alert(1)", "<a href=\"javascript:alert(1)\">x</a>", "&lt;b&gt;&amp;", "{{7*7}} ${7*7} <% 7*7 %>", "<iframe srcdoc=\"<script>1</script>\">",
            "__proto__", "constructor", "toString", "\u202e<b>"]


def strip_comments(code):
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return re.sub(r"(^|[^:\"'\\])//[^\n]*", r"\1", code)


def node(script, payload, args=None):
    p = subprocess.run(["node", str(PROBE), str(script)], input=json.dumps(payload), capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, (p.returncode, p.stdout[-400:], p.stderr[-400:])
    return json.loads(p.stdout)


def answer(**kw):
    base = {"v": 1, "id": "a1b2c3d4e5f60", "name": "alder-cache-tests", "agent": "claude-code", "l": "fresh", "la": 1, "stand": "2026-10-25T20:38:00",
            "observed": ["start", "tool"], "not_observed": ["commit", "test"], "steps": [], "steps_unrecognised": 0, "steps_too_long": 0, "steps_future": 0,
            "steps_cut": False, "files": [], "diff": None, "gates": None, "has_stream": True}
    base.update(kw)
    return base


def hostile():
    steps = [{"at": "2026-10-25T20:30:%02d" % i, "kind": "step", "art": art, "text": PAYLOADS[i % len(PAYLOADS)]} for i, art in
             enumerate(["step", "tool", "read", "write", "test", "error", "commit", "gate", "start", "end", "constructor", "__proto__", "toString", "nope"])]
    diff = {"cut": False, "unrecognised_lines": 0, "files": [{"path": PAYLOADS[1], "hunks": [{"old": [1, 2], "new": [1, 3], "lines": [[" ", PAYLOADS[0]], ["-", PAYLOADS[2]], ["+", PAYLOADS[6]]]}]}]}
    gates = {"branch": PAYLOADS[0], "items": [{"gate": "T%d" % (i + 1), "result": r, "count": PAYLOADS[i], "proof": p} for i, (r, p) in
             enumerate([("pass", "proven"), ("fail", "reported"), ("unknown", "unknown"), ("pass", "__proto__"), ("constructor", "x"), ("pass", "reported")])]}
    return answer(name=PAYLOADS[1], agent=PAYLOADS[3], steps=steps, files=[{"path": PAYLOADS[1], "add": 1, "del": 1}], diff=diff, gates=gates,
                  observed=[PAYLOADS[0]], not_observed=[PAYLOADS[1]])


class TestStaticGuard(unittest.TestCase):
    def test_no_html_sink_and_no_code_runner_in_any_new_script(self):
        scanned = []
        for name in OWN_JS:
            path = ROOT / "gehirn" / "static" / name
            if not path.exists():
                continue
            scanned.append(name)
            code = strip_comments(path.read_text(encoding="utf-8"))
            for pattern in FORBIDDEN:
                self.assertIsNone(re.search(pattern, code), (name, pattern))
        self.assertIn("workwin.js", scanned)

    def test_the_guard_finds_a_planted_sink(self):
        planted = strip_comments("function f(e, s) { e.innerHTML = s; }\nx.insertAdjacentHTML('beforeend', y); eval(z); setAttribute('onclick', q);")
        self.assertEqual(sum(1 for p in FORBIDDEN if re.search(p, planted)), 4)

    def test_nothing_in_the_file_animates_so_reduced_motion_changes_nothing(self):
        code = strip_comments(JS.read_text(encoding="utf-8"))
        for pattern in (r"requestAnimationFrame", r"setInterval", r"setTimeout", r"\.animate\(", r"animation\s*:", r"transition\s*:", r"matchMedia"):
            self.assertIsNone(re.search(pattern, code), pattern)

    def test_attributes_and_network_are_on_fixed_lists(self):
        code = strip_comments(JS.read_text(encoding="utf-8"))
        names = set(re.findall(r"attr\(\w+, \"([a-z\-]+)\"", code))
        self.assertTrue(names <= {"title", "aria-label", "role", "data-art", "data-gate", "data-proof", "data-result"}, names)
        self.assertEqual(len(re.findall(r"\.fetch\(", code)), 1)
        self.assertIsNone(re.search(r"https?://", code), "no absolute URL in the script")
        self.assertIn('"gehirn/work/"', code)


class TestXss(unittest.TestCase):
    def test_hostile_answer_makes_no_element_handler_or_script_url(self):
        for privacy in (False, True):
            r = node(JS, {"op": "render", "answer": hostile(), "privacy": privacy})
            self.assertEqual(r["hits"], 0, (privacy, r["tags"], r["injected"]))
            self.assertEqual((r["sinkWrites"], r["unexpectedElements"], r["handlerAttrs"], r["schemeAttrs"]), (0, 0, 0, 0))
            self.assertTrue(set(r["tags"]) <= {"div", "section", "header", "span", "strong", "ol", "li", "time", "p"}, r["tags"])
            self.assertEqual(set(r["attrNames"]) - {"aria-label", "role", "title", "data-art", "data-gate", "data-result", "data-proof"}, set())
            if not privacy:  # the case where the payload must be there: as TEXT
                self.assertIn("<img src=x onerror=alert(1)>", r["text"])
                self.assertIn("<script>window.__x=1</script>", r["text"])

    def test_the_counter_is_not_blind_a_mutant_that_writes_html_gets_hits(self):
        code = JS.read_text(encoding="utf-8")
        old = "function setText(node, text) { node.textContent = String(text); }"
        self.assertEqual(code.count(old), 1, "the mutation must hit exactly one place")
        with tempfile.TemporaryDirectory() as d:
            mutant = Path(d) / "workwin.js"
            mutant.write_text(code.replace(old, "function setText(node, text) { node.innerHTML = String(text); }"), encoding="utf-8")
            self.assertNotIn(old, mutant.read_text(encoding="utf-8"))
            r = node(mutant, {"op": "render", "answer": hostile(), "privacy": False})
            self.assertGreater(r["hits"], 0)
            self.assertIn("script", r["injected"])
            self.assertIn("img", r["injected"])

    def test_privacy_hides_names_paths_texts_and_diff_lines(self):
        a = answer(name="secret-project-name", steps=[{"at": "2026-10-25T20:30:00", "kind": "step", "art": "step", "text": "STEP_TEXT_X"}],
                   files=[{"path": "dir/secret_file.py", "add": 1, "del": 0}],
                   diff={"cut": False, "unrecognised_lines": 0, "files": [{"path": "dir/secret_file.py", "hunks": [{"old": [1, 0], "new": [1, 1], "lines": [["+", "DIFF_TEXT_X"]]}]}]},
                   gates={"branch": None, "items": [{"gate": "T4", "result": "pass", "count": "COUNT_WORD_X", "proof": "proven"}]})  # review S-C-SEC A3: the count is free text
        shown = node(JS, {"op": "render", "answer": a, "privacy": False})["text"]
        hidden = node(JS, {"op": "render", "answer": a, "privacy": True})["text"]
        self.assertIn("T4", hidden)  # the ring itself stays: result and proof are fixed words
        for word in ("secret-project-name", "STEP_TEXT_X", "secret_file.py", "DIFF_TEXT_X", "COUNT_WORD_X"):
            self.assertIn(word, shown)
            self.assertNotIn(word, hidden)

    def test_the_real_answer_for_the_bait_stream_shows_no_bait_in_the_page_text(self):
        baits = Baits()
        root = make_root(self, ("running", "alder-cache-tests"))
        snap, ids = snapshot(("running", "alder-cache-tests"))
        write(root, "tasks/running/alder-cache-tests/events.jsonl", (FIX / "events.v1.jsonl").read_bytes())
        write(root, "tasks/running/alder-cache-tests/CHANGES.diff", b"--- a/x\n+++ b/x\n@@ -0,0 +1,3 @@\n+key = " + baits.values["api key"].encode() + b"\n+Password:\n+demo-value-Hq7Zt2Lm\n")
        body = json.loads(activity.work_json(root, snap, ids["alder-cache-tests"], redact_free))
        r = node(JS, {"op": "render", "answer": body, "privacy": False})
        self.assertEqual(baits.leaks(r["text"]), [])
        self.assertIn("[key]", r["text"], "the case where it must happen")
        self.assertEqual(r["hits"], 0)


class TestPure(unittest.TestCase):
    def pure(self, fn, *args):
        return node(JS, {"op": "pure", "fn": fn, "args": list(args)})["result"]

    def test_gate_ring_has_six_segments_with_form_glyph_and_proof_words(self):
        items = [{"gate": "T%d" % (i + 1), "result": r, "count": c, "proof": p} for i, (r, c, p) in enumerate(
            [("pass", "12 of 12", "proven"), ("fail", "1 of 3", "reported"), ("unknown", None, "unknown"), ("pass", None, "reported"), ("pass", "5 of 5", "unknown"), ("unknown", None, "unknown")])]
        ring = self.pure("gateRing", {"branch": "build/x", "items": items})
        self.assertEqual([g["form"] for g in ring], ["full", "cross", "empty", "full", "full", "empty"])
        self.assertEqual([g["glyph"] for g in ring], ["●", "✖", "○", "●", "●", "○"])
        self.assertEqual([g["proofSymbol"] for g in ring], ["◉", "◐", "○", "◐", "○", "○"])
        self.assertIn("proven (red probe seen)", ring[0]["label"])
        self.assertIn("12 of 12", ring[0]["label"])
        self.assertEqual(len({(g["form"], g["proofSymbol"]) for g in ring}) > 3, True, "state is carried by shapes and words, not by colour")
        self.assertEqual(self.pure("gateRing", None), [])
        self.assertEqual(self.pure("gateRing", {"items": "x"}), [])

    def test_proof_info_never_guesses(self):
        self.assertEqual(self.pure("proofInfo", "proven")["symbol"], "◉")
        for odd in ("seen", "", None, 5, "constructor", "__proto__", "hasOwnProperty"):
            self.assertEqual(self.pure("proofInfo", odd)["symbol"], "○", odd)

    def test_check_answer_is_a_second_door(self):
        good = answer()
        self.assertIsNotNone(self.pure("checkAnswer", good))
        for bad in (None, 5, "x", [], {}, dict(good, v=2), dict(good, id="../../x"), dict(good, id="A1B2C3D4E5F60"), dict(good, id=None)):
            self.assertIsNone(self.pure("checkAnswer", bad), bad)
        long = answer(name="n" * 500, steps=[{"at": "x" * 99, "kind": "k" * 99, "art": "constructor", "text": "t" * 5000}] * 500, observed=["o"] * 100)
        d = self.pure("checkAnswer", long)
        self.assertEqual((len(d["name"]), len(d["steps"]), len(d["steps"][0]["text"]), d["steps"][0]["art"], len(d["observed"])), (100, 200, 300, "step", 12))
        d = self.pure("checkAnswer", answer(extra_key="LEAK", steps=[{"at": "2026-10-25T20:30:00", "kind": "step", "art": "step", "text": "t", "evil": "LEAK"}]))
        self.assertNotIn("LEAK", json.dumps(d))

    def test_check_answer_bounds_the_diff(self):
        lines = [["+", "x"]] * 2000
        a = answer(diff={"cut": False, "unrecognised_lines": 0, "files": [{"path": "p", "hunks": [{"old": [1, 0], "new": [1, 2000], "lines": lines}]}]})
        d = self.pure("checkAnswer", a)
        self.assertEqual(sum(1 + len(h["lines"]) for f in d["diff"]["files"] for h in f["hunks"]), 1500, "rows = hunk headers + lines")
        self.assertTrue(d["diff"]["cut"])

    def test_check_answer_counts_hunk_headers_in_the_row_budget(self):
        hunks = [{"old": [1, 1], "new": [1, 1], "lines": [[" ", "x"]]}] * 2000
        d = self.pure("checkAnswer", answer(diff={"cut": False, "unrecognised_lines": 0, "files": [{"path": "p", "hunks": hunks}]}))
        rows = sum(1 + len(h["lines"]) for f in d["diff"]["files"] for h in f["hunks"])
        self.assertLessEqual(rows, 1500)
        self.assertTrue(d["diff"]["cut"])

    def test_diff_rows_number_old_and_new_lines(self):
        rows = self.pure("diffRows", {"hunks": [{"old": [10, 4], "new": [10, 8], "lines": [[" ", "a"], ["-", "b"], ["+", "c"], ["+", "d"], [" ", "e"]]}]})
        self.assertEqual(rows[0], {"kind": "@", "text": "@@ -10,4 +10,8 @@"})
        self.assertEqual([(r["kind"], r["oldNo"], r["newNo"]) for r in rows[1:]], [(" ", 10, 10), ("-", 11, None), ("+", None, 11), ("+", None, 12), (" ", 12, 13)])

    def test_urls_and_ages(self):
        self.assertEqual(self.pure("workUrl", "a1b2c3d4e5f60"), "gehirn/work/a1b2c3d4e5f60.json")
        for bad in ("../x", "a1b2c3d4e5f6", "A1B2C3D4E5F60", "x1b2c3d4e5f60", "a1b2c3d4e5f60/", "a1b2c3d4e5f60\n", None, 5):
            self.assertIsNone(self.pure("workUrl", bad), bad)
        self.assertEqual([self.pure("ageWord", m) for m in (0, 1, 119, 120, 600, -1, None)], ["just now", "1 min ago", "119 min ago", "2 h ago", "10 h ago", "no heartbeat", "no heartbeat"])


class TestMount(unittest.TestCase):
    def test_load_requests_the_relative_url_with_the_session_and_draws(self):
        r = node(JS, {"op": "mount", "loads": ["a1b2c3d4e5f60"], "responses": [{"body": answer(name="alder")}]})
        self.assertEqual((r["calls"], r["credentials"]), (["gehirn/work/a1b2c3d4e5f60.json"], ["same-origin"]))
        self.assertIn("alder", r["text"])

    def test_bad_id_makes_no_request(self):
        r = node(JS, {"op": "mount", "loads": ["../../etc/passwd", None, "A1B2C3D4E5F60"], "responses": []})
        self.assertEqual(r["calls"], [])
        self.assertIn("No work data", r["text"])

    def test_a_failure_shows_a_fixed_sentence_without_url_or_status(self):
        for resp in ({"fail": True}, {"ok": False, "status": 404, "body": {}}, {"body": {"v": 2}}):
            r = node(JS, {"op": "mount", "loads": ["a1b2c3d4e5f60"], "responses": [resp]})
            self.assertIn("No work data for this neuron.", r["text"])
            self.assertNotIn("secret.example", r["text"])
            self.assertNotIn("404", r["text"])

    def test_the_newest_request_wins_even_when_the_old_one_answers_last(self):
        a, b = "a1b2c3d4e5f60", "a0000000000b1"
        old, new = answer(name="OLD_TASK_NAME"), answer(name="NEW_TASK_NAME", id=b)
        r = node(JS, {"op": "mount", "loads": [a, b], "responses": [{"body": old}, {"body": new}], "release": [1, 0]})
        self.assertIn("NEW_TASK_NAME", r["text"])
        self.assertNotIn("OLD_TASK_NAME", r["text"])
        r = node(JS, {"op": "mount", "loads": [a, b], "responses": [{"body": old}, {"body": new}], "release": [0, 1]})
        self.assertIn("NEW_TASK_NAME", r["text"])
        self.assertNotIn("OLD_TASK_NAME", r["text"])


def js_text():
    return JS.read_text(encoding="utf-8")


class TestLanguage(unittest.TestCase):
    CODES = {"art": ("start", "end", "read", "write", "test", "tool", "error", "step", "commit", "gate"), "lamp": ("fresh", "quiet", "old", "none"),
             "proof": ("proven", "reported", "unknown"), "result": ("pass", "fail", "unknown", "done", "stopped", "failed")}

    def table(self):
        return node(JS, {"op": "get", "name": "T"})["result"]

    def test_every_key_exists_in_both_languages_with_the_same_placeholders(self):
        self.assertEqual(node(JS, {"op": "pure", "fn": "i18nProblems", "args": []})["result"], [])
        t = self.table()
        self.assertEqual(sorted(t), ["de", "en"])
        self.assertEqual(sorted(t["en"]), sorted(t["de"]))
        self.assertGreater(len(t["en"]), 40)
        for lang in ("en", "de"):
            for key, text in t[lang].items():
                self.assertTrue(text.strip(), (lang, key))
                self.assertIsNone(re.search(r"[<>&]", text), "no markup characters in a translation: %s %s" % (lang, key))

    def test_every_key_the_code_asks_for_exists(self):
        t = self.table()["en"]
        code = strip_comments(js_text())
        literal = {k for k in re.findall(r"tr\(\"([a-z_.]+)\"", code) if not k.endswith(".")}  # "art." + x is a family, checked below
        self.assertGreater(len(literal), 20)
        self.assertEqual(sorted(k for k in literal if k not in t), [])
        for family, codes in self.CODES.items():
            for c in codes:
                self.assertIn("%s.%s" % (family, c), t, (family, c))
        for rp in ("rp.seen", "rp.notshown"):
            self.assertIn(rp, t)

    def test_red_probe_a_key_missing_empty_or_with_other_placeholders_makes_the_check_red(self):
        code = js_text()
        mutations = [
            ('"proof.proven": "belegt (Rotprobe gesehen)", ', ""),  # a key removed from de
            ('"age.min": "vor {n} Min."', '"age.min": ""'),  # empty
            ('"note.unrecognised": "{n} Zeilen nicht erkannt"', '"note.unrecognised": "{m} Zeilen nicht erkannt"'),  # other placeholder
            ('"result.fail": "durchgefallen", ', ""),
            ('"cov.not_observed": "nicht beobachtet: {list}"', '"cov.not_observed": "nicht beobachtet: {list} {list}"'),
        ]
        with tempfile.TemporaryDirectory() as d:
            for old, new in mutations:
                self.assertEqual(code.count(old), 1, old)
                mutant = Path(d) / "workwin.js"
                mutant.write_text(code.replace(old, new), encoding="utf-8")
                problems = node(mutant, {"op": "pure", "fn": "i18nProblems", "args": []})["result"]
                self.assertGreater(len(problems), 0, old)

    def test_german_and_english_pages_have_their_own_words_and_nothing_of_the_other(self):
        steps = [{"at": "2026-10-25T20:30:00", "kind": "end", "art": "end", "text": "done", "result": "done"},
                 {"at": "2026-10-25T20:31:00", "kind": "test", "art": "test", "text": "11 of 12", "passed": 11, "total": 12, "red_probe": "seen"},
                 {"at": "2026-10-25T20:32:00", "kind": "gate", "art": "gate", "text": "T1 pass 12 of 12", "gate": "T1", "result": "pass", "count": "12 of 12"}]
        gates = {"branch": "build/x", "items": [{"gate": "T%d" % (i + 1), "result": "pass", "count": None, "proof": p} for i, p in enumerate(["proven", "reported", "unknown", "proven", "reported", "unknown"])]}
        a = answer(steps=steps, gates=gates, la=5, l="quiet", not_observed=["commit"], steps_unrecognised=2, steps_cut=True, has_stream=False)
        en = node(JS, {"op": "render", "answer": a, "lang": "en"})["text"]
        de = node(JS, {"op": "render", "answer": a, "lang": "de"})["text"]
        for word in ("quiet", "5 min ago", "observed: start · tool", "not observed: commit", "11 of 12", "red probe seen", "proven (red probe seen)", "reported (red probe not shown)",
                     "pass", "2 lines not recognised", "older steps are not shown", "No event stream for this task yet.", "waiting"):
            self.assertIn(word, en, word)
        for word in ("ruhig", "vor 5 Min.", "beobachtet: Start · Werkzeug", "nicht beobachtet: Commit", "11 von 12", "T1 bestanden 12 von 12", "Rotprobe gesehen", "belegt (Rotprobe gesehen)",
                     "gemeldet (Rotprobe nicht gezeigt)", "wartet", "bestanden", "2 Zeilen nicht erkannt", "ältere Schritte werden nicht gezeigt", "Für diese Aufgabe gibt es noch keinen Ereignisstrom."):
            self.assertIn(word, de, word)
        for word in ("ruhig", "Min.", "beobachtet", "Werkzeug", "von 12", "Rotprobe", "bestanden", "erkannt"):
            self.assertNotIn(word, en, word)
        for word in ("quiet", " ago", "observed", " of ", "red probe", "pass", "recognised", "stream"):
            self.assertNotIn(word, de, word)
        self.assertEqual(node(JS, {"op": "render", "answer": a, "lang": "fr"})["text"], en, "an unknown language is English")
        self.assertEqual(node(JS, {"op": "render", "answer": a})["text"], en, "no language set is English")
        self.assertIn("Keine Arbeitsdaten für dieses Neuron.", node(JS, {"op": "render", "answer": None, "lang": "de"})["text"])

    def test_end_means_waiting_not_finished(self):
        steps = [{"at": "2026-10-25T20:30:00", "kind": "end", "art": "end", "text": "done", "result": "done"},
                 {"at": "2026-10-25T20:31:00", "kind": "end", "art": "end", "text": "failed", "result": "failed"}]
        text = node(JS, {"op": "render", "answer": answer(steps=steps), "lang": "en"})["text"]
        self.assertIn("waiting", text)
        self.assertNotIn("done", text, "an end line is no 'done'")
        self.assertIn("failed", text)
        self.assertIn("wartet", node(JS, {"op": "render", "answer": answer(steps=steps), "lang": "de"})["text"])

    def test_translated_page_makes_no_markup_either(self):
        for lang in ("en", "de"):
            self.assertEqual(node(JS, {"op": "render", "answer": hostile(), "lang": lang})["hits"], 0)

    def test_the_language_event_redraws_without_a_new_request_and_dispose_stops_it(self):
        resp = [{"body": answer(name="alder", l="fresh")}]
        r = node(JS, {"op": "mount", "lang": "en", "loads": ["a1b2c3d4e5f60"], "responses": resp, "switchTo": "de"})
        self.assertIn("fresh", r["textBefore"])
        self.assertNotIn("frisch", r["textBefore"])
        self.assertIn("frisch", r["textAfter"])
        self.assertNotIn("fresh", r["textAfter"])
        self.assertEqual(r["newFetches"], 0)
        self.assertEqual(r["listeners"], ["gehirn:langchange"])
        r = node(JS, {"op": "mount", "lang": "en", "loads": ["a1b2c3d4e5f60"], "responses": resp, "switchTo": "de", "dispose": True})
        self.assertEqual(r["listeners"], [])
        r = node(JS, {"op": "mount", "lang": "de", "loads": ["../bad"], "responses": [], "switchTo": "en"})
        self.assertIn("No work data for this neuron.", r["textAfter"], "an empty window is translated, too")

    def test_the_server_answer_stays_language_neutral_codes_only(self):
        root = make_root(self, ("running", "t"))
        snap, ids = snapshot(("running", "t"))
        write(root, "tasks/running/t/events.jsonl", (FIX / "events.v1.jsonl").read_bytes().split(b"\n", 1)[1])
        write(root, "gates/gates-build-t.json", json.dumps({"branch": "build/t", "gates": [{"id": "T4", "result": "pass", "count": "1 of 1", "red_probe": "seen"}]}).encode())
        a = json.loads(activity.work_json(root, snap, ids["t"], redact_free))
        self.assertIn(a["l"], ("fresh", "quiet", "old", "none"))
        self.assertTrue({s["art"] for s in a["steps"]} <= set(self.CODES["art"]))
        self.assertTrue({g["proof"] for g in a["gates"]["items"]} <= set(self.CODES["proof"]))
        self.assertTrue({g["result"] for g in a["gates"]["items"]} <= {"pass", "fail", "unknown"})
        end = [s for s in a["steps"] if s["kind"] == "end"][0]
        test = [s for s in a["steps"] if s["kind"] == "test"][-1]
        gate = [s for s in a["steps"] if s["kind"] == "gate"][0]
        self.assertEqual((end["result"], test["passed"], test["total"], test["red_probe"], gate["gate"], gate["result"], gate["count"]), ("done", 12, 12, "seen", "T1", "pass", "12 of 12"))


class TestBrowserProbeVerdict(unittest.TestCase):
    """The verdict logic of tools/workwin_browser_probe.py (the browser run itself is a tool run, logged in the report)."""

    def probe(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("workwin_browser_probe", ROOT / "tools" / "workwin_browser_probe.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def state(self, text="x", hits=0, done=1):
        return {"v": ["script-src-attr inline"] * hits, "x": 0, "done": done, "text": text, "bad": 0, "handlers": 0, "nodes": 5}

    def test_verdict(self):
        p = self.probe()
        shown = self.state(text=p.PAYLOADS[1] + " Schritt frisch")
        good = [{"name": "english", "expect": "works", "state": shown}, {"name": "german", "expect": "works", "state": shown},
                {"name": "privacy", "expect": "works", "state": self.state()}, {"name": "mutant", "expect": "blocked", "state": self.state(hits=2)}]
        self.assertTrue(p.verdict(good)[0])
        blind = [dict(good[0]), dict(good[1]), dict(good[2]), {"name": "mutant", "expect": "blocked", "state": self.state(hits=0)}]
        self.assertFalse(p.verdict(blind)[0], "a mutant without hits means the counter is blind")
        dirty = [{"name": "english", "expect": "works", "state": dict(shown, v=["x"])}] + good[1:]
        self.assertFalse(p.verdict(dirty)[0])
        empty = [{"name": "english", "expect": "works", "state": self.state(text="No work data")}] + good[1:]
        self.assertFalse(p.verdict(empty)[0], "nothing drawn is not a pass")
        self.assertFalse(p.verdict([dict(good[0], state=self.state(done=0))] + good[1:])[0])


class TestRenderSize(unittest.TestCase):
    def test_nodes_grow_linearly_and_stay_bounded(self):
        def nodes(n, rows):
            steps = [{"at": "2026-10-25T20:30:00", "kind": "step", "art": "tool", "text": "t"}] * n
            diff = {"cut": False, "unrecognised_lines": 0, "files": [{"path": "p", "hunks": [{"old": [1, rows], "new": [1, rows], "lines": [[" ", "l"]] * rows}]}]}
            return node(JS, {"op": "render", "answer": answer(steps=steps, diff=diff, files=[{"path": "p", "add": 0, "del": 0}])})["nodes"]
        small, big = nodes(50, 100), nodes(200, 400)
        self.assertLess(big, 12000)
        self.assertLess(big / small, 4.5, "4x the data in %.1fx the nodes" % (big / small))
        self.assertGreater(big / small, 3.0)


if __name__ == "__main__":
    unittest.main()

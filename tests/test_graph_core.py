# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the graph: points, lines, finding places, excerpts, the allow list, and the redaction order (redact first, then cut).

WHAT: builds a small throw-away root folder in the documented layout, collects it, builds the snapshot and checks it: counts per sort, every
  line with a finding place that holds, types of lines, the excerpt `w` of a line (redacted whole, then cut), and the browser data.
WHY SO: the fixtures are invented; every test that wants an absence has a twin in the same test that wants the presence. The module also
  holds the helpers the other graph test files import (`make_root`, `Fixtur`, `topics`, `topic_of`).
USAGE: python3 -m unittest discover -v
PITFALLS: the tests that redact use `gehirn.redact`; the redaction itself is tested in the redact test files.
"""
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from gehirn import boards, collect, graph
from gehirn import redact as rd

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "gehirn" / "static"
REPO_SHA = "9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b"


def stempel(minuten_her):
    """An ALIVE stamp `minuten_her` minutes before NOW (the collector stamps its snapshot with the real clock of this machine)."""
    return (datetime.now() - timedelta(minutes=minuten_her)).strftime("%Y-%m-%d %H:%M:%S")


def schreibe(pfad, text):
    pfad = Path(pfad)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    pfad.write_text(text, encoding="utf-8")
    return pfad


def topics():
    """Two invented topics with a name rule each: (slug, label, compiled regex)."""
    return [("ops", "Operations", re.compile(r"^ops-")), ("site", "Site", re.compile(r"site"))]


def topic_of(name, topic_list):
    """The name rule: the first topic whose regex matches the name, else "other"."""
    for slug, _label, rx in topic_list:
        if rx.search(name):
            return slug
    return "other"


def make_git_folder(path, branch="main", commit=REPO_SHA, branches=("main",), worktrees=()):
    """A minimal git folder made of plain files (the collector reads them without a git process)."""
    path = Path(path)
    schreibe(path / ".git" / "HEAD", "ref: refs/heads/%s\n" % branch)
    for b in branches:
        schreibe(path / ".git" / "refs" / "heads" / b, commit + "\n")
    for w in worktrees:
        (path / ".git" / "worktrees" / w).mkdir(parents=True, exist_ok=True)
    return path


def make_root(root):
    """A throw-away root folder with a centre file, rules, plans, short links, tasks in all three states, boards, repos -- and private things
    that are not on the allow list."""
    k = Path(root)
    schreibe(k / "RULES.md", "# Rules\nrule `safety` and rules/review.md\nRepo alder\nPlan plans/al.md\n")
    schreibe(k / "rules/safety.md", "# Safety\nsee rule `review`\n")
    schreibe(k / "rules/review.md", "# Review\n")
    schreibe(k / "plans/PLAN-alpha.md", "# Alpha\nsee PLAN-beta.md for more\nrule `safety` applies\n")
    schreibe(k / "plans/PLAN-beta.md", "# Beta\nRepo alder is being built\n<script>alert('plan')</script>\n")
    schreibe(k / "plans/PLAN-gamma.md", "# Gamma\nno references\n")
    os.symlink("PLAN-alpha.md", k / "plans/al.md")  # a short link to a plan
    schreibe(k / ".keys" / "key_file", "SECRET-KEY-XYZ\n")
    os.symlink("../.keys/key_file", k / "plans/ss.md")  # a short link to something that is not a plan
    os.symlink("PLAN-missing.md", k / "plans/gone.md")  # a dangling short link
    os.symlink("../.keys/key_file", k / "plans/PLAN-keys.md")  # a link NAMED like a plan
    # private things: none of them is on the allow list
    schreibe(k / "diary-x.md", "DIARY-CONTENT\n")
    schreibe(k / "logbook-x" / "TASK.md", "LOGBOOK-CONTENT\n")
    schreibe(k / "family-x.md", "FAMILY-CONTENT\n")
    schreibe(k / "user_x.md", "USER-CONTENT\n")
    a = k / "tasks"
    schreibe(a / "ready/build-one/TASK.md", "# TASK build-one\nPlan: plans/al.md read\nRepo: alder\n")
    schreibe(a / "ready/build-one/STATUS.md", "# STATUS\n- started\nALIVE %s building\n" % stempel(5))
    schreibe(a / "running/site-two/TASK.md", "# two\nnothing referenced, only alpha and the poor soul, Review\n")
    schreibe(a / "running/site-two/STATUS.md", "- first line\nALIVE %s\n- last real line\n" % stempel(180))
    schreibe(a / "done/three/TASK.md", "plans/al.md and PLAN-gamma.md, plans/ss.md and plans/gone.md\n")
    schreibe(a / "done/four/TASK.md", "# four\n\nPLAN-beta.md\n")
    schreibe(a / "done/five/STATUS.md", "- status only\n")
    schreibe(a / "running/host-pc/TASK.md", "# pc\n")
    (a / "running/six").mkdir(parents=True)
    os.symlink(k / ".keys/key_file", a / "running/six/TASK.md")  # a link in place of TASK.md: never followed
    (a / "ready/.claude").mkdir(parents=True)  # hidden: settings, not a task
    os.symlink("../running/site-two", a / "ready/link-folder")  # a link to a folder: not a task
    schreibe(k / "boards/today.md", "# CARD today <b>bold</b>\n\n| Task | What |\n|---|---|\n| build-one | builds <img src=x onerror=alert(2)> |\n| two | checks |\n\n## 2\n| x | y |\n|---|---|\n| no | not |\n")
    schreibe(k / "boards/countdown.md", "Target: 2031-01-01 12:00\n\n| Item | Task |\n|---|---|\n| One | build-one |\n| Two | site-two |\n")
    schreibe(k / "boards/needs-you.md", "# NEEDS YOU\n\n1. <script>alert('needs')</script> first point\n2. second point\n   continuation does not count\n")
    schreibe(k / "boards/log.md", "# Log\n- 2026-10-09 14:00 No.46: old\n- 2026-10-09 14:39 No.46: <img src=x onerror=alert(3)> last line \u201cquote by the owner\u201d\n")
    make_git_folder(k / "repos/alder", branches=("main", "dev"), worktrees=("wt1", "wt2"))
    make_git_folder(k / "repos/alder-main", branches=("main",))
    (k / "repos/bad name").mkdir(parents=True)  # not a name the pattern allows
    return k


class Fixtur(unittest.TestCase):
    """One root folder per class; the collector runs once."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="gehirn-test-")
        cls.root = make_root(Path(cls.tmp) / "root")
        cls.roh = collect.collect(cls.root)
        cls.snap = graph.build(cls.roh, topics(), topic_of)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def punkt(self, sorte, name):
        treffer = [p for p in self.snap["punkte"].values() if p["sorte"] == sorte and p["name"] == name]
        self.assertEqual(len(treffer), 1, (sorte, name))
        return treffer[0]

    def linien_von(self, pid):
        return [l for l in self.snap["linien"] if l["q"] == pid]


# class TestA2Linien from test_gehirn.py
class TestA2Linien(Fixtur):
    def datei_pfad(self, datei):
        if datei == "RULES.md" or datei.startswith("rules/"):
            return self.root / datei
        if datei.startswith("PLAN-"):
            return self.root / "plans" / datei
        return self.root / "tasks" / datei

    def pruefe_linie(self, l, punkte, kurz, lies):
        ziel = punkte[l["z"]]
        if l["art"] == "thema":
            self.assertEqual(ziel["sorte"], "t")
            self.assertTrue(re.search(dict((sl, rx) for sl, _lb, rx in topics())[l["wort"]], punkte[l["q"]]["name"]), l)
            return
        datei, zeile = l["f"].rsplit(":", 1)
        self.assertEqual((datei, int(zeile)), (l["datei"], l["zeile"]))
        text = lies(datei).split("\n")[int(zeile) - 1]
        if ziel["sorte"] == "p":
            name = ziel["name"] + ".md"
            self.assertTrue(name in text or any("plans/" + k in text for k, v in kurz.items() if v == name), (l["f"], text))
        else:
            self.assertIn(ziel["name"], text, (l["f"], text))

    def test_a2_ohne_verweis_keine_planlinie(self):
        zwei = self.punkt("a", "site-two")
        ziele = [self.snap["punkte"][l["z"]] for l in self.linien_von(zwei["id"])]
        self.assertEqual([(z["sorte"], z["name"]) for z in ziele], [("t", "Site")])  # only the topic line: "alpha", "safety", "Review" as words give none
        self.assertEqual(self.linien_von(self.punkt("p", "PLAN-gamma")["id"]), [])
        self.assertTrue(self.linien_von(self.punkt("p", "PLAN-alpha")["id"]))  # twin: a plan WITH mentions has lines

    def test_a2_kurzlink_wird_aufgeloest_nur_auf_plaene(self):
        drei = self.punkt("a", "three")
        ziele = sorted(self.snap["punkte"][l["z"]]["name"] for l in self.linien_von(drei["id"]))
        self.assertEqual(ziele, ["PLAN-alpha", "PLAN-gamma"])  # plans/al.md -> PLAN-alpha; plans/ss.md (.keys) and plans/gone.md (dangling) give no line
        self.assertEqual(self.roh["kurzlinks"], {"al.md": "PLAN-alpha.md"})
        self.assertEqual(self.punkt("p", "PLAN-alpha")["kurz"], ["al.md"])

    def test_a2_sonstiges_bekommt_keine_linie(self):
        sonst = self.punkt("t", "Other")
        self.assertEqual([l for l in self.snap["linien"] if l["z"] == sonst["id"]], [])
        self.assertTrue([l for l in self.snap["linien"] if l["z"] == self.punkt("t", "Site")["id"]])  # twin

# class TestA3Privat from test_gehirn.py
class TestA3Privat(Fixtur):
    PRIVAT = ["DIARY-CONTENT", "LOGBOOK-CONTENT", "FAMILY-CONTENT", "USER-CONTENT", "SECRET-KEY-XYZ"]

    def test_a3_link_statt_auftrag_wird_nicht_gefolgt(self):
        sechs = [a for a in self.roh["auftraege"]["liste"] if a["name"] == "six"][0]
        self.assertTrue(sechs["unlesbar"])
        self.assertIsNone(sechs["auftrag"])
        self.assertEqual([a["name"] for a in self.roh["auftraege"]["liste"] if a["name"] in ("link-folder", ".claude")], [])

# class TestA4Lesen from test_gehirn.py
class TestA4Lesen(Fixtur):
    def test_a4_datei_escaped_und_gekappt(self):
        text = boards.file_html(self.snap, self.punkt("p", "PLAN-beta")["id"], rd.display_text)
        self.assertNotIn("<script>alert('plan')", text)
        self.assertIn("&lt;script&gt;alert(&#x27;plan&#x27;)", text)
        snap = graph.build(self.roh, topics(), topic_of)
        pid = [p for p in snap["punkte"].values() if p["name"] == "PLAN-gamma"][0]["id"]
        snap["texte"][pid] = [("plans/PLAN-gamma.md", "x" * (graph.FILE_MAX + 500), True)]
        text = boards.file_html(snap, pid, rd.display_text)
        self.assertIn("cut after", text)
        self.assertIn(graph.SOURCE_CUT, text)
        self.assertNotIn("x" * 1000, text)
        self.assertLess(len(text), graph.FILE_MAX + 20000)

# class TestA5Alter from test_gehirn.py
class TestA5Alter(Fixtur):
    def test_a5_lebt_zustand_altert_mit_dem_stand(self):
        self.assertEqual([graph.alive_state(a) for a in (0, 30, 31, 120, 121, None, -1)], ["fresh", "fresh", "quiet", "quiet", "old", "none", "none"])
        self.assertEqual(graph.alive_state(20, minutes_offset=11), "quiet")  # the snapshot's own age counts
        self.assertEqual(graph.alive_state(100, minutes_offset=21), "old")
        d = json.loads(graph.data_json(self.snap, rd.redact, minutes_offset=0))
        eins = [p for p in d["punkte"] if p["n"] == "build-one"][0]
        self.assertEqual(eins["l"], "fresh")
        d = json.loads(graph.data_json(self.snap, rd.redact, minutes_offset=40))
        self.assertEqual([p for p in d["punkte"] if p["n"] == "build-one"][0]["l"], "quiet")

# class TestA7Markup from test_gehirn.py
class TestA7Markup(unittest.TestCase):
    def test_a7_skript_ohne_html_senke(self):
        js = (STATIC / "gehirn.js").read_text(encoding="utf-8")
        code = "\n".join(z for z in js.split("\n") if not z.lstrip().startswith("//"))
        for senke in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setAttribute(\"on"):
            self.assertNotIn(senke, code, senke)
        self.assertIn('.nodeLabel(function () { return null; })', code)  # force-graph's own (HTML) tooltip is off ...
        self.assertIn('.linkLabel(function () { return null; })', code)
        self.assertNotIn('"name"', code)  # ... and its default accessor `name` finds nothing: the points carry `n`
        self.assertIn("textContent", code)  # twin: text does get written, as text

    def test_s1_skript_tooltip_nur_ueber_textcontent_und_linien_haken(self):
        js = (STATIC / "gehirn.js").read_text(encoding="utf-8")
        code = "\n".join(z for z in js.split("\n") if not z.lstrip().startswith("//"))
        self.assertEqual(set(re.findall(r"\btip\.(\w+)\s*=(?!=)", code)), {"hidden", "textContent"})  # no other property of the tooltip is ever assigned ...
        self.assertEqual(set(re.findall(r"\btip\.style\.(\w+)\s*=(?!=)", code)), {"left", "top"})
        self.assertEqual(code.count("tip.textContent = "), 1)  # ... and the text is written in exactly one place
        self.assertIn("tip.textContent = text;", code)
        for haken in (".onLinkHover(", ".onLinkClick(", ".linkDirectionalArrowLength(", ".linkLineDash(", ".linkColor(", ".onNodeHover("):
            self.assertEqual(code.count(haken), 1, haken)  # each hook is set exactly once
        self.assertIn('showTip(lineText(l), "line");', code)  # the line tooltip goes through the same text-only function as the point one

# class TestA11Last from test_gehirn.py
class TestA11Last(Fixtur):
    def test_a11_hoechstens_ein_abruf_je_ttl(self):
        from gehirn import server
        self.assertEqual(graph.TTL, 600)
        clock, calls = [1000.0], []

        def builder():
            calls.append(1)
            return graph.build(self.roh, topics(), topic_of)
        cache = server.SnapshotCache(builder, graph.TTL, lambda: clock[0])
        for _ in range(6):
            cache.get()
        self.assertEqual(len(calls), 1)  # the graph is collected at most once per TTL
        clock[0] += graph.TTL + 5  # older than one TTL: the next view refreshes behind it
        cache.get()
        for _ in range(50):
            if len(calls) == 2:
                break
            time.sleep(0.05)
        self.assertEqual(len(calls), 2)
        self.assertEqual(server.App(str(self.root), "token-0123456789abcdef", set()).graph.ttl, graph.TTL)  # twin: the server uses the TTL of this module

    def test_a11_json_klein(self):
        roh = graph.data_json(self.snap, rd.redact)
        self.assertLess(len(roh), graph.JSON_MAX)
        # S1 §6) CHANGED the old contract "no file text in the browser data": each line now carries w, the ONE line of the
        # file that is its reason (<= 160 characters, redacted). What must still stay out is everything else of the file.
        self.assertNotIn("alert('plan')", roh.decode())  # the other lines of PLAN-beta (here: markup) are not in the data ...
        self.assertNotIn("# Beta", roh.decode())
        self.assertEqual(roh.decode().count("Repo alder is being built"), 1)  # ... only its mention line, once, as the w of that line
        self.assertIn("PLAN-beta", roh.decode())

# class TestEinheiten from test_gehirn.py
class TestEinheiten(unittest.TestCase):
    JETZT = 1_791_000_000.0

    def test_ids_opak_stabil_und_ohne_namen(self):
        a = graph.point_id("a", "task:running/secret-name")
        self.assertRegex(a, r"^a[0-9a-f]{12}$")
        self.assertNotIn("secret", a)
        self.assertEqual(a, graph.point_id("a", "task:running/secret-name"))
        self.assertNotEqual(a, graph.point_id("a", "task:ready/secret-name"))
        self.assertTrue(boards.ID_RE.fullmatch(a))
        self.assertFalse(boards.ID_RE.fullmatch("../" + a))

    def test_erwaehnungen_und_regelmuster(self):
        rx = graph.rule_pattern({"arme", "kritik", "git-worktree"})
        text = "rule `arme`\nthe poor arme soul\nrules/kritik.md\nrule `git-worktree.md`\nkritik.md\nPLAN-arme.md\ndocs/arme.md\n"
        treffer = graph.mentions(text, {"PLAN-arme.md"}, {}, rx, graph.repo_pattern({"alder"}))
        self.assertEqual(treffer, [("r", "arme", 1), ("r", "kritik", 3), ("r", "git-worktree", 4), ("r", "kritik", 5), ("p", "PLAN-arme.md", 6)])
        repo = graph.repo_pattern({"alder"})
        self.assertEqual([m.group(1) for m in repo.finditer("alder and /srv/alder, not alder-wt or xalder")],
                         ["alder", "alder"])
        self.assertEqual(graph.mentions("PLAN-fehlt.md", {"PLAN-da.md"}, {}, None, None), [])  # only what exists gives a line

    def test_ringe_lage_fest(self):
        tmp = tempfile.mkdtemp(prefix="gehirn-ring-")
        self.addCleanup(shutil.rmtree, tmp, True)
        snap = graph.build(collect.collect(make_root(Path(tmp) / "k")), topics(), topic_of)
        for p in snap["punkte"].values():
            r = round((p["x"] ** 2 + p["y"] ** 2) ** 0.5)
            self.assertAlmostEqual(r, {0: 0, 1: 110, 2: 250, 3: 400, 4: 600, 5: 740}[p["ring"]], delta=1, msg=p["name"])
            self.assertEqual(p["ring"], {"m": 0, "r": 1, "t": 2, "g": 2, "p": 3}.get(p["sorte"], 5 if p.get("zustand") in graph.FINISHED_STATES else 4))

    def test_karte_link_nur_auf_tageskarte(self):
        tmp = Path(tempfile.mkdtemp(prefix="gehirn-karte-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        k = make_root(tmp / "k")
        self.assertIsNotNone(collect.collect(k)["tafeln"]["karte"])  # twin: the real card arrives
        (k / "boards/today.md").unlink()
        os.symlink(k / ".keys/key_file", k / "boards/today.md")  # a link in place of the card: never followed
        roh = collect.collect(k)
        self.assertIsNone(roh["tafeln"]["karte"])
        self.assertNotIn("SECRET-KEY", json.dumps(roh))

# class TestS1Linien from test_gehirn.py
class TestS1Linien(Fixtur):
    """Messlatte S1 of: every line of daten.json has a type k out of KANTEN, every file line a non-empty w, every w
    at most 160 characters AFTER redaction. The counts below were counted by hand from make_root (13 file lines + 1 theme line).
    Browser half (hover shows the type word, the foreign line stays text): tests/gehirn_browser_probe.py."""

    N_LINIEN, N_DATEI = 14, 13

    TYPEN_SOLL = {"centre": 4, "rule": 2, "refers-to": 1, "repo": 2, "builds-on": 4, "topic": 1}  # by hand, per type

    def daten(self):
        return json.loads(graph.data_json(self.snap, rd.redact))

    def snapshot_with(self, aendere):
        """A snapshot of a fixture the test changes first: aendere(root) writes files, returns (snap, daten)."""
        tmp = tempfile.mkdtemp(prefix="gehirn-s1-")
        self.addCleanup(shutil.rmtree, tmp, True)
        k = make_root(Path(tmp) / "k")
        aendere(k)
        snap = graph.build(collect.collect(k), topics(), topic_of)
        return snap, json.loads(graph.data_json(snap, rd.redact))

    @staticmethod
    def linie(snap, daten, von, nach):
        namen = {p["id"]: p["n"] for p in daten["punkte"]}
        treffer = [l for l in daten["linien"] if namen[l["q"]] == von and namen[l["z"]] == nach]
        assert len(treffer) == 1, (von, nach, treffer)
        return treffer[0]

    def test_s1_jede_linie_hat_k_aus_kanten(self):
        d = self.daten()
        gueltig = set(graph.LINE_TYPE_RULES.values()) | {graph.UNKNOWN_TYPE}
        self.assertEqual(len(d["linien"]), self.N_LINIEN)  # the count itself is checked against the hand count ...
        mit_k = [l for l in d["linien"] if l.get("k") in gueltig]
        print("\n  line types: %d of %d lines have a type from the table" % (len(mit_k), len(d["linien"])), file=sys.stderr)
        self.assertEqual(len(mit_k), self.N_LINIEN)  # N von N
        je_typ = {}
        for l in d["linien"]:
            je_typ[l["k"]] = je_typ.get(l["k"], 0) + 1
        self.assertEqual(je_typ, self.TYPEN_SOLL)  # ... and so is the split by type (twin: not all lines are "nennt")
        self.assertEqual(self.snap["zahlen"]["unbekannt"], 0)
        self.assertEqual(set(graph.LINE_TYPES), gueltig)  # every type the table can give has a word and a dash pattern, and vice versa
        self.assertEqual(d["typen"], {k: [w, list(s)] for k, (w, s) in graph.LINE_TYPES.items()})
        self.assertEqual(len({tuple(s) for _w, s in graph.LINE_TYPES.values()}), len(graph.LINE_TYPES))  # colour alone must not carry a type: patterns differ

    def test_s1_kanten_tabelle_reihenfolge_und_fallback(self):
        faelle = [("a", "p", "file", "builds-on"), ("p", "p", "file", "refers-to"), ("a", "r", "file", "rule"), ("p", "r", "file", "rule"),
                  ("r", "r", "file", "rule"), ("a", "g", "file", "repo"), ("p", "g", "file", "repo"), ("r", "g", "file", "repo"),
                  ("m", "r", "file", "centre"), ("m", "g", "file", "centre"), ("m", "p", "file", "centre"),  # the centre wins over "*"->r / "*"->g
                  ("a", "t", "topic", "topic"),
                  ("r", "p", "file", "names"), ("g", "p", "file", "names"), ("a", "t", "file", "names"), ("a", "a", "file", "names")]  # nobody planned these
        falsch = [f for f in faelle if graph.line_type(*f[:3]) != f[3]]
        self.assertEqual(falsch, [])  # N von N

    def test_s1_unbekanntes_paar_heisst_nennt_und_wird_gezaehlt(self):
        def regel_nennt_plan(k):
            schreibe(k / "rules/safety.md", "# Safety\nsee rule `review` and PLAN-alpha.md\n")
        snap, d = self.snapshot_with(regel_nennt_plan)
        self.assertEqual(snap["zahlen"]["unbekannt"], 1)
        l = self.linie(snap, d, "safety", "PLAN-alpha")
        self.assertEqual((l["k"], l["f"]), ("names", "rules/safety.md:2"))
        self.assertIn("PLAN-alpha.md", l["w"])
        self.assertEqual(self.linie(snap, d, "safety", "review")["k"], "rule")  # twin: the known pair of the same file keeps its type
        self.assertEqual(self.snap["zahlen"]["unbekannt"], 0)  # twin: the unchanged fixture has none

    def test_s1_w_jede_datei_linie_nicht_leer_und_hoechstens_160(self):
        d = self.daten()
        self.assertEqual(graph.WHY_MAX, 160)  # the limit of the Messlatte, not a value derived from the code under test
        datei = [l for l in d["linien"] if l["k"] != "topic"]
        self.assertEqual(len(datei), self.N_DATEI)
        leer = [l for l in datei if not l["w"]]
        print("\n  excerpts: %d of %d file lines are not empty; %d of %d have at most 160 characters" % (
            len(datei) - len(leer), len(datei), sum(1 for l in d["linien"] if len(l["w"]) <= 160), len(d["linien"])), file=sys.stderr)
        self.assertEqual(leer, [])  # N von N
        self.assertEqual([l for l in d["linien"] if not 0 < len(l["w"]) <= 160], [])  # N von N, the theme line included
        # the excerpt is the line of the file, read again independently (short lines: whole, only whitespace cleaned)
        wurzeln = {"RULES.md": self.root, "rules": self.root, "PLAN-": self.root / "plans"}
        for l in datei:
            pfad = next((w / l["f"].rsplit(":", 1)[0] for k, w in wurzeln.items() if l["f"].startswith(k)), self.root / "tasks" / l["f"].rsplit(":", 1)[0])
            echt = pfad.read_text(encoding="utf-8").split("\n")[int(l["f"].rsplit(":", 1)[1]) - 1]
            self.assertEqual(l["w"], " ".join(echt.split()), l["f"])
        thema = [l for l in d["linien"] if l["k"] == "topic"][0]
        self.assertIn("name rule", thema["w"])  # the sentence of the name rule

    def test_s1_w_lange_zeile_wird_um_den_treffer_gekuerzt(self):
        zeile = "x" * 20 + " " + "Anfang " * 15 + "siehe PLAN-gamma.md dazu " + "Ende " * 100
        self.assertGreater(len(zeile), 500)
        def lang(k):
            schreibe(k / "tasks/running/lang-eins/TASK.md", "# lang\n" + zeile + "\n")
        snap, d = self.snapshot_with(lang)
        l = self.linie(snap, d, "lang-eins", "PLAN-gamma")
        self.assertLessEqual(len(l["w"]), 160)
        self.assertIn("PLAN-gamma.md", l["w"])  # the mention is inside the excerpt although it stands after column 100
        self.assertTrue(l["w"].startswith("…") and l["w"].endswith("…"), l["w"])  # both cuts are marked
        self.assertEqual(l["f"], "running/lang-eins/TASK.md:2")

        def riese(k):  # one 60 KB line with two mentions in the middle: too long to be redacted whole -> NO excerpt, never raw text
            schreibe(k / "tasks/running/riese-eins/TASK.md", "# riese\n" + "Blubb " * 5000 + " PLAN-beta.md PLAN-gamma.md " + "Rest " * 5000 + "\n")
        snap, d = self.snapshot_with(riese)
        for ziel in ("PLAN-beta", "PLAN-gamma"):
            w = self.linie(snap, d, "riese-eins", ziel)["w"]
            self.assertEqual(w, graph.TOO_LONG)
            self.assertNotIn("Blubb", w)
            self.assertNotIn("Rest", w)

        def knapp(k):  # twin: a line just under W_ZEILE still gets its excerpt around the mention
            zeile = "Anfang " * 300 + " PLAN-beta.md " + "Ende " * 300
            assert 1000 < len(zeile) <= graph.LINE_MAX
            schreibe(k / "tasks/running/knapp-eins/TASK.md", "# knapp\n" + zeile + "\n")
        snap, d = self.snapshot_with(knapp)
        w = self.linie(snap, d, "knapp-eins", "PLAN-beta")["w"]
        self.assertIn("PLAN-beta.md", w)
        self.assertLessEqual(len(w), 160)
        self.assertTrue(w.startswith("…") and w.endswith("…"), w)

    M = "PLAN-alpha.md"

    R40 = "Q7xR2mK9pL4vN8tB3sW6yH1jF5dG0cZ2aE7uT9oI"  # a made-up key tail: upper, lower, digit, no "sk" in it

    KEY = "sk-ant-api03-" + R40

    @classmethod
    def b1_zeile(cls, vorspann, geheim, schnitt_im_geheimnis):
        """vorspann + geheim + filler + mention, so that the old front cut falls `schnitt_im_geheimnis` characters into the secret."""
        c = len(vorspann) + schnitt_im_geheimnis
        n = c + graph.LEAD_IN + 1 - (len(vorspann) + len(geheim)) - 2
        assert n >= 1, "filler too short"
        return vorspann + geheim + " " + "w" * n + " " + cls.M

    def b1_faelle(self):
        return [("password", self.b1_zeile("Router access: ", "Password: hunter2secret", len("Password: ")), "hunter2secret"),
                ("schluessel", self.b1_zeile("KEY ", self.KEY, len(self.KEY) - 27), self.R40[-27:]),
                ("telefon", self.b1_zeile("Call Ms Example ", "+49 171 3920002", len("+49 ")), "171 3920002"),
                ("geo", self.b1_zeile("Farm lies at ", "52.520008, 13.404954", len("52.520008, ")), "13.404954")]

    def b1_daten(self, faelle):
        def schreibe_faelle(k):
            for name, zeile, _sichtbar in faelle:
                schreibe(k / ("tasks/running/b1-%s/TASK.md" % name), "# %s\n%s\n" % (name, zeile))
        snap, d = self.snapshot_with(schreibe_faelle)
        return snap, d, {name: self.linie(snap, d, "b1-" + name, "PLAN-alpha")["w"] for name, _z, _s in faelle}

    def test_s1_b1_vorderschnitt_zeigt_kein_geheimnis_N_von_N(self):
        faelle = self.b1_faelle()
        snap, d, w = self.b1_daten(faelle)
        lecks = [name for name, _z, sichtbar in faelle if sichtbar in w[name]]
        print("\n  leaks in excerpts: %d of %d cases" % (len(lecks), len(faelle)), file=sys.stderr)
        self.assertEqual(lecks, [])
        for name, zeile, sichtbar in faelle:
            self.assertIn(sichtbar, zeile)  # twin: the secret IS in the raw line ...
            self.assertIn(self.M, w[name])  # ... and the mention is still inside the excerpt
            self.assertLessEqual(len(w[name]), graph.WHY_MAX)
            self.assertNotIn(sichtbar, boards.file_html(snap, self.punkt_id(d, "b1-" + name), rd.display_text))  # control arm: the full view redacts it too

    def test_s1_b1_zwilling_ohne_schnitt_im_geheimnis_bleibt_geschwaerzt(self):
        faelle = [("zwilling", "Access: Password: hunter2secret, see " + self.M, "hunter2secret")]
        _snap, _d, w = self.b1_daten(faelle)
        self.assertNotIn("hunter2secret", w["zwilling"])
        self.assertIn("Password: [redacted]", w["zwilling"])  # the probe sees redaction at all

    def test_s1_b1_hinterschnitt_zeigt_keinen_schluesselrest(self):
        # The old back cut (400 raw characters of the excerpt) fell inside a key and left 18 characters of it, below the 19 that the key pattern needs.
        # It only shows when a long block before it shrinks to "[key]" (> 240 characters saved): 363 characters of a mixed block.
        block = ("aB3dE5gH7jK9mN1pQ3sT5vX7zC9bD1fG3hJ5kL7nP9rS1uW3yA5cE7gI9lM1oQ3tV5xZ7bD9eF1hK3mP5qS7vY9aC1dG3iL5nR7sU9wB1eH3kN5pT7"
                 * 5)[:363]
        zeile = self.M + " " + block + " KEY " + self.KEY
        self.assertEqual(zeile.index("sk-ant"), 400 - 18)  # geometry: the old cut at 400 leaves exactly "sk-ant-api03-Q7xR2"
        _snap, _d, w = self.b1_daten([("hinten", zeile, self.R40[:5])])
        self.assertNotIn(self.R40[:5], w["hinten"])
        self.assertNotIn("sk-ant-api", w["hinten"])
        self.assertIn("[key]", w["hinten"])
        self.assertIn(self.M, w["hinten"])

    def test_s1_r1_monsterzeile_wird_nie_als_roher_ausschnitt_gezeigt_e2e(self):
        # Before: a monster line was windowed on RAW text and that window leaked (see test_s1_t5_*). Now it is kept as "" and shows ZU_LANG.
        zeile_a = "w" * 1500 + " Password: hunter2secret " + "w" * 1500 + " " + self.M + " " + "w" * 1500
        schluessel = self.KEY[:18]
        zeile_b = self.M + " " + "w" * 2100 + " KEY " + schluessel + "xxxxxx " + "w" * 2100
        self.assertGreater(len(zeile_a), graph.LINE_MAX)
        self.assertGreater(len(zeile_b), graph.LINE_MAX)
        _snap, _d, w = self.b1_daten([("r1-anfang", zeile_a, "hunter2secret"), ("r1-ende", zeile_b, self.R40[:5])])
        lecks = [n for n, s_ in (("r1-anfang", "hunter2secret"), ("r1-ende", self.R40[:5])) if s_ in w[n]]
        print("\n  leaks in excerpts (end to end): %d of 2 cases" % len(lecks), file=sys.stderr)
        self.assertEqual(lecks, [])
        self.assertEqual(w["r1-anfang"], graph.TOO_LONG)
        self.assertEqual(w["r1-ende"], graph.TOO_LONG)

    LONG_CASES = None

    @classmethod
    def t5_faelle(cls):
        if cls.LONG_CASES is None:
            rng = random.Random(7)
            import base64 as _b64
            b64 = _b64.b64encode(bytes(rng.randrange(256) for _ in range(1400))).decode()
            hexa = "".join(rng.choice("0123456789abcdef") for _ in range(1800))
            ziffern = "".join(rng.choice("0123456789") for _ in range(1800))
            cls.LONG_CASES = [("a900", "a" * 900 + "secrettail900"), ("a1800", "a" * 1800 + "secrettail1800"),  # own tails: a leak is blamed on the right case
                             ("a5000", "a" * 5000 + "secrettail5000"), ("hex1800", hexa), ("ziffern1800", ziffern), ("b64", b64),
                             ("hex4500", "".join(rng.choice("0123456789abcdef") for _ in range(4500)))]
        return cls.LONG_CASES

    def t5_daten(self):
        faelle = self.t5_faelle()
        zeilen = {name: "Password: " + geheim + " " + self.M + " " for name, geheim in faelle}

        def schreibe_faelle(k):
            for name, zeile in zeilen.items():
                schreibe(k / ("tasks/running/t5-%s/TASK.md" % name), "# %s\n%s\n" % (name, zeile))
        snap, d = self.snapshot_with(schreibe_faelle)
        return snap, d, zeilen, {name: self.linie(snap, d, "t5-" + name, "PLAN-alpha")["w"] for name, _g in faelle}

    def test_s1_t5_langes_geheimnis_ohne_leerzeichen_leckt_nirgends_N_von_N(self):
        snap, d, zeilen, w = self.t5_daten()
        roh_json = graph.data_json(snap, rd.redact).decode("utf-8", "replace")      # everything that reaches the browser: hover, title, tooltip, panel
        lecks = []
        for name, geheim in self.t5_faelle():
            for stueck in (geheim[-20:], geheim[-60:-20], geheim[len(geheim) // 2:len(geheim) // 2 + 20], geheim[:20]):
                # in the case's own excerpt every piece counts; in the JSON of ALL cases only pieces that are not a bare run of one letter (a leaking
                # `a`-case would otherwise be blamed on its neighbour)
                if stueck in w[name] or (len(set(stueck)) > 4 and stueck in roh_json):
                    lecks.append(name)
                    break
        print("\n  leaks in excerpts and JSON: %d of %d cases" % (len(lecks), len(zeilen)), file=sys.stderr)
        self.assertEqual(lecks, [])
        # control arm 1: the page's own redaction hides each of these lines whole (so the cases really are "a redactable secret")
        for name, geheim in self.t5_faelle():
            self.assertNotIn(geheim[-30:], rd.redact(zeilen[name]), name)
        # control arm 2: the excerpt is not simply always empty -- up to W_ZEILE it shows the redacted line with the mention, above it the placeholder
        for name, _g in self.t5_faelle():
            if len(zeilen[name].strip()) <= graph.LINE_MAX:
                self.assertIn("[redacted]", w[name], name)
                self.assertIn(self.M, w[name], name)
            else:
                self.assertEqual(w[name], graph.TOO_LONG, name)
        self.assertTrue(any(w[n] == graph.TOO_LONG for n in w) and any("[redacted]" in w[n] for n in w))
        self.assertIn("too long", graph.TOO_LONG)  # the placeholder says why there is no excerpt (an empty text would look like a broken page)

    def test_s1_t5_ausschnitt_selbst_verweigert_zu_lange_zeilen(self):
        # the belt in `ausschnitt`: even if a raw line of any length is handed in, no piece of it comes out
        lang = "Password: " + "ab12" * 2000 + " " + self.M
        self.assertGreater(len(lang), graph.LINE_MAX)
        w = graph.excerpt({"w": lang, "wp": lang.index(self.M), "wv": False, "wh": False}, rd.redact)
        self.assertEqual(w, graph.TOO_LONG)
        kurz = "Password: " + "ab12" * 20 + " " + self.M                              # twin: a short line IS shown (redacted)
        w2 = graph.excerpt({"w": kurz, "wp": kurz.index(self.M), "wv": False, "wh": False}, rd.redact)
        self.assertIn("[redacted]", w2)
        self.assertIn(self.M, w2)
        self.assertEqual(graph.finding_line(lang, lang.index(self.M)), ("", 0, False, False))
        self.assertEqual(graph.finding_line(kurz, kurz.index(self.M))[0], kurz)

    def test_s1_r1_fensteranfang_zeigt_keinen_geheimnisrest(self):
        # window starts inside "Password: hunter2secret" (the marker is gone), the mention is next to that start: the old text showed the value
        zeile = "hunter2secret " + "w" * 8 + " " + self.M
        l = {"w": zeile, "wp": zeile.index(self.M), "wv": True, "wh": False}
        w = graph.excerpt(l, rd.redact)
        print("\n  front cut: w=%r" % w, file=sys.stderr)
        self.assertNotIn("hunter2secret", w)
        self.assertTrue(w)
        zwilling = dict(l, wv=False)  # twin: the same text from the real start of a line is shown (the probe sees the text at all)
        self.assertIn("hunter2secret", graph.excerpt(zwilling, rd.redact))

    def test_s1_r1_fensterende_zeigt_keinen_schluesselrest(self):
        # window ends after 18 characters of a key ("sk-ant-api03-Q7xR2") (below the 19 the key pattern needs, so nothing is redacted), the mention is next to that end
        teil = self.KEY[:18]
        zeile = self.M + " " + "w" * 8 + " KEY " + teil
        l = {"w": zeile, "wp": 0, "wv": False, "wh": True}
        w = graph.excerpt(l, rd.redact)
        print("\n  back cut: w=%r" % w, file=sys.stderr)
        self.assertNotIn(self.R40[:5], w)
        self.assertNotIn("sk-ant", w)
        self.assertTrue(w)
        zwilling = dict(l, wh=False)
        self.assertIn(self.R40[:5], graph.excerpt(zwilling, rd.redact))

    @staticmethod
    def punkt_id(daten, name):
        return next(p["id"] for p in daten["punkte"] if p["n"] == name)

    def test_s1_steuerzeichen_und_bidi_stehen_nicht_im_w(self):
        def bidi(k):
            schreibe(k / "tasks/running/bidi-eins/TASK.md",
                     "# b\nPLAN-alpha.md\u202e gnirts\u200b\u2066 \x00\x1b[31mrot\tTab\x7f ende\n")
        snap, d = self.snapshot_with(bidi)
        w = self.linie(snap, d, "bidi-eins", "PLAN-alpha")["w"]
        for z in ("\u202e", "\u200b", "\u2066", "\x00", "\x1b", "\x7f", "\t"):
            self.assertNotIn(z, w, repr(z))
        self.assertIn("gnirts", w)  # twin: the readable text stays
        self.assertIn("rot Tab", w)

    def e1_daten(self, dateien):
        """dateien: {name: TASK.md text}; returns (snap, daten, {name: w of the line name -> PLAN-alpha, or None})."""
        def schreibe_alle(k):
            for name, text in dateien.items():
                schreibe(k / ("tasks/running/%s/TASK.md" % name), text)
        snap, d = self.snapshot_with(schreibe_alle)
        return snap, d, {name: self.linie(snap, d, name, "PLAN-alpha")["w"] for name in dateien}

    def test_s1_e1_mehrzeiler_geheimnis_leckt_weder_im_graph_json_noch_im_hover(self):
        geheim = "SYNTHETIC_SECRET_73920"
        snap, d, w = self.e1_daten({
            "e1-mehr": "# e1\nPassword:\n%s %s\n" % (geheim, self.M),
            "e1-leerzeilen": "# e1\nPassword:\n\n\n  \n%s %s\n" % (geheim, self.M),
            "e1-token": "# e1\nbitte Token =\n%s %s\n" % (geheim, self.M),
            "e1-zwilling": "# e1\nNote:\nOrdinary text %s\n" % self.M})     # twin: a normal second line stays readable
        roh_json = graph.data_json(snap, rd.redact).decode("utf-8", "replace")
        print("\n  leak in JSON and excerpts: %s" % ("yes" if geheim in roh_json else "no"), file=sys.stderr)
        self.assertNotIn(geheim, roh_json)                  # the whole browser data, not only w
        for name in ("e1-mehr", "e1-leerzeilen", "e1-token"):
            self.assertNotIn(geheim, w[name], name)
            self.assertIn("[redacted]", w[name], name)    # redacted, not replaced by a placeholder: the mention is still shown
            self.assertIn(self.M, w[name], name)
        self.assertIn("Ordinary text", w["e1-zwilling"])
        self.assertNotIn("[redacted]", w["e1-zwilling"])
        for name in ("e1-mehr", "e1-leerzeilen"):           # twin: the raw snapshot line DOES hold the value (it is the redaction in daten_json that removes it),
            roh = [l for l in snap["linien"] if l["f"].startswith("running/%s" % name)]
            self.assertIn(geheim, roh[0]["w"])              # and the page's own file view hides it too (control arm)
            self.assertNotIn(geheim, boards.file_html(snap, self.punkt_id(d, name), rd.display_text))

    def test_s1_e1_schwaerzung_die_zeilen_verschluckt_zeigt_platzhalter_nie_eine_haelfte(self):
        # a pair of coordinates over a line break is ONE match for the page's redaction: the line break is gone, the lines of that source can not be told
        # apart any more -> every line of it shows KONTEXT_VERBORGEN. The source next to it (no such match) keeps its excerpt.
        snap, d, w = self.e1_daten({
            "e1-geo": "# e1\nFarm near 52.520008,\n13.404954 siehe %s\n" % self.M,
            "e1-ohne": "# e1\nFarm near Elmwood siehe %s\n" % self.M})
        roh_json = graph.data_json(snap, rd.redact).decode("utf-8", "replace")
        for teil in ("52.520008", "13.404954"):
            self.assertNotIn(teil, roh_json)
        self.assertEqual(w["e1-geo"], graph.CONTEXT_HIDDEN)
        self.assertIn("Farm near Elmwood siehe", w["e1-ohne"])    # control arm: the placeholder is not shown for everything
        self.assertEqual(graph.context_lines("a\n52.520008,\n13.404954", rd.redact), None)
        self.assertEqual(graph.context_lines("a\nb\n", rd.redact), ["a", "b", ""])

    def test_s1_e1_access_token_und_nullbreite_im_merkwort_werden_geschwaerzt(self):
        for roh, geheim in (("access_token=SYNTH_TOK_8841 und mehr", "SYNTH_TOK_8841"), ("api_key = SYNTH_KEY_7713", "SYNTH_KEY_7713"),
                            ("Pass\u200bword: hunter2secret", "hunter2secret"), ("Pa\u2060ss\u00adword:\u200b hunter2secret", "hunter2secret"),
                            ("TOKEN\u202e=hunter2secret", "hunter2secret")):
            self.assertNotIn(geheim, rd.redact(roh), roh)
            self.assertNotIn(geheim, rd.display_text(roh), roh)
        for unveraendert in ("tokenizer=x", "Die Tokens: 5", "Passwordmanager: bitwarden", "Gerät, Ereignis Nr. 5"):    # twin: the wider match does not eat ordinary words
            self.assertEqual(rd.redact(unveraendert), unveraendert)
        snap, d, w = self.e1_daten({
            "e1-at": "# e1\naccess_token=SYNTH_TOK_8841 %s\n" % self.M,
            "e1-zw": "# e1\nPass\u200bword: hunter2secret %s\n" % self.M})
        for name, geheim in (("e1-at", "SYNTH_TOK_8841"), ("e1-zw", "hunter2secret")):
            self.assertNotIn(geheim, w[name], name)
            self.assertIn("[redacted]", w[name], name)
            self.assertNotIn(geheim, boards.file_html(snap, self.punkt_id(d, name), rd.display_text), name)
        self.assertNotIn("\u200b", w["e1-zw"])

    def test_s1_e1_grenze_w_zeile_genau_vier_tausend_zeichen_gezeigt_vier_tausend_eins_platzhalter(self):
        # A mutant "limit 4000 -> 3999" survived: nothing pinned the exact character. Exactly W_ZEILE characters are redacted whole and shown,
        # one more is the placeholder.
        def zeile(n):
            kopf = "Password: abc123 " + self.M + " "
            return kopf + "w" * (n - len(kopf))
        self.assertEqual(graph.LINE_MAX, 4000)
        snap, d, w = self.e1_daten({"e1-g4000": "# e1\n%s\n" % zeile(4000), "e1-g4001": "# e1\n%s\n" % zeile(4001), "e1-g3999": "# e1\n%s\n" % zeile(3999)})
        for name in ("e1-g3999", "e1-g4000"):
            self.assertIn("[redacted]", w[name], name)
            self.assertIn(self.M, w[name], name)
            self.assertNotEqual(w[name], graph.TOO_LONG, name)
        self.assertEqual(w["e1-g4001"], graph.TOO_LONG)
        self.assertNotIn("abc123", graph.data_json(snap, rd.redact).decode())

    def test_s1_h3_ausschnitte_werden_je_snapshot_nur_einmal_geschwaerzt_und_ungeschnittene_monster_zeilen_nie(self):
        marke = "EINMALIG_H3_MARKE"
        monster = "a_" * 2500                                                        # 5000 characters: over W_ZEILE
        snap, _d, w = self.e1_daten({"e1-h3": "# e1\nPassword:\n%s %s\n%s\n" % (marke, self.M, monster),
                                   "e1-h3-k": "# e1\nPassword:\n%s %s\n" % (marke, self.M)})
        self.assertEqual(w["e1-h3"], graph.CONTEXT_HIDDEN)
        self.assertIn("[redacted]", w["e1-h3-k"])
        aufrufe = []

        def zaehlend(t):
            aufrufe.append(t)
            return rd.redact(t)
        erst = graph.data_json(snap, zaehlend)
        n1 = sum(marke in t for t in aufrufe)
        self.assertGreater(n1, 0)                                                    # the first request does the work ...
        self.assertTrue(all(monster not in t for t in aufrufe))                      # ... but unsafe source context never enters a regex
        del aufrufe[:]
        zweit = graph.data_json(snap, zaehlend)
        self.assertEqual(sum(marke in t for t in aufrufe), 0)                        # ... the second one finds the finished excerpts
        self.assertEqual(erst, zweit)
        fremd = graph.data_json(snap, rd.redact)                                   # another redaction function: nothing taken over from the first
        self.assertEqual(erst, fremd)

    def test_s1_f3_d1_merkwort_am_ende_einer_riesenzeile_schwaerzt_den_wert_der_folgezeile(self):
        # before: a line over W_ZEILE entered the context as the bare "…", the marker word at its end was gone and the value in the NEXT line (which is shown)
        # stood in the hover. Fix4 fails closed: a finite suffix cannot preserve every pattern.
        snap, d, w = self.e1_daten({
            "f3-a": "# f3\n%s\nSECRET_D1_A %s\n" % ("x" * 4100 + " Password:", self.M),
            "f3-a2": "# f3\n%s\nSECRET_D1_B %s\n" % ("wort " * 900 + "token =", self.M),
            "f3-k": "# f3\n%s\nSECRET_D1_K %s\n" % ("x" * (4000 - len(" Password:")) + " Password:", self.M),    # control: exactly W_ZEILE (kept whole)
            "f3-zw": "# f3\n%s\nOrdinary text %s\n" % ("x" * 4100 + " Note:", self.M),                      # twin: the long line ends harmlessly
            "f3-mitte": "# f3\n%s\nOrdinary text %s\n" % ("Password: abc " + "y" * 4100 + " ende", self.M),
            "f3-kurz": "# f3\nNote:\nOrdinary text %s\n" % self.M})  # complete short context stays readable
        roh_json = graph.data_json(snap, rd.redact).decode("utf-8", "replace")
        for g in ("SECRET_D1_A", "SECRET_D1_B", "SECRET_D1_K"):
            self.assertNotIn(g, roh_json)
        self.assertIn("[redacted]", w["f3-k"])
        self.assertIn(self.M, w["f3-k"])
        for name in ("f3-a", "f3-a2", "f3-zw", "f3-mitte"):
            self.assertEqual(w[name], graph.CONTEXT_HIDDEN, name)
        self.assertIn("Ordinary text", w["f3-kurz"])
        self.assertIn(self.M, w["f3-kurz"])
        rot = graph.context_lines("a_" * 32000 + " Password:\nWERT_D1\nende", rd.redact)
        self.assertIsNone(rot)  # no raw suffix and no unbounded regex call

    def test_s1_f3_d2_telefon_und_koordinaten_hinter_dem_merkwort_bleiben_nicht_zur_haelfte_stehen(self):
        for roh, teile in (("Token =\n+49 171 3920001 siehe", ("171", "3920001")), ("Token = +49 171 3920001 siehe", ("171", "3920001")),
                           ("Password:\n52.520008, 13.404954 siehe", ("52.520008", "13.404954")), ("secret: 52.520008, 13.404954 siehe", ("52.520008", "13.404954")),
                           ("api_key=+49 (171) 392-0003", ("171", "0003")), ("bearer\n52.520008 / 13.404954", ("52.520008", "13.404954"))):
            for f in (rd.redact, rd.display_text):
                for teil in teile:
                    self.assertNotIn(teil, f(roh), (roh, teil))
        # twins: the specific patterns still work alone, the marker pattern still redacts an ordinary value
        self.assertEqual(rd.redact("Ruf +49 171 3920001 morgen"), "Ruf [phone] morgen")
        geo = rd.redact("bei 52.520008, 13.404954 dort")           # the placeholder is a bracketed word
        self.assertTrue(geo.startswith("bei [") and geo.endswith("] dort") and "5" not in geo and "13." not in geo, geo)
        self.assertEqual(rd.redact("Password: hunter2 ok"), "Password: [redacted] ok")
        snap, d, w = self.e1_daten({
            "f3-tel": "# f3\nToken =\n+49 171 3920001 %s\n" % self.M,
            "f3-geo": "# f3\nPassword:\n52.520008, 13.404954 %s\n" % self.M,
            "f3-tel1": "# f3\nToken = +49 171 3920001 %s\n" % self.M})
        roh_json = graph.data_json(snap, rd.redact).decode("utf-8", "replace")
        for teil in ("3920001", "171", "52.520008", "13.404954"):
            self.assertNotIn(teil, roh_json, teil)
        for name in ("f3-tel", "f3-geo", "f3-tel1"):
            self.assertIn(self.M, w[name], name)
            self.assertIn("[redacted]", w[name], name)
            self.assertNotIn("3920001", boards.file_html(snap, self.punkt_id(d, name), rd.display_text), name)
            self.assertNotIn("13.404954", boards.file_html(snap, self.punkt_id(d, name), rd.display_text), name)

    def test_s1_f3_d3_kontext_wird_ueber_snapshots_hinweg_gemerkt_aber_nie_veraltet(self):
        graph._context_memory.clear()
        graph._context_memory_chars[0] = 0
        self.addCleanup(graph._context_memory.clear)
        self.addCleanup(setattr, graph, "CONTEXT_MEMORY_MAX_ENTRIES", graph.CONTEXT_MEMORY_MAX_ENTRIES)
        self.addCleanup(setattr, graph, "CONTEXT_MEMORY_MAX_CHARS", graph.CONTEXT_MEMORY_MAX_CHARS)
        a_text, marke = "# f3\nPassword:\nSECRET_D3_EINS %s\n", "NORMALE_D3_MARKE"
        texte = {"f3-d3a": a_text % self.M, "f3-d3b": "# f3\n%s %s\n" % (marke, self.M)}
        aufrufe = []

        def zaehlend(t):
            aufrufe.append(t)
            return rd.redact(t)

        def ganze_quelle(geheim):      # a call that redacts a WHOLE source text (several lines) holding this word
            return sum(1 for t in aufrufe if "\n" in t and geheim in t)
        snap1, _d, _w = self.e1_daten(texte)
        erst = graph.data_json(snap1, zaehlend)
        self.assertEqual((ganze_quelle("SECRET_D3_EINS"), ganze_quelle(marke)), (1, 1))        # the first snapshot does the work once per source
        del aufrufe[:]
        snap2, _d, _w = self.e1_daten(texte)                                                    # a NEW snapshot (new objects), the same files
        self.assertIsNot(snap2, snap1)
        snap2["stand"] = snap1["stand"]  # compare content/cache behavior, not the collector's advancing wall clock
        zweit = graph.data_json(snap2, zaehlend)
        self.assertEqual((ganze_quelle("SECRET_D3_EINS"), ganze_quelle(marke)), (0, 0))        # nothing redacted again
        self.assertEqual(erst, zweit)                                         # ... and exactly the same answer
        # one source changes: only that one is redacted anew, and the new content is what is shown (never the old one)
        del aufrufe[:]
        neu = dict(texte, **{"f3-d3a": (a_text % self.M).replace("SECRET_D3_EINS", "SECRET_D3_ZWEI")})
        snap3, _d, w3 = self.e1_daten(neu)
        dritt = graph.data_json(snap3, zaehlend).decode()
        self.assertEqual((ganze_quelle("SECRET_D3_ZWEI"), ganze_quelle(marke)), (1, 0))
        self.assertNotIn("SECRET_D3_ZWEI", dritt)
        self.assertNotIn("SECRET_D3_EINS", dritt)
        self.assertIn("[redacted]", w3["f3-d3a"])
        # another redaction function: nothing is taken over (E2 of the same family: a swapped function must redact on its own)
        fremd_aufrufe = []

        def fremd(t):
            fremd_aufrufe.append(t)
            return rd.redact(t)
        graph.data_json(snap2, fremd)
        self.assertGreaterEqual(sum(1 for t in fremd_aufrufe if "\n" in t and "SECRET_D3_EINS" in t), 1)
        nichts = graph.data_json(snap2, lambda t: t).decode()                                     # a function that redacts nothing must not be served from the cache of the real one
        self.assertIn("SECRET_D3_EINS", nichts)
        # the memory is bounded (the snapshot's own cache is dropped first, else the global one is not asked at all)
        graph._context_memory.clear()
        graph._context_memory_chars[0] = 0
        graph.CONTEXT_MEMORY_MAX_ENTRIES = 1
        snap2.pop("_kontext", None)
        graph.data_json(snap2, rd.redact)
        self.assertEqual(len(graph._context_memory), 1)
        graph.CONTEXT_MEMORY_MAX_ENTRIES = 2000
        graph.CONTEXT_MEMORY_MAX_CHARS = 10
        graph._context_memory.clear()
        graph._context_memory_chars[0] = 0
        snap2.pop("_kontext", None)
        graph.data_json(snap2, rd.redact)
        self.assertEqual((len(graph._context_memory), graph._context_memory_chars[0]), (0, 0))

    def test_s1_daten_json_bleibt_klein_und_typen_sind_fester_text(self):
        roh = graph.data_json(self.snap, rd.redact)
        self.assertLess(len(roh), graph.JSON_MAX)
        self.assertNotIn(b"<", roh)  # every angle bracket of the fixture's foreign text is escaped (\u003c) -- w included
        self.assertIn(b"builds on plan", roh)  # twin: the fixed type words arrive

# class TestS1Seite from test_gehirn.py
class TestS1Seite(Fixtur):
    """The page half of the legend: one button per sort and per type (so the script can filter), the colour variables and swatches exist."""

    def page(self):
        countdown = {"quelle": None, "ziel": None, "rest_text": "", "punkte": [], "meldungen": []}
        return boards.page_html(self.snap, rd.display_text_free, lambda m: "%d min" % m, lambda t, n=110: t, countdown, 0, 0.0, True, rd.redact_free)

    def test_s1_legende_knoepfe_je_sorte_und_typ(self):
        text = self.page()
        sorten = re.findall(r'<button type="button" class="gh-leg" data-sort="(\w)" aria-pressed="false">', text)
        typen = re.findall(r'<button type="button" class="gh-leg" data-type="([\w-]+)" aria-pressed="false">', text)
        self.assertEqual(sorten, ["m", "r", "t", "g", "p", "a"])
        self.assertEqual(typen, list(graph.LINE_TYPES))  # N von N, in the order of the table
        self.assertEqual(len(typen), 7)
        for k, (wort, _strich) in graph.LINE_TYPES.items():
            self.assertIn('<i class="gk gk-%s"></i>%s</button>' % (k, rd.display_text(wort, False)), text)
        self.assertIn('<button type="button" id="gh-names" aria-pressed="false">Names</button>', text)

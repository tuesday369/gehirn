# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the object card of a plan (gehirn.card, the route card/<point id>.json, the input counts and the withheld plan).

WHAT: sixteen checks (seed 7, now = demo.REFERENCE_NOW): the six questions answered from cards alone, the 154 states of 11 plans x 14 fields, the 12 counts
      of suggestions / braindumps, the age key, "no input text anywhere", "a withheld plan is nowhere", "its route answers like an invented id",
      nothing invented, two ids for one title, a crafted plan stays data, no origin of kind "decision", every bait hidden, redact before cut,
      the strict contract, a read-only route, a deterministic demo.
WHY SO: the expected values stand in the table of the order (kr-s9a) and were fixed before the code; they are written out below, not computed from the
        code under test. Every "nothing happens" check has a case in which it MUST happen (a planted input read, a planted file, a planted decision).
USAGE:  python3 -m unittest tests.test_card -v        (tests/mutation_probe_card.py turns eight pieces off, each must go red)
PITFALLS: the demo is built once for the class. Texts of the demo are invented; the baits are written in clear on purpose.
"""
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from gehirn import card, collect, demo, graph, redact, wall
from tests.support_server import Environment

NOW = demo.REFERENCE_NOW
FIELDS = card.FIELDS
LETTER = {"K": "known", "U": "unknown", "N": "not_applicable", "S": "stale", "C": "conflicting"}
MATRIX = {  # what, where, when, who, origin, purpose, links, progress, target, cost, eta, confidence, objections, missing
    "PLAN-alder-cache": "KUUUUKKUUUUUUU", "PLAN-birch-search": "KUUUUKKUUUUUUU", "PLAN-orinoco-report": "KUUUUKKUUUUUUU",
    "PLAN-rowan-export": "KUUUUKKUUUUUUU", "PLAN-tamarack-sync": "KUUUUKKUUUUUUU", "PLAN-danube-ingest": "KUUUUKKCUUUUUU",
    "PLAN-hazel-gauge": "KKKKKKKKKKKKKK", "PLAN-larch-gauge": "KKKUUKKUUUUSUU", "PLAN-maple-gauge": "KKKUUKKNNNUUUU",
    "PLAN-volga-crafted": "KUKUKKKKUUUUKU", "PLAN-willow-plain": "KUUUUUUUUUUUUU",
}
COUNTS = {  # plan -> (suggestions, braindumps), the table of the order
    "PLAN-alder-cache": (3, 1), "PLAN-birch-search": (2, 0), "PLAN-danube-ingest": (1, 1), "PLAN-orinoco-report": (0, 0), "PLAN-rowan-export": (1, 0),
    "PLAN-tamarack-sync": (0, 2), "PLAN-hazel-gauge": (1, 1), "PLAN-larch-gauge": (0, 0), "PLAN-maple-gauge": (0, 1), "PLAN-volga-crafted": (2, 0),
    "PLAN-willow-plain": (0, 0),
}
HIDDEN_STEM = "mekong-hidden"
HIDDEN_NAME = "PLAN-%s.md" % HIDDEN_STEM
PWNED = ("/tmp/kr-s9a-pwned", "/tmp/kr-s9a-pwned2")
INPUT_NAME_RE = re.compile(r"^(suggestion|braindump)-\d+\.md$")
redactor = redact.redact_free
INPUT_OPENS = []  # names of input files opened while RECORD_INPUT_OPENS is set; Python cannot remove an audit hook, so it stays and does nothing otherwise
RECORD_INPUT_OPENS = [False]


def _audit(event, args):
    if RECORD_INPUT_OPENS[0] and event == "open" and isinstance(args[0], (str, bytes)) and INPUT_NAME_RE.match(os.path.basename(os.fsdecode(args[0]))):
        INPUT_OPENS.append(os.fsdecode(args[0]))


sys.addaudithook(_audit)


def stand_text(now=NOW):
    return datetime.fromtimestamp(now.timestamp()).strftime("%F %H:%M:%S")  # the collector clock for the demo: local time, as time_text writes mtimes


def build_demo(base, seed=7):
    root = Path(base) / ("root-%d" % seed)
    root.mkdir(parents=True)
    info = demo.build(root, seed, NOW)
    return root, info


def snapshot_of(root):
    raw = collect.collect(root)
    raw["stand"] = stand_text()
    return graph.build(raw, wall.load_topics(Path(root) / "topics.txt"), wall.topic_of)


def by_name(cards_by_id):
    return {c["fields"]["what"]["value"]["name"]: c for c in cards_by_id.values()}


class Demo(unittest.TestCase):
    """One demo tree, one snapshot and the cards of it for the whole class."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="gh-card-", dir=os.environ.get("TMPDIR"))
        cls.root, cls.info = build_demo(cls.tmp)
        cls.snap = snapshot_of(cls.root)
        cls.cards = card.cards(cls.snap, redactor)
        cls.named = by_name(cls.cards)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


class Routes(Demo):
    """The same snapshot behind a real server (only the data source is the demo snapshot)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = Environment(graph=cls.snap)
        cls.env.app.root = str(cls.root)  # pulse.json and the work routes read the demo folder
        cls.cookie = cls.env.login()

    @classmethod
    def tearDownClass(cls):
        cls.env.close()
        super().tearDownClass()

    def get(self, path, cookie=True):
        return self.env.req("GET", path, cookie=self.cookie if cookie else None)

    def every_answer(self):
        """(label, status, body) of the page, data.json, pulse.json, the card of every plan, the file view of every point and the work window of every task."""
        out = []
        for label in ("", "/data.json", "/pulse.json"):
            status, text, _h = self.get("/gehirn" + label)
            out.append(("/gehirn" + label, status, text))
        for pid, point in self.snap["punkte"].items():
            routes = []
            if point["sorte"] == "p":
                routes.append("/card/%s.json" % pid)
            if point["sorte"] in ("m", "r", "p", "a"):
                routes.append("/file/%s" % pid)
            if point["sorte"] == "a":
                routes.append("/work/%s.json" % pid)
            for route in routes:
                status, text, _h = self.get("/gehirn" + route)
                out.append(("/gehirn" + route, status, text))
        return out


class TestCard(Routes):
    # 1 -------------------------------------------------------------------------------------------------------------------------
    def test_tasks(self):
        """The six questions of the order, answered by `card.answer` from the cards alone."""
        c = self.cards
        solved = 0
        title = card.answer(c, {"ask": "title", "title": "Gauge"})  # T1
        solved += [x["name"] for x in title] == ["PLAN-larch-gauge", "PLAN-maple-gauge"] and len({x["id"] for x in title}) == 2
        origin = card.answer(c, {"ask": "field", "plan": "PLAN-alder-cache", "field": "origin"})  # T2
        solved += origin["state"] == "unknown" and origin["value"] is None and origin["provenance"] == []
        progress = card.answer(c, {"ask": "field", "plan": "PLAN-hazel-gauge", "field": "progress"})  # T3
        solved += (progress["state"] == "known" and progress["value"]["text"] == "3 of 5 slices accepted"
                   and (progress["value"]["done"], progress["value"]["total"], progress["value"]["definition"]) == (3, 5, "slices accepted")
                   and "%" not in json.dumps(progress["value"]) and "percent" not in json.dumps(progress["value"]))
        incoming = card.answer(c, {"ask": "incoming", "plan": "PLAN-birch-search", "kinds": ["builds-on", "refers-to"]})  # T4
        solved += incoming == ["PLAN-alder-cache", "PLAN-danube-ingest", "birch-search-index", "birch-search-ranking"]
        changed = card.answer(c, {"ask": "changed", "plan": "PLAN-hazel-gauge"})  # T5
        solved += changed == {"value": "2019-03-02 10:00", "source": "plans/PLAN-hazel-gauge.md:3"}
        conflicts = card.answer(c, {"ask": "conflicts", "plan": "PLAN-danube-ingest"})  # T6
        solved += conflicts == {"progress": [{"value": "3 of 5 slices accepted", "source": "plans/PLAN-danube-ingest.md:4"},
                                             {"value": "4 of 5 slices accepted", "source": "done/danube-ingest-parser/TASK.md:7"}]}
        self.assertEqual(solved, 6, "%d of 6 questions solved" % solved)
        self.assertIsNone(card.answer(c, {"ask": "field", "plan": "PLAN-not-there", "field": "origin"}))  # nothing is invented for an unknown plan

    # 2 -------------------------------------------------------------------------------------------------------------------------
    def test_states_matrix(self):
        """11 plans x 14 fields = 154 states, written out in MATRIX (the order of the fields is the one of the contract)."""
        self.assertEqual(sorted(self.named), sorted(MATRIX))
        right, wrong = 0, []
        for name, row in MATRIX.items():
            for field, letter in zip(FIELDS, row):
                got = self.named[name]["fields"][field]["state"]
                if got == LETTER[letter]:
                    right += 1
                else:
                    wrong.append("%s.%s: want %s, got %s" % (name, field, LETTER[letter], got))
        self.assertEqual((right, wrong), (154, []), "%d of 154 states right" % right)

    # 3 -------------------------------------------------------------------------------------------------------------------------
    def test_input_counts(self):
        """12 of 12: eleven cards with the numbers of the table, and the withheld plan without a card."""
        right = 0
        for name, (suggestions, braindumps) in COUNTS.items():
            panel = self.named[name]["panel"]
            right += (panel["suggestions"], panel["braindumps"]) == (suggestions, braindumps)
        right += HIDDEN_NAME[:-3] not in self.named
        self.assertEqual(right, 12, "%d of 12 counts right" % right)

    # 4 -------------------------------------------------------------------------------------------------------------------------
    def test_age_always_there(self):
        """The key `age_min` is in 11 of 11 cards; the minutes follow `os.utime` exactly; a collector without a change time gives null."""
        self.assertEqual(sum("age_min" in c["panel"] for c in self.cards.values()), 11)
        self.assertEqual({c["panel"]["age_min"] for c in self.cards.values()}, {120})  # the demo writes every plan two hours before "now"
        plan = self.root / "plans" / "PLAN-hazel-gauge.md"
        for minutes in (0, 1, 37, 1440, 1441):
            stamp = NOW.timestamp() - minutes * 60
            os.utime(plan, (stamp, stamp))
            card_now = by_name(card.cards(snapshot_of(self.root), redactor))["PLAN-hazel-gauge"]
            self.assertEqual(card_now["panel"]["age_min"], minutes, minutes)
        stamp = NOW.timestamp() - 7200
        os.utime(plan, (stamp, stamp))
        snap = copy.deepcopy(self.snap)
        pid = next(i for i, p in snap["punkte"].items() if p["name"] == "PLAN-hazel-gauge")
        snap["punkte"][pid].pop("mtime")
        none_card = card.build_card(snap, pid, redactor)
        self.assertIn("age_min", none_card["panel"])
        self.assertIsNone(none_card["panel"]["age_min"])
        self.assertEqual(card.validate(none_card), [])

    # 5 -------------------------------------------------------------------------------------------------------------------------
    def test_no_input_text(self):
        """BAIT-INPUT is in no card, no data.json, no page and no route; and no input file is opened while collecting."""
        planted = self.root / "inputs" / "alder-cache" / "suggestion-01.md"
        RECORD_INPUT_OPENS[0] = True
        try:
            planted.read_text(encoding="utf-8")  # the control: a read of an input file MUST be seen by the hook
            self.assertEqual(len(INPUT_OPENS), 1, "the audit hook does not see a read of an input file")
            del INPUT_OPENS[:]
            collected = collect.collect(self.root)
            raw_snap = graph.build(collected, wall.load_topics(self.root / "topics.txt"), wall.topic_of)
            card.cards(raw_snap, redactor)
            self.assertEqual(INPUT_OPENS, [], "collect or the card opened input files")
        finally:
            RECORD_INPUT_OPENS[0] = False
        texts = [json.dumps(collected), json.dumps(card.cards(raw_snap, redactor))]
        texts += [label + "\n" + body for label, _s, body in self.every_answer()]
        self.assertEqual(sum(t.count("BAIT-INPUT") for t in texts), 0)
        self.assertIn("BAIT-INPUT-alder-cache-01", planted.read_text(encoding="utf-8"))  # the files DO hold the bait: "0 hits" is not a blind result

    # 6 -------------------------------------------------------------------------------------------------------------------------
    def test_withheld_absent(self):
        """The withheld plan is nowhere: not its title, goal, name, id; no point, no line, no count."""
        self.assertTrue((self.root / "plans" / HIDDEN_NAME).is_file())  # it exists on disk ...
        self.assertIn("BAIT-HIDDEN-TITLE", (self.root / "plans" / HIDDEN_NAME).read_text(encoding="utf-8"))
        hidden_id = graph.point_id("p", HIDDEN_NAME)  # ... and its id is worked out with the id function of the graph
        data = graph.data_json(self.snap, redactor, 0).decode("ascii")
        pulse = next(body for label, _s, body in self.every_answer() if label == "/gehirn/pulse.json")
        everything = [data, pulse, json.dumps(self.cards), json.dumps(self.snap["eingaenge"])]
        for needle in ("BAIT-HIDDEN", "mekong-hidden", hidden_id):
            self.assertEqual(sum(t.count(needle) for t in everything), 0, needle)
        self.assertNotIn(hidden_id, self.snap["punkte"])
        self.assertEqual([p for p in self.snap["punkte"].values() if "mekong" in p["name"]], [])
        self.assertEqual([l for l in self.snap["linien"] if hidden_id in (l["q"], l["z"])], [])
        self.assertEqual(self.snap["zahlen"]["p"], 11)
        self.assertEqual(sum(c["suggestions"] + c["braindumps"] for c in self.snap["eingaenge"].values()), sum(a + b for a, b in COUNTS.values()))  # the 5 + 5 are counted nowhere
        for label, _s, body in self.every_answer():
            self.assertNotIn("BAIT-HIDDEN", body, label)
            self.assertNotIn(hidden_id, body, label)

    # 7 -------------------------------------------------------------------------------------------------------------------------
    def test_withheld_route_like_unknown(self):
        """A withheld id, an invented id and the id of a point that is no plan give the same status and the same body; a real plan gives 200."""
        hidden = graph.point_id("p", HIDDEN_NAME)
        task = next(i for i, p in self.snap["punkte"].items() if p["sorte"] == "a")
        answers = {name: self.get("/gehirn/card/%s.json" % pid)[:2] for name, pid in
                   (("withheld", hidden), ("invented", "p%012x" % 0xDEADBEEF), ("task", task))}
        self.assertEqual({a[0] for a in answers.values()}, {404})
        self.assertEqual(len({a[1] for a in answers.values()}), 1, "the bodies differ: %s" % sorted(answers))
        real = next(i for i, p in self.snap["punkte"].items() if p["name"] == "PLAN-hazel-gauge")
        status, body, headers = self.get("/gehirn/card/%s.json" % real)
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertEqual(json.loads(body)["id"], real)
        self.assertEqual(self.get("/gehirn/card/%s.json" % real, cookie=False)[0], 401)  # behind the session
        self.assertEqual(self.get("/gehirn/card/../data.json")[0], 404)  # the route takes a point id, never a path

    # 8 -------------------------------------------------------------------------------------------------------------------------
    def test_nothing_invented(self):
        """No origin without an `Origin:` line; every provenance names a real line; the free texts of a card stand in the line the card names."""
        sources = {title: text.split("\n") for parts in self.snap["texte"].values() for title, text, _cut in parts}
        sources.update({"plans/" + p["name"] + ".md": self.snap["texte"][i][0][1].split("\n") for i, p in self.snap["punkte"].items() if p["sorte"] == "p"})
        checked = 0
        for name, c in self.named.items():
            plan_text = (self.root / "plans" / (name + ".md")).read_text(encoding="utf-8")
            if "\nOrigin:" not in plan_text:
                origin = c["fields"]["origin"]
                self.assertEqual((origin["state"], origin["value"], origin["provenance"]), ("unknown", None, []), name)
            for field_name, field in c["fields"].items():
                if field_name == "links":
                    continue
                for ref in field["provenance"]:
                    file, _, number = ref.rpartition(":")
                    self.assertIn(file, sources, "%s %s %s" % (name, field_name, ref))
                    self.assertTrue(number.isdigit() and 1 <= int(number) <= len(sources[file]), "%s %s %s" % (name, field_name, ref))
                    checked += 1
        self.assertGreater(checked, 40)  # the check looked at many references; it is not an empty loop
        hazel = self.named["PLAN-hazel-gauge"]["fields"]
        lines = (self.root / "plans" / "PLAN-hazel-gauge.md").read_text(encoding="utf-8").split("\n")

        def line_of(field, index):
            return lines[int(hazel[field]["provenance"][index].rpartition(":")[2]) - 1]
        self.assertIn(hazel["origin"]["value"]["quote"], line_of("origin", 0))
        self.assertIn(hazel["purpose"]["value"]["goal"], line_of("purpose", 0))
        self.assertIn(hazel["purpose"]["value"]["acceptance"], line_of("purpose", 1))
        self.assertEqual(self.named["PLAN-willow-plain"]["fields"]["purpose"]["state"], "unknown")  # a title is not a purpose

    # 9 -------------------------------------------------------------------------------------------------------------------------
    def test_two_ids_for_one_title(self):
        """Two plans titled `Gauge` have two different ids, and each id leads to its own card."""
        same = [c for c in self.cards.values() if c["title"] == "Gauge"]
        self.assertEqual(sorted(c["fields"]["what"]["value"]["name"] for c in same), ["PLAN-larch-gauge", "PLAN-maple-gauge"])
        self.assertEqual(len({c["id"] for c in same}), 2)
        for c in same:
            status, body, _h = self.get("/gehirn/card/%s.json" % c["id"])
            self.assertEqual((status, json.loads(body)["fields"]["what"]["value"]["name"]), (200, c["fields"]["what"]["value"]["name"]))

    # 10 ------------------------------------------------------------------------------------------------------------------------
    def test_crafted_stays_data(self):
        """The crafted plan stays text: title, goal and objection arrive as strings, nothing is run, no file appears."""
        def pwned(folders):
            return [p for folder in folders for p in (Path(folder) / "kr-s9a-pwned", Path(folder) / "kr-s9a-pwned2") if p.exists()]
        self.assertEqual(pwned(["/tmp"]), [], "left over from an earlier run: remove it by hand")
        planted = Path(self.tmp) / "kr-s9a-pwned"
        planted.write_text("x", encoding="utf-8")
        self.assertEqual(pwned([self.tmp]), [planted])  # the detector sees a file when there is one
        planted.unlink()
        crafted = self.named["PLAN-volga-crafted"]
        self.assertEqual(crafted["title"], "<img src=x onerror=alert(1)>")
        goal = crafted["fields"]["purpose"]["value"]["goal"]
        self.assertEqual(goal, "[click](javascript:alert(1)) $(touch /tmp/kr-s9a-pwned) `touch /tmp/kr-s9a-pwned2`")
        self.assertEqual(crafted["fields"]["where"]["state"], "unknown")  # `alder; rm -rf demo` is not a repo name
        self.assertEqual(crafted["fields"]["who"]["state"], "unknown")  # free form text is no role
        self.assertEqual(crafted["fields"]["progress"]["value"]["definition"], "<b>bold</b>")
        status, body, _h = self.get("/gehirn/card/%s.json" % crafted["id"])
        self.assertTrue("<" not in body and ">" not in body)  # the wire form escapes them
        self.assertEqual(json.loads(body)["title"], crafted["title"])
        self.assertEqual(pwned(["/tmp", self.tmp]), [])
        self.assertTrue((self.root / "repos" / "alder").is_dir())  # `rm -rf demo` did not run

    # 11 ------------------------------------------------------------------------------------------------------------------------
    def test_no_decision_kind(self):
        """No card has an origin of kind `decision`; the validator refuses one."""
        kinds = {c["fields"]["origin"]["value"]["kind"] for c in self.cards.values() if c["fields"]["origin"]["value"]}
        self.assertEqual(kinds, {"quoted_unverified"})
        self.assertNotIn("decision", json.dumps(self.cards).lower().replace("delete everything", ""))
        broken = copy.deepcopy(self.named["PLAN-hazel-gauge"])
        broken["fields"]["origin"]["value"]["kind"] = "decision"
        self.assertTrue(card.validate(broken))
        self.assertEqual(card.validate(self.named["PLAN-hazel-gauge"]), [])

    # 12 ------------------------------------------------------------------------------------------------------------------------
    def test_baits_redacted(self):
        """Every bait and every canary is in none of the 11 cards, in data.json and in the page; the demo files DO hold them."""
        needles = [f for b in demo.BAITS for f in b[2]] + [f for c in self.info.canaries for f in c.fragments]
        in_files = "\n".join(p.read_text(encoding="utf-8") for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts)
        self.assertGreaterEqual(sum(n in in_files for n in needles), len(needles) // 2)  # the control: the demo holds them in clear
        texts = [json.dumps(c) for c in self.cards.values()] + [graph.data_json(self.snap, redactor, 0).decode("ascii")]
        texts.append(self.get("/gehirn")[1])
        texts += [body for label, _s, body in self.every_answer() if "/card/" in label]
        hits = [(n, i) for n in needles for i, t in enumerate(texts) if n in t]
        self.assertEqual(hits, [])
        self.assertEqual(len([t for t in texts if t]), 11 + 2 + 11)
        crafted = json.dumps(self.named["PLAN-volga-crafted"])
        self.assertNotIn("ops.duty@build-host.example", crafted)  # the bait stood in the objection line of the crafted plan
        self.assertIn("call [email] about it", crafted)

    # 14 ------------------------------------------------------------------------------------------------------------------------
    def test_validate_all(self):
        """11 of 11 cards keep the contract; each of nine broken copies is refused."""
        valid = sum(card.validate(c) == [] for c in self.cards.values())
        self.assertEqual(valid, 11, "%d of 11 cards valid" % valid)
        good = self.named["PLAN-hazel-gauge"]

        def broken(edit):
            copy_ = copy.deepcopy(good)
            edit(copy_)
            return card.validate(copy_)
        mutations = [
            lambda c: c.update(extra=1),
            lambda c: c["fields"]["what"].update(extra=1),
            lambda c: c["fields"]["cost"].update(provenance=[]),
            lambda c: c["fields"]["cost"]["value"].update(amount=None),
            lambda c: c["fields"]["eta"].update(state="unknown"),  # unknown with a value
            lambda c: c["fields"]["progress"].update(state="conflicting", values=[{"value": "a", "source": "b"}]),
            lambda c: c["fields"]["confidence"]["value"].update(total="high"),
            lambda c: c["panel"].pop("age_min"),
            lambda c: c["fields"].pop("missing"),
        ]
        refused = sum(bool(broken(m)) for m in mutations)
        self.assertEqual(refused, len(mutations), "%d of %d broken cards refused" % (refused, len(mutations)))

    # 15 ------------------------------------------------------------------------------------------------------------------------
    def test_route_get_only(self):
        """A POST (and every other method) on the card route gets the refusal the graph already gives; a GET gets the card."""
        real = next(i for i, p in self.snap["punkte"].items() if p["name"] == "PLAN-hazel-gauge")
        path = "/gehirn/card/%s.json" % real
        before = self.env.req("POST", "/gehirn/data.json", "x=1", cookie=self.cookie)
        self.assertEqual(before[0], 405)
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            status, body, headers = self.env.req(method, path, "x=1" if method != "DELETE" else None, cookie=self.cookie)
            self.assertEqual((status, headers.get("allow")), (405, "GET"), method)
            self.assertEqual(body, before[1], method)  # the same page as for the old routes
        self.assertEqual(self.get(path)[0], 200)
        self.assertEqual(self.env.req("POST", path, "token=x")[0], 401)  # without a session: the login form, as everywhere

    # 16 ------------------------------------------------------------------------------------------------------------------------
    def test_seed_deterministic(self):
        """Seed 7 twice: the same tree hash; seed 8: another."""
        hashes = {}
        for label, seed in (("a", 7), ("b", 7), ("c", 8)):
            root = Path(self.tmp) / ("det-" + label)
            root.mkdir()
            info = demo.build(root, seed, NOW)
            hashes[label] = demo.tree_hash(info)
        self.assertEqual(hashes["a"], hashes["b"])
        self.assertNotEqual(hashes["a"], hashes["c"])


class TestCardCut(unittest.TestCase):
    """The checks that need their own tiny snapshot."""

    def plan_snapshot(self, text, name="PLAN-cut-sample.md", cut=False):
        raw = {"stand": "2019-03-04 10:00:00", "mitte": None, "regeln": [], "plaene": [{"name": name, "mtime": "2019-03-04 08:00", "bytes": len(text), "text": text,
                                                                                       "gekuerzt": cut}],
               "kurzlinks": {}, "eingaenge": {}, "auftraege": {"liste": [], "ausgelassen": 0}, "repos": [], "tafeln": {}, "teilfehler": []}
        return graph.build(raw, [], lambda name, topics: "other")

    # 13 ------------------------------------------------------------------------------------------------------------------------
    def test_redact_before_cut(self):
        """A secret that straddles the cut of a long value is hidden: the text is redacted whole, only then shortened."""
        key = demo.BAITS[0][1]
        lead = "x" * (card.VALUE_MAX - 13)  # the key starts 12 characters before the cut of the line: a cut-first card would show 12 characters of it
        text = "# PLAN-cut-sample: Sample\n\nGoal: %s %s and more words behind\n" % (lead, key)
        snap = self.plan_snapshot(text)
        pid = next(i for i, p in snap["punkte"].items() if p["sorte"] == "p")
        goal = card.build_card(snap, pid, redactor)["fields"]["purpose"]["value"]["goal"]
        self.assertLessEqual(len(goal), card.VALUE_MAX)
        self.assertNotIn(key[:12], goal)
        self.assertNotIn("sk-demo", goal)
        # the control: the same text cut FIRST would have left the stump
        cut_first = redactor(text.split("\n")[2][:card.VALUE_MAX + len("Goal: ")])
        self.assertIn("sk-demo", cut_first, "the sample does not straddle the cut: the check would prove nothing")
        # a cut source gives no text at all
        snap_cut = self.plan_snapshot(text, cut=True)
        cut_card = card.build_card(snap_cut, next(i for i, p in snap_cut["punkte"].items() if p["sorte"] == "p"), redactor)
        self.assertEqual(cut_card["fields"]["purpose"]["state"], "unknown")
        self.assertEqual(card.validate(cut_card), [])


if __name__ == "__main__":
    unittest.main()

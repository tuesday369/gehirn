# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wall of agents: the target count of tiles, the lamp, the groups, the topics, and what the page does when the data source fails.

WHAT: * target count: ONE tile per running task folder (counted from the fixture, not from the code under test), other states are counted, not shown;
      * the lamp comes from the age of the last sign of life alone (30 min yellow, 120 min red), the words of the last line only word the tile;
      * quoted passages of a STATUS line are cut out before the line reaches the wall;
      * an old snapshot is shown WITH its age and ages the lamps; the first view after a long pause fetches NOW;
      * a failing data source never blanks the page: the last good snapshot stays and the page says so.
WHY SO: every absence test has a presence twin (a page that shows nothing would pass the absence tests). The server runs for real on 127.0.0.1:0,
        only the data source is faked.
USAGE:  python3 -m unittest tests.test_wall_page -v
PITFALLS: ages are minutes as the collector measured them; the lamp adds the age of the snapshot. Test names keep their original wording.
"""
import contextlib
import io
import os
import re
import tempfile
import threading
import unittest

from gehirn import server, wall
from tests.support_server import Environment, task

TOPICS = "physics: physics\ncoding: coding\nfarm: farm\nsecurity: security\n"

WALL = [  # eight tiles (running) + one ready (never a tile)
    task("physics-b0", "- 03.10. 15:40: PROGRESS physics", 10, 5),
    task("coding-lever", "- 03.10. 15:00: builds on", 45),
    task("farm-calculator", "- 03.10. 07:00: builds", 500),
    task("old-security-d4", "- 29.09. 10:00: builds", 4000),
    task("guard-disk", "- 03.10. 09:00: AGENT DONE AND CHECKED", 9000),
    task("wallpage-x", "- 03.10. 15:00: waiting for you: merge yes", 20),
    task("random-xyz", "- no date: something", None, None),
    task("quote-word", "- 03.10. 15:50: Someone said: \u201cyes start the job really secret\u201d \u2192 started", 3),
    task("not-yet", "- ready", 1, None, state="ready"),
]
TILE_RE = re.compile(r'<div class="kachel a-(\w+)"><b>([\w\-]+)')


class TestSollzahl(unittest.TestCase):
    def setUp(self):
        self.env = Environment(WALL, topics=TOPICS)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def test_sollzahl_fixture(self):
        expected = sum(1 for a in WALL if a["zustand"] == "running")  # counted from the fixture, not from the code under test
        self.assertEqual(expected, 8)
        text = self.env.req("GET", "/arms", cookie=self.cookie)[1]
        names = [n for _a, n in TILE_RE.findall(text)]
        print("TARGET COUNT fixture: %d of %d" % (len(names), expected))
        self.assertEqual((len(names), len(set(names))), (expected, expected))
        self.assertIn("<b>%d</b> tasks running" % expected, self.env.req("GET", "/", cookie=self.cookie)[1])
        self.assertEqual(len(self.env.app.wall.get()["arms"]), expected)

    def test_nicht_gezaehlte_tabelle_wird_gemeldet(self):
        """Tasks in other states are counted and named, never turned into tiles."""
        tasks = WALL + [task("done-one", "- AGENT DONE", 5, 5, state="done"), task("done-two", "- AGENT DONE", 5, 5, state="done")]
        env = Environment(tasks)
        self.addCleanup(env.close)
        cookie = env.login()
        self.assertEqual(env.app.wall.get()["others"], {"ready": 1, "done": 2})
        home = env.req("GET", "/", cookie=cookie)[1]
        self.assertIn("Other tasks: 2 done, 1 ready.", home)
        names = [n for _a, n in TILE_RE.findall(env.req("GET", "/arms", cookie=cookie)[1])]
        self.assertNotIn("done-one", names)
        self.assertEqual(len(names), 8)

    def test_fach_zuordnung(self):
        """The keyword hint of the last line: first match wins; no keyword means plain running."""
        for line, state in (("- waiting for you: merge", "waiting"), ("- blocked on the disk", "blocked"), ("- paused until Monday", "paused"),
                            ("- AGENT DONE AND CHECKED", "done"), ("- 15:00 merged", "done"), ("- builds the next slice", "running"),
                            ("- blocked and waiting for you", "blocked")):
            self.assertEqual(wall.classify(line), state, line)
        topics = wall.load_topics(None)
        self.assertEqual(topics, [])  # no topics unless a file names them
        self.assertEqual(wall.topic_of("anything", topics), "other")
        self.assertEqual(wall.topic_of("physics-b0", [("physics", "Physics", re.compile("physics"))]), "physics")

    def test_top15_und_rest(self):
        """Twenty running tasks: all twenty are tiles; the five without a line for over two days are folded away, the fifteen others are open."""
        tasks = [task("task-%02d" % i, "- builds", 5, 3) for i in range(15)] + [task("dormant-%02d" % i, "- builds", 6000, None) for i in range(5)]
        env = Environment(tasks)
        self.addCleanup(env.close)
        text = env.req("GET", "/arms", cookie=env.login())[1]
        open_part, folded = text.split("<details><summary>No line for over 2 days (5)</summary>")
        self.assertEqual(len(re.findall(r'class="kachel', open_part)), 15)
        self.assertEqual(len(re.findall(r'class="kachel', folded)), 5)

    def test_zuordnung_auftragsordner_und_zweig(self):
        """A tile shows what the task folder says -- the PAUSE.md flag and the last STATUS line -- and nothing else of the entry."""
        paused = task("alpha-build", "- 03.10. 14:00: arm started", 300, 5, paused=True)
        paused["worktree"] = "/some/secret/worktree"  # a field the wall never shows
        env = Environment([paused, task("plain-build", "- builds", 5, 5)])
        self.addCleanup(env.close)
        text = env.req("GET", "/arms", cookie=env.login())[1]
        alpha = re.search(r'<div class="kachel[^>]*><b>alpha-build.*?</div>', text, re.S).group(0)
        self.assertIn("arm started", alpha)
        self.assertIn("PAUSE.md", alpha)
        self.assertNotIn("PAUSE.md", re.search(r'<div class="kachel[^>]*><b>plain-build.*?</div>', text, re.S).group(0))  # twin
        self.assertNotIn("secret/worktree", text)


class TestWandUnit(unittest.TestCase):
    def test_lebenszeichen_grenzen(self):
        lamp = wall.sign_of_life
        self.assertEqual(lamp(0, None)[0], "gruen")
        self.assertEqual(lamp(30, None)[0], "gruen")  # "> 30 min" is yellow, 30 itself is not
        self.assertEqual(lamp(31, None)[0], "gelb")  # PROTECT:lamp-yellow
        self.assertEqual(lamp(120, None)[0], "gelb")
        self.assertEqual(lamp(121, None)[0], "rot")  # PROTECT:lamp-red
        self.assertEqual(lamp(5000, None)[0], "rot")
        self.assertEqual(lamp(20, None, 15), ("gelb", "last sign of life 35 min ago, source: STATUS.md modified"))  # the snapshot's own age is added

    def test_lebenszeichen_text_nennt_stand_und_quelle(self):
        self.assertEqual(wall.sign_of_life(12, None), ("gruen", "last sign of life 12 min ago, source: STATUS.md modified"))
        self.assertEqual(wall.sign_of_life(300, 5), ("gruen", "last sign of life 5 min ago, source: ALIVE line"))  # heartbeat beats an old mtime
        self.assertEqual(wall.sign_of_life(10, 200), ("gruen", "last sign of life 10 min ago, source: STATUS.md modified"))
        self.assertEqual(wall.sign_of_life(600, None)[1], "last sign of life 10 h ago, source: STATUS.md modified")
        self.assertEqual(wall.sign_of_life(None, None), ("rot", "no sign of life: no STATUS.md"))  # never guessed as fine

    def test_wand_zeile_schneidet_zitate_und_kuerzt(self):
        z = wall.wall_row('- 15:50: Someone said: \u201cyes start the job really secret\u201d \u2192 started; "another quote" and \u201cthird\u201d')
        for gone in ("yes start", "secret", "another quote", "third"):
            self.assertNotIn(gone, z)  # PROTECT:wall-quotes
        self.assertIn("started", z)  # twin: the rest of the line stays
        long_line = wall.wall_row("x" * 500)
        self.assertEqual((len(long_line), long_line[-1]), (wall.WALL_LINE_MAX, "…"))
        self.assertEqual(wall.wall_row("short  and\tbrief"), "short and brief")


class TestTopicsFile(unittest.TestCase):
    """Extra test (not in the manifest): the topics file is `slug: regex` per line; everything else is ignored, nothing raises."""

    def test_topics_file_format(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "topics.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# a comment\nphysics: physics|ballistics\nbad slug!: x\nUPPER: y\nbroken: (\n\nfarm : farm\n")
            topics = wall.load_topics(path)
            self.assertEqual([(sl, lb) for sl, lb, _rx in topics], [("physics", "Physics"), ("upper", "Upper"), ("farm", "Farm")])
            self.assertEqual(wall.topic_of("ballistics-x", topics), "physics")
            self.assertEqual(wall.topic_of("nothing-here", topics), "other")  # twin: no rule, no topic
            self.assertEqual(wall.load_topics(os.path.join(d, "missing.txt")), [])  # a missing file is no topics, not an error


class TestWand(unittest.TestCase):
    def setUp(self):
        self.env = Environment(WALL, topics=TOPICS)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def wall(self, path="/arms"):
        status, text, _h = self.env.req("GET", path, cookie=self.cookie)
        self.assertEqual(status, 200)
        return text

    def test_sollzahl_kacheln(self):
        text = self.wall()
        names = [n for _a, n in TILE_RE.findall(text)]
        m = sum(1 for a in WALL if a["zustand"] == "running")  # counted from the fixture, not from the code under test
        print("TARGET COUNT wall fixture: %d of %d" % (len(names), m))
        self.assertEqual((len(names), len(set(names))), (m, m))
        self.assertEqual(m, 8)
        self.assertNotIn("not-yet", text)  # ready is not an arm
        self.assertIn("%d of %d tiles" % (m, m), text)

    def test_ampel_und_gruppen(self):
        text = self.wall()
        lamps = {n: a for a, n in TILE_RE.findall(text)}
        self.assertEqual(lamps["physics-b0"], "gruen")
        self.assertEqual(lamps["coding-lever"], "gelb")
        self.assertEqual(lamps["farm-calculator"], "rot")
        self.assertEqual(lamps["random-xyz"], "rot")
        self.assertEqual(lamps["guard-disk"], "rot")  # "AGENT DONE" 9000 min ago: the keyword words the tile, the lamp is the age
        self.assertEqual(lamps["wallpage-x"], "gruen")  # waits for a person, last line 20 min ago
        self.assertIn("last sign of life 5 min ago, source: ALIVE line", text)
        self.assertIn("last sign of life 45 min ago, source: STATUS.md modified", text)
        self.assertIn("no sign of life: no STATUS.md", text)
        # grouping: needs-you first, the 4000-minute red tile is folded away, finished is folded away
        self.assertLess(text.index("Needs you"), text.index("Alive (at most"))
        folded = re.findall(r"<details><summary>([^<]*)</summary>(.*?)</details>", text, re.S)
        by_title = {t.split(" (")[0]: body for t, body in folded}
        self.assertIn("old-security-d4", by_title["No line for over 2 days"])
        self.assertIn("guard-disk", by_title["No line for over 2 days"])
        self.assertNotIn("old-security-d4", text.split("<details>")[0])  # not in the open part
        self.assertIn("wallpage-x", text.split("Alive (at most")[0])  # needs-you is its own group, lamp or not

    def test_alter_schnappschuss_wird_gesagt_und_altert_die_lampen(self):
        """The data source does not answer for 150 min. The old snapshot is shown -- with its age, a note, and lamps aged by it."""
        e, clock = self.env, [1000.0]
        e.app.wall.clock = lambda: clock[0]
        text = self.wall()
        self.assertIn("Data 0 min old", text)
        self.assertNotIn("Old data", text)
        self.assertEqual({n: a for a, n in TILE_RE.findall(text)}["physics-b0"], "gruen")  # twin: fresh, it is green and without a note
        e.fail = server.DataError("source gone")
        clock[0] += 150 * 60
        with contextlib.redirect_stderr(io.StringIO()):
            text = self.wall()
            home = e.req("GET", "/", cookie=self.cookie)[1]
        self.assertIn("Old data", text)
        self.assertIn("Data 150 min old", text)
        self.assertEqual({n: a for a, n in TILE_RE.findall(text)}["physics-b0"], "rot")  # 5 min at fetch time + 150 min on the shelf
        self.assertIn("last sign of life 155 min ago, source: ALIVE line", text)
        self.assertIn("Old data", home)  # the start page says it too
        self.assertIn("fetched 150 min ago", home)

    def test_erste_ansicht_nach_pause_holt_sofort(self):
        """After a long pause the first view is fetched NOW, in the request -- not shown stale with a refresh behind it."""
        e, clock = self.env, [1000.0]
        e.app.wall.clock = lambda: clock[0]
        self.assertNotIn("new-arm", self.wall())
        e.raw["auftraege"] = WALL + [task("new-arm", "- just started", 1, 1)]
        real = e.app.wall_source

        def slow():
            threading.Event().wait(0.3)  # like a slow read: a refresh BEHIND the view would come too late for it
            return real()

        e.app.wall_source = slow
        clock[0] += 150 * 60
        text = self.wall()
        self.assertIn("new-arm", text)  # the very first view after the pause already shows the new tile
        self.assertIn("Data 0 min old", text)
        self.assertNotIn("Old data", text)

    def test_thema_url(self):
        text = self.wall("/arms?topic=physics")
        self.assertEqual([n for _a, n in TILE_RE.findall(text)], ["physics-b0"])
        self.assertIn("1 of 8 tiles", text)
        self.assertEqual(len(TILE_RE.findall(self.wall("/arms?topic=all"))), 8)  # twin
        unknown = self.wall("/arms?topic=doesnotexist")
        self.assertEqual(len(TILE_RE.findall(unknown)), 8)
        self.assertIn("This topic does not exist", unknown)
        self.assertNotIn("doesnotexist", unknown)  # the unknown value is never echoed
        self.assertNotIn("<script", self.wall("/arms?topic=%3Cscript%3E").lower())
        self.assertIn('href="arms?topic=physics"', self.wall())  # one URL per monitor, relative

    def test_zitate_nicht_auf_der_wand(self):
        text = self.wall()
        self.assertNotIn("yes start", text)  # somebody's words (quoted in the line) are not on the overview
        self.assertNotIn("really secret", text)
        self.assertIn("started", text)  # twin: the rest of that line IS there

    def test_quellen_fussnote_und_badge(self):
        """The topic of a tile and the PAUSE.md flag stand beside its name; a task without a topic shows none."""
        text = self.wall()
        coding = re.search(r'<div class="kachel[^>]*><b>coding-lever.*?</div>', text, re.S).group(0)
        self.assertIn("coding", coding)
        self.assertNotIn("topic", re.search(r'<div class="kachel[^>]*><b>random-xyz.*?</div>', text, re.S).group(0))
        self.assertIn("Physics (1)", text)  # the chips count per topic

    def test_kachel_verlinkt_baustelle_wenn_zugeordnet(self):
        """There is no list of work items to link to: the name of a tile is plain text, not a link."""
        text = self.wall()
        self.assertRegex(text, r"<b>physics-b0</b>")
        self.assertNotRegex(text, r'<a href="[^"]*">physics-b0</a>')

    def test_nav_und_relative_links(self):
        text = self.wall()
        self.assertIn('<a href="./">Home</a>', text)
        self.assertIn("<b>Arms</b>", text)
        self.assertIn('<a href="arms">Arms</a>', self.env.req("GET", "/", cookie=self.cookie)[1])

    def test_wand_ohne_header_und_ohne_token(self):
        status, text, _h = self.env.req("GET", "/arms")
        self.assertEqual(status, 401)
        self.assertNotIn("physics-b0", text)
        self.assertIn('name="token"', text)  # only the login form
        self.assertEqual(self.env.req("GET", "/arms", cookie=self.cookie)[0], 200)  # twin: with the session the wall reads


class TestDatenAusfall(unittest.TestCase):
    def test_host_a_nicht_erreichbar_beim_ersten_laden(self):
        env = Environment(WALL)
        self.addCleanup(env.close)
        cookie = env.login()
        env.fail = server.DataError("source gone")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            status, text, _h = env.req("GET", "/", cookie=cookie)
        self.assertEqual(status, 503)
        self.assertIn("not readable", text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("physics-b0", text)

    def test_letzter_gute_stand_bleibt_bei_ausfall(self):
        env = Environment(WALL)
        self.addCleanup(env.close)
        cookie = env.login()
        clock = [1000.0]
        env.app.wall.clock = lambda: clock[0]
        self.assertEqual(env.req("GET", "/arms", cookie=cookie)[0], 200)
        env.fail = server.DataError("source gone")
        clock[0] += env.app.wall.ttl + 10  # older than the ttl: the next view refreshes behind itself, and that fails
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            env.req("GET", "/arms", cookie=cookie)  # triggers the background refresh, which fails
            threading.Event().wait(0.5)
            status, text, _h = env.req("GET", "/arms", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn("physics-b0", text)
        self.assertIn("not reachable", text)  # the page says so instead of pretending to be fresh

    def test_quelle_ohne_baustellen(self):
        env = Environment([])
        self.addCleanup(env.close)
        status, text, _h = env.req("GET", "/", cookie=env.login())
        self.assertEqual(status, 200)
        self.assertIn("<b>0</b> tasks running", text)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The countdown view: a target time and a list of items, each green only while its task has a fresh heartbeat.

WHAT: pins the one rule the view lives by -- an item is green ONLY while the newest `ALIVE` line of its task is fresh -- in BOTH directions in the
      same run: an ALIVE from 3 min ago MUST be green; the word "running" in the text with an ALIVE from 25 min ago MUST be grey; no ALIVE, an
      ALIVE from the future, a task name that does not exist, an item without a task, an unreadable folder are grey (with a reason, no crash).
      The remaining time is tested on the day it matters: a clock change on the way to the target.
WHY SO: the pure functions get the clock handed in (`now`), so nothing here depends on the wall clock. Zone-dependent tests either set the zone
        of the process explicitly or pass the zone name; they are skipped, loudly, when the machine has no time zone data.
USAGE:  python3 -m unittest tests.test_wall_countdown -v
PITFALLS: fixtures and names are invented. The end-to-end test needs the real wall collector and is skipped until `gehirn.collect_wall.collect` exists.
"""
import datetime
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gehirn import wall
from tests.support_server import Environment, countdown_list, countdown_part, task

D = datetime.datetime
KEEP_TZ = os.environ.get("TZ")

# The shape of a countdown draft, with invented task names.
DRAFT = """# Countdown -- plug test

Draft. The items are a proposal.

Target: 2026-10-25 12:00
Duration: 2 hours without network

| Item | Task (folder name under tasks/running/) |
|---|---|
| Map | map-build |
| Shelf | shelf-build |
| Reading | reading-build |
| Reply | reply-build |
| Tasks | (no task yet) |
"""


def setUpModule():
    if hasattr(time, "tzset"):
        os.environ["TZ"] = "UTC"  # the zone of the collector clock is the zone of the process: fixed here, the DST tests name theirs
        time.tzset()


def tearDownModule():
    if hasattr(time, "tzset"):
        if KEEP_TZ is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = KEEP_TZ
        time.tzset()


def needs_zone_data(name="Europe/Paris"):
    try:
        wall.ZoneInfo(name)
        return lambda f: f
    except wall.ZoneInfoNotFoundError:
        return unittest.skip("no time zone data for %s on this machine (install tzdata)" % name)


def cd_from(text, tasks):
    """The countdown part of a snapshot, built from a list text and task entries as the collector would deliver them."""
    return wall.build_countdown({"auftraege": tasks, "countdown": countdown_part(text)})


def colors(cd, offset=0):
    z = wall.countdown_state(cd, D(2026, 10, 8, 12, 0), offset)
    return [(p["label"], p["color"]) for p in z["items"]]


class TestFarbe(unittest.TestCase):
    """The colour of an item, from the ALIVE age alone."""

    def test_beide_richtungen_im_selben_lauf(self):
        tasks = [
            task("fresh-build", "- 08.10. 08:00: arm running", status_age=3, heartbeat=3),
            task("fake-build", "- 08.10. 08:00: running, builds on, all fine", status_age=1, heartbeat=25),  # the text says running, STATUS.md was just touched
            task("mute-build", "- 08.10. 08:00: running", status_age=2, heartbeat=None),
            task("future-build", "- 08.10. 08:00: running", status_age=2, heartbeat=-3),
        ]
        cd = cd_from(countdown_list(("A", "fresh-build"), ("B", "fake-build"), ("C", "mute-build"), ("D", "future-build"), ("E", "does-not-exist"),
                                    ("F", "(no task yet)")), tasks)
        z = wall.countdown_state(cd, D(2026, 10, 8, 12, 0))
        self.assertEqual([(p["label"], p["color"]) for p in z["items"]],
                         [("A", "gruen"), ("B", "grau"), ("C", "grau"), ("D", "grau"), ("E", "grau"), ("F", "grau")])
        self.assertEqual((z["green"], z["total"]), (1, 6))
        reasons = {p["label"]: p["reason"] for p in z["items"]}
        self.assertEqual(reasons["A"], "ALIVE 3 min ago")
        self.assertIn("ALIVE 25 min ago", reasons["B"])
        self.assertIn("older than 15 min", reasons["B"])
        self.assertIn("no ALIVE line", reasons["C"])
        self.assertIn("future", reasons["D"])
        self.assertIn("not found", reasons["E"])
        self.assertIn("no task assigned", reasons["F"])

    def test_laeuft_im_text_macht_nichts_gruen(self):
        a = [task("fake-build", "- running running running [running] arm running", status_age=0, heartbeat=25)]
        self.assertEqual(colors(cd_from(countdown_list(("A", "fake-build")), a)), [("A", "grau")])
        # twin: the same text with a fresh ALIVE is green -- the text never decided anything either way
        a = [task("fake-build", "- running running running [running] arm running", status_age=0, heartbeat=3)]
        self.assertEqual(colors(cd_from(countdown_list(("A", "fake-build")), a)), [("A", "gruen")])

    def test_bloss_beruehrte_status_datei_ist_kein_lebenszeichen(self):
        a = [task("x-build", "- ok", status_age=0, heartbeat=None)]
        self.assertEqual(colors(cd_from(countdown_list(("A", "x-build")), a)), [("A", "grau")])
        self.assertEqual(colors(cd_from(countdown_list(("A", "x-build")), [task("x-build", "- ok", status_age=500, heartbeat=2)])), [("A", "gruen")])  # twin

    def test_schwelle_genau(self):
        self.assertEqual(wall.COUNT_FRESH_MIN, 15)
        for age, expected in ((0, "gruen"), (3, "gruen"), (15, "gruen"), (16, "grau"), (25, "grau"), (600, "grau")):
            self.assertEqual(wall.item_color(age)[0], expected, age)

    def test_alter_des_standes_zaehlt_mit(self):
        """The snapshot lies on the shelf: its age is added (like the wall does), so an old stand cannot light an item."""
        self.assertEqual(wall.item_color(10, 5)[0], "gruen")  # 15
        self.assertEqual(wall.item_color(10, 6)[0], "grau")  # 16
        self.assertEqual(wall.item_color(3, 20), ("grau", "ALIVE 23 min ago, older than 15 min"))
        self.assertEqual(wall.item_color(3, 5), ("gruen", "ALIVE 8 min ago"))

    def test_lebt_aus_der_zukunft_ist_grau(self):
        for age in (-1, -3, -5):  # the collector lets up to 5 min of clock skew through as a negative age
            self.assertEqual(wall.item_color(age)[0], "grau", age)
        self.assertEqual(wall.item_color(None)[0], "grau")
        self.assertEqual(wall.item_color(0)[0], "gruen")  # twin: "now" itself is not the future

    def test_unbekannter_auftrag_ist_grau_mit_vermerk_und_stuerzt_nicht(self):
        cd = cd_from(countdown_list(("Gone", "does-not-exist"), ("There", "there-build")), [task("there-build", "- x", 1, 1)])
        z = wall.countdown_state(cd, D(2026, 10, 8, 12, 0))
        self.assertEqual([p["color"] for p in z["items"]], ["grau", "gruen"])
        self.assertIn("not found", z["items"][0]["reason"])
        self.assertEqual(wall.countdown_state(cd_from(countdown_list(("Gone", "does-not-exist")), []), D(2026, 10, 8, 12, 0))["green"], 0)  # not even a task list

    def test_punkt_ohne_auftrag_und_unlesbarer_name(self):
        cd = cd_from(countdown_list(("Tasks", "(no task yet)"), ("Empty", ""), ("Broken", "two words"), ("Path", "../../etc/passwd")), [])
        reasons = [p["reason"] for p in wall.countdown_state(cd, D(2026, 10, 8, 12, 0))["items"]]
        self.assertEqual(reasons[:2], ["no task assigned"] * 2)
        self.assertEqual(reasons[2:], ["task name not readable as a folder name"] * 2)  # a name with a space or a slash is never looked up

    def test_unlesbarer_ordner_ist_grau_auch_mit_frischem_lebt(self):
        a = task("broken-build", "- x", 1, 1)
        a["unlesbar"] = True
        self.assertEqual(colors(cd_from(countdown_list(("A", "broken-build")), [a])), [("A", "grau")])
        self.assertEqual(colors(cd_from(countdown_list(("A", "broken-build")), [dict(a, unlesbar=False)])), [("A", "gruen")])  # twin

    def test_unsinnige_alterswerte_vom_sammler_leuchten_nichts_und_stuerzen_nicht(self):
        for value in ("3", 3.0, True, [3], {"a": 1}, "0"):
            a = task("x-build", "- x", 1, 1)
            a["lebt_alter_min"] = value
            self.assertEqual(colors(cd_from(countdown_list(("A", "x-build")), [a])), [("A", "grau")], repr(value))
        self.assertEqual(colors(cd_from(countdown_list(("A", "x-build")), [task("x-build", "- x", 1, 3)])), [("A", "gruen")])  # twin: a whole number is an age

    def test_ordner_im_zustand_abgeschlossen_wird_gefunden_aber_nicht_gruen(self):
        a = task("done-build", "- AGENT DONE", status_age=400, heartbeat=380, state="done")
        cd = cd_from(countdown_list(("A", "done-build")), [a])
        self.assertTrue(cd["items"][0]["found"])
        self.assertEqual(cd["items"][0]["state"], "done")
        self.assertEqual(colors(cd), [("A", "grau")])

    def test_abgeschlossen_ist_nie_gruen_auch_mit_frischem_lebt(self):
        """A task that was just moved to done still carries an ALIVE from 3 min ago -- it is finished, not alive."""
        done = task("done-build", "- AGENT DONE AND CHECKED", status_age=3, heartbeat=3, state="done")
        cd = cd_from(countdown_list(("A", "done-build")), [done])
        z = wall.countdown_state(cd, D(2026, 10, 8, 12, 0))
        self.assertEqual([(p["color"], p["state"]) for p in z["items"]], [("grau", "done")])
        self.assertIn("done", z["items"][0]["reason"])
        # twins in the same run: the same task in running with the same ALIVE is green, and in ready (not started yet) a fresh ALIVE still counts as one
        self.assertEqual(colors(cd_from(countdown_list(("A", "done-build")), [dict(done, zustand="running")])), [("A", "gruen")])
        self.assertEqual(colors(cd_from(countdown_list(("A", "done-build")), [dict(done, zustand="ready")])), [("A", "gruen")])

    def test_gleicher_name_der_laufende_ordner_geht_vor_dem_lebt_alter_des_fertigen(self):
        """The item means the task that runs now, however fresh the ALIVE of a finished namesake is."""
        running_without = task("d-build", "- just started", status_age=1, heartbeat=None, state="running", system="claude-code")
        done_fresh = task("d-build", "- old done", status_age=3, heartbeat=3, state="done", system="claude-code")
        running_future = task("d-build", "- just started", status_age=1, heartbeat=-2, state="running", system="claude-code")
        for order in ([running_without, done_fresh], [done_fresh, running_without]):
            cd = cd_from(countdown_list(("A", "d-build")), order)
            self.assertEqual((cd["items"][0]["state"], cd["items"][0]["line"]), ("running", "- just started"))
            self.assertEqual(colors(cd), [("A", "grau")])  # the running one has no ALIVE yet: grey, not the finished one's freshness
            html = wall.countdown_page({"stand": "2026-10-08 12:00:00", "countdown": cd}, None, now=D(2026, 10, 8, 12, 0))
            tile = re.search(r'<div class="kachel.*?</div>', html, re.S).group(0)  # the tile shows the running folder, not the finished one
            self.assertIn("claude-code/running", tile)
            self.assertNotIn("done", tile)
            self.assertNotIn("old done", tile)
        for order in ([running_future, done_fresh], [done_fresh, running_future]):  # an ALIVE from the future must not hand the item to the finished namesake
            cd = cd_from(countdown_list(("A", "d-build")), order)
            self.assertEqual((cd["items"][0]["state"], colors(cd)), ("running", [("A", "grau")]))
        # twin: the same two folders, the running one with an ALIVE from 3 min ago -> green, from the running folder
        green = cd_from(countdown_list(("A", "d-build")), [dict(running_without, lebt_alter_min=3), done_fresh])
        self.assertEqual((green["items"][0]["state"], colors(green)), ("running", [("A", "gruen")]))

    def test_ordner_rang_gilt_auch_bei_gleichem_lebt_alter(self):
        """The same ALIVE age in all three folders; the system names are chosen so that sorting by name alone would pick the WRONG one."""
        done = task("e-build", "- done", 5, 5, state="done", system="a-sys")
        ready = task("e-build", "- ready", 5, 5, state="ready", system="m-sys")
        running = task("e-build", "- running", 5, 5, state="running", system="z-sys")
        for order in ([done, ready, running], [running, ready, done], [ready, running, done]):
            self.assertEqual(wall.find_task(order, "e-build")["zustand"], "running")
        for order in ([done, ready], [ready, done]):  # without the running one: ready before done
            self.assertEqual(wall.find_task(order, "e-build")["zustand"], "ready")
        self.assertEqual(wall.find_task([done], "e-build")["zustand"], "done")  # twin: alone, it is found

    def test_mehrere_ordner_gleichen_namens_der_frischeste_gewinnt_unabhaengig_von_der_reihenfolge(self):
        old = task("double", "- old", 900, 900, state="done", system="other")
        new = task("double", "- new", 2, 2, state="running", system="claude-code")
        future = task("double", "- future", 1, -4, state="running", system="x")
        for order in ([old, new, future], [new, old, future], [future, old, new]):
            self.assertEqual(wall.find_task(order, "double")["system"], "claude-code")
            self.assertEqual(colors(cd_from(countdown_list(("A", "double")), order)), [("A", "gruen")])
        self.assertIsNone(wall.find_task([old], "different"))

    def test_im_selben_ordner_gewinnt_das_frischere_lebt_nicht_der_systemname(self):
        """Two running folders of one name in different systems; the alphabetically first system is the OLDER one, so only the ALIVE age (and not the
        system name, the last tie-break) can pick the right one."""
        old = task("g-build", "- old", 400, 400, state="running", system="claude-code")
        fresh = task("g-build", "- fresh", 2, 2, state="running", system="codex")
        future = task("g-build", "- future", 1, -3, state="running", system="aaa")  # sorts first of all, but a stamp from the future is no age
        for order in ([old, fresh], [fresh, old], [old, fresh, future], [future, fresh, old]):
            self.assertEqual(wall.find_task(order, "g-build")["system"], "codex", [a["system"] for a in order])
            cd = cd_from(countdown_list(("A", "g-build")), order)
            self.assertEqual((cd["items"][0]["system"], cd["items"][0]["line"], colors(cd)), ("codex", "- fresh", [("A", "gruen")]))
        # twin: with the ages the other way round the other system wins -- the pick follows the ALIVE age, not a fixed system
        reversed_ages = [dict(old, lebt_alter_min=2), dict(fresh, lebt_alter_min=400)]
        self.assertEqual(wall.find_task(reversed_ages, "g-build")["system"], "claude-code")
        # and when no folder has a usable ALIVE at all, the system name decides (stable, independent of the list order)
        without = [dict(old, lebt_alter_min=None), dict(fresh, lebt_alter_min=None)]
        self.assertEqual(wall.find_task(without, "g-build")["system"], "claude-code")
        self.assertEqual(wall.find_task(list(reversed(without)), "g-build")["system"], "claude-code")

    def test_reihenfolge_ist_die_der_datei(self):
        a = [task("zz-build", "- x", 1, 1), task("aa-build", "- x", 1, 300)]
        cd = cd_from(countdown_list(("First grey", "aa-build"), ("Second green", "zz-build"), ("Aa last", "does-not-exist")), a)
        self.assertEqual(colors(cd), [("First grey", "grau"), ("Second green", "gruen"), ("Aa last", "grau")])  # not by name, not by colour


class TestZielzeit(unittest.TestCase):
    def test_rest_und_vorbei(self):
        target = "2026-10-25 12:00"
        self.assertEqual(wall.remaining_minutes(target, D(2026, 10, 25, 10, 0))[0], 120)
        self.assertEqual(wall.remaining_minutes(target, D(2026, 10, 25, 12, 0))[0], 0)
        self.assertEqual(wall.remaining_minutes(target, D(2026, 10, 25, 13, 30))[0], -90)
        self.assertEqual(wall.remaining_minutes("2026-10-12 12:00", D(2026, 10, 10, 12, 0))[0], 2880)  # an ordinary stretch: no clock change in it
        self.assertEqual([wall.remaining_text(m) for m in (120, 45, 0, -90, None)],
                         ["2 h 0 min left", "45 min left", "target time reached", "target time passed 1 h 30 min ago", "unknown"])

    @needs_zone_data()
    def test_zeitumstellung_am_stichtag(self):
        """25.10.2026 03:00 -> 02:00 in Europe/Paris: from the day before to the target is 25 hours, not 24 (a plain difference would be an hour short)."""
        self.assertEqual(wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 24, 12, 0), "Europe/Paris"), (1500, None))
        self.assertEqual(wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 25, 1, 30), "Europe/Paris")[0], 690)  # 01:30 is still summer time
        self.assertEqual(wall.remaining_text(wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 8, 12, 0), "Europe/Paris")[0]), "17 d 1 h left")
        if hasattr(time, "tzset"):  # the same with no zone named: the zone of the process counts
            os.environ["TZ"] = "Europe/Paris"
            time.tzset()
            try:
                self.assertEqual(wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 24, 12, 0)), (1500, None))
            finally:
                os.environ["TZ"] = "UTC"
                time.tzset()

    def test_ohne_zonendaten_sagt_es(self):
        minutes, note = wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 24, 12, 0), "Nowhere/Doesnotexist")
        self.assertEqual(minutes, 1440)  # the plain difference ...
        self.assertIn("Time zone data", note)  # ... and the page admits it
        self.assertIsNone(wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 24, 12, 0))[1])  # twin: with a usable zone nothing is admitted

    def test_zielzeit_am_rand_des_zahlenbereichs_stuerzt_nicht(self):
        """Year 1 cannot be put on a zone; the function says so instead of crashing."""
        minutes, note = wall.remaining_minutes("0001-01-01 00:00", D(2026, 10, 8, 12, 0))
        self.assertIsNone(minutes)
        self.assertIn("outside", note)
        self.assertIsInstance(wall.remaining_minutes("2026-10-25 12:00", D(2026, 10, 8, 12, 0))[0], int)  # twin: an ordinary date is a number
        self.assertEqual(wall.remaining_text(None), "unknown")

    def test_ohne_zielzeit_oder_ohne_jetzt_kein_absturz(self):
        self.assertEqual(wall.remaining_minutes(None, D(2026, 10, 8))[0], None)
        self.assertEqual(wall.remaining_minutes("2026-10-25 12:00", None)[0], None)
        z = wall.countdown_state(cd_from(countdown_list(("A", "x"), target=None), []), None)
        self.assertEqual((z["rest_min"], z["total"]), (None, 1))

    def test_die_zielzeit_aendert_den_rest(self):
        now = D(2026, 10, 8, 12, 0)
        a = wall.countdown_state(cd_from(countdown_list(("A", "x"), target="2026-10-12 12:00"), []), now)["rest_min"]
        b = wall.countdown_state(cd_from(countdown_list(("A", "x"), target="2026-10-20 12:00"), []), now)["rest_min"]
        self.assertEqual((a, b), (4 * 1440, 12 * 1440))


class TestListe(unittest.TestCase):
    def test_entwurf_der_leitstelle_wird_gelesen(self):
        cd = wall.parse_countdown(DRAFT)
        self.assertEqual(cd["target"], "2026-10-25 12:00")
        self.assertEqual(cd["duration"], "2 hours without network")
        self.assertEqual([(p["label"], p["task"]) for p in cd["items"]],
                         [("Map", "map-build"), ("Shelf", "shelf-build"), ("Reading", "reading-build"), ("Reply", "reply-build"), ("Tasks", None)])
        self.assertEqual(cd["notes"], [])

    def test_beliebig_viele_zeilen_auch_keine(self):
        for n in (0, 1, 7):
            cd = wall.parse_countdown(countdown_list(*[("P%d" % i, "build-%d" % i) for i in range(n)]))
            self.assertEqual(len(cd["items"]), n)
            self.assertEqual(bool(cd["notes"]), n == 0)  # an empty list is named, a filled one is not
        many = wall.parse_countdown(countdown_list(*[("P%d" % i, "build-%d" % i) for i in range(wall.COUNT_MAX_ITEMS + 5)]))
        self.assertEqual(len(many["items"]), wall.COUNT_MAX_ITEMS)
        self.assertTrue(any("the rest is not shown" in m for m in many["notes"]))

    def test_kaputte_listen_werden_benannt_nicht_geraten(self):
        for text, keyword in (("| Item | Task |\n|---|---|\n| A | x-build |\n", "No line `Target"),
                              (countdown_list(("A", "x-build"), target="2026-13-45 99:99"), "Target time not readable"),
                              (countdown_list(("A", "x-build"), target="sometime"), "No line `Target"),
                              ("", "No line `Target")):
            cd = wall.parse_countdown(text)
            self.assertIsNone(cd["target"], text)
            self.assertTrue(any(keyword in m for m in cd["notes"]), (text, cd["notes"]))
        two = wall.parse_countdown("Target: 2026-10-25 12:00\nTarget: 2026-11-01 08:00\n| A | x-build |\n")
        self.assertEqual(two["target"], "2026-10-25 12:00")  # the first one counts, and it says so
        self.assertTrue(any("Several target lines" in m for m in two["notes"]))
        self.assertEqual(wall.parse_countdown(countdown_list(("A", "x-build")))["notes"], [])  # twin: a good list raises no note

    def test_jahr_ausserhalb_des_bereichs_ist_nicht_lesbar(self):
        """A target year outside COUNT_YEARS is named and ignored, the limits themselves are accepted."""
        self.assertEqual(wall.COUNT_YEARS, (2000, 2100))
        for target in ("0001-01-01 00:00", "1999-12-31 23:59", "2101-01-01 00:00", "9999-12-31 23:59"):
            cd = wall.parse_countdown(countdown_list(("A", "x-build"), target=target))
            self.assertIsNone(cd["target"], target)
            self.assertTrue(any("year outside 2000 to 2100" in m for m in cd["notes"]), (target, cd["notes"]))
        for target in ("2000-01-01 00:00", "2100-12-31 23:59", "2026-10-25 12:00"):  # twins: inside, the limits included
            cd = wall.parse_countdown(countdown_list(("A", "x-build"), target=target))
            self.assertEqual(cd["target"], target)
            self.assertEqual(cd["notes"], [])

    def test_markdown_in_den_zellen(self):
        cd = wall.parse_countdown(countdown_list(("**Map**", "`map-build`"), ("  Shelf ", "**shelf-build**")))
        self.assertEqual([(p["label"], p["task"]) for p in cd["items"]], [("Map", "map-build"), ("Shelf", "shelf-build")])

    def test_leere_tabellenzeile_ist_kein_punkt(self):
        cd = wall.parse_countdown(countdown_list(("A", "x-build"), ("", ""), ("B", "y-build")) + "|\n| | |\n")
        self.assertEqual([p["label"] for p in cd["items"]], ["A", "B"])

    def test_lange_namen_werden_gekuerzt(self):
        cd = wall.parse_countdown(countdown_list(("x" * 500, "y" * 500)))
        self.assertEqual(len(cd["items"][0]["label"]), wall.COUNT_ITEM_MAX)
        self.assertIsNone(cd["items"][0]["task"])  # 500 characters are no folder name


TILE_RE = re.compile(r'<div class="kachel a-(gruen|grau)"><b>([^<]*)</b>')


def stamp(minutes_ago):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - minutes_ago * 60))


def real_collector():
    try:
        from gehirn import collect_wall
        return collect_wall.collect if hasattr(collect_wall, "collect") else None
    except ImportError:
        return None


class TestSeite(unittest.TestCase):
    """The view over HTTP, behind the session lock."""

    def setUp(self):
        self.env = Environment()
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def set_data(self, raw):
        self.env.raw = raw
        self.env.app.wall.snap = None  # the next view fetches again

    def data(self, tasks, list_text):
        raw = {"stand": time.strftime("%Y-%m-%d %H:%M:%S"), "auftraege": tasks}
        if list_text is not None:
            raw["countdown"] = countdown_part(list_text)
        return raw

    @unittest.skipUnless(real_collector(), "needs the real wall collector (gehirn.collect_wall.collect), which this build does not have yet")
    def test_ende_zu_ende_beide_richtungen_mit_dem_echten_sammler(self):
        root = Path(tempfile.mkdtemp(prefix="gh-cd-"))
        self.addCleanup(__import__("shutil").rmtree, root, True)
        for name, status in (("fresh-build", "- start\nALIVE %s fresh-build: builds\n" % stamp(3)),
                             ("fake-build", "- running, running, all running\nALIVE %s fake-build: builds\n" % stamp(25)),
                             ("mute-build", "- running\n"),
                             ("future-build", "- running\nALIVE %s future-build: builds\n" % stamp(-3)),
                             ("far-future-build", "- running\nALIVE %s far-future-build: builds\n" % stamp(-120))):
            d = root / "tasks" / "running" / name
            d.mkdir(parents=True)
            (d / "STATUS.md").write_text(status, encoding="utf-8")
        (root / "boards").mkdir()
        (root / "boards" / "countdown.md").write_text(
            countdown_list(("A fresh", "fresh-build"), ("B fake", "fake-build"), ("C mute", "mute-build"), ("D future", "future-build"),
                           ("E far", "far-future-build"), ("F missing", "does-not-exist"), ("G empty", "(no task yet)"), duration="2 hours without network"),
            encoding="utf-8")
        self.set_data(real_collector()(str(root)))
        status, text, _h = self.env.req("GET", "/countdown", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertEqual(TILE_RE.findall(text), [("gruen", "A fresh"), ("grau", "B fake"), ("grau", "C mute"), ("grau", "D future"), ("grau", "E far"),
                                                 ("grau", "F missing"), ("grau", "G empty")])
        self.assertRegex(text, r"ALIVE [34] min ago")
        self.assertRegex(text, r"ALIVE 2[56] min ago, older than 15 min")
        self.assertIn("1 of 7 items", text)
        self.assertIn("Duration: 2 hours without network", text)
        self.assertIn("not found", text)

    def test_zwei_schloesser_wie_bei_den_anderen_seiten(self):
        self.set_data(self.data([task("fresh-build", "ALIVE x", 1, 1)], countdown_list(("SECRET-ITEM-NAME", "fresh-build"))))
        status, text, _h = self.env.req("GET", "/countdown")  # no session
        self.assertEqual(status, 401)
        self.assertNotIn("SECRET-ITEM-NAME", text)
        status, text, _h = self.env.req("GET", "/countdown", cookie=self.cookie)  # twin: the lock open -> the content MUST be there
        self.assertEqual(status, 200)
        self.assertIn("SECRET-ITEM-NAME", text)
        self.assertEqual(self.env.req("POST", "/countdown", "", cookie=self.cookie)[0], 404)  # nothing can be sent to the view

    def test_leiste_und_nav(self):
        self.set_data(self.data([], countdown_list(("A", "x-build"))))
        text = self.env.req("GET", "/countdown", cookie=self.cookie)[1]
        for m in ("day", "bw", "paper", "terminal", "retro"):
            self.assertIn('<a href="countdown?mode=%s">' % m, text, m)
        self.assertIn("<b>Countdown</b>", text)
        self.assertIn('<a href="./">Home</a>', text)
        self.assertIn('<a href="arms">Arms</a>', text)
        for path in ("/", "/arms"):  # the other two pages link to it
            self.assertIn('<a href="countdown">Countdown</a>', self.env.req("GET", path, cookie=self.cookie)[1], path)
        self.assertIn('<body class="m-day">', self.env.req("GET", "/countdown?mode=day", cookie=self.cookie)[1])

    def test_fremder_text_wird_maskiert(self):
        raw = self.data([task("xss-build", "- <img src=x onerror=alert(1)> running\nALIVE x", 1, 1)],
                        countdown_list(("<script>alert('item')</script>", "xss-build"), ("B", "<b>no-name</b>"), duration="<i>two</i> hours"))
        raw["countdown"]["text"] += "\nTarget: <script>alert('target')</script>\n"
        self.set_data(raw)
        text = self.env.req("GET", "/countdown", cookie=self.cookie)[1]
        for raw_markup in ("<script>alert", "<img src=x", "<b>no-name", "<i>two"):
            self.assertNotIn(raw_markup, text, raw_markup)
        self.assertIn("&lt;script&gt;alert", text)  # twin: the text IS there, as text

    def test_extreme_zielzeit_macht_die_ansicht_nicht_zu_500(self):
        """`Target: 0001-01-01 00:00` once made /countdown a 500 on every view until the file was changed."""
        self.set_data(self.data([task("x-build", "ALIVE x", 1, 1)], countdown_list(("A", "x-build"), target="0001-01-01 00:00")))
        status, text, _h = self.env.req("GET", "/countdown", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn("Remaining time unknown", text)
        self.assertIn("year outside", text)
        self.assertEqual(TILE_RE.findall(text), [("gruen", "A")])  # the items are shown all the same
        self.assertEqual(self.env.req("GET", "/", cookie=self.cookie)[0], 200)

    def test_ein_alter_sammler_ohne_den_teil_wird_ehrlich_gemeldet(self):
        self.set_data(self.data([task("x-build", "ALIVE x", 1, 1)], None))  # a collector that does not know the key
        status, text, _h = self.env.req("GET", "/countdown", cookie=self.cookie)
        self.assertEqual(status, 200)
        self.assertIn("not delivered", text)
        self.assertIn("List: not found", text)
        self.assertEqual(self.env.req("GET", "/", cookie=self.cookie)[0], 200)  # the other pages do not care
        self.assertEqual(self.env.req("GET", "/arms", cookie=self.cookie)[0], 200)

    def test_ein_fehler_im_countdown_reisst_die_liste_nicht_mit(self):
        self.set_data(self.data([task("x-build", "ALIVE x", 1, 1)], countdown_list(("A", "x-build"))))
        with open(os.devnull, "w") as nowhere, mock.patch.object(wall, "build_countdown", side_effect=RuntimeError("broken")), mock.patch("sys.stderr", new=nowhere):
            status_home = self.env.req("GET", "/", cookie=self.cookie)[0]
            status, text, _h = self.env.req("GET", "/countdown", cookie=self.cookie)
        self.assertEqual((status_home, status), (200, 200))
        self.assertIn("failed", text)
        self.assertIn("RuntimeError", text)
        self.set_data(self.env.raw)  # twin: healthy again after the next fetch
        text = self.env.req("GET", "/countdown", cookie=self.cookie)[1]
        self.assertNotIn("failed", text)
        self.assertEqual(TILE_RE.findall(text), [("gruen", "A")])


class TestAnsicht(unittest.TestCase):
    """The view function with the clock handed in."""

    def snap(self, text, tasks, stand="2026-10-08 12:00:00"):
        return {"stand": stand, "countdown": cd_from(text, tasks)}

    @needs_zone_data()
    def test_rest_kommt_von_der_host_a_uhr_nicht_von_der_uhr_des_host_b(self):
        s = self.snap(countdown_list(("A", "x-build")), [task("x-build", "- x", 1, 1)])
        with mock.patch.object(wall, "COLLECTOR_ZONE", "Europe/Paris"):
            with_clock = wall.countdown_page(s, None, "night", (0, False))
            with mock.patch("time.time", return_value=0.0):  # a machine that thinks it is 1970
                without = wall.countdown_page(s, None, "night", (0, False))
        self.assertEqual(with_clock, without)
        self.assertIn("17 d 1 h left", with_clock)  # 08.10. 12:00 -> 25.10. 12:00, one hour more for the clock change
        self.assertEqual(wall.now_from(s, 5), D(2026, 10, 8, 12, 5))
        self.assertIsNone(wall.now_from({"stand": "?"}, 0))
        self.assertIn("Remaining time unknown", wall.countdown_page({"stand": "?", "countdown": s["countdown"]}, None))  # no crash on an unreadable stamp

    @needs_zone_data()
    def test_alter_des_standes_wird_bis_jetzt_gezaehlt(self):
        s = self.snap(countdown_list(("A", "x-build")), [task("x-build", "- x", 1, 3)])
        with mock.patch.object(wall, "COLLECTOR_ZONE", "Europe/Paris"):
            self.assertEqual(TILE_RE.findall(wall.countdown_page(s, None, "night", (5, False))), [("gruen", "A")])
            text = wall.countdown_page(s, None, "night", (20, True))
            self.assertEqual(TILE_RE.findall(text), [("grau", "A")])
            self.assertIn("ALIVE 23 min ago", text)
            self.assertIn("Old data", text)
            self.assertIn("17 d 1 h left", wall.countdown_page(s, None, "night", (0, False), now=D(2026, 10, 8, 12, 0)))
            self.assertIn("17 d 0 h left", wall.countdown_page(s, None, "night", (60, False)))  # an hour later, an hour less

    def test_ort_mit_system_und_ordnername_wird_maskiert(self):
        """The system name is a folder name from the collector and may hold markup; it stands in the tile's place line, escaped."""
        a = task("place-build", "- x", 1, 1, system='<i>sys"onmouseover=alert(1) x=')
        html = wall.countdown_page(self.snap(countdown_list(("A", "place-build")), [a]), None)
        self.assertNotIn("<i>sys", html)
        self.assertNotIn('"onmouseover', html)
        self.assertIn("&lt;i&gt;sys&quot;onmouseover=alert(1)", html)  # twin: the text IS there, as text
        self.assertEqual(TILE_RE.findall(html), [("gruen", "A")])

    def test_vorbei_und_keine_zielzeit(self):
        s = self.snap(countdown_list(("A", "x-build")), [])
        self.assertIn("target time passed 1 h 30 min ago", wall.countdown_page(s, None, now=D(2026, 10, 25, 13, 30)))
        text = wall.countdown_page(self.snap(countdown_list(("A", "x-build"), target=None), []), None)
        self.assertIn("Remaining time unknown", text)
        self.assertIn("No line `Target", text)

    def test_host_a_nicht_erreichbar_steht_da(self):
        s = self.snap(countdown_list(("A", "x-build")), [])
        self.assertIn("Data source currently not reachable (DataError)", wall.countdown_page(s, "DataError"))
        self.assertNotIn("not reachable", wall.countdown_page(s, None))


if __name__ == "__main__":
    unittest.main()

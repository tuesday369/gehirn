# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the wall collector against a root folder: it reads only, ends with the heartbeat rule right, and survives poisoned input.

WHAT: tasks in all states, a PAUSE.md, a link in place of STATUS.md, a hidden folder, a status file longer than the read limit, an unreadable file,
  a folder name that is not valid UTF-8. The collector returns what the wall needs: the last five status lines, the age of the file, the age of
  the newest sane `ALIVE` line, the pause flag; it never writes, never follows a link, and one bad entry never stops the rest.
WHY SO: the wall must never show a dead agent as alive nor stop because of one poisoned file; a heartbeat from the near future must not hide a
  real one (the youngest age >= 0 wins).
USAGE: python3 -m unittest tests.test_collect_wall_page
PITFALLS: the lamp tests use the wall's `sign_of_life`; the fields of a task are made by the redaction side from the context pieces (`task_fields`).
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gehirn import collect_wall, wall
from gehirn import redact as rd


class TestSammler(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="bs-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        h = Path(self.home)
        for z, name, status in (("running", "alpha-build", "# head\n- one\n- two\n- three\n- four\n- five\n- six\n"), ("ready", "beta", "- only\n")):
            d = h / "tasks" / z / name
            d.mkdir(parents=True)
            (d / "TASK.md").write_text("# TASK %s — Title\ntext\n" % name)
            (d / "STATUS.md").write_text(status)
        (h / "tasks/running/alpha-build/PAUSE.md").write_text("pause")
        secret = h / "secret.txt"
        secret.write_text("TOP-SECRET-CONTENT")
        d = h / "tasks/running/linkbuild"
        d.mkdir()
        (d / "STATUS.md").symlink_to(secret)  # a link must not pull a foreign file into the page
        (h / "tasks/running/.claude").mkdir()  # a settings dir, not a task

    def baum(self):
        out = {}
        for root, dirs, files in os.walk(self.home):
            for f in files + dirs:
                p = os.path.join(root, f)
                st = os.lstat(p)
                out[p] = (st.st_mtime_ns, st.st_size)
        return out

    def lauf(self):
        d = collect_wall.collect(self.home)
        # title and STATUS lines leave the collector only as context pieces; the fields the tests below read are what the redaction side makes of
        # them (each line redacted WITH its context)
        d["auftraege"] = [rd.task_fields(a) for a in d.get("auftraege", [])]
        return d

    def test_sammler_liest_nur(self):
        vorher = self.baum()
        d = self.lauf()
        self.assertEqual(self.baum(), vorher)  # nothing written, nothing touched
        namen = {a["name"]: a for a in d["auftraege"]}
        self.assertEqual(namen["alpha-build"]["status"], ["- two", "- three", "- four", "- five", "- six"])  # last 5 lines
        self.assertTrue(namen["alpha-build"]["pause"])
        self.assertFalse(namen["beta"]["pause"])
        self.assertEqual(namen["beta"]["zustand"], "ready")
        self.assertEqual(namen["linkbuild"]["status"], [])
        self.assertNotIn(".claude", namen)
        self.assertNotIn("TOP-SECRET", json.dumps(d))

    def test_lebt_zeile_und_alter(self):
        d = Path(self.home) / "tasks/running/heart"
        d.mkdir()
        (d / "TASK.md").write_text("# TASK heart\n")
        zehn = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 600))
        spaeter = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + 7200))
        (d / "STATUS.md").write_text("- first line\n- ALIVE 2020-01-01 10:00\n- ALIVE %s\n- second real line\n- the app ALIVE, but nothing\n- ALIVE %s\n" % (zehn, spaeter))
        os.utime(d / "STATUS.md", (time.time() - 300 * 60,) * 2)  # the file itself changed 5 h ago
        e = {a["name"]: a for a in self.lauf()["auftraege"]}["heart"]
        self.assertEqual(e["status_alter_min"], 300)
        self.assertIn(e["lebt_alter_min"], (10, 11))  # the newest SANE heartbeat; the 2020 one is older, the future one is ignored
        self.assertEqual(e["letzte_zeile"], "- the app ALIVE, but nothing")  # heartbeat lines are not "the last line"; prose containing ALIVE is
        self.assertEqual(len(e["status"]), 5)

    JETZT = 1_791_000_000.0  # a fixed "now" (far from a DST change): these tests do not read the wall clock

    def lebt_text(self, *sekunden):
        """STATUS.md text with one `ALIVE` line per offset in seconds relative to JETZT (negative = past, positive = future)."""
        return "\n".join("- ALIVE " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.JETZT + s)) for s in sekunden) + "\n"

    def lebt_alter_fest(self, *sekunden):
        with mock.patch.object(time, "time", return_value=self.JETZT):
            return collect_wall.alive_age(self.lebt_text(*sekunden))

    def test_lebt_frisch_gewinnt_gegen_naechste_zukunft_in_jeder_reihenfolge(self):
        self.assertEqual(self.lebt_alter_fest(-180), 3)  # twin: the fresh heartbeat alone, as before
        self.assertEqual(self.lebt_alter_fest(-180, 180), 3)  # 3 min ago + 3 min ahead: the old code said -3
        self.assertEqual(self.lebt_alter_fest(180, -180), 3)  # the order of the lines does not matter
        self.assertEqual(self.lebt_alter_fest(-180, 60), 3)  # exactly -1 min: the boundary of "negative" (mutant `age < -1`)
        self.assertEqual(self.lebt_alter_fest(-180, 300), 3)  # exactly -5 min: still sane, still not allowed to hide anything
        self.assertEqual(self.lebt_alter_fest(-3600, -180, -600, 120), 3)  # the youngest of several past ones, a future one in between

    def test_lebt_nur_zukunft_bleibt_negativ_wie_bisher(self):
        self.assertEqual(self.lebt_alter_fest(180), -3)  # the only stamp lies ahead: reported as before (the page words it)
        self.assertEqual(self.lebt_alter_fest(60), -1)
        self.assertEqual(self.lebt_alter_fest(300), -5)  # the limit of "near" is 5 min
        self.assertEqual(self.lebt_alter_fest(120, 240), -4)  # several: the smallest, as the old code chose it
        self.assertEqual(self.lebt_alter_fest(240, 120), -4)

    def test_lebt_alter_null_ist_keine_zukunft(self):
        self.assertEqual(self.lebt_alter_fest(-420, 0), 0)  # a stamp of this very second is a heartbeat, not a future one (mutant `age <= 0`)
        self.assertEqual(self.lebt_alter_fest(0), 0)

    def test_lebt_ferne_zukunft_wird_weiter_uebergangen(self):
        self.assertIsNone(self.lebt_alter_fest(301))  # more than 5 min ahead: not trusted at all, not even as a negative age
        self.assertIsNone(self.lebt_alter_fest(7200))
        self.assertEqual(self.lebt_alter_fest(-180, 301), 3)
        self.assertEqual(self.lebt_alter_fest(180, 7200), -3)  # the near-future stamp is still reported when the far one is dropped

    def test_lebt_zukunft_verdeckt_kein_frisches_lebt_im_echten_lauf(self):
        """End to end through the real collector and the wall lamp, three folders in ONE run: fresh+future, only future, fresh alone."""
        def lege(name, *sekunden):
            d = Path(self.home) / "tasks/running" / name
            d.mkdir()
            (d / "TASK.md").write_text("# TASK %s\n" % name)
            jetzt = time.time()  # real wall clock here; the offsets are minutes, the checks allow one minute of run time
            (d / "STATUS.md").write_text("".join("- ALIVE %s\n" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(jetzt + s)) for s in sekunden))
            os.utime(d / "STATUS.md", (jetzt - 300 * 60,) * 2)  # the file itself changed 5 h ago: only the ALIVE lines can speak for life
        lege("l-fresh-and-future", -180, 180)
        lege("l-only-future", 180)
        lege("l-fresh-alone", -180)
        e = {a["name"]: a for a in self.lauf()["auftraege"]}
        self.assertIn(e["l-fresh-alone"]["lebt_alter_min"], (3, 4))
        self.assertIn(e["l-fresh-and-future"]["lebt_alter_min"], (3, 4))  # not -3/-2: the future stamp does not cover the real one
        self.assertIn(e["l-only-future"]["lebt_alter_min"], (-3, -2))  # twin: with no real heartbeat the negative age is still delivered
        for name in ("l-fresh-and-future", "l-fresh-alone"):  # the lamp on the wall reads the same number
            lamp, text = wall.sign_of_life(e[name]["status_alter_min"], e[name]["lebt_alter_min"])
            self.assertEqual(lamp, "gruen", name)
            self.assertIn(wall.SOURCE_HEARTBEAT, text, name)

    def test_ohne_lebt_zeile_kein_lebt_alter(self):
        e = {a["name"]: a for a in self.lauf()["auftraege"]}["alpha-build"]
        self.assertIsNone(e["lebt_alter_min"])  # twin: plain lines are no heartbeat
        self.assertIsNotNone(e["status_alter_min"])

    def test_sammler_liest_das_ende_von_status(self):
        """Of a STATUS.md longer than the read limit the END counts (newest lines, newest heartbeat), not the start."""
        d = Path(self.home) / "tasks/running/long"
        d.mkdir()
        zehn = time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() - 600))
        alt = "".join("- old line %05d with some filler text so that the file gets big\n" % i for i in range(1500))  # ~95 KiB
        (d / "STATUS.md").write_text(alt + "- second to last line\n- last real line\nALIVE %s\n" % zehn)
        self.assertGreater((d / "STATUS.md").stat().st_size, 65536 + 20000)
        e = {a["name"]: a for a in self.lauf()["auftraege"]}["long"]
        self.assertEqual(e["letzte_zeile"], "- last real line")
        self.assertEqual(e["status"][-3:-1], ["- second to last line", "- last real line"])
        self.assertIn(e["lebt_alter_min"], (10, 11))  # the heartbeat at the end is seen
        self.assertTrue(all(z.startswith(("- ", "ALIVE")) for z in e["status"]), e["status"])  # no half line from the cut

    @unittest.skipIf(os.geteuid() == 0, "root reads every file")
    def test_unlesbare_datei_kippt_die_sammlung_nicht(self):
        """One unreadable STATUS.md marks that ONE folder; the collector still delivers the rest."""
        s = Path(self.home) / "tasks/running/alpha-build/STATUS.md"
        os.chmod(s, 0)
        self.addCleanup(os.chmod, s, 0o600)
        d = self.lauf()
        namen = {a["name"]: a for a in d["auftraege"]}
        self.assertTrue(namen["alpha-build"]["unlesbar"])
        self.assertEqual(namen["alpha-build"]["status"], [])
        self.assertIsNotNone(namen["alpha-build"]["status_alter_min"])  # the age is known although the content is not
        self.assertFalse(namen["beta"]["unlesbar"])
        self.assertEqual(namen["beta"]["status"], ["- only"])  # twin: the neighbour is read as ever
        kachel = wall.build_arms({"auftraege": [namen["alpha-build"]]}, [])[0]
        self.assertIn("unreadable", kachel["line"])  # and the wall says so on the tile

    def gesund(self, d):
        """What must survive every poisoned input: the healthy tasks."""
        namen = {a["name"]: rd.task_fields(a) for a in d["auftraege"]}
        self.assertEqual(namen["alpha-build"]["status"], ["- two", "- three", "- four", "- five", "- six"])
        self.assertEqual(namen["beta"]["status"], ["- only"])

    def test_einzelnes_surrogat_kippt_die_sammlung_nicht(self):
        """A folder name that is not valid UTF-8 becomes a lone surrogate in Python, which nothing can write: the collection must neither stop nor
        name a part as failed; the stand-in is `?`, and the healthy tasks arrive."""
        bad = os.fsencode(self.home) + b"/tasks/running/bad\xff\xfename"
        os.mkdir(bad)
        d = collect_wall.collect(self.home)
        json.dumps(d, ensure_ascii=True).encode("ascii")  # plain ASCII JSON: independent of the locale
        json.dumps(d, ensure_ascii=False).encode("utf-8")  # raises on a lone surrogate: the page could not encode its answer then
        self.assertEqual(d["teilfehler"], [], "the specific handling must do it, not the catch-all of collect()")
        self.assertIn("bad??name", [a["name"] for a in d["auftraege"]])
        self.gesund(d)

    def test_sammler_schreibt_nichts_im_quelltext(self):
        root = Path(__file__).resolve().parent.parent / "gehirn"
        for name in ("collect_wall.py", "collect.py"):
            quell = (root / name).read_text()
            self.assertIn("def collect(root)", quell)  # twin: the file is the real collector
            for verboten in ("os.remove", "os.unlink", "os.rename", "os.replace", "shutil", "subprocess", "os.system", "Popen", "mkdir", "makedirs",
                             "chmod", 'open(path, "w', "'w'", '"w"', "'a'", '"a"', '"x"'):
                self.assertNotIn(verboten, quell, (name, verboten))

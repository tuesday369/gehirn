# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the wall collector side of "redact first, then cut": it cuts nothing, the wall redacts whole and cuts after.

WHAT: files in a root folder -> wall collector -> plain data -> wall tile. A title or a last status line with a planted key must arrive as a
  redacted tile text with no stump of the key.
WHY SO: the wall collector cannot redact; a cut of raw text would leave the start of a secret. A text over the limit becomes a marker, whole.
USAGE: python3 -m unittest tests.test_collect_wall_truncation
PITFALLS: the helpers come from tests/test_graph_truncation.py.
"""
import json

from gehirn import collect_wall, wall
from gehirn import redact as rd
from tests.test_graph_truncation import Tmp, fragmente, plant


class TestH3(Tmp):
    def vom_sammler(self, wert):
        return json.loads(json.dumps(collect_wall.clean(wert), ensure_ascii=True))

    def auftrag(self, titel=None, status=None, name="one-task"):
        d = self.home / "tasks" / "running" / name
        d.mkdir(parents=True, exist_ok=True)
        if titel is not None:
            (d / "TASK.md").write_text("# %s\n\nBody\n" % titel, encoding="utf-8")
        if status is not None:
            (d / "STATUS.md").write_text(status, encoding="utf-8")
        return self.vom_sammler(collect_wall.read_task("running", name, str(d)))

    def kachel(self, a):
        return wall.build_arms({"auftraege": [a]}, [])[0]

    def test_s16_titel(self):
        a = self.auftrag(titel=plant(160))
        k = self.kachel(a)
        self.assertEqual(fragmente(k["title"]), [], k["title"])
        self.assertIn("[key]", k["title"])
        self.assertEqual(self.kachel(self.auftrag(titel="Short"))["title"], "Short")  # twin: a short title arrives whole

    def test_s18_letzte_zeile(self):
        a = self.auftrag(status="- %s\n" % plant(300, schrumpfen=True))
        k = self.kachel(a)
        self.assertEqual(fragmente(rd.display_text(k["line"])), [], k["line"])
        self.assertTrue(k["line"])  # twin: there is a line

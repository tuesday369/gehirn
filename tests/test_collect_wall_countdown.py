# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the wall collector's countdown part: it hands over the text of boards/countdown.md, read only.

WHAT: the text arrives whole and the file is not touched; a missing file and a link give nothing (a link could pull a foreign file into the page);
  a long file is cut at the read limit, at a line end.
WHY SO: the wall parses and redacts the text; the collector must not read more than the list needs, nor follow a link.
USAGE: python3 -m unittest tests.test_collect_wall_countdown
PITFALLS: none known.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from gehirn import collect_wall

DRAFT = """# Countdown -- plug test

Draft. The items are a proposal.

Target: 2026-10-25 12:00
Duration: 2 hours without network

| Item | Task (folder name under tasks/running/) |
|---|---|
| Card | card-build |
| Shelf | shelf-build |
| Read aloud | read-build |
| Answer | answer-build |
| Chores | (no task yet) |
"""


class TestSammlerTeil(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="cd-home-")
        self.addCleanup(shutil.rmtree, self.home, True)
        (Path(self.home) / "tasks/running").mkdir(parents=True)
        (Path(self.home) / "boards").mkdir()

    def lauf(self):
        return json.loads(json.dumps(collect_wall.collect(self.home)))

    def test_liefert_den_text_nur_lesend(self):
        p = Path(self.home) / "boards/countdown.md"
        p.write_text(DRAFT, encoding="utf-8")
        vorher = (p.stat().st_mtime_ns, p.read_bytes())
        d = self.lauf()
        self.assertEqual(d["countdown"]["text"], DRAFT)
        self.assertEqual(d["countdown"]["pfad"], "boards/countdown.md")
        self.assertEqual(d["teilfehler"], [])
        self.assertEqual((p.stat().st_mtime_ns, p.read_bytes()), vorher)

    def test_fehlt_oder_ist_ein_link(self):
        self.assertIsNone(self.lauf()["countdown"])  # no file
        secret = Path(self.home) / "secret.txt"
        secret.write_text("TOP-SECRET-CONTENT")
        (Path(self.home) / "boards/countdown.md").symlink_to(secret)
        d = self.lauf()
        self.assertIsNone(d["countdown"])  # a link must not pull a foreign file into the page
        self.assertNotIn("TOP-SECRET", json.dumps(d))

    def test_lange_datei_wird_gekappt(self):
        (Path(self.home) / "boards/countdown.md").write_text("Target: 2026-10-25 12:00\n" + "x" * (collect_wall.MAX_LIST_TEXT * 2))
        self.assertLessEqual(len(self.lauf()["countdown"]["text"]), collect_wall.MAX_LIST_TEXT)

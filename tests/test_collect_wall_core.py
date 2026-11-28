# SPDX-License-Identifier: AGPL-3.0-or-later
"""Core test of the wall collector: the heartbeat age is worked out by one rule in both places.

WHAT: `graph.alive_age` (clock handed in) and `collect_wall.alive_age` (system clock) get the same text and the same clock and must answer alike,
  including the near-future stamp (clock skew), the far-future stamp, and prose that merely contains the word.
WHY SO: the same rule is needed on both sides; a stamp from the near future must never hide a real heartbeat.
USAGE: python3 -m unittest tests.test_collect_wall_core
PITFALLS: none known.
"""
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from gehirn import collect_wall, graph


class TestEinheiten(unittest.TestCase):
    JETZT = 1_791_000_000.0

    def test_lebt_alter_gleich_wie_im_sammler_der_seite(self):
        jetzt_naiv = datetime.fromtimestamp(self.JETZT)
        faelle = [(), (-600,), (-600, 180), (-600, 600), (-60,), (120,), (0,), (-7200, -600, -30), (299,), (301,), (-59,), (30,)]
        for sek in faelle:
            text = "".join("- ALIVE %s\n" % time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.JETZT + s)) for s in sek) + "- prose ALIVE without a date\n"
            with mock.patch.object(time, "time", return_value=self.JETZT):
                alt = collect_wall.alive_age(text)
            self.assertEqual(graph.alive_age(text, jetzt_naiv), alt, sek)
        self.assertIsNone(graph.alive_age("", jetzt_naiv))
        self.assertIsNone(graph.alive_age("- ALIVE 2026-10-03 10:00\n", None))
        self.assertEqual(graph.alive_age("- ALIVE %s\n" % (jetzt_naiv - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M"), jetzt_naiv), 10)

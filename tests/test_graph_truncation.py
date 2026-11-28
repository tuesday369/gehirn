# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the order "redact first, then cut" in the graph, and a guard that finds every slice in the source.

WHAT: a made-up key is planted so that an old cut at a fixed position would leave a stump of it that no rule recognises. Each place that cuts
  foreign text must redact the WHOLE text first (`redact_then_truncate`); the tests check the helper, its limit, the tree redaction and the
  paths of the last status line. A source guard (AST) lists every slice that cuts the end of a text in the graph, board and collector modules
  and requires a reason for each.
WHY SO: a cut before the redaction leaves the start of a secret that is shorter than any rule needs. The guard makes a new cut a decision that
  somebody has to write down.
USAGE: python3 -m unittest tests.test_graph_truncation
PITFALLS: the helpers (`plant`, `fragmente`, `Tmp`, `basis_snap`, `raw_small`, `build_small`) are imported by the other truncation test files.
"""
import ast
import json
import os
import tempfile
import unittest
from pathlib import Path

from gehirn import graph, wall
from gehirn import redact as rd

ROOT = Path(__file__).resolve().parent.parent
GEHEIM = "sk-" + "Qz7Lm9Xp" * 5
COLLECTOR_NOW = 1_790_000_000.0


def plant(grenze, abstand=12, schrumpfen=False):
    """A text in which GEHEIM begins `abstand` characters before the position `grenze`: a cut at `grenze` leaves a stump of the key that no rule
    recognises (3 + 9 characters, a rule needs `sk-` + 16). With `schrumpfen` the part before the key is ONE long mixed token, which the
    redaction shrinks to a placeholder -- so a later, smaller display cut would show the stump of the old, larger cut (400 -> 160, 600 -> 240)."""
    n = grenze - abstand - 1
    vor = ("Aa1" * n)[:n] if schrumpfen else "w" * n
    roh = vor + " " + GEHEIM
    assert roh[:grenze].count("Qz7L") >= 1 and not _erkennbar(roh[:grenze]), "premise: the old cut leaves an unrecognised stump"
    return roh


def _erkennbar(text):
    """Would the redaction recognise a key in this text? (the premise check of `plant`)"""
    return "Qz7Lm9XpQz7Lm9Xp" in text


def fragmente(text, n=8):
    """Windows of n characters of GEHEIM that stand in text (empty = nothing of the key leaks)."""
    return [GEHEIM[i:i + n] for i in range(len(GEHEIM) - n + 1) if GEHEIM[i:i + n] in text]


class Tmp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR") or "/var/tmp")
        self.addCleanup(t.cleanup)
        self.home = Path(t.name)

    def datei(self, rel, inhalt):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(inhalt, encoding="utf-8")
        return p


def basis_snap(tafeln=None, teilfehler=None):
    return {"stand": "2026-10-22 10:00:00", "punkte": {}, "linien": [], "bereiche": [], "zahlen": {"r": 0, "t": 0, "g": 0, "p": 0, "a": 0},
            "teilfehler": teilfehler or [], "tafeln": tafeln or {}}


def raw_small(**mehr):
    k = {"stand": "2026-10-22 10:00", "plaene": [], "auftraege": {"liste": []}, "kurzlinks": {}, "tafeln": {}}
    k.update(mehr)
    return k


def build_small(raw):
    return graph.build(raw, [], lambda name, topics: "other")


# The slices that cut the END of a text, with the reason why each one cannot cut raw foreign text (the guard below compares this list with the
# source; the line numbers are not part of the key).
ERLAUBT = {
    "graph.py": {
        "text[:n - 1]": "AFTER: shorten(), called on text that `excerpt` redacted",
        "line[:column]": "POS: only len(redact(line[:column])) / len(clean_line(...)) is used, the piece is never shown",
        "red[start:hi]": "AFTER: the redacted line",
        "hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]": "ID: opaque point id",
        "x[:3]": "LIST: the tuple of a mention",
        "r['name'][:-3]": "FORM: strips '.md' of a file name the directory listing gave",
        "p['name'][:-3]": "FORM: strips '.md' of a file name the directory listing gave",
        "TOO_LONG_SHORT[:n]": "FIXED: the placeholder of this module",
        "red[:max(0, n - len(mark))]": "AFTER: redact_then_truncate, after the redaction",
        "real[-1:]": "LIST: the index of the last line (last_context)",
    },
    "boards.py": {
        "cells[:2]": "LIST: table cells",
    },
    "fsafe.py": {
        "raw[:maxbytes]": "BYTES: read_head(); the flag is returned and the callers refuse a cut file",
        "parts[:-1]": "LIST: the path components of the folder that holds an entry (not text)",
    },
    "collect.py": {
        "t[:8]": "ID: short_commit, only after COMMIT_RE.fullmatch (hex)",
        "parts[1][len('refs/heads/'):]": "FORM: strips a fixed prefix",
        "ref[len('refs/heads/'):]": "FORM: strips a fixed prefix",
        "(text or '').split('\\n')[:WITHHELD_LINES]": "LIST: the first lines of a plan are only tested against the marker `Visibility: withheld`, never kept or shown",
        "names[:MAX_INPUT_FILES]": "LIST: directory entries (file names), not text",
    },
    "card.py": {
        "text[:n - 1]": "AFTER: _clip(), called only on lines that _prepare redacted whole",
        "found[:LINKS_MAX]": "LIST: the links of a card",
        "line[len(prefix):]": "FORM: strips a fixed label of a line that was redacted whole",
        "heading[len(prefix):]": "FORM: strips the plan name from the redacted first line",
        "line[len('Objection:'):]": "FORM: strips a fixed label of a line that was redacted whole",
        "x[len('role:'):]": "FORM: strips a fixed label of a redacted part",
        "x[len('next:'):]": "FORM: strips a fixed label of a redacted part",
    },
    "collect_wall.py": {
        "raw[:maxbytes]": "BYTES: read_head() reads one byte more to see the cut; the text is then cut back to its last line end and marked not whole",
        "raw[:raw.rfind(b'\\n') + 1]": "BYTES: read_head() drops the line the byte limit cut; the caller treats the end as missing context",
        "shown[-STATUS_LINES:]": "LIST: indices of the last lines of a file",
        "real[-1:]": "LIST: the index of the last real line",
    },
}


def _scheiben(datei):
    quelle = (ROOT / "gehirn" / datei).read_text(encoding="utf-8")
    baum = ast.parse(quelle)
    out = {}
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Subscript) and isinstance(knoten.slice, ast.Slice):
            sl = knoten.slice
            if sl.upper is None and sl.lower is None:
                continue  # x[:] is a copy
            if sl.upper is None and isinstance(sl.lower, ast.Constant) and isinstance(sl.lower.value, int) and sl.lower.value >= 0:
                continue  # x[1:] drops a head, it never cuts the end of a text (the end is kept whole)
            out.setdefault(ast.unparse(knoten), knoten.lineno)
    return out


class TestH(unittest.TestCase):
    """The helper and its twin."""

    def test_h1_erst_schwaerzen_dann_kuerzen(self):
        roh = plant(40)
        out = graph.redact_then_truncate(roh, 40, rd.redact)
        self.assertEqual(fragmente(out), [], out)
        self.assertIn("[key]", out)  # twin: the key is redacted WHOLE, not just missing

    def test_h2_kuerzt_und_markiert_nur_wenn_noetig(self):
        self.assertEqual(graph.redact_then_truncate("short", 40, rd.redact, "…"), "short")
        self.assertEqual(graph.redact_then_truncate("x" * 50, 10, rd.redact, "…"), "x" * 9 + "…")
        self.assertEqual(graph.redact_then_truncate("x" * 50, 10, rd.redact), "x" * 10)
        self.assertEqual(graph.redact_then_truncate(None, 10, rd.redact), "")

    def test_h3_zu_lang_gibt_marke_nie_ein_stueck(self):
        roh = "A" * 4001 + GEHEIM
        out = graph.redact_then_truncate(roh, 300, rd.redact)
        self.assertEqual(out, graph.TOO_LONG_SHORT)
        self.assertEqual(fragmente(out), [])
        self.assertEqual(graph.redact_then_truncate("x" * 4000, 5, rd.redact), "x" * 5)  # twin: exactly the limit is still redacted whole


class TestS(Tmp):
    def test_s5_letzte_zeile(self):
        status = "# Status\n- ALIVE 2026-10-22 10:00\n" + plant(300, schrumpfen=True) + "\n"
        zeile = graph.last_line(status)
        wand = rd.display_text(wall.wall_row(zeile))
        self.assertEqual(fragmente(wand), [], wand)
        self.assertIn("[key]", wand)
        self.assertEqual(graph.last_line("# Head\nhello\n"), "hello")

    def test_s5b_letzte_zeile_auf_dem_weg_ueber_baue(self):
        auftrag = {"zustand": "running", "name": "x-task", "auftrag": None, "status": plant(300, schrumpfen=True) + "\n",
                   "status_mtime": "2026-10-22 10:00", "pause": False, "unlesbar": False}
        snap = build_small(raw_small(auftraege={"liste": [auftrag]}))
        zeile = rd.task_fields(snap["countdown_auftraege"][0])["letzte_zeile"]  # the entry carries the line WITH context, the page takes it out
        self.assertEqual(fragmente(rd.display_text(wall.wall_row(zeile))), [])
        self.assertIn("[key]", zeile)  # twin: the line is there, redacted


class TestH2(unittest.TestCase):
    """The redaction is quadratic on long runs of `_`/`-` (64000 characters = 43 s); `redact_tree` replaces a text over LINE_MAX BEFORE it."""

    def test_h2_ein_mib_text_unter_zwei_sekunden(self):
        import time
        lang = "a_" * (512 * 1024)  # 1 MiB
        for form in ("wert", "schluessel", "liste", "verschachtelt", "nicht_json"):
            baum = {"wert": lang, "schluessel": {lang: 1}, "liste": [lang], "verschachtelt": {"a": {"b": [lang]}}, "nicht_json": {1, 2}}[form]
            if form == "nicht_json":
                baum = type("X", (), {"__str__": lambda s: lang})()
            gesehen = []

            def spaeher(t):  # the redaction never sees a text over LINE_MAX (and the probe itself must not hang on the old code)
                gesehen.append(len(t))
                return rd.redact(t) if len(t) <= graph.LINE_MAX else "<<LONG>>"
            graph.redact_tree(baum, spaeher)
            self.assertLessEqual(max(gesehen, default=0), graph.LINE_MAX, "%s: the redaction got a text of %s characters" % (form, max(gesehen, default=0)))
            t0 = time.monotonic()
            out = graph.redact_tree(baum, rd.redact)
            dauer = time.monotonic() - t0
            with self.subTest(form=form):
                self.assertLess(dauer, 2.0, "%s: %.1f s" % (form, dauer))
                self.assertNotIn("a_a_a_", json.dumps(out), form)
                self.assertIn(graph.TOO_LONG_SHORT, json.dumps(out), form)

    def test_h2_twin_genau_die_grenze_wird_noch_geschwaerzt(self):
        self.assertEqual(graph.redact_tree("x" * graph.LINE_MAX, rd.redact), "x" * graph.LINE_MAX)
        self.assertEqual(graph.redact_tree("x" * (graph.LINE_MAX + 1), rd.redact), graph.TOO_LONG_SHORT)
        self.assertIn("[key]", graph.redact_tree({"k": GEHEIM}, rd.redact)["k"])  # a short text IS redacted, not replaced

    def test_h2_zu_lang_enthaelt_nie_ein_stueck_des_textes(self):
        out = graph.redact_tree(["w" * 4000 + " " + GEHEIM], rd.redact)
        self.assertEqual(out, [graph.TOO_LONG_SHORT])
        self.assertEqual(fragmente(json.dumps(out), 4), [])


class TestW1Waechter(unittest.TestCase):
    def test_w1_jeder_schnitt_ist_begruendet(self):
        for datei, erlaubt in ERLAUBT.items():
            gefunden = _scheiben(datei)
            neu = {k: z for k, z in gefunden.items() if k not in erlaubt}
            self.assertEqual(neu, {}, "%s: a slice that nobody has decided on (line numbers): %s -- route it through redact_then_truncate "
                                      "or add it to ERLAUBT with the reason why it cannot cut raw foreign text" % (datei, neu))
            alt = sorted(k for k in erlaubt if k not in gefunden)
            self.assertEqual(alt, [], "%s: ERLAUBT names a slice that is gone (remove it, a stale list guards nothing): %s" % (datei, alt))

    def test_w1b_der_waechter_sieht_einen_neuen_schnitt(self):
        """The guard must be able to turn red: a planted slice of raw text is found and is on no list."""
        baum = ast.parse("def f(zeile):\n    return zeile[:400]\n")
        gefunden = [ast.unparse(k) for k in ast.walk(baum) if isinstance(k, ast.Subscript) and isinstance(k.slice, ast.Slice)]
        self.assertEqual(gefunden, ["zeile[:400]"])
        self.assertTrue(all("zeile[:400]" not in e for e in ERLAUBT.values()))


if __name__ == "__main__":
    unittest.main()

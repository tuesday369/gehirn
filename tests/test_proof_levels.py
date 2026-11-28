# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of the one table of proof strengths (plan slice GH9, idea G012).

WHAT: docs/evidence/proof-levels.v1.json is the single source of the proof levels (proven / reported / unknown): code, rank, symbol, red-probe
      words and the labels in two languages. gehirn/activity.py reads it. These tests check the table itself, the loader, that `proof_of` really
      follows the table (a changed table changes the answer), that the file is byte-canonical (so copies can be compared by sha256), and that the
      existing coding window (static/workwin.js) says the same as the table.
WHY SO: before this slice the words, symbols and accepted red-probe words lived in several places (activity.py, workwin.js, brain3d.js) and had
        already drifted (brain3d.js draws other symbols). One table + a sha256 makes a copy that differs detectable.
USAGE:  python3 -m unittest tests.test_proof_levels -v
PITFALLS: needs node for the window check (a missing node fails loudly, never skips). brain3d.js still draws its own symbols; that is slice GH3a, not
          checked here on purpose (see the report of GH9).
"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from gehirn import activity
from tests.test_w3d_workwin import JS, node

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "docs" / "evidence" / "proof-levels.v1.json"


def raw_table():
    return json.loads(TABLE.read_text(encoding="utf-8"))


def write_table(directory, data):
    path = Path(directory) / "t.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return str(path)


class TestProofLevels(unittest.TestCase):
    def test_table_is_well_formed(self):
        data = raw_table()
        self.assertEqual((data["schema"], data["id"]), (1, "proof-levels"))
        levels = data["levels"]
        self.assertEqual([l["code"] for l in levels], ["proven", "reported", "unknown"])
        self.assertEqual(sorted(l["rank"] for l in levels), [0, 1, 2])
        self.assertEqual(len({l["symbol"] for l in levels}), 3, "a level is told apart by its symbol, not only by colour")
        for l in levels:
            self.assertEqual(sorted(l["label"]), ["de", "en"])
            self.assertTrue(all(isinstance(v, str) and v for v in l["label"].values()))
        self.assertEqual(data["default"], "unknown")
        self.assertEqual(next(l for l in levels if l["code"] == "unknown")["red_probe"], [], "the default level claims no red-probe word")

    def test_proof_of_follows_the_table_for_every_word(self):
        cases = [("seen", "proven"), ("seen red", "proven"), ("Seen-Red", "proven"), ("  SEEN  ", "proven"), ("not shown", "reported"), ("not-shown", "reported"),
                 ("Not  Shown", "reported"), ("seen nothing", "unknown"), ("seen-not", "unknown"), ("", "unknown"), (None, "unknown"), (7, "unknown"), (["seen"], "unknown")]
        self.assertEqual([activity.proof_of(w) for w, _ in cases], [c for _, c in cases])
        for level in raw_table()["levels"]:  # every word the table names maps to its own level
            for word in level["red_probe"]:
                self.assertEqual(activity.proof_of(word), level["code"])

    def test_a_changed_table_changes_the_answer(self):
        data = copy.deepcopy(raw_table())
        next(l for l in data["levels"] if l["code"] == "proven")["red_probe"].append("observed red")
        with tempfile.TemporaryDirectory() as d:
            levels = activity.load_proof_levels(write_table(d, data))
        self.assertEqual(activity.proof_of("observed red", levels), "proven")
        self.assertEqual(activity.proof_of("observed red"), "unknown", "the shipped table does not know the word")
        self.assertEqual(activity.PROOF_LEVELS, activity.load_proof_levels(), "the module uses exactly the shipped file")

    def test_loader_refuses_a_broken_table(self):
        def broken(change, why=""):
            data = copy.deepcopy(raw_table())
            change(data)
            with tempfile.TemporaryDirectory() as d:
                with self.assertRaisesRegex(ValueError, why):
                    activity.load_proof_levels(write_table(d, data))
        broken(lambda t: t["levels"].append(dict(copy.deepcopy(t["levels"][0]), rank=3, symbol="▲", red_probe=[])))  # duplicate code, nothing else repeats
        broken(lambda t: t["levels"][1]["red_probe"].append("seen"))  # one word in two levels
        broken(lambda t: t.update(default="nonsense"))  # default is no level
        broken(lambda t: t["levels"][0]["red_probe"].append("Seen-Red"))  # word not in normalised form
        broken(lambda t: t["levels"][0].update(rank=0))  # ranks not distinct
        broken(lambda t: t["levels"][0]["label"].pop("de"))  # label missing
        broken(lambda t: t.update(schema=2))
        broken(lambda t: t["levels"][1].update(symbol=t["levels"][0]["symbol"]))  # duplicate symbol
        broken(lambda t: t.update(id="other"))
        broken(lambda t: t["levels"][0].update(red_probe={}))  # no array; a string would fail on its letters instead (they repeat)
        broken(lambda t: t["levels"][1].update(rank=True))  # rank 1 is free here, so only the bool test can refuse True
        broken(lambda t: t.update(levels=[]), "not a schema 1 table")  # the default check refuses this too, so the message tells which one fired
        with tempfile.TemporaryDirectory() as d:  # not JSON, and duplicate keys in the file
            p = Path(d) / "bad.json"
            p.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                activity.load_proof_levels(str(p))
            text = TABLE.read_text(encoding="utf-8")
            self.assertEqual(text.count('"default": "unknown",'), 1)
            p.write_text(text.replace('"default": "unknown",', '"default": "unknown",\n  "default": "unknown",'), encoding="utf-8")  # otherwise a valid table
            with self.assertRaises(ValueError):
                activity.load_proof_levels(str(p))
            p.write_text(text, encoding="utf-8")
            self.assertEqual(activity.load_proof_levels(str(p)), activity.PROOF_LEVELS)  # the same text without the duplicate loads
            fill = activity.PROOF_LEVELS_MAX - len(text.encode("utf-8"))  # trailing spaces keep the JSON valid: only the size can refuse the bigger file
            p.write_text(text + " " * fill, encoding="utf-8")
            self.assertEqual(activity.load_proof_levels(str(p)), activity.PROOF_LEVELS)
            p.write_text(text + " " * (fill + 1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "too big"):
                activity.load_proof_levels(str(p))
            with self.assertRaises(ValueError):
                activity.load_proof_levels(str(Path(d) / "missing.json"))

    def test_file_is_byte_canonical_and_sha_is_stable(self):
        raw = TABLE.read_bytes()
        canonical = (json.dumps(json.loads(raw.decode("utf-8")), indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        self.assertEqual(raw, canonical, "copies are compared by sha256, so the bytes must have one shape")
        self.assertEqual(activity.proof_levels_sha256(), hashlib.sha256(raw).hexdigest())
        self.assertRegex(activity.proof_levels_sha256(), r"^[0-9a-f]{64}$")

    def test_coding_window_says_what_the_table_says(self):
        for level in raw_table()["levels"]:
            info = node(JS, {"op": "pure", "fn": "proofInfo", "args": [level["code"], "en"]})["result"]
            self.assertEqual((info["proof"], info["symbol"]), (level["code"], level["symbol"]))
            self.assertEqual(info["word"], level["label"]["en"])
            info_de = node(JS, {"op": "pure", "fn": "proofInfo", "args": [level["code"], "de"]})["result"]
            self.assertEqual(info_de["word"], level["label"]["de"])


if __name__ == "__main__":
    unittest.main()

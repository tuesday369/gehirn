# SPDX-License-Identifier: AGPL-3.0-or-later
"""Self test of the documentation tools: each check must be seen to fail on a planted defect, not only to pass on good input.

WHAT: tests tools/check_links.py (a dead file, a dead anchor, a link in a code block, an unused picture), tools/facts.py
      (an untouched copy of this repository passes; a hand-edited number in an English or a German page, a German number in English
      notation, a changed source file and a changed test list each fail), tools/twins.py (a German page that differs from its English
      twin in a number, a number word, a paragraph, a list item, a table row, a code span, a code line, a diagram node, a link or a
      marker fails; a translated sentence, label or comment does not), tools/redaction_cases.py (a row that contradicts the code
      fails) and the PNG cleaning of tools/screenshots.py.
WHY SO: "green" from a checker that was never seen red proves nothing. The facts tests copy the whole repository into a temporary
        folder and run the copy's own tools, so the real tree is never modified. Not part of `python3 -m unittest discover`
        (the tools folder is not a package): it runs on demand and in the release checks.
USAGE:  python3 tools/docs_selftest.py            (about 20 s; exit 0 only if every test passes)
PITFALLS: the facts tests need the evidence file docs/evidence/facts.json to match the code; run them after `facts.py measure`.
"""
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import check_links  # noqa: E402
import facts  # noqa: E402
import redaction_cases  # noqa: E402
import screenshots  # noqa: E402
import twins  # noqa: E402


def make_tree(files):
    root = Path(tempfile.mkdtemp(prefix="gehirn-docs-"))
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return root


class TestLinks(unittest.TestCase):
    def run_check(self, files):
        root = make_tree(files)
        self.addCleanup(shutil.rmtree, root, True)
        return check_links.check(root)

    def test_good_tree_has_no_dead_link(self):
        checked, dead, external, unused = self.run_check({
            "README.md": "# Title\n[a](docs/A.md) [b](docs/A.md#second-part) ![i](docs/img/x.png) [c](#title) [e](https://example.org)\n",
            "docs/A.md": "# A\n## Second part\n", "docs/img/x.png": b"png"})
        self.assertEqual((checked, dead, len(external), unused), (4, [], 1, []))

    def test_dead_file_is_found(self):
        _c, dead, _e, _u = self.run_check({"README.md": "[a](docs/missing.md)\n"})
        self.assertEqual(len(dead), 1)
        self.assertIn("no such file", dead[0])

    def test_dead_anchor_is_found(self):
        _c, dead, _e, _u = self.run_check({"README.md": "[a](docs/A.md#nope)\n", "docs/A.md": "# A\n"})
        self.assertEqual(len(dead), 1)
        self.assertIn("no such heading", dead[0])

    def test_link_outside_the_repository_is_found(self):
        _c, dead, _e, _u = self.run_check({"README.md": "[a](../../etc/passwd)\n"})
        self.assertEqual(len(dead), 1)

    def test_html_image_and_reference_definition_are_checked(self):
        _c, dead, _e, _u = self.run_check({"README.md": '<img src="docs/img/none.png">\n\n[ref]: docs/none.md\n'})
        self.assertEqual(len(dead), 2)

    def test_code_is_not_a_link(self):
        checked, dead, _e, _u = self.run_check({"README.md": "```\n[a](nope.md)\n```\n`[b](nope2.md)`\n"})
        self.assertEqual((checked, dead), (0, []))

    def test_unused_picture_is_reported(self):
        _c, _d, _e, unused = self.run_check({"README.md": "# T\n", "docs/img/lonely.png": b"png"})
        self.assertEqual(unused, ["docs/img/lonely.png"])

    def test_duplicate_headings_are_numbered(self):
        _c, dead, _e, _u = self.run_check({"README.md": "[a](#same) [b](#same-1) [c](#same-2)\n\n# Same\n# Same\n"})
        self.assertEqual(len(dead), 1)
        self.assertIn("#same-2", dead[0])

    def test_only_the_selected_files_are_counted(self):
        files = {"README.md": "[a](docs/missing.md)\n", "README.de.md": "[b](README.md)\n"}
        root = make_tree(files)
        self.addCleanup(shutil.rmtree, root, True)
        checked, dead, _e, _u = check_links.check(root, only=lambda rel: rel.endswith(".de.md"))
        self.assertEqual((checked, dead), (1, []))
        checked, dead, _e, _u = check_links.check(root, only=lambda rel: not rel.endswith(".de.md"))
        self.assertEqual((checked, len(dead)), (1, 1))

    def test_real_tree_has_no_dead_link(self):
        checked, dead, _e, unused = check_links.check(REPO)
        self.assertEqual((dead, unused), ([], []))
        self.assertGreater(checked, 10)


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))


def png(*extra):
    header = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    data = chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
    return b"\x89PNG\r\n\x1a\n" + header + b"".join(extra) + data + chunk(b"IEND", b"")


class TestPictures(unittest.TestCase):
    def test_text_exif_and_time_chunks_are_removed(self):
        dirty = png(chunk(b"tEXt", b"Comment\0hello"), chunk(b"eXIf", b"Exif"), chunk(b"tIME", b"1234567"), chunk(b"iTXt", b"x\0\0\0\0\0y"))
        self.assertEqual(sorted(set(screenshots.png_chunks(dirty))), ["IDAT", "IEND", "IHDR", "eXIf", "iTXt", "tEXt", "tIME"])  # the planted ones are there
        clean = screenshots.strip_png(dirty)
        self.assertEqual(screenshots.png_chunks(clean), ["IHDR", "IDAT", "IEND"])

    def test_a_clean_picture_is_unchanged(self):
        clean = png()
        self.assertEqual(screenshots.strip_png(clean), clean)

    def test_a_damaged_picture_is_refused(self):
        broken = bytearray(png(chunk(b"tEXt", b"a\0b")))
        broken[-20] ^= 0xFF  # inside the IDAT checksum area
        with self.assertRaises(ValueError):
            screenshots.strip_png(bytes(broken))
        with self.assertRaises(ValueError):
            screenshots.strip_png(b"not a png at all")

    def test_the_committed_pictures_carry_no_text_chunks(self):
        pictures = sorted((REPO / "docs" / "img").glob("*.png"))
        self.assertGreater(len(pictures), 0)
        for picture in pictures:
            names = set(screenshots.png_chunks(picture.read_bytes()))
            self.assertFalse(names & screenshots.DROP_CHUNKS, picture.name)


class TestRedactionCases(unittest.TestCase):
    def run_rows(self, rows):
        path = Path(tempfile.mkdtemp(prefix="gehirn-cases-")) / "cases.tsv"
        self.addCleanup(shutil.rmtree, path.parent, True)
        path.write_text("expected\ttext\tclass\tsample\n" + "\n".join("\t".join(r) for r in rows) + "\n", encoding="utf-8")
        return [r[2] for r in redaction_cases.run(path)]

    def test_the_documented_table_matches_the_code(self):
        results = redaction_cases.run(redaction_cases.DEFAULT)
        self.assertGreater(len(results), 20)
        self.assertEqual([r for r in results if r[2]], [])

    def test_a_row_that_contradicts_the_code_is_found(self):
        wrong_hidden = ("hidden", "my password is hunter2", "x", "my password is hunter2")  # the code does not hide this
        wrong_shown = ("shown", "hunter2", "x", "token: hunter2")  # the code does hide this
        problems = self.run_rows([wrong_hidden, wrong_shown])
        self.assertEqual(len(problems), 2)
        self.assertTrue(all(problems))

    def test_a_row_whose_text_is_not_in_the_sample_is_found(self):
        problems = self.run_rows([("hidden", "absent", "x", "token: hunter2")])
        self.assertIn("tests nothing", problems[0])

    def test_a_row_that_matches_the_code_is_accepted(self):
        self.assertEqual(self.run_rows([("hidden", "hunter2", "x", "token: hunter2"), ("shown", "hunter2", "x", "my password is hunter2")]), [None, None])


TWIN_EN = """# Title

The wall refreshes at most every two minutes. Size: 3,999 lines. <!--fact:tests-->383 of 383<!--/fact--> pass.

- the item `alpha.py` is read
- the second item

| Name | Meaning |
|---|---|
| a | one thing |

```
python3 tools/x.py      # explains the line
```

```mermaid
flowchart LR
    a["First label"] --> b
```

See [the method](docs/M.md#part) and [outside](https://example.org).
"""
TWIN_DE = """# Titel

Die Wand aktualisiert sich höchstens alle zwei Minuten. Umfang: 3.999 Zeilen. <!--fact:tests-->383 von 383<!--/fact--> bestehen.

- das Element `alpha.py` wird gelesen
- das zweite Element

| Name | Bedeutung |
|---|---|
| a | eine Sache |

```
python3 tools/x.py      # erklärt die Zeile
```

```mermaid
flowchart LR
    a["Erste Beschriftung"] --> b
```

Siehe [die Methode](docs/de/M.md#teil) und [außen](https://example.org).
"""


class TestTwins(unittest.TestCase):
    """A German page must say what its English page says. Each check is seen failing on one planted difference."""

    def differences(self, german, english=TWIN_EN):
        return twins.compare(twins.facts_of(english, "en"), twins.facts_of(german, "de"), "page")

    def planted(self, old, new):
        self.assertIn(old, TWIN_DE, "the planted change must hit the German text")  # the mutation has to hit something
        return self.differences(TWIN_DE.replace(old, new))

    def test_a_faithful_translation_passes(self):
        self.assertEqual(self.differences(TWIN_DE), [])

    def test_a_changed_number_is_found(self):
        self.assertIn("numbers differ", self.planted("3.999", "3.998")[0])

    def test_thousands_notation_of_each_language_is_accepted_but_not_a_different_value(self):
        self.assertEqual(self.planted("3.999", "3.999"), [])
        self.assertNotEqual(self.planted("3.999", "39.99"), [])

    def test_a_changed_number_word_is_found(self):
        self.assertIn("numbers differ", self.planted("alle zwei Minuten", "alle drei Minuten")[0])

    def test_a_number_written_as_a_digit_instead_of_a_word_is_found(self):
        self.assertNotEqual(self.planted("alle zwei Minuten", "alle 2 Minuten"), [])

    def test_an_added_paragraph_is_found(self):
        self.assertIn("structure differs", self.planted("# Titel\n", "# Titel\n\nEin zusätzlicher Absatz.\n")[0])

    def test_a_missing_list_item_is_found(self):
        self.assertIn("structure differs", self.planted("- das zweite Element\n", "")[0])

    def test_an_added_table_row_is_found(self):
        self.assertIn("structure differs", self.planted("| a | eine Sache |\n", "| a | eine Sache |\n| b | noch eine |\n")[0])

    def test_an_added_table_column_is_found(self):
        self.assertIn("structure differs", self.planted("| Name | Bedeutung |", "| Name | Bedeutung | Mehr |")[0])

    def test_a_changed_code_span_is_found(self):
        self.assertIn("code spans differ", self.planted("`alpha.py`", "`beta.py`")[0])

    def test_a_changed_code_line_is_found_but_a_changed_comment_is_not(self):
        self.assertIn("code block", self.planted("python3 tools/x.py ", "python3 tools/y.py ")[0])
        self.assertEqual(self.planted("# erklärt die Zeile", "# etwas ganz anderes"), [])

    def test_a_changed_diagram_label_is_fine_but_an_added_node_is_not(self):
        self.assertEqual(self.planted("Erste Beschriftung", "Eine andere Beschriftung"), [])
        self.assertIn("code block", self.planted("a[\"Erste Beschriftung\"] --> b", "a[\"Erste Beschriftung\"] --> b\n    b --> c")[0])

    def test_a_changed_link_target_or_anchor_is_found(self):
        self.assertIn("links differ", self.planted("docs/de/M.md#teil", "docs/de/N.md#teil")[0])
        self.assertIn("links differ", self.planted("docs/de/M.md#teil", "docs/de/M.md")[0])
        self.assertIn("links differ", self.planted("https://example.org", "https://example.com")[0])

    def test_a_removed_or_renamed_fact_marker_is_found(self):
        self.assertIn("fact markers differ", self.planted("<!--fact:tests-->383 von 383<!--/fact-->", "383 von 383")[0])
        self.assertIn("fact markers differ", self.planted("fact:tests", "fact:mutants")[0])

    def test_the_language_switch_line_is_ignored_on_both_sides(self):
        self.assertEqual(self.differences("[English](x.md) · **Deutsch** <!--lang-->\n\n" + TWIN_DE), [])

    def test_a_missing_german_page_is_found(self):
        root = make_tree({"README.md": TWIN_EN})
        self.addCleanup(shutil.rmtree, root, True)
        self.assertIn("README.de.md: the German twin does not exist", twins.problems(root))

    def test_the_real_pages_agree(self):
        self.assertEqual(twins.problems(REPO), [])


class TestProbeVerdict(unittest.TestCase):
    """The verdict lines of the probes are read by tools/facts.py; reading the wrong line once recorded 5 of 5 for 45 mutants."""

    def test_server_probe_uses_the_all_mutants_pair(self):
        text = "x\nrequired mutants red: 5 of 5 | all mutants red: 45 of 45\ntests that turned red under at least one mutant: 300 of 352\n"
        self.assertEqual(facts.parse_probe("server", text, 0), (45, 45))

    def test_graph_probe_line(self):
        self.assertEqual(facts.parse_probe("graph", "a\nmutants red: 30 of 30\n", 0), (30, 30))

    def test_a_probe_without_verdict_is_an_error(self):
        with self.assertRaises(RuntimeError):
            facts.parse_probe("server", "nothing\n", 1)


class TestFacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.copy = Path(tempfile.mkdtemp(prefix="gehirn-copy-")) / "repo"
        shutil.copytree(REPO, cls.copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.copy.parent, ignore_errors=True)

    def setUp(self):  # every test starts from an untouched copy
        for name in ("gehirn", "tests", "docs", "README.md", "README.de.md", "SECURITY.md", "CHANGELOG.md"):
            source, target = REPO / name, self.copy / name
            if source.is_dir():
                shutil.rmtree(target, ignore_errors=True)
                shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            elif source.exists():
                shutil.copy2(source, target)

    def check(self):
        done = subprocess.run([sys.executable, str(self.copy / "tools" / "facts.py"), "check"], cwd=str(self.copy), capture_output=True, text=True)
        return done.returncode, done.stdout

    def test_untouched_copy_passes(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("marked number(s) match", out)

    def test_hand_edited_number_fails(self):
        readme = self.copy / "README.md"
        text = readme.read_text(encoding="utf-8")
        edited = text.replace("<!--fact:tests-->", "<!--fact:tests-->1", 1)
        self.assertNotEqual(text, edited, "the README has no tests marker to edit")  # the mutation must hit something
        readme.write_text(edited, encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("README.md", out)

    def edit_page(self, name, old, new):
        page = self.copy / name
        text = page.read_text(encoding="utf-8")
        self.assertIn(old, text, "the planted change must hit the page")  # the mutation has to hit something
        page.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_hand_edited_german_number_fails(self):
        self.edit_page("README.de.md", "<!--fact:tests-->", "<!--fact:tests-->1")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("README.de.md", out)

    def test_english_notation_in_a_german_page_fails(self):
        count = re.search(r"<!--fact:tests-->(\d+) von \1<!--/fact-->", (self.copy / "README.de.md").read_text(encoding="utf-8"))
        self.assertIsNotNone(count, "the German README has no tests marker")
        self.edit_page("README.de.md", "%s von %s" % (count.group(1), count.group(1)), "%s of %s" % (count.group(1), count.group(1)))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("README.de.md", out)

    def test_german_number_without_marker_that_differs_from_the_english_page_fails(self):
        self.edit_page("README.de.md", "30 Minuten", "31 Minuten")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("numbers differ", out)

    def test_added_german_paragraph_fails(self):
        page = self.copy / "docs" / "de" / "SECURITY.md"
        page.write_text(page.read_text(encoding="utf-8") + "\nEin zusätzlicher Satz, den es auf Englisch nicht gibt.\n", encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("structure differs", out)

    def test_missing_german_page_fails(self):
        (self.copy / "docs" / "de" / "DEMO.md").unlink()
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("does not exist", out)

    def test_changed_source_file_fails(self):
        target = self.copy / "gehirn" / "doctor.py"
        target.write_text(target.read_text(encoding="utf-8") + "\n# one more line\n", encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("code changed", out)

    def test_added_test_fails(self):
        (self.copy / "tests" / "test_added_by_the_selftest.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_one(self):\n        pass\n", encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1, out)

    def edit_facts(self, change):
        path = self.copy / "docs" / "evidence" / "facts.json"
        facts = json.loads(path.read_text(encoding="utf-8"))
        change(facts)
        path.write_text(json.dumps(facts, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def test_a_recorded_failing_suite_run_fails(self):
        self.edit_facts(lambda f: f["suite_runs"][0].update(ok=f["suite_runs"][0]["ok"] - 1))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("is not N of N", out)

    def test_a_recorded_skipped_test_fails(self):
        """The suite is measured on a clone without private files: a test that skips there is not a pass (the private list check is a tool)."""
        self.edit_facts(lambda f: f["suite_runs"][0].update(ok=f["suite_runs"][0]["ok"] - 1, skipped=1))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("is not N of N", out)

    def test_a_recorded_static_fact_that_is_wrong_fails(self):
        self.edit_facts(lambda f: f["static"].update(python_lines=f["static"]["python_lines"] + 1))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("static facts differ", out)

    def test_a_missing_probe_result_fails(self):
        self.edit_facts(lambda f: f.pop("probe_runs"))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("mutation probe", out)

    def test_a_probe_that_did_not_catch_everything_fails(self):
        self.edit_facts(lambda f: f["probe_runs"]["graph"].update(red=f["probe_runs"]["graph"]["of"] - 1))
        code, out = self.check()
        self.assertEqual(code, 1, out)

    def test_missing_evidence_fails(self):
        (self.copy / "docs" / "evidence" / "facts.json").unlink()
        code, _out = self.check()
        self.assertEqual(code, 1)

    def test_unknown_marker_fails(self):
        readme = self.copy / "README.md"
        readme.write_text(readme.read_text(encoding="utf-8") + "\n<!--fact:no_such_fact-->1<!--/fact-->\n", encoding="utf-8")
        code, out = self.check()
        self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main(verbosity=1)

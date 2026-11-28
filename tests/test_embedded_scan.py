# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests of gate G9 (tools/embedded_scan.py): base64 inside text files and the WebAssembly module are read, not skipped.

WHAT: runs the tool in-process on invented folders and on the real repository. Proves (1) the real tree is covered: no base64 run of 120+ characters is left
      (the invented "long key" bait is 100 characters), the one wasm module is clean, 0 findings, 0 not checked; (2) the decoy: a bait secret packed as base64 text (long
      and short run) or as base64 around binary bytes turns the gate red, with file:line and class but without the value, and a harmless
      payload next to it stays green; (3) the closed list: an opaque run that is not on KNOWN_OPAQUE, a run that decodes to a container
      and any other binary file are "not checked" (exit 2), never clean; (4) the module: a changed byte, a missing pin, an import, an extra
      export, a custom section, a home path, an absolute build path and a secret in a data segment each turn red, while the standard
      `/rustc/<hash>/` path of the Rust library stays allowed; (5) the rebuild: identical bytes -> exit 0, other bytes -> red, no cargo or a
      failing build -> exit 2 (a stub `cargo` stands in, so the suite needs no toolchain); (6) --extract writes plain text for the generic scanner.
WHY SO: the real findings of the generic scanner were "not checked" for these places; the gate replaces that with a claim that can fail, so
        each claim has a planted case in which it must fail. Every bait value comes from tests/fixtures/w3d-baits.json (no new secret in
        a source file). The real tree is read with the rebuild off: this suite does not need cargo; the rebuild itself was run by hand and
        is reproduced here with a stub.
USAGE:  python3 -m unittest tests.test_embedded_scan      (probe: python3 -m tests.mutation_probe_embedded)
PITFALLS: the module builder makes a container that only this parser reads, not a runnable module. Output of the tool must stay free of
          values: tests assert that a planted value and the base64 run itself are not in the output.
"""
import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import support_w3d

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("embedded_scan", ROOT / "tools" / "embedded_scan.py")
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)

MODULE = ROOT / "gehirn" / "static" / "gehirn-core.wasm"
HAS_MODULE = MODULE.is_file()  # the public snapshot ships core/ but not the binary
HEAD = b"\x00asm\x01\x00\x00\x00"


def uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def section(sid, payload):
    return bytes([sid]) + uleb(len(payload)) + payload


def name(text):
    raw = text.encode()
    return uleb(len(raw)) + raw


def make_wasm(exports=tuple(scan.EXPECTED_EXPORTS), imports=0, customs=(), segments=(b"plain data",)):
    mod = HEAD
    for c in customs:
        mod += section(0, name(c) + b"x")
    if imports:
        mod += section(2, uleb(imports) + b"\x00" * 4)
    mod += section(7, uleb(len(exports)) + b"".join(name(e) + b"\x00\x00" for e in sorted(exports)))
    if segments:
        mod += section(11, uleb(len(segments)) + b"".join(b"\x00\x41\x00\x0b" + uleb(len(s)) + s for s in segments))
    return mod


def b64_lines(text_or_bytes):
    raw = text_or_bytes.encode() if isinstance(text_or_bytes, str) else text_or_bytes
    return base64.b64encode(raw).decode()


class Tree:
    """A folder with files; `pin` writes gehirn/static/SHA256SUMS for the wasm files given."""

    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory(prefix="gehirn-g9-")
        test.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "tree"
        self.root.mkdir()

    def add(self, rel, data):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def pin(self, rel, data=None):
        data = data if data is not None else (self.root / rel).read_bytes()
        sums = self.root / scan.WASM_PINS
        old = sums.read_text() if sums.exists() else ""
        self.add(scan.WASM_PINS, old + "%s  %s\n" % (hashlib.sha256(data).hexdigest(), Path(rel).name))


def call(*argv):
    """main() in-process -> (exit code, output)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = scan.main(list(argv))
    return code, out.getvalue()


def baits():
    return support_w3d.Baits().values


class TestRealTree(unittest.TestCase):
    def test_the_repository_is_covered_one_module_and_no_long_base64_run(self):
        report, wasm_seen = scan.run(ROOT, None, rebuild=False)
        self.assertEqual((len(report.findings), len(report.unchecked), wasm_seen), (0, 0, int(HAS_MODULE)), report.findings + report.unchecked)
        self.assertEqual([line for line in report.covered if "base64" in line], [])
        self.assertEqual(len([line for line in report.covered if "wasm sha" in line]), int(HAS_MODULE))

    def test_cli_exit_is_3_when_clean_but_the_rebuild_was_skipped(self):
        code, out = call("--skip-rebuild")
        self.assertEqual(code, 3 if HAS_MODULE else 0, out)  # 0: no module in the tree, nothing was skipped
        self.assertIn("covered=%d findings=0 not-checked=0 wasm-modules=%d rebuild=skipped" % ((1, 1) if HAS_MODULE else (0, 0)), out)

    def test_the_long_key_bait_stays_below_the_threshold_where_a_text_scanner_takes_it_for_base64(self):
        # 120 characters of [A-Za-z0-9] are a valid base64 run: a text scanner decodes them to opaque bytes and has to report "not checked".
        # The bait works as a key at any length from 32 on (gehirn.redact), so it is kept clearly shorter than BASE64_MIN.
        value = baits()["long key"]
        self.assertLessEqual(len(value), scan.BASE64_MIN - 20)
        self.assertGreaterEqual(len(value), 64)
        for place in ("gehirn/demo.py", "tests/fixtures/events.v1.jsonl", "tests/fixtures/w3d-baits.json"):
            text = (ROOT / place).read_text(encoding="utf-8")
            self.assertIn(value, text, place)
            self.assertNotRegex(text, r"[A-Za-z0-9+/]{%d,}" % scan.BASE64_MIN, place)

    def test_the_closed_list_is_empty_until_someone_decides_otherwise(self):
        self.assertEqual(scan.KNOWN_OPAQUE, {})

    def test_a_tree_without_any_module_is_clean_with_exit_0_even_when_the_rebuild_is_skipped(self):
        tree = Tree(self)
        tree.add("core/gehirn-core/Cargo.toml", "[package]\nname = x\n")
        tree.add("README.md", "plain text\n")
        code, out = call("--root", str(tree.root), "--skip-rebuild")
        self.assertEqual(code, 0, out)
        self.assertIn("wasm-modules=0", out)

    @unittest.skipUnless(HAS_MODULE, "the Rust core module is not in this tree; build it with core/vendor.sh")
    def test_the_real_module_is_parsed_without_imports_and_with_the_documented_exports(self):
        info = scan.parse_wasm((ROOT / "gehirn" / "static" / "gehirn-core.wasm").read_bytes())
        self.assertEqual((info["imports"], set(info["exports"]), info["customs"], len(info["segments"])), (0, scan.EXPECTED_EXPORTS, [], 2))


class TestBase64Decoy(unittest.TestCase):
    def check(self, text, name="notes.txt"):
        tree = Tree(self)
        tree.add(name, text)
        report, _w = scan.run(tree.root, None, rebuild=False)
        return report

    def test_harmless_text_in_base64_is_green_and_counted(self):
        run = b64_lines("a plain sentence about the weather and nothing else, long enough to pass the threshold of the check " * 2)
        report = self.check("data = '%s'\n" % run)
        self.assertEqual((report.findings, report.unchecked, len(report.covered)), ([], [], 1))

    def test_a_bait_secret_inside_a_long_base64_run_turns_it_red_without_the_value(self):
        b = baits()
        secret = "Authorization: %s from %s and again %s " % (b["api key"], b["email"], b["phone number"])
        run = b64_lines(secret * 2)
        self.assertGreaterEqual(len(run), scan.BASE64_MIN)
        tree = Tree(self)
        tree.add("src/config.txt", "first line\nblob = %s\n" % run)
        code, out = call("--root", str(tree.root), "--skip-rebuild")
        self.assertEqual(code, 1, out)
        self.assertIn("src/config.txt:2 base64-text:", out)
        for forbidden in (b["api key"], b["email"], run[:40]):
            self.assertNotIn(forbidden, out)

    def test_a_short_base64_secret_below_the_threshold_is_found_too(self):
        run = b64_lines("token: " + baits()["marker word"].split(": ", 1)[1] + "!")
        self.assertLess(len(run), scan.BASE64_MIN)
        self.assertGreaterEqual(len(run), scan.BASE64_SHORT)
        report = self.check("x = '%s'\n" % run)
        self.assertEqual(len(report.findings), 1, report.findings)
        self.assertIn("base64-text:redact", report.findings[0])

    def test_a_secret_between_binary_bytes_is_found_in_the_strings_of_the_payload(self):
        payload = bytes(range(128, 200)) + (" " + baits()["api key"] + " ").encode() + bytes(range(200, 256))
        report = self.check("blob: '%s'\n" % b64_lines(payload))
        self.assertEqual(len(report.findings), 1, report.findings)
        self.assertIn("base64-binary-strings:", report.findings[0])

    def test_an_opaque_run_not_on_the_list_is_not_checked(self):
        payload = bytes((i * 37 + 11) % 256 for i in range(96))
        report = self.check("blob: '%s'\n" % b64_lines(payload))
        self.assertEqual((report.findings, len(report.unchecked), report.covered), ([], 1, []))
        self.assertIn("not on the list", report.unchecked[0])

    def test_a_run_on_the_closed_list_is_accepted_and_only_that_run(self):
        known = b64_lines(bytes((i * 29 + 5) % 256 for i in range(96)))
        other = b64_lines(bytes((i * 31 + 7) % 256 for i in range(96)))
        self.assertEqual((len(known), len(other)), (128, 128))
        with mock.patch.dict(scan.KNOWN_OPAQUE, {hashlib.sha256(known.encode()).hexdigest(): "invented test run"}):
            ok = self.check("v = '%s'\n" % known)
            self.assertEqual((ok.findings, ok.unchecked, len(ok.covered)), ([], [], 1))
            bad = self.check("v = '%s'\n" % other)
            self.assertEqual((bad.findings, len(bad.unchecked), bad.covered), ([], 1, []))

    def test_an_undecodable_run_of_120_characters_is_not_checked_and_a_short_one_is_ignored(self):
        odd = b64_lines(bytes((i * 41 + 3) % 256 for i in range(96)))[:121]  # a base64 text cut so that its length is 4n+1: no decoder takes it
        self.assertEqual(len(odd) % 4, 1)
        report = self.check("v = '%s'\n" % odd)
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        self.assertIn("does not decode", report.unchecked[0])
        self.assertEqual(self.check("v = '%s'\n" % odd[:61]).unchecked, [])

    def test_a_run_that_decodes_to_a_picture_is_not_checked(self):
        png = b"\x89PNG\r\n\x1a\n" + bytes((i * 7) % 256 for i in range(100))
        report = self.check("img = '%s'\n" % b64_lines(png))
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        self.assertIn("container", report.unchecked[0])

    def test_hashes_slugs_and_short_ids_are_no_base64(self):
        text = "sha = %s\nlong = %s\nslug = %s\nid = Zq3Rt7Xk9Lm2\n" % (hashlib.sha256(b"x").hexdigest() * 2, "ab" * 70, "-".join(["word-part"] * 20))
        report = self.check(text)
        self.assertEqual((report.findings, report.unchecked, report.covered), ([], [], []))

    def test_base64_inside_base64_is_flagged_by_the_long_mixed_run_rule(self):
        inner = b64_lines("note " + baits()["email"] + " " * 4 + "padding text for the length " * 5)
        outer = b64_lines("wrapper text then payload: %s end of wrapper" % inner)
        report = self.check("deep = '%s'\n" % outer)
        self.assertTrue(any("base64-text" in f for f in report.findings), report.findings)

    def test_any_other_binary_file_is_not_checked(self):
        tree = Tree(self)
        tree.add("blob.bin", bytes(range(256)))
        code, out = call("--root", str(tree.root), "--skip-rebuild")
        self.assertEqual(code, 2, out)
        self.assertIn("NOT CHECKED: blob.bin", out)

    def test_a_linked_folder_is_reported_not_skipped(self):
        tree = Tree(self)
        tree.add("real/x.txt", "plain\n")
        (tree.root / "alias").symlink_to(tree.root / "real", target_is_directory=True)
        report, _w = scan.run(tree.root, None, rebuild=False)
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        self.assertIn("alias not a regular file", report.unchecked[0])

    def test_findings_win_over_not_checked(self):
        tree = Tree(self)
        tree.add("blob.bin", bytes(range(256)))
        tree.add("x.txt", "k = '%s'\n" % b64_lines(("password: " + baits()["api key"] + " ") * 3))
        code, _out = call("--root", str(tree.root), "--skip-rebuild")
        self.assertEqual(code, 1)


class TestWasm(unittest.TestCase):
    def tree_with(self, data, pin=True, name="gehirn/static/gehirn-core.wasm"):
        tree = Tree(self)
        tree.add(name, data)
        if pin:
            tree.pin(name)
        return tree

    def report(self, tree):
        report, seen = scan.run(tree.root, None, rebuild=False)
        self.assertEqual(seen, 1)
        return report

    def test_a_pinned_module_with_expected_exports_is_clean(self):
        report = self.report(self.tree_with(make_wasm()))
        self.assertEqual((report.findings, report.unchecked, len(report.covered)), ([], [], 1))

    def test_a_module_that_is_not_pinned_or_differs_from_its_pin_is_red(self):
        self.assertTrue(any("wasm-unpinned" in f for f in self.report(self.tree_with(make_wasm(), pin=False)).findings))
        tree = self.tree_with(make_wasm())
        (tree.root / "gehirn/static/gehirn-core.wasm").write_bytes(make_wasm(segments=(b"plain datA",)))
        self.assertTrue(any("differs-from-pin" in f for f in self.report(tree).findings))

    def test_an_import_an_extra_export_and_a_custom_section_are_red(self):
        self.assertTrue(any("has-imports" in f for f in self.report(self.tree_with(make_wasm(imports=1))).findings))
        self.assertTrue(any("exports-differ" in f for f in self.report(self.tree_with(make_wasm(exports=tuple(scan.EXPECTED_EXPORTS) + ("gc_extra",)))).findings))
        self.assertTrue(any("exports-differ" in f for f in self.report(self.tree_with(make_wasm(exports=("gc_in",)))).findings))
        self.assertTrue(any("custom-sections (producers)" in f for f in self.report(self.tree_with(make_wasm(customs=("producers",)))).findings))

    def test_a_home_path_an_absolute_path_and_a_secret_in_a_data_segment_are_red(self):
        home = "/ho" "me/someone/.cargo/registry/src/crate/lib.rs"
        for text, klass in ((home, "home-path"), (home, "cargo-cache-path"), ("/opt/build/tree/lib.rs", "absolute-path"), (baits()["api key"], "key")):
            with self.subTest(klass=klass):
                findings = self.report(self.tree_with(make_wasm(segments=(b"ok string here", text.encode())))).findings
                self.assertTrue(any("wasm-strings:" in f and klass in f for f in findings), findings)

    def test_the_standard_library_path_of_the_toolchain_stays_allowed(self):
        std = "/rustc/" + "0123456789abcdef0123456789abcdef01234567" + "/library/core/src/str/mod.rs"
        vendored = "/rust/deps/dlmalloc-0.2.13/src/dlmalloc.rs"
        report = self.report(self.tree_with(make_wasm(segments=(std.encode(), vendored.encode(), b"src/layout.rs"))))
        self.assertEqual((report.findings, report.unchecked), ([], []))

    def test_a_module_that_cannot_be_parsed_is_not_checked(self):
        data = HEAD + section(7, b"\x05\x03ab")  # export vector runs past the section
        report = self.report(self.tree_with(data))
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        data = HEAD + b"\x0b\xff"  # section size runs past the end
        self.assertEqual(len(self.report(self.tree_with(data)).unchecked), 1)

    def test_a_module_in_another_folder_is_found_and_needs_the_pin_of_the_same_name(self):
        tree = Tree(self)
        tree.add("elsewhere/other.wasm", make_wasm())
        self.assertTrue(any("wasm-unpinned" in f for f in self.report(tree).findings))


class TestRebuild(unittest.TestCase):
    def stub(self, tree, body):
        bindir = Path(tree.tmp.name) / "bin"
        bindir.mkdir()
        cargo = bindir / "cargo"
        cargo.write_text("#!/bin/sh\n" + body + "\n")
        cargo.chmod(cargo.stat().st_mode | stat.S_IXUSR)
        return bindir

    def tree(self):
        tree = Tree(self)
        tree.add("core/gehirn-core/Cargo.toml", "[package]\nname = 'x'\n")
        self.module = make_wasm()
        tree.add("gehirn/static/gehirn-core.wasm", self.module)
        tree.pin("gehirn/static/gehirn-core.wasm")
        return tree

    def write_module(self, data):
        # the stub copies a prepared file to where cargo would put the build
        return "mkdir -p \"$CARGO_TARGET_DIR/wasm32-unknown-unknown/release\"; cp %s \"$CARGO_TARGET_DIR/wasm32-unknown-unknown/release/gehirn_core.wasm\"" % data

    def run_with(self, tree, bindir):
        with mock.patch.dict(os.environ, {"PATH": str(bindir) + (os.pathsep + "/usr/bin:/bin" if (bindir / "cargo").exists() else "")}):
            return scan.run(tree.root, None, rebuild=True)[0]

    def test_identical_bytes_are_covered_and_the_exit_is_0(self):
        tree = self.tree()
        bindir = self.stub(tree, self.write_module(tree.root / "gehirn/static/gehirn-core.wasm"))
        report = self.run_with(tree, bindir)
        self.assertEqual((report.findings, report.unchecked), ([], []))
        self.assertTrue(any("identical bytes" in c for c in report.covered))
        with mock.patch.dict(os.environ, {"PATH": str(bindir) + os.pathsep + "/usr/bin:/bin"}):
            code, out = call("--root", str(tree.root))
        self.assertEqual(code, 0, out)

    def test_other_bytes_mean_the_module_is_not_from_the_source(self):
        tree = self.tree()
        other = Path(tree.tmp.name) / "other.wasm"
        other.write_bytes(make_wasm(segments=(b"another data",)))
        report = self.run_with(tree, self.stub(tree, self.write_module(other)))
        self.assertEqual(len(report.findings), 1, report.findings)
        self.assertIn("wasm-not-reproduced-from-core", report.findings[0])

    def test_no_cargo_or_a_failing_build_is_not_checked_never_clean(self):
        tree = self.tree()
        empty = Path(tree.tmp.name) / "empty"
        empty.mkdir()
        report = self.run_with(tree, empty)
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        self.assertIn("cargo not found", report.unchecked[0])
        report = self.run_with(tree, self.stub(tree, "exit 3"))
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        self.assertIn("build failed", report.unchecked[0])

    def test_a_build_that_takes_too_long_is_not_checked(self):
        tree = self.tree()
        bindir = self.stub(tree, "exit 0")
        with mock.patch.object(scan.subprocess, "run", side_effect=scan.subprocess.TimeoutExpired("cargo", 900)):
            report = self.run_with(tree, bindir)
        self.assertEqual((report.findings, len(report.unchecked)), ([], 1))
        self.assertIn("longer than", report.unchecked[0])

    def test_the_build_runs_on_a_copy_and_leaves_the_tree_untouched(self):
        tree = self.tree()
        before = sorted(p.relative_to(tree.root).as_posix() for p in tree.root.rglob("*"))
        self.run_with(tree, self.stub(tree, "touch \"$CARGO_TARGET_DIR/marker\"; exit 3"))
        self.assertEqual(sorted(p.relative_to(tree.root).as_posix() for p in tree.root.rglob("*")), before)


class TestExtract(unittest.TestCase):
    def test_decoded_text_and_wasm_strings_are_written_as_plain_text(self):
        tree = Tree(self)
        phrase = "a harmless sentence about the weather, written for the extract folder"
        tree.add("a.txt", "x = '%s'\n" % b64_lines((phrase + " ") * 3))
        tree.add("gehirn/static/m.wasm", make_wasm(segments=(b"visible-word-in-data" + b"\x00\x01\x02\x03\x04" + b"A" * 130,)))
        tree.pin("gehirn/static/m.wasm")
        out = Path(tree.tmp.name) / "out"
        code, text = call("--root", str(tree.root), "--skip-rebuild", "--extract", str(out))
        self.assertEqual(code, 3, text)
        files = sorted(out.iterdir())
        self.assertEqual(len(files), 2, files)
        joined = {f.name.split("-")[1]: f.read_text(encoding="utf-8") for f in files}
        self.assertIn(phrase, joined[[k for k in joined if k != "wasm"][0]])
        self.assertIn("visible-word-in-data", joined["wasm"])
        self.assertTrue(all(len(line) <= 61 + len("string:  ;") for line in joined["wasm"].splitlines()), "long strings are cut")
        self.assertNotIn("\x00", joined["wasm"])

    def test_the_hex_digit_table_is_replaced_and_noise_without_letters_is_dropped(self):
        tree = Tree(self)
        tree.add("gehirn/static/m.wasm", make_wasm(segments=(b"0x0123456789ABCDEFtrue", b"|-+=")))
        tree.pin("gehirn/static/m.wasm")
        out = Path(tree.tmp.name) / "out"
        call("--root", str(tree.root), "--skip-rebuild", "--extract", str(out))
        text = next(out.iterdir()).read_text(encoding="utf-8")
        self.assertIn("<hexdigits>", text)
        self.assertNotIn("0123456789ABCDEF", text)
        self.assertNotIn("|-+=", text)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of gate G9 (tools/embedded_scan.py): every mutant must turn at least one test of tests/test_embedded_scan.py red.

WHAT: runs the G9 tests once unchanged (all must be green), then once per mutant with one piece of the tool broken on purpose through
      mock.patch.object (an attribute that does not exist raises, so a mutant cannot silently change nothing).
WHY SO: a test that was never seen red proves nothing, and a mutant that changes nothing proves nothing either. "Green before, red
        after" for each of the mutants is the evidence that the planted cases (secret in base64, closed list, pin, imports, exports,
        paths, rebuild, extract) really bite.
USAGE:  python3 -m tests.mutation_probe_embedded      (exit 0 only when the baseline is green and every mutant is red)
PITFALLS: runs in-process on the module object the tests loaded (tests.test_embedded_scan.scan); the patches are undone after each mutant.
"""
import hashlib
import io
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests import test_embedded_scan as T

scan = T.scan


class Anything(dict):
    def __contains__(self, key):
        return True


class Nothing(dict):
    def __contains__(self, key):
        return False


def _wasm_info(**changes):
    original = scan.parse_wasm

    def parse(data):
        info = original(data)
        info.update(changes(info) if callable(changes) else changes)
        return info
    return parse


def _file_digest_rebuild(root):
    return hashlib.sha256((Path(root) / "gehirn" / "static" / "gehirn-core.wasm").read_bytes()).hexdigest(), None


MUTANTS = (
    ("redaction blind", "redact_classes", lambda: (lambda text, binary=False: [])),
    ("base64 never decodes", "decode_run", lambda: (lambda run: None)),
    ("nothing looks like base64", "looks_like_base64", lambda: (lambda run: False)),
    ("decoded text never readable", "printable_text", lambda: (lambda data: None)),
    ("no printable strings", "strings_of", lambda: (lambda data: [])),
    ("closed list never consulted", "KNOWN_OPAQUE", lambda: Nothing()),
    ("closed list accepts every run", "KNOWN_OPAQUE", lambda: Anything()),
    ("findings are dropped", "Report", lambda: type("R", (scan.Report,), {"finding": lambda self, where, klass: None})),
    ("module scan off", "scan_wasm", lambda: (lambda *args, **kwargs: None)),
    ("imports never counted", "parse_wasm", lambda: _wasm_info(imports=0)),
    ("exports always as expected", "parse_wasm", lambda: _wasm_info(exports=sorted(scan.EXPECTED_EXPORTS))),
    ("custom sections never seen", "parse_wasm", lambda: _wasm_info(customs=[])),
    ("no path rules", "PATH_RULES", lambda: ()),
    ("every absolute path allowed", "ABS_PATH_OK_RE", lambda: re.compile("")),
    ("pins never found", "pins_of", lambda: (lambda root: {})),
    ("rebuild always reproduces", "rebuild_sha", lambda: _file_digest_rebuild),
    ("rebuild never possible", "rebuild_sha", lambda: (lambda root: (None, "off"))),
    ("extract cuts everything away", "chunks", lambda: (lambda text, *a, **k: [])),
    ("hex digit table kept", "HEXDIGITS_RE", lambda: re.compile("(?!)")),
    ("noise strings kept", "WORDLIKE_RE", lambda: re.compile("")),
)


def run_tests():
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(unittest.defaultTestLoader.loadTestsFromModule(T))
    return result.testsRun, len(result.failures) + len(result.errors)


def main():
    total, bad = run_tests()
    print("baseline: %d of %d tests green" % (total - bad, total))
    if bad:
        return 1
    survivors = 0
    for label, attr, make in MUTANTS:
        with mock.patch.object(scan, attr, make()):
            _total, red = run_tests()
        print("%-34s %s (%d tests red)" % (label, "red" if red else "SURVIVED", red))
        survivors += 0 if red else 1
    print("mutants red: %d of %d" % (len(MUTANTS) - survivors, len(MUTANTS)))
    return 1 if survivors else 0


if __name__ == "__main__":
    sys.exit(main())

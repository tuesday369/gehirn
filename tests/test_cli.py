# SPDX-License-Identifier: AGPL-3.0-or-later
"""Smoke tests of the command line entry point.

WHAT: the program starts, shows its help, and refuses an unknown command.
WHY SO: a subprocess with a minimal environment proves that `python3 -m gehirn` works from a fresh clone.
USAGE: python3 -m unittest discover -v
PITFALLS: the environment is scrubbed on purpose; nothing from the caller's home or shell leaks into the run.
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "gehirn", *args],
        cwd=ROOT, env=CLEAN_ENV, capture_output=True, text=True, timeout=30,
    )


class TestCli(unittest.TestCase):
    def test_help_exits_zero(self):
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage", result.stdout.lower())
        for command in ("demo", "serve", "doctor"):
            self.assertIn(command, result.stdout)

    def test_unknown_subcommand_exits_two(self):
        result = run_cli("no-such-command")
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()

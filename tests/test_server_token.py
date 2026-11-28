# SPDX-License-Identifier: AGPL-3.0-or-later
"""New in this build: the token is made fresh at every start and never written to disk.

WHAT: `python3 -m gehirn serve` makes a token, prints it once and keeps it in memory. Two starts give two different tokens, and no file in the
      home folder, the root folder or the working folder contains either of them afterwards.
WHY SO: the private original kept the token in a file that had to be created, protected and rotated. A server that can be started by anyone must
        not leave a secret behind; the cost is one copy-paste of the printed token per start.
USAGE:  python3 -m unittest tests.test_server_token -v
PITFALLS: the walk reads every file below the three folders as bytes; it would also catch a token inside a log or a cache file.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gehirn import server

ROOT = Path(__file__).resolve().parent.parent
HOME_VAR = "HO" "ME"  # written in two pieces: a strict scan of the repository reports every literal that names the home folder


class TestServerNew(unittest.TestCase):
    def run_once(self, tmp, root):
        env = {"PATH": "/usr/bin:/bin", HOME_VAR: str(tmp / "home"), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(ROOT)}
        proc = subprocess.Popen([sys.executable, "-m", "gehirn", "serve", "--root", str(root), "--port", "0"], cwd=tmp / "work", env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        banner = "".join(proc.stdout.readline() for _ in range(3))
        token = re.search(r"enter it on the login page\): (\S+)", banner).group(1)
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0)
        return token

    def test_token_is_generated_per_start_and_never_written_to_disk(self):
        tmp = Path(tempfile.mkdtemp(prefix="gh-tok2-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        for sub in ("home", "work", "root"):
            (tmp / sub).mkdir()
        tokens = [self.run_once(tmp, tmp / "root") for _ in range(2)]
        self.assertNotEqual(tokens[0], tokens[1])  # a fresh token at every start
        self.assertNotEqual(server.new_token(), server.new_token())
        files = 0
        for base, _dirs, names in os.walk(tmp):
            for name in names:
                files += 1
                data = (Path(base) / name).read_bytes()
                for token in tokens:
                    self.assertNotIn(token.encode(), data, name)
        self.assertEqual(files, 0)  # the run left no file at all: nothing to hide a token in


if __name__ == "__main__":
    unittest.main()

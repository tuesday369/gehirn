# SPDX-License-Identifier: AGPL-3.0-or-later
"""Setup check: Python version, loopback binding, pinned assets, readable root.

WHAT: `python3 -m gehirn doctor [--root DIR]` prints one line per check (OK / PROBLEM / SKIPPED) and exits 0 only if nothing is a PROBLEM.
WHY SO: the checks look at the things that go wrong on a fresh machine (old Python, a vendored script that does not match its pinned hash, an
        unreadable folder) and at the one safety property that must never regress: the server refuses every address but loopback.
USAGE:  python3 -m gehirn doctor --root ./my-root
PITFALLS: the checks only read. A check that cannot run says SKIPPED with the reason, never OK.
"""
import os
import sys

from . import server

MIN_PYTHON = (3, 11)


def _python():
    ok = sys.version_info >= MIN_PYTHON
    return ok, "Python %d.%d.%d (needs %d.%d or newer)" % (tuple(sys.version_info[:3]) + MIN_PYTHON)


def _loopback():
    refused = []
    for bad in ("0.0.0.0", "::", "192.0.2.1"):
        try:
            server.check_address(bad)
        except ValueError:
            refused.append(bad)
    ok = len(refused) == 3 and server.check_address("127.0.0.1") == "127.0.0.1"
    return ok, "binding is limited to loopback (refused: %s)" % ", ".join(refused)


def _assets():
    try:
        from . import boards
        files = [boards.static_asset(n) for n in server.GRAPH_SCRIPTS]
    except (ImportError, AttributeError) as e:
        return None, "graph scripts: cannot check (%s)" % type(e).__name__
    missing = [n for n, f in zip(server.GRAPH_SCRIPTS, files) if not f]
    return (not missing), ("graph scripts present and matching their pinned hash" if not missing else "graph scripts missing or not matching: %s" % ", ".join(missing))


def _root(root):
    if root is None:
        return None, "root folder: not given"
    ok = os.path.isdir(root) and os.access(root, os.R_OK | os.X_OK)
    return ok, "root folder %s is %sreadable" % (root, "" if ok else "not ")


def run(root=None):
    problems = 0
    for check in (_python, _loopback, _assets, lambda: _root(root)):
        ok, text = check()
        label = "SKIPPED" if ok is None else ("OK" if ok else "PROBLEM")
        problems += ok is False
        print("%-8s %s" % (label, text))
    return 1 if problems else 0

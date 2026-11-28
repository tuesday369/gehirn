# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared helpers of the coding-window tests (strand S-C): a throw-away root, the bait secrets, a leak check.

WHAT: `make_root()` creates a root folder with `tasks/<state>/<name>/`; `Baits` loads tests/fixtures/w3d-baits.json and says whether any bait (or a
      long piece of one) is inside a text; `snapshot()` builds the small piece of the graph snapshot the work answer needs.
WHY SO: the leak check looks for the declared fragments AND for every 24-character window of the long baits, so a cut that leaves a stump of a key
        (the failure "cut before redacting") is found even when the stump is not one of the declared fragments.
USAGE:  from tests.support_w3d import make_root, Baits, snapshot
PITFALLS: everything is invented; the roots live under the system temp folder and are removed by the test's cleanup.
"""
import contextlib
import hashlib
import json
import os
import shutil
import signal
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
STAND = "2026-10-25 20:38:00"


def point_id(state, name):
    """The id the graph gives a task point (same formula as graph.point_id)."""
    return "a" + hashlib.sha256(("task:%s/%s" % (state, name)).encode("utf-8")).hexdigest()[:12]


def snapshot(*tasks, stand=STAND):
    """A snapshot with task points: tasks = (state, name[, heartbeat age in minutes]). Returns (snap, {name: point id})."""
    points, ids = {}, {}
    for t in tasks:
        state, name = t[0], t[1]
        pid = point_id(state, name)
        points[pid] = {"id": pid, "sorte": "a", "name": name, "zustand": state, "lebt_alter_min": t[2] if len(t) > 2 else 1}
        ids[name] = pid
    return {"stand": stand, "punkte": points}, ids


def make_root(testcase, *tasks):
    """A root folder with the given (state, name) task folders. Removed at cleanup."""
    root = tempfile.mkdtemp(prefix="gh-w3dc-")
    testcase.addCleanup(shutil.rmtree, root, True)
    for state, name in tasks:
        os.makedirs(os.path.join(root, "tasks", state, name))
    return root


def write(root, rel, data, mode="wb"):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as f:
        f.write(data if isinstance(data, bytes) or "b" not in mode else data.encode())
    return path


class Baits:
    """The six bait secrets of tests/fixtures/w3d-baits.json."""

    def __init__(self):
        doc = json.loads((FIX / "w3d-baits.json").read_text(encoding="utf-8"))
        self.items = doc["baits"]
        self.values = {b["name"]: b["value"] for b in self.items}
        self.pieces = []
        for b in self.items:
            self.pieces.extend(b["fragments"])
            v = b["value"]
            if len(v) >= 24:  # a stump of a long key: every window of 24 characters
                self.pieces.extend(v[i:i + 24] for i in range(0, len(v) - 23))

    def leaks(self, text):
        """The pieces found in `text` (empty list = clean). Also looks at the JSON-escaped form of the text."""
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        escaped = text.replace("\\u002b", "+").replace("\\u0026", "&")
        return sorted({p for p in self.pieces if p in text or p in escaped})


@contextlib.contextmanager
def deadline(seconds):
    """Fail the test (instead of hanging it) when the block does not end in time: a read that blocks on a FIFO is interrupted by the alarm."""
    def fire(*_):
        raise AssertionError("did not finish within %d s: a read blocked" % seconds)
    old = signal.signal(signal.SIGALRM, fire)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)

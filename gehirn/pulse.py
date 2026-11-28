# SPDX-License-Identifier: AGPL-3.0-or-later
"""The small answer of /gehirn/pulse.json: which neurons fire right now (3D view, strand S-B).

WHAT: `pulse_json(root, snap, redact, minutes_offset)` returns the bytes of the JSON answer (shape: tests/fixtures/pulse.v1.json; the browser compares
      two answers with `spikesFrom` in static/firing.js). Per running task of the snapshot: `id`, traffic light `l`, heartbeat age `la`, number of
      heartbeat lines `alive_n`, number of events `steps_n`, the last event (`last_kind`, `last_at`, `last_text`), and, only when gate events exist,
      `gates` (latest result per gate). Per repo of the snapshot: the tip `commit`. `cut` is true when the answer had to be shortened to fit 64 KiB.
WHY SO: the browser asks every 5 s, so this has its own small collector: only `tasks/running/<name>/STATUS.md` (tail), `events.jsonl` (tail, docs/EVENTS.md)
        and the repo tips, all through `fsafe` (no link followed, nothing outside `root`). The result is kept for TTL seconds per root: any number of
        viewers cost one read per 5 s. The snapshot says WHICH tasks exist (their point ids, never a path from a visitor); the files say what happened.
        The one extra field `gates` is additive: an answer without it still works in firing.js (a gate event is then shown as a plain event).
USAGE:  not a command; called by the server for GET /gehirn/pulse.json behind the login (gehirn/server.py).
PITFALLS: every text of an event goes through `redact` FIRST and is cut to 160 characters after (`graph.redact_then_truncate`); the server passes the
          free-text redaction. Lines of the stream are checked by the shared door `events.validate_event`; a line over 4 KiB, not JSON, of an unknown kind,
          or more than 5 minutes ahead of the clock is not counted and never shown. `alive_n` counts the heartbeat lines in the last 64 KiB of
          STATUS.md, so it stops growing for a very long file -- the age `la` falling is the second signal for a new heartbeat. Clock: `_now` (naive local
          time, like the collector) and `_clock` (monotonic, for the TTL) can be replaced in tests.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta

from . import collect, events, fsafe, graph
from .collect_wall import ALIVE_RE

TTL = 5.0  # seconds a collected state is reused
ANSWER_MAX = 64 * 1024  # bytes of one answer; more is cut (tasks first), never sent
TEXT_MAX = 160  # characters of the last text, counted after redaction
STATUS_TAIL = 64 * 1024  # bytes of STATUS.md that are looked at, counted from the end
RUNNING = "running"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"

_clock = time.monotonic  # TTL clock; tests replace it
_now = datetime.now  # collector clock, naive local time (like `collect`); tests replace it
_lock = threading.Lock()
_cache = {}  # root -> {"key", "at", "raw", "built": (offset, redact, bytes)}


def _fixed_words(ev):
    """The text that stands for an event of this kind. Free text only for step, error, commit subject; the rest is built from fixed words."""
    kind = ev["kind"]
    if kind in ("step", "error"):
        return ev["text"]
    if kind == "tool":
        return ev["name"] + (" " + ev["path"] if "path" in ev else "")
    if kind == "test":
        return "%d of %d tests passed" % (ev["passed"], ev["total"])
    if kind == "gate":
        return "%s %s%s" % (ev["gate"], ev["result"], " " + ev["count"] if "count" in ev else "")
    if kind == "commit":
        return "%s: %s" % (ev["repo"], ev["subject"])
    if kind == "end":
        return "end " + ev["result"]
    return None  # start


def _read_status(folder, root, now):
    """(heartbeat age in minutes or None, number of heartbeat lines) from the end of STATUS.md."""
    try:
        text, _st, _cut = fsafe.read_tail(os.path.join(folder, collect.STATUS_FILE), STATUS_TAIL, root)
    except OSError:
        return None, 0
    return graph.alive_age(text, now), sum(1 for line in text.splitlines() if ALIVE_RE.search(line))


def _read_events(folder, root, now):
    """(count of valid events, last valid event or None, {gate: latest result}) from the tail of events.jsonl."""
    try:
        text, _st, _cut = fsafe.read_tail(os.path.join(folder, "events.jsonl"), events.TAIL_MAX, root)
    except OSError:
        return 0, None, {}
    horizon = now + timedelta(minutes=events.FUTURE_MIN)
    count, last, gates = 0, None, {}
    for line in text.split("\n"):
        if not line.strip() or len(line.encode("utf-8", "replace")) + 1 > events.LINE_MAX:
            continue
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            continue
        ok, ev = events.validate_event(obj)
        if not ok:
            continue
        try:
            at = datetime.strptime(ev["at"], TIME_FORMAT)
        except ValueError:  # 2026-13-45: the shape is right, the date is not
            continue
        if at > horizon:  # "future": the reader decides, and does not count it
            continue
        count, last = count + 1, ev
        if ev["kind"] == "gate":
            gates[ev["gate"]] = ev["result"]
    return count, last, gates


def _collect(root, snap):
    """The raw state (files read now). Texts are NOT redacted yet: that happens per answer, with the function the caller passes."""
    now = _now()
    tasks, repos_wanted = [], {}
    for p in (snap.get("punkte") or {}).values():
        name = p.get("name")
        if p.get("sorte") == "a" and p.get("zustand") == RUNNING and isinstance(name, str) and collect.NAME_RE.fullmatch(name):
            folder = os.path.join(root, collect.LAYOUT["tasks"], RUNNING, name)
            age, alive_n = _read_status(folder, root, now)
            steps_n, last, gates = _read_events(folder, root, now)
            tasks.append({"id": p["id"], "age": age, "alive_n": alive_n, "steps_n": steps_n, "last": last, "gates": gates})
        elif p.get("sorte") == "g" and isinstance(name, str):
            repos_wanted[name] = p["id"]
    repos = []
    if repos_wanted:
        for r in collect.read_repos(root):
            if r["name"] in repos_wanted and r.get("commit"):
                repos.append({"id": repos_wanted[r["name"]], "commit": r["commit"]})
    return {"stand": now.strftime(TIME_FORMAT), "tasks": tasks, "repos": repos}


def _text(raw, redact):
    if raw is None:
        return None
    return " ".join(graph.redact_then_truncate(raw, TEXT_MAX, redact).split())  # redact the whole text, then cut; one line


def _dump(data):
    out = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return out.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").encode("ascii")


def _answer(raw, offset, redact):
    tasks = []
    for t in raw["tasks"]:
        last = t["last"]
        d = {"id": t["id"], "l": graph.alive_state(t["age"]), "la": t["age"] if t["age"] is not None and t["age"] >= 0 else None,
             "alive_n": t["alive_n"], "steps_n": t["steps_n"], "last_kind": last["kind"] if last else None, "last_at": last["at"] if last else None,
             "last_text": _text(_fixed_words(last), redact) if last else None}
        if t["gates"]:
            d["gates"] = dict(t["gates"])
        tasks.append(d)
    repos = [dict(r) for r in raw["repos"]]

    def build(n_tasks, n_repos, cut):
        return _dump({"v": 1, "stand": raw["stand"], "alter_min": int(offset), "cut": cut, "tasks": tasks[:n_tasks], "repos": repos[:n_repos]})

    body = build(len(tasks), len(repos), False)
    if len(body) <= ANSWER_MAX:
        return body
    tasks.sort(key=lambda d: (d["la"] is None, d["la"] or 0))  # too big: the freshest tasks stay, then the repos are shortened if they alone are too big
    k = _largest_fit(lambda n: build(n, len(repos), True), len(tasks))
    if len(build(k, len(repos), True)) <= ANSWER_MAX:
        return build(k, len(repos), True)
    return build(0, _largest_fit(lambda n: build(0, n, True), len(repos)), True)


def _largest_fit(build, n):
    """The largest k in 0..n for which build(k) fits ANSWER_MAX (bisection; build(0) is assumed to fit)."""
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(build(mid)) <= ANSWER_MAX:
            lo = mid
        else:
            hi = mid - 1
    return lo


def pulse_json(root, snap, redact, minutes_offset=0):
    """Bytes of the pulse answer. The files are read at most every TTL seconds per root (and at once when the set of tasks or repos of the snapshot
    changed); the finished answer is kept for the same offset and redaction function."""
    root = str(root)
    points = (snap.get("punkte") or {}).values()
    key = (tuple(sorted(p["id"] for p in points if p.get("sorte") == "g")),
           tuple(sorted(p["id"] for p in points if p.get("sorte") == "a" and p.get("zustand") == RUNNING)))
    with _lock:
        entry = _cache.get(root)
        now = _clock()
        if entry is None or entry["key"] != key or not 0 <= now - entry["at"] < TTL:
            entry = _cache[root] = {"key": key, "at": now, "raw": _collect(root, snap), "built": None}
        built = entry["built"]
        if built is None or built[0] != minutes_offset or built[1] is not redact:
            built = entry["built"] = (minutes_offset, redact, _answer(entry["raw"], minutes_offset, redact))
        return built[2]

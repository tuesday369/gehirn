#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generate the corpus of the differential test of gehirn-core: random inputs with the answers of the REFERENCES.

WHAT: writes a JSONL file; each line is {"op": N, "name": str, "in": input, "expect": answer}. The answers come from the original code, never
      from the Rust port: Python for the layout (tools/brain_layout_ref.py), the event door (gehirn/events.py) and sha256 (hashlib); node for the
      firing logic (a vendored copy of static/firing.js, run by firing_ref.mjs). Op numbers are those of gehirn-core's api.rs.
WHY SO: one corpus, three consumers: the native Rust test (tests/diff_native.rs) and the wasm test (tools/wasm_diff.mjs) must give the same answer
        as the reference on every line, so "native = wasm = reference" is a statement about the same bytes. A fixed seed makes a failure repeatable.
USAGE:  python3 -I core/tools/gen_corpus.py --out FILE [--seed N] [--scale K]      (scale 1 = about 20 000 cases)
PITFALLS: the layout glue (`layout_all`) has no Python reference in the repository; `ref_layout_all` below is written from the contract page and
          from the glue in static/brain3d.js and is the only part of the corpus that is a port of mine (documented in core/README.md).
          Needs node 22 for the firing cases. The input of op 4 is the raw line (a string), of op 1 a hex string; everything else is JSON.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LAY = load("brain_layout_ref", "tools/brain_layout_ref.py")
EVT = load("gehirn_events_ref", "gehirn/events.py")

OPS = {1: "sha256", 2: "place", 3: "layout_all", 4: "validate_event", 6: "spikes_from", 7: "limit", 8: "present", 9: "decay", 10: "halo",
       11: "active_pulses", 12: "needs_frame"}


def case(op, inp, expect=None):
    return {"op": op, "name": OPS[op], "in": inp, "expect": expect}


# ---------------------------------------------------------------- sha256
def sha_cases(r, n):
    out = []
    sizes = [0, 1, 54, 55, 56, 57, 63, 64, 65, 119, 120, 121, 127, 128, 129, 1000]
    for i in range(n):
        size = sizes[i] if i < len(sizes) else r.randint(0, 300)
        data = bytes(r.getrandbits(8) for _ in range(size))
        out.append(case(1, data.hex(), hashlib.sha256(data).hexdigest()))
    return out


# ---------------------------------------------------------------- layout
SORTS = ["m", "r", "t", "g", "p", "a", "a", "a", "x"]


def place_cases(r, n):
    out = []
    for i in range(n):
        sort = r.choice(SORTS)
        count = r.choice([1, 2, 3, 5, 9, 17, 100, 500, 2000, r.randint(1, 5000)])
        index = r.choice([0, count - 1, r.randrange(count)])
        sector = r.randrange(8)
        x, y, z = LAY.place(sort if sort in "mrtgp" else "a", sector, index, count) if len(sort) == 1 else LAY.place(sort, sector, index, count)
        out.append(case(2, {"sort": sort, "sector": sector, "index": index, "count": count}, [x, y, z]))
    for name, sort, sector, index, count in LAY.TEST_POINTS:  # the ten test points of the contract are always inside
        out.append(case(2, {"sort": sort, "sector": sector, "index": index, "count": count}, list(LAY.place(sort, sector, index, count))))
    return out


def ref_layout_all(points, areas):
    """The glue of static/brain3d.js::layoutAll written with the Python reference primitives (see PITFALLS above)."""
    unknown_by_sort = {}
    for p in points:
        if p.get("s") != "m" and p.get("b") not in areas:
            unknown_by_sort.setdefault(p.get("s"), []).append(p["id"])
    unknown_rank = {}
    for ids in unknown_by_sort.values():
        for i, pid in enumerate(LAY.rank_in_group(ids)):
            unknown_rank[pid] = i
    groups, sector = {}, {}
    for p in points:
        s = p.get("s")  # None = missing (a group of its own, like `undefined` in the browser), "" = empty (another)
        sec = 0 if s == "m" else LAY.sector_of(p.get("b"), areas, unknown_rank.get(p["id"], 0))
        sector[p["id"]] = sec
        groups.setdefault((s, sec), []).append(p["id"])
    pos = {}
    for (s, sec), ids in groups.items():
        ordered = LAY.rank_in_group(ids)
        sort = s if s in ("m", "r", "t", "g", "p") else "a"
        for i, pid in enumerate(ordered):
            pos[pid] = LAY.place(sort, sec, i, len(ordered))
    return [{"sector": sector[p["id"]], "xyz": list(pos[p["id"]])} for p in points]


def layout_all_cases(r, n):
    out = []
    for _ in range(n):
        areas = ["area-%d" % i for i in range(r.choice([0, 1, 3, 8, 9, 12]))]
        total = r.choice([0, 1, 5, 20, 60, 150])
        ids = r.sample(range(10 ** 6), total)
        points = []
        for k in ids:
            s = r.choice(["m", "r", "t", "g", "p", "a", "a", "a", "a", "x", ""])
            p = {"id": "%s%012d" % (s[:1] or "q", k)}
            if s or r.random() < 0.5:
                p["s"] = s
            b = r.random()
            if b < 0.6 and areas:
                p["b"] = r.choice(areas)
            elif b < 0.85:
                p["b"] = "other-%d" % r.randint(0, 3)
            points.append(p)
        r.shuffle(points)
        out.append(case(3, {"areas": areas, "points": points}, ref_layout_all(points, areas)))
    dup = [{"id": "x1", "s": "a"}, {"id": "x1", "s": "a"}]
    out.append(case(3, {"areas": [], "points": dup}, None))  # expected: an error (checked specially by the consumers: expect null = error)
    return out


# ---------------------------------------------------------------- events
def good_event(r, kind):
    ev = {"v": 1, "at": "2026-10-25T%02d:%02d:%02d" % (r.randrange(24), r.randrange(60), r.randrange(60)), "kind": kind,
          "agent": r.choice(EVT.AGENTS), "src": r.choice(EVT.SRCS)}
    if kind == "end":
        ev["result"] = r.choice(EVT.RESULTS_END)
    elif kind in ("step", "error"):
        ev["text"] = r.choice(["reading the config", "x", "ünï©ode ✓ text", "a" * 300, "tab\there", "quote \" and \\ slash"])
    elif kind == "tool":
        ev["name"] = r.choice(["Edit", "Read", "a.b:c-d_e", "n" * 60])
        if r.random() < 0.6:
            ev["path"] = r.choice(["gehirn/cache.py", "a/b/c.txt", "x", "dir/..name/file", "p" * 300])
    elif kind == "commit":
        ev["repo"] = r.choice(["alder", "r.1", "x" * 60])
        ev["sha"] = r.choice(["abcdef1", "0123456789abcdef0123456789abcdef01234567", "deadbeef"])
        ev["subject"] = r.choice(["fix the thing", "é" * 300, "s"])
    elif kind == "test":
        total = r.choice([0, 1, 12, 999999999])
        ev["passed"] = r.randint(0, total) if total < 100 else r.choice([0, total])
        ev["total"] = total
        ev["red_probe"] = r.choice(EVT.RED_PROBE)
    elif kind == "gate":
        ev["gate"] = r.choice(EVT.GATES)
        ev["result"] = r.choice(EVT.RESULTS_GATE)
        if r.random() < 0.5:
            ev["count"] = r.choice(["12 of 12", "x", "c" * 40])
    elif kind == "error":
        pass
    return ev


BAD_VALUES = [None, True, False, 0, 1, -1, 1.0, 2.5, "", " ", "x", "1", [], [1], {}, {"a": 1}, "a" * 301, "\u0000", "a\u0000b", "../x", "/abs", "C:/x", "d:\\y",
              "dir/../x", "T7", "t1", "pass ", 10 ** 9, 10 ** 9 - 1, 2 ** 70, -(2 ** 70), "abcdef", "ABCDEF1", "g" * 7, "é", "n" * 61, "-bad", "ok-name"]


def mutate_event(r, ev):
    ev = copy.deepcopy(ev)
    for _ in range(r.choice([1, 1, 2, 3])):
        what = r.random()
        keys = list(ev)
        if what < 0.30 and keys:
            ev.pop(r.choice(keys))
        elif what < 0.75 and keys:
            ev[r.choice(keys)] = r.choice(BAD_VALUES)
        elif what < 0.85:
            ev["extra"] = r.choice(BAD_VALUES)
        elif what < 0.92:
            ev["v"] = r.choice([1, 1.0, 2, True, "1", None, 1.5, 10 ** 30])
        else:
            ev["at"] = r.choice(["2026-10-25T20:31:10", "2026-10-25 20:31:10", "2026-10-25T20:31", "2026-10-25T20:31:10Z", "٢٠٢٦-10-25T20:31:10", "2026-10-25T20:31:10\n", "", 5])
    return ev


def dump_line(r, obj):
    if r.random() < 0.15:
        return json.dumps(obj, ensure_ascii=False, separators=(", ", ": ") if r.random() < 0.5 else (",", ":"))
    return json.dumps(obj, separators=(",", ":"))


GARBAGE = ["", " ", "{", "}", "[]", "[1,2]", "null", "true", "12", "\"str\"", "{\"v\":1", "{'v':1}", "{\"v\":1,}", "NaN", "{\"v\":NaN}", "\ufeff{}",
           "{\"a\":1}{\"b\":2}", "{\"v\":1} x", "{\"v\":01}", "{\"v\":1.}", "[" * 1500 + "]" * 1500, "{\"x\":" + "[" * 1000 + "]" * 1000 + "}",
           "{\"v\":1,\"v\":2}", "\"\\ud800\"", "{\"k\":\"\\q\"}", "{\"k\":\"tab\there\"}"]


def event_ref(line):
    raw = line.encode("utf-8")
    if len(raw) > EVT.LINE_MAX:
        return {"ok": False, "reason": "too-long"}
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return {"ok": False, "reason": "not-json"}
    ok, val = EVT.validate_event(obj)
    return {"ok": True, "event": val} if ok else {"ok": False, "reason": val}


def event_cases(r, n):
    out = []
    for i in range(n):
        kind = r.choice(EVT.KINDS)
        ev = good_event(r, kind)
        roll = r.random()
        if roll < 0.25:
            line = dump_line(r, ev)
        elif roll < 0.75:
            line = dump_line(r, mutate_event(r, ev))
        elif roll < 0.85:
            line = r.choice(GARBAGE)
        elif roll < 0.93:  # a text-level damage of a valid line
            text = dump_line(r, ev)
            cut = r.randrange(len(text) + 1)
            line = r.choice([text[:cut], text[:cut] + "}" , text.replace(":", "=", 1), text.replace('"', "'", 1), text + ",", text.replace("{", "{\"v\":1,", 1)])
        else:  # near the 4096-byte limit
            ev = good_event(r, "step")
            base = len(json.dumps(ev, separators=(",", ":")).encode())
            ev["text"] = "x" * 300
            extra = r.choice([4096 - base - 330, 4097 - base - 330, 4095 - base - 330, 5000])
            ev["pad"] = "y" * max(0, extra)
            line = json.dumps(ev, separators=(",", ":"))
        out.append(case(4, line, event_ref(line)))
    return out


TEXT_EDGES = ["", "x", "x" * 299, "x" * 300, "x" * 301, "é" * 300, "é" * 301, "😀" * 300, "😀" * 301, "a\u0000", "\u0000", "tab\t", "line\nbreak", " ", "\\", "\"q\""]
NAME_EDGES = ["a", "a" * 59, "a" * 60, "a" * 61, "-a", "_a", "9", "a b", "a/b", "é", "a.b:c-d_e", "A", "", "a\n", "a" * 60 + "é"]
PATH_EDGES = ["..", "../x", "a/..", "a/../b", "a/..b", "..a/b", "a//b", "/", "/x", "C:", "c:x", "C:/x", "1:/x", "a:b", "a\\b", ".", "./x", "x/", "p" * 300, "p" * 301, ""]
SHA_EDGES = ["abcdef", "abcdef1", "a" * 40, "a" * 41, "ABCDEF1", "abcdefg", "0" * 7, "", "abc def", "٠" * 7]
COUNT_EDGES = [-1, 0, 1, 999999999, 1000000000, 2 ** 31, 2 ** 63, 2 ** 64, 1.0, 0.0, True, False, None, "1", [1]]
GATE_EDGES = ["T0", "T1", "T6", "T7", "t1", "T10", "", 1, None]
RESULT_EDGES = ["done", "stopped", "failed", "Done", "pass", "fail", "unknown", "pass ", "PASS", "ok", "", None]
RED_EDGES = ["seen", "not-shown", "Seen", "seen ", "", None]
PASS_TOTAL = [(3, 3), (4, 3), (9, 3), (0, 0), (1, 0), (999999999, 999999999), (999999999, 999999998), (2, 3), (3, 2 ** 40), (-1, 3)]
ID_EDGES = ["claude-code", "codex", "agy", "deepseek", "qwen", "other", "Codex", "claude_code", "", None, 1, "hook", "cli", "git", "wrapper", "demo", "Hook", "hook "]
AT_EDGES = ["2026-10-25T20:31:10", "2026-10-25T20:31:1", "2026-10-25T20:31:100", "2026-10-25t20:31:10", "2026-10-25T20-31-10", "2026-10-25T20:31:10.5", " 2026-10-25T20:31:10",
            "2026-10-25T20:31:10 ", "2026-13-45T25:61:61", "٢٠٢٦-١٠-٢٥T٢٠:٣١:١٠", ""]
FIELD_EDGES = {"text": TEXT_EDGES, "subject": TEXT_EDGES, "name": NAME_EDGES, "repo": NAME_EDGES, "path": PATH_EDGES, "sha": SHA_EDGES, "passed": COUNT_EDGES, "total": COUNT_EDGES,
               "gate": GATE_EDGES, "result": RESULT_EDGES, "red_probe": RED_EDGES, "count": TEXT_EDGES + ["x" * 40, "x" * 41, 5], "agent": ID_EDGES, "src": ID_EDGES,
               "at": AT_EDGES, "kind": ["start", "Start", "end ", "", None, "tool", "gate", "commit"], "v": [1, 1.0, 1e0, True, 2, 0, "1", None, 1.0000000000000002, 10 ** 30]}


def edge_event_cases(r, n):
    """One field of a valid event set to a boundary value: the places where a wrong comparison (< for <=, bytes for characters) hides."""
    out = []
    for _ in range(n):
        kind = r.choice(EVT.KINDS)
        ev = good_event(r, kind)
        if kind == "tool" and "path" not in ev:
            ev["path"] = "gehirn/cache.py"
        if kind == "gate" and "count" not in ev:
            ev["count"] = "12 of 12"
        specific = [f for f in ev if f in FIELD_EDGES and f not in ("v", "at", "kind", "agent", "src")]
        field = r.choice(specific) if specific and r.random() < 0.8 else r.choice([f for f in ev if f in FIELD_EDGES])
        if kind == "test" and r.random() < 0.5:
            ev["passed"], ev["total"] = r.choice(PASS_TOTAL)
        else:
            ev[field] = r.choice(FIELD_EDGES[field])
        line = dump_line(r, ev)
        out.append(case(4, line, event_ref(line)))
    return out


# ---------------------------------------------------------------- firing (inputs here, answers from node)
FIRE_KINDS = ["start", "end", "step", "tool", "test", "error", "commit", "gate", "alive", "state", "bogus", None, 3]
LIGHTS = ["fresh", "quiet", "old", "none", "weird", None, 5]
ATS = ["2026-10-25T10:00:00", "2026-10-25T10:00:05", "2026-10-25T10:01:00", None]
TEXTS = ["Read a.py", "Edit b.py", "Write c", "Bash ls", "MultiEdit x", " Edit", "", "WebFetch u", "12 of 12 tests", "Grep", None, 7]
GATE_NAMES = ["T1", "T2", "T3", "T4", "T5", "T6", "10", "2", "é"]
GATE_VALUES = ["pass", "fail", "unknown", None, 3]
TASK_IDS = ["t1", "t2", "t3", "t4", "t5", "é", "10", "2"]
REPO_IDS = ["g1", "g2", "g3"]


def num(r, hi):
    c = r.random()
    return r.randint(0, hi) if c < 0.7 else (round(r.uniform(0, hi), 2) if c < 0.85 else (None if c < 0.92 else "7"))


def rnd_task(r, tid):
    t = {"id": tid}
    if r.random() < 0.9:
        t["l"] = r.choice(LIGHTS)
    for key, hi in (("la", 400), ("alive_n", 20), ("steps_n", 30)):
        if r.random() < 0.9:
            t[key] = num(r, hi)
    if r.random() < 0.85:
        t["last_kind"] = r.choice(FIRE_KINDS)
    if r.random() < 0.85:
        t["last_at"] = r.choice(ATS)
    if r.random() < 0.8:
        t["last_text"] = r.choice(TEXTS)
    if r.random() < 0.4:
        t["gates"] = {g: r.choice(GATE_VALUES) for g in r.sample(GATE_NAMES, r.randint(0, 5))} if r.random() < 0.9 else r.choice([None, [], "x", 5])
    return t


def rnd_answer(r):
    ids = r.sample(TASK_IDS, r.randint(0, 6))
    return {"tasks": [rnd_task(r, i) for i in ids], "repos": [{"id": i, "commit": r.choice(["aaa1111", "bbb2222", None, 5])} for i in r.sample(REPO_IDS, r.randint(0, 3))]}


def evolve(r, ans):
    nxt = copy.deepcopy(ans)
    for t in nxt["tasks"]:
        if r.random() < 0.25:
            t["l"] = r.choice(LIGHTS)
        if r.random() < 0.35 and isinstance(t.get("alive_n"), (int, float)):
            t["alive_n"] = t["alive_n"] + r.choice([0, 1, 2, -1])
        if r.random() < 0.2 and isinstance(t.get("la"), (int, float)):
            t["la"] = t["la"] + r.choice([-5, -1, 0, 7])
        if r.random() < 0.4 and isinstance(t.get("steps_n"), (int, float)):
            t["steps_n"] = t["steps_n"] + r.choice([0, 1, 3, -1])
        if r.random() < 0.3:
            t["last_kind"] = r.choice(FIRE_KINDS)
        if r.random() < 0.3:
            t["last_at"] = r.choice(ATS)
        if r.random() < 0.2:
            t["last_text"] = r.choice(TEXTS)
        if r.random() < 0.3:
            t["gates"] = {g: r.choice(GATE_VALUES[:3]) for g in r.sample(GATE_NAMES, r.randint(0, 4))}
        if r.random() < 0.05:
            t.pop(r.choice(list(t)), None) if len(t) > 1 else None
    for rp in nxt["repos"]:
        if r.random() < 0.3:
            rp["commit"] = r.choice(["aaa1111", "bbb2222", "ccc3333"])
    if r.random() < 0.3:
        nxt["tasks"].append(rnd_task(r, "new" + str(r.randint(0, 9))))
    if r.random() < 0.1 and nxt["tasks"]:
        nxt["tasks"].append(copy.deepcopy(r.choice(nxt["tasks"])))  # duplicate id: the later entry wins in the map
    return nxt


def spikes_cases(r, n):
    out = []
    for _ in range(n):
        roll = r.random()
        prev = rnd_answer(r)
        if roll < 0.6:
            nxt = evolve(r, prev)
        elif roll < 0.8:
            nxt = rnd_answer(r)
        elif roll < 0.9:
            nxt = r.choice([{"tasks": 5, "repos": "x"}, {"tasks": [None, 3, "s", [], {"x": 1}, {"id": 5}], "repos": [None, {"id": "g1"}]}, [], None, {}, "str", 5])
        else:
            prev, nxt = r.choice([None, 5, [], "x"]), rnd_answer(r)
        out.append(case(6, {"prev": prev, "next": nxt}))
    return out


def rnd_spike(r):
    typ = r.choice(["alive", "state", "gate", "commit", "event", "event", "event", "bogus", None])
    sp = {"id": "t%d" % r.randint(0, 5)} if r.random() < 0.95 else {}
    if typ is not None:
        sp["type"] = typ
    if typ == "event" or r.random() < 0.2:
        sp["kind"] = r.choice([k for k in FIRE_KINDS if isinstance(k, str)] + [None])
    if r.random() < 0.9:
        sp["color"] = r.choice(["#fff", "#ff4d4d", "#7fd1ff"])
    if r.random() < 0.4:
        sp["mark"] = r.choice(["\u25b2", "\u25cf", "", "?", None])
    if r.random() < 0.3:
        sp["text"] = "some text"
    return sp


def time_list(r, now):
    out = []
    for _ in range(r.randint(0, 6)):
        c = r.random()
        if c < 0.12:
            out.append(r.choice(["x", None, True]))
        elif c < 0.3:
            out.append(now - r.choice([0, 1000, 1001, 999.5, 500, 2000, -1]))
        else:
            out.append(round(now - r.uniform(-300, 2000), 3))
    return out


def limit_cases(r, n):
    out = []
    for _ in range(n):
        now = r.choice([0, 5, 10000, 1.7e12, round(r.uniform(1, 2e12), 3)])
        spikes = [rnd_spike(r) for _ in range(r.choice([0, 1, 2, 3, 4, 7, 12, 50]))]
        x = {"spikes": spikes, "nowMs": now}
        if r.random() < 0.95:
            x["times"] = time_list(r, now) if r.random() < 0.9 else r.choice([None, "x", 5, {}])
        out.append(case(7, x))
    return out


def present_cases(r, n):
    out = []
    for _ in range(n):
        now = r.choice([0, 5, 10000, round(r.uniform(1, 2e12), 3)])
        opts = {}
        if r.random() < 0.9:
            opts["nowMs"] = now if r.random() < 0.9 else r.choice(["x", None])
        if r.random() < 0.5:
            opts["reduced"] = r.choice([True, False, "true", 1, None])
        if r.random() < 0.4:
            opts["firing"] = r.choice([True, False, "false", 0, None])
        if r.random() < 0.7:
            opts["times"] = time_list(r, now) if r.random() < 0.9 else r.choice([None, "x", 5])
        spikes = [rnd_spike(r) for _ in range(r.choice([0, 1, 3, 4, 10, 30]))] if r.random() < 0.95 else r.choice([None, "x", {}, 5])
        out.append(case(8, {"spikes": spikes, "opts": opts if r.random() < 0.95 else r.choice([None, [], 5])}))
    return out


def math_cases(r, n):
    out = []
    ages = [0, 1, 299.5, 300, 599.999, 600, 601, -1, -0.001, 1e308, 0.5, 100]
    for _ in range(n):
        age = r.choice(ages + [round(r.uniform(-50, 700), 3)])
        x = {"ageMs": age}
        if r.random() < 0.3:
            x["durMs"] = r.choice([100, 600, 1000, 0.5, 0, -5])
        out.append(case(9, x))
    mins = [0, 10, 9.999999, 10.0000001, -1, 5, 1e-9, 1e308, 0.5, 1, 2.5, 9]
    for _ in range(n):
        out.append(case(10, {"ageMin": r.choice(mins + [round(r.uniform(-1, 12), 4), r.uniform(0, 10)])}))
    return out


def flash_list(r, now):
    out = []
    for _ in range(r.choice([0, 1, 2, 5, 20, 80, 120])):
        f = {"id": "t%d" % r.randint(0, 9)} if r.random() < 0.9 else {}
        c = r.random()
        if c < 0.93:
            f["startMs"] = round(now - r.uniform(-100, 900), 3) if r.random() < 0.7 else now - r.choice([0, 100, 600, 599, 601, 300])
        if r.random() < 0.7:
            f["durMs"] = 600 if r.random() < 0.6 else r.choice([100, 1000, 0, 300.5])
        elif r.random() < 0.1:
            f["durMs"] = None
        out.append(f)
    if r.random() < 0.1:
        out.append(r.choice([5, "s", [], 0]))
    return out


def pulses_cases(r, n):
    out = []
    for _ in range(n):
        now = r.choice([0, 5000, 1.7e12, round(r.uniform(1000, 2e12), 3)])
        x = {"flashes": flash_list(r, now), "nowMs": now}
        if r.random() < 0.4:
            x["max"] = r.choice([0, 1, 3, 64, 200])
        out.append(case(11, x))
    for _ in range(n):
        now = r.choice([0, 5000, round(r.uniform(1000, 2e5), 3)])
        state = {}
        if r.random() < 0.5:
            state["reduced"] = r.choice([True, False, "true", 1, None])
        if r.random() < 0.5:
            state["cameraMoving"] = r.choice([True, False, "true", 1, None])
        out.append(case(12, {"flashes": flash_list(r, now), "nowMs": now, "state": state if r.random() < 0.95 else r.choice([None, 5, []])}))
    return out


def run_node(cases):
    """Fill `expect` of the firing cases with the answers of the JavaScript original."""
    with tempfile.TemporaryDirectory(prefix="gc-corpus-") as tmp:
        src, dst = Path(tmp) / "in.jsonl", Path(tmp) / "out.jsonl"
        src.write_text("".join(json.dumps({"op": c["op"], "in": c["in"]}) + "\n" for c in cases), encoding="utf-8")
        done = subprocess.run(["node", str(HERE / "firing_ref.mjs"), str(src), str(dst)], capture_output=True, text=True)
        if done.returncode != 0:
            sys.exit("node reference failed: " + done.stderr[-2000:])
        answers = [json.loads(line) for line in dst.read_text(encoding="utf-8").splitlines() if line]
    assert len(answers) == len(cases)
    for c, a in zip(cases, answers):
        c["expect"] = a["expect"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261025)
    ap.add_argument("--scale", type=float, default=1.0)
    a = ap.parse_args()
    r = random.Random(a.seed)
    k = lambda n: max(1, int(n * a.scale))
    plain = sha_cases(r, k(600)) + place_cases(r, k(8000)) + layout_all_cases(r, k(500)) + event_cases(r, k(4000)) + edge_event_cases(r, k(4000))
    fire = spikes_cases(r, k(3000)) + limit_cases(r, k(1000)) + present_cases(r, k(1000)) + math_cases(r, k(500)) + pulses_cases(r, k(600))
    run_node(fire)
    with open(a.out, "w", encoding="utf-8") as fh:
        for c in plain + fire:
            fh.write(json.dumps(c, ensure_ascii=False, allow_nan=False) + "\n")
    counts = {}
    for c in plain + fire:
        counts[c["name"]] = counts.get(c["name"], 0) + 1
    print(json.dumps({"seed": a.seed, "cases": len(plain) + len(fire), "per_op": counts}))


if __name__ == "__main__":
    main()

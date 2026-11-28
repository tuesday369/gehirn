# SPDX-License-Identifier: AGPL-3.0-or-later
"""The event stream of a task: schema `gehirn-event.v1`, limits, the one checking door and the READER. Writer: strand S-F (gehirn/event.py).

WHAT: constants of the contract (docs/EVENTS.md); `validate_event(obj)`: the ONE function that decides whether a decoded JSON line is an event
      we understand (the writer uses it before it writes, the reader for every line it reads); `read_events(path, root, redact, now)`: reads
      the tail of one `events.jsonl` and returns the steps for the coding window, ALREADY redacted and cut, plus honest counts.
WHY SO: one shared door keeps "what is written is what is read" true. The door returns a NORMALISED dict with the known keys only, so an unknown
        key in a line can never travel to a page. The reader hands out no raw text at all: `redact` is a required argument and every text goes
        through it BEFORE it is cut (the one door `graph.redact_then_truncate`).
        The reader only LOOKS: it opens the file below `root` with gehirn.fsafe (no link followed, no hang on a FIFO), reads at most TAIL_MAX
        bytes from the end, looks at most at WINDOW_LINES_MAX lines, and a line over LINE_MAX bytes is counted and never decoded or shown.
USAGE:  ok, value = validate_event(json.loads(line))     ok False: `value` is a short fixed reason, safe to count and to show
        result = read_events(path, root, redact, now)    None when the file is missing or refused; else the dict described at read_events
PITFALLS: the door does NOT redact (it checks shape and length only). A text with a lone surrogate or a NUL is refused (`bad-<field>`).
          A line longer than LINE_MAX bytes is refused before it is decoded.
          The reader is linear in the bytes it reads (tests measure it); "future" is judged against the COLLECTOR clock (`now`), never the
          clock of the process.
"""
import json
import os
import re
from datetime import datetime, timedelta

from . import fsafe

SCHEMA = "gehirn-event.v1"
LINE_MAX = 4096  # bytes of one line, including the newline
TEXT_MAX = 300  # characters of every text field
TAIL_MAX = 256 * 1024  # bytes the reader looks at, counted from the end of events.jsonl
ROTATE_AT = 1024 * 1024  # bytes: the writer renames events.jsonl to events.1.jsonl (one generation)
FUTURE_MIN = 5  # an `at` more than this many minutes ahead of the collector clock counts as "future" (the reader decides)
AGENTS = ("claude-code", "codex", "agy", "deepseek", "qwen", "other")
SRCS = ("hook", "cli", "git", "wrapper", "demo")
KINDS = ("start", "end", "step", "tool", "commit", "test", "gate", "error")
RESULTS_END = ("done", "stopped", "failed")
RESULTS_GATE = ("pass", "fail", "unknown")
RED_PROBE = ("seen", "not-shown")
GATES = ("T1", "T2", "T3", "T4", "T5", "T6")
AT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", re.ASCII)
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,59}", re.ASCII)  # a tool name or a repo name
SHA_RE = re.compile(r"[0-9a-f]{7,40}", re.ASCII)
SURROGATE_RE = re.compile("[\ud800-\udfff]")
COUNT_MAX = 40


def clock_time(text):
    """`YYYY-MM-DDTHH:MM:SS` -> naive datetime, or None when it is no real date (month 13, hour 25, ...)."""
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None


def _clean(value):
    """A text without NUL and without a lone surrogate (what a byte that is not UTF-8 becomes in a command line argument or a JSON escape): such a
    text cannot be encoded to UTF-8, so one line with it would break every reader that does."""
    return isinstance(value, str) and "\x00" not in value and SURROGATE_RE.search(value) is None


def _text(value):
    return _clean(value) and 0 < len(value) <= TEXT_MAX


def _path(value):
    """A path inside the repo: relative, no `..` segment, no NUL, no backslash."""
    return (_text(value) and not value.startswith("/") and "\\" not in value and ".." not in value.split("/") and not re.match(r"[A-Za-z]:", value))


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 10 ** 9


def validate_event(obj):
    """(True, normalised dict) or (False, reason). The reasons are fixed words: bad-shape, bad-version, bad-time, bad-agent, bad-src,
    unknown-kind, bad-<field>."""
    if not isinstance(obj, dict):
        return False, "bad-shape"
    if obj.get("v") != 1 or isinstance(obj.get("v"), bool):
        return False, "bad-version"
    at = obj.get("at")
    if not (isinstance(at, str) and AT_RE.fullmatch(at) and clock_time(at) is not None):
        return False, "bad-time"
    if obj.get("agent") not in AGENTS:
        return False, "bad-agent"
    if obj.get("src") not in SRCS:
        return False, "bad-src"
    kind = obj.get("kind")
    if kind not in KINDS:
        return False, "unknown-kind"
    out = {"v": 1, "at": at, "kind": kind, "agent": obj["agent"], "src": obj["src"]}
    checks = {  # kind -> ((required field, test), ...) and optional fields
        "start": ((), ()),
        "end": ((("result", lambda x: x in RESULTS_END),), ()),
        "step": ((("text", _text),), ()),
        "tool": ((("name", lambda x: isinstance(x, str) and bool(NAME_RE.fullmatch(x))),), (("path", _path),)),
        "commit": ((("repo", lambda x: isinstance(x, str) and bool(NAME_RE.fullmatch(x))),
                    ("sha", lambda x: isinstance(x, str) and bool(SHA_RE.fullmatch(x))), ("subject", _text)), ()),
        "test": ((("passed", _count), ("total", _count), ("red_probe", lambda x: x in RED_PROBE)), ()),
        "gate": ((("gate", lambda x: x in GATES), ("result", lambda x: x in RESULTS_GATE)),
                 (("count", lambda x: _clean(x) and 0 < len(x) <= COUNT_MAX),)),
        "error": ((("text", _text),), ()),
    }[kind]
    for field, test in checks[0]:
        if field not in obj or not test(obj[field]):
            return False, "bad-" + field.replace("_", "-")
        out[field] = obj[field]
    for field, test in checks[1]:
        if field in obj:
            if not test(obj[field]):
                return False, "bad-" + field
            out[field] = obj[field]
    if kind == "test" and out["passed"] > out["total"]:
        return False, "bad-passed"
    return True, out


# ---------------------------------------------------------------- the reader (strand S-C)
WINDOW_LINES_MAX = 4000  # lines looked at, counted from the end (a real stream holds about 90..400 bytes per line, so 256 KiB is far below)
STEPS_MAX = 200  # steps the coding window shows (the newest)
COVERAGE_KINDS = ("start", "end", "tool", "commit", "test")  # the kinds the panel reports as "observed" (docs/EVENTS.md, coverage of an agent type)
WATCHED_KINDS = ("tool", "commit", "test")  # "not observed" is said about these: a gap must never look like quiet
TOOL_READ = frozenset(("read", "grep", "glob", "ls", "view", "search", "webfetch", "websearch", "notebookread"))
TOOL_WRITE = frozenset(("edit", "write", "multiedit", "notebookedit", "patch", "applypatch", "apply_patch"))


def art_of(event):
    """The colour class of a step: start end read write test tool error step commit gate. A tool is `read` or `write` by its name (fixed lists), else `tool`."""
    kind = event["kind"]
    if kind != "tool":
        return kind
    name = event["name"].lower()
    return "read" if name in TOOL_READ else "write" if name in TOOL_WRITE else "tool"


def step_text(event):
    """The RAW text of a step (still to be redacted). Only fields the door let through; never an unknown key."""
    kind = event["kind"]
    if kind == "start":
        return ""
    if kind == "end":  # `end` means "the agent waits", not "finished for good": only a stop or a failure adds a word
        return "" if event["result"] == "done" else event["result"]
    if kind in ("step", "error"):
        return event["text"]
    if kind == "tool":
        return event["name"] + (" " + event["path"] if "path" in event else "")
    if kind == "commit":
        return "%s %s %s" % (event["repo"], event["sha"], event["subject"])
    if kind == "test":
        return "%d of %d" % (event["passed"], event["total"])
    return "%s %s%s" % (event["gate"], event["result"], " " + event["count"] if "count" in event else "")  # gate


def open_tail(path, root):
    """(bytes of the last TAIL_MAX bytes of a REGULAR file below `root`, cut). The first line of a cut window may be cut itself and is dropped.
    OSError (missing, a link anywhere in the path, not a regular file) goes to the caller."""
    fd, _st = fsafe.open_regular(path, root)
    with os.fdopen(fd, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - TAIL_MAX))
        raw = f.read(TAIL_MAX)
    cut = size > TAIL_MAX
    if cut:
        raw = raw.partition(b"\n")[2]
    return raw, cut


def parse_lines(raw, now=None):
    """Decode the lines of `raw` (bytes, already a window): -> dict of
    events (validated, normalised, in file order, future ones left out), lines, valid, future, rejected, reasons (fixed words -> count), window_cut.
    A line over LINE_MAX bytes is counted as `too-long` and neither decoded nor kept; a line that is not UTF-8 / JSON is `not-json`."""
    lines = raw.split(b"\n")
    window_cut = len(lines) > WINDOW_LINES_MAX
    if window_cut:
        lines = lines[-WINDOW_LINES_MAX:]
    limit = None if now is None else now + timedelta(minutes=FUTURE_MIN)
    events, reasons, count, future, valid = [], {}, 0, 0, 0
    for line in lines:
        if line.endswith(b"\r"):
            line = line[:-1]
        if not line.strip():
            continue
        count += 1
        if len(line) >= LINE_MAX:  # the limit counts the newline: a line of LINE_MAX - 1 bytes plus its newline is the longest one
            reasons["too-long"] = reasons.get("too-long", 0) + 1
            continue
        try:
            ok, value = validate_event(json.loads(line.decode("utf-8")))
        except (UnicodeDecodeError, ValueError, RecursionError):
            ok, value = False, "not-json"
        if not ok:
            reasons[value] = reasons.get(value, 0) + 1
            continue
        valid += 1
        if limit is not None and clock_time(value["at"]) > limit:
            future += 1
            continue
        events.append(value)
    return {"events": events, "lines": count, "valid": valid, "future": future, "rejected": count - valid, "reasons": reasons, "window_cut": window_cut}


def read_events(path, root, redact, now=None):
    """The stream of one task for the coding window, or None when there is no readable `events.jsonl` (missing, a link, not a regular file).

    -> {"steps": [{"at","kind","art","text"}, ...] (the newest STEPS_MAX, file order, text redacted then cut to TEXT_MAX; an end step also has "result", a
        test step "passed", "total", "red_probe", a gate step "gate", "result", "count": the codes a page composes its own sentence from), "steps_cut": bool (older
        steps exist: the file window was cut or more than STEPS_MAX steps), "unrecognised": int (lines that are no event of this schema: not JSON,
        too long, unknown kind, wrong field), "too_long": int, "future": int, "agent": agent of the newest step or None,
        "observed": kinds of COVERAGE_KINDS that occur, "not_observed": kinds of WATCHED_KINDS that never occur,
        "gates": {"T1": {"result", "count" (redacted text or None)}, ...} the newest `gate` line per gate, whatever its place in the window}
    `now` = naive datetime of the COLLECTOR; None = no future check."""
    from .graph import redact_then_truncate  # late: graph is heavy, the writer imports this module for the door only
    try:
        raw, tail_cut = open_tail(path, root)
    except (OSError, ValueError):
        return None
    parsed = parse_lines(raw, now)
    events = parsed["events"]
    shown = events[-STEPS_MAX:]
    def one_line(text, n):
        return " ".join(redact_then_truncate(text, n, redact, "…").split())

    def step_of(e):
        """A step: `text` is the redacted English fallback; for end, test and gate the CODES travel as well, so a page in any language can compose its own sentence."""
        step = {"at": e["at"], "kind": e["kind"], "art": art_of(e), "text": one_line(step_text(e), TEXT_MAX)}
        if e["kind"] == "end":
            step["result"] = e["result"]
        elif e["kind"] == "test":
            step.update(passed=e["passed"], total=e["total"], red_probe=e["red_probe"])
        elif e["kind"] == "gate":
            step.update(gate=e["gate"], result=e["result"], count=one_line(e["count"], COUNT_MAX) if "count" in e else None)
        return step
    steps = [step_of(e) for e in shown]
    seen = {e["kind"] for e in events}
    gates = {}
    for e in events:  # file order: the newest line of a gate wins
        if e["kind"] == "gate":
            gates[e["gate"]] = {"result": e["result"], "count": one_line(e["count"], COUNT_MAX) if "count" in e else None}
    return {"steps": steps, "steps_cut": tail_cut or parsed["window_cut"] or len(events) > STEPS_MAX,
            "unrecognised": parsed["rejected"], "too_long": parsed["reasons"].get("too-long", 0), "future": parsed["future"],
            "agent": shown[-1]["agent"] if shown else None,
            "observed": [k for k in KINDS if k in COVERAGE_KINDS and k in seen],
            "not_observed": [k for k in KINDS if k in WATCHED_KINDS and k not in seen],
            "gates": gates, "reasons": parsed["reasons"], "lines": parsed["lines"], "valid": parsed["valid"]}

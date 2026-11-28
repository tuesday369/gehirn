# SPDX-License-Identifier: AGPL-3.0-or-later
"""Points and lines of the graph: reads the collected data, finds mentions between files, redacts, then truncates.

WHAT: turns what `collect` read from the root folder into a snapshot (points, lines with a finding place and a type, texts, boards) and into
  the JSON the browser script draws. Points: the centre file, rules, topics, repos, plans and tasks. A line exists only where a file mentions
  another one; every line carries `file:line` and the reason why it exists.
WHY SO:
  * The module is pure: no clock, no network, no files. The server hands in the redaction (`redact`) and the escaping (`display_text`), so
    there is exactly one way foreign text reaches a page and this module owns no second word list.
  * Redact first, then truncate. A cut before the redaction leaves the stump of a secret that is shorter than any rule needs. Every cut in this
    module works on text that already went through `redact` (see `redact_then_truncate`, `excerpt`).
  * A file is read by point id only, from the text the snapshot already holds. No path from a visitor is ever used.
  * The age of a task comes from its newest `ALIVE <date> <time>` heartbeat line, never from the folder name.
USAGE: not a command. The server calls `build`, `data_json`, and the board functions of `boards`.
PITFALLS:
  * A source longer than FILE_MAX is cut; mentions past the cut give no line, and its excerpts show an explicit safety hint (an incomplete text
    can hide the start of a secret or the second half of a pattern that spans lines).
  * A cleaned line longer than LINE_MAX is too long to redact as a whole; it gives no excerpt at all, never a piece of raw text.
  * A repo is matched by its exact name: `alder` does not mean `alder-main`.
"""
import collections
import hashlib
import json
import math
import re
import threading
from datetime import datetime

from .collect_wall import ALIVE_RE

TTL = 600  # seconds: the graph is collected at most this often
FILE_MAX = 64 * 1024  # bytes of one file text kept and shown
JSON_MAX = 1024 * 1024  # the data sent to the browser must stay below this
FRESH_MIN, QUIET_MIN = 30, 120  # heartbeat age in minutes: fresh / quiet / old
RING_RADII = {0: 0, 1: 110, 2: 250, 3: 400, 4: 600, 5: 740}  # ring radii of the "rings" view (the script draws the same guide circles)
INFO_MAX = 200  # characters of the info text of a point that leave the module, cut AFTER the redaction
COMMIT_MAX = 40  # characters of a commit id that leave the module
SORTS = {"m": "Centre", "r": "Rule", "t": "Topic", "g": "Repo", "p": "Plan", "a": "Task"}
READABLE = {"m", "r", "p", "a"}  # sorts whose text can be read (a repo or a topic has no file)
FINISHED_STATES = ("done",)  # outer ring
SAMMEL_MIN = 12  # a topic with MORE tasks than this is condensed to one collective node (A63); at most this many stay single
BLOCKED_RE = re.compile(r"\bblocked\b|\bblockiert\b", re.IGNORECASE)  # the last real STATUS line says the task is stuck
PLAN_MENTION_RE = re.compile(r"PLAN-[A-Za-z0-9][A-Za-z0-9._-]{0,100}?\.md(?![A-Za-z0-9_-])", re.ASCII)
SHORTLINK_MENTION_RE = re.compile(r"plans/([a-z0-9][a-z0-9._-]{0,30}?\.md)(?![A-Za-z0-9_-])", re.ASCII)
CLOCK_FORMAT = "%Y-%m-%d %H:%M:%S"  # the collector clock, naive local time of the machine that collected

# Line types: WHY do two points hang together? ONE fixed table decides, by (source sort, target sort, kind); "*" = any sort. Look-up order:
# exact pair, then (source, "*"), then ("*", target), else UNKNOWN_TYPE. The centre wins as a source, and a pair nobody planned (a rule that
# names a plan) is shown as "names" and counted in zahlen["unbekannt"] instead of being guessed at.
LINE_TYPE_RULES = {("m", "*", "file"): "centre",
                   ("a", "p", "file"): "builds-on",
                   ("p", "p", "file"): "refers-to",
                   ("*", "r", "file"): "rule",
                   ("*", "g", "file"): "repo",
                   ("a", "t", "topic"): "topic"}
UNKNOWN_TYPE = "names"
# type key -> (word shown on the page, dash pattern of the canvas line in graph units; () = solid). The ORDER is the order of the legend.
# Colour alone does not carry the type (black-and-white mode, colour blindness): every type has its own dash pattern too.
LINE_TYPES = {"builds-on": ("builds on plan", ()),
              "refers-to": ("refers to plan", (8, 3)),
              "rule": ("relies on rule", (2, 3)),
              "repo": ("works in repo", (9, 3, 2, 3)),
              "centre": ("centre file names", (14, 4)),
              "topic": ("belongs to topic (name rule)", (3, 3, 1, 3)),
              UNKNOWN_TYPE: ("names", (1, 5))}
WHY_MAX = 160  # characters of the "why" excerpt that reach the browser, cut AFTER the redaction of the whole line
LINE_MAX = 4000  # longest cleaned line the snapshot keeps WHOLE, so that all of it can be redacted before any cut
TOO_LONG = "… (line too long, excerpt not safe) …"  # shown instead of an excerpt that cannot be redacted whole; never a piece of raw text
CUT_MARGIN = 300  # belt: of a text that arrives with a cut end (wv/wh set), this many characters at that end never reach the browser
LEAD_IN = 60  # the excerpt starts this many characters before the mention (in the REDACTED text), so the mention is inside the shown part
CONTEXT_MEMORY_MAX_ENTRIES = 2000  # sources whose redacted lines are remembered ACROSS snapshots: files hardly change between two snapshots
CONTEXT_MEMORY_MAX_CHARS = 48_000_000  # ... and at most this many characters of source text in that memory, oldest out first
CONTEXT_HIDDEN = "… (source context not safe to check, excerpt hidden) …"
SOURCE_CUT = "… (source cut, content not safe to check) …"
# Control (except line break, carriage return, tab), zero-width, format, tag, variation-selector and filler characters are REMOVED (not turned into a
# blank), so "Pass<ZWSP>word:" is still the word "Password:" for the redaction. COPY of _ZERO_WIDTH in redact.py (a test pins that they agree).
_ZERO_WIDTH = re.compile(
    "[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u00ad\u034f\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891\u08e2\u115f\u1160"
    "\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    "\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb\U000110bd\U000110cd\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0001\U000e0020-\U000e007f\U000e0100-\U000e01ef]")
# Controls, zero-width, line/paragraph separators, bidi marks and overrides.
_INVISIBLE = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u061c\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff]")


def line_type(source_sort, target_sort, kind):
    """The type key of a line: exact pair, then (source, *), then (*, target), else UNKNOWN_TYPE. Always a key of LINE_TYPES."""
    for key in ((source_sort, target_sort, kind), (source_sort, "*", kind), ("*", target_sort, kind)):
        if key in LINE_TYPE_RULES:
            return LINE_TYPE_RULES[key]
    return UNKNOWN_TYPE


def _visible(line):
    """True if the line has a character the reader sees, as the redaction sees it (zero-width / bidi removed, then blank).
    Twin of `visible` in collect_wall and of the check in redact."""
    return bool(_ZERO_WIDTH.sub("", line).strip())


def clean_line(text):
    """One line of foreign text -> one line without controls, zero-width and bidi characters (they would reorder or hide what a tooltip shows)."""
    return " ".join(_INVISIBLE.sub(" ", _ZERO_WIDTH.sub("", text)).split())


def shorten(text, n):
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def finding_line(line, column):
    """The reason of a line, as the snapshot keeps it: (cleaned line, column of the mention in it, cut at the front, cut at the back).

    The line is cleaned but neither cut to the excerpt nor redacted here: `data_json` redacts the whole kept line first and cuts afterwards
    (`excerpt`), so no cut separates a secret from the word that marks it. A line over LINE_MAX characters is NOT windowed on raw text: a window
    can start inside a long secret whose marker word lies outside it, and the redaction cannot know. It is kept as "" and `excerpt` shows
    TOO_LONG. The cut flags stay False (they belong to the belt in `excerpt`). `column` = where the mention starts in the raw line."""
    if len(line) > LINE_MAX:
        return "", 0, False, False
    return clean_line(line), len(clean_line(line[:column])), False, False


def context_lines(text, redact):
    """Redact complete cleaned lines in context, or fail closed for this source.

    Clean BEFORE checking length: a long blank line must remain blank so marker words and coordinate patterns can still reach across it. Never
    use a raw suffix as a stand-in: any finite suffix can split a pattern. If a cleaned line exceeds the regex budget, omit all excerpts of this
    source with an explicit hint. None also covers a redaction that consumes line breaks.
    """
    lines = [clean_line(z) for z in text.split("\n")]
    if any(len(z) > LINE_MAX for z in lines):
        return None
    red = redact("\n".join(lines)).split("\n")
    return red if len(red) == len(lines) else None


_context_memory = collections.OrderedDict()  # (id of the redaction function, digest of the source text) -> (function, characters, redacted lines or None)
_context_memory_chars = [0]
_context_lock = threading.Lock()


def context_remembered(text, redact):
    """`context_lines`, remembered ACROSS snapshots. The key is the CONTENT of the source text (a digest of all of it) and the identity of the
    redaction function, so a changed source or another function is always redacted anew, never a stale result. The memory is bounded."""
    key = (id(redact), hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest())
    with _context_lock:
        hit = _context_memory.get(key)
        if hit is not None and hit[0] is redact:
            _context_memory.move_to_end(key)
            return hit[2]
    lines = context_lines(text, redact)  # outside the lock: two requests may both compute it once, which is harmless
    with _context_lock:
        old = _context_memory.pop(key, None)
        if old is not None:
            _context_memory_chars[0] -= old[1]
        _context_memory[key] = (redact, len(text), lines)
        _context_memory_chars[0] += len(text)
        while len(_context_memory) > CONTEXT_MEMORY_MAX_ENTRIES or _context_memory_chars[0] > CONTEXT_MEMORY_MAX_CHARS:
            _, oldest = _context_memory.popitem(last=False)
            _context_memory_chars[0] -= oldest[1]
    return lines


def excerpt(l, redact, context_line=None):
    """The text that reaches the browser for one line (the `w` of data_json): redact the WHOLE kept line first, locate the mention in the
    redacted text (the redacted length of everything before it), start LEAD_IN characters before it at a word boundary, then cut to WHY_MAX.
    Every cut works on redacted text only. '…' marks a cut."""
    line, column = l["w"], l.get("wp", 0)
    if not line or len(line) > LINE_MAX:  # too long to redact whole (finding_line kept ""): never show a piece of raw text
        return TOO_LONG
    # context_line = the same line redacted within its whole source (context_lines); redacted once more on its own (belt: a second pass never
    # undoes the first; the first pass is complete since the specific patterns run before the marker pattern)
    red = redact(line if context_line is None else context_line)
    start = max(0, len(redact(line[:column])) - LEAD_IN)
    if start >= len(red):
        start = 0
    if start > 0:
        word = red.rfind(" ", max(0, start - 20), start)
        start = word + 1 if word >= 0 else start
    # Belt (a text that arrives with wv/wh set; finding_line no longer windows): a window cut on RAW text has a cut end where a secret may be there
    # only in part ("Password: value" cut after the colon, a key cut to 18 characters) and the redaction cannot know it. So the outer CUT_MARGIN
    # characters of a cut end are never shown, however close the mention is.
    front, back = bool(l.get("wv")), bool(l.get("wh"))
    lo = CUT_MARGIN if front else 0
    hi = len(red) - CUT_MARGIN if back else len(red)
    start = max(start, lo)
    if start >= hi:
        return TOO_LONG
    text = ("…" if start > 0 or front else "") + red[start:hi] + ("…" if back else "")
    return shorten(text, WHY_MAX)


class GraphError(Exception):
    pass


def collector_time(text):
    """A collector stamp "YYYY-MM-DD HH:MM[:SS]" -> naive datetime, else None."""
    for fmt in (CLOCK_FORMAT, "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(str(text), fmt)
        except (TypeError, ValueError):
            continue
    return None


def alive_age(text, now):
    """Minutes since the newest sane `ALIVE <date> <time>` line of `text`, measured against `now` (naive collector time). Same rule as
    `alive_age` in collect_wall: the youngest age >= 0 wins; a stamp up to 5 min ahead counts only when there is no real one (negative age);
    further ahead is skipped. None when there is nothing."""
    if not text or now is None:
        return None
    best, future = None, None
    for z in text.splitlines():
        m = ALIVE_RE.search(z)
        if not m:
            continue
        try:
            ts = datetime.strptime("%s %s:%s:%s" % (m.group(1), m.group(2), m.group(3), m.group(4) or "00"), CLOCK_FORMAT)
        except ValueError:
            continue
        m_age = (now - ts).total_seconds() / 60
        if m_age < -5:
            continue
        age = int(m_age)
        if age < 0:
            future = age if future is None else min(future, age)
        elif best is None or age < best:
            best = age
    return future if best is None else best


def alive_state(age_min, minutes_offset=0):
    """'fresh' | 'quiet' | 'old' | 'none' -- the colour of a task point comes from this alone, never from the folder name."""
    if age_min is None or age_min < 0:
        return "none"
    age = age_min + minutes_offset
    if age <= FRESH_MIN:
        return "fresh"
    if age <= QUIET_MIN:
        return "quiet"
    return "old"


def minutes_between(earlier, later):
    if earlier is None or later is None:
        return None
    return int((later - earlier).total_seconds() // 60)


# ---------------------------------------------------------------- points and lines
def point_id(sort, key):
    """Opaque id: sort letter + 12 hex of sha256 of the key. No name and no path is in it; stable from one snapshot to the next."""
    return sort + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def last_line(text):
    """The last non-heartbeat, non-heading line of a STATUS end (what the wall shows). Kept WHOLE: the wall redacts and then cuts."""
    if not text:
        return ""
    lines = [z.strip() for z in text.splitlines() if _visible(z) and not z.startswith("#") and not ALIVE_RE.search(z)]
    return lines[-1] if lines else ""


CONTEXT = 2  # non-blank lines of context on each side of a shown line; keep in sync with CONTEXT in collect_wall


def context_piece(lines, needed, start_missing, end_missing):
    """Twin of `context_piece` in collect_wall (tests pin that both answer alike): (piece, start) -- the piece the page redacts WHOLE before it
    takes the lines `needed` out: all of `lines` (the whole capped STATUS end), start 0. A window of CONTEXT lines redacted differently from the
    whole text would let a marker line far above change the meaning of a value below."""
    piece = {"zeilen": [z if len(z) <= LINE_MAX else None for z in lines],
             "anfang_fehlt": bool(start_missing), "ende_fehlt": bool(end_missing)}
    return piece, 0


def last_context(text, cut):
    """{"status_kontext", "letzte_i"} for the countdown entry of a task: the line `last_line` picks, but as a piece WITH its context, so the page
    redacts it together with the lines around it. `cut`: the STATUS end was cut."""
    lines = (text or "").split("\n")
    real = [i for i, z in enumerate(lines) if _visible(z) and not z.startswith("#") and not ALIVE_RE.search(z)]
    if not real:
        return {"status_kontext": None, "status_i": [], "letzte_i": None}
    piece, start = context_piece(lines, real[-1:], cut, False)
    return {"status_kontext": piece, "status_i": [], "letzte_i": real[-1] - start}


def rule_pattern(stems):
    """A rule is mentioned as `stem`, `stem.md`, rules/stem(.md) or a bare stem.md -- not as a plain word ("review" is not rule `review`)."""
    if not stems:
        return None
    alt = "|".join(re.escape(s) for s in sorted(stems, key=len, reverse=True))
    return re.compile(r"`(%s)(?:\.md)?`|rules/(%s)(?:\.md)?(?![\w-])|(?<![\w./~-])(%s)\.md(?![\w-])" % (alt, alt, alt))


def repo_pattern(names):
    if not names:
        return None
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(r"(?<![\w.-])(%s)(?![\w-])" % alt)


def mentions(text, plans, shortlinks, rule_rx, repo_rx, columns=False):
    """[(kind, key, line)] of every mention in `text`: ('p', plan name) for PLAN-x.md and for a short link plans/x.md that points at a plan
    (resolved through `shortlinks`), ('r', rule stem), ('g', repo name). Line numbers start at 1. Only names that EXIST count: a mention of
    something that is not there gives no line. With `columns` each tuple has a 4th item: the column (0-based) where the mention starts in its
    line -- the excerpt of a line is cut around it (`finding_line`)."""
    out = []
    for nr, line in enumerate(text.split("\n"), 1):
        for m in PLAN_MENTION_RE.finditer(line):
            if m.group(0) in plans:
                out.append(("p", m.group(0), nr, m.start()))
        for m in SHORTLINK_MENTION_RE.finditer(line):
            target = shortlinks.get(m.group(1))
            if target in plans:
                out.append(("p", target, nr, m.start()))
        if rule_rx is not None:
            for m in rule_rx.finditer(line):
                out.append(("r", next(g for g in m.groups() if g), nr, m.start()))
        if repo_rx is not None:
            for m in repo_rx.finditer(line):
                out.append(("g", m.group(1), nr, m.start(1)))
    return out if columns else [x[:3] for x in out]


def ring_layout(points, topic_rank):
    """Fixed coordinates for the "rings" view (fx/fy in the browser), computed here so the picture is the same on every device."""
    rings = {}
    for p in points.values():
        rings.setdefault(p["ring"], []).append(p)
    for ring, members in rings.items():
        members.sort(key=lambda p: (topic_rank.get(p["bereich"], 99), p["sorte"], p["name"].lower()))
        n = len(members)
        for i, p in enumerate(members):
            w = -math.pi / 2 + 2 * math.pi * i / max(n, 1)
            p["x"], p["y"] = round(RING_RADII.get(ring, 700) * math.cos(w), 1), round(RING_RADII.get(ring, 700) * math.sin(w), 1)


def build(raw, topics, topic_of):
    """THE core: the collected data -> the snapshot of the view (points, lines, texts, boards). Pure: no clock, no I/O.
    `raw` = the dict of `collect.collect`; `topics` = [(slug, label, rx)], `topic_of(name, topics)` = the name rule that assigns a topic."""
    now = collector_time(raw.get("stand"))
    points, texts = {}, {}
    topic_rank = {sl: i for i, (sl, _lb, _rx) in enumerate(topics)}
    topic_rank["other"] = len(topics)
    topic_label = {sl: lb for sl, lb, _rx in topics}
    topic_label["other"] = "Other"

    def add(sort, key, name, topic, ring, info, **more):
        pid = point_id(sort, key)
        if pid in points:
            raise GraphError("duplicate point id: %s" % pid)  # 48 bits: never seen, but a collision must not show the wrong file
        points[pid] = dict({"id": pid, "sorte": sort, "name": name, "bereich": topic, "ring": ring, "info": info, "kurz": []}, **more)
        return pid

    centre = None
    centre_file = raw.get("mitte")
    if centre_file is not None:
        centre = add("m", "RULES.md", "RULES.md", "", 0, "")
        texts[centre] = [("RULES.md", centre_file["text"], centre_file["gekuerzt"])]
    rule_ids = {}
    for r in raw.get("regeln") or []:
        stem = r["name"][:-3]
        rule_ids[stem] = add("r", "rules/" + r["name"], stem, "", 1, "")
        texts[rule_ids[stem]] = [("rules/" + r["name"], r["text"], r["gekuerzt"])]
    topic_ids = {}
    for sl, lb in list((sl, lb) for sl, lb, _rx in topics) + [("other", "Other")]:
        topic_ids[sl] = add("t", "topic:" + sl, lb, sl, 2, "")
    repo_ids = {}
    for r in raw.get("repos") or []:
        if r["name"] in repo_ids:
            continue
        info = " · ".join(x for x in ("%s worktrees" % r["worktrees"] if r["worktrees"] is not None else "",
                                      "%s branches" % r["zweige"] if r["zweige"] is not None else "") if x)
        repo_ids[r["name"]] = add("g", "repo:" + r["name"], r["name"], "", 2, info,
                                  commit=r.get("commit"), worktrees=r.get("worktrees"))
    plan_ids = {}
    for p in raw.get("plaene") or []:
        stem = p["name"][:-3]
        plan_ids[p["name"]] = add("p", p["name"], stem, topic_of(stem[5:], topics), 3, "updated %s" % p.get("mtime", "?"),
                                  mtime=p.get("mtime"))
        texts[plan_ids[p["name"]]] = [("plans/" + p["name"], p["text"], p.get("gekuerzt", False))]
    # input counts of the plans that EXIST (a withheld plan is not in plan_ids, so its folder is counted nowhere): point id -> two numbers
    input_counts = {}
    for stem, counts in (raw.get("eingaenge") or {}).items():
        plan_id = plan_ids.get("PLAN-%s.md" % stem)
        if plan_id is not None:
            input_counts[plan_id] = dict(counts)
    shortlinks = {k: v for k, v in (raw.get("kurzlinks") or {}).items() if v in plan_ids}
    for k, v in sorted(shortlinks.items()):
        points[plan_ids[v]]["kurz"].append(k)
    task_list = (raw.get("auftraege") or {}).get("liste") or []
    task_ids, countdown_tasks = {}, []
    for a in task_list:
        key = "%s/%s" % (a["zustand"], a["name"])
        age = alive_age(a.get("status"), now)
        pid = add("a", "task:" + key, a["name"], topic_of(a["name"], topics), 5 if a["zustand"] in FINISHED_STATES else 4,
                  a["zustand"], lebt_alter_min=age, zustand=a["zustand"], commit=a.get("commit"),
                  blockiert=bool(BLOCKED_RE.search(last_line(a.get("status")))))
        task_ids[key] = pid
        parts = []
        if a.get("auftrag") is not None:
            parts.append((key + "/TASK.md", a["auftrag"], a.get("auftrag_gekuerzt", False)))
        if a.get("status") is not None:
            parts.append((key + "/STATUS.md (end)", a["status"], a.get("status_gekuerzt", False)))
        texts[pid] = parts
        countdown_tasks.append({"zustand": a["zustand"], "name": a["name"], "lebt_alter_min": age,
                                "status_alter_min": minutes_between(collector_time(a.get("status_mtime")), now),
                                "pause": bool(a.get("pause")), "unlesbar": bool(a.get("unlesbar")),
                                **last_context(a.get("status"), a.get("status_gekuerzt", False))})  # never the bare line

    # lines: every source text, every mention that exists; one line per pair (the first finding place, plus how often)
    rule_rx, repo_rx = rule_pattern(rule_ids), repo_pattern(repo_ids)
    sources = []
    if centre:
        sources.append((centre, "RULES.md", centre_file["text"], centre_file["gekuerzt"]))
    for r in raw.get("regeln") or []:
        sources.append((rule_ids[r["name"][:-3]], "rules/" + r["name"], r["text"], r["gekuerzt"]))
    for p in raw.get("plaene") or []:
        sources.append((plan_ids[p["name"]], p["name"], p["text"], p.get("gekuerzt", False)))
    for a in task_list:
        if a.get("auftrag"):
            key = "%s/%s" % (a["zustand"], a["name"])
            sources.append((task_ids[key], key + "/TASK.md", a["auftrag"], a.get("auftrag_gekuerzt", False)))
    target_ids = {"p": plan_ids, "r": rule_ids, "g": repo_ids}
    lines = {}
    for source, file, text, cut in sources:
        text_lines = text.split("\n")
        for kind, key, line_no, column in mentions(text, plan_ids, shortlinks, rule_rx, repo_rx, columns=True):
            target = target_ids[kind].get(key)
            if target is None or target == source:
                continue
            pair = (source, target)
            if pair in lines:
                lines[pair]["n"] += 1
            else:
                # k = why (type key of LINE_TYPE_RULES), w = the cleaned line of the FIRST mention out of this very snapshot text (no second read),
                # wp = the column of the mention in it, wv/wh = cut flags (always False: a line over LINE_MAX is kept as "" and shows TOO_LONG);
                # raw here, data_json redacts the whole line and then cuts it
                w, wp, wv, wh = finding_line(text_lines[line_no - 1], column)
                lines[pair] = {"q": source, "z": target, "f": "%s:%d" % (file, line_no), "n": 1, "art": "file", "datei": file, "zeile": line_no,
                               "wort": key if kind != "p" else None,
                               "k": line_type(points[source]["sorte"], points[target]["sorte"], "file"),
                               "w": w, "wp": wp, "wv": wv, "wh": wh,
                               "qg": bool(cut) or len(text) > FILE_MAX,
                               "qt": text}  # source text AND completeness must reach the display
    for a in task_list:
        sl = topic_of(a["name"], topics)
        if sl in topic_ids and sl != "other":
            q = task_ids["%s/%s" % (a["zustand"], a["name"])]
            lines[(q, topic_ids[sl])] = {"q": q, "z": topic_ids[sl], "f": "Name matches topic rule „%s“" % sl, "n": 1,
                                         "art": "topic", "datei": None, "zeile": None, "wort": sl,
                                         "k": line_type("a", "t", "topic"),
                                         "w": "The name of the task matches the name rule of the topic „%s“." % topic_label[sl]}
    degree = {}
    for q, z in lines:
        degree[q] = degree.get(q, 0) + 1
        degree[z] = degree.get(z, 0) + 1
    for pid, p in points.items():
        p["grad"] = degree.get(pid, 0)
    for sl, pid in topic_ids.items():
        points[pid]["info"] = "%d tasks" % sum(1 for p in points.values() if p["sorte"] == "a" and p["bereich"] == sl)
    ring_layout(points, topic_rank)
    boards = raw.get("tafeln") or {}
    return {"stand": raw.get("stand"), "punkte": points, "linien": list(lines.values()), "texte": texts, "eingaenge": input_counts,
            "bereiche": [(sl, topic_label[sl]) for sl in topic_ids],
            "zahlen": dict({s: sum(1 for p in points.values() if p["sorte"] == s) for s in SORTS},
                           unbekannt=sum(1 for l in lines.values() if l["k"] == UNKNOWN_TYPE)),  # lines whose pair LINE_TYPE_RULES does not know
            "ausgelassen": (raw.get("auftraege") or {}).get("ausgelassen", 0),
            "teilfehler": list(raw.get("teilfehler") or []),
            "tafeln": {"karte": boards.get("karte"), "countdown": boards.get("countdown"), "braucht": boards.get("braucht"),
                       "log": boards.get("log")},
            "countdown_auftraege": countdown_tasks}


# ---------------------------------------------------------------- collective nodes (A63)
def sammelknoten(points, minutes_offset=0, minimum=SAMMEL_MIN):
    """Collective nodes: every topic with MORE than `minimum` tasks becomes ONE node that carries the working numbers.

    Pure. `points` = the dict of the snapshot. Returns [{"id", "b" (topic), "n" (all tasks), "a" (active), "x" (blocked), "m" (member ids)}] in
    topic order. The numbers are decided here and nowhere else: x = a RUNNING task whose last real STATUS line says blocked (this wins), a = running with a
    heartbeat that is fresh or quiet at the page's clock (`minutes_offset`) and not blocked. Done, ready and silent tasks count in n only.
    The id is opaque (k + 12 hex of sha256 of the topic), no task name is in it."""
    by_topic = {}
    for p in points.values():
        if p["sorte"] == "a":
            by_topic.setdefault(p["bereich"], []).append(p)
    out = []
    for topic in sorted(by_topic):
        members = by_topic[topic]
        if len(members) <= minimum:
            continue
        blocked = sum(1 for p in members if p.get("blockiert") and p.get("zustand") == "running")  # a finished task keeps its old line forever
        active = sum(1 for p in members if not p.get("blockiert") and p.get("zustand") == "running"
                     and alive_state(p.get("lebt_alter_min"), minutes_offset) in ("fresh", "quiet"))
        out.append({"id": point_id("k", "sammel:" + topic), "b": topic, "n": len(members), "a": active, "x": blocked,
                    "m": [p["id"] for p in members]})
    return out


# ---------------------------------------------------------------- browser data (below JSON_MAX; labels redacted)
TREE_DEPTH_MAX = 24  # nesting deeper than any real board; a deeper branch is dropped, never shown raw
REDACTED = "[redacted]"


def is_label(text, redact):
    """True when `redact` treats `text` as a LABEL: in the row `| <text> | x |` it hides the x (a secret marker, a place / contact / family word
    outside a compound word). Asked of the redaction itself, so this module keeps no second word list. A text over LINE_MAX is a label (fail
    closed: it is not redacted at all), and so is a text with table or line syntax in it: `"token | x"` put into the probe row is a row of THREE
    cells, the extra cell takes the neighbour rule and the probe cell stays visible, so the probe would ask about another structure than the one
    key -- such a key is never probed, it counts as a label."""
    if len(text) > LINE_MAX or key_has_structure(text):
        return True
    return not redact("| %s | x |" % text).endswith("| x |")


_STRUCTURE = re.compile("[|\\\\\x00-\x1f\x7f\x85\u2028\u2029]")  # cell bar, escape, every control / line break character (str.splitlines breaks at all of them)


def key_has_structure(text):
    """True when a dict key holds a `|`, a backslash or a control / line break character: it is no single label text."""
    return _STRUCTURE.search(text) is not None


TOO_LONG_SHORT = "(too long)"  # shown instead of a text that is too long to be redacted whole; never a piece of raw text


def redact_tree(x, redact, depth=0):
    """A copy of a JSON-like tree in which EVERY string (values AND dict keys, at any depth) went through `redact`; numbers, bools and None stay.
    The ONE door for foreign text that is not a point or a line: a field added later is covered without anybody remembering it. Anything that is
    not JSON-like is shown as redacted text; a branch deeper than TREE_DEPTH_MAX is None. A text over LINE_MAX characters is replaced by
    TOO_LONG_SHORT BEFORE the redaction: the 32+ rule is quadratic on long runs of `_`/`-` (4000 characters 0.19 s, 64000 characters 43 s)."""
    if isinstance(x, str):
        return TOO_LONG_SHORT if len(x) > LINE_MAX else redact(x)
    if isinstance(x, float) and not math.isfinite(x):
        return None  # NaN / Infinity (`1e309` is valid JSON input and reads as infinity): json.dumps would write bare words that no browser parses
    if x is None or isinstance(x, (bool, int, float)):
        return x
    if depth >= TREE_DEPTH_MAX:
        return None
    if isinstance(x, dict):  # a key is the header of its value: `{"token": <value>}` hides the whole value
        # a key with table / line syntax is hidden itself, too: its parts are not one text (`"Token\nvalue"` holds no `:` the marker rule could
        # see); two such keys become the same key, both with the value REDACTED, so nothing is lost that was shown
        return {((REDACTED if key_has_structure(k) else redact_tree(k, redact, depth + 1)) if isinstance(k, str) else k):
                (REDACTED if v is not None and isinstance(k, str) and is_label(k, redact) else redact_tree(v, redact, depth + 1))
                for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [redact_tree(v, redact, depth + 1) for v in x]
    return redact_tree(str(x), redact, depth + 1)


def redact_then_truncate(value, n, redact, mark=""):
    """THE one door for shortening foreign text that is still raw: redact the WHOLE text, cut after.
    A cut before the redaction leaves a stump of a secret that is shorter than any rule needs (`sk-` + 9 characters). `mark` ("…") is appended
    to a cut text and counted in `n`. A text over LINE_MAX characters is too long to be redacted whole (regex budget, same limit as a context
    line): it gives TOO_LONG_SHORT, never a piece of it. None -> ""."""
    if value is None:
        return ""
    raw = value if isinstance(value, str) else str(value)
    if len(raw) > LINE_MAX:
        return TOO_LONG_SHORT[:n]
    red = redact(raw)
    if len(red) <= n:
        return red
    return red[:max(0, n - len(mark))] + mark


def data_json(snapshot, redact, minutes_offset=0):
    """The JSON the graph script loads: points (redacted label, sort, topic, ring coordinates, degree, heartbeat state, short names, readable)
    and lines (source, target, finding place, type k, reason w) plus the fixed type table. Of a file's text only ONE excerpt per line is in it
    (w: the line of the first mention, the whole line redacted before it is cut, at most WHY_MAX characters) -- never a whole file (that is
    `boards.file_html`, by point id) -- and no path except the redacted finding place. Returns ASCII bytes with <, > and & escaped."""
    groups = sammelknoten(snapshot["punkte"], minutes_offset)
    member_of = {i: g["id"] for g in groups for i in g["m"]}
    points = []
    for p in snapshot["punkte"].values():
        d = {"id": p["id"], "s": p["sorte"], "n": redact(p["name"]), "b": p["bereich"], "r": p["ring"], "x": p["x"], "y": p["y"],
             "g": p["grad"], "i": redact_then_truncate(p["info"], INFO_MAX, redact),
             "d": 1 if (p["sorte"] in READABLE and (snapshot.get("texte") or {}).get(p["id"])) else 0}
        if p["kurz"]:
            d["k"] = redact_tree(p["kurz"], redact)
        if isinstance(p.get("worktrees"), int) and not isinstance(p.get("worktrees"), bool):
            d["wt"] = p["worktrees"]  # the NUMBER travels as data; the page does not read it out of the info text
        if p.get("commit"):
            d["commit"] = redact_then_truncate(p["commit"], COMMIT_MAX, redact)
        if p.get("mtime"):
            d["mtime"] = redact_tree(p["mtime"], redact)
        if p["sorte"] == "a":
            d["l"] = alive_state(p.get("lebt_alter_min"), minutes_offset)
            if p.get("lebt_alter_min") is not None and p["lebt_alter_min"] >= 0:
                d["la"] = p["lebt_alter_min"] + minutes_offset
        if p["id"] in member_of:
            d["sg"] = member_of[p["id"]]  # the collective node this task folds into (the page decides whether it is folded)
        points.append(d)
    # k = type key, w = WHY: the line of the mention, the WHOLE line redacted first, the mention located in the redacted text, then cut to WHY_MAX
    # (a secret is never cut in half and shown: `excerpt` cuts nothing that is not redacted yet)
    memory = snapshot.get("_kontext")  # cache of THIS snapshot and THIS redaction function: sources redacted whole + the finished excerpts
    if memory is None or memory[0] is not redact:
        memory = snapshot["_kontext"] = (redact, {}, {})
    sources, finished = memory[1], memory[2]

    def safe_excerpt(l):
        hit = finished.get(id(l))
        if hit is not None and hit[0] is l:
            return hit[1]
        qt = l.get("qt")
        if l.get("qg"):
            # A cut can leave a key prefix below its recognition threshold, or remove the second half of a cross-line pattern. No raw remainder.
            w = SOURCE_CUT
        elif qt is None:  # a line without a source text (the topic lines: fixed text of this module)
            w = excerpt(l, redact)
        elif not l["w"]:  # keep the specific hint for an overlong finding line
            w = TOO_LONG
        else:
            q = sources.get(id(qt))
            if q is None or q[0] is not qt:
                q = sources[id(qt)] = (qt, context_remembered(qt, redact))
            w = CONTEXT_HIDDEN if q[1] is None else excerpt(l, redact, q[1][l["zeile"] - 1])
        finished[id(l)] = (l, w)
        return w
    lines = [{"q": l["q"], "z": l["z"], "f": redact(l["f"]), "c": l["n"], "k": l["k"], "w": safe_excerpt(l)}
             for l in snapshot["linien"]]
    data = {"stand": redact_tree(snapshot["stand"], redact), "alter_min": minutes_offset, "punkte": points, "linien": lines,
            "bereiche": redact_tree([[sl, lb] for sl, lb in snapshot["bereiche"]], redact), "sorten": SORTS,
            "sammel": [{k: g[k] for k in ("id", "b", "n", "a", "x")} for g in groups],  # numbers and the topic slug only
            "typen": {k: [word, list(dash)] for k, (word, dash) in LINE_TYPES.items()}}  # fixed text of this module, not foreign
    raw = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    out = raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").encode("ascii")
    if len(out) >= JSON_MAX:  # "must stay below this": no download of this size is sent
        raise GraphError("graph data too large: %d bytes, limit %d" % (len(out), JSON_MAX))
    return out

# SPDX-License-Identifier: AGPL-3.0-or-later
"""The wall of agents: heartbeat lamps, countdown list and the HTML pages that show them.

WHAT: turns what the wall collector read under one root folder (`tasks/<state>/<name>/`, `boards/countdown.md`) into
      * one TILE per running task, with a lamp that comes from the age of the last sign of life ALONE,
      * a countdown view: a target time and a list of items, each green only while its task has a fresh heartbeat,
      * the page shell (stylesheet, view modes, navigation) that every page of the server uses.
WHY SO: * A lamp never believes a text. "running" in a STATUS line colours nothing; only the age of an `ALIVE <time>` line
          (or, on the wall only, of the STATUS.md file itself) does. The words of the last line merely word the tile.
        * Everything shown is foreign text: it passes `display_text` (redact, then escape) exactly once, at the last moment.
          Shortened text is redacted first and cut after (`redact_then_truncate`).
        * Pure functions with the clock handed in, so no test depends on the wall clock.
        * Ages are counted up to the moment of the view: the snapshot's own age is added, and the page says how old it is.
USAGE:  snapshot = build_snapshot(raw, topics); html = arms_page(snapshot, "", None, "night", (0, False))
PITFALLS: the data contract with the collector keeps the collector's JSON field names (`auftraege`, `zustand`, `lebt_alter_min`, ...);
          renaming them is a later step that touches the collector and the JavaScript at once. The countdown file is read as
          `Target: YYYY-MM-DD HH:MM`, optional `Duration: <text>` and a table `| Item | Task |`.
"""
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import fsafe, i18n_catalog
from .i18n_catalog import LANG_BAR_ORDER, LANG_NAMES, LANGS, Safe, attr, t, th, translate_msg
from .redact import (REDACTED, display_text, redact, redact_then_truncate, task_fields)

# ---------------------------------------------------------------- configuration
BASE_PATH = "/"  # the <base href> of every page; all links are relative to it
MODES = ("night", "day", "bw", "paper", "terminal", "retro")  # the views; the FIRST one is the default
MODE_LABEL = {"night": "Night", "day": "Day", "bw": "B/W", "paper": "Paper", "terminal": "Terminal", "retro": "Retro"}
LINK_RE = re.compile(r"\./|arms(\?topic=[a-z0-9\-]{1,30})?|countdown|gehirn")  # link targets the view bar may carry
LAMP_YELLOW_MIN, LAMP_RED_MIN = 30, 120  # "running" without a sign of life for more than this many minutes
DORMANT_MIN = 2 * 24 * 60  # red for longer than this folds away on the wall
WALL_LINE_MAX = 110
TASK_TITLE_MAX = 160  # characters of the title of a task (first heading of its TASK.md)
COLLECTOR_ZONE = None  # time zone of the collector clock: None = the zone of this machine (collector and server run on one machine)
SOURCE_HEARTBEAT, SOURCE_STATUS = "ALIVE line", "STATUS.md modified"
SOURCE_KEY = {SOURCE_HEARTBEAT: "src.alive", SOURCE_STATUS: "src.status"}  # the catalog keys of the two sources

# the state of a task is the name of its folder; only "running" tasks get a tile
RUNNING = "running"
STATE_RANK = {"running": 0, "ready": 1, "done": 2}  # which folder a countdown item means when several tasks share a name

STATE_RULES = [  # first match on the LAST non-heartbeat STATUS line; a hint by keywords, not a verdict
    ("blocked", r"blocked"),
    ("waiting", r"waiting for|needs you|question for|yes/no|decision needed"),
    ("paused", r"paused|stopped|pause\.md"),
    ("done", r"agent (?:done|finished)|build done|^[\s\-*]*done\b|completed|merged|finished|handover|archive"),
]
STATE_LABEL = {"running": "running", "waiting": "waiting for you", "blocked": "blocked", "paused": "paused", "done": "done"}
LAMP_LABEL = {"gruen": "alive", "gelb": "quiet", "rot": "NO sign of life"}  # lamp ids are the CSS names (stage 2 renames both)

COUNT_FRESH_MIN = 15  # green only while the newest ALIVE line is at most this old: a heartbeat is due every 10 min, 5 min of slack
COUNT_MAX_ITEMS = 30  # rows of the list that are used; more are named in a note
COUNT_ITEM_MAX = 60  # characters of an item label
COUNT_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,79}", re.ASCII)  # a task folder name
COUNT_TARGET_RE = re.compile(r"Target:[ \t]*(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})", re.ASCII)
COUNT_DURATION_RE = re.compile(r"Duration:[ \t]*(.{1,80})")
COUNT_TIME_FORMAT = "%Y-%m-%d %H:%M"
COUNT_YEARS = (2000, 2100)  # a target year outside this is a typo, and year 1 / 9999 sit at the edge of what datetime can convert
COUNT_LAMP_LABEL = {"gruen": "alive", "grau": "no fresh sign of life"}


# ---------------------------------------------------------------- table rows (the countdown list)
def split_row(row):
    """Cells of one Markdown table row, split at unescaped `|` only; `\\|` inside a cell stays a pipe."""
    s = row.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [t.replace("\\|", "|").strip() for t in re.split(r"(?<!\\)\|", s)]


def rows_redacted(lines):
    """`lines` redacted as ONE text (tables, marker chains and pairs over a line break all see their neighbours), or None when a match ate a
    line break so the lines cannot be told apart again. Rows are redacted whole BEFORE they are split into cells."""
    red = redact("\n".join(lines)).split("\n")
    return red if len(red) == len(lines) else None


def cells_raw_and_red(raw, red):
    """(raw cells, redacted cells) of one row. The redacted row must split into as many cells as the raw one -- else (a rule ate a `|`, or the
    whole text could not be redacted: `red` None) every non-empty cell is hidden: fail closed, never a guess."""
    zr = split_row(raw)
    zg = split_row(red) if red is not None else None
    if zg is None or len(zg) != len(zr):
        zg = [REDACTED if z else "" for z in zr]
    return zr, zg


def is_separator(cells):
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells)


# ---------------------------------------------------------------- topics, lamp, tiles
MAX_TOPICS_BYTES = 64 * 1024  # a topics file is a few lines; a bigger one is not read at all
OTHER = "other"  # the catch-all topic: `topic_of` answers it and the graph adds it itself, so a topics file cannot define it


TOPIC_PATTERN_MAX = 100  # longest pattern of a topics file line
TOPICS_MAX = 50  # topics taken from a file (the first lines count)
TOPIC_GROUPS_MAX = 2  # groups never carry a quantifier, and a pattern with a group has no quantifier at all (see `safe_topic_pattern`)
TOPIC_NAME_MAX = 80  # a pattern sees the first 80 characters of a task name (the countdown reads folder names up to 80, too)
TOPIC_QUANTIFIERS_MAX = 1  # `?` `*` `+` `{m,n}` after a single character or class, in a pattern without a group
TOPIC_ALTERNATIVES_MAX = 8  # number of `|` outside classes
TOPIC_BUDGET_S = 1.0  # seconds spent INSIDE pattern calls per snapshot (a `Topics` list, summed); then the remaining task names go to OTHER
TOPIC_BOUND_MAX = 20  # largest count in `{m,n}`
_BRACE_QUANTIFIER = re.compile(r"\{(\d*)(?:(,)(\d*))?\}")  # as `re` reads it: `{3}` `{3,}` `{,3}` `{3,5}` `{,}`; `{}` and `{x` are literal text


def safe_topic_pattern(pattern):
    """True if `pattern` (a line of topics.txt) is in the allowed subset: literals, `.`, escaped characters and `\\d \\w \\s \\b` (and the capitals),
    character classes, `^` `$`, at most TOPIC_ALTERNATIVES_MAX `|`, and EITHER up to TOPIC_GROUPS_MAX groups WITHOUT a quantifier and no quantifier
    anywhere OR at most TOPIC_QUANTIFIERS_MAX quantifier (counts up to TOPIC_BOUND_MAX) and no group; no look-around, no back-reference, no inline
    flags, no possessive form, at most TOPIC_PATTERN_MAX characters. `re` cannot be interrupted, so a pattern that could back-track exponentially
    (`^(a+)+$`: 5 s on 27 characters) must never be compiled. A quantifier in front of a group of alternatives multiplies the three loops (start
    position, length of the quantifier, branches of the group): measured 55-66 ms per call for two such groups and two quantifiers on 80 characters.
    With a group OR a quantifier, never both, every call is small (SECURITY.md has the measured worst case); the sum over all names and topics is
    capped by the budget of `Topics`. One scan, linear in the pattern."""
    n = len(pattern)
    if not 0 < n <= TOPIC_PATTERN_MAX:
        return False
    i = groups = depth = quantifiers = unbounded = bars = 0
    atom = False  # the previous item is one character or class: a quantifier may follow
    while i < n:
        c = pattern[i]
        if c == "\\":
            if i + 1 >= n:
                return False
            d = pattern[i + 1]
            if d.isalnum() and d not in "dDwWsSbB":  # \1 back-reference, \A \Z \p \x ...
                return False
            atom, i = d not in "bB", i + 2
        elif c == "[":
            j = i + 1
            j += pattern.startswith("^", j)
            j += pattern.startswith("]", j)  # a `]` first in the class is a member
            while j < n and pattern[j] != "]":
                j += 2 if pattern[j] == "\\" else 1
            if j >= n:
                return False
            atom, i = True, j + 1
        elif c == "(":
            if pattern.startswith("(?:", i):
                i += 3
            elif pattern.startswith("(?", i):
                return False
            else:
                i += 1
            groups, depth, atom = groups + 1, depth + 1, False
            if groups > TOPIC_GROUPS_MAX or quantifiers:
                return False
        elif c == ")":
            depth, atom, i = depth - 1, False, i + 1  # a quantifier after `)` is refused below: `atom` is False
            if depth < 0:
                return False
        elif c in "*+?" or (c == "{" and (m := _BRACE_QUANTIFIER.match(pattern, i)) and (m.group(1) or m.group(2))):
            if not atom:
                return False
            if c == "{":
                low, comma, high = m.groups()
                is_unbounded = bool(comma) and not high
                top = int(high or 0) if comma else int(low)
                if not is_unbounded and (top > TOPIC_BOUND_MAX or int(low or 0) > top):
                    return False
                i = m.end()
            else:
                is_unbounded, i = c in "*+", i + 1
            if pattern.startswith("+", i):  # possessive (Python 3.11+ only)
                return False
            i += pattern.startswith("?", i)  # lazy
            quantifiers, unbounded, atom = quantifiers + 1, unbounded + is_unbounded, False
            if quantifiers > TOPIC_QUANTIFIERS_MAX or unbounded > 1 or groups:
                return False
        else:  # `^` `$` `|` end an item; everything else (also a `{` that is no quantifier) is one literal character
            bars += c == "|"
            if bars > TOPIC_ALTERNATIVES_MAX:
                return False
            atom, i = c not in "^$|", i + 1
    return depth == 0


_clock = time.perf_counter  # a name, so that a test can run the budget on a clock of its own


class Topics(list):
    """The topics of ONE snapshot: the list of (slug, label, compiled regex) plus what `topic_of` needs to keep the sum of the pattern work small.

    `budget_s` seconds of trying patterns, counted as the SUM of the time spent inside the pattern calls (`spent`), not as time since the first
    answer: the rest of the work around the calls (cutting and redacting the status line of every tile) is not the topic list's doing and must
    not use up its budget. Once the sum is over the budget, a task name that comes later goes to OTHER without a single trial. A name that was
    answered once keeps its answer (the graph asks up to three times for the same name). Every snapshot loads its own list, so the budget
    starts again with the next snapshot."""

    def __init__(self, items=(), budget_s=TOPIC_BUDGET_S):
        super().__init__(items)
        self.budget_s = budget_s
        self.spent = 0.0
        self.answers = {}


def load_topics(path=None):
    """[(slug, label, compiled regex)] from `path` (`slug: regex on the task name` per line, # comments), else no topics at all.

    The file must be a REGULAR file (no link, no FIFO) of at most MAX_TOPICS_BYTES: anything else gives no topics, never a hang. A slug that
    comes a second time, and the reserved slug `other`, are ignored: the graph makes one point per slug and refuses two with the same id.
    A pattern outside the subset of `safe_topic_pattern` is ignored like a broken one, and so is every line after the TOPICS_MAX-th topic."""
    if path is None:
        return []
    text = fsafe.read_text(str(path), MAX_TOPICS_BYTES)
    if text is None:
        return []
    out, seen = Topics(), {OTHER}
    for line in text.splitlines():
        slug, _, pattern = line.strip().partition(":")
        slug, pattern = slug.strip().lower(), pattern.strip()
        if line.strip().startswith("#") or not re.fullmatch(r"[a-z0-9\-]{1,30}", slug) or slug in seen or not safe_topic_pattern(pattern):
            continue
        try:
            out.append((slug, slug.replace("-", " ").title(), re.compile(pattern, re.I)))
        except re.error:
            continue
        seen.add(slug)  # only a line that was taken counts: a broken first line does not block a good second one
        if len(out) >= TOPICS_MAX:
            break
    return out


def topic_of(name, topics):
    """The slug of the first topic whose pattern finds the first TOPIC_NAME_MAX characters of `name`, else OTHER. With a `Topics` list the work is
    capped by its budget: only the time inside the pattern calls counts, and a used-up budget answers OTHER for every name not seen before."""
    metered = isinstance(topics, Topics)
    if metered and name in topics.answers:
        return topics.answers[name]
    answer = OTHER
    for slug, _label, rx in topics:
        if metered:
            if topics.spent > topics.budget_s:
                break  # the budget is used up: this name, and every new one, is OTHER
            start = _clock()
        found = rx.search(name[:TOPIC_NAME_MAX])
        if metered:
            topics.spent += _clock() - start  # read after EACH call: a slow pattern must stop the trials on the same name, too
        if found:
            answer = slug
            break
    if metered:
        topics.answers[name] = answer  # also OTHER after a cut-off: the verdict of a snapshot does not change in the middle of it
    return answer


def classify(last_line):
    z = last_line.lower()
    for state, pattern in STATE_RULES:
        if re.search(pattern, z):
            return state
    return "running"


def duration(minutes, lang="en"):
    if minutes < 180:
        return t(lang, "dur.min", n=minutes)
    if minutes < 2 * 1440:
        return t(lang, "dur.h", n=minutes // 60)
    return t(lang, "dur.d", n=minutes // 1440)


def sign_of_life(status_age_min, heartbeat_age_min, offset_min=0, lang="en"):
    """(lamp, text) for EVERY tile, from the age of the last sign of life alone; what the last line says does not count here.
    Age = the newer of the ALIVE line and the STATUS.md change, plus the age of the snapshot it was read in; the source is named."""
    candidates = [(a + offset_min, q) for a, q in ((heartbeat_age_min, SOURCE_HEARTBEAT), (status_age_min, SOURCE_STATUS)) if a is not None]  # PROTECT:age-offset
    if not candidates:
        return "rot", t(lang, "life.none")
    age, source = min(candidates)
    text = t(lang, "life.text", age=duration(age, lang), source=t(lang, SOURCE_KEY[source]))
    if age > LAMP_RED_MIN:  # PROTECT:lamp-red
        return "rot", text
    if age > LAMP_YELLOW_MIN:  # PROTECT:lamp-yellow
        return "gelb", text
    return "gruen", text


# opening quote -> closing quote; the same pairs as the regular expression this replaced ("„[^“]*“|..."), which was quadratic when the closing
# character was missing (every opener scanned to the end of the text). Here a closer that is missing once is missing for every later opener of the
# same kind, so each kind searches to the end at most once: linear.
_QUOTE_PAIRS = {"„": "“", "\"": "\"", "»": "«", "‚": "‘", "“": "”"}
_QUOTE_OPEN = re.compile("[„\"»‚“]")


def cut_quotes(text):
    """`text` with every quoted passage (opener ... first closer after it, line breaks included) replaced by `“…”`; an opener without a closer stays."""
    out, pos, at, lost = [], 0, 0, set()
    while True:
        m = _QUOTE_OPEN.search(text, at)
        if m is None:
            break
        opener = m.group()
        end = -1 if opener in lost else text.find(_QUOTE_PAIRS[opener], m.end())
        if end < 0:
            lost.add(opener)
            at = m.end()
            continue
        out.append(text[pos:m.start()])
        out.append("“…”")
        pos = at = end + 1
    out.append(text[pos:])
    return "".join(out)


def wall_row(text, maxlen=WALL_LINE_MAX):
    """The last STATUS line as shown on the wall: quoted passages (somebody's words) cut out, redacted whole, THEN shortened (a cut before
    the redaction leaves a stump of a secret). Escaping happens in display_text()."""
    t = cut_quotes(text)  # PROTECT:wall-quotes
    t = re.sub(r"\s+", " ", t).strip()
    return redact_then_truncate(t, maxlen, "…")


def build_arms(raw, topics):
    """One tile per task folder in state `running` (the target count M of the wall)."""
    tiles = []
    for a in raw.get("auftraege", []):
        if a.get("zustand") != RUNNING:
            continue
        a = task_fields(a)  # title and last line redacted WITH their context
        name = str(a.get("name", ""))
        line = str(a.get("letzte_zeile") or "")
        ages = [x for x in (a.get("status_alter_min"), a.get("lebt_alter_min")) if x is not None]
        tiles.append({  # ages as of the fetch; the lamp is worked out when the wall is shown (the snapshot ages on the shelf)
            "name": name, "system": str(a.get("system", "")), "title": redact_then_truncate(a.get("titel") or "", TASK_TITLE_MAX, "…"),
            "state": classify(line), "status_age_min": a.get("status_alter_min"), "heartbeat_age_min": a.get("lebt_alter_min"),
            "line": "(unreadable: a file in the folder could not be read)" if a.get("unlesbar") else wall_row(line),
            "topic": topic_of(name, topics), "paused": bool(a.get("pause")), "age_min": min(ages) if ages else None})
    return tiles


def build_snapshot(raw, topics):
    """The snapshot the wall pages are made of. `raw` is the collector's answer (see INTERFACE in the module docstring)."""
    if isinstance(raw.get("auftraege"), list):
        raw = dict(raw, auftraege=[task_fields(a) for a in raw["auftraege"]])  # once for every view below; their own calls are then no-ops
    for part in raw.get("teilfehler") or []:  # the collector names a part that failed; the rest of the answer is good (fixed words only)
        print("gehirn: collector part failed: %s" % str(part)[:80], file=sys.stderr, flush=True)
    others = Counter(str(a.get("zustand")) for a in raw.get("auftraege", []) if isinstance(a, dict) and a.get("zustand") != RUNNING)
    try:
        countdown = build_countdown(raw)
    except Exception as e:  # the countdown is one part of the snapshot: if it fails, the wall still arrives and the view says so
        print("gehirn: countdown part failed: %s" % type(e).__name__, file=sys.stderr, flush=True)
        countdown = {"source": None, "target": None, "duration": "", "items": [], "notes": [], "error": type(e).__name__}
    return {"stand": raw.get("stand", "?"), "arms": build_arms(raw, topics), "others": dict(others), "countdown": countdown,
            "topics": [(sl, lb) for sl, lb, _rx in topics] + [("other", "Other")]}


# ---------------------------------------------------------------- countdown: pure functions first, views further down
def parse_countdown(text):
    """The text of countdown.md -> {"target": "YYYY-MM-DD HH:MM" | None, "duration": str, "items": [{"label", "task", "task_raw"}], "notes": [str]}.
    Lenient on purpose: whatever is wrong with the file becomes a note on the page and the rest is still shown. Format: a line
    `Target: <date> <HH:MM>`, optionally `Duration: <free text>`, and a table whose rows are `| Item | Task folder name |`. A cell that is not a
    folder name (for example `(no task yet)`) is an item without a task. The order of the rows is the order on the page."""
    target, duration_text, items, notes = None, "", [], []
    lines = text.splitlines()
    red = rows_redacted(lines)  # what is SHOWN comes from the whole text redacted first
    for nr, line in enumerate(lines):
        s = line.strip()
        m = COUNT_TARGET_RE.fullmatch(s)
        if m:
            try:
                real = datetime.strptime("%s %s" % m.groups(), COUNT_TIME_FORMAT)
            except ValueError:
                notes.append("Target time not readable (not a real date or time): %s" % s[:40])
                continue
            if not COUNT_YEARS[0] <= real.year <= COUNT_YEARS[1]:
                notes.append("Target time not readable (year outside %d to %d): %s" % (COUNT_YEARS + (s[:40],)))
                continue
            if target is None:
                target = "%s %s" % m.groups()
            else:
                notes.append("Several target lines: the first one counts.")
            continue
        m = COUNT_DURATION_RE.fullmatch(s)
        if m and not duration_text:
            m_red = COUNT_DURATION_RE.fullmatch(red[nr].strip()) if red else None
            duration_text = m_red.group(1).strip() if m_red else REDACTED  # a line changed by the redaction in context: hidden, not raw
            continue
        if not s.startswith("|"):
            continue
        cells, cells_red = cells_raw_and_red(s, red[nr] if red else None)
        if is_separator(cells) or (cells and cells[0].strip().lower() == "item"):
            continue  # the separator row and the header row
        if not any(cells):
            continue  # an empty row (`| | |`) is no item
        if len(items) >= COUNT_MAX_ITEMS:
            notes.append("More than %d rows in the list: the rest is not shown." % COUNT_MAX_ITEMS)
            break
        label = redact_then_truncate(re.sub(r"[*`]", "", cells_red[0]).strip(), COUNT_ITEM_MAX)  # redacted in context, cut after
        cell = re.sub(r"[*`]", "", cells[1]).strip() if len(cells) > 1 else ""
        cell_red = re.sub(r"[*`]", "", cells_red[1]).strip() if len(cells_red) > 1 else ""
        # the raw name finds the folder only when the context hid nothing more than the cell alone would: it is shown through display_text(),
        # which redacts the cell alone; a cell hidden by its neighbour or its header is no task
        name = cell if COUNT_NAME_RE.fullmatch(cell) and redact(cell) == cell_red else None
        items.append({"label": label or name or "(no name)", "task": name, "task_raw": cell_red[:80]})
    if target is None and not any("Target time not readable" in x for x in notes):
        notes.append("No line `Target: YYYY-MM-DD HH:MM` in the list.")
    if not items:
        notes.append("No items in the list (table rows `| Item | Task |`).")
    return {"target": target, "duration": duration_text, "items": items, "notes": notes}


def age_or_none(x):
    """An age in minutes as the collector writes it (a whole number), else None: whatever else arrives is no age and lights nothing."""
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def find_task(tasks, name):
    """The entry of the collector for the folder name `name`, or None. Several folders of that name (other state or system): the STATE comes
    first (running before ready before done: the task that is running now is the one the item means, however fresh the heartbeat of a finished
    namesake), then the youngest valid heartbeat, then the system name -- the pick never depends on list order."""
    hits = [task_fields(a) for a in tasks if isinstance(a, dict) and a.get("name") == name]  # the line WITH its context

    def key(a):
        heartbeat = age_or_none(a.get("lebt_alter_min"))
        valid = heartbeat is not None and heartbeat >= 0
        return (STATE_RANK.get(a.get("zustand"), 3), 0 if valid else 1, heartbeat if valid else 0, str(a.get("system", "")))
    return min(hits, key=key) if hits else None


def build_countdown(raw):
    """The countdown part of the snapshot: the parsed list, and per item what the collector knows about its task (ages as of the fetch)."""
    q = raw.get("countdown")
    if not isinstance(q, dict) or not isinstance(q.get("text"), str):
        return {"source": None, "target": None, "duration": "", "items": [],
                "notes": ["countdown.md was not delivered (file missing or not readable)."]}
    if q.get("gekuerzt"):
        # a list cut at its end was parsed before the redaction (a key stump at the cut stays): an incomplete source shows nothing
        return {"source": None, "target": None, "duration": "", "items": [],
                "notes": ["countdown.md is cut off (over the read limit): its content cannot be checked safely and is not shown."]}
    cd = parse_countdown(q["text"])
    tasks = raw.get("auftraege") or []
    items = []
    for p in cd["items"]:
        a = find_task(tasks, p["task"]) if p["task"] else None
        items.append(dict(p, found=a is not None,
                          system=str(a.get("system", "")) if a else "", state=str(a.get("zustand", "")) if a else "",
                          heartbeat_age_min=age_or_none(a.get("lebt_alter_min")) if a else None, status_age_min=age_or_none(a.get("status_alter_min")) if a else None,
                          line=("" if a.get("unlesbar") else wall_row(str(a.get("letzte_zeile") or ""))) if a else "",
                          paused=bool(a.get("pause")) if a else False, unreadable=bool(a.get("unlesbar")) if a else False))
    return dict(cd, items=items, source={k: q.get(k) for k in ("pfad", "mtime")})


def long_duration(minutes, lang="en"):
    """A span for the countdown: days and hours, hours and minutes, or minutes."""
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return t(lang, "dur.dh", d=days, h=hours)
    if hours:
        return t(lang, "dur.hm", h=hours, m=mins)
    return t(lang, "dur.min", n=mins)


def remaining_minutes(target, now, zone=None, lang="en"):
    """(minutes from `now` to `target`, note) -- both are collector local time as naive datetimes / "YYYY-MM-DD HH:MM". Negative = the target has passed.
    (None, note) when it cannot be worked out. Compared in UTC on the zone `zone` (None = the zone of this machine), so a clock change between the
    two is counted; without zone data the plain difference is used and the note says it may be an hour off."""
    if not target:
        return None, i18n_catalog.t(lang, "rem.no_target")
    if now is None:
        return None, i18n_catalog.t(lang, "rem.no_clock")
    t = datetime.strptime(target, COUNT_TIME_FORMAT)
    if not all(COUNT_YEARS[0] <= d.year <= COUNT_YEARS[1] for d in (t, now)):  # the zone arithmetic of the machine is not defined at the edges
        return None, i18n_catalog.t(lang, "rem.range")
    try:
        if zone:
            tz = ZoneInfo(zone)
            delta = t.replace(tzinfo=tz).astimezone(timezone.utc) - now.replace(tzinfo=tz).astimezone(timezone.utc)
        else:
            delta = t.astimezone(timezone.utc) - now.astimezone(timezone.utc)  # a naive datetime is read in the zone of this machine
        note = None
    except OverflowError:  # a date at the very edge of the range (year 1 / 9999) cannot be put on a zone: no countdown, but no crash either
        return None, i18n_catalog.t(lang, "rem.range")
    except (ZoneInfoNotFoundError, ValueError, OSError):  # no zone data on this machine: the plain difference, said out loud
        delta = t - now
        note = i18n_catalog.t(lang, "rem.zone")
    return int(delta.total_seconds() // 60), note


def remaining_text(minutes, lang="en"):
    if minutes is None:
        return t(lang, "age.unknown")
    if minutes == 0:
        return t(lang, "rem.reached")
    return t(lang, "rem.left", span=long_duration(minutes, lang)) if minutes > 0 else t(lang, "rem.passed", span=long_duration(-minutes, lang))


def item_color(heartbeat_age_min, offset_min=0, lang="en"):
    """("gruen" | "grau", reason) from the age of the newest ALIVE line alone. `offset_min` = how long the snapshot has been lying here since the
    fetch. A negative age is a stamp from the future (the collector lets up to 5 min through as clock skew): not a sign of life."""
    if heartbeat_age_min is None:
        return "grau", t(lang, "item.no_alive")
    if heartbeat_age_min < 0:  # a stamp from the future must not light the item
        return "grau", t(lang, "item.future")
    age = heartbeat_age_min + offset_min
    text = t(lang, "item.alive_ago", age=duration(age, lang))
    if age > COUNT_FRESH_MIN:
        return "grau", t(lang, "item.older", text=text, n=COUNT_FRESH_MIN)
    return "gruen", text


def item_state(p, offset_min=0, lang="en"):
    """One item of the snapshot -> ("gruen" | "grau", reason). Green needs a task that exists, is readable, is not finished and has a fresh heartbeat."""
    if p.get("task") is None:
        return "grau", t(lang, "item.no_task" if not p.get("task_raw") or p["task_raw"][:1] in "(-–—" else "item.bad_name")
    if not p.get("found"):
        return "grau", t(lang, "item.not_found")
    if p.get("unreadable"):
        return "grau", t(lang, "item.unreadable")
    if p.get("state") == "done":  # a finished task sends no heartbeat any more: a stamp it still carries (just moved there) is no sign of life
        return "grau", t(lang, "item.done")
    return item_color(p.get("heartbeat_age_min"), offset_min, lang)


def countdown_state(cd, now, offset_min=0, zone=None, lang="en"):
    """THE core: the snapshot's countdown part + now -> what the view shows. Order of the items = order of the list file."""
    rest, note = remaining_minutes(cd.get("target"), now, COLLECTOR_ZONE if zone is None else zone, lang)
    items = []
    for p in cd.get("items", []):
        color, reason = item_state(p, offset_min, lang)
        items.append(dict(p, color=color, reason=reason))
    return {"rest_min": rest, "rest_note": note, "items": items,
            "green": sum(1 for p in items if p["color"] == "gruen"), "total": len(items)}


def now_from(snap, minutes):
    """Collector time of NOW as a naive datetime: the snapshot's own stamp plus the minutes the snapshot has been lying here. None when the stamp
    is unreadable. Never the clock of the machine that serves the page."""
    try:
        return datetime.strptime(str(snap.get("stand")), "%Y-%m-%d %H:%M:%S") + timedelta(minutes=minutes)
    except ValueError:
        return None


def graph_countdown(gsnap, minutes, lang="en"):
    """The 14-day board of the graph page: the countdown of this module (same parser, same lamp rule, collector clock), fed with the graph
    snapshot's own task ages. The keys are the ones the board code reads."""
    cd = build_countdown({"countdown": (gsnap.get("tafeln") or {}).get("countdown"), "auftraege": gsnap.get("countdown_auftraege") or []})
    z = countdown_state(cd, now_from(gsnap, minutes), minutes, lang=lang)
    return {"quelle": cd.get("source"), "ziel": cd.get("target"), "rest_text": remaining_text(z["rest_min"], lang),
            "punkte": [{"punkt": p["label"], "farbe": p["color"], "grund": p["reason"], "auftrag": p.get("task")} for p in z["items"]],
            "meldungen": cd.get("notes") or [], "ausserhalb": z["rest_min"] is not None and z["rest_min"] > 14 * 1440}


# ---------------------------------------------------------------- HTML: shell
def check_mode(value):
    """The view name from query or cookie: one of MODES, anything else (missing, foreign, wrong case) is the default.
    What comes back is always a name of the fixed list, so it may stand in a class attribute and in the cookie."""
    return value if value in MODES else MODES[0]  # PROTECT:mode-list


# ONE stylesheet for all six views. The rules name no colour, no font and no frame width: all of that is a variable, and `body.m-<name>` swaps the
# set (the set on plain `body` IS night, so a missing class is night too). Nothing is fetched: no font file, no image, no second sheet -- hatching
# is a gradient drawn by the browser, so the CSP stays as strict as it is. A state never hangs on colour alone: the band
# of a tile is solid / dashed / double, the lamp is a disc / a ring / a diamond, and the word stands beside it. night has no red at all.
#   --bg page  --p panel  --f field  --r frame  --t text  --l quiet text  --a accent  --at text on accent
#   --ok / --warn / --alarm lamps  --fj .. --fn bands  --hb / --hr note box  --rad corner  --bw frame width
# The class and variable names are shared with the board markup of the graph page.
CSS = """
body{--bg:#2a2927;--p:#33322f;--f:#262523;--r:#4d4b46;--t:#d8d4ca;--l:#a8a499;--a:#d9a26a;--at:#2a2927;
--ok:#8fb08c;--warn:#cdb67c;--alarm:#e8935a;--fj:#d9a26a;--fl:#8fb08c;--fh:#8aa7c4;--fx:#e8935a;--fn:#8a867d;
--hb:#3b352c;--hr:#d9a26a;--rad:10px;--bw:1px;--font:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",sans-serif;
--mono:ui-monospace,"DejaVu Sans Mono",Menlo,Consolas,monospace;color-scheme:dark}
body.m-day{--bg:#f5f6f8;--p:#fff;--f:#fff;--r:#cfd5de;--t:#1b2330;--l:#566173;--a:#1d5fc4;--at:#fff;
--ok:#1a8a3c;--warn:#e0a100;--alarm:#d6312b;--fj:#e07b00;--fl:#1a8a3c;--fh:#1d5fc4;--fx:#d6312b;--fn:#7b5ad1;
--hb:#fff6e0;--hr:#e0a100;color-scheme:light}
body.m-bw{--bg:#fff;--p:#fff;--f:#fff;--r:#000;--t:#000;--l:#000;--a:#000;--at:#fff;
--ok:#000;--warn:#000;--alarm:#000;--fj:#000;--fl:#000;--fh:#000;--fx:#000;--fn:#000;
--hb:#fff;--hr:#000;--rad:0px;--bw:2px;color-scheme:light}
body.m-paper{--bg:#f3eee2;--p:#faf6ec;--f:#fffdf6;--r:#cdc3ad;--t:#2f2a22;--l:#6e6656;--a:#7a4a1c;--at:#faf6ec;
--ok:#4d7848;--warn:#a98427;--alarm:#a5432b;--fj:#a98427;--fl:#4d7848;--fh:#46688a;--fx:#a5432b;--fn:#9b927f;
--hb:#f6ecd2;--hr:#a98427;--rad:2px;--font:Georgia,"Iowan Old Style","Palatino Linotype",Palatino,"Noto Serif","DejaVu Serif",serif;
color-scheme:light}
body.m-terminal{--bg:#0c110e;--p:#141c17;--f:#080c09;--r:#2f4a3a;--t:#d7ead9;--l:#9fbaa6;--a:#6bd490;--at:#08120c;
--ok:#6bd490;--warn:#e3c567;--alarm:#f08a6b;--fj:#e3c567;--fl:#6bd490;--fh:#79b8d8;--fx:#f08a6b;--fn:#7f8f84;
--hb:#1c2a21;--hr:#6bd490;--rad:3px;--font:ui-monospace,"DejaVu Sans Mono",Menlo,Consolas,monospace;
--mono:ui-monospace,"DejaVu Sans Mono",Menlo,Consolas,monospace;color-scheme:dark}
body.m-retro{--bg:#e9dcc3;--p:#f6ecd6;--f:#fffaf0;--r:#8a7456;--t:#241a10;--l:#55452f;--a:#9a3b12;--at:#fffaf0;
--ok:#2f6b2f;--warn:#8a6200;--alarm:#a31f1f;--fj:#b4560f;--fl:#2f6b2f;--fh:#1f5673;--fx:#a31f1f;--fn:#6f5b8a;
--hb:#fdf3c4;--hr:#241a10;--rad:0px;--bw:2px;--font:system-ui,sans-serif;
--mono:ui-monospace,"DejaVu Sans Mono",monospace;color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--t);font:17px/1.5 var(--font);-webkit-text-size-adjust:100%;text-size-adjust:100%}
main{max-width:720px;margin:auto;padding:10px 14px 60px}
h1{font-size:1.45rem;line-height:1.25;margin:.3em 0}h2{font-size:1.05rem;margin:1.3em 0 .4em;color:var(--a)}
a{color:inherit;text-underline-offset:.15em}code,pre{font-family:var(--mono)}
a:focus-visible,summary:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid var(--a);outline-offset:2px}
.leise{color:var(--l);font-size:.85rem;overflow-wrap:anywhere}
.kopf{display:flex;flex-wrap:wrap;gap:0 14px;align-items:flex-start;justify-content:space-between}
.modi{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 4px;font-size:.8rem}
.modi a,.modi b{min-height:38px;line-height:36px;padding:0 8px;border:var(--bw) solid var(--r);border-radius:var(--rad);color:var(--l);text-decoration:none;white-space:nowrap}
.modi b{background:var(--a);border-color:var(--a);color:var(--at)}
.sprache button{width:auto;min-height:38px;line-height:36px;margin:0;padding:0 8px;border:var(--bw) solid var(--r);border-radius:var(--rad);background:transparent;color:var(--l);font-weight:400;font-size:.8rem}
.sprache button[aria-pressed=true]{background:var(--a);border-color:var(--a);color:var(--at)}
.nav{margin:.2em 0}.nav a,.nav b{display:inline-block;min-height:44px;line-height:44px;padding:0 10px}.nav b{border-bottom:3px solid var(--a)}
.karte,.kachel{display:block;background:var(--p);border:var(--bw) solid var(--r);border-left:6px solid var(--z,var(--fn));border-radius:var(--rad);
padding:10px 12px;margin:10px 0;overflow-wrap:anywhere}
.karte{text-decoration:none;min-height:56px}.kachel{padding:8px 12px;margin:8px 0}
.f-j{--z:var(--fj)}.f-l{--z:var(--fl)}.f-h{--z:var(--fh)}.f-x{--z:var(--fx)}.f-n{--z:var(--fn)}
.a-grau{--z:var(--fn);border-left-style:dotted;border-left-width:7px}.a-grau .punkt{background:transparent}
.rest{font-size:1.25rem;margin:.4em 0}
.a-gruen{--z:var(--ok)}.a-gelb{--z:var(--warn);border-left-style:dashed}.a-rot{--z:var(--alarm);border-left-style:double;border-left-width:9px}
.id{display:inline-block;font-weight:700;background:var(--a);color:var(--at);border-radius:6px;padding:0 8px;margin-right:8px;font-size:.9rem}
.titel{font-weight:600;overflow-wrap:anywhere}.ampel{font-size:.8rem;color:var(--l);margin-left:6px}
.next{display:block;font-size:.85rem;color:var(--l);margin-top:3px;overflow-wrap:anywhere}
.kachel .lamp{display:block;font-size:.85rem;font-weight:600;margin-top:2px}.kachel .zeile{display:block;font-size:.85rem;color:var(--l);margin-top:3px}
.punkt{display:inline-block;width:.7em;height:.7em;margin-right:.45em;border:.15em solid var(--z);border-radius:50%;background:var(--z)}
.a-gelb .punkt{background:transparent}.a-rot .punkt{border-radius:0;transform:rotate(45deg)}
details{background:var(--p);border:var(--bw) solid var(--r);border-radius:var(--rad);padding:4px 12px;margin:12px 0}
summary{min-height:48px;display:flex;align-items:center;cursor:pointer;font-weight:600}summary::-webkit-details-marker{display:none}
summary::before{content:"+";flex:none;width:1.2em;color:var(--a)}details[open]>summary::before{content:"\\2013"}
dl{margin:0}dt{font-weight:600;color:var(--a);margin-top:.7em}dd{margin:0;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.8rem;background:var(--f);border:var(--bw) solid var(--r);border-radius:var(--rad);padding:8px}
form{margin:10px 0}label{display:block;font-weight:600;margin:.7em 0 .2em}
input,select,textarea,button{font:inherit;width:100%;min-height:52px;padding:10px;border-radius:var(--rad);border:var(--bw) solid var(--r);background:var(--f);color:var(--t)}
textarea{min-height:140px}button{background:var(--a);border-color:var(--a);color:var(--at);font-weight:700;margin-top:10px}
.hinweis{background:var(--hb);border:var(--bw) solid var(--hr);border-radius:var(--rad);padding:8px 12px;margin:10px 0}
.eintrag{border-top:var(--bw) solid var(--r);padding:6px 0;overflow-wrap:anywhere}
.chips span{display:inline-block;border:var(--bw) solid var(--r);border-radius:20px;padding:2px 10px;margin:2px;font-size:.85rem}
@media(min-width:900px){main.breit{max-width:1280px}.raster{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px}}
.m-bw .leise,.m-bw .next,.m-bw .ampel,.m-bw .kachel .zeile{font-style:italic}.m-bw h2{border-bottom:2px solid #000}
.m-bw .a-rot,.m-bw .hinweis{background:repeating-linear-gradient(135deg,#000 0 2px,#fff 2px 7px) left top/14px 100% no-repeat #fff;padding-left:24px}
.m-bw .a-rot{border-left:2px solid #000}
.m-paper h1,.m-paper h2{font-weight:400}.m-paper h1{border-bottom:1px solid var(--r);padding-bottom:.2em}.m-paper h2{font-style:italic;font-size:1.15rem}
.m-paper .karte,.m-paper .kachel{border-left-width:3px}.m-paper .a-rot{border-left-width:7px}
.m-terminal h1{font-weight:400}
.m-retro main{border-left:2px solid #241a10;border-right:2px solid #241a10;padding-bottom:40px}
.m-retro h1{background:#241a10;color:#fffaf0;font-size:1.05rem;padding:6px 8px;margin:0 -7px 6px}
.m-retro h1 .id{background:#fffaf0;color:#241a10}
.m-retro .karte,.m-retro .kachel,.m-retro details,.m-retro button,.m-retro .modi a{border:2px solid #241a10;box-shadow:3px 3px 0 #8a7456}
.m-retro .karte,.m-retro .kachel{box-shadow:inset 7px 0 0 var(--z,var(--fn)),3px 3px 0 #8a7456;padding-left:18px}
.m-retro button:active{box-shadow:none}
.m-retro input,.m-retro select,.m-retro textarea,.m-retro pre,.m-retro .modi b{border:2px solid #241a10}
.m-retro .modi b,.m-retro .sprache button[aria-pressed=true]{background:#241a10;color:#fffaf0}.m-retro .hinweis,.m-retro .chips span{border:1px solid #241a10}
"""


def mode_bar(mode, here, lang="en"):
    """The view bar: the current view in bold, the other five as links -- no script, no form. `here` is the page's own relative
    address; callers build it from checked parts, and it is checked here again, so nothing of a request reaches the href."""
    if not LINK_RE.fullmatch(here):
        here = "./"
    glue = "&amp;" if "?" in here else "?"
    parts = ["<b>%s</b>" % th(lang, "mode." + m) if m == mode else '<a href="%s%smode=%s">%s</a>' % (here, glue, m, th(lang, "mode." + m)) for m in MODES]
    return '<nav class="modi" aria-label="%s">%s</nav>' % (attr(lang, "shell.view"), "".join(parts))


def lang_bar(lang, here):
    """The language bar next to the view bar: the current language in bold (`aria-current`), the other as a link `?lang=` -- it works without a
    script, like the view bar. On the graph page `i18n.js` takes over the click (no reload of the address, the choice is also kept in the browser).
    `here` is checked like in mode_bar; the two codes are the fixed LANGS, never a request value."""
    if not LINK_RE.fullmatch(here):
        here = "./"
    glue = "&amp;" if "?" in here else "?"
    parts = []
    for code in LANG_BAR_ORDER:
        name = LANG_NAMES[code]
        if code == lang:
            parts.append('<b lang="%s" title="%s" aria-current="true" data-lang="%s">%s</b>' % (code, name, code, code.upper()))
        else:
            parts.append('<a href="%s%slang=%s" lang="%s" hreflang="%s" title="%s" data-lang="%s">%s</a>' % (here, glue, code, code, code, name, code, code.upper()))
    return '<nav class="modi sprache" aria-label="%s" data-lang-bar="1">%s</nav>' % (attr(lang, "shell.lang"), "".join(parts))


def page(title, content, wide=False, mode=MODES[0], here="./", css_extra="", scripts="", main_class="", lang="en"):
    """`css_extra`, `scripts`, `main_class`: only the graph page passes them (fixed text of the board code / fixed script tags with SRI).
    `lang` is the language of the request (one of LANGS, else English): it sets <html lang>, the language bar and the texts of the shell."""
    mode = check_mode(mode)
    lang = lang if lang in LANGS else LANGS[0]
    classes = " ".join(k for k in ("breit" if wide else "", main_class) if k)
    return ('<!doctype html><html lang="%s"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">'
            '<base href="%s"><title>%s</title><style>%s%s</style></head><body class="m-%s"><main%s><div class="kopf">%s%s</div>%s</main>%s</body></html>'
            % (lang, BASE_PATH, display_text(title, False), CSS, css_extra, mode, ' class="%s"' % classes if classes else "", mode_bar(mode, here, lang),
               lang_bar(lang, here), content, scripts))


def nav(active, lang="en"):
    def item(key, href):
        label = th(lang, "nav." + key)
        return "<b>%s</b>" % label if active == key else '<a href="%s">%s</a>' % (href, label)
    return '<p class="nav">%s %s %s %s</p>' % (item("home", "./"), item("arms", "arms"), item("countdown", "countdown"), item("gehirn", "gehirn"))


def stale_note(stand, lang="en"):
    """The note for a snapshot that is too old to stand there unremarked (older than 2x ttl and not refetched)."""
    return ('<p class="hinweis"><b>%s</b> %s</p>' % (th(lang, "stale.lead"), th(lang, "stale.body", age=duration(stand[0], lang)))) if stand[1] else ""


def data_warning(data_error, snap, lang="en"):
    return ('<p class="hinweis">%s</p>' % th(lang, "warn.source", error=Safe(display_text(data_error, False)), stand=Safe(display_text(snap["stand"], False)))
            ) if data_error else ""


# ---------------------------------------------------------------- HTML: pages
def tile(k, lang="en"):
    word = "" if k["state"] == "running" else t(lang, "tile.says", state=t(lang, "state." + k["state"]))  # a hint by keywords, beside the lamp
    lamp = " · ".join(x for x in (t(lang, "lamp." + k["lamp"]), k["lamp_text"], word) if x)  # lamp_text was made in this language by arms_page
    where = " · ".join(x for x in (k["system"], k["topic"] if k["topic"] != "other" else "", "PAUSE.md" if k["paused"] else "") if x)
    line = translate_msg(lang, k["line"]) if k["line"] else t(lang, "tile.no_line")
    return ('<div class="kachel a-%s"><b>%s</b> <span class="leise">%s</span><span class="lamp"><i class="punkt"></i>%s</span>'
            '<span class="zeile">%s</span></div>'
            % (k["lamp"], display_text(k["name"], False), display_text(where, False), display_text(lamp, False), display_text(line)))


def age_text(minutes, lang="en"):
    return t(lang, "age.unknown") if minutes is None else t(lang, "age.ago", span=duration(minutes, lang))


def arms_page(snap, topic, data_error, mode=MODES[0], stand=(0, False), lang="en"):
    everything = []
    for k in snap["arms"]:  # lamp and age as of NOW: the age at fetch time plus the time the snapshot has been lying here
        lamp, text = sign_of_life(k["status_age_min"], k["heartbeat_age_min"], stand[0], lang)
        everything.append(dict(k, lamp=lamp, lamp_text=text, age_min=None if k["age_min"] is None else k["age_min"] + stand[0]))
    slugs = [sl for sl, _lb in snap["topics"]]
    labels = {sl: translate_msg(lang, lb) for sl, lb in snap["topics"]}
    note = ""
    if topic in ("", "all"):
        topic, view = "", everything
    elif topic in slugs:
        view = [k for k in everything if k["topic"] == topic]
    else:
        topic, view = "", everything
        note = '<p class="hinweis">%s</p>' % th(lang, "arms.bad_topic")
    chips = ['<a href="arms">%s (%d)</a>' % ("<b>%s</b>" % th(lang, "arms.all") if not topic else th(lang, "arms.all"), len(everything))]
    for sl, lb in snap["topics"]:
        lb = translate_msg(lang, lb)
        n = sum(1 for k in everything if k["topic"] == sl)
        if n or sl == topic:
            chips.append('<a href="arms?topic=%s">%s (%d)</a>' % (sl, ("<b>%s</b>" % display_text(lb, False)) if sl == topic else display_text(lb, False), n))
    # Every tile sits in exactly ONE group. "Needs you" goes by the keyword (it is the group a person acts on); all the others
    # go by the lamp alone -- a tile whose last line merely sounds finished stays where its age puts it, in the open.
    needs = [k for k in view if k["state"] in ("waiting", "blocked")]
    rest = [k for k in view if k["state"] not in ("waiting", "blocked")]
    groups = [
        (t(lang, "arms.g_needs"), needs, True),
        (t(lang, "arms.g_alive", n=LAMP_YELLOW_MIN), [k for k in rest if k["lamp"] == "gruen"], True),
        (t(lang, "arms.g_quiet", a=LAMP_YELLOW_MIN, b=LAMP_RED_MIN), [k for k in rest if k["lamp"] == "gelb"], True),
        (t(lang, "arms.g_red", n=LAMP_RED_MIN),
         [k for k in rest if k["lamp"] == "rot" and (k["age_min"] is None or k["age_min"] <= DORMANT_MIN)], True),
        (t(lang, "arms.g_dormant"), [k for k in rest if k["lamp"] == "rot" and k["age_min"] is not None and k["age_min"] > DORMANT_MIN], False),
    ]
    parts = []
    for title, members, is_open in groups:
        if not members:
            continue
        members = sorted(members, key=lambda k: (k["state"] in ("done", "paused"), k["age_min"] is None, k["age_min"] or 0, k["name"]))
        grid = '<div class="raster">%s</div>' % "".join(tile(k, lang) for k in members)
        parts.append(("<h2>%s (%d)</h2>%s" % (display_text(title, False), len(members), grid)) if is_open else
                     "<details><summary>%s (%d)</summary>%s</details>" % (display_text(title, False), len(members), grid))
    topic_part = th(lang, "arms.topic_part", topic=Safe(display_text(labels.get(topic, topic), False))) if topic else ""
    head = ('%s<h1>%s</h1>%s<div class="nav">%s</div><p class="leise">%s</p>'
            % (nav("arms", lang), th(lang, "nav.arms"), data_warning(data_error, snap, lang) + stale_note(stand, lang) + note, " ".join(chips),
               th(lang, "arms.intro", n=len(view), m=len(everything),
                  topic=Safe(topic_part),
                  age=duration(stand[0], lang), stand=Safe(display_text(snap["stand"], False)))))
    return page(t(lang, "nav.arms"), head + "".join(parts), wide=True, mode=mode, here="arms?topic=%s" % topic if topic else "arms", lang=lang)


def countdown_tile(p, lang="en"):
    place = [p["task"]] if p.get("task") else []
    if p.get("found"):
        place.append("%s/%s" % (p.get("system", ""), p.get("state", "")) if p.get("system") else p.get("state", ""))
    if p.get("paused"):
        place.append("PAUSE.md")
    return ('<div class="kachel a-%s"><b>%s</b> <span class="leise">%s</span><span class="lamp"><i class="punkt"></i>%s</span>'
            '<span class="zeile">%s</span></div>'
            % (p["color"], display_text(translate_msg(lang, p["label"]), False), display_text(" · ".join(place), False),
               display_text("%s · %s" % (t(lang, "clamp." + p["color"]), p["reason"]), False), display_text(p.get("line") or t(lang, "tile.no_line"))))


def countdown_page(snap, data_error, mode=MODES[0], stand=(0, False), now=None, lang="en"):
    """The countdown view. `now` (a naive collector datetime) is for tests; the server derives it from the snapshot (see now_from)."""
    cd = snap.get("countdown") or {"source": None, "target": None, "duration": "", "items": [], "notes": []}
    if now is None:
        now = now_from(snap, stand[0])
    z = countdown_state(cd, now, stand[0], lang=lang)
    notes = [translate_msg(lang, n) for n in cd.get("notes") or []]
    if cd.get("error"):
        notes.append(t(lang, "cd.error", error=cd["error"]))
    if z["rest_note"] and cd.get("target"):
        notes.append(z["rest_note"])
    shown_notes = "".join('<p class="hinweis">%s</p>' % display_text(h, False) for h in notes)
    rest = ('<p class="rest"><b>%s</b> %s</p>' % (display_text(remaining_text(z["rest_min"], lang), False),
                                                 th(lang, "cd.target", target=Safe(display_text(cd["target"], False))))
            if z["rest_min"] is not None else '<p class="rest"><b>%s</b></p>' % th(lang, "cd.rest_unknown"))
    duration_line = '<p class="leise">%s</p>' % th(lang, "cd.duration", text=Safe(display_text(cd["duration"], False))) if cd.get("duration") else ""
    source = cd.get("source")
    source_text = t(lang, "cd.list", path=source.get("pfad"), mtime=source.get("mtime")) if source else t(lang, "cd.list_missing")
    head = ('%s<h1>%s</h1>%s%s%s%s<p class="leise">%s</p>'
            % (nav("countdown", lang), th(lang, "nav.countdown"), data_warning(data_error, snap, lang) + stale_note(stand, lang), shown_notes, rest, duration_line,
               th(lang, "cd.intro", green=z["green"], total=z["total"], n=COUNT_FRESH_MIN, source=Safe(display_text(source_text, False)),
                  age=duration(stand[0], lang), stand=Safe(display_text(snap["stand"], False)))))
    return page(t(lang, "nav.countdown"), head + "".join(countdown_tile(p, lang) for p in z["items"]), mode=mode, here="countdown", lang=lang)


def home_page(snap, data_error, mode=MODES[0], stand=(0, False), lang="en"):
    """The start page: what the wall holds in numbers, and the way to the other views."""
    lamps = Counter(sign_of_life(k["status_age_min"], k["heartbeat_age_min"], stand[0], lang)[0] for k in snap["arms"])
    other = ", ".join("%d %s" % (n, s) for s, n in sorted(snap.get("others", {}).items())) or t(lang, "home.none")
    body = ('%s<h1>gehirn</h1><p class="leise">%s</p>%s<p>%s</p><p class="leise">%s</p><p><a href="arms">%s</a> · <a href="countdown">%s</a> · <a href="gehirn">%s</a></p>'
            % (nav("home", lang), th(lang, "home.intro"), data_warning(data_error, snap, lang) + stale_note(stand, lang),
               th(lang, "home.summary", n=Safe("<b>%d</b>" % len(snap["arms"])), alive=lamps["gruen"], quiet=lamps["gelb"], red=lamps["rot"]),
               th(lang, "home.others", others=Safe(display_text(other, False))), th(lang, "nav.arms"), th(lang, "nav.countdown"), th(lang, "nav.gehirn")))
    return page(t(lang, "title.home"), body, mode=mode, here="./", lang=lang)

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Collector of the wall: one entry per task folder, plus the countdown file. READ ONLY.

WHAT: reads `<root>/tasks/<state>/<name>/` for the states in STATES and `<root>/boards/countdown.md`, and returns plain data for the wall
  (`wall.py`): per task the title and the last status lines as pieces WITH their context, the minutes since STATUS.md changed, the newest
  `ALIVE <date> <time>` heartbeat, and the pause flag.
WHY SO:
  * Never writes and never starts a process. Every path below is a constant or comes from a listing of a constant folder; the wall never
    reads a path chosen by a visitor. Every open goes through `fsafe`: below `root`, component by component, without following a link and
    without waiting on a FIFO, so a link (also a linked folder, also one swapped in after the listing) cannot pull a foreign file into the page.
  * No text is cut here. The collector cannot redact, and a cut of raw text leaves the stump of a secret (`sk-` + 9 characters) below the
    length every rule needs. The page redacts the whole text and cuts afterwards. Only a text the page could not redact whole anyway is
    replaced, as a whole, by a marker -- never a piece of it.
  * STATUS.md grows at the END: of a long file the last bytes are read, never the first.
  * One unreadable file, or a folder that vanishes while we read, marks that ONE entry `unlesbar`; the collection goes on.
USAGE: `collect(root)` returns {"stand", "auftraege", "countdown", "teilfehler"}; each part is collected on its own, a part that fails is
  empty and named in `teilfehler`. The output is plain data of cleaned strings.
PITFALLS: the content is foreign text (STATUS.md, reports): the caller must redact and escape it. A lone surrogate (from a file name that is
  not UTF-8) cannot be written anywhere: `clean` turns it into `?`.
"""
import os
import re
import stat
import time

from . import fsafe

STATES = ("running", "ready", "done")  # the state folders under <root>/tasks
STATUS_LINES = 5
# NO text is cut in this collector. ROH_MAX is the longest text the page can redact whole (same limit as LINE_MAX in graph.py).
ROH_MAX = 4000
TOO_LONG = "(too long)"
CONTEXT = 2  # non-blank lines of context on each side of a shown line; keep in sync with CONTEXT in graph.py
MAX_LIST_TEXT = 64 * 1024  # bytes of countdown.md that are read (it is a list of a few lines)
ALIVE_RE = re.compile(r"\bALIVE (\d{4}-\d{2}-\d{2})[ T_](\d{2}):(\d{2})(?::(\d{2}))?")  # heartbeat convention, local time of the collector
# COPY of _ZERO_WIDTH in graph.py and of the character class in redact.py (tests pin that all copies remove the same characters). The redaction
# REMOVES these characters before its patterns run, so a line made only of them is EMPTY to the redaction -- and must be empty here too when the
# context lines are counted.
_ZERO_WIDTH = re.compile(  # controls (not \n \r \t), zero-width, format, tag, variation-selector and filler characters
    "[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u00ad\u034f\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891\u08e2\u115f\u1160"
    "\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    "\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb\U000110bd\U000110cd\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0001\U000e0020-\U000e007f\U000e0100-\U000e01ef]")


def whole(text):
    """The text as it is, or TOO_LONG if it is longer than ROH_MAX. The one door for foreign text that leaves the collector (never a slice)."""
    return text if len(text) <= ROH_MAX else TOO_LONG


def read_head(path, maxbytes, root=None):
    """(text, whole): the first maxbytes of a file. whole=False: the file is longer, and the LAST line of the piece -- cut in the middle by the
    byte limit -- is DROPPED, so the text ends at a line end (`sk-` + 40 letters cut after 12 bytes is a stump no rule recognises). The caller
    must treat the end of a text that is not whole as missing context."""
    fd, _st = fsafe.open_regular(path, root)
    with os.fdopen(fd, "rb") as f:
        raw = f.read(maxbytes + 1)  # one byte more: the only way to know the file did not end exactly at the limit
    if len(raw) <= maxbytes:
        return raw.decode("utf-8", "replace"), True
    raw = raw[:maxbytes]
    return raw[:raw.rfind(b"\n") + 1].decode("utf-8", "replace"), False


def read_tail(path, maxbytes, root=None):
    """(text, whole): the LAST maxbytes of a file. whole=False: the file is longer, the first line of the piece is a fragment of the cut and is
    dropped -- and what stood before it is missing context for the first lines that are left."""
    fd, _st = fsafe.open_regular(path, root)
    with os.fdopen(fd, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - maxbytes))
        raw = f.read(maxbytes)
    if size > maxbytes:
        raw = raw.partition(b"\n")[2]
    return raw.decode("utf-8", "replace"), size <= maxbytes


def visible(line):
    """True if the line has a character the reader sees -- the line as the redaction sees it: zero-width / bidi characters removed, then blank
    (`str.strip()` keeps U+200B and U+FEFF, so such lines would count as the context of "Token:" and the window would end before them)."""
    return bool(_ZERO_WIDTH.sub("", line).strip())


def context_piece(lines, needed, start_missing, end_missing):
    """(piece, start): the piece the page needs to redact the lines `needed` (indices into `lines`) WITH their context, and the index in `lines`
    of its first line. The piece is ALL of `lines` -- the whole text as read under its cap -- so `start` is 0. This collector cannot redact; the
    page redacts the whole piece as ONE text and only then takes lines out. A window of CONTEXT lines around each shown line is not enough:
    which match covers a line can depend on text far before it (n "Token:" lines, then the value). `start_missing` / `end_missing`: text is
    missing before / after the piece (a cut file); the page hides lines within CONTEXT non-blank lines of such an end. A line over ROH_MAX is
    sent as None: the page cannot redact the piece whole and shows none of its lines."""
    piece = {"zeilen": [z if len(z) <= ROH_MAX else None for z in lines],
             "anfang_fehlt": bool(start_missing), "ende_fehlt": bool(end_missing)}
    return piece, 0


def minutes_since(t):
    """Minutes since epoch time t; None if t lies in the future by more than 5 min (clock skew: do not trust)."""
    m = (time.time() - t) / 60
    return int(m) if m >= -5 else None


def alive_age(text):
    """Age in minutes of the newest sane `ALIVE <date> <time>` line (local time), or None. Stamps from the far future are skipped. A stamp from
    the NEAR future (up to 5 min ahead: clock skew, a typo) has a NEGATIVE age. It must never hide a real heartbeat: the youngest age >= 0 wins;
    only if there is none, the negative one is reported (the caller can still see the stamp is off)."""
    best = None  # youngest age >= 0
    future = None  # smallest negative age, used only when there is no best
    for z in text.splitlines():
        m = ALIVE_RE.search(z)
        if not m:
            continue
        try:
            ts = time.mktime(time.strptime("%s %s:%s:%s" % (m.group(1), m.group(2), m.group(3), m.group(4) or "00"), "%Y-%m-%d %H:%M:%S"))
        except (ValueError, OverflowError):
            continue
        age = minutes_since(ts)
        if age is None:
            continue
        if age < 0:
            future = age if future is None else min(future, age)
        elif best is None or age < best:
            best = age
    return future if best is None else best


def read_task(state, name, folder, root=None):
    """One task folder -> one entry. A file that cannot be read (or a folder that is gone by now) marks THIS entry `unlesbar`.
    `root`: the folder the task folder must lie below (default: the task folder itself, then only its files are confined).

    No line of TASK.md / STATUS.md leaves this collector on its own: the title and the shown STATUS lines travel as a context piece plus the
    index of the line in it, and the page redacts each with its context before it takes the line out."""
    e = {"zustand": state, "name": name, "titel_kontext": None, "titel_i": None, "status_kontext": None, "status_i": [],
         "letzte_i": None, "alter_tage": None, "pause": False, "status_alter_min": None, "lebt_alter_min": None, "unlesbar": False}
    root = folder if root is None else root
    try:
        a = os.path.join(folder, "TASK.md")
        if fsafe.is_regular(a, root):
            text, read_whole = read_head(a, 8192, root)
            lines = text.split("\n")  # at \n only, like the page splits the redacted window (splitlines() also breaks at U+2028 ...)
            head = next((i for i, z in enumerate(lines) if z.startswith("#")), None)
            if head is not None:
                e["titel_kontext"], start = context_piece(lines, [head], False, not read_whole)
                e["titel_i"] = head - start
        s = os.path.join(folder, "STATUS.md")
        if fsafe.is_regular(s, root):
            e["status_alter_min"] = minutes_since(fsafe.lstat(s, root).st_mtime)  # first: the age is known even if the content is not
            raw, read_whole = read_tail(s, 65536, root)
            lines = raw.split("\n")
            shown = [i for i, z in enumerate(lines) if visible(z) and not z.startswith("#")]  # an invisible-only line is no line to show
            real = [i for i in shown if not ALIVE_RE.search(lines[i])]
            needed = sorted(set(shown[-STATUS_LINES:]) | set(real[-1:]))
            if needed:
                e["status_kontext"], start = context_piece(lines, needed, not read_whole, False)
                e["status_i"] = [i - start for i in shown[-STATUS_LINES:]]
                e["letzte_i"] = real[-1] - start if real else None
            e["lebt_alter_min"] = alive_age(raw)
        mt = max((st.st_mtime for _n, st in fsafe.scan(folder, root)), default=0)
        e["alter_tage"] = round((time.time() - mt) / 86400, 1) if mt else None
        e["pause"] = fsafe.is_regular(os.path.join(folder, "PAUSE.md"), root)
    except OSError:
        e["unlesbar"] = True
    return e


def read_tasks(root):
    base = os.path.join(root, "tasks")
    out = []
    for state in STATES:
        q = os.path.join(base, state)
        try:
            entries = fsafe.scan(q, root)
        except OSError:
            continue  # missing, or a link / a file in place of the state folder
        for name, st in entries:
            d = os.path.join(q, name)
            if name.startswith(".") or not stat.S_ISDIR(st.st_mode):  # hidden dirs are settings, not tasks; a link to a folder is no folder here
                continue
            out.append(read_task(state, name, d, root))
    return out


def read_countdown(root):
    """The text of boards/countdown.md, or None. A plain file only: a link could pull a foreign file into the page. Unreadable = not there."""
    path = os.path.join(root, "boards", "countdown.md")
    try:
        st = fsafe.lstat(path, root)
        if not stat.S_ISREG(st.st_mode):
            return None
        return {"pfad": "boards/countdown.md", "mtime": time.strftime("%F %H:%M", time.localtime(st.st_mtime)),
                "text": read_head(path, MAX_LIST_TEXT, root)[0]}  # whole lines only
    except OSError:
        return None


def clean(x):
    """Every string that leaves the collector is valid text. A lone surrogate (a JSON escape like \\ud800, or what Python makes of a file name
    that is not UTF-8) cannot be encoded: json.dumps would fail and take the whole collection with it. It becomes `?`."""
    if isinstance(x, str):
        return x.encode("utf-8", "replace").decode("utf-8")
    if isinstance(x, dict):
        return {clean(k): clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [clean(v) for v in x]
    return x


def part(name, read, empty, errors):
    """One part of the collection on its own: if it fails in a way nobody thought of, that part is empty and named in `errors` -- the other
    parts still arrive and the wall does not freeze."""
    try:
        return read()
    except Exception as e:
        errors.append("%s: %s" % (name, type(e).__name__))
        return empty


def collect(root):
    """Everything the wall needs from `root`, read once."""
    root = str(root)
    errors = []
    data = {"stand": time.strftime("%F %H:%M:%S"), "auftraege": part("auftraege", lambda: read_tasks(root), [], errors),
            "countdown": part("countdown", lambda: read_countdown(root), None, errors), "teilfehler": errors}
    return clean(data)

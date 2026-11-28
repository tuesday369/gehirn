# SPDX-License-Identifier: AGPL-3.0-or-later
"""The data of the coding window: /gehirn/work/<point id>.json (strand S-C). READ ONLY.

WHAT: `work_json(root, snap, point_id, redact)` returns the bytes of the JSON answer (shape: tests/fixtures/work.v1.json) for ONE task point of the
      snapshot: the steps of its event stream (gehirn.events), the last change as a parsed unified diff (`CHANGES.diff`), and the six gate
      states T1..T6 with the strength of their proof. None = this id is no task point of the snapshot (the server answers 404).
WHY SO: * The point id comes from the snapshot; the folder is DERIVED from the snapshot (state + name, both checked), never taken from the visitor.
        * Every file is opened below `root` with gehirn.fsafe (a link anywhere in the path is refused, a FIFO does not hang, a huge file is read
          only up to its cap). A refused or missing file means "nothing", never an error page that names the path.
        * The diff is redacted WHOLE first (a secret may span two lines: `Password:` on one, the value on the next), then parsed, then each line is
          cut. A cut before the redaction leaves a stump of a secret that no rule recognises any more.
        * A diff over DIFF_MAX bytes is withheld as a whole, never shown in part.
        * A gate belongs to a task only by the EXACT branch name `build/<task name>` (`alder` is not `alder-main`); otherwise: no gate ring.
USAGE:  not a command; called by the server behind the login.
PITFALLS: the answer holds foreign text only after `redact`; `<`, `>` and `&` are escaped in the JSON so the bytes are safe even inside HTML.
          The proof of a gate is `proven` only when the gate file says that a red probe was seen; `reported` when it says "not shown"; else `unknown`
          (also for every gate line of the event stream: it has no red probe field). The proof is never guessed from a green result.
          The levels, their red-probe words, symbols and labels are NOT written here: they come from docs/evidence/proof-levels.v1.json (the one table, GH9;
          copies elsewhere are compared with `proof_levels_sha256()`). A missing or malformed table stops the import.
"""
import hashlib
import json
import os
import re

from . import fsafe
from .boards import ID_RE
from .collect import NAME_RE
from .collect_wall import STATES
from .events import COUNT_MAX, GATES, RESULTS_GATE, TEXT_MAX, read_events
from .graph import LINE_MAX, alive_state, collector_time, redact_then_truncate
from .redact import TABLE_HIDDEN

EVENTS_FILE = "events.jsonl"
DIFF_FILE = "CHANGES.diff"
GATES_DIR = "gates"
DIFF_MAX = 64 * 1024  # bytes: a bigger CHANGES.diff is withheld whole
GATE_FILE_MAX = 64 * 1024
WORK_MAX = 384 * 1024  # bytes of the answer; over it the steps are halved (newest kept), then the diff is dropped
DIFF_FILES_MAX = 60
DIFF_HUNKS_MAX = 300  # hunks kept over all files (a diff of 64 KiB can hold thousands of tiny ones)
DIFF_LINES_MAX = 1500  # diff lines kept for display over all files (counts of added/removed lines are exact regardless)
DIFF_LINE_SHOW = 240  # characters of one diff line on the page
PATH_SHOW = 160
NAME_SHOW = 100
HUNK_RE = re.compile(r"@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@")
GIT_HEADER_RE = re.compile(r"diff --git a/(.+) b/(.+)")
IGNORED_HEADERS = ("index ", "new file mode", "deleted file mode", "old mode", "new mode", "similarity index", "dissimilarity index", "rename from",
                   "rename to", "copy from", "copy to")


def _clip(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


# ---------------------------------------------------------------- the diff
def parse_diff(text, redact):
    """-> {"cut": bool, "unrecognised_lines": int, "files": [{"path", "hunks": [{"old": [start, count], "new": [start, count],
    "lines": [[sign, text], ...]}], "binary"?}]} and the list of {"path", "add", "del"}. `text` is the raw diff (str, at most DIFF_MAX bytes)."""
    raw_lines = text.split("\n")
    if raw_lines[-1] == "":
        raw_lines.pop()  # the newline that ends the last line is no empty context line
    lines = [(l[:1] if l[:1] in "+- " else "") + "(too long)" if len(l) > LINE_MAX else l for l in raw_lines]  # a long line is replaced WHOLE
    signs = [l[:1] for l in lines]
    lines = redact("\n".join(lines)).split("\n")  # the whole text, so that a secret spanning two lines is seen
    if len(lines) == len(signs):  # a table that may hold a secret is replaced line by line: the sign (+, -, space) was no secret, it keeps the line a body line
        lines = [sg + l if l == TABLE_HIDDEN and sg in ("+", "-", " ") else l for sg, l in zip(signs, lines)]
    files, current, hunk = [], None, None
    old_left = new_left = unrecognised = kept = hunks_kept = 0
    cut = False

    def start_file(path):
        nonlocal current, hunk
        current = {"path": _clip(" ".join(path.split()), PATH_SHOW), "add": 0, "del": 0, "hunks": [], "binary": False, "_old": False}
        files.append(current)
        hunk = None
    for line in lines:
        if line.endswith("\r"):
            line = line[:-1]
        if hunk is not None and (old_left > 0 or new_left > 0):
            sign = " " if line == "" else line[:1]
            if sign == " " and old_left > 0 and new_left > 0:
                old_left -= 1
                new_left -= 1
            elif sign == "-" and old_left > 0:
                old_left -= 1
                current["del"] += 1
            elif sign == "+" and new_left > 0:
                new_left -= 1
                current["add"] += 1
            elif sign == "\\":  # "\ No newline at end of file"
                continue
            else:
                hunk = None  # the counts promised more than the file holds: the hunk is over, this line is read as a header
            if hunk is not None:
                if kept < DIFF_LINES_MAX:
                    hunk["lines"].append([sign, _clip(line[1:], DIFF_LINE_SHOW)])
                    kept += 1
                else:
                    cut = True
                continue
        hunk = None
        if not line.strip() or line.startswith("\\"):  # blank, or "\ No newline at end of file" after the last counted line
            continue
        m = GIT_HEADER_RE.fullmatch(line)
        if m:
            start_file(m.group(2))
        elif line.startswith("--- "):
            if current is None or current["hunks"] or current["_old"]:
                start_file(re.sub(r"^[ab]/", "", line[4:].split("\t")[0]))
            current["_old"] = True
        elif line.startswith("+++ "):
            if current is None:
                start_file("?")
            new = re.sub(r"^[ab]/", "", line[4:].split("\t")[0])
            if new != "/dev/null" and new.strip():
                current["path"] = _clip(" ".join(new.split()), PATH_SHOW)
        elif line.startswith("@@ "):
            h = HUNK_RE.match(line)
            if h is None:
                unrecognised += 1
                continue
            if current is None:
                start_file("?")
            old_n = 1 if h.group(2) is None else int(h.group(2))
            new_n = 1 if h.group(4) is None else int(h.group(4))
            hunk = {"old": [int(h.group(1)), old_n], "new": [int(h.group(3)), new_n], "lines": []}
            old_left, new_left = old_n, new_n
            if hunks_kept < DIFF_HUNKS_MAX:
                current["hunks"].append(hunk)
                hunks_kept += 1
            else:
                cut = True  # counted (add / del), read, not kept
        elif line.startswith(("Binary files ", "GIT binary patch")):
            if current is not None:
                current["binary"] = True
        elif line.startswith(IGNORED_HEADERS):
            continue
        else:
            unrecognised += 1
    summary = [{"path": f["path"], "add": f["add"], "del": f["del"]} for f in files[:DIFF_FILES_MAX]]
    shown = []
    for f in files[:DIFF_FILES_MAX]:
        entry = {"path": f["path"], "hunks": f["hunks"]}
        if f["binary"]:
            entry["binary"] = True
        shown.append(entry)
    return {"cut": cut or len(files) > DIFF_FILES_MAX, "unrecognised_lines": unrecognised, "files": shown}, summary


def read_diff(folder, root, redact):
    """(diff dict, file summary) of CHANGES.diff, or (None, []) when there is no readable one. Over DIFF_MAX bytes: withheld whole (cut)."""
    try:
        raw, _st = fsafe.read_raw(os.path.join(folder, DIFF_FILE), DIFF_MAX, root)
    except (OSError, ValueError):
        return None, []
    if len(raw) > DIFF_MAX:
        return {"cut": True, "unrecognised_lines": 0, "files": []}, []
    return parse_diff(raw.decode("utf-8", "replace"), redact)


# ---------------------------------------------------------------- the gates
PROOF_LEVELS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "evidence", "proof-levels.v1.json")
PROOF_LEVELS_MAX = 16 * 1024  # bytes: the table is small; a bigger file is no table


def _norm_word(word):
    return " ".join(word.lower().replace("-", " ").split())


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key %r" % key)
        out[key] = value
    return out


def load_proof_levels(path=PROOF_LEVELS_FILE):
    """The table of proof strengths from `path` (docs/evidence/proof-levels.v1.json, the ONE source of the levels): {"default": code, "codes": [code, ...],
    "words": {normalised red-probe word: code}, "levels": [level dict, ...]}. Raises ValueError for any file that is not a well-formed table."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(PROOF_LEVELS_MAX + 1)
        if len(raw) > PROOF_LEVELS_MAX:
            raise ValueError("table too big")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (OSError, UnicodeDecodeError, RecursionError) as exc:
        raise ValueError("proof levels unreadable: %s" % exc.__class__.__name__)
    if not isinstance(data, dict) or data.get("schema") != 1 or data.get("id") != "proof-levels" or not isinstance(data.get("levels"), list) or not data["levels"]:
        raise ValueError("proof levels: not a schema 1 table")
    codes, ranks, symbols, words = [], set(), set(), {}
    for level in data["levels"]:
        if not isinstance(level, dict):
            raise ValueError("proof levels: a level is no object")
        code, rank, symbol, probes, label = level.get("code"), level.get("rank"), level.get("symbol"), level.get("red_probe"), level.get("label")
        if not isinstance(code, str) or not code or code in codes:
            raise ValueError("proof levels: bad or duplicate code")
        if not isinstance(rank, int) or isinstance(rank, bool) or rank in ranks:
            raise ValueError("proof levels: bad or duplicate rank")
        if not isinstance(symbol, str) or not symbol or symbol in symbols:
            raise ValueError("proof levels: bad or duplicate symbol")
        if not isinstance(label, dict) or sorted(label) != ["de", "en"] or not all(isinstance(v, str) and v for v in label.values()):
            raise ValueError("proof levels: label needs de and en")
        if not isinstance(probes, list):
            raise ValueError("proof levels: red_probe is no list")
        for word in probes:
            if not isinstance(word, str) or not word or word != _norm_word(word) or word in words:
                raise ValueError("proof levels: red-probe word not normalised or in two levels")
            words[word] = code
        codes.append(code)
        ranks.add(rank)
        symbols.add(symbol)
    if data.get("default") not in codes:
        raise ValueError("proof levels: default is no level")
    return {"default": data["default"], "codes": codes, "words": words, "levels": data["levels"]}


# Raises at import of this module, so the strength of a proof is never guessed. server.py imports this module only inside the work route: a server with
# no table still starts and `doctor` stays at exit 0; only /gehirn/work/ answers 500.
PROOF_LEVELS = load_proof_levels()


def proof_levels_sha256(path=PROOF_LEVELS_FILE):
    """sha256 (hex) of the table file; copies in other repos are compared against this."""
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read(PROOF_LEVELS_MAX + 1)).hexdigest()


def proof_of(red_probe, levels=None):
    """The strength of a proof from the words of a gate file, by the table: `proven` = a red probe was seen, `reported` = it was not shown, else the default
    (`unknown`). Only the exact words of the table count: "seen nothing" or "seen-not" is no red probe (review S-C-SEC A1)."""
    table = levels or PROOF_LEVELS
    if not isinstance(red_probe, str):
        return table["default"]
    return table["words"].get(_norm_word(red_probe), table["default"])


def gate_item(gate, result="unknown", count=None, proof="unknown"):
    return {"gate": gate, "result": result, "count": count, "proof": proof}


def read_gate_file(root, name, redact):
    """{gate: item} from gates/gates-build-<name>.json, only when the file's `branch` is EXACTLY `build/<name>`; else {} (no gate ring)."""
    text = fsafe.read_text(os.path.join(root, GATES_DIR, "gates-build-%s.json" % name), GATE_FILE_MAX, root)
    if text is None:
        return {}
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    if not isinstance(data, dict) or data.get("branch") != "build/" + name or not isinstance(data.get("gates"), list):
        return {}
    out = {}
    for g in data["gates"][:2 * len(GATES)]:
        if not isinstance(g, dict) or g.get("id") not in GATES or g["id"] in out or g.get("result") not in RESULTS_GATE:
            continue
        count = g.get("count")
        count = " ".join(redact_then_truncate(count, COUNT_MAX, redact, "…").split()) if isinstance(count, str) and count else None
        out[g["id"]] = gate_item(g["id"], g["result"], count, proof_of(g.get("red_probe")) if g["result"] != "unknown" else "unknown")
    return out


def merge_gates(name, from_file, from_stream):
    """The six gates, or None when neither a file of this exact branch nor a gate line of the stream exists. A known result of the file wins
    (only the file can carry a red probe); then the stream (the result as claimed, the proof `unknown`: a gate line has no red probe field); else unknown."""
    if not from_file and not from_stream:
        return None
    items = []
    for gate in GATES:
        f, s = from_file.get(gate), from_stream.get(gate)
        if f is not None and f["result"] != "unknown":
            items.append(f)
        elif s is not None and s["result"] != "unknown":
            items.append(gate_item(gate, s["result"], s["count"]))
        else:
            items.append(gate_item(gate))
    return {"branch": "build/" + name if from_file else None, "items": items}


# ---------------------------------------------------------------- the answer
def task_of(root, snap, point_id):
    """(point, state, name, folder) for a TASK point of the snapshot, else None. The folder is derived from the snapshot, never from `point_id`."""
    if not isinstance(point_id, str) or not ID_RE.fullmatch(point_id):
        return None
    p = (snap.get("punkte") or {}).get(point_id)
    if not isinstance(p, dict) or p.get("sorte") != "a":
        return None
    state, name = p.get("zustand"), p.get("name")
    if state not in STATES or not isinstance(name, str) or not NAME_RE.fullmatch(name):
        return None
    return p, state, name, os.path.join(root, "tasks", state, name)


def dump(answer):
    """ASCII bytes with <, > and & escaped, like the graph data: the answer is safe in any context."""
    raw = json.dumps(answer, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026").encode("ascii")


def work_json(root, snap, point_id, redact):
    """Bytes of the work answer for this point id, or None when it is no task point of the snapshot."""
    found = task_of(root, snap, point_id)
    if found is None:
        return None
    p, state, name, folder = found
    now = collector_time(snap.get("stand"))
    stream = read_events(os.path.join(folder, EVENTS_FILE), root, redact, now)
    diff, files = read_diff(folder, root, redact)
    age = p.get("lebt_alter_min")
    stand = (snap.get("stand") or "").replace(" ", "T") if now is not None else None
    s = stream or {"steps": [], "steps_cut": False, "unrecognised": 0, "too_long": 0, "future": 0, "agent": None, "observed": [], "not_observed": ["tool", "commit", "test"],
                   "gates": {}}
    answer = {"v": 1, "id": point_id, "name": redact_then_truncate(name, NAME_SHOW, redact, "…"), "agent": s["agent"], "l": alive_state(age),
              "la": age if isinstance(age, int) and not isinstance(age, bool) and age >= 0 else None, "stand": stand,
              "observed": s["observed"], "not_observed": s["not_observed"], "steps": s["steps"], "steps_unrecognised": s["unrecognised"],
              "steps_too_long": s["too_long"], "steps_future": s["future"], "steps_cut": s["steps_cut"], "files": files,
              "diff": diff, "gates": merge_gates(name, read_gate_file(root, name, redact), {g: gate_item(g, v["result"], v["count"]) for g, v in s["gates"].items()}),
              "has_stream": stream is not None}
    body = dump(answer)
    if len(body) >= WORK_MAX:
        cut = {"cut": True, "unrecognised_lines": 0, "files": []}
        # the steps first, measured WITHOUT the diff: an astral character escapes to 12 bytes, so 200 steps alone can pass the cap (review S-C-SEC A2);
        # keep the newer half until they fit, so gates and diff never vanish because of the steps
        while answer["steps"] and len(dump(dict(answer, diff=cut, files=[]))) >= WORK_MAX:
            answer["steps"], answer["steps_cut"] = answer["steps"][(len(answer["steps"]) + 1) // 2:], True
        body = dump(answer)
    if len(body) >= WORK_MAX:  # then the diff is what is big
        answer["diff"], answer["files"] = {"cut": True, "unrecognised_lines": 0, "files": []}, []
        body = dump(answer)
    return body if len(body) < WORK_MAX else None

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Collector of the graph: reads the root folder once and returns plain data. READ ONLY.

WHAT: collects, in one pass, everything the graph needs from `root` (see LAYOUT):
  1. centre and rules  RULES.md and rules/*.md
  2. plans             plans/PLAN-*.md (name, mtime, size, the first MAX_TEXT bytes) and the short links next to them; a plan whose first
                       WITHHELD_LINES lines hold `Visibility: withheld` is left out completely (no point, no line, no count)
  2b. inputs           inputs/<plan stem>/suggestion-*.md and braindump-*.md: only the NAMES are counted, no file is ever opened
  3. tasks             tasks/<state>/<name>/ for the states in STATES: TASK.md (first MAX_TEXT bytes) and the END of STATUS.md
                       (MAX_STATUS bytes, where the newest heartbeat line is)
  4. repos             git folders under repos/ (branches, worktrees, current commit), read as plain files, without a git process
  5. boards            boards/today.md, boards/countdown.md, boards/needs-you.md and the last stand line of boards/log.md
  `graph.build` turns this into points and lines; nothing is computed here that needs a decision.
WHY SO: an ALLOW list of sources (named folders and name patterns), never "everything under root".
  * Read only: no file is written and no process is started. Every path is a constant joined to `root`, or comes from a listing of such a
    folder, and is opened through `fsafe`: component by component below `root`, with O_NOFOLLOW at EVERY step. So a layout folder that is a link
    (`root/plans -> /elsewhere`), a link in the middle of a path and a link swapped in between a listing and a read are refused, not followed; a path
    that is not below `root` is never opened. Files are opened with O_NONBLOCK, so a FIFO cannot hang the run.
  * The only links that are looked at are plan short links (never followed): their text must name a PLAN-*.md in the plans folder itself.
  * Texts travel whole (up to the caps) because the page shows a file ONLY from the snapshot it holds in memory, looked up by point id.
  * Each part is collected on its own: a part that fails is empty and named in `teilfehler`.
USAGE: `collect(root)` returns {"stand", "mitte", "regeln", "plaene", "kurzlinks", "eingaenge", "auftraege", "repos", "tafeln", "teilfehler"}.
PITFALLS: everything returned is foreign text: the page redacts and escapes it. A plan longer than MAX_TEXT is cut (`gekuerzt`): mentions past the
  cut give no line. A `.git` file that points outside `root` is not followed; such a repo is left out. A link is refused even when it points to another
  place INSIDE `root` (one rule, no exceptions), except the plan short links above.
"""
import os
import re
import stat
import time

from .collect_wall import STATES, clean, part
from .fsafe import contains, is_folder, is_regular, read_head, read_tail, read_text, readlink, regular_files, scan

LAYOUT = {  # logical name -> path relative to root (docs/METHOD.md describes the same layout)
    "centre": "RULES.md",
    "rules": "rules",
    "plans": "plans",
    "inputs": "inputs",
    "tasks": "tasks",
    "repos": "repos",
    "today": "boards/today.md",
    "countdown": "boards/countdown.md",
    "needs_you": "boards/needs-you.md",
    "log": "boards/log.md",
    "topics": "topics.txt",  # read by the server, not here
}
TASK_FILE, STATUS_FILE, PAUSE_FILE = "TASK.md", "STATUS.md", "PAUSE.md"
PLAN_RE = re.compile(r"PLAN-[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.md", re.ASCII)
SHORT_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,30}\.md", re.ASCII)  # the name of a short link next to the plans (plans/al.md -> PLAN-alpha.md)
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", re.ASCII)  # a task or repo folder name
RULE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,60}\.md", re.ASCII)
STAND_RE = re.compile(r"- \d{4}-\d{2}-\d{2} \d{2}:\d{2}")  # a stand line of boards/log.md ("- 2026-10-09 14:39 text")
COMMIT_RE = re.compile(r"[0-9a-f]{7,64}", re.ASCII)
INPUT_RE = re.compile(r"(suggestion|braindump)-[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.md", re.ASCII)  # a file name that counts as one input
WITHHELD_RE = re.compile(r"Visibility:[ \t]*withheld[ \t]*", re.IGNORECASE)
WITHHELD_LINES = 20  # the marker must stand in the first lines of the plan
MAX_INPUT_FILES = 10000  # names counted per plan folder
MAX_TEXT = 64 * 1024
MAX_STATUS = 8 * 1024
MAX_BOARD = 16 * 1024
MAX_LOG_END = 32 * 1024
MAX_PLANS = 2000
MAX_TASKS = 5000
MAX_GIT_SMALL = 4096  # .git file, HEAD, one ref file: a line
MAX_GIT_PACKED = 4 * 1024 * 1024  # packed-refs


def short_commit(text):
    """The first 8 characters of a commit id, or None. ONLY a text that is a commit id (hex) is taken: a cut of any other text would come before
    the redaction and could leave a stump of a secret (a ref file is foreign text)."""
    t = (text or "").strip()
    return t[:8] if COMMIT_RE.fullmatch(t) else None


def time_text(st):
    return time.strftime("%F %H:%M", time.localtime(st.st_mtime))


def _file(path, root, maxbytes=MAX_TEXT):
    try:
        text, st, cut = read_head(path, maxbytes, root)
    except FileNotFoundError:
        return None
    return {"text": text, "mtime": st.st_mtime, "gekuerzt": cut}


def read_centre(root):
    return _file(os.path.join(root, LAYOUT["centre"]), root)


def read_rules(root):
    out = []
    folder = os.path.join(root, LAYOUT["rules"])
    try:
        entries = scan(folder, root)
    except OSError:
        return out  # missing, or a link / a file in place of the folder: nothing is read
    for name, _st in entries:
        if not RULE_RE.fullmatch(name):
            continue
        try:
            d = _file(os.path.join(folder, name), root)
        except OSError:
            continue  # a link or a folder named like a rule is not a rule
        if d is not None:
            out.append(dict(d, name=name))
    return out


def is_withheld(text):
    """True when one of the first WITHHELD_LINES lines of a plan text is `Visibility: withheld`. Such a plan does not exist for the viewer."""
    return any(WITHHELD_RE.fullmatch(line.strip()) for line in (text or "").split("\n")[:WITHHELD_LINES])


def read_plans(root):
    out = []
    folder = os.path.join(root, LAYOUT["plans"])
    try:
        entries = scan(folder, root)
    except OSError:
        return out
    for name, _st in entries:
        if not PLAN_RE.fullmatch(name) or len(out) >= MAX_PLANS:
            continue
        try:
            text, st, cut = read_head(os.path.join(folder, name), MAX_TEXT, root)  # a link named PLAN-x.md is refused here (O_NOFOLLOW)
        except OSError:
            continue
        if is_withheld(text):
            continue  # not a point, not a line, not counted
        out.append({"name": name, "mtime": time_text(st), "bytes": st.st_size, "text": text, "gekuerzt": cut})
    return out


def read_inputs(root):
    """{plan stem: {"suggestions": n, "braindumps": m}} from the NAMES in inputs/<stem>/. A file is counted by its name and its type (a regular
    file); it is never opened, so its content cannot reach the snapshot. A folder or link in place of an input counts as nothing."""
    out = {}
    base = os.path.join(root, LAYOUT["inputs"])
    try:
        stems = scan(base, root)
    except OSError:
        return out
    for stem, st in stems:
        if not NAME_RE.fullmatch(stem) or not stat.S_ISDIR(st.st_mode) or len(out) >= MAX_PLANS:
            continue
        try:
            names = scan(os.path.join(base, stem), root)
        except OSError:
            continue
        counts = {"suggestions": 0, "braindumps": 0}
        for name, entry in names[:MAX_INPUT_FILES]:
            m = INPUT_RE.fullmatch(name)
            if m and stat.S_ISREG(entry.st_mode):
                counts["suggestions" if m.group(1) == "suggestion" else "braindumps"] += 1
        out[stem] = counts
    return out


def read_shortlinks(root):
    """{short name: plan name} for every link plans/<x>.md that points (directly, inside the plans folder) at a regular PLAN-*.md."""
    out = {}
    folder = os.path.normpath(os.path.join(root, LAYOUT["plans"]))
    try:
        entries = scan(folder, root)
    except OSError:
        return out
    for name, st in entries:
        if not SHORT_RE.fullmatch(name) or PLAN_RE.fullmatch(name) or not stat.S_ISLNK(st.st_mode):
            continue
        try:
            target = os.path.normpath(os.path.join(folder, readlink(os.path.join(folder, name), root)))
        except OSError:
            continue
        if os.path.dirname(target) != folder or not PLAN_RE.fullmatch(os.path.basename(target)):
            continue  # a short link to anything else is not a plan and not followed
        if is_regular(target, root):  # the target itself must be a regular file, not a link again
            out[name] = os.path.basename(target)
    return out


def read_task(state, name, folder, root):
    e = {"zustand": state, "name": name, "auftrag": None, "auftrag_mtime": None, "auftrag_gekuerzt": False,
         "status": None, "status_mtime": None, "status_gekuerzt": False, "unlesbar": False, "pause": False}
    for file, read in ((TASK_FILE, lambda p: read_head(p, MAX_TEXT, root)), (STATUS_FILE, lambda p: read_tail(p, MAX_STATUS, root))):
        path = os.path.join(folder, file)
        try:
            text, st, cut = read(path)
        except FileNotFoundError:
            continue
        except OSError:
            e["unlesbar"] = True  # a link, a folder or an unreadable file in place of TASK.md / STATUS.md: named, never followed
            continue
        if file == TASK_FILE:
            e["auftrag"], e["auftrag_mtime"], e["auftrag_gekuerzt"] = text, time_text(st), cut
        else:
            e["status"], e["status_mtime"], e["status_gekuerzt"] = text, time_text(st), cut
    e["pause"] = is_regular(os.path.join(folder, PAUSE_FILE), root)  # only the flag; the countdown board names it
    return e


def read_tasks(root):
    out, omitted = [], 0
    base = os.path.join(root, LAYOUT["tasks"])
    for state in STATES:
        q = os.path.join(base, state)
        try:
            entries = scan(q, root)
        except OSError:
            continue  # missing, or a link / a file in place of the state folder
        for name, st in entries:
            d = os.path.join(q, name)
            if name.startswith(".") or not stat.S_ISDIR(st.st_mode):  # hidden folders are settings; a link to a folder is not followed
                continue
            if not NAME_RE.fullmatch(name) or len(out) >= MAX_TASKS:
                omitted += 1  # a name outside the pattern is counted, so the page can say "N not shown"
                continue
            out.append(read_task(state, name, d, root))
    return {"liste": out, "ausgelassen": omitted}


def read_card(root):
    """boards/today.md: a regular file. Its date is the date of its last change. Anything else: None."""
    path = os.path.join(root, LAYOUT["today"])
    try:
        text, st, cut = read_head(path, MAX_BOARD, root)
    except OSError:
        return None
    return {"ziel": os.path.basename(path), "datum": time.strftime("%F", time.localtime(st.st_mtime)), "mtime": time_text(st), "text": text,
            "gekuerzt": cut}


def read_board(root, key, maxbytes):
    path = os.path.join(root, LAYOUT[key])
    try:
        text, st, cut = read_head(path, maxbytes, root)
    except OSError:
        return None
    return {"pfad": LAYOUT[key], "mtime": time_text(st), "text": text, "gekuerzt": cut}


def read_log(root):
    """The LAST stand line of boards/log.md (`zeile`), the file's mtime, and the read WINDOW (at most MAX_LOG_END) under `text`.

    The window travels with the line because the page must redact the context (a table header above the stand line makes its cells secret)
    BEFORE it cuts; only the display is limited to the last stand line."""
    try:
        text, st, cut = read_tail(os.path.join(root, LAYOUT["log"]), MAX_LOG_END, root)
    except OSError:
        return None
    lines = [z for z in text.splitlines() if STAND_RE.match(z)]
    # The page must redact the WINDOW and only THEN take the line. So the window travels with the line: `stand_i` = index of the last stand line in
    # `text.split("\n")` (the split the page uses), -1 when there is none.
    parts = text.split("\n")
    stand_i = max((i for i, z in enumerate(parts) if STAND_RE.match(z)), default=-1)
    return {"pfad": LAYOUT["log"], "mtime": time_text(st), "zeile": lines[-1] if lines else "", "text": text, "stand_i": stand_i,
            "gekuerzt": bool(cut)}  # WHOLE (at most the window): graph/boards redact and then cut


def read_boards(root):
    return {"karte": read_card(root), "countdown": read_board(root, "countdown", MAX_TEXT), "braucht": read_board(root, "needs_you", MAX_BOARD),
            "log": read_log(root)}


# ---------------------------------------------------------------- repos (plain files, no git process)
def git_branches(git_dir, root):
    """All local branches, from refs/heads and packed-refs."""
    heads = os.path.join(git_dir, "refs", "heads")
    try:
        branches = regular_files(heads, root)  # a link in refs/ is not followed: its branches are not counted
    except OSError:
        branches = []
    packed = read_text(os.path.join(git_dir, "packed-refs"), MAX_GIT_PACKED, root)
    for line in (packed or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and not line.startswith("^"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].startswith("refs/heads/"):
                b = parts[1][len("refs/heads/"):]
                if b not in branches:
                    branches.append(b)
    return sorted(set(branches))


def worktree_count(git_dir, root, bare=False):
    """Active worktrees of the repository (the main checkout counts, a bare repository has none of its own)."""
    count = 0 if bare else 1
    try:
        count += len([n for n, st in scan(os.path.join(git_dir, "worktrees"), root) if not n.startswith(".") and stat.S_ISDIR(st.st_mode)])
    except OSError:
        pass
    return count


def git_info(root, path):
    """{"bare", "branch", "commit", "branches", "worktrees"} of a git folder, or None when it is no git folder or points outside `root`."""
    bare = False
    if is_folder(os.path.join(path, "objects"), root) and is_regular(os.path.join(path, "HEAD"), root):
        bare, git_dir = True, path
    elif is_folder(os.path.join(path, ".git"), root):
        git_dir = os.path.join(path, ".git")
    else:
        line = (read_text(os.path.join(path, ".git"), MAX_GIT_SMALL, root) or "").strip()
        if not line.startswith("gitdir:"):
            return None
        gd = line.split("gitdir:", 1)[1].strip()
        git_dir = gd if os.path.isabs(gd) else os.path.normpath(os.path.join(path, gd))
    if not contains(root, git_dir):
        return None  # never follow a pointer out of the root folder
    branches = git_branches(git_dir, root)
    branch, commit = None, None
    head = read_text(os.path.join(git_dir, "HEAD"), MAX_GIT_SMALL, root)
    if head is not None:
        head = head.strip()
        if head.startswith("ref:"):
            ref = head.split("ref:", 1)[1].strip()
            branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
            ref_text = read_text(os.path.join(git_dir, ref), MAX_GIT_SMALL, root)  # a ref that leads out of the root is not read (None)
            if ref_text is not None:
                commit = short_commit(ref_text)
            else:
                for l in (read_text(os.path.join(git_dir, "packed-refs"), MAX_GIT_PACKED, root) or "").splitlines():
                    parts = l.split()
                    # the NAME must be the whole ref (`ref in l` would find `refs/heads/main-old` for `refs/heads/main`)
                    if len(parts) == 2 and not l.startswith(("#", "^")) and parts[1] == ref:
                        commit = short_commit(parts[0])
                        break
        else:
            commit = short_commit(head)
    if branch and branch not in branches and branches:
        branch = next((b for b in ("main", "master") if b in branches), branches[0])
        if not commit:
            ref_text = read_text(os.path.join(git_dir, "refs", "heads", branch), MAX_GIT_SMALL, root)
            if ref_text is not None:
                commit = short_commit(ref_text)
    return {"bare": bare, "branch": branch, "commit": commit, "branches": branches, "worktrees": worktree_count(git_dir, root, bare)}


def read_repos(root):
    """One entry per git folder directly under repos/ (sorted by name): {"name", "worktrees", "zweige", "commit"}."""
    out = []
    folder = os.path.join(root, LAYOUT["repos"])
    try:
        entries = scan(folder, root)
    except OSError:
        return out
    for name, st in entries:
        path = os.path.join(folder, name)
        if name.startswith(".") or not NAME_RE.fullmatch(name) or not stat.S_ISDIR(st.st_mode):
            continue
        info = git_info(root, path)
        if info is None:
            continue
        out.append({"name": name, "worktrees": info["worktrees"], "zweige": len(info["branches"]), "commit": info["commit"]})
    return out


def collect(root):
    """Everything the graph needs from `root`, read once. The shape is the input of `graph.build`."""
    root = os.path.abspath(str(root))
    errors = []
    data = {"stand": time.strftime("%F %H:%M:%S"),
            "mitte": part("mitte", lambda: read_centre(root), None, errors),
            "regeln": part("regeln", lambda: read_rules(root), [], errors),
            "plaene": part("plaene", lambda: read_plans(root), [], errors),
            "kurzlinks": part("kurzlinks", lambda: read_shortlinks(root), {}, errors),
            "eingaenge": part("eingaenge", lambda: read_inputs(root), {}, errors),
            "auftraege": part("auftraege", lambda: read_tasks(root), {"liste": [], "ausgelassen": 0}, errors),
            "repos": part("repos", lambda: read_repos(root), [], errors),
            "tafeln": part("tafeln", lambda: read_boards(root), {}, errors),
            "teilfehler": errors}
    return clean(data)

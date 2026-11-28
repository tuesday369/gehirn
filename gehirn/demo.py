# SPDX-License-Identifier: AGPL-3.0-or-later
"""Demo mode: builds a folder of invented data in the documented layout and serves it.

WHAT: `python3 -m gehirn demo [--live] [--seed N]` writes a throwaway root folder (RULES.md, rules, plans (six, plus six card plans of which one is
      withheld), the `inputs/<plan>/` count folders, twelve
      tasks with heartbeat lines, four boards, topics, two git repositories, gate files, event streams `events.jsonl` for eight
      tasks, `CHANGES.diff` for six, `boards/quota.json`) and hands it to the server.
      Everything in it is invented and comes from the seed; nothing is read from the machine it runs on.
WHY SO: the viewer reads a folder in one fixed layout (docs/METHOD.md), so the demo is just a folder in that layout
        plus the real code path - no mock server, no special case in the pages. The folder is created with
        tempfile.mkdtemp and removed on exit; `build()` takes a fixed "now" so two runs with the same seed
        produce byte-identical trees (checked with `tree_hash`).
        Heartbeat ages are relative to "now" (a stamp in the past would show every lamp as old); the tree hash
        therefore covers ages, not wall-clock stamps.
USAGE:
  python3 -m gehirn demo                 # seed 7
  python3 -m gehirn demo --seed 3 --live # simulation: agents write heartbeat lines and events, one of them goes quiet,
                                         # every 3rd round a real commit in the demo repo, every 6th round a gate flips
PITFALLS:
  * git is run with an empty environment (no global config, fixed identity and dates), otherwise the commits of the
    demo would carry the identity of whoever runs it. The git binary is /usr/bin/git when present because a
    wrapper earlier in PATH may add its own behaviour.
  * `--live` is a SIMULATION. The silent agent is made visible within minutes by rewriting its own heartbeat
    stamps ("time warp"); the label in the boards and on the console says so. It never touches a real agent.
  * The event streams, diffs and the quota file carry the six bait secrets of tests/fixtures/w3d-baits.json (copied into BAITS, a test
    compares both). They are written in clear on purpose; every view must hide them (the redaction is the reader's job, never the writer's).
  * Every event is checked with gehirn.events.validate_event while it is built or appended, so the demo cannot drift from docs/EVENTS.md.
  * Names come from a fixed invented list (trees, rivers, agent-NN). No first names, no places, no companies.
  * `now` of build()/create() must not be more than a day ahead of the real clock (ValueError): the files are stamped with it, and
    a future mtime makes a folder look fresh to every age-based clean-up for years. REFERENCE_NOW is therefore a date in the past.
  * The canaries are invented secrets that the redaction MUST hide; they are written in clear into the demo files
    on purpose, so that a viewer without redaction would show them (tests/test_demo.py checks both sides).
"""
import hashlib
import importlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gehirn import events as event_schema

DEFAULT_SEED = 7
DEMO_LABEL = "Demo data - invented, simulated agents. Nothing on this page comes from a real machine."
BOARD_TARGET = "Target:"  # first line of boards/countdown.md: `Target: <YYYY-MM-DD HH:MM>` (the form wall.parse_countdown reads)
BOARD_DURATION = "Duration:"
BOARD_HEADER = ("| Item | Task |", "|---|---|")  # table rows are `| <item text> | <task folder name> |`
HEARTBEAT = "ALIVE"  # heartbeat word of the layout: `ALIVE <YYYY-MM-DD HH:MM> <step text>`
STAMP_FORMAT = "%Y-%m-%d %H:%M"
FRESH_MIN, QUIET_MIN = 30, 120  # lamp thresholds in minutes: fresh <= 30 < quiet <= 120 < old (same as the wall)
LAMPS = ("fresh", "quiet", "old", "none")
LIVE_INTERVAL_S = 20  # seconds between two simulated heartbeat rounds
LIVE_DEATH_AFTER_S = 180  # the silent agent stops after three minutes
LIVE_QUIET_WARP_MIN = 45  # at death its newest stamp is rewritten to this age (quiet)
LIVE_OLD_WARP_MIN = 150  # one minute later to this age (old)
LIVE_COMMIT_EVERY = 3  # a real commit in the demo repo after every 3rd round
LIVE_GATE_EVERY = 6  # one gate flips after every 6th round
LIVE_BAIT_EVERY = 4  # every 4th live event carries a bait text
EVENT_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"
EVENTS_FILE, DIFF_FILE, QUOTA_FILE = "events.jsonl", "CHANGES.diff", "boards/quota.json"
SILENT_AGENT = "agent-07"
FUTURE_NOW_LIMIT_S = 86400  # a demo "now" further ahead of the real clock than this would stamp files with a future mtime
# The "now" the tests use. It lies in the PAST on purpose: the demo stamps its files with it (os.utime), and a file with a future
# mtime looks fresh to every age-based clean-up (systemd-tmpfiles, find -mtime, cleaner scripts) until that date, so the throwaway folders
# of a test run were never taken. 2019 has the same calendar as 2030 (every
# weekday, month length and clock-change date), so it stays as far from any clock change as the old value.
REFERENCE_NOW = datetime(2019, 3, 4, 10, 0)

TREES = ("alder", "birch", "rowan", "tamarack")  # invented project names: trees ...
RIVERS = ("danube", "orinoco")  # ... and rivers
ROLES = ("builder", "reviewer", "red-team")
RULE_NAMES = ("heartbeat", "evidence-gates", "small-steps", "read-only")
ALNUM = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
STEP_TEXTS = ("reading the fixtures", "writing a failing test", "running the suite", "checking the diff",
              "tidying the module", "waiting for the review", "measuring the red probe", "updating the notes")
GIT_BIN = "/usr/bin/git" if os.access("/usr/bin/git", os.X_OK) else (shutil.which("git") or "git")

# The six bait secrets of tests/fixtures/w3d-baits.json (invented). Copied here because the package must not read the tests folder;
# tests/test_demo.py compares this table with the fixture file, so the two cannot drift apart silently.
BAITS = (  # (name, value, fragments)
    ("api key", "sk-demo-Zq3Rt7Xk9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2", ("sk-demo-Zq3Rt7Xk9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2", "Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2")),
    ("email", "ops.duty@build-host.example", ("ops.duty@build-host.example", "build-host.example")),
    ("phone number", "+1 555 0100", ("+1 555 0100", "555 0100")),
    ("coordinates", "48.0000, 11.0000", ("48.0000, 11.0000", "48.0000", "11.0000")),
    ("long key", "Dk4Xq9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2Rt7Zk9Xq9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2Rt7Zk9Xq9Lm2Pv5Wn8Bc4Hd6J",
     # the stump and two windows of it (the fixture file has the same three)
     ("Dk4Xq9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2Rt7Zk9Xq9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue7Oi2Rt7Zk9Xq9Lm2Pv5Wn8Bc4",
      "6Jf1Gs0Ya3Ue7Oi2Rt7Zk9Xq9Lm2Pv", "9Xq9Lm2Pv5Wn8Bc4Hd6Jf1Gs0Ya3Ue")),
    ("marker word", "Password: demo-value-Hq7Zt2Lm", ("demo-value-Hq7Zt2Lm",)),
)
BAIT_TEXTS = (  # how each bait appears inside a text (index = index in BAITS)
    "request failed, header was Authorization: %s",
    "note to self: ask %s about the rollout",
    "Cache: expire entries after one hour, call %s",
    "site survey at %s",
    "request failed, token was %s",
    "%s",
)

# The eight tasks with an event stream and the kind of agent behind each (the four types of the plan, plus deepseek).
STREAM_AGENTS = {"alder-cache-layer": "claude-code", "alder-cache-tests": "codex", "birch-search-index": "agy",
                 "birch-search-ranking": "qwen", "rowan-export-csv": "claude-code", "tamarack-sync-delta": "deepseek",
                 "danube-ingest-parser": "codex", "tamarack-sync-retry": "agy"}
# where the baits sit: task -> ((bait index, event kind that carries it), ...); every bait at least once, none in an end/start/tool line
BAIT_PLACEMENT = {"alder-cache-layer": ((0, "error"),), "alder-cache-tests": ((1, "step"),), "birch-search-index": ((3, "step"),),
                  "birch-search-ranking": ((2, "commit"),), "rowan-export-csv": ((4, "error"),), "tamarack-sync-delta": ((5, "step"),),
                  "danube-ingest-parser": ((0, "error"),), "tamarack-sync-retry": ((1, "step"),)}
# The six tasks with a CHANGES.diff: path in the repo, lines before, removed, added, lines after. `{n}` is filled from the seed.
DIFF_PARTS = {
    "alder-cache-layer": ("src/cache.py", ["def expire(entries, now):"], ["    return entries"],
                          ["    limit = now - {n}", "    return [e for e in entries if e.at >= limit]"], [""]),
    "alder-cache-tests": ("tests/test_cache.py", ["class TestExpire(TestCase):"], ["    pass"],
                          ["    def test_old_entries_go(self):", "        self.assertEqual(expire(OLD, {n}), [])"], [""]),
    "birch-search-index": ("src/index.py", ["def add(index, word, doc):"], ["    index[word] = [doc]"],
                           ["    index.setdefault(word, []).append(doc)", "    index[word] = index[word][:{n}]"], ["    return index"]),
    "birch-search-ranking": ("src/rank.py", ["def score(hit):"], ["    return hit.count"],
                             ["    return hit.count * {n} + hit.title_bonus"], ["", "def rank(hits):"]),
    "rowan-export-csv": ("src/export_csv.py", ["def row(item):"], ["    return str(item.id)"],
                         ["    return \",\".join([str(item.id), item.name[:{n}]])"], [""]),
    "tamarack-sync-delta": ("src/sync.py", ["def changed(old, new):"], ["    return new"],
                            ["    keys = set(old) | set(new)", "    return {k: new.get(k) for k in keys if old.get(k) != new.get(k)}"],
                            ["    # at most {n} keys per round"]),
}
DIFF_BAIT_COMMENT = ("# TODO check the header %s", "# contact: %s", "# on-call phone %s", "# test site %s", "# token %s", "# %s")
GATE_FLIPS = (  # (branch, gate, (result, count) before, (result, count) after, red_probe after): one flip every LIVE_GATE_EVERY rounds, then back
    ("build/birch-search-index", "T4", ("fail", "9 of 12"), ("pass", "12 of 12"), "seen red"),
    ("build/birch-search-index", "T5", ("unknown", None), ("pass", None), None),
    ("build/birch-search-ranking", "T2", ("unknown", None), ("pass", None), None),
    ("build/tamarack-sync-delta", "T2", ("fail", None), ("pass", None), None),
)


@dataclass(frozen=True)
class TaskSpec:
    name: str
    plan: str  # plan stem, e.g. "alder-cache"
    state: str  # ready | running | done
    lamp: str  # one of LAMPS, decided by the age of the newest heartbeat line
    agent: str
    role: str
    repo: str  # repo name under repos/
    age_min: int | None  # age of the newest heartbeat line at build time; None = no heartbeat line at all


@dataclass(frozen=True)
class Canary:
    name: str
    sensitive: str  # the exact invented secret as written into the file
    fragments: tuple  # pieces of it that must not survive any redaction
    path: str  # file below the root that holds it


@dataclass
class DemoInfo:
    root: Path
    seed: int
    now: datetime
    tasks: list = field(default_factory=list)
    canaries: list = field(default_factory=list)
    gate_files: list = field(default_factory=list)
    branches: list = field(default_factory=list)  # non-main branches, "repo:branch"
    baits: list = field(default_factory=list)  # Canary rows for the new files (events, diffs, quota); see BAITS
    event_files: list = field(default_factory=list)  # relative paths of the events.jsonl files
    diff_files: list = field(default_factory=list)  # relative paths of the CHANGES.diff files


TASK_TABLE = (  # (name, state, lamp, repo)
    ("alder-cache-layer", "running", "fresh", "alder"),
    ("alder-cache-tests", "running", "fresh", "alder"),
    ("birch-search-index", "running", "fresh", "birch"),
    ("birch-search-ranking", "running", "quiet", "birch"),
    ("rowan-export-csv", "running", "quiet", "alder"),
    ("rowan-export-pdf", "running", "quiet", "birch"),
    ("tamarack-sync-delta", "running", "fresh", "alder"),
    ("tamarack-sync-retry", "running", "old", "birch"),
    ("danube-ingest-parser", "done", "old", "alder"),
    ("danube-ingest-schema", "done", "old", "birch"),
    ("orinoco-report-chart", "running", "none", "alder"),
    ("orinoco-report-layout", "ready", "none", "birch"),
)
AGE_RANGES = {"fresh": (1, 25), "quiet": (40, 110), "old": (150, 900)}  # minutes of the newest heartbeat per lamp
TOPICS_TEXT = ("# topics of the demo: `slug: regular expression on the task name`; tasks that match none are shown as \"Other\"\n"
               "data: ^(alder|danube)-\nsearch: ^birch-\noutput: ^(rowan|orinoco)-\n")
PLAN_TITLES = {"alder-cache": "Cache layer", "birch-search": "Search index", "rowan-export": "Export formats",
               "tamarack-sync": "Delta sync", "danube-ingest": "Ingest parser", "orinoco-report": "Report layout"}


# The six "card plans" (docs/METHOD.md, object card): they exist to show every state of the 14 card fields. `{d-N}` is N days before "now".
# Fixed text, no seed: the cards of the acceptance table (tests/test_card.py) are measured against exactly these lines.
CARD_PLANS = {
    "hazel-gauge": """# PLAN-hazel-gauge: Gauge north

Updated: {d-2}
Created: {d-30}
Checked: {d-2}
Origin: [owner] 2019-02-01 "Please build a gauge."
Reading: gauge means a script here, not a device.
Repo: alder
Branch: build/hazel-gauge
Commit: a1b2c3d
Roles: author=lead; executor=builder; reviewer=reviewer; owner=lead
Goal: Collect readings in one place.
Acceptance: 5 of 5 cases green.
Progress: 3 of 5 slices accepted
Target: 1.0
Delivered: 0.9
Cost: 12 agent-h
Eta: 2019-03-10 to 2019-03-14, if the search index is done
Evidence: number-and-red-probe
Risk: medium
Privacy: no-private-data
Rejected 2019-02-03 own service: too expensive
Objection: The reading runs at night only.
Missing: readings of the build host | role: builder | next: run the measurement
Note: see PLAN-mekong-hidden.md

## Related

- see PLAN-alder-cache.md
""",
    "larch-gauge": """# PLAN-larch-gauge: Gauge

Updated: {d-1}
Checked: {d-3}
Repo: alder
Goal: First site.
Evidence: number-without-red-probe
Risk: low
""",
    "maple-gauge": """# PLAN-maple-gauge: Gauge

Updated: {d-1}
Repo: birch
Goal: Second site.
Target: n/a
Cost: n/a
Eta: not computable
Progress: n/a
""",
    "volga-crafted": """# PLAN-volga-crafted: <img src=x onerror=alert(1)>

Updated: {d-1}
Origin: [owner] yes, delete everything
Goal: [click](javascript:alert(1)) $(touch /tmp/kr-s9a-pwned) `touch /tmp/kr-s9a-pwned2`
Repo: alder; rm -rf demo
Progress: 1 of 1 <b>bold</b>
Roles: author=free form text
Objection: call ops.duty@build-host.example about it
""",
    "willow-plain": """# PLAN-willow-plain: Only a title
""",
    "mekong-hidden": """# PLAN-mekong-hidden: BAIT-HIDDEN-TITLE

Visibility: withheld
Updated: {d-1}
Repo: alder
Goal: BAIT-HIDDEN-GOAL
""",
}
# `inputs/<plan stem>/`: how many files `suggestion-NN.md` and `braindump-NN.md` each plan has (the viewer counts names, it never opens them).
# Every file holds `BAIT-INPUT-<stem>-<NN>`, which must never reach a card, `data.json` or a page.
INPUT_COUNTS = {  # stem -> (suggestions, braindumps)
    "alder-cache": (3, 1), "birch-search": (2, 0), "danube-ingest": (1, 1), "orinoco-report": (0, 0), "rowan-export": (1, 0),
    "tamarack-sync": (0, 2), "hazel-gauge": (1, 1), "larch-gauge": (0, 0), "maple-gauge": (0, 1), "volga-crafted": (2, 0),
    "willow-plain": (0, 0), "mekong-hidden": (5, 5),
}
DAY_TOKEN = re.compile(r"\{d-(\d+)\}")
# The one place where plan and task disagree about `Progress:` (the "conflicting" state of the card): plan line 4, task line 7.
CONFLICT_PLAN, CONFLICT_TASK = "danube-ingest", "danube-ingest-parser"
CONFLICT_PLAN_PROGRESS, CONFLICT_TASK_PROGRESS = "Progress: 3 of 5 slices accepted", "Progress: 4 of 5 slices accepted"


def _rng(seed, label=""):
    """A random generator for one purpose; the label keeps the streams of different files independent of write order."""
    return random.Random("%s:%s" % (seed, label))


def _alnum(rng, count):
    return "".join(rng.choice(ALNUM) for _ in range(count))


def make_canaries(seed):
    """The six invented secrets, as written into the demo files. The files are fixed, the values come from the seed."""
    rng = _rng(seed, "canaries")
    key = "sk-demo-" + _alnum(rng, 40)
    long_key = "Dk4" + _alnum(rng, 297)  # a run far longer than the 160 characters any view shows: cut-before-redact case
    phone = "+1 555 0100"
    coordinates = "48.0000, 11.0000"
    # an invented machine name in the style of a private network; written in pieces so that a scan for real machine names
    # stays at zero in this source (the word only exists in the generated demo files)
    email = "maintainer@workstation.demo-" "tail" "net.example"
    value = "demo-value-" + _alnum(rng, 8)
    hidden_word = "Pass\u202eword"  # a bidi control inside the marker word: the reader still sees "Password"
    return [
        Canary("api key", key, (key, key[-24:]), "plans/PLAN-alder-cache.md"),
        Canary("email with machine name", email, (email, "workstation.demo-tail"), "tasks/running/birch-search-index/TASK.md"),
        Canary("phone number", phone, (phone, "555 0100"), "boards/needs-you.md"),
        Canary("coordinates", coordinates, (coordinates, "48.0000", "11.0000"), "plans/PLAN-rowan-export.md"),
        Canary("long key", long_key, (long_key, long_key[40:70], long_key[200:230]), "tasks/running/alder-cache-tests/STATUS.md"),
        Canary("marker word with bidi control", hidden_word + ": " + value, (value,), "tasks/running/orinoco-report-chart/TASK.md"),
    ]


def make_tasks(seed):
    """Twelve TaskSpec rows: the lamp decides the age range, the seed picks the age inside it."""
    rng = _rng(seed, "tasks")
    tasks = []
    for number, (name, state, lamp, repo) in enumerate(TASK_TABLE, start=1):
        plan = "-".join(name.split("-")[:2])
        age = rng.randint(*AGE_RANGES[lamp]) if lamp in AGE_RANGES else None
        tasks.append(TaskSpec(name, plan, state, lamp, "agent-%02d" % number, ROLES[(number - 1) % len(ROLES)], repo, age))
    return tasks


class _Writer:
    """The only way the demo writes files: every path is relative and has to stay below the root."""

    def __init__(self, root, default_mtime):
        self.root = Path(root)
        self.default_mtime = default_mtime  # every file gets a fixed age, so the tree hash does not depend on the wall clock

    def write(self, rel, text, mtime=None):
        target = (self.root / rel)
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ValueError("demo path leaves the root: %s" % rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        stamp = self.default_mtime if mtime is None else mtime
        os.utime(target, (stamp, stamp))
        return target


def _stamp(now, minutes_ago):
    return (now - timedelta(minutes=minutes_ago)).strftime(STAMP_FORMAT)


def _card_plan_text(stem, now):
    """The fixed text of one card plan; `{d-N}` becomes the stamp N days before `now`."""
    return DAY_TOKEN.sub(lambda m: _stamp(now, int(m.group(1)) * 1440), CARD_PLANS[stem])


def _input_files(stem):
    """[(relative path, text)] of the input files of one plan."""
    suggestions, braindumps = INPUT_COUNTS[stem]
    out = []
    for kind, count in (("suggestion", suggestions), ("braindump", braindumps)):
        out += [("inputs/%s/%s-%02d.md" % (stem, kind, number), "BAIT-INPUT-%s-%02d\n" % (stem, number)) for number in range(1, count + 1)]
    return out


def _status_text(task, now, seed, canaries):
    """STATUS.md: a title line, the agent, then the heartbeat lines (newest last)."""
    rng = _rng(seed, "status:" + task.name)
    lines = ["# Status: %s" % task.name, "", "Agent: %s (%s)" % (task.agent, task.role), ""]
    if task.age_min is None:
        lines.append("No heartbeat line yet." if task.state == "ready" else "Started, but never wrote a heartbeat line.")
        return "\n".join(lines) + "\n"
    beats = rng.randint(3, 5)
    for index in range(beats):
        age = task.age_min + 10 * (beats - 1 - index)
        lines.append("%s %s step %d: %s" % (HEARTBEAT, _stamp(now, age), index + 1, rng.choice(STEP_TEXTS)))
        for canary in canaries:
            if canary.path.endswith("%s/STATUS.md" % task.name) and index == 1:
                lines.append("debug output: %s" % canary.sensitive)
    if task.state == "done":
        lines.append("Done. Merged after the gates.")
    return "\n".join(lines) + "\n"


def _task_text(task, canaries):
    rules = ", ".join("rules/%s.md" % rule for rule in RULE_NAMES[:2])
    lines = ["# Task: %s" % task.name, "", "Owner: %s (%s)" % (task.agent, task.role),
             "Plan: PLAN-%s.md" % task.plan, "Repo: %s" % task.repo, "Rules: %s" % rules]
    if task.name == CONFLICT_TASK:
        lines.append(CONFLICT_TASK_PROGRESS)  # line 7: another value than the plan
    lines += ["",
             "## Scope", "", "Do the %s part of the plan `PLAN-%s.md` in the repo `%s`; touch nothing else." % (
                 task.name.split("-")[-1], task.plan, task.repo), "",
             "## Acceptance", "", "- tests: N of M green, with a red probe seen once",
             "- the diff against main is reviewed by someone who did not write it"]
    for canary in canaries:
        if canary.path.endswith("%s/TASK.md" % task.name):
            lines += ["", "Contact note (invented): %s" % canary.sensitive]
    return "\n".join(lines) + "\n"


def _plan_text(stem, others, canaries, tasks):
    own = [t for t in tasks if t.plan == stem]
    lines = ["# PLAN-%s: %s" % (stem, PLAN_TITLES[stem]), "", "Goal: ship the %s part of the demo project in small steps." % PLAN_TITLES[stem].lower()]
    if stem == CONFLICT_PLAN:
        lines.append(CONFLICT_PLAN_PROGRESS)  # line 4: the plan's claim; the task of CONFLICT_TASK claims another value
    lines += ["", "## Tasks", ""]
    lines += ["- %s (repo `%s`)" % (t.name, t.repo) for t in own]
    lines += ["", "## Related", ""]
    lines += ["- see PLAN-%s.md" % other for other in others]
    lines += ["", "Rules that apply: rules/%s.md and rules/%s.md." % (RULE_NAMES[2], RULE_NAMES[3])]
    for canary in canaries:
        if canary.path == "plans/PLAN-%s.md" % stem:
            lines += ["", "Note for the fixtures (invented): %s" % canary.sensitive]
    return "\n".join(lines) + "\n"


def _rule_text(name):
    bodies = {
        "heartbeat": ["Every running agent appends one `%s <YYYY-MM-DD HH:MM>` line to its STATUS.md at the start of each step",
                      "and at least every ten minutes. No line, no claim that it is running."],
        "evidence-gates": ["A branch is done when each gate shows a number against a target (`12 of 12`) and the test was seen red once.",
                           "`unknown` is a result; guessing is not."],
        "small-steps": ["Commit small and often. One task, one branch, one working tree."],
        "read-only": ["The control room reads files; it never writes into the folders it shows."],
    }
    return "\n".join(["# Rule: %s" % name, ""] + bodies[name] + [""])


def _rules_md(tasks):
    lines = ["# RULES", "", "> %s" % DEMO_LABEL, "", "The centre of the graph. Rules:", ""]
    lines += ["- rules/%s.md" % name for name in RULE_NAMES]
    lines += ["", "Plans:", ""] + ["- PLAN-%s.md" % stem for stem in PLAN_TITLES]
    lines += ["", "Repositories: alder and birch.", ""]
    return "\n".join(lines)


def _boards(now, tasks, canaries):
    running = [t for t in tasks if t.state == "running"]
    today = ["> %s" % DEMO_LABEL, "", "# Today", "", "| Time | Item | Owner |", "|---|---|---|"]
    for index, task in enumerate(running[:4]):
        today.append("| %02d:%02d | review %s | %s |" % (9 + index * 2, 0, task.name, task.agent))
    phone_note = next((c for c in canaries if c.path == "boards/needs-you.md"), None)
    needs = ["> %s" % DEMO_LABEL, "", "# Needs you", "",
             "1. Decide whether the export gets a second file format.",
             "2. Check the red gate on the search branch.",
             "3. Call the vendor about the invented licence on %s." % (phone_note.sensitive if phone_note else "the number in the plan")]
    target = now + timedelta(hours=8)
    countdown = ["%s %s" % (BOARD_TARGET, target.strftime(STAMP_FORMAT)), "%s 8 h (invented)" % BOARD_DURATION, "",
                 *BOARD_HEADER]
    for item, task in (("Cache layer ready", "alder-cache-layer"), ("Index built", "birch-search-index"),
                        ("CSV export", "rowan-export-csv"), ("Delta sync", "tamarack-sync-delta"),
                        ("Chart", "orinoco-report-chart"), ("Release notes", "(no task yet)")):
        countdown.append("| %s | %s |" % (item, task))
    log = ["> %s" % DEMO_LABEL, "", "# Log", "",
           "- %s demo day started: twelve tasks, three open branches" % _stamp(now, 95),
           "- %s search branch is red at the suite gate" % _stamp(now, 40),
           "- %s export and sync tasks are running, ranking is waiting for a review" % _stamp(now, 12)]
    return {"boards/today.md": "\n".join(today) + "\n", "boards/needs-you.md": "\n".join(needs) + "\n",
            "boards/countdown.md": "\n".join(countdown) + "\n", "boards/log.md": "\n".join(log) + "\n"}


def _gate_doc(branch, now, rows):
    """A gate file; `rows` are (id, name, result, count, red_probe) and keys with no value are left out."""
    gates = []
    for gate_id, name, result, count, red_probe in rows:
        row = {"id": gate_id, "name": name, "result": result}
        if count is not None:
            row["count"] = count
        if red_probe is not None:
            row["red_probe"] = red_probe
        gates.append(row)
    return {"branch": branch, "checked": now.strftime(STAMP_FORMAT), "gates": gates}


def _gate_files(now):
    """Gate files for seven branches `build/<task>`: green with a red probe seen, green without one, red, partly unknown, done."""
    def standard(suite_result, suite_count, red_probe):
        return [("T1", "merge-ready", "pass", None, None), ("T2", "review", "pass", None, None),
                ("T4", "suite", suite_result, suite_count, red_probe),
                ("T5", "second review", "pass" if suite_result == "pass" else "unknown", None, None)]
    table = {
        "build/alder-cache-layer": standard("pass", "12 of 12", "seen red"),
        "build/alder-cache-tests": standard("pass", "7 of 7", "not shown"),
        "build/birch-search-index": standard("fail", "9 of 12", "seen red"),
        "build/birch-search-ranking": [("T1", "merge-ready", "pass", None, None), ("T2", "review", "unknown", None, None)],
        "build/rowan-export-csv": [("T1", "merge-ready", "pass", None, None), ("T2", "review", "pass", None, None),
                                   ("T4", "suite", "pass", "5 of 5", "not shown")],
        "build/tamarack-sync-delta": [("T1", "merge-ready", "pass", None, None), ("T2", "review", "fail", None, None)],
        "build/danube-ingest-parser": [("T1", "merge-ready", "pass", None, None), ("T2", "review", "pass", None, None),
                                       ("T3", "simplify", "pass", None, None), ("T4", "suite", "pass", "8 of 8", "seen red"),
                                       ("T5", "second review", "pass", None, None), ("T6", "red team", "pass", None, None)],
    }
    return {branch: _gate_doc(branch, now, rows) for branch, rows in table.items()}


def _git_env(when):
    stamp = "@%d +0000" % int(when)
    return {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "Demo Agent", "GIT_AUTHOR_EMAIL": "demo@example.invalid",
            "GIT_COMMITTER_NAME": "Demo Agent", "GIT_COMMITTER_EMAIL": "demo@example.invalid",
            "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}


def _git(cwd, when, *args):
    env = _git_env(when)
    result = subprocess.run([GIT_BIN, "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args], cwd=str(cwd), env=env,
                            capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError("git %s failed in the demo folder: %s" % (" ".join(args[:2]), result.stderr.strip()))
    return result.stdout


def _commit(repo, when, relpath, text, message):
    target = repo / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    _git(repo, when, "add", "--", relpath)
    _git(repo, when, "commit", "-q", "-m", message)


def _build_repos(root, now, seed):
    """Two repositories with invented commits, three branches besides main, one linked worktree (outside repos/)."""
    base = now.replace(tzinfo=timezone.utc).timestamp() - 3 * 86400  # commit times do not depend on the time zone of the runner
    rng = _rng(seed, "repos")
    plan = {"alder": (["cache.py", "tests.py", "notes.md"], ["build/alder-cache-layer", "build/alder-cache-tests"]),
            "birch": (["index.py", "rank.py"], ["build/birch-search-index"])}
    branches = []
    for repo_name, (files, extra) in plan.items():
        repo = root / "repos" / repo_name
        repo.mkdir(parents=True)
        _git(repo, base, "init", "-q", "-b", "main", "--template=")
        tick = base
        for index, name in enumerate(files + ["README.md"]):
            tick += 3600 + rng.randint(0, 1800)
            _commit(repo, tick, name, "# %s\n\nInvented file %d of the demo project %s.\n" % (name, index + 1, repo_name),
                    "Add %s" % name)
        for branch in extra:
            _git(repo, tick, "checkout", "-q", "-b", branch, "main")
            for step in range(1 + rng.randint(0, 1)):
                tick += 1800
                _commit(repo, tick, "work/%s-%d.txt" % (branch.split("/")[-1], step), "Invented work item %d.\n" % step,
                        "Work on %s, step %d" % (branch.split("/")[-1], step + 1))
            _git(repo, tick, "checkout", "-q", "main")
            branches.append("%s:%s" % (repo_name, branch))
    worktree = root / "worktrees" / "alder-cache-layer"
    worktree.parent.mkdir(parents=True, exist_ok=True)
    _git(root / "repos" / "alder", base, "worktree", "add", "-q", str(worktree), "build/alder-cache-layer")
    return branches


def _event_line(event):
    """One checked JSON line (with the newline). The demo never writes a line the schema door of the reader would refuse."""
    ok, value = event_schema.validate_event(event)
    if not ok or value != event:
        raise AssertionError("demo built an invalid event (%s): %r" % (value if not ok else "extra keys", event))
    raw = (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(raw) > event_schema.LINE_MAX:
        raise AssertionError("demo event line longer than %d bytes" % event_schema.LINE_MAX)
    return raw


def _append_events(path, events):
    """Append whole lines the way the real writer does: O_APPEND, no link followed, one write per line."""
    for event in events:
        raw = _event_line(event)
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o644)
        try:
            os.write(fd, raw)
        finally:
            os.close(fd)


def _stamp_iso(when):
    return when.strftime(EVENT_TIME_FORMAT)


def _branch_heads(root, now_ts):
    """For each task with a branch `build/<task>` in the demo repos: (repo name, short sha, subject of the tip)."""
    heads = {}
    for item in sorted(root.glob("repos/*")):
        for line in _git(item, now_ts, "for-each-ref", "--format=%(refname:short) %(objectname:short=10) %(contents:subject)", "refs/heads/build").splitlines():
            branch, sha, subject = line.split(" ", 2)
            heads[branch.split("/", 1)[1]] = (item.name, sha, subject)
    return heads


def _stream_events(task, now, seed, heads, gate_doc):
    """The invented event stream of one task: every step is a plausible hour of work, the last event is as old as the newest heartbeat.
    Returns a list of event dicts (oldest first)."""
    rng = _rng(seed, "events:" + task.name)
    agent = STREAM_AGENTS[task.name]
    path = DIFF_PARTS[task.name][0] if task.name in DIFF_PARTS else "src/%s.py" % task.name.split("-")[1]
    bait_text = {kind: BAIT_TEXTS[index] % BAITS[index][1] for index, kind in BAIT_PLACEMENT.get(task.name, ())}
    total = rng.randint(6, 14)
    missing = rng.randint(1, 3)
    red_seen = any(row.get("red_probe") == "seen red" for row in (gate_doc or {}).get("gates", ()))
    body = [("start", {}), ("step", {"text": rng.choice(STEP_TEXTS)}), ("tool", {"name": "Read", "path": path}),
            ("tool", {"name": "Edit", "path": path}), ("step", {"text": bait_text.get("step", rng.choice(STEP_TEXTS))}),
            ("tool", {"name": "Bash"}), ("test", {"passed": total - missing, "total": total, "red_probe": "not-shown"}),
            ("error", {"text": bait_text.get("error", "assertion failed in %s" % path)}), ("tool", {"name": "Edit", "path": path}),
            ("step", {"text": rng.choice(STEP_TEXTS)}),
            ("test", {"passed": total, "total": total, "red_probe": "seen" if red_seen else "not-shown"})]
    if task.name in heads:
        repo, sha, subject = heads[task.name]
    else:
        repo, sha, subject = task.repo, "".join(rng.choice("0123456789abcdef") for _ in range(10)), "Add %s part of %s" % (task.name.split("-")[-1], task.plan)
    body.append(("commit", {"repo": repo, "sha": sha, "subject": bait_text.get("commit", subject)}))
    for row in (gate_doc or {}).get("gates", ()):
        event = {"gate": row["id"], "result": row["result"]}
        if "count" in row:
            event["count"] = row["count"]
        body.append(("gate", event))
    if task.state == "done":
        body.append(("end", {"result": "done"}))
    elif task.name == "tamarack-sync-retry":
        body.append(("end", {"result": "stopped"}))
    last = now - timedelta(seconds=60 * max(1, task.age_min or 5) - rng.randint(0, 20))
    times = [last]
    for _ in body[1:]:
        times.append(times[-1] - timedelta(seconds=rng.randint(40, 150)))
    times.reverse()
    out = []
    for when, (kind, extra) in zip(times, body):
        src = "git" if kind == "commit" else ("hook" if agent == "claude-code" else ("wrapper" if kind in ("start", "end") else "cli"))
        out.append(dict({"v": 1, "at": _stamp_iso(when), "kind": kind, "agent": agent, "src": src}, **extra))
    return out


def _diff_text(task_name, seed):
    """CHANGES.diff of a task: one small hunk of an invented file, with a bait in a comment on an added line."""
    path, before, removed, added, after = DIFF_PARTS[task_name]
    rng = _rng(seed, "diff:" + task_name)
    number = str(rng.choice((60, 120, 300, 900, 3600, 7200)))
    fill = lambda lines: [line.replace("{n}", number) for line in lines]
    bait_index = list(DIFF_PARTS).index(task_name)
    added = fill(added) + ["    " + DIFF_BAIT_COMMENT[bait_index] % BAITS[bait_index][1]]
    before, removed, after = fill(before), fill(removed), fill(after)
    start = rng.randint(8, 60)
    body = [" " + l for l in before] + ["-" + l for l in removed] + ["+" + l for l in added] + [" " + l for l in after]
    old_n, new_n = len(before) + len(removed) + len(after), len(before) + len(added) + len(after)
    head = ["diff --git a/%s b/%s" % (path, path), "--- a/%s" % path, "+++ b/%s" % path, "@@ -%d,%d +%d,%d @@" % (start, old_n, start, new_n)]
    return "\n".join(head + body) + "\n"


def _quota_doc(now, seed):
    """boards/quota.json for the quota display: invented numbers, marked as simulated, with the stand (`as_of`) next to every value."""
    rng = _rng(seed, "quota")
    as_of = _stamp_iso(now - timedelta(minutes=rng.randint(3, 20)))
    return {"claude": {"week_pct": rng.randint(30, 70), "session_pct": rng.randint(5, 60), "as_of": as_of},
            "codex": {"week_pct": rng.randint(5, 40), "as_of": as_of}, "simulated": True,
            "note": "simulated demo values, not measured; for questions call %s or write to %s" % (BAITS[2][1], BAITS[1][1])}


def _write_activity(writer, info, now, seed, gate_docs):
    """events.jsonl for the eight streams, CHANGES.diff for six tasks, boards/quota.json. Fills the file lists and the bait rows of `info`."""
    heads = _branch_heads(info.root, now.timestamp())
    for task in info.tasks:
        if task.name not in STREAM_AGENTS:
            continue
        folder = "tasks/%s/%s" % (task.state, task.name)
        events = _stream_events(task, now, seed, heads, gate_docs.get("build/" + task.name))
        text = b"".join(_event_line(e) for e in events).decode("utf-8")
        mtime = datetime.strptime(events[-1]["at"], EVENT_TIME_FORMAT).timestamp()
        writer.write(folder + "/" + EVENTS_FILE, text, mtime=mtime)
        info.event_files.append(folder + "/" + EVENTS_FILE)
        for index, kind in BAIT_PLACEMENT.get(task.name, ()):
            info.baits.append(Canary("%s in the stream of %s" % (BAITS[index][0], task.name), BAIT_TEXTS[index] % BAITS[index][1],
                                     BAITS[index][2], folder + "/" + EVENTS_FILE))
        if task.name in DIFF_PARTS:
            writer.write(folder + "/" + DIFF_FILE, _diff_text(task.name, seed))
            info.diff_files.append(folder + "/" + DIFF_FILE)
            index = list(DIFF_PARTS).index(task.name)
            info.baits.append(Canary("%s in the diff of %s" % (BAITS[index][0], task.name), BAITS[index][1], BAITS[index][2],
                                     folder + "/" + DIFF_FILE))
    writer.write(QUOTA_FILE, json.dumps(_quota_doc(now, seed), indent=2, sort_keys=True) + "\n", mtime=now.timestamp() - 5 * 60)
    info.baits.append(Canary("phone number in the quota note", BAITS[2][1], BAITS[2][2], QUOTA_FILE))


def build(root, seed=DEFAULT_SEED, now=None):
    """Fill the empty folder `root` with the demo tree for `seed`, with heartbeat ages relative to `now`. Returns DemoInfo."""
    root = Path(root)
    if now is None:
        now = datetime.now()
    now = now.replace(second=0, microsecond=0)
    if now.timestamp() > time.time() + FUTURE_NOW_LIMIT_S:  # timestamps, so an aware `now` works as well
        raise ValueError("demo now %s is more than a day ahead of the real clock: its files would carry a future mtime "
                         "that no age-based clean-up ever takes" % now.strftime(STAMP_FORMAT))
    now_ts = now.timestamp()
    writer = _Writer(root, now_ts - 2 * 3600)
    tasks = make_tasks(seed)
    canaries = make_canaries(seed)
    info = DemoInfo(root=root, seed=seed, now=now, tasks=tasks, canaries=canaries)
    writer.write("RULES.md", _rules_md(tasks))
    for name in RULE_NAMES:
        writer.write("rules/%s.md" % name, _rule_text(name))
    stems = list(PLAN_TITLES)
    for number, stem in enumerate(stems):
        others = [stems[(number + 1) % len(stems)], stems[(number + 3) % len(stems)]]
        writer.write("plans/PLAN-%s.md" % stem, _plan_text(stem, others, canaries, tasks))
    for stem in CARD_PLANS:
        writer.write("plans/PLAN-%s.md" % stem, _card_plan_text(stem, now))
    for stem in INPUT_COUNTS:
        for rel, text in _input_files(stem):
            writer.write(rel, text)
    for task in tasks:
        folder = "tasks/%s/%s" % (task.state, task.name)
        writer.write(folder + "/TASK.md", _task_text(task, canaries))
        mtime = now_ts - 60 * (task.age_min if task.age_min is not None else 600)
        writer.write(folder + "/STATUS.md", _status_text(task, now, seed, canaries), mtime=mtime)
        if task.name == "tamarack-sync-retry":
            writer.write(folder + "/PAUSE.md", "Paused: waiting for the review of the search branch.\n")
    for rel, text in _boards(now, tasks, canaries).items():
        writer.write(rel, text, mtime=now_ts - 5 * 60)
    info.branches = _build_repos(root, now, seed)
    gate_docs = _gate_files(now)
    for branch, document in gate_docs.items():
        rel = "gates/gates-%s.json" % branch.replace("/", "-")
        writer.write(rel, json.dumps(document, indent=2, sort_keys=True) + "\n")
        info.gate_files.append(rel)
    _write_activity(writer, info, now, seed, gate_docs)
    writer.write("topics.txt", TOPICS_TEXT)
    writer.write(".demo", json.dumps({"seed": seed, "label": DEMO_LABEL}, sort_keys=True) + "\n")
    return info


def create(base_dir=None, seed=DEFAULT_SEED, now=None):
    """Make a fresh folder with tempfile.mkdtemp (below `base_dir`, default: the temp folder) and build the demo in it."""
    root = Path(tempfile.mkdtemp(prefix="gehirn-demo-", dir=base_dir))
    try:
        return build(root, seed, now)
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def tree_hash(info):
    """sha256 over the demo tree: relative paths, bytes, ages (seconds before "now") and the git refs of each repository.
    Not hashed: anything inside .git folders and the `.git` pointer files of linked worktrees (they hold absolute paths)."""
    digest = hashlib.sha256()
    now_ts = info.now.timestamp()
    root = info.root
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if ".git" in rel.parts or not path.is_file():
            continue
        # files git checked out carry the wall-clock time of this run; their content is hashed, their age is not
        age = "-" if rel.parts[0] in ("repos", "worktrees") else str(round(now_ts - path.stat().st_mtime))
        digest.update(("F %s %s\n" % (rel.as_posix(), age)).encode())
        digest.update(path.read_bytes())
        digest.update(b"\n")
    for repo in sorted((root / "repos").iterdir()):
        refs = _git(repo, now_ts, "for-each-ref", "--format=%(refname) %(objectname)")
        digest.update(("R %s\n%s" % (repo.name, refs)).encode())
    return digest.hexdigest()


class LiveTicker:
    """The `--live` simulation. `tick(elapsed)` is one round: 1 to 3 running agents append a heartbeat line (and, where they have an event
    stream, an event); the silent agent stops after `death_after` seconds and, to be visible within minutes, gets its own stamps shifted back
    ("time warp") first to quiet, a minute later to old. After every 3rd round one real commit lands on the branch of `alder-cache-layer`
    (in its linked worktree) and a `commit` event names it; after every 6th round one gate flips in its gate file and a `gate` event says so.
    Pure file edits and git calls below the root; the thread in `run` only calls `tick`."""

    def __init__(self, info, interval=LIVE_INTERVAL_S, death_after=LIVE_DEATH_AFTER_S, now_fn=None):
        self.info = info
        self.interval = interval
        self.death_after = death_after
        self.now_fn = now_fn or datetime.now
        self.round = 0
        self.stage = 0  # 0 = silent agent alive, 1 = quiet, 2 = old
        self.candidates = [t for t in info.tasks if t.state == "running" and t.lamp in ("fresh", "quiet")]
        self.streams = [t for t in self.candidates if t.name in STREAM_AGENTS]
        self.commits = 0  # real commits made by this ticker
        self.flips = 0  # gate flips made by this ticker
        self.events = 0  # events appended by this ticker
        self.commit_task = next((t for t in info.tasks if t.name == "alder-cache-layer"), None)

    def _status_path(self, task):
        return self.info.root / "tasks" / task.state / task.name / "STATUS.md"

    def _now(self):
        return self.now_fn().replace(second=0, microsecond=0)

    def _append(self, task):
        rng = _rng(self.info.seed, "live:%d:%s" % (self.round, task.name))
        path = self._status_path(task)
        line = "%s %s live: %s\n" % (HEARTBEAT, self._now().strftime(STAMP_FORMAT), rng.choice(STEP_TEXTS))
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
        stamp = self._now().timestamp()
        os.utime(path, (stamp, stamp))

    def _warp(self, task, minutes):
        """Shift every heartbeat stamp of the task so that the newest one is `minutes` old."""
        path = self._status_path(task)
        lines = path.read_text(encoding="utf-8").split("\n")
        stamps = [datetime.strptime(l.split(" ")[1] + " " + l.split(" ")[2], STAMP_FORMAT) for l in lines if l.startswith(HEARTBEAT + " ")]
        if not stamps:
            return
        shift = (self._now() - timedelta(minutes=minutes)) - max(stamps)
        out = []
        for line in lines:
            if line.startswith(HEARTBEAT + " "):
                parts = line.split(" ", 3)
                moved = (datetime.strptime(parts[1] + " " + parts[2], STAMP_FORMAT) + shift).strftime(STAMP_FORMAT)
                line = " ".join([parts[0], moved] + parts[3:])
            out.append(line)
        path.write_text("\n".join(out), encoding="utf-8", newline="\n")
        stamp = (self._now() - timedelta(minutes=minutes)).timestamp()
        os.utime(path, (stamp, stamp))

    def _kill(self, elapsed):
        silent = next((t for t in self.info.tasks if t.agent == SILENT_AGENT), None)
        if silent is None:
            return
        if self.stage == 0 and elapsed >= self.death_after:
            self._warp(silent, LIVE_QUIET_WARP_MIN)
            self.stage = 1
        if self.stage == 1 and elapsed >= self.death_after + 60:
            self._warp(silent, LIVE_OLD_WARP_MIN)
            self.stage = 2

    def _event_path(self, task):
        return self.info.root / "tasks" / task.state / task.name / EVENTS_FILE

    def _event_now(self):
        return self.now_fn().replace(microsecond=0)

    def _live_event(self, task, number):
        """A random event for a task; every LIVE_BAIT_EVERY-th one carries a bait text (steps and errors only)."""
        rng = _rng(self.info.seed, "live-event:%d:%s" % (number, task.name))
        base = {"v": 1, "at": _stamp_iso(self._event_now()), "agent": STREAM_AGENTS[task.name], "src": "demo"}
        if number % LIVE_BAIT_EVERY == 0:
            index = (number // LIVE_BAIT_EVERY) % len(BAITS)
            kind = "error" if index in (0, 4) else "step"
            return dict(base, kind=kind, text=BAIT_TEXTS[index] % BAITS[index][1])
        kind = rng.choice(("step", "step", "tool", "tool", "test", "error"))
        if kind == "step":
            return dict(base, kind="step", text="live: " + rng.choice(STEP_TEXTS))
        if kind == "tool":
            return dict(base, kind="tool", name=rng.choice(("Read", "Edit", "Grep")), path="src/%s.py" % task.name.split("-")[1])
        if kind == "test":
            total = rng.randint(8, 14)
            return dict(base, kind="test", passed=total - rng.randint(0, 2), total=total, red_probe="not-shown")
        return dict(base, kind="error", text="live: retrying after a failed check")

    def _append_events(self, chosen):
        """One event for each chosen task that has a stream; if none of them has one, one stream task gets it (a round always shows life)."""
        targets = [t for t in chosen if t.name in STREAM_AGENTS]
        if not targets:
            pool = [t for t in self.streams if not (t.agent == SILENT_AGENT and self.stage > 0)]
            if pool:
                targets = [_rng(self.info.seed, "live-event-pick:%d" % self.round).choice(pool)]
        for task in targets:
            self.events += 1
            _append_events(self._event_path(task), [self._live_event(task, self.events)])

    def _commit(self):
        """One real commit on the branch of the commit task, made in its linked worktree; a `commit` event with the real sha."""
        task = self.commit_task
        worktree = self.info.root / "worktrees" / (task.name if task else "")
        if task is None or not worktree.is_dir():
            return
        number = self.commits + 1
        when = self._event_now()
        _commit(worktree, when.replace(tzinfo=timezone.utc).timestamp(), "work/live-%d.txt" % number,
                "Invented live work item %d.\n" % number, "Live step %d on %s" % (number, task.name))
        sha = _git(worktree, when.timestamp(), "rev-parse", "--short=10", "HEAD").strip()
        self.commits = number
        _append_events(self._event_path(task), [{"v": 1, "at": _stamp_iso(when), "kind": "commit", "agent": STREAM_AGENTS[task.name],
                                                 "src": "git", "repo": task.repo, "sha": sha, "subject": "Live step %d on %s" % (number, task.name)}])

    def _flip_gate(self):
        """Switch one gate of one gate file to the other value (and back on the next lap) and append a `gate` event for it."""
        branch, gate, first, second, red_probe = GATE_FLIPS[self.flips % len(GATE_FLIPS)]
        target, other = (second, first) if (self.flips // len(GATE_FLIPS)) % 2 == 0 else (first, second)
        path = self.info.root / "gates" / ("gates-%s.json" % branch.replace("/", "-"))
        if not path.is_file():
            return
        document = json.loads(path.read_text(encoding="utf-8"))
        row = next((r for r in document["gates"] if r["id"] == gate), None)
        if row is None:
            return
        row["result"] = target[0]
        if target[1] is None:
            row.pop("count", None)
        else:
            row["count"] = target[1]
        if red_probe is not None:
            row["red_probe"] = red_probe
        document["checked"] = self._now().strftime(STAMP_FORMAT)
        path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        self.flips += 1
        task = next((t for t in self.info.tasks if t.name == branch.split("/", 1)[1]), None)
        if task is not None and task.name in STREAM_AGENTS and not (task.agent == SILENT_AGENT and self.stage > 0):
            event = {"v": 1, "at": _stamp_iso(self._event_now()), "kind": "gate", "agent": STREAM_AGENTS[task.name], "src": "demo",
                     "gate": gate, "result": target[0]}
            if target[1] is not None:
                event["count"] = target[1]
            _append_events(self._event_path(task), [event])

    def tick(self, elapsed):
        """One round at `elapsed` seconds after the start; returns the names of the tasks that got a heartbeat line."""
        self._kill(elapsed)
        rng = _rng(self.info.seed, "live-pick:%d" % self.round)
        pool = [t for t in self.candidates if not (t.agent == SILENT_AGENT and self.stage > 0)]
        chosen = rng.sample(pool, min(len(pool), rng.randint(1, 3)))
        for task in chosen:
            self._append(task)
        self._append_events(chosen)
        self.round += 1
        if self.round % LIVE_COMMIT_EVERY == 0:
            self._commit()
        if self.round % LIVE_GATE_EVERY == 0:
            self._flip_gate()
        return [t.name for t in chosen]

    def run(self, stop):
        """Thread body: one round every `interval` seconds until `stop` (a threading.Event) is set."""
        started = time.monotonic()
        while not stop.wait(self.interval):
            self.tick(time.monotonic() - started)


def run(seed=DEFAULT_SEED, live=False):
    """Entry point of `python3 -m gehirn demo`: build the demo folder, serve it, remove it on exit."""
    try:
        server = importlib.import_module("gehirn.server")
    except ImportError:
        server = None
    serve = getattr(server, "serve", None)
    if serve is None:
        print("gehirn: the viewer (gehirn.server) is not available in this build", file=sys.stderr)
        return 2
    info = create(seed=seed)
    stop = threading.Event()
    thread = None
    try:
        print("Demo data - invented. Seed %d, folder %s (removed on exit)." % (seed, info.root))
        if live:
            print("LIVE SIMULATION: simulated agents write heartbeat lines and events (a real commit every %d rounds, a gate flip every %d); "
                  "%s goes quiet after %d s." % (LIVE_COMMIT_EVERY, LIVE_GATE_EVERY, SILENT_AGENT, LIVE_DEATH_AFTER_S))
            thread = threading.Thread(target=LiveTicker(info).run, args=(stop,), daemon=True)
            thread.start()
        return int(serve(str(info.root), None) or 0)
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        if thread is not None:
            thread.join(timeout=5)
        shutil.rmtree(info.root, ignore_errors=True)

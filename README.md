**English** · [Deutsch](README.de.md) <!--lang-->

# gehirn

A read-only control room for AI coding agents, with evidence gates instead of "looks green" and a 3D brain in which every running task is a neuron.

<table>
  <tr>
    <td width="50%"><a href="docs/DEMO.md"><img src="docs/img/gehirn.png" alt="The graph page: plans, rules, repositories and tasks as a graph, with boards for today, the countdown and what needs a human"></a></td>
    <td width="50%"><a href="docs/DEMO.md"><img src="docs/img/arms.png" alt="The wall of running tasks, grouped by the age of their last heartbeat"></a></td>
  </tr>
</table>

*Both pictures show the built-in demo. Everything in it is invented.*

**What it is.** gehirn is a small web page on your own machine that reads one folder of plans, rules, task folders and git
repositories, and shows how an AI-agent project is doing: a graph of what mentions what (flat, or as a 3D brain that you can turn and
zoom), a wall of running tasks with a lamp for the age of each task's last heartbeat, a countdown, and, for each task, a read-only
window with the steps and the last diff of its agent. It believes files, not words: a lamp turns red when a task stops writing
heartbeat lines, whatever its last message says, and what it cannot establish it shows as unknown. It only reads, it listens on
`127.0.0.1` only, it hides keys and contact details before it shows or shortens any text, and it needs nothing but Python.

**What it is for.** You follow *your own* agents with it: Claude Code, Codex, agy, DeepSeek, Qwen, or anything else that can write a
line into a file. The demo is invented, the tool has no network client, and your folder stays on your machine. How an agent gets into the picture, and where that stops, is under [Connect your agents](#connect-your-agents).

> **Status: preview (0.1).** It works, it is tested as described below, and it has gaps that are written down
> ([what is missing](#what-is-missing)). The 3D view and the event stream are its youngest parts. Do not point it at a folder whose
> files you would not show on your screen.

## Quick start

You need Python 3.11 or newer and a browser. No installation, no packages.

```
git clone <this repository>
cd gehirn
python3 -m gehirn demo
```

The command writes an invented project into a temporary folder, starts the viewer and prints an address and a token:

```
gehirn is running on http://<loopback address>:<port>/ (Ctrl-C stops it)
token (shown only now, enter it on the login page): ...
```

Open the address, paste the token, look around ([what the demo shows](docs/DEMO.md)). Ctrl-C stops it and deletes the temporary
folder. `python3 -m gehirn demo --live` adds simulated agents that write heartbeat lines, steps, commits and gate results while you
watch, one of which goes quiet. `python3 -m gehirn doctor` checks the setup. The 3D brain is the button *Brain 3D* on the graph page; it needs a
browser with WebGL, and without one the flat views stay.

## What you see

- **Graph** (`/gehirn`). Rules, plans, topics, repositories and tasks as points; a line exists only where one file mentions
  another, and it carries the place (`file:line`) and the reason. Three views (rings, topics, links), filter by kind or topic,
  search, a side panel with the text of a point. A topic with more than 12 tasks is shown as one collective node that carries the
  working numbers; its tasks fold into it.
- **Plan card** (select a plan in the graph). 14 fields (what, where, when, who, origin, purpose, links, progress, target, cost,
  ETA, confidence, objections, missing), each marked as known, unknown, not applicable, stale or conflicting, with the line it was
  read from. Read only.
- **3D brain** (the fourth view on `/gehirn`). The same points and lines, placed in two hemispheres with a cleft between them; the
  place of every point comes from one formula, so the same data gives the same picture everywhere
  ([the contract](docs/BRAIN-LAYOUT.md)). The core (rules, topics, repositories, plans) lies deep, the tasks lie in the cortex. You
  turn it with the mouse or one finger, zoom with the wheel or two fingers, and use the keyboard; a list of all neurons is the
  equal alternative to the picture (the *List* button). A task whose agent writes a sign of life, a step, a commit or a gate result **fires**: a short pulse at its neuron, at
  most three flashes a second on the whole picture, and none at all when the system asks for reduced motion (then only colour,
  shape and a list change). The flat views stay as they were.
- **Coding window** (click a neuron). The steps of the task as a read-only list (read, write, test, tool, error) with a bar of
  colours above it, the last diff, and a ring of the six gates around the neuron with the strength of the evidence behind each one
  ([words](docs/WORDS.md)). It shows what the agent wrote into its folder and nothing else: it does not look into the agent.
- **Wall** (`/arms`). One tile per running task, in three groups by the age of its last sign of life: alive (30 minutes or less),
  quiet (up to 2 hours), none (longer). The lamp comes from that age and from nothing else; what the log says colours nothing.
- **Boards.** Today, the next 14 days with a countdown whose items are green only while their task has a fresh heartbeat, and a list
  of what waits for a human. Six view modes, from night to a 1998 desktop.
- **Language and privacy view.** Every page is in English and German (switch in the header). The *Privacy view* replaces names and
  paths by neutral labels, for a photo of the screen.

## How it fits together

```mermaid
flowchart LR
    agents["your agents<br/>heartbeat, event line, diff file"] -->|"write into their own task folder"| folder
    folder["your folder<br/>plans, rules, tasks, repos, boards"] -->|"read only"| collectors["collectors"]
    collectors --> pages["graph, 3D brain, coding window, wall, boards"]
    redaction["redaction<br/>keys, contact data, controls"] -->|"before any text is shown or cut"| pages
    pages --> server["server<br/>127.0.0.1 only, token, CSP"]
    server --> browser["your browser"]
```

More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). The server only reads; the one command that writes into a task folder is a separate
one that an agent runs itself ([Connect your agents](#connect-your-agents)).

## Connect your agents

gehirn watches **files**. An agent appears in it when it, or something next to it, writes them. Nothing attaches to a running agent,
nothing reads a transcript, and nothing is installed into an agent for you. There are four ways to write, from the cheapest to the
richest; use one or several:

1. **A heartbeat line.** Append `ALIVE <date> <time> <what you do>` to `STATUS.md` of the task folder
   ([the method](docs/METHOD.md#the-heartbeat)). Any agent that can append a line can do it. It gives the lamp and the first kind of firing.
2. **An event line.** `python3 -m gehirn event --root DIR --task DIR --kind step --text "reading the config"` appends one line to
   `events.jsonl` in the task folder ([the format](docs/EVENTS.md)). It gives the steps in the coding window and the other kinds of firing. The
   variable `GEHIRN_TASK_DIR` names the task folder when `--task` is missing.
3. **A git hook.** `contrib/git-post-commit` calls `gehirn event --kind commit` after each commit.
4. **A hook for Claude Code.** `contrib/claude-code-hook.py` is an example for the hook events `PostToolUse`, `SessionStart`, `SessionEnd`, `Stop`,
   `SubagentStart` and `SubagentStop`. It writes the name of the tool and, for file tools, the relative path, the start and the end, and **never** a command, a prompt or
   file content. If it fails itself, it exits with 0 and the agent goes on. Whoever starts the agent sets `GEHIRN_ROOT` and `GEHIRN_TASK_DIR` for it; without them the hooks do nothing.
   Every detail, the settings to paste and what each agent delivers are in [docs/AGENTS.md](docs/AGENTS.md).

A diff appears in the coding window when the task folder holds `CHANGES.diff` (for example from `git diff > CHANGES.diff`). gehirn never
starts git to make one.

**What works today, and what does not**

| Agent | What it can give today | What is not observed |
|---|---|---|
| Claude Code | heartbeat, event line, git hook, and the example hook (tool name and path, start, end); you put the hook into your own Claude Code settings, nothing does it for you | the content of a tool call, and anything the agent thinks |
| Codex, agy, DeepSeek, Qwen | heartbeat, event line around a run (`start` before, `end` after), git hook | tool calls: no hook for them is written; their steps appear only if the agent or a wrapper script writes them |
| Any other agent | the same as the line above | the same |

- The panel of every neuron says which kinds of event have appeared in its stream ("observed: tool · commit") and says "not observed" for a tool, commit or test line that never came,
  so a gap never looks like quiet.
- The commands and the hooks are tested with recorded inputs and with invented tasks. **None of them was run against a live Codex, agy,
  DeepSeek or Qwen session**, and the Claude Code hook has not yet been measured in a live session either. This is listed in the
  [changelog](CHANGELOG.md#known-gaps).
- The stream is what the agent *says* about itself. The lamp comes from the heartbeat and the gate ring from gate files; a step that an agent
  writes is a claim, and the window shows it as one.
- Planned, not built: a stop button, and an adapter that fills the quota display from your own usage tools.

## Your own folder

```
python3 -m gehirn serve --root ./my-project-folder [--port 8123]
```

The viewer reads a fixed layout (`RULES.md`, `rules/`, `plans/`, `tasks/<state>/<name>/`, `repos/`, `boards/`), described with
formats in the [method](docs/METHOD.md#reference-the-folder-gehirn-reads). The folder is the configuration; there is no other.

## The method

The viewer is built around a way of working: **work is a folder, an agent proves it is alive with a heartbeat, a branch passes six
gates, every number is "N of M" with the target written down first, and a check counts only after it was seen failing.**
The six gates: merge-ready, review, simplify, the suite with its red probe, a second review by someone else, and a red team on the
merged result. Details, and the reasons, in [docs/METHOD.md](docs/METHOD.md).

## How this repository is checked

Every measured number on this page is written into it by a program from a measurement, and bound to the code by a hash:
`python3 tools/facts.py check` fails when the code changed after the measurement or when a number here was edited by hand.
The measurement is [docs/evidence/facts.json](docs/evidence/facts.json).

| What | Result | How to repeat it |
|---|---|---|
| Test suite | <!--fact:tests-->840 of 840<!--/fact--> tests pass with the Rust module built (`core/vendor.sh`); the published snapshot does not ship the module, there 830 pass and 10 skip (a skipped test is not a pass), on Python <!--fact:pythons-->3.11, 3.13 and 3.14<!--/fact--> | `python3 -m unittest discover` |
| Mutation probes | <!--fact:mutants-->113 of 113<!--/fact--> deliberately broken variants of the code are caught (each turns at least one test red) | `python3 -m tests.mutation_probe_demo`, `python3 tests/mutation_probe_graph.py`, `python3 tests/mutation_probe_server.py` |
| Dependencies | <!--fact:third_party-->0<!--/fact--> imports outside the Python standard library | `python3 tools/facts.py check` |
| Size | <!--fact:python_lines-->6,609<!--/fact--> lines of Python in <!--fact:python_files-->18<!--/fact--> modules, <!--fact:javascript_lines-->777<!--/fact--> lines in the browser script `gehirn.js` (the scripts of the 3D view are not counted here) | the same |
| 3D layout | the place of a neuron is a formula with ten fixed test points (tolerance 1e-6); the reference code and the browser code must both reproduce them | `python3 tools/brain_layout_ref.py --check`, [the contract](docs/BRAIN-LAYOUT.md) |
| Documentation links | <!--fact:links-->0 dead of 120<!--/fact--> relative links (external links are listed, not judged) | `python3 tools/check_links.py` |
| The checkers themselves | each is seen failing on a planted defect | `python3 tools/docs_selftest.py` |

"N of M" means N tests passed of M that exist; a skipped test is not a pass, and the list of test names is hashed into the
measurement so that a lost test cannot hide behind a lower M. A mutant whose change hits nothing is reported as "no effect" and is
not counted as caught. Python versions other than those listed are not tested.

The suite needs no private file. (On a machine without `node` or without `/proc`, or when run as root, a few tests skip themselves; a skipped test is not counted as passed.) One more check does need one: [tools/blocklist_scan.py](tools/blocklist_scan.py) compares five
source files with a word list that the maintainer keeps outside the repository (`GEHIRN_BLOCKLIST=/absolute/path/words.txt python3 tools/blocklist_scan.py`;
exit 0 clean, 1 a listed word was found, 2 not checked because there is no list). [tests/test_blocklist_decoy.py](tests/test_blocklist_decoy.py) shows
with an invented list that the tool finds a listed word, names the file and a number, and never prints the word.

The Rust core is optional. The published snapshot ships its source (`core/`) but not the compiled module `gehirn/static/gehirn-core.wasm`: without it the 3D view runs on its own JavaScript and draws the same picture (the page notes the reason `fetch`). To build the module yourself run `core/vendor.sh` (Rust with the `wasm32-unknown-unknown` target); it prints the sha256, which must equal the pin in `gehirn/boards.py`. 10 tests need the module and skip themselves until it exists (a skipped test is not counted as passed). [tools/embedded_scan.py](tools/embedded_scan.py) reads the places a text scanner cannot (base64 inside text files, and the module: pin, imports, strings, and a rebuild from `core/` that must give the same bytes).

## Security in short

Loopback only; a token that is new at every start; read-only server; one door for foreign text (redact, then escape), also for the
steps and diffs of the coding window; a content security policy that allows a script on one page only, with a nonce, unchanged by
the 3D view; the graph library and three.js pinned by hash and never loaded from the network. The one command that writes
(`gehirn event`) is separate from the server and is checked on its own. **The redaction is a hint, not a proof:** it is a deny list, it
has holes, and they are listed and measured in [SECURITY.md](SECURITY.md).

## What is missing

- No push stream from a running system: the 3D view asks for news every 5 seconds, and the older views refresh when a page is
  requested. The `--live` demo is a simulation.
- The coding window shows the *last* change and a list of steps, not the typing as it happens; there is no syntax colouring and no terminal mirror. A diff
  exists only if the agent writes `CHANGES.diff`; gehirn does not read git objects or transcripts.
- The gate ring shows a task only where its branch is called exactly `build/<task name>` (or a `gate` event says so); gate files in another
  shape need an adapter that does not exist yet.
- The brain is a drawn shape from a formula, not an anatomical model. It needs WebGL. It was tried in a headless browser, also at
  the size of a phone with touch emulation, but not on a range of real devices.
- Planned, not built: a replay of the last day, a quota display, a stop button for agents (left out on purpose, because it would end the promise that the
  viewer only reads).
- Some internal names (JSON fields between the modules, CSS classes, names of test methods) are still German; translating them
  is tracked in the [changelog](CHANGELOG.md).
- The word lists of the redaction hold English and German words, nothing else, and there is no list of your own.
- The stamp of a heartbeat has no time zone: in the hour when the clocks go back, a remaining time can be off by an hour.
- Tested on Linux with CPython only.

## Layout of this repository

```
gehirn/        the package: server, wall, graph, boards, redact, fsafe, collect, collect_wall, demo, doctor, pulse, activity, events, event
gehirn/static/ the browser scripts and the vendored libraries (graph library, three.js; pinned)
contrib/       hook examples for agents (git, Claude Code)
tests/         the suite and the three mutation probes
tools/         screenshots, link check, facts check, redaction cases, 3D layout reference, self test of these tools
docs/          METHOD, ARCHITECTURE, DEMO, AGENTS, WORDS, BRAIN-LAYOUT, EVENTS, CSP-3D, pictures, evidence
```

[Architecture](docs/ARCHITECTURE.md) · [Method](docs/METHOD.md) · [Demo](docs/DEMO.md) · [Agents](docs/AGENTS.md) · [Words and data](docs/WORDS.md) · [Brain layout](docs/BRAIN-LAYOUT.md) · [Event stream](docs/EVENTS.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

## Licence

AGPL-3.0-or-later, see [LICENSE](LICENSE). The vendored graph library (force-graph 1.52.0, MIT) bundles 28 more packages (MIT, ISC and one BSD-3-Clause);
their copyright holders and licence texts are in [NOTICE](NOTICE). The 3D view uses three.js (r180, MIT) and its `OrbitControls`; the hashes of the
shipped files, and any change made to them, are written down in [NOTICE](NOTICE) and in [gehirn/static/README.md](gehirn/static/README.md).

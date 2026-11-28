# Words and data

The words that gehirn uses in its pages and its documents, and which file feeds which display. If a number or a lamp on a page surprises you, the second table says where it comes from.

- [Words](#words)
- [Which file feeds which display](#which-file-feeds-which-display)
- [What gehirn does not read](#what-gehirn-does-not-read)

## Words

| Word | What it means here |
|---|---|
| **agent** | the program that works on a task: Claude Code, Codex, agy, DeepSeek, Qwen or another one. gehirn knows an agent only by what it writes into its task folder and by the `agent` field of its events |
| **task** | a folder `tasks/<state>/<name>/` with a `TASK.md` and a `STATUS.md`; in the 3D view one task is one neuron |
| **state** | `ready`, `running` or `done`: the state folder in which the task sits |
| **heartbeat** (`ALIVE`) | a line `ALIVE <date> <time> ...` in `STATUS.md`; the newest one is the last sign of life ([method](METHOD.md#the-heartbeat)) |
| **lamp** | alive (30 minutes or less), quiet (up to 120 minutes), old (longer), none (never a heartbeat); it comes from the age of the last sign of life and from nothing else |
| **neuron** | a task in the 3D view. Rules, topics, repositories and plans are points too, but they lie deeper in the brain and do not fire |
| **cortex, core** | the depth in the 3D view: rules lie closest to the centre, then topics, repositories and plans, and the tasks in the cortex at the surface |
| **hemisphere, sector** | the 3D brain has two hemispheres, each with four lobes (frontal, parietal, temporal, occipital), so eight sectors; the topic of a task decides the sector ([contract](BRAIN-LAYOUT.md)) |
| **firing, pulse** | a short light at a neuron when news about its task arrives: a new sign of life, a new event, a changed lamp or a new commit in its repository. At most three flashes a second on the whole picture; none under reduced motion |
| **reduced motion** | the setting of your system (`prefers-reduced-motion`). gehirn then moves nothing: colour, shape and the list change instead |
| **event** | one line of `events.jsonl`: `start`, `end`, `step`, `tool`, `commit`, `test`, `gate` or `error` ([format](EVENTS.md)) |
| **step** | what the coding window lists for a task: its latest events, at most 200 |
| **observed, not observed** | per neuron: which kinds of event have appeared in its stream (for example `tool` and `commit`), and "not observed" for a tool, commit or test line that never came. A kind that is not observed is a gap, never a sign of quiet |
| **gate** | a question answered by a file with a number in it; T1 to T6 are the six gates of the method ([method](METHOD.md#six-gates)). The result is `pass`, `fail` or `unknown` |
| **gate ring** | the six segments around a neuron: filled for pass, crossed for fail, empty for unknown |
| **red probe** | proof that a check can fail: it was made to fail on purpose and seen red once. A check that was never seen red proves nothing |
| **"N of M"** | N checks passed of M that must exist; M is written down before the run ([method](METHOD.md#n-of-m)) |
| **strength of the evidence** | for a gate result: *proven* (the file says the red probe was seen), *reported* (it says the probe was not shown), *unknown* (it says nothing). Shown as a word and a symbol, never by colour alone |
| **snapshot** | the data that the server collected from the folder, reused for a short time so that a page view does not read the whole folder again |
| **redaction** | hiding what looks like a key or a contact detail before any text is shown or cut ([security](../SECURITY.md#redaction-is-a-hint-not-a-proof)) |
| **hint, finding** | a hint is one run, one reviewer or one pattern list; a finding needs a measurement that could have come out the other way ([method](METHOD.md#hints-and-findings)) |
| **privacy view** | the switch of the 3D view (*Privacy view*) that replaces names, titles and paths by neutral labels and hides step texts and diff lines in the coding window; for a photo of the screen, no guarantee |

## Which file feeds which display

Everything is a file inside the folder you serve (`--root`); the viewer reads it and never writes it. The column "Limits" lists the cuts, so that you can tell a short file from a cut one.

| What you see | File | Written by | Limits |
|---|---|---|---|
| points of the graph and the brain (rules, plans, topics, repositories, tasks) | `RULES.md`, `rules/`, `plans/`, `tasks/<state>/<name>/TASK.md`, `repos/` | you and your agents | 64 KiB of a plan or task file, 5,000 tasks |
| lines between points | mentions inside those files, each with `file:line` | you and your agents | what lies behind a cut gives no line |
| lamp of a task | `ALIVE` lines in `STATUS.md` | the agent | the last 8 KiB of `STATUS.md` |
| tile of the wall | the same, and the time of the last change of `STATUS.md` | the agent | the same |
| countdown | `boards/countdown.md` | you | an item is green while its task has a heartbeat at most 15 minutes old |
| firing: sign of life | the newest `ALIVE` line | the agent | one answer every 5 seconds |
| firing: step, tool, test, error | `events.jsonl` in the task folder | `python3 -m gehirn event`, a hook | the last 256 KiB; a line of at most 4 KiB; a text of at most 300 characters |
| firing: commit | the tip of the branch in `repos/<name>/` | git, an invented commit in the demo | read as plain files, no git process |
| firing: lamp changed | the field `l` in two successive answers | (computed) | one answer every 5 seconds |
| steps in the coding window | `events.jsonl` | `python3 -m gehirn event`, a hook | the last 200 steps |
| diff in the coding window | `CHANGES.diff` in the task folder | the agent (for example `git diff > CHANGES.diff`) | at most 64 KiB; a longer diff is held back as a whole |
| gate ring and strength of the evidence | `gates/gates-<branch>.json`, or `gate` events | the agent or your own gate tool | only for the branch `build/<task name>`, the exact name |
| "observed" and "not observed" | the kinds of event that occur in `events.jsonl` | (computed) | a task without a stream shows nothing observed |
| quota bar (planned, not built) | `boards/quota.json` | a tool of your own | never a number without its time |
| replay of the last day (planned, not built) | the event streams | `python3 -m gehirn event`, a hook | not built |

The only things that write into the folder are your agents, your hooks and the one command `python3 -m gehirn event`; the server writes nothing.

## What gehirn does not read

- the transcripts or the memory of an agent, and the commands or file contents it works with;
- the objects inside a git repository (no diff is computed; `CHANGES.diff` is a file that somebody wrote);
- anything outside the served folder, and any file that is a link;
- the network.

# The method

gehirn is a viewer, but it is built around a way of working with AI coding agents. This page describes that way of working on its
own, so you can use it with or without the viewer. Nothing here is specific to one machine, one vendor or one model.

The short version: **an agent that says "done" has made a claim; a file you can read is evidence.** Everything below is a rule that
turns claims into files, and files into numbers.

- [Work is a folder](#work-is-a-folder)
- [The heartbeat](#the-heartbeat)
- [Six gates](#six-gates)
- ["N of M"](#n-of-m)
- [A check counts only after it was seen failing](#a-check-counts-only-after-it-was-seen-failing)
- [Redact first, cut second](#redact-first-cut-second)
- [Hints and findings](#hints-and-findings)
- [Reference: the folder gehirn reads](#reference-the-folder-gehirn-reads)

## Work is a folder

Every piece of work is a **task**: a folder with a short description (`TASK.md`: scope, acceptance, plan, repository) and a log
(`STATUS.md`). The folder sits in one of three state folders, `ready`, `running`, `done`, and moving it is how a task changes state.
An instruction to a running task goes into a file next to it (`PAUSE.md`), never only into a chat: a chat does not survive a
restart, a file does.

Why a folder and not a ticket system: it needs no server, a human and an agent write it with the same tools, it is versioned with
everything else, and a viewer can read it without asking anybody.

## The heartbeat

A running task appends one line to its `STATUS.md` at the start of every step and at least every ten minutes:

```
ALIVE 2026-10-25 13:28 step 4: checking the diff
```

The viewer colours a task from the **age of its last sign of life, and from nothing else**:

| Lamp | Age of the last sign of life |
|---|---|
| alive | 30 minutes or less |
| quiet | up to 120 minutes |
| old | more than 120 minutes |
| none | the task never wrote a heartbeat (the graph shows this lamp; the wall puts old and none into one red group) |

What the last line *says* ("running", "almost done") colours nothing. A dead agent cannot write a fresh timestamp, and an agent that
only reports "running" can say it for hours. The viewer also does not trust a heartbeat dated far in the future. The last sign of life is the newest `ALIVE` line; on the
wall it is the newer of that and the time `STATUS.md` was last changed, and the tile names which of the two it used. The graph and the
countdown count the `ALIVE` line alone.

A heartbeat proves that something is alive, not that it makes progress. That is what the gates are for.

## Six gates

A **gate** is a question answered by a file with a number in it. A branch goes through them in this order:

| Gate | Question | Evidence |
|---|---|---|
| 1 merge-ready | Is the branch up to date with the main line, does it build, is it free of conflicts? | the check output |
| 2 review | Did someone who did not write the change review the diff? | the findings, each with a severity |
| 3 simplify | After a clean-up pass (reuse, simplification), is the suite still green? | the suite result, before and after |
| 4 suite | Does the suite run with the **target count written down before the run**, and was each new check seen red once? | "N of M" and the red probe |
| 5 second review | Did a *different* reviewer (another model, or another person) look at it, and a security review as well if the change touches security? | the findings |
| 6 red team | After the merge: does an attack on the merged main line succeed? | each attack with expected and observed result |

Rules around the gates:

- The merge is a fast-forward and happens only when gates 1 to 5 are green. A conflict is a question for a human; a tool never resolves it.
- Gate 6 runs on the merged result. If it goes red, the merge is taken back with a revert commit. History is never rewritten, and
  nothing is pushed with `--force`.
- A gate result is one of `pass`, `fail`, `unknown`. **`unknown` is a result; guessing is not.** A gate that could not be checked is
  shown as unknown, never as green.
- The demo folder shows the format (`gates/gates-<branch>.json`: gate id, name, result, and for the suite a count and the red probe; the `/` of the
  branch name is written as `-` in the file name). gehirn draws them as a ring of six segments around the neuron of the task whose branch is called exactly
  `build/<task name>`; a task without such a file has no ring, and nothing is guessed. Next to each result stands the **strength of its evidence**: *proven* when the file says the test was seen red
  once, *reported* when it says it was not shown, *unknown* when the file says nothing ([words](WORDS.md)).

## "N of M"

A number without its target is not a result. "All green" and "34 tests pass" can both be true of a suite that lost half its tests.

- **M is fixed before the run** (the target count: how many checks must exist) and **N is counted from the output of the run**, not
  remembered.
- A skipped test is not a pass. A run in which zero checks ran is red.
- The count is checked in both directions: every expected check has a run, and every run belongs to an expected check.
- Every report says `N of M` and names where the output is and which commit it ran on.

## A check counts only after it was seen failing

A test that has never been red may be unable to fail: an empty body passes, a wrong path passes, a mock that swallows the call
passes. So every new check is shown red once, on purpose, before its green counts. For a test that is a **red probe**. For a
checker it is a **planted defect**. For a whole suite it is a **mutation probe**: break the code in one realistic way, run the
tests, and require a failure.

The probe itself needs rules, because a probe can lie as well:

1. **The unbroken copy runs first and must be green.** Otherwise "red" means nothing.
2. **A mutant must work.** Count the hits of the replaced text before (exactly the planned number) and after (none); check that the
   file changed. A mutant that changes nothing is reported as "no effect" and fails the run. It is never counted as caught.
3. **A mutant of a Python file must still compile.** A syntax error turns every test red and proves nothing.
4. **Report the blind spots.** After a full run, the tests that no mutant has ever turned red are green but unproven. The probe
   of this repository lists them.

This repository carries three probes ([demo](../tests/mutation_probe_demo.py), [graph side](../tests/mutation_probe_graph.py),
[redaction and server](../tests/mutation_probe_server.py)); the numbers are on the [README](../README.md#how-this-repository-is-checked).
The same idea applies to documentation: the number of dead links is measured by a program, and that program has tests which plant
a dead link and require it to be found ([tools/docs_selftest.py](../tools/docs_selftest.py)).

## Redact first, cut second

Two classes of bug explain the rule better than any argument. Both are guarded by tests and by mutants in this repository.

- A text is shortened to fit a tile and *then* checked for secrets. The cut leaves `sk-` and nine characters of a key: too short for
  any rule to recognise, still a piece of the key. So every shortening here works on text that has already been redacted
  (`redact_then_truncate`), and a text that is too long to be redacted whole is replaced as a whole, never shown in part.
- A page escapes its output in one place and forgets another. So foreign text reaches HTML through **one door**
  (`display_text`: redact, then escape), and the page's content security policy forbids scripts on every page that does not need
  them, so a missed escape would still not run.

The general form: *put the check at the last door, make the door the only door, and fail closed.* If a part of a source could not
be read, or was cut at its end, the viewer shows nothing of it instead of the part it has.

## Hints and findings

One run, one reviewer, one pattern list is a **hint**. A finding needs a measurement that could have come out the other way: a
control, a repeat, an attempt to refute it first. The deny list of the redaction is a hint, and says so
([SECURITY.md](../SECURITY.md#redaction-is-a-hint-not-a-proof)). The README does not claim that this method makes agents better; it
shows how this repository was checked and leaves the comparison to whoever measures it.

## Reference: the folder gehirn reads

`python3 -m gehirn serve --root DIR` reads this layout. Everything is optional; a missing part is shown as missing, not guessed.
`python3 -m gehirn demo` writes a complete example into a temporary folder: look at it while you read.

```
<root>/
  RULES.md                       the centre of the graph; names rules, plans and repositories
  rules/*.md                     one file per rule
  plans/PLAN-*.md                one file per plan; plans/<short>.md may be a link to a plan; `Visibility: withheld` in its first lines leaves it out
  inputs/<plan>/                 optional; suggestion-*.md and braindump-*.md: only the NAMES are counted, the files are never opened
  tasks/<state>/<name>/          state = ready | running | done
      TASK.md                      first heading = title of the task
      STATUS.md                    the log; `ALIVE <date> <time>` lines are the heartbeat
      PAUSE.md                     optional; its presence marks the task as paused
      events.jsonl                 optional; the event stream, one JSON line per event (see EVENTS.md)
      CHANGES.diff                 optional; the last change of the task as a unified diff, written by the agent
  repos/<name>/                  git repositories, read as plain files (branches, worktrees, current commit)
  boards/today.md                a Markdown table for the "Today" box
  boards/countdown.md            target time and a list of items, see below
  boards/needs-you.md            a numbered list of things that wait for a human
  boards/log.md                  optional; its last line `- YYYY-MM-DD HH:MM text` is shown under "Today"
  topics.txt                     optional; `slug: regular expression on the task name`, one per line, `#` comments; a repeated slug and
                                 the slug `other` are ignored; it must be a regular file of at most 64 KiB;
                                 only a small safe subset of patterns is taken, see limit 9 in SECURITY.md
  gates/gates-<branch>.json      optional evidence of the gates (drawn as the ring of the neuron)
```

**Graph.** Points are the centre file, the rules, the topics, the repositories, the plans and the tasks. A **line** exists only where
a file mentions another, and each line carries the place (`file:line`) and the reason:

| Line | Reason |
|---|---|
| builds on plan | a task file names `PLAN-<name>.md` (or `plans/<short>.md`) |
| refers to plan | a plan names another plan |
| relies on rule | a file names a rule as `` `stem` ``, `rules/stem.md` or `stem.md` (a plain word is not a mention) |
| works in repo | a file names a repository by its exact name |
| centre file names | `RULES.md` names something |
| belongs to topic | the task name matches the expression of a topic in `topics.txt` |
| names | a pair nobody planned; counted and shown as such, not hidden |

A mention of something that does not exist gives no line.

**Plan card.** Selecting a plan point shows, in the same panel as the lines and the file, a card with 14 fields: what, where, when, who, origin,
purpose, links, progress, target, cost, ETA, confidence, objections and missing. It is read only. The server hands it out as
`/gehirn/card/<point id>.json` (schema `object-card.v1`) to a signed-in browser; the browser draws it with `textContent` and nothing else. Every
field has one of five states, written as a word and never as colour alone:

| State | Meaning |
|---|---|
| `known` | a line says it; the field names the line (`file:line`) and the time of collection |
| `unknown` | no line says it; nothing is guessed and nothing is taken from a file name |
| `not_applicable` | the plan says `n/a` on purpose |
| `stale` | the proof is older than its source (`Checked:` lies before `Updated:`) |
| `conflicting` | the plan and a task that builds on it say different things; both values are shown |

The card reads the text of the plan from the snapshot, redacted whole before a line is parsed or cut. A source that was cut at its end gives no
card text at all. All lines are optional, and a line that is not there is `unknown`, never "no objection" or "zero cost":

| Line | Field | Rule |
|---|---|---|
| `Updated:` `Created:` `Checked:` | when | known if `Updated:` is a valid `YYYY-MM-DD HH:MM`; the zone is always null, the times are the local time of the collector |
| `Repo:` `Branch:` `Commit:` | where | known if `Repo:` is wholly `[A-Za-z0-9._-]+`; otherwise unknown, so a field never carries shell text |
| `Roles: author=x; executor=y; reviewer=z; owner=w` | who | only `lead`, `operator`, `builder`, `reviewer`, `red-team` count; anything else is null and kept nowhere |
| `Origin:` `Reading:` | origin | kind `quoted_unverified` if the line holds `[owner]`, `recommendation` for `[proposal]`, else `other`; never a decision |
| `Goal:` `Acceptance:` | purpose | never made from the file name |
| `Progress: N of M <definition>` | progress | known only if N is at most M, M is at least one and the definition is not empty; `n/a` is not applicable |
| `Target:` `Delivered:` | target | `n/a` is not applicable |
| `Cost: <number> agent-h` or `min` | cost | a missing amount is unknown, never 0 |
| `Eta: <date> to <date>[, if <condition>]` | eta | `not computable` and anything else is unknown |
| `Evidence:` `Risk:` `Privacy:` | confidence | three separate statements, no total; stale if `Checked:` lies before `Updated:` |
| `Rejected <date> <text>` `Objection: <text>` | objections | no line is unknown, not "no objections" |
| `Missing: <info> \| role: <role> \| next: <step>` | missing | |
| lines of the graph | links | both directions, with kind, the other point and the place; no line is unknown |
| `Visibility: withheld` in the first 20 lines | | the plan is left out completely: no point, no line, no count, no card, and its route answers like an invented id |

If a task with a line of type "builds on plan" has a `Progress:` line that differs from the plan's, `progress` is `conflicting` and shows both
values with their sources, the plan first. The folder `inputs/<plan>/` gives two numbers on the card (suggestions and braindumps); the files are
counted by name and never opened, so their text cannot reach the page. The card also carries the age of the plan in minutes (null only if the
collector has no change time).

**Known limit.** `Visibility: withheld` hides the plan, not its mention in the text of another plan that is shown. Measured on the demo folder: the file view of that plan
still contains the sentence; if the mention stands on a reference line of a shown plan, the excerpt of that line in `data.json` holds it (1 hit); and a mention in an `Objection:` line of a shown plan lands on the card of that plan (1 hit). Do not write into a shown plan what must stay hidden.

**Countdown.** `boards/countdown.md`:

```
Target: 2026-10-25 21:40
Duration: 8 hours (free text)

| Item | Task |
|---|---|
| Cache layer ready | alder-cache-layer |
| Release notes | (no task yet) |
```

The target is the local time of the machine that runs gehirn. An item is green while the heartbeat of its task is at most 15 minutes
old; an item without a task is grey.

**Limits.** The graph reads at most 64 KiB of a plan or task file, the last 8 KiB of `STATUS.md` (the end is where the newest
heartbeat is) and 5,000 tasks. A source longer than its limit is shown with a visible note, and what lies behind the cut gives no line. The coding window reads the last 256 KiB of `events.jsonl` (a line over 4 KiB is not an event) and a `CHANGES.diff` of at most 64 KiB; a longer diff is held back as a whole. The data for the graph page
must stay below 1 MiB; if a folder is so large that it would not, the page answers 503 instead of sending a part.

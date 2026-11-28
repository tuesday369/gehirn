# The demo

```
python3 -m gehirn demo
```

builds a small invented project in a temporary folder, starts the viewer on it, and removes the folder when you press Ctrl-C.
**Everything in it is invented.** No page reads anything from the machine it runs on except the clock.

- [What is in the invented project](#what-is-in-the-invented-project)
- [A tour](#a-tour)
- [The secrets that are meant to be found](#the-secrets-that-are-meant-to-be-found)
- [Live mode](#live-mode)
- [Options and what to expect](#options-and-what-to-expect)
- [How the pictures were made](#how-the-pictures-were-made)

## What is in the invented project

It uses exactly the layout that `serve --root` reads ([reference](METHOD.md#reference-the-folder-gehirn-reads)):

- a `RULES.md` that names four rules and six plans, and four rule files (heartbeat, evidence gates, small steps, read only);
- six plans with references to each other, and six more plans that show the states of the plan card ([reference](METHOD.md#reference-the-folder-gehirn-reads)):
  one with every line filled in, one whose proof is older than its source, one with `n/a` lines, one that is only a title, one crafted to look like
  markup and commands (it stays text), and one that is withheld, so the viewer shows no point, line, count or card for it (a note in the plan `hazel-gauge` still names it, and the file view of that plan shows the note: a known limit, see [the method](METHOD.md#reference-the-folder-gehirn-reads)). A progress line of one plan and of one of its
  tasks disagree on purpose;
- an `inputs/` folder with suggestion and braindump files for every plan, written with a bait text that no page may show: the viewer counts their names
  and never opens them;
- twelve tasks: nine running, one ready, two done. Each has a `TASK.md` and a `STATUS.md` with heartbeat lines; one task is paused
  (`PAUSE.md`), and two have no recent sign of life, one of them has never written a heartbeat;
- two git repositories (made with `git init`, invented commits, a fixed invented author and date) and one linked worktree, three
  branches;
- four boards: today, countdown, needs-you, and a log line;
- seven gate files that show the format of the evidence (green with a red probe seen, green without one, red, partly unknown, done), named after the
  branch of the task they belong to, so that the 3D view can draw their ring;
- an event stream (`events.jsonl`, [the format](EVENTS.md)) for eight of the twelve tasks, with every kind of event and five kinds of agent, and a
  last diff (`CHANGES.diff`) for six of them. These are the files that feed the neurons and the coding window;
- a file `boards/quota.json` with invented usage numbers, marked as simulated. Nothing shows it yet; it is the example for the planned quota display.

Names come from a fixed invented list: trees and rivers for projects, `agent-01` and so on for agents, three roles. There are no
first names, no places and no companies in it.

The same seed gives the same folder, byte for byte (the ages of the heartbeats are relative to "now"; the test compares them as
ages). `--seed N` gives another invented project.

## A tour

**Start page** (`/`). A count of the tasks, by lamp.

![The start page: nine tasks running, four alive, three quiet, two without a sign of life](img/home.png)

**Wall** (`/arms`). One tile per running task, grouped by lamp. The lamp comes from the age of the last sign of life (the newer of the last `ALIVE` line
and the last change of `STATUS.md`); the tile says which source it used. The paused task carries a mark. A task with no heartbeat at all falls back to the age of `STATUS.md` and says so.
The topic tabs come from `topics.txt` of the demo folder.

![The wall: nine tiles in three groups](img/arms.png)

**Countdown** (`/countdown`). A target time and six items. An item is green only while its task has a heartbeat that is at most 15
minutes old; one has no task at all, one has a task that never wrote a heartbeat.

![The countdown: six items, two of them with a fresh sign of life](img/countdown.png)

**Graph** (`/gehirn`). Rules, plans, topics, repositories and tasks as points; the lines say why two points hang together. Click a
point for its lines and its text; hover a line for the place in the file where one names the other. Try:

- the buttons *Rings*, *Topics*, *Links* (three layouts of the same data);
- the legend: each kind of point and each kind of line can be switched off; every line type has its own dash pattern, so it
  reads in black and white too;
- the search box (`alder`);
- *Rotate*, and the view modes at the top (night, day, black and white, paper, Terminal, Retro).

![The graph page](img/gehirn.png)

**3D brain** (`/gehirn`, the button *Brain 3D* next to the three flat views). The same points, placed in two hemispheres ([how](BRAIN-LAYOUT.md)). Try:

- drag to turn, wheel or two fingers to zoom, the arrow keys, `+`, `-` and `0` on the keyboard (*Reset view* is the same as `0`); the button *List*, which shows all neurons as a list and does the same as
  the picture for anyone who cannot use it; the button *All lines*: in a big graph only the lines up to the repository ring and those of the selection are drawn, and this button draws every line;
- a neuron's colour is its lamp, its size grows with the number of lines it has, a ring of six segments around it is the gate evidence of the task, if
  there is any (filled: pass, crossed: fail, empty: unknown; the form carries the meaning, not only the colour);
- the button *Firing on*, which turns the firing off, and the setting "reduce motion" of your system, which does the same;
- the button *Privacy view*, which replaces names and paths by neutral labels ("Task 7"), for a photo of the screen;
- a click on a neuron: the coding window.

**Coding window.** The latest steps of the chosen task as a coloured bar and a list (read, write, test, tool, error); below it the last diff with
its added and removed lines, and the gate ring with the strength of the evidence as a word and a symbol. Everything is text; the six bait secrets below appear in it only as
`[key]`, `[email]` and so on. Tasks without an event stream show an empty window and say what is not observed.

## The secrets that are meant to be found

Six invented secrets lie **in clear** in the demo files, on purpose, also in the event streams and the diffs: a key (`sk-demo-` and 40 characters), a mail address, a phone
number (`+1 555 0100`), a pair of coordinates, a key too long to redact in one piece, and a secret word spelled with a hidden
right-to-left character. The pages show them as `[key]`, `[email]`, `[phone]`, `[position]` or not at all. You can see two in the
pictures above: the *debug output: [key]* line on a tile, and the phone number in the *Needs you* box.

To see the raw files, build the folder without serving it (and delete it afterwards):

```
python3 -c "from gehirn import demo; print(demo.create().root)"
```

The tests prove both sides: `tests/test_demo.py` requires that each of the six is in the raw text and gone after the real redaction, and its
mutation probe ([tests/mutation_probe_demo.py](../tests/mutation_probe_demo.py)) switches the redaction off and requires all six
checks to turn red. What the redaction does *not* catch is on [SECURITY.md](../SECURITY.md#redaction-is-a-hint-not-a-proof).

## Live mode

```
python3 -m gehirn demo --live
```

A background thread plays the agents: every 20 seconds one to three of the running tasks append a heartbeat line and an event. Every third round an invented
commit lands in a demo repository, and after six rounds one gate result changes, so that every kind of news shows up in the 3D view. After three
minutes `agent-07` falls silent. A real silence would take two hours to turn the lamp red, so the simulation shifts that agent's own
timestamps back (to 45 minutes, then a minute later to 150) and the lamp goes yellow, then red, while you watch. This is a
simulation, and it says so on the console and on every board. It touches only files of the temporary folder.

Reload a page to see the change; the wall refreshes its data at most every two minutes, the graph every ten. The 3D view asks for news by itself every 5 seconds, so its
neurons fire while you watch.

## Options and what to expect

| Command | Effect |
|---|---|
| `python3 -m gehirn demo` | seed 7, static |
| `python3 -m gehirn demo --seed 3` | another invented project |
| `python3 -m gehirn demo --live` | simulated heartbeats, one agent dies |
| `python3 -m gehirn doctor` | checks Python, the loopback refusal and the script hashes |

The address uses a free port and the token is new at every start; paste the token on the login page. If the port or the token is
lost, stop the demo (Ctrl-C) and start it again. The demo needs `git` for the two invented repositories.

## How the pictures were made

`python3 tools/screenshots.py` starts the demo with the command above, logs in with the printed token, opens each page in headless
Chrome at 1440 pixels wide and saves the PNG files in `docs/img/`, with every text and time chunk removed from the file. The pictures
show the demo's data and nothing else; each was looked at before it was committed.

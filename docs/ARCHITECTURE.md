# Architecture

gehirn is one small Python package (<!--fact:python_files-->18<!--/fact--> modules, <!--fact:python_lines-->6,609<!--/fact--> lines, standard library
only) plus the browser scripts and two vendored libraries (the graph library and three.js). It reads a folder, turns what it finds into data, and serves that data
as a few pages on `127.0.0.1`. The viewer never writes into the folder it reads; one separate command, which an agent runs itself, appends event lines to a task folder.

## The big picture

```mermaid
flowchart LR
    subgraph disk["Your folder (read only)"]
        files["RULES.md, rules, plans,<br/>tasks, repos, boards"]
    end

    subgraph collect_side["Reading"]
        fsafe["fsafe<br/>no link is followed"]
        collect_wall["collect_wall<br/>one entry per task"]
        collect["collect<br/>everything the graph needs"]
    end

    subgraph build_side["Building"]
        wall["wall<br/>lamps, countdown, page shell"]
        gr["graph<br/>points and lines"]
        boards["boards<br/>graph page, file view"]
        pulse["pulse and activity<br/>news, steps, diff, gates"]
        card["card<br/>one plan as 14 fields"]
    end

    writer["event<br/>the one writer, run by an agent"]
    redact["redact<br/>the one door for foreign text"]
    server["server<br/>127.0.0.1, token, CSP"]
    browser["Browser<br/>gehirn.js, brain3d.js + three.js"]

    writer -->|"appends a line"| files
    files --> fsafe
    fsafe --> collect_wall
    fsafe --> collect
    fsafe --> pulse
    collect_wall --> wall
    collect --> gr --> boards
    gr --> card
    wall --> server
    boards --> server
    pulse --> server
    card --> server
    redact -. "passed in as a function" .-> gr
    redact -. "passed in as a function" .-> boards
    redact -. "passed in as a function" .-> pulse
    redact -. "passed in as a function" .-> card
    redact --> wall
    redact --> server
    server -->|"HTML, JSON, scripts"| browser
```

Four rules decide where the lines go:

1. **Reading and building are separate.** The collectors return plain data and never decide anything; `graph` and `wall` never touch a file.
2. **Foreign text has one door.** `graph` and `boards` do not import `redact`; the server hands them the redacting function as an
   argument. There is exactly one word list, and no module can quietly grow a second one.
3. **The server is the only module that listens.** Everything it answers is read-only; the one POST is the login form.
4. **Writing is a separate command.** `event` appends a line to `events.jsonl` and is run by an agent (or by a hook next to it) in its
   own task folder. The server never calls it and the reading modules do not import it; what it writes is read back through
   `fsafe`, validated and redacted like any other foreign text.

## The modules

| Module | Job |
|---|---|
| `__main__` | the command line: `demo`, `serve`, `doctor`, `event`; hands over to the module that owns the command |
| `demo` | writes an invented folder from a seed (twelve tasks, six plans and six more that show the states of the plan card (one of them withheld), two git repositories, four boards, event streams, diffs and gate files), serves it, deletes it on exit; `--live` adds simulated heartbeats, steps, commits and gate changes |
| `server` | binds loopback only, token session, content security policy with a nonce, strict request parser, the routes |
| `wall` | the heartbeat lamps, the tiles of the wall, the countdown, the page shell with its six view modes |
| `fsafe` | the one place that touches the file system: opens every path below the root one component at a time without following a link, refuses what is not a regular file |
| `collect_wall` | reads `tasks/<state>/<name>/` and `boards/countdown.md` through `fsafe`; never writes, never starts a process, never follows a link |
| `collect` | reads rules, plans, tasks, repositories and boards in one pass from a fixed table of places (`LAYOUT`), through `fsafe` |
| `graph` | turns the collected data into points and typed lines with their place (`file:line`); redacts, then truncates |
| `boards` | the HTML of the graph page and of the file view; serves the scripts, each pinned by hash (`STATIC` is the only list of files that are served) |
| `pulse` | the small answer for `/gehirn/pulse.json`: per running task the sign-of-life counters, the kind and time of the newest event, and per repository the tip of its branch; one snapshot per 5 seconds |
| `activity` | the answer for `/gehirn/work/<id>.json`: the steps of one task, its `CHANGES.diff` and its gate files; redacts, then cuts |
| `card` | the object card of one plan for `/gehirn/card/<id>.json`: 14 fields, each known, unknown, not applicable, stale or conflicting, with the line it was read from; built from the snapshot alone (no file is opened again), it redacts the whole text before it parses or cuts; a withheld plan has no point and so no card |
| `events` | the format `gehirn-event.v1`: the constants, the limits and the one function that decides whether a line is an event (`validate_event`); the reader and the writer use the same door |
| `event` | the command `python3 -m gehirn event`: appends one valid line to `events.jsonl` of a task folder under `<root>/tasks/`; the only module that writes |
| `redact` | hides keys, mail addresses, phone numbers, coordinates, home paths, family and location words, and the values next to secret labels; escapes for HTML |
| `doctor` | checks Python version, loopback binding, script hashes and the folder |
| `i18n_catalog` | every visible fixed text of the pages in English and German, and the language of one request: `?lang=`, else the cookie `gehirn_lang`, else `Accept-Language`, else English |
| `static/` | `gehirn.js` (own code: three flat views, filter, search, panel), `brain3d.js` (the formula, the drawing, the picking), `firing.js` (which pulses a new answer causes; no drawing), `workwin.js` (the coding window; text only), `plan-panel.js` (the plan card in the selection panel; text only), `live3d.js` (the glue: pulse answers to the renderer, a click on a task to the coding window, gates to the ring), `i18n.js` (the DE | EN switch), and the vendored `force-graph.min.js`, `three.module.js`, `three.core.js` and `OrbitControls.js` (MIT, pinned) |

## One request, step by step

A page view of `/gehirn`:

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server
    participant C as collect and graph
    participant R as redact

    B->>S: GET /gehirn (session cookie)
    S->>S: strict parse, token session, origin checks
    S->>C: snapshot (reused while it is younger than its time limit)
    C->>C: read files with O_NOFOLLOW, one allow-list of places
    C->>R: every text that will leave the module
    R-->>C: redacted text, then cut to length
    S->>R: every text of the boards (redact, then escape)
    S-->>B: HTML with CSP nonce, two scripts with SRI hashes
    B->>S: GET /gehirn/data.json
    S-->>B: points and lines, already redacted
    B->>B: gehirn.js draws the graph on a canvas
```

The 3D view adds two requests to that. The page asks `/gehirn/pulse.json` every 5 seconds (and stops asking while the tab is hidden); the
difference between two answers is what makes a neuron fire. A click on a neuron asks `/gehirn/work/<id>.json` once:

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server
    participant P as pulse and activity
    participant R as redact

    B->>S: GET /gehirn/pulse.json (every 5 seconds)
    S->>P: snapshot (reused for 5 seconds)
    P->>P: heartbeat counters, the tail of events.jsonl, branch tips
    P->>R: the one text line that is shown
    S-->>B: small JSON, 64 KiB at most
    B->>B: firing.js compares it with the last answer
    B->>S: GET /gehirn/work/<id>.json (on a click)
    S->>P: the point id must exist in the snapshot
    P->>R: every step text and every line of the diff
    R-->>P: redacted text, then cut to length
    S-->>B: steps, diff, gates
    B->>B: workwin.js writes them as text
```

The routes, all `GET` except the login:

| Route | Answer |
|---|---|
| `/` | start page: counts of the tasks |
| `/arms` | the wall of running tasks (`?topic=<slug>` filters) |
| `/countdown` | the countdown list |
| `/gehirn` | the graph page, the only page that runs a script |
| `/gehirn/data.json` | points and lines for the script |
| `/gehirn/pulse.json` | the news for firing: counters and the newest event per task, the tip of each repository's branch; no file text except one redacted line |
| `/gehirn/work/<id>.json` | the coding window of one task: steps, last diff, gates; found by the point id from the snapshot, never by a path |
| `/gehirn/card/<id>.json` | the object card of one plan: 14 fields, each with its state and the line it was read from; found by the point id from the snapshot, never by a path; an invented id, a point that is not a plan and a withheld plan get the same 404 |
| `/gehirn/file/<id>` | the text of one point, found by its id in the snapshot, never by a path |
| `/gehirn/<name>` for the names in `boards.STATIC` | the scripts and libraries of the graph page (`gehirn.js`, `brain3d.js`, `firing.js`, `workwin.js`, `live3d.js`, `i18n.js`, `plan-panel.js`, `force-graph.min.js`, `three.module.js`, `three.core.js`, `OrbitControls.js`); nothing else is served as a file, and a file whose hash does not match its pin is not served |
| `/login` | `POST` of the token |

Every page accepts `?mode=night|day|bw|paper|terminal|retro`; the choice is kept in a cookie that holds that one word.

## Design decisions

| Decision | Why | Where it is enforced |
|---|---|---|
| Loopback only, refused by the server class itself | a wrong argument or a later edit cannot open the page to a network | `server.check_address`, the `doctor` command, tests and two mutants |
| A token per start, printed once, kept in memory | no secret on disk, nothing to leak from a backup | `server.new_token`, `server.Auth` |
| Redact, then cut; one door for foreign text | a cut before the redaction leaves the stump of a key | `redact.redact_then_truncate`, `redact.display_text`, mutants "cut before redacting" and "display_text without redaction" |
| Files are read by an allow-list of places, every path component opened with `O_NOFOLLOW` through one module | a link anywhere below the folder cannot pull a foreign file into a page | `fsafe`, `collect.LAYOUT`, mutants `links-are-followed` and `folder-links-followed`; the price is in [SECURITY.md](../SECURITY.md#known-limits) |
| The page reads a file only by a point id from its own snapshot | a visitor never chooses a path | `boards.file_html`, route `/gehirn/file/<id>` |
| One script page, nonce-based CSP, pinned library hash | a missed escape does not run; a swapped library is not served | `server.csp`, `boards.static_asset`, mutants "fixed nonce" and "library pin off" |
| Demo is the real code path on an invented folder | no mock server, no special case in the pages | `demo.py` writes the documented layout and calls `server.serve` |
| The place of a neuron is a formula, with fixed test points | no model file to trust, no random numbers, and a second implementation (another viewer) can prove that it agrees | [BRAIN-LAYOUT.md](BRAIN-LAYOUT.md), `tools/brain_layout_ref.py`, the golden file in `tests/fixtures/` |
| three.js is loaded as a module under the unchanged nonce policy | the policy that protects the graph page does not get weaker for the 3D view | measured in [CSP-3D.md](CSP-3D.md) with a control that must be blocked |
| Firing is computed from the difference of two answers, in a function that draws nothing | it can be tested without a browser, and "nothing changed" gives no pulse | `firing.js`, tests on the transitions |
| A rate limit and a reduced-motion switch on every pulse | no more than three flashes a second on the whole picture, none when the system asks for reduced motion | `firing.js`, tests |
| Poll every 5 seconds, no SSE, no WebSocket | no thread per viewer and no new open connection on the server | `pulse.py`, the route table above |
| The diff is a file the agent writes, not something gehirn computes | the viewer starts no process and parses no git objects | `activity.py`, `fsafe`; a test that searches the source for process calls |
| Steps and diffs are redacted on reading, not on writing | one word list; the writer cannot grow a second one | `activity.redact` call sites, mutant "cut before redacting" for the new paths |
| The writer is a separate command with its own checks | the read-only claim of the server stays true, and the writer can be reviewed alone | `event.py`: the folder must lie under `<root>/tasks/` and must not be a link, one `write` per line, 4 KiB at most |
| Heartbeat age, not the words of the log, colours a lamp | a log can say "running" for hours | `wall.sign_of_life`, `graph.alive_state` |

## What is not here

- **No write path in the server.** It has one `POST`, the login form. The only code that writes into a folder is the separate command `event`, and it writes only
  one kind of line into one file of a task folder.
- **No push stream.** The 3D view asks for news every 5 seconds. There is no SSE, no WebSocket, and nothing a viewer can keep open. The simulated heartbeats of the
  demo are file edits that the next answer picks up. The older pages refresh when a page is requested.
- **No look into a running agent.** gehirn reads files that an agent (or a hook) wrote. It reads no transcript and attaches to no process. A tool
  that an agent uses without a hook is not observed, and the neuron says so.
- **No git process and no git object parser.** Repositories are read as plain files (branch tips, worktrees); a diff exists in the window only because the agent wrote
  `CHANGES.diff`.
- **No stop button.** An agent cannot be paused or stopped from here. That is left out on purpose: it would end the promise that the viewer only reads, and without a watcher
  on the agent's side it would do nothing. Planned as a separate, optional module that is off by default.
- **No replay, no quota display.** Both are planned (a day of events played back fast; a bar for the usage limits of your agents, filled by a file that you
  write). Neither is built.
- **No database, no network client, no configuration file** (the folder is the configuration), no timer-driven collector.
- **No measurement of the speed of the 3D view on your machine.** It draws only when something changes, but how smoothly it does so depends on your graphics hardware; the
  design limits (about 2,000 neurons and 6,000 lines) are goals, not a promise.

Data is collected when a page asks for it. A snapshot older than its time limit (the wall: two minutes, the graph: ten minutes) is shown
once more while a new one is collected behind the view; one older than twice the limit is collected first. Each page says how old its
data is, measured on the clock of the machine that collected it.

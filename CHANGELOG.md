# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project uses [semantic versioning](https://semver.org/) once it leaves preview.

## 0.1.0 (preview)

First public version. It is a cut-down, cleaned-up extract of a tool that had been in daily private use; everything private
was left out, the pieces that remain were moved with their tests, and the data you see in the demo is invented.

### Added

- The plan card: selecting a plan in the graph shows 14 fields (what, where, when, who, origin, purpose, links, progress, target, cost, ETA, confidence, objections,
  missing) in the existing selection panel, each as known, unknown, not applicable, stale or conflicting, with the line it was read from. Read only, from
  `/gehirn/card/<point id>.json` (schema `object-card.v1`); the lines are listed in [the method](docs/METHOD.md#reference-the-folder-gehirn-reads). The folder
  `inputs/<plan>/` is counted by file name and never opened; `Visibility: withheld` leaves the plan itself out completely (no point, line, count or card); a mention of it in the text of another plan that is shown stays visible (the known limit in the method).
- `python3 -m gehirn demo [--live] [--seed N]`: builds an invented project in a temporary folder, serves it, deletes it on exit.
  `--live` simulates agents that write heartbeat lines, one of which goes quiet.
- `python3 -m gehirn serve --root DIR [--port N]`: the same viewer for your own folder in the documented layout.
- `python3 -m gehirn doctor [--root DIR]`: Python version, loopback refusal, script hashes, readable folder; prints `SKIPPED`
  instead of `OK` for anything it could not check.
- Pages: start, wall of running tasks with heartbeat lamps (`/arms`), countdown (`/countdown`), graph with boards (`/gehirn`),
  six view modes.
- The 3D brain, a fourth view on `/gehirn` ([layout contract](docs/BRAIN-LAYOUT.md)): two hemispheres with a cleft, every task a neuron in the cortex, rules, topics,
  repositories and plans deeper in; turn and zoom with the mouse, touch or keyboard; a list of all neurons as the equal alternative; a *Privacy view* switch that replaces names by neutral
  labels; the calm work mode by default, an *Immersive mode* (the brain as a hologram) only when chosen, *Animations off* and a quality setting
  (auto, high, medium, low); nothing is drawn while the tab is hidden; the flat views stay and are the fallback without WebGL. three.js r180 and `OrbitControls` (MIT) are vendored and pinned.
- Firing: a neuron fires when its agent writes a sign of life, a step, a commit or a gate result, or when its lamp changes; at most three flashes a second, none under
  reduced motion. The page asks `/gehirn/pulse.json` every 5 seconds.
- The coding window: the steps of a task and its last diff, read-only and redacted, from `/gehirn/work/<id>.json`; a ring of the six gates around the neuron, with the strength of
  the evidence behind each one.
- The event stream `events.jsonl` (schema `gehirn-event.v1`, [format](docs/EVENTS.md)) and the one command that writes it, `python3 -m gehirn event`; `contrib/git-post-commit`
  and `contrib/claude-code-hook.py` as examples.
- Documentation: [words and data](docs/WORDS.md), [brain layout](docs/BRAIN-LAYOUT.md), [event stream](docs/EVENTS.md), [CSP for three.js](docs/CSP-3D.md), and the section
  "Connect your agents" in the [README](README.md#connect-your-agents).
- Tools: `tools/brain_layout_ref.py` (the layout formula as code, against its golden file) and `tools/csp_probe.py` (three.js under the nonce policy, with controls).
- Language: every page in English and German, with a DE | EN switch in the header of every page; the choice is kept in the cookie `gehirn_lang`
  (set only by the switch). Browser probes in headless Chrome: `tools/brain3d_probe.py` (the 3D view), `tools/workwin_browser_probe.py` (the coding window),
  `tools/lang_probe.py` (the switch) and `tools/integration_probe.py` (the whole page with the live demo: firing, gate rings, a click that opens the coding window,
  privacy view, German).
- The redaction (hide before show, hide before cut), the loopback-only server with a token session and a nonce-based content
  security policy, the collectors, the graph.
- Demo: event streams, diffs and gate files for the invented tasks; `--live` adds steps, commits and gate changes.
- Documentation: [README](README.md), [method](docs/METHOD.md), [architecture](docs/ARCHITECTURE.md), [demo](docs/DEMO.md),
  [security](SECURITY.md).
- Tools: `tools/facts.py` (every measured number in the docs comes from a measurement bound to the code),
  `tools/check_links.py`, `tools/redaction_cases.py` (the table of known redaction gaps against the code), `tools/screenshots.py`,
  `tools/docs_selftest.py` (each of these seen failing on a planted defect).
- Tests: a suite with a recorded target count, and three mutation probes (demo, graph side, redaction and server). The suite needs no private file.
- `tools/blocklist_scan.py`: compares five source files with a private word list kept outside the repository (`GEHIRN_BLOCKLIST`); says "not checked" (exit 2) without a list,
  prints only the file and a number when it finds a listed word (exit 1), never the word. `tests/test_blocklist_decoy.py` proves this with an invented list.
- `tools/embedded_scan.py`: reads what a text scanner cannot: base64 inside text files (decoded and checked with the redaction rules) and the WebAssembly module (pin, no imports, expected exports, strings, and a rebuild from `core/` that must give the same bytes); prints file, line and class, never a value. `tests/test_embedded_scan.py` proves it with planted cases, `tests/mutation_probe_embedded.py` has 20 mutants.

### Changed relative to the private original

- Every visible text, comment and identifier of the public interface is English.
- The folder layout and the heartbeat word are English (`tasks/running/<name>/STATUS.md`, `ALIVE <date> <time>`).
- Routes are English.
- Access is by a token that is made at each start and printed once.
- The word lists of the redaction hold general category words in English and German (never names); the original could also load
  a list of your own patterns from a file, this version cannot.

### Known gaps

- Redaction gaps are listed and measured in [SECURITY.md](SECURITY.md#redaction-is-a-hint-not-a-proof). A set of additional rules
  of the original (national phone numbers, positions with a word between the numbers, degrees and hemisphere letters, names after
  family words, private network names and addresses) is not ported yet.
- Internal names that are still German: the field names of the data between the collectors and the pages (`auftraege`, `zustand`,
  `lebt_alter_min`, `tafeln`, …), the CSS classes and variables of the shared stylesheet (`kachel`, `leise`, `--bg` and so on), and
  the names of test methods and classes. Renaming needs the Python code and the browser script to change in one step; it is planned
  for 0.2 with a reviewed mapping table and the suite and the probes unchanged before and after.
- The gate ring is drawn only for a task whose branch is called exactly `build/<task name>` (or where a `gate` event names the gate); gate files of another shape need an adapter.
- No push stream. The 3D view asks every 5 seconds; the older pages refresh when a page is requested.
- The hooks have been checked with recorded inputs and invented tasks only. The Claude Code hook has not been measured in a live session, and nothing was run against Codex, agy,
  DeepSeek or Qwen; for them tool calls are not observed, and each neuron says so.
- The 3D view was tried in a headless browser, also at the size of a phone with touch emulation; it was not tried on a range of real devices.
- Planned, not built: a replay of the last day, a quota display, a stop button for agents (left out on purpose: it would end the promise that the viewer only reads), the same
  3D view in other viewers that reuse the layout contract.
- The stamp of a heartbeat has no time zone; in the hour when the clocks go back, a remaining time can be off by an hour.
- Tested with CPython on Linux only.
- The version string in `gehirn/__init__.py` still says `0.1.0.dev0`; it is set to `0.1.0` when the release is tagged.

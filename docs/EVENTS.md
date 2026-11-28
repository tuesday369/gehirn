# Event stream (schema `gehirn-event.v1`)

Every task folder may hold `events.jsonl`: one JSON object per line, append-only, written by the agent that works in that folder (or by a hook or a
git hook on its behalf). The control room only reads it. It shows the lines as steps in the coding window, as firing neurons, and as gate rings.
The heartbeat line `ALIVE ...` in `STATUS.md` stays as it is; the stream adds to it.

## One line

```json
{"v":1,"at":"2026-10-25T20:31:10","kind":"tool","agent":"claude-code","src":"hook","name":"Edit","path":"gehirn/cache.py"}
```

Always: `v` (the number 1), `at` (local time `YYYY-MM-DDTHH:MM:SS`, no zone), `kind`, `agent`, `src`.
`agent` is one of `claude-code`, `codex`, `agy`, `deepseek`, `qwen`, `other`. `src` is one of `hook`, `cli`, `git`, `wrapper`, `demo`.

| `kind` | further fields (required unless marked optional) |
|---|---|
| `start` | none |
| `end` | `result`: `done`, `stopped` or `failed` |
| `step` | `text` |
| `tool` | `name` (letters, digits, `_.:-`, at most 60), `path` (optional; relative to the repo, no `..`) |
| `commit` | `repo` (name), `sha` (7 to 40 hex digits), `subject` |
| `test` | `passed`, `total` (whole numbers, `passed <= total`), `red_probe`: `seen` or `not-shown` |
| `gate` | `gate`: `T1` to `T6`, `result`: `pass`, `fail` or `unknown`, `count` (optional text such as `12 of 12`) |
| `error` | `text` |

## Limits

* One line is at most 4096 bytes; the writer refuses a longer one, the reader counts it and never shows a piece of it.
* Every text is at most 300 characters. A path is a text.
* The reader looks only at the last 256 KiB of `events.jsonl` and drops the first line of that window (it may be cut). Replay may also read `events.1.jsonl`.
* The writer renames `events.jsonl` to `events.1.jsonl` at 1 MiB (one generation). It never cuts a file. It creates the file with mode 0600.
* A text with a lone surrogate (a byte that is not UTF-8) is refused by the writer and not accepted by the reader.
* An empty line is skipped, not counted. The writer never writes one; a writer that ignores the lock may leave one behind.
* A line the reader does not understand (not JSON, unknown `kind`, missing or wrong field) is counted as "not recognised" and not shown. An unknown extra key
  is dropped. An `at` more than 5 minutes ahead of the clock of the collector counts as "future".

## What is never written

* No tool input, no shell command, no file content. A `tool` line carries the tool name and, if there is one, the relative path, nothing else.
* No secret: texts are redacted when they are READ (the one door `gehirn.redact`), and the writer does not keep a second word list. Do not write secrets into
  `text` anyway; redaction is a safety net, not permission.

## Writing

`python3 -m gehirn event --root DIR --task DIR --kind step --text "reading the config"` appends one line. The task folder must lie under `<root>/tasks/`
and must not be a link. `GEHIRN_TASK_DIR` names the task folder when `--task` is missing. One line is written with one `write` in append mode, so two
writers at the same time never tear a line. The shared checking door for writer and reader is `gehirn.events.validate_event`.

## Fixtures

`tests/fixtures/events.v1.jsonl` is an invented stream with the six bait secrets of `tests/fixtures/w3d-baits.json` inside the texts, a cut first line, an unknown
kind, a missing field, a line that is not JSON and a line from the future. `events.v1.expect.json` states how many lines count as what. No bait fragment may
appear in any output built from that file.

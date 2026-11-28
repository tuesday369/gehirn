# The coding window: what it reads and what it shows

The window below the 3D brain (it opens when a task neuron is selected) shows what ONE agent does, read only. Its data comes from `GET /gehirn/work/<point id>.json` (behind the login, like
`data.json`). The id is the id of a task point of the current snapshot, never a path: the folder is derived from the snapshot (`tasks/<state>/<name>`).
Any other shape of id gives the plain 404.

## Where the data comes from

| File in the task folder | What it gives | Limits |
|---|---|---|
| `events.jsonl` | the steps (schema `gehirn-event.v1`, see EVENTS.md) | last 256 KiB, last 4000 lines, newest 200 steps shown |
| `CHANGES.diff` | the last change, a unified diff | up to 64 KiB; a bigger file is withheld as a whole |
| `gates/gates-build-<task>.json` (under the root) | the gates T1 to T6 | up to 64 KiB; only when its `branch` is exactly `build/<task>` |

Every file is opened below the root folder with `gehirn.fsafe`: a link anywhere in the path is refused, a FIFO does not block, a huge file is read only
up to its limit. A refused or missing file means "nothing", not an error.

## The answer

`v`, `id`, `name`, `agent`, `l` (lamp: fresh, quiet, old, none) and `la` (minutes since the heartbeat) both as of the snapshot, `stand`,
`observed` (kinds seen among start, end, tool, commit, test), `not_observed` (of tool, commit, test, the ones never seen: a gap must not look like quiet),
`steps` (`at`, `kind`, `art`, `text`), `steps_unrecognised`, `steps_too_long`, `steps_future`, `steps_cut`, `files` (path, added, removed),
`diff` (files, hunks, lines `[sign, text]`, `cut`, `unrecognised_lines`), `gates` (`branch`, six `items` with `gate`, `result`, `count`, `proof`) or null,
`has_stream`. The bytes are ASCII; `<`, `>` and `&` are escaped.

* `art` is `start end read write test tool error step commit gate`; a `tool` step is `read` or `write` by its name from a fixed list, else `tool`.
* An `end` step means that the agent waits (its turn ended), not that the task is finished for good; the window shows the word "waiting" and adds a result word only for `stopped` or `failed`.
* A line that is not an event of this schema is counted, not shown. A line over 4096 bytes is counted and never decoded. A line more than 5 minutes ahead
  of the collector clock is counted as "future" and not shown.
* `proof` of a gate: `proven` = the gate file says a red probe was seen, `reported` = it says the probe was not shown,
  `unknown` = nothing is said (every gate line of the stream is `unknown`: it has no red probe field). It is never guessed from a green result. A known result in the file wins over the stream.
* `gates` is null when neither a file of the exact branch name nor a gate line exists: no ring is drawn. `alder` is not `alder-main`.

## Redaction

All text goes through the one door `redact` before it is cut. The diff is redacted as a WHOLE first (a secret may stand on two lines), then parsed, then each
line is clipped to 240 characters; a line over 4000 characters is replaced as a whole by `(too long)`. The hunk header text after the second `@@` is not kept.
There is no switch and no parameter that turns the redaction off. The redaction is a deny list: the diff shows what it does not know (quoted secret words,
private key blocks, home folders of other systems, VPN addresses, names; measured cases in [SECURITY.md](../SECURITY.md) and
[docs/evidence/redaction-cases.tsv](evidence/redaction-cases.tsv)). The window is meant for your own machine; for screenshots, turn on the privacy view.

## The script

`static/workwin.js` writes foreign text only with `textContent`, takes attribute names from a fixed list, checks the answer once more before drawing, and
animates nothing. `GehirnWorkWin.gateRing(gates)` returns the six segments of the gate ring (form full, cross or empty, a glyph and the proof as a word and a
symbol); an empty list means no ring.

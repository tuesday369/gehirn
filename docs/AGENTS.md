# Connecting agents to the event stream

The control room can show what an agent does while it works: steps, tools, commits, tests, gate results. For that the agent (or something that runs
next to it) writes one line per event into `events.jsonl` in its own task folder; the format is in [EVENTS.md](EVENTS.md). The control room itself only
reads. This page says how each agent is connected, what each one delivers, and, just as important, what is **not** observed.

## The three ways in

| Way | What it is | Who uses it |
|---|---|---|
| `python3 -m gehirn event` | the writer: one command, one line | every agent and every script; the other two ways call it |
| `contrib/claude-code-hook.py` | a Claude Code hook: tool names, session start and end | Claude Code |
| `contrib/git-post-commit` | a git hook: one `commit` line per commit | every agent that commits in a repository that has it |

The writer is the only place of this project that writes into a folder an agent works in, so it is strict. It appends to `<task>/events.jsonl` and to nothing else:

* the task folder must be exactly `<root>/tasks/<state>/<name>` (`<state>` is `running`, `ready` or `done`); it is never created;
* no `..` in the folder text, no link on the way and none in place of the stream file, no second name for it (a hard link), no FIFO, no folder;
* one line is checked with the same door the reader uses (`gehirn.events.validate_event`) and written with one `write` in append mode while holding a lock;
* a full file (1 MiB) is renamed to `events.1.jsonl`, never cut; a half line left by a crashed writer stays a line of its own;
* a refusal exits with status 1, writes **nothing** anywhere and prints a fixed reason word, never a value you passed.

## The environment

| Variable | Meaning |
|---|---|
| `GEHIRN_ROOT` | the folder in the documented layout (`--root`) |
| `GEHIRN_TASK_DIR` | the task folder of this agent (`--task`) |
| `GEHIRN_AGENT` | `claude-code`, `codex`, `agy`, `deepseek`, `qwen` or `other` (git hook only; the other ways name the agent themselves) |
| `GEHIRN_HOME` | optional: the clone of this project, when `gehirn` is not on the import path |

Whoever starts the agent sets `GEHIRN_ROOT` and `GEHIRN_TASK_DIR` for it. Without both, the hooks do nothing, silently.

## Claude Code

The hook turns hook events into lines:

| Claude Code hook event | Line |
|---|---|
| `PostToolUse` | `tool` with the tool name and, for file tools, the path relative to the git root of the working directory |
| `SessionStart` | `start` |
| `SessionEnd` | `end` with result `done` |
| `Stop` | `end` with result `stopped` (the agent waits for you; the next tool line shows it works again) |
| `SubagentStart`, `SubagentStop` | `step` with the fixed words "subagent started" and "subagent stopped" (a subagent ending is not the task ending) |

What the hook never writes: a command, a prompt, a file content, a tool response, a transcript path, the name of a subagent. There is no code path from those
fields to the line, so the promise does not depend on a word list. Tool names come from a fixed list; a tool of an MCP server is written as `mcp`, any other
tool as `other`. A path is written only when it lies below the working directory of the session and that directory is inside a git work tree; it is relative to the root of that
work tree and has no `..`. Without a work tree, or when the root is `/` or the home folder (or a folder above it), the line carries no path: a session started in
your home folder never puts the names of private files on a page.

The hook fails open: if it breaks, it prints a short note on stderr and exits with 0, so a broken hook never stops an agent. A refusal of the writer counts as such a break.

**Installation is a manual step and this repository never does it.** Add the hook to your own Claude Code settings; check the exact shape against the documentation of your version:

```json
{
  "hooks": {
    "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SessionStart": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SessionEnd": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SubagentStart": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}]
  }
}
```

`python3 -I` runs the hook isolated (no `PYTHON*` variables, no user site folder), so only `GEHIRN_HOME` and the clone decide which `gehirn` is loaded.

Then start the session with the two variables set:

```sh
GEHIRN_ROOT=/path/to/root GEHIRN_TASK_DIR=/path/to/root/tasks/running/my-task claude
```

Try it without Claude Code: `echo '{"hook_event_name":"Stop"}' | GEHIRN_ROOT=... GEHIRN_TASK_DIR=... python3 contrib/claude-code-hook.py`.

## Git hook (every agent that commits)

```sh
ln -s /path/to/gehirn/contrib/git-post-commit /path/to/repo/.git/hooks/post-commit
```

After each commit it writes a `commit` line: the name of the repository folder, the full sha of `HEAD` and the first line of the message (cut at 300 characters).
It is written in Python and calls git with an argument list, so a message with quotes or `$(...)` is only text. It never makes a commit fail. Set `GEHIRN_AGENT`
in the environment of the agent so that the line names the right one; without it the line says `other`. If you copy the hook instead of linking it, set `GEHIRN_HOME`.

## Codex, agy, DeepSeek and Qwen: a wrapper and the git hook

These agents are connected from the outside: a few lines around the run, plus the git hook for commits.

```sh
export GEHIRN_ROOT=/path/to/root GEHIRN_TASK_DIR=/path/to/root/tasks/running/my-task GEHIRN_AGENT=codex
python3 -m gehirn event --kind start --agent codex --src wrapper
codex exec "the task"          # or the command of your agent
if [ $? -eq 0 ]; then result=done; else result=failed; fi
python3 -m gehirn event --kind end --agent codex --src wrapper --result "$result"
```

Use `--agent agy`, `--agent deepseek` or `--agent qwen` for the others. A script that runs tests can add a `test` line, a gate runner a `gate` line:

```sh
python3 -m gehirn event --kind test --passed 11 --total 12 --red-probe seen
python3 -m gehirn event --kind gate --gate T4 --result pass --count "12 of 12"
```

Codex has a hook facility of its own. Its event format was not measured for this project, so no tool lines are claimed for it and none are written.

## What each agent delivers (coverage)

"Yes" means the line kind is written without the agent's help. "By call" means the line exists only if a script or the agent itself calls `gehirn event`. "Not observed" means
nothing in this setup can see it, and the control room says so in the panel of the neuron ("not observed: tool") instead of showing a gap that looks like rest.

| Kind | Claude Code | Codex | agy | DeepSeek | Qwen |
|---|---|---|---|---|---|
| `start` | yes (session start) | yes (wrapper) | yes (wrapper) | yes (wrapper) | yes (wrapper) |
| `end` | yes (session end, stop) | yes (wrapper) | yes (wrapper) | yes (wrapper) | yes (wrapper) |
| `tool` | yes (name, path of file tools) | not observed | not observed | not observed | not observed |
| `commit` | yes (git hook) | yes (git hook) | yes (git hook) | yes (git hook) | yes (git hook) |
| `step` | only subagent start and stop | by call | by call | by call | by call |
| `test` | by call | by call | by call | by call | by call |
| `gate` | by call | by call | by call | by call | by call |
| `error` | by call | by call | by call | by call | by call |

What no agent delivers, by design: reasoning, prompts, file contents, command lines and command output. A `tool` line says which tool ran and on which file, never what it did there.
What is also missing: the wrapper sees only the whole run, not its steps, and `commit` needs the git hook in each repository the agent commits in.
A line written by hand with `--text` carries whatever text you give it; the reader redacts texts when it reads them, but do not write secrets there.

## Check it without a real agent

```sh
python3 -m unittest tests.test_w3d_event_writer tests.test_w3d_hooks
python3 -m tests.mutation_probe_event
```

The hook tests feed invented hook inputs, with secret-looking values in every field that could carry content, to the real script and demand that no part of any of
them appears in the stream. The probe breaks the writer and the hooks on purpose, one piece at a time, and demands that the tests turn red.

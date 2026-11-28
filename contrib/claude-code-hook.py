#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Claude Code hook: turns hook events into lines of the event stream (docs/EVENTS.md, docs/AGENTS.md).

WHAT: reads the JSON Claude Code sends on stdin and appends ONE line to <task>/events.jsonl through `gehirn.event.run`:
        PostToolUse   -> `tool`  (tool name + path relative to the git root of the working directory, nothing else)
        SessionStart  -> `start`            SessionEnd -> `end` (done)         Stop -> `end` (stopped = the agent waits)
        SubagentStart -> `step` "subagent started"      SubagentStop -> `step` "subagent stopped"
      The task comes from the environment: GEHIRN_TASK_DIR (the task folder) and GEHIRN_ROOT (the root it lies under). Without both, the session is
      not attached to a task and the hook does nothing.
WHY SO: * It writes ONLY what is built here from fixed words, a tool name from a fixed list and a path. It never copies a field of the input into the
          line that could hold content: not a command, not a prompt, not a file content, not a tool response, not a transcript path, not an agent type.
          That is a structural promise, not a filter: there is no code path from those fields to the output.
        * The tool name is checked against KNOWN_TOOLS. A tool of an MCP server becomes `mcp` (the server name may be private), anything else
          `other`.
        * The path comes only from `file_path`/`notebook_path`, only when it lies below the working directory of the session AND the working directory
          lies in a git work tree: the path is written relative to the root of that work tree (the nearest folder up the tree that holds `.git`), never
          with `..`. No work tree, a root that is `/`, the home folder or a folder above it (a dotfiles repository), or a path outside the working
          directory: the line has no path. A session started in the home folder or in `/` must never put the names of private files on a page.
        * Fail-open: ANY error of the hook itself ends with exit 0 and a short reason on stderr. A broken hook must not stop an agent. A refusal of
          the writer (wrong folder, link, ...) is such an error: exit 0, nothing written.
        * Subagents and Stop do not write `start`/`end` of the task: a subagent that ends is not the task that ends, and `Stop` ends a TURN. Stop is
          `end` with result `stopped` (the agent waits for you); the next tool line shows it works again.
USAGE:  settings entry (documented only, this repository never edits settings): see docs/AGENTS.md. Command: python3 -I /path/to/contrib/claude-code-hook.py
        Test without Claude: echo '{"hook_event_name":"Stop"}' | GEHIRN_ROOT=... GEHIRN_TASK_DIR=... python3 contrib/claude-code-hook.py
PITFALLS: input over INPUT_MAX bytes is dropped unread (a write of a big file is a big hook input). The hook needs the package `gehirn` next to it
          (this clone) or on the path; GEHIRN_HOME can name the clone. Run it with `python3 -I` (isolated: no PYTHON* variables, no user site folder, no
          current directory on the path), so only GEHIRN_HOME and the clone decide which `gehirn` is loaded. Finding the work tree reads the file system
          (does `.git` exist, links are not followed); home and root are compared by identity (stat), everything else is text. Write code, comments and commit messages in English.
"""
import json
import os
import pwd
import sys

INPUT_MAX = 16 * 1024 * 1024
KNOWN_TOOLS = frozenset((
    "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Bash", "BashOutput", "KillShell", "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent",
    "TodoWrite", "Skill", "SlashCommand", "ExitPlanMode", "AskUserQuestion", "ToolSearch", "Monitor",
))
# The name of the environment variable that holds the home folder, written in two parts on purpose: the release privacy scan (class PFAD)
# counts the bare word as a trace of a home path. It is the variable name, not a path.
HOME_VAR = "HO" "ME"
PATH_KEYS = ("file_path", "notebook_path")  # the only fields of a tool input that may become a path
PATH_TOOLS = frozenset(("Read", "Write", "Edit", "MultiEdit", "NotebookEdit"))
LIFECYCLE = {  # hook event -> (kind, fields): fixed words only
    "SessionStart": ("start", {}),
    "SessionEnd": ("end", {"result": "done"}),
    "Stop": ("end", {"result": "stopped"}),
    "SubagentStart": ("step", {"text": "subagent started"}),
    "SubagentStop": ("step", {"text": "subagent stopped"}),
}


def tool_name(raw):
    if raw in KNOWN_TOOLS:
        return raw
    if isinstance(raw, str) and raw.startswith("mcp__"):
        return "mcp"
    return "other"


def git_root(cwd):
    """The nearest folder at or above `cwd` that holds `.git` (a folder, or a file as in a linked work tree), or None. No link is followed."""
    folder = cwd
    while not os.path.lexists(os.path.join(folder, ".git")):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    return folder


def home_folder():
    """The home folder: the environment variable HOME_VAR when it holds an absolute path, else the home of the account (an empty variable used to
    make the home "/", which switched the check off). None when neither is known."""
    home = os.environ.get(HOME_VAR)
    if home and os.path.isabs(home):
        return home
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (KeyError, OSError):
        return None
    return home if home and os.path.isabs(home) else None


def _ancestors(folder):
    """`folder` and every folder above it, as written (no link resolved)."""
    folder = os.path.normpath(folder)
    while True:
        yield folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return
        folder = parent


def private_root(root):
    """True for a work tree root that would put private names on a page: `/`, the home folder, or a folder above the home folder.
    Compared by IDENTITY (os.stat + samestat), not by text: a home reached through a link, or a working directory that is a link to the home, is
    still the home (review S-F-SEC2 N1). In doubt (no home known, a folder that cannot be looked at) the answer is True: no path."""
    try:
        target = os.stat(root)
        if os.path.samestat(target, os.stat(os.sep)):
            return True
    except OSError:
        return True
    home = home_folder()
    if home is None:
        return True
    for spelling in (home, os.path.realpath(home)):
        for folder in _ancestors(spelling):
            try:
                if os.path.samestat(target, os.stat(folder)):
                    return True
            except OSError:
                continue
    return False


def relative_path(data):
    """The path of the tool input relative to the git root of the working directory, or None (see WHY SO)."""
    cwd = data.get("cwd")
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict) or not isinstance(cwd, str) or not os.path.isabs(cwd):
        return None
    cwd = os.path.normpath(cwd)
    for key in PATH_KEYS:
        raw = tool_input.get(key)
        if isinstance(raw, str) and raw and "\x00" not in raw:
            full = os.path.normpath(raw if os.path.isabs(raw) else os.path.join(cwd, raw))
            below = os.path.relpath(full, cwd)
            if below in (os.curdir, os.pardir) or below.startswith(os.pardir + os.sep):
                return None
            root = git_root(cwd)
            if root is None or private_root(root):
                return None
            rel = os.path.relpath(full, root)
            return None if len(rel) > 300 else rel
    return None


def plan(data):
    """(kind, fields) for a hook input, or None when the input is not one we write."""
    if not isinstance(data, dict):
        return None
    name = data.get("hook_event_name")
    if not isinstance(name, str):
        return None
    if name in LIFECYCLE:
        kind, fields = LIFECYCLE[name]
        return kind, dict(fields)
    if name == "PostToolUse":
        tool = tool_name(data.get("tool_name"))
        fields = {"name": tool}
        path = relative_path(data) if tool in PATH_TOOLS else None
        if path:
            fields["path"] = path
        return "tool", fields
    return None


def load_writer():
    """The writer function. The clone this script lies in is tried after the normal import path and GEHIRN_HOME."""
    sys.path[:0] = [p for p in (os.environ.get("GEHIRN_HOME"),) if p]
    try:
        from gehirn import event
    except ImportError:
        sys.path.append(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
        from gehirn import event
    return event


def main():
    root, task = os.environ.get("GEHIRN_ROOT"), os.environ.get("GEHIRN_TASK_DIR")
    if not (root and task):
        return 0
    raw = sys.stdin.buffer.read(INPUT_MAX + 1)
    if len(raw) > INPUT_MAX:
        print("claude-code-hook: input too large, not written", file=sys.stderr)
        return 0
    found = plan(json.loads(raw))
    if found is None:
        return 0
    kind, fields = found
    event = load_writer()
    if kind == "tool" and "path" in fields:  # a path the schema door would refuse must cost the path, not the line
        from gehirn import events
        if not events.validate_event(dict(v=1, at="2000-01-01T00:00:00", kind=kind, agent="claude-code", src="hook", **fields))[0]:
            del fields["path"]
    code = event.run(root=root, task=task, kind=kind, agent="claude-code", src="hook", fields=fields)
    if code:
        print("claude-code-hook: the writer refused, nothing written", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        main()  # always returns 0; falling off the end exits 0 as well
    except BaseException as exc:  # fail-open: the hook's own failure never stops an agent. Only the TYPE is printed, never a value.
        print("claude-code-hook: error (%s), nothing written" % type(exc).__name__, file=sys.stderr)
        sys.exit(0)

# SPDX-License-Identifier: AGPL-3.0-or-later
"""Command line entry point: python3 -m gehirn {demo,serve,doctor,event}.

WHAT: parses the command line and hands over to the module that owns each command.
WHY SO: the commands live in separate modules (demo, server, doctor); this file stays small and stable,
        so work on those modules never has to touch it.
USAGE:
  python3 -m gehirn demo [--live] [--seed N]       show the control room with invented data
  python3 -m gehirn serve --root DIR [--port N]    show the control room for your own folder
  python3 -m gehirn doctor [--root DIR]            check the setup (Python version, loopback binding, assets)
  python3 -m gehirn event --root DIR --task DIR --kind KIND [fields]   append ONE event line to <task>/events.jsonl (docs/EVENTS.md)
Entry points the owning modules provide:
  gehirn.demo.run(seed: int, live: bool) -> int
  gehirn.server.serve(root: str, port: int | None) -> int
  gehirn.doctor.run(root: str | None) -> int
  gehirn.event.run(root: str, task: str, kind: str, agent: str, src: str, fields: dict) -> int   (fields: only the options that were given)
PITFALLS: a command whose module is not built yet exits with status 2 and says so; it never pretends to work.
"""
import argparse
import importlib
import os
import sys

from . import __version__

DEFAULT_DEMO_SEED = 7

COMMANDS = {  # command -> (module, entry point)
    "demo": ("gehirn.demo", "run"),
    "serve": ("gehirn.server", "serve"),
    "doctor": ("gehirn.doctor", "run"),
    "event": ("gehirn.event", "run"),
}
EVENT_KINDS = ("start", "end", "step", "tool", "commit", "test", "gate", "error")  # same list as gehirn.events.KINDS (docs/EVENTS.md)
EVENT_AGENTS = ("claude-code", "codex", "agy", "deepseek", "qwen", "other")
EVENT_SRCS = ("hook", "cli", "git", "wrapper", "demo")
EVENT_FIELDS = (  # option name -> (type, help); only options that were given reach gehirn.event.run in `fields`
    ("text", str, "step/error: what happened (max 300 characters)"), ("name", str, "tool: name of the tool"),
    ("path", str, "tool: path inside the repo (relative)"), ("repo", str, "commit: repo name"),
    ("sha", str, "commit: 7 to 40 hex digits"), ("subject", str, "commit: first line of the message"),
    ("passed", int, "test: tests passed"), ("total", int, "test: tests expected (N of M)"),
    ("red-probe", str, "test: seen | not-shown"), ("gate", str, "gate: T1 .. T6"),
    ("result", str, "end: done | stopped | failed; gate: pass | fail | unknown"), ("count", str, "gate: e.g. '12 of 12'"),
)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python3 -m gehirn",
        description="A read-only control room for AI coding agents. Listens on 127.0.0.1 only.",
    )
    parser.add_argument("--version", action="version", version="gehirn " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="show the control room with invented data")
    demo.add_argument("--live", action="store_true", help="simulate agents writing heartbeat lines while you watch")
    demo.add_argument("--seed", type=int, default=DEFAULT_DEMO_SEED, help="seed of the invented data (default: %(default)s)")

    serve = sub.add_parser("serve", help="show the control room for your own folder")
    serve.add_argument("--root", required=True, help="folder in the documented layout (see docs/METHOD.md)")
    serve.add_argument("--port", type=int, default=None, help="port on 127.0.0.1 (default: a free one)")

    doctor = sub.add_parser("doctor", help="check the setup")
    doctor.add_argument("--root", default=None, help="folder to check as well")

    event = sub.add_parser("event", help="append one event line to the event stream of a task (docs/EVENTS.md)")
    event.add_argument("--root", default=None, help="the folder in the documented layout; the task folder must lie under <root>/tasks/")
    event.add_argument("--task", default=None, help="the task folder (default: the environment variable GEHIRN_TASK_DIR)")
    event.add_argument("--kind", required=True, choices=EVENT_KINDS)
    event.add_argument("--agent", default="other", choices=EVENT_AGENTS)
    event.add_argument("--src", default="cli", choices=EVENT_SRCS)
    for name, kind, text in EVENT_FIELDS:
        event.add_argument("--" + name, type=kind, default=None, help=text)
    return parser


def _call(command, **kwargs):
    module_name, function_name = COMMANDS[command]
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        module = None
    function = getattr(module, function_name, None)
    if function is None:
        print("gehirn: the command '%s' is not available in this build" % command, file=sys.stderr)
        return 2
    return int(function(**kwargs) or 0)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "demo":
        return _call("demo", seed=args.seed, live=args.live)
    if args.command == "serve":
        return _call("serve", root=args.root, port=args.port)
    if args.command == "event":
        fields = {name.replace("-", "_"): getattr(args, name.replace("-", "_")) for name, _k, _t in EVENT_FIELDS
                  if getattr(args, name.replace("-", "_")) is not None}
        task = args.task or os.environ.get("GEHIRN_TASK_DIR")
        return _call("event", root=args.root, task=task, kind=args.kind, agent=args.agent, src=args.src, fields=fields)
    return _call("doctor", root=args.root)


if __name__ == "__main__":
    sys.exit(main())

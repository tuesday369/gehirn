# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the event writer and the agent hooks: every mutant must turn the tests red.

WHAT: copies gehirn/, contrib/, docs/ and tests/ into a scratch folder, checks that the unchanged copy is green, then once per mutant breaks ONE piece of the
      source (a text replacement), counts the hits of the pattern before and after, and runs the writer and hook tests. A mutant counts only when
      the pattern was there exactly once before, was gone after, and the tests turned red.
WHY SO: a test that was never seen red proves nothing, and a mutant that changes nothing proves nothing either. "Hits before 1 / after 0" shows the
        mutation was applied; "green before, red after" shows the tests notice it. The real source is never touched (scratch copy).
USAGE:  python3 -m tests.mutation_probe_event            exit 0 only when every counted mutant is red as expected
PITFALLS: the mutants marked INFO are defences in depth: they may survive because a second defence still holds; they are reported but not counted
          against the "N of M" line. Takes about 10 s per mutant.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUITES = ["tests.test_w3d_event_writer", "tests.test_w3d_hooks"]
CLEAN_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}

# (name, counted, [(file, old text, new text), ...])
MUTANTS = [
    ("follow a linked task folder", True, [("gehirn/event.py", "return fsafe.open_below(task_abs, root_abs, directory=True)",
                                           "return os.open(task_abs, os.O_RDONLY | os.O_DIRECTORY)")]),
    ("follow a linked stream file (dangling link)", True, [("gehirn/event.py", "os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK",
                                                           "os.O_APPEND | os.O_CREAT | os.O_NONBLOCK")]),
    ("write the command into the line", True, [("contrib/claude-code-hook.py", 'PATH_KEYS = ("file_path", "notebook_path")',
                                                'PATH_KEYS = ("file_path", "notebook_path", "command")'),
                                               ("contrib/claude-code-hook.py", "path = relative_path(data) if tool in PATH_TOOLS else None",
                                                "path = relative_path(data)")]),
    ("rotation cuts the file", True, [("gehirn/event.py", "os.rename(NAME, ROTATED, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)", "os.ftruncate(fd, 0)")]),
    ("folder check off", True, [("gehirn/event.py", 'if not (len(rel) == 3 and rel[0] == "tasks" and rel[1] in STATES):', "if False:")]),
    ("line limit off", True, [("gehirn/event.py", "if len(line) > events.LINE_MAX:", "if False:")]),
    ("no append mode", True, [("gehirn/event.py", "os.O_RDWR | os.O_APPEND | os.O_CREAT", "os.O_RDWR | os.O_CREAT")]),
    ("dot-dot allowed in the folder text", True, [("gehirn/event.py", 'if ".." in task.split("/"):', "if False:")]),
    ("hook is not fail-open", True, [("contrib/claude-code-hook.py", "except BaseException as exc:", "except KeyboardInterrupt as exc:")]),
    ("hook lets any tool name through", True, [("contrib/claude-code-hook.py", '    return "other"\n', "    return raw if isinstance(raw, str) else 'other'\n")]),
    ("git hook subject not cut", True, [("contrib/git-post-commit", "[:SUBJECT_MAX]", "")]),
    ("page claims tool lines for Codex", True, [("docs/AGENTS.md", "| `tool` | yes (name, path of file tools) | not observed |", "| `tool` | yes (name, path of file tools) | yes (hook) |")]),
    ("page shows a hook event the hook ignores", True, [("docs/AGENTS.md", '"SubagentStop": [{"hooks"', '"PreCompact": [{"hooks"')]),
    ("INFO lock off", False, [("gehirn/event.py", "            _lock(fd)\n", "            pass\n")]),
    ("inode recheck off", True, [("gehirn/event.py", "            if (named.st_dev, named.st_ino) != (st.st_dev, st.st_ino):\n                continue",
                                        "            if False:\n                continue")]),
    ("hook path relative to the working directory, not the git root", True, [("contrib/claude-code-hook.py", "rel = os.path.relpath(full, root)", "rel = os.path.relpath(full, cwd)")]),
    ("hook finds a git root everywhere", True, [("contrib/claude-code-hook.py", '    while not os.path.lexists(os.path.join(folder, ".git")):', "    while False:")]),
    ("hook accepts a git root that is the home folder", True, [("contrib/claude-code-hook.py", "if root is None or private_root(root):", "if root is None:")]),
    # the old mutant "hook accepts a git root of slash" is equivalent since N1: `/` is an ancestor of the home, so the identity loop refuses it too
    ("hook compares the home by text, not by identity", True, [("contrib/claude-code-hook.py", "os.path.samestat(target, os.stat(folder))",
                                                                "os.path.normpath(root) == folder")]),
    ("stream file created world readable", True, [("gehirn/event.py", "os.O_CLOEXEC, 0o600, dir_fd=folder_fd)", "os.O_CLOEXEC, 0o644, dir_fd=folder_fd)")]),
    ("door accepts a lone surrogate in a text", True, [("gehirn/events.py", 'and SURROGATE_RE.search(value) is None', "")]),
    ("door accepts a lone surrogate in the gate count", True, [("gehirn/events.py", "lambda x: _clean(x) and 0 < len(x) <= COUNT_MAX", "lambda x: isinstance(x, str) and 0 < len(x) <= COUNT_MAX")]),
    ("writer always starts with a line break", True, [("gehirn/event.py", 'if size and os.pread(fd, 1, size - 1) != b"\\n":', "if size:")]),
    ("INFO single-link check off", False, [("gehirn/event.py", "or st.st_nlink != 1", "")]),
]


def scratch():
    folder = Path(tempfile.mkdtemp(prefix="gehirn-mut-"))
    for name in ("gehirn", "contrib", "tests", "docs"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return folder


def run_tests(folder):
    out = subprocess.run([sys.executable, "-m", "unittest", *SUITES], cwd=folder, env=CLEAN_ENV, capture_output=True, text=True, timeout=600)
    red = sorted(set(re.findall(r"^(?:FAIL|ERROR): (\S+)", out.stdout + out.stderr, re.M)))
    summary = re.findall(r"^Ran (\d+) tests", out.stderr, re.M)
    return out.returncode, red, int(summary[0]) if summary else 0


def main():
    base = scratch()
    try:
        code, red, ran = run_tests(base)
        print("baseline: %d tests, %s" % (ran, "green" if code == 0 else "RED %s" % red))
        if code != 0:
            return 1
    finally:
        shutil.rmtree(base, True)
    counted = good = 0
    for name, is_counted, edits in MUTANTS:
        folder = scratch()
        try:
            before = after = 0
            for rel, old, new in edits:
                path = folder / rel
                text = path.read_text(encoding="utf-8")
                before += text.count(old)
                path.write_text(text.replace(old, new), encoding="utf-8")
                after += path.read_text(encoding="utf-8").count(old)
            code, red, ran = run_tests(folder)
        finally:
            shutil.rmtree(folder, True)
        applied = before == len(edits) and after == 0
        verdict = applied and code != 0
        if is_counted:
            counted += 1
            good += verdict
        print("%-46s hits before %d / after %d  tests red %2d  %s" % (name, before, after, len(red), ("red as expected" if verdict else
              ("NOT APPLIED" if not applied else "SURVIVED")) if is_counted else ("red" if verdict else "survived (second defence holds)")))
        for test in red[:4]:
            print("      " + test)
    print("mutants red as expected: %d of %d" % (good, counted))
    return 0 if good == counted else 1


if __name__ == "__main__":
    sys.exit(main())

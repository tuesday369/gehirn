# SPDX-License-Identifier: AGPL-3.0-or-later
"""The writer behind `python3 -m gehirn event`.

WHAT: `run(root, task, kind, agent, src, fields)` appends ONE line of schema `gehirn-event.v1` (docs/EVENTS.md) to <task>/events.jsonl and returns
      the exit code: 0 written, 1 refused (nothing was written anywhere), 2 not available.
WHY SO: the server only reads. Writing is a separate command that an agent calls inside ITS OWN task folder, like it writes its heartbeat line.
        The line is built and checked with gehirn.events.validate_event (the same door the reader uses), so a written line is always readable.
        The command is the only place of this project that writes into a folder an agent works in, so it is small and strict:
        * the task folder must be exactly <root>/tasks/<state>/<name>; no `..` in the text of the path, no link on the way (fsafe opens every
          component with O_NOFOLLOW), the folder is never created;
        * the stream file is opened with O_APPEND|O_NOFOLLOW|O_NONBLOCK (a FIFO cannot hang us), must be a plain file with one name, and the line
          (<= LINE_MAX bytes) goes out with ONE write under the lock, so even a writer that ignores the lock cannot tear it;
        * an exclusive lock on the open file serialises writers; after getting it the writer checks that its file is still THE file of that name
          (a rotation may have happened while it waited), so a rotation can neither lose a line nor replace a newer old generation;
        * rotation at ROTATE_AT is a rename to events.1.jsonl; nothing is ever cut.
        * the stream file is created with mode 0600 (paths and commit subjects are for the owner; the umask can only take bits away).
        The writer does not redact: texts are redacted when they are READ (one word list in gehirn.redact). It never writes a tool input, a
        command or a file content: callers pass only what docs/EVENTS.md lists.
USAGE:  python3 -m gehirn event --root DIR --task DIR --kind step --text "reading the config"
        environment: GEHIRN_ROOT and GEHIRN_TASK_DIR stand in for --root and --task.
PITFALLS: a refusal prints a fixed reason word on stderr and never repeats a value (a refused call must not copy a secret into a log).
          The lock is taken without waiting longer than LOCK_WAIT seconds, so a stuck holder cannot freeze an agent.
          Needs POSIX (flock, dir_fd, O_NOFOLLOW).
"""
import errno
import fcntl
import json
import os
import stat
import sys
import time

from . import events, fsafe
from .collect_wall import STATES

NAME = "events.jsonl"
ROTATED = "events.1.jsonl"
LOCK_WAIT = 2.0  # seconds a writer waits for the lock of the stream file before it gives up
ATTEMPTS = 8  # reopen rounds (a rotation by another writer makes us start again)


class Refused(Exception):
    """The call is refused. The text is a fixed reason word, safe to print."""


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _task_folder(root, task):
    """fd of <root>/tasks/<state>/<name> opened without following a link. Raises Refused."""
    if not isinstance(root, str) or not root or "\x00" in root:
        raise Refused("no-root")
    if not isinstance(task, str) or not task or "\x00" in task:
        raise Refused("no-task")
    if ".." in task.split("/"):
        raise Refused("dot-dot")
    root_abs, task_abs = os.path.abspath(root), os.path.abspath(task)
    rel = os.path.relpath(task_abs, root_abs).split(os.sep)
    if not (len(rel) == 3 and rel[0] == "tasks" and rel[1] in STATES):
        raise Refused("outside-tasks")
    try:
        return fsafe.open_below(task_abs, root_abs, directory=True)
    except OSError:
        raise Refused("not-a-real-folder") from None


def _lock(fd):
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno not in (errno.EAGAIN, errno.EACCES) or time.monotonic() > end:
                raise Refused("busy") from None
            time.sleep(0.002)


def _append(folder_fd, data):
    """Append `data` (one whole line) to the stream file of the folder; rotate first if it is full. Raises Refused or OSError."""
    for _ in range(ATTEMPTS):
        try:
            fd = os.open(NAME, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, dir_fd=folder_fd)
        except OSError as exc:
            raise Refused("not-a-plain-file" if exc.errno in (errno.ELOOP, errno.ENXIO, errno.EISDIR) else "io-error") from None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise Refused("not-a-plain-file")
            _lock(fd)
            try:
                named = os.stat(NAME, dir_fd=folder_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue  # renamed away while we waited
            if (named.st_dev, named.st_ino) != (st.st_dev, st.st_ino):
                continue  # another writer rotated it: start again with the new file
            size = os.fstat(fd).st_size
            if size >= events.ROTATE_AT:
                os.rename(NAME, ROTATED, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
                continue
            if size and os.pread(fd, 1, size - 1) != b"\n":
                data = b"\n" + data  # a crashed writer left half a line: the new line starts on its own
            if os.write(fd, data) != len(data):
                os.ftruncate(fd, size)
                raise Refused("short-write")
            return
        finally:
            os.close(fd)
    raise Refused("busy")


def run(root, task, kind, agent, src, fields):
    root = root if root is not None else os.environ.get("GEHIRN_ROOT")
    try:
        base = {"v": 1, "at": _now(), "kind": kind, "agent": agent, "src": src}
        if set(fields or {}) & set(base):
            raise Refused("field-not-for-kind")  # a caller cannot overwrite the envelope
        obj = dict(base, **(fields or {}))
        ok, value = events.validate_event(obj)
        if not ok:
            raise Refused(value)
        if set(obj) - set(value):
            raise Refused("field-not-for-kind")
        line = (json.dumps(value, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
        if len(line) > events.LINE_MAX:
            raise Refused("line-too-long")
        folder_fd = _task_folder(root, task)
        try:
            _append(folder_fd, line)
        finally:
            os.close(folder_fd)
    except Refused as why:
        print("gehirn event: refused (%s)" % why, file=sys.stderr)
        return 1
    except OSError as exc:
        print("gehirn event: refused (io-error %s)" % errno.errorcode.get(exc.errno, "?"), file=sys.stderr)
        return 1
    return 0

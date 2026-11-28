# SPDX-License-Identifier: AGPL-3.0-or-later
"""Confined reads: a file or folder is opened BELOW a root folder, one path component at a time, and no link is ever followed. READ ONLY.

WHAT: the one place where the collectors touch the file system. `open_regular`, `read_*`, `scan`, `lstat`, `readlink`, `is_folder`, `is_regular`
  and `regular_files` take a path and a root; the path must lie below the root (lexically), and every component below the root is opened with
  `openat` (`dir_fd`) and `O_NOFOLLOW`. A link anywhere below the root, in the middle of a path or at its end, is refused (OSError).
WHY SO:
  * `O_NOFOLLOW` protects only the LAST component of a path. `root/plans -> /elsewhere` was walked into by a plain `open("root/plans/PLAN-x.md")`,
    and a listing of `root/plans` showed the foreign folder. Opening each component relative to the previous one closes that door for good.
  * No check followed by an open (a race): the open itself refuses the link, so nothing can be swapped in between. A listing and a stat go through
    the same directory handle.
  * `O_NONBLOCK`: opening a FIFO for reading does not wait for a writer, so a FIFO named like a file cannot hang a request. A file that is not
    REGULAR (checked on the open handle, not on the path) is refused.
  * Links inside the root that point to another place inside the root are refused too: one rule, no list of exceptions, no realpath to get wrong.
USAGE: `open_regular(path, root)` -> (fd, stat); `read_head(path, n, root)` -> (text, stat, cut); `scan(folder, root)` -> [(name, lstat)] sorted.
  `root=None` means the folder that holds `path`: then only the last component is confined (what `O_NOFOLLOW` alone gave).
PITFALLS: the ROOT itself is opened as given (a link to the root folder is the user's choice). Needs POSIX (`O_NOFOLLOW`, `O_DIRECTORY`, `dir_fd`).
  A path that is not below the root raises `OutsideRoot` (an OSError); callers that catch OSError treat it as "not there".
"""
import errno
import os
import stat

MAX_DEPTH = 32  # folders below a folder that `regular_files` descends into (a real tree is never this deep; there are no links to loop through)


class OutsideRoot(OSError):
    """The path is not below the root folder."""


def _split(root, path):
    """The components of `path` below `root`, found by text alone (no file system call)."""
    rel = os.path.relpath(path, root)
    if rel == os.curdir:
        return []
    parts = rel.split(os.sep)
    if parts[0] == os.pardir:
        raise OutsideRoot(errno.EXDEV, "path is not below the root folder")
    return parts


def contains(root, path):
    """True when `path` lies at or below `root` (by text; links are refused later, at the open)."""
    try:
        _split(root, path)
    except (OutsideRoot, ValueError):
        return False
    return True


def _chain(root, parts, directory):
    """fd of the folder root/parts[0]/...; every component is opened relative to the one before it, without following a link."""
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except ValueError:
        raise OSError(errno.EINVAL, "bad path") from None
    try:
        for i, part in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
            if directory or i < len(parts) - 1:
                flags |= os.O_DIRECTORY
            nxt = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
    except ValueError:
        os.close(fd)
        raise OSError(errno.EINVAL, "bad path") from None
    except BaseException:
        os.close(fd)
        raise
    return fd


def _own_root(root, path):
    return (os.path.dirname(os.path.abspath(path)), path) if root is None else (root, path)


def open_below(path, root=None, directory=False):
    """fd of the file or folder `path` below `root`, opened without following a link. Raises OSError."""
    root, path = _own_root(root, path)
    return _chain(root, _split(root, path), directory)


def open_regular(path, root=None):
    """(fd, stat) of a REGULAR file below `root`: no link followed, no hang on a FIFO. Raises OSError."""
    fd = open_below(path, root)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "not a regular file")
    except OSError:
        os.close(fd)
        raise
    return fd, st


def read_raw(path, maxbytes, root=None):
    """(bytes up to maxbytes + 1, stat) of a REGULAR file. OSError goes to the caller."""
    fd, st = open_regular(path, root)
    with os.fdopen(fd, "rb") as f:
        raw = f.read(maxbytes + 1)
    return raw, st


def read_head(path, maxbytes, root=None):
    """(text of the first maxbytes, stat, cut). Raises OSError (also for a link)."""
    raw, st = read_raw(path, maxbytes, root)
    return raw[:maxbytes].decode("utf-8", "replace"), st, len(raw) > maxbytes


def read_tail(path, maxbytes, root=None):
    """(text of the LAST maxbytes, stat, cut). Dropping a partial first line does not restore missing context."""
    fd, st = open_regular(path, root)
    with os.fdopen(fd, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - maxbytes))
        raw = f.read(maxbytes)
    if size > maxbytes:
        raw = raw.partition(b"\n")[2]
    return raw.decode("utf-8", "replace"), st, size > maxbytes


def read_text(path, maxbytes, root=None):
    """Text of a regular file, or None when it is missing, a link, not regular, unreadable or LONGER than maxbytes (a cut JSON or ref is no data:
    it is refused, not parsed)."""
    try:
        text, _st, cut = read_head(path, maxbytes, root)
    except OSError:
        return None
    return None if cut else text


def scan(path, root=None):
    """[(name, lstat)] of a REAL folder below `root`, sorted by name. The stat of an entry is its own (a link is a link). Raises OSError."""
    fd = open_below(path, root, directory=True)
    try:
        out = []
        with os.scandir(fd) as it:
            for entry in it:
                try:
                    out.append((entry.name, entry.stat(follow_symlinks=False)))
                except OSError:
                    continue  # gone since the listing
        return sorted(out, key=lambda e: e[0])
    finally:
        os.close(fd)


def lstat(path, root=None):
    """The stat of the entry itself (a link is not followed), reached through confined components. Raises OSError."""
    root, path = _own_root(root, path)
    parts = _split(root, path)
    if not parts:
        return os.stat(root)
    fd = _chain(root, parts[:-1], True)
    try:
        return os.lstat(parts[-1], dir_fd=fd)
    finally:
        os.close(fd)


def readlink(path, root=None):
    """The text of a link below `root` (not followed). Raises OSError."""
    root, path = _own_root(root, path)
    parts = _split(root, path)
    if not parts:
        raise OSError(errno.EINVAL, "the root is no link")
    fd = _chain(root, parts[:-1], True)
    try:
        return os.readlink(parts[-1], dir_fd=fd)
    finally:
        os.close(fd)


def is_folder(path, root=None):
    """A REAL folder (a link to a folder is not one). False for anything that cannot be reached."""
    try:
        return stat.S_ISDIR(lstat(path, root).st_mode)
    except (OSError, ValueError):
        return False


def is_regular(path, root=None):
    """A REAL regular file (a link is not one). False for anything that cannot be reached."""
    try:
        return stat.S_ISREG(lstat(path, root).st_mode)
    except (OSError, ValueError):
        return False


def regular_files(path, root=None, _prefix="", _depth=0):
    """Names (relative to `path`, with `/`) of the regular files below a REAL folder, folders below it included; links are left out."""
    root = os.path.dirname(os.path.abspath(path)) if root is None else root
    out = []
    for name, st in scan(path, root):
        if stat.S_ISDIR(st.st_mode):
            if _depth < MAX_DEPTH:
                out.extend(regular_files(os.path.join(path, name), root, _prefix + name + "/", _depth + 1))
        elif stat.S_ISREG(st.st_mode):
            out.append(_prefix + name)
    return out

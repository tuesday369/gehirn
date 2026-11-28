# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check every relative link and image in the Markdown files of this repository against the file tree.

WHAT: finds the links `[text](target)`, images `![alt](target)`, reference definitions `[label]: target` and HTML `href=`/`src=` in
      all *.md files, leaves code blocks and inline code alone, and requires that each relative target exists. A `#fragment` must
      name a heading of the target file (GitHub's rules for the anchor). It also reports pictures in docs/img/ that no page uses.
WHY SO: a dead link is the first thing a visitor finds. External links (http, https, mailto) cannot be checked offline; they are
        counted and listed, not judged, so the number "0 dead of N" never hides that part.
USAGE:  python3 tools/check_links.py [--root DIR] [--list]      exit 0 only when no link is dead and no picture is unused
PITFALLS: the anchor rule is GitHub's (lower case, punctuation dropped, spaces to hyphens, duplicates numbered); another renderer may
          differ. A link inside an HTML block that is not an href/src attribute is not seen.
"""
import argparse
import re
import sys
from pathlib import Path
from urllib.parse import unquote

LINK_RE = re.compile(r"!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REF_RE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?(\S+?)>?(?:\s+.*)?$")
HTML_RE = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
EXTERNAL_RE = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//)")
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
SKIP_DIRS = {".git", "__pycache__"}


def markdown_files(root):
    return sorted(p for p in root.rglob("*.md") if not SKIP_DIRS & set(p.relative_to(root).parts))


def body_lines(text):
    """(line number, line) outside fenced code blocks, with inline code removed."""
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE_RE.match(line)
        if match:
            if fence is None:
                fence = match.group(1)[0]
            elif match.group(1)[0] == fence:
                fence = None
            continue
        if fence is None:
            yield number, re.sub(r"`+[^`]*`+", "", line)


def links_of(text):
    for number, line in body_lines(text):
        found = LINK_RE.findall(line) + HTML_RE.findall(line)
        ref = REF_RE.match(line)
        if ref:
            found.append(ref.group(1))
        for target in found:
            yield number, target


def slug(heading):
    """GitHub's anchor for a heading text (before the numbering of duplicates)."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # a link or image keeps its text
    text = re.sub(r"<[^>]+>", "", text).lower()
    text = re.sub(r"[^\w\- ]", "", text)  # punctuation goes, letters, digits, `_`, `-` and spaces stay
    return text.strip().replace(" ", "-")


def anchors_of(text):
    seen, result = {}, set()
    for _number, line in body_lines(text):
        match = HEADING_RE.match(line)
        if match:
            base = slug(match.group(1))
            count = seen.get(base, 0)
            seen[base] = count + 1
            result.add(base if count == 0 else "%s-%d" % (base, count))
    return result


def check(root, only=None):
    """Returns (checked, dead, external, unused_pictures); `dead` is a list of 'file:line target: reason'.
    `only`, if given, is a function of the relative path (with '/') of a Markdown file: only the links written in files for which it
    is true are checked, and a picture counts as used only by those (the targets of the links may be any file)."""
    files = markdown_files(root)
    anchors = {}
    checked, dead, external, used = 0, [], [], set()
    for path in files:
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(root).as_posix()
        if only is not None and not only(rel):
            continue
        for number, target in links_of(text):
            if EXTERNAL_RE.match(target):
                external.append("%s:%d %s" % (rel, number, target))
                continue
            checked += 1
            where = "%s:%d %s" % (rel, number, target)
            file_part, _, fragment = target.partition("#")
            destination = path if file_part == "" else (path.parent / unquote(file_part)).resolve()
            try:
                destination.relative_to(root.resolve())
            except ValueError:
                dead.append(where + ": points outside the repository")
                continue
            if not destination.exists():
                dead.append(where + ": no such file")
                continue
            used.add(destination)
            if fragment:
                if destination.suffix != ".md":
                    dead.append(where + ": an anchor in a file that is not Markdown")
                    continue
                if destination not in anchors:
                    anchors[destination] = anchors_of(destination.read_text(encoding="utf-8"))
                if unquote(fragment).lower() not in anchors[destination]:
                    dead.append(where + ": no such heading")
    pictures = sorted((root / "docs" / "img").glob("*")) if (root / "docs" / "img").is_dir() else []
    unused = [p.relative_to(root).as_posix() for p in pictures if p.resolve() not in used]
    return checked, dead, external, unused


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--list", action="store_true", help="also print the external links")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    checked, dead, external, unused = check(root)
    for line in dead:
        print("DEAD " + line)
    for name in unused:
        print("UNUSED picture " + name)
    if args.list:
        for line in external:
            print("external (not checked) " + line)
    print("links: %d relative checked in %d file(s), %d dead; %d external not checked; %d unused picture(s)"
          % (checked, len(markdown_files(root)), len(dead), len(external), len(unused)))
    return 1 if dead or unused else 0


if __name__ == "__main__":
    sys.exit(main())

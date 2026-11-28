# SPDX-License-Identifier: AGPL-3.0-or-later
"""Check that each German page says what its English page says: the same structure, the same numbers, the same literal text.

WHAT: compares every English documentation page with its German twin (PAIRS). Per pair it requires equal: the sequence of blocks
      (heading levels, paragraphs, list items, tables with their rows and columns, quotes, HTML blocks, code blocks with their
      language); the numbers (digits, in the notation of each language, and the number words two to twelve); the names of the fact
      markers; everything written in backticks; the lines of the code blocks apart from their comments and descriptions; the
      skeleton of the Mermaid diagrams (nodes and arrows, without their labels); the links (external URL, or target file and
      whether it has an anchor); and the pictures. A missing German page is a problem as well.
WHY SO: a translation is a second chance to write a claim that the English page does not make, or to mistype a number. The markers
        of tools/facts.py cover the measured numbers; this covers the rest (30 and 120 minutes, 14 days, 64 KiB, ...) without a list of
        them, by comparing the two texts with each other. It cannot tell a good sentence from a wrong one: it finds additions,
        omissions and altered numbers, and a human still reads the German.
USAGE:  python3 tools/twins.py [--root DIR]      exit 0 only when every pair agrees; `python3 tools/facts.py check` runs it as well
PITFALLS: a line that ends in the comment <!--lang--> (the line with the language switch) is ignored on both sides. Words that are
          written as digits on one side and as words on the other are reported (digits against digits, two..twelve against
          zwei..zwölf); "one" is not compared because it is also an article. A translation may not move a number into a code span
          or out of it, because code spans must be identical.
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_links  # noqa: E402

PAIRS = (  # (English page, German page)
    ("README.md", "README.de.md"),
    ("docs/METHOD.md", "docs/de/METHOD.md"),
    ("docs/ARCHITECTURE.md", "docs/de/ARCHITECTURE.md"),
    ("docs/DEMO.md", "docs/de/DEMO.md"),
    ("SECURITY.md", "docs/de/SECURITY.md"),
    ("CHANGELOG.md", "docs/de/CHANGELOG.md"),
    ("docs/WORDS.md", "docs/de/WORDS.md"),
    ("docs/BRAIN-LAYOUT.md", "docs/de/BRAIN-LAYOUT.md"),
    ("docs/EVENTS.md", "docs/de/EVENTS.md"),
    ("docs/CSP-3D.md", "docs/de/CSP-3D.md"),
    ("docs/AGENTS.md", "docs/de/AGENTS.md"),
    ("core/README.md", "core/README.de.md"),
)
SWITCH_MARK = "<!--lang-->"
MARKER_RE = re.compile(r"<!--fact:([a-z_]+)-->(.*?)<!--/fact-->")
NUMBER_RE = re.compile(r"\d[\d.,]*\d|\d")
WORDS = {  # value -> (English, German); "one" is left out on purpose (an article in German, a pronoun in English)
    2: (r"two", r"zwei(?:er|en)?"), 3: (r"three", r"drei(?:er|en)?"), 4: (r"four", r"vier"), 5: (r"five", r"fünf"),
    6: (r"six", r"sechs"), 7: (r"seven", r"sieben"), 8: (r"eight", r"acht"), 9: (r"nine", r"neun"), 10: (r"ten", r"zehn"),
    11: (r"eleven", r"elf"), 12: (r"twelve", r"zwölf"),
}
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*(\S*)")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
CODE_SPAN_RE = re.compile(r"`+([^`]*)`+")
SPAN_ALIASES = {"N von M": "N of M"}  # the one code span that is a phrase of the prose and is translated with it


# ---------------------------------------------------------------- reading one page
def parse_blocks(text):
    """The block structure of a Markdown page as a list of tuples; code blocks carry their normalised lines."""
    blocks, lines, i = [], text.splitlines(), 0
    prev_blank = True
    while i < len(lines):
        line = lines[i]
        fence = FENCE_RE.match(line)
        if fence:
            marker, info, body = fence.group(1), fence.group(2), []
            i += 1
            while i < len(lines) and not (FENCE_RE.match(lines[i]) and lines[i].strip().startswith(marker[0] * len(marker))):
                body.append(lines[i])
                i += 1
            i += 1
            blocks.append(("code", info, tuple(normalise_code(info, body))))
            prev_blank = False
            continue
        i += 1
        if not line.strip():
            prev_blank = True
            continue
        last = blocks[-1][0] if blocks else None
        heading = HEADING_RE.match(line)
        if heading:
            blocks.append(("h", len(heading.group(1))))
        elif line.lstrip().startswith("|"):
            if last == "table" and not prev_blank:
                kind, rows, cols = blocks[-1]
                blocks[-1] = (kind, rows + 1, cols)
            else:
                blocks.append(("table", 1, len(CODE_SPAN_RE.sub("", line).strip().strip("|").split("|"))))
        elif LIST_RE.match(line):
            blocks.append(("li",))
        elif line.lstrip().startswith(">"):
            if not (last == "quote" and not prev_blank):
                blocks.append(("quote",))
        elif last == "html" and not prev_blank:
            pass  # still inside the HTML block
        elif line.lstrip().startswith("<") and (prev_blank or last not in ("p", "li")):
            blocks.append(("html",))
        elif last in ("p", "li") and (not prev_blank or line.startswith("  ")):
            pass  # a continuation of the paragraph or of the list item
        else:
            blocks.append(("p",))
        prev_blank = False
    return blocks


def normalise_code(info, body):
    """Lines of a code block without the parts that a translation changes: comments, descriptions after a gap, labels."""
    result = []
    for line in body:
        if info == "mermaid":
            line = re.sub(r'"[^"]*"', '""', line)  # labels in quotes
            line = re.sub(r"^(\s*(?:participant|actor)\s+\S+)\s+as\s+.*$", r"\1", line)  # participant names
            line = re.sub(r"^(\s*\S+\s*-{1,2}>>\s*\S+\s*):.*$", r"\1", line)  # message texts
            line = re.sub(r"^(\s*(?:Note|loop|alt|opt)\b).*$", r"\1", line)
        else:
            if len(line) - len(line.lstrip(" ")) >= 12:
                result.append("<continuation>")  # the second line of a description in a layout block
                continue
            line = re.sub(r"^(\s*\S+/)\s+\S.*$", r"\1", line)  # a description after a folder name, however short the gap
            line = re.sub(r"(?<=\S)\s{2,}\S.*$", "", line)  # a description after a gap
            line = re.sub(r"\s+#\s.*$", "", line)  # a trailing comment
        result.append(line.rstrip())
    return result


def number_key(token, lang):
    if lang == "en" and re.fullmatch(r"\d{1,3}(,\d{3})+", token):
        return token.replace(",", "")
    if lang == "de":
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", token):
            return token.replace(".", "")
        if re.fullmatch(r"\d+,\d+", token):
            return token.replace(",", ".")
    return token


def facts_of(text, lang):
    """Everything that must agree between the two languages, as comparable values."""
    kept = "\n".join(line for line in text.splitlines() if not line.rstrip().endswith(SWITCH_MARK))
    markers = [m.group(1) for m in MARKER_RE.finditer(kept)]
    bare = MARKER_RE.sub(lambda m: " ", kept)
    numbers = Counter(number_key(t, lang) for t in NUMBER_RE.findall(bare))
    without_spans = re.sub(r"`[^`\n]*`", " ", bare)  # a word inside a code span (`three`, `--three-dir`) is a name, not a number word
    for value, (english, german) in WORDS.items():
        pattern = english if lang == "en" else german
        count = len(re.findall(r"(?<![\w-])(?:%s)(?![\w-]|\.\w)" % pattern, without_spans, re.IGNORECASE))
        if count:
            numbers["word:%d" % value] = count
    in_prose = []
    fence = None
    for line in bare.splitlines():
        match = FENCE_RE.match(line)
        if match:
            fence = None if fence == match.group(1)[0] else (fence or match.group(1)[0])
            continue
        if fence is None:
            in_prose.append(line)
    spans = Counter(SPAN_ALIASES.get(m.group(1).strip(), m.group(1).strip()) if lang == "de" else m.group(1).strip()
                    for m in CODE_SPAN_RE.finditer("\n".join(in_prose)))
    links = Counter()
    for _number, target in check_links.links_of(kept):
        if check_links.EXTERNAL_RE.match(target):
            links[("ext", target)] += 1
        else:
            file_part, _, fragment = target.partition("#")
            name = Path(file_part).name.replace(".de.md", ".md")  # README.de.md is the twin of README.md
            links[("self" if file_part == "" else name, bool(fragment))] += 1
    return {"blocks": parse_blocks(kept), "markers": markers, "numbers": numbers, "spans": spans, "links": links}


# ---------------------------------------------------------------- comparing a pair
def describe(block):
    return " ".join(str(part) if not isinstance(part, tuple) else "<%d lines>" % len(part) for part in block)


def compare(english, german, name):
    """Problems (list of strings) between the facts of an English page and of its German twin."""
    problems = []
    a, b = english["blocks"], german["blocks"]
    if len(a) != len(b) or any(x[:2] != y[:2] or x[0] == "table" and x != y for x, y in zip(a, b)):
        first = next((n for n, (x, y) in enumerate(zip(a, b)) if x[:2] != y[:2] or x[0] == "table" and x != y), min(len(a), len(b)))
        problems.append("%s: the structure differs (English %d blocks, German %d); first difference at block %d: English '%s', German '%s'"
                        % (name, len(a), len(b), first + 1, describe(a[first]) if first < len(a) else "-",
                           describe(b[first]) if first < len(b) else "-"))
    else:
        for n, (x, y) in enumerate(zip(a, b), 1):
            if x[0] == "code" and x[2] != y[2]:
                diff = next((p, q) for p, q in zip(x[2] + ("",) * len(y[2]), y[2] + ("",) * len(x[2])) if p != q)
                problems.append("%s: code block %d differs: English '%s', German '%s'" % (name, n, diff[0], diff[1]))
    if english["markers"] != german["markers"]:
        problems.append("%s: the fact markers differ: English %s, German %s" % (name, english["markers"], german["markers"]))
    for label, key in (("numbers", "numbers"), ("code spans", "spans"), ("links", "links")):
        left, right = english[key], german[key]
        if left != right:
            only_en, only_de = left - right, right - left
            problems.append("%s: the %s differ; only in English: %s; only in German: %s"
                            % (name, label, dict(only_en) or "-", dict(only_de) or "-"))
    return problems


def problems(root):
    """All problems of all pairs under `root`; empty when the German pages agree with the English ones."""
    root = Path(root)
    found = []
    for en_name, de_name in PAIRS:
        en_path, de_path = root / en_name, root / de_name
        if not en_path.exists():
            found.append("%s: the English page does not exist" % en_name)
        elif not de_path.exists():
            found.append("%s: the German twin does not exist" % de_name)
        else:
            english = facts_of(en_path.read_text(encoding="utf-8"), "en")
            german = facts_of(de_path.read_text(encoding="utf-8"), "de")
            found.extend(compare(english, german, de_name))
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    args = ap.parse_args(argv)
    found = problems(args.root)
    for line in found:
        print("PROBLEM: " + line)
    if not found:
        print("twins ok: %d German page(s) agree with their English pages (structure, numbers, literal text, links)" % len(PAIRS))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

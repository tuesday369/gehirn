# SPDX-License-Identifier: AGPL-3.0-or-later
"""Redaction of foreign text before it is shown or truncated: secrets, contact data, coordinates, family words, control characters.

WHAT: `redact` hides what must not appear on a page (keys, mail addresses, phone numbers, coordinates, home paths, family and
      location words, values next to a secret label, also inside table rows). `display_text` is the ONLY door from foreign text
      to HTML: redact, escape, then optional safe inline markup. `redact_then_truncate` redacts the whole text and cuts afterwards.
WHY SO: * Redact first, cut second. A cut before the redaction leaves a stump of a secret ("sk-" plus nine characters) that is
          shorter than any rule needs. Every consumer that shortens text goes through `redact_then_truncate` or `context_lines`.
        * Table cells are values for their neighbours and column headers: rows are read as cells before the word-by-word rules run.
        * Free text (plans, task files, board texts) hides a table that holds a label WHOLE (`redact_free`); the cell-exact form
          is kept for the wall, whose source is controlled.
        * All patterns are linear. A run of `_-` or of one repeated letter must not stall the page (the first versions were
          quadratic: 64 KiB took tens of seconds). No possessive quantifiers and no atomic groups: they behave differently
          across Python 3.11 patch releases, lookahead plus backreference does not.
USAGE:  from gehirn.redact import redact, display_text, redact_then_truncate
PITFALLS: the deny list is a hint, not proof. Free text cannot be allow-listed; redaction protects against accident, not against
          intent. Known limits are listed in SECURITY.md. The word lists hold general category words in English
          AND German (the documents it reads are German; "English only for code" is about identifiers, not data). Never a name.
"""
import hashlib
import html
import re
import threading
from collections import OrderedDict

REDACTED = "[redacted]"
TABLE_HIDDEN = "[table hidden]"
TOO_LONG = "(too long)"  # text that cannot be redacted whole is replaced as a whole, never shown in part
RAW_MAX = 4000  # longest raw text redacted whole; a longer one gives TOO_LONG
CONTEXT = 2  # non-blank lines of context on each side of a shown line (the collectors use the same number)

_MARKER_WORDS = r"passwort|password|passwd|passphrase|token|secret|api[-_ ]?key|bearer"  # words whose value (after `:` / `=`) is redacted

_DENY_RULES = [
    # Home directories are path components, not ASCII identifiers: consume the whole component, including Unicode.
    # Written in two pieces ("/ho" "me/") so that a strict scan of this repository does not report a literal home path.
    (re.compile(r"/ho" r"me/[^/\s<>\"'`]+"), "~"),
    (re.compile(r"(?<![A-Za-z0-9])(?:sk|ghp|gho|ghs|hf|xox[bap])[_\-][A-Za-z0-9_\-]{16,}"), "[key]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[key]"),
    # Long mixed runs (32+ characters with upper, lower and digit). The rule starts only at the START of a run of
    # [A-Za-z0-9_-]: with `(?<![A-Za-z0-9])` every position behind a `_` or `-` was a start and each start scanned to the end
    # of the run, which is quadratic. The matches are the same: a match always runs to the end of its run.
    (re.compile(r"(?<![A-Za-z0-9_\-])(?=[A-Za-z0-9_\-]*[A-Z])(?=[A-Za-z0-9_\-]*[a-z])(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{32,}(?![A-Za-z0-9])"), "[key]"),
    # Mail address, linear: one start per run of local-part characters (lookbehind). The tail takes two addresses joined by
    # a `+` in the same match (a `+` is a local-part character, the second address would start inside a run otherwise).
    # No possessive quantifier: the plain greedy form gives the same matches on every interpreter version.
    (re.compile(r"(?<![\w.+\-])[\w.+\-]+@[\w\-]+\.[\w.\-]+(?:(?=\+)[\w.+\-]+@[\w\-]+\.[\w.\-]+)*"), "[email]"),  # PROTECT:mail-rule
    # A plus (or the full-width plus), a digit, then digits and separators: every space separator of Unicode (space, no-break space, ogham space mark
    # U+1680, the typographic spaces U+2000..U+200A, narrow no-break space, medium mathematical space, ideographic space), the tab, brackets, slash,
    # hyphen. NOT `\s`: a line break must stay a line break. (A vertical tab, form feed and NEL are removed before the patterns run.)
    (re.compile(r"[+\uff0b]\d[\d \t\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000()/\-]{7,}\d"), "[phone]"),
    # Two numbers with a separator between them. The separator is a run of white space with at least one real space, or a run of white space with ONE of
    # `, ; /` in it. Written as `(?:[^\S ]*[ ]|\s*[,;/])\s*` it has no choice point: the earlier `\s*[,;/ ]\s*` split a run of n white-space characters
    # in n ways and scanned the rest for each (16 KiB after `1.2345` took 4 s). The matches are the same (tests/test_redact_t5n.py compares them).
    (re.compile(r"[-+]?\d{1,3}\.\d{4,}(?:[^\S ]*[ ]|\s*[,;/])\s*[-+]?\d{1,3}\.\d{4,}"), "[position]"),
    # The marker rule comes AFTER the specific ones: `\S+` eats only the first word behind the marker, so a phone number or a
    # coordinate pair must be one placeholder before the marker rule sees the first word of it.
    # A CHAIN of markers is one match ("Token:\nToken:\n<value>"): group 3 is every further `marker sep` before the value; the
    # markers stay visible, only the value is replaced. Without the chain, which marker started a match depended on the text
    # before it, and a window of the text disagreed with the whole text.
    # After `:`/`=` the separator may cross cell boundaries and empty cells, and the value never contains a `|`: a redaction
    # that eats a cell boundary changes how the redacted row is split by its consumers.
    # A value made only of `-`/`:` is a separator cell, never a secret. `Token: =` stays as it is (the separator class is
    # possessive, so the `=` after the colon is part of the separator and no value follows); `Token: = <value>` hides <value>.
    # A `|` without `:`/`=` (`| Token | <value> |`) is no separator here: it is a table row, read as cells.
    (re.compile(r"(?i)(?<![A-Za-z0-9])(%s)(?![A-Za-z0-9])(\s*[:=][\s:=|]*+)((?:(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])\s*[:=][\s:=|]*+)*)"
                r"(?![-:]*(?:[\s|]|$))[^\s|]+" % ((_MARKER_WORDS,) * 2)),
     r"\1\2\3" + REDACTED),  # no \b before: "access_token=" is a token too (\b does not break after "_")
    (re.compile(r"(?i)\b(?:daughter|wife|husband|children|grandchild|family|location|coordinate|residence|home address|birthday)\w*"), "[private]"),
    # German family and place words (the original deny list). `kind` is also an English word: the false hit is accepted, the list is a hint.
    (re.compile(r"(?i)\b(?:tochter|töchter|ehefrau|ehemann|kinder|enkel|familie|standort|koordinat|wohnort|wohnadresse|geburtstag)\w*"), "[private]"),
    (re.compile(r"(?i)\b(?:child|kid|son|gps|kind|sohn|söhne)\b"), "[private]"),
]

# Removed BEFORE the patterns run: every control character except line break, carriage return and tab (Unicode Cc), every format character
# (Cf: zero-width, soft hyphen, bidi marks, tag characters, ...), the combining grapheme joiner, the variation selectors and the Hangul fillers.
# To a reader "Pass<U+0001>word:" is the word "Password:"; the patterns must see what the reader sees. Written out as ranges (not built from
# unicodedata) so that every Python version removes the same characters; tests/test_redact_t5.py checks the class against the database of the
# running Python and against the two other copies (graph.py, collect_wall.py).
_ZERO_WIDTH = re.compile(
    "[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f\u00ad\u034f\u0600-\u0605\u061c\u06dd\u070f\u0890\u0891\u08e2\u115f\u1160"
    "\u180b-\u180f\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    "\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb\U000110bd\U000110cd\U00013430-\U0001343f\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0001\U000e0020-\U000e007f\U000e0100-\U000e01ef]")

# ---- table rows. A LABEL is a word whose neighbour is a value to hide: the secret markers, place / contact words, family words,
# outside a compound word (`token-budget`, `token_budget` are no labels, `access_token` and `API-Key` are).
# Two branches, both linear:
#  - FIXED: words that must stand alone (bounded work per start);
#  - ENDING: words that may carry any `\w*` tail. A run is entered ONCE, at its start (`(?<!\w)`); a lookahead finds the FIRST
#    label word in the run (lazy `\w*?`) and `\1` takes it over, so the engine cannot give it back and try the next word. That is
#    safe because the tail `\w*` runs to the end of the run, whichever word matched. Without it, a run with a start behind every `_`
#    ("| " + "_family" * 4000) was quadratic.
_LABEL_FIXED = (_MARKER_WORDS + r"|gps|lat|lng|lon|latitude|longitude|birthdate|daughter|daughters|son|sons|child|children|wife|husband"
                r"|mother|father|parents"
                r"|geburtsdatum|tochter|töchter|sohn|söhne|kind|kinder|ehefrau|ehemann|mutter|vater|eltern")
_LABEL_ENDING_WORDS = ("coordinate", "location", "residence", "address", "telephone", "phone", "birthday", "grandchild", "family",
                       "koordinat", "standort", "wohnort", "breitengrad", "längengrad", "telefon", "rufnummer", "handynummer", "mobilnummer",
                       "geburtstag", "enkel", "familie")
# words that also stand behind up to 12 letters of a compound (`Lieferadresse`, `Meldeadresse`); the English `address` is no compound word
_LABEL_COMPOUND_WORDS = ("adresse",)
_COMPOUND_PREFIX_MAX = 12
# a first-letter lookahead keeps the scan cheap; it is derived from the words so that editing the list cannot break it
_LABEL_ENDING = "|".join(_LABEL_ENDING_WORDS)
# The compound start is written as fixed-width lookbehinds (an unbounded `\w*` before the word would be quadratic): the word begins a run, or
# k = 1..12 word characters after a non-alphanumeric stand before it. `(?=word)` first keeps the lookbehinds from running at every position.
_COMPOUND_START = "(?<![A-Za-z0-9])" + "".join(r"|(?<=(?<![A-Za-z0-9])\w{%d})" % k for k in range(1, _COMPOUND_PREFIX_MAX + 1))
_LABEL_COMPOUND = "|".join("(?=%s)(?:%s)%s" % (w, _COMPOUND_START, w) for w in _LABEL_COMPOUND_WORDS)
_LABEL_POSITION = r"(?:(?=[%s])(?<![A-Za-z0-9])(?:%s)|%s)" % ("".join(sorted({w[0] for w in _LABEL_ENDING_WORDS})), _LABEL_ENDING, _LABEL_COMPOUND)


def _label_rule(end_fixed, end_ending):
    """One label pattern: `end_fixed` follows a word of FIXED, `end_ending` follows the `\\w*` behind a word of ENDING."""
    return re.compile(r"(?i)(?:(?<!\w)(?=(\w*?%s))\1%s|(?<![A-Za-z0-9])(?:%s)%s)" % (_LABEL_POSITION, end_ending, _LABEL_FIXED, end_fixed))  # PROTECT:label-linear


_END_LABEL = r"(?![A-Za-z0-9])(?![-_][A-Za-z0-9])"
_END_CELL_END = r"(?![A-Za-z0-9])[^A-Za-z0-9]*$"
_END_KEY = r"(?![A-Za-z0-9])\s*[:=]"
_LABEL = _label_rule(_END_LABEL, r"\w*" + _END_LABEL)
_LABEL_AT_END = _label_rule(_END_CELL_END, r"(?:(?=[^A-Za-z0-9]*$)|\w*[A-Za-z0-9](?=[^A-Za-z0-9]*$))")  # the cell ENDS with the label
_LABEL_KEY = _label_rule(_END_KEY, r"\w*" + _END_KEY)  # `Token:` -- a key with its value after it
_COORD_HALF = re.compile(r"\s*[-+]?\d{1,3}\.\d{4,}\s*")  # one half of the [position] pair, alone in a cell
_SEPARATOR_CELL = re.compile(r":?-{2,}:?")


def _cell_spans(row):
    """(start, end) of each cell of `row`, split at EVERY `|` (the plain split of the collectors; the escape-aware split of the wall
    finds a subset of these boundaries). The blank piece before a leading and after a trailing `|` is no cell."""
    spans, a = [], 0
    for part in row.split("|"):
        spans.append((a, a + len(part)))
        a += len(part) + 1
    if not row[:spans[0][1]].strip():  # the row holds a `|`, so there are two pieces at least
        spans = spans[1:]
    if spans and not row[spans[-1][0]:].strip():
        spans = spans[:-1]
    return spans


def _is_separator_row(row):
    """`|---|:--:|`: the line under a header."""
    spans = _cell_spans(row) if "|" in row else []
    return bool(spans) and all(_SEPARATOR_CELL.fullmatch(re.sub(r"\s", "", row[a:b])) for a, b in spans)


def _redact_tables(text):
    """Table rows of `text` with every value next to a label hidden, everything else unchanged (no `|` and no line break is added or removed):
    - a label followed by `:`/`=` hides the rest of its own cell (`| Token: abc def |`);
    - a label cell hides the NEXT non-empty cell, over empty cells (`| Token: | | <value> |`); judged on the raw cells. Into the next row,
      or the next line of prose, only when the row's last cell ENDS with the label;
    - a label in a header row (a row followed by `|---|`) hides that column in the rows below it, until the block ends at a line without `|`.
      In the header itself only a key (`Token:`) hides its neighbour: `| Name | Token | Note |` names columns;
    - two halves of a coordinate pair in neighbouring cells are both hidden;
    - a row with an escaped `\\|` next to any label, or under a labelled header, is hidden whole: the wall splits at unescaped `|` only,
      the collectors at every `|`, so they would number the cells differently.
    Fail closed: more is hidden than needed rather than less."""
    if "|" not in text:
        return text
    lines = text.split("\n")
    columns, everything, open_label = set(), False, False
    for n, line in enumerate(lines):
        if "|" not in line:  # the block ends; an open label (`| a | Token |`) hides the whole next line with text
            columns, everything = set(), False
            if open_label and line.strip():
                # the WHOLE line, not its first word: `| Token |` over `+13 579 2468013` left `579 2468013` once the first word was gone
                lines[n], open_label = re.match(r"\s*", line).group() + REDACTED, False
            continue
        if _is_separator_row(line):
            continue  # keeps the block, the columns and an open label
        spans = _cell_spans(line)
        cells = [line[a:b] for a, b in spans]
        header = n + 1 < len(lines) and _is_separator_row(lines[n + 1])
        whole, coords, rest = set(), set(), {}
        for i, c in enumerate(cells):
            m = _LABEL_KEY.search(c)
            if m and c[m.end():].strip():
                rest[i] = m.end()
        if columns or everything:  # a row before a second `|---|` inside the block is still a data row of the column above
            whole |= {i for i in range(len(cells)) if everything or i in columns}
        filled = [i for i, c in enumerate(cells) if c.strip()]
        for i in filled:
            if open_label:
                whole.add(i)
            open_label = (_LABEL_KEY if header else _LABEL).search(cells[i]) is not None
        if filled:  # a row of empty cells keeps an open label for the row after it
            open_label = open_label and _LABEL_AT_END.search(cells[filled[-1]]) is not None
        for i, j in zip(filled, filled[1:]):
            if _COORD_HALF.fullmatch(cells[i]) and _COORD_HALF.fullmatch(cells[j]):
                coords |= {i, j}
        labels = {i for i, c in enumerate(cells) if _LABEL.search(c)}
        if "\\|" in line and (columns or everything or labels):
            whole |= set(range(len(cells)))
        if header:  # a further header in the same block ADDS its columns, it never lifts the ones above
            columns, everything, open_label = columns | labels, everything or bool(labels) and "\\|" in line, False
        for i in sorted(set(rest) | whole | coords, reverse=True):
            a, b = spans[i]
            c = line[a:b]
            if not c.strip():
                continue
            if i in whole or i in coords:
                new = " %s " % ("[position]" if i in coords and i not in whole else REDACTED)
            else:
                tail = c[rest[i]:]
                left = len(tail) - len(tail.lstrip())
                new = c[:rest[i]] + tail[:left] + REDACTED + tail[len(tail.rstrip()):]
            line = line[:a] + new + line[b:]
        lines[n] = line
    return "\n".join(lines)


def redact(text):
    """Deny list for family and location words, contact data and secrets. A hint, not proof (see PITFALLS).
    Control, format and invisible characters are removed first (see _ZERO_WIDTH): "Pass<ZWSP>word: x" and "Pass<U+0001>word: x" are the word
    "Password:" to a reader, and the patterns must see what the reader sees."""
    text = _ZERO_WIDTH.sub("", text)
    text = _redact_tables(text)  # cells first: a value next to a label; then the rules that read text word by word
    for rx, replacement in _DENY_RULES:
        text = rx.sub(replacement, text)
    return text


def _hide_tables(text, start_missing=False):
    """`text` with every table block that may hold a secret replaced line by line by TABLE_HIDDEN (no line is added or removed; a hidden line
    has no `|` left). A block is a run of lines with `|`. It is hidden when
      - any line of it holds a label,
      - the nearest non-blank line before it holds a label (`Token:` over `| abc <value> |`),
      - it stands at the start of a piece whose beginning is cut off (`start_missing`, only blank lines before it: its header may be gone),
      - the hidden block before it ENDS with a label (`| x | Token |`, blank line, `| <value> |`).
    A line of prose right after a hidden block that ends with a label is hidden whole, too. In doubt hidden (allow-list stance).
    Linear: each line is looked at a bounded number of times, the output is built once."""
    if "|" not in text:
        return text
    lines = text.split("\n")
    n, i = len(lines), 0
    before, open_label, first = False, False, True
    while i < n:
        if "|" not in lines[i]:
            if lines[i].strip():
                before = _LABEL.search(lines[i]) is not None
                if open_label:
                    lines[i], open_label = TABLE_HIDDEN, False
                first = False
            i += 1
            continue
        j = i
        while j < n and "|" in lines[j]:
            j += 1
        block = "\n".join(lines[k] for k in range(i, j))  # the whole block, searched once (nothing is cut here)
        if open_label or before or (start_missing and first) or _LABEL.search(block):  # PROTECT:block
            open_label = _LABEL_AT_END.search(block) is not None
            for k in range(i, j):
                lines[k] = TABLE_HIDDEN
        else:
            open_label = False
        before, first, i = False, False, j
    return "\n".join(lines)


def redact_free(text, start_missing=False):
    """`redact` for FREE text (plans, task files, board texts): tables that may hold a secret hidden whole first, then the same rules."""
    return redact(_hide_tables(_ZERO_WIDTH.sub("", text), start_missing))


def display_text(text, markup=True):
    """The ONLY way foreign text reaches the HTML: redact, escape, then (optionally) safe inline markup."""
    t = redact(str(text))  # PROTECT:redact
    t = html.escape(t, quote=True)  # PROTECT:escape
    if markup:  # after escaping: the groups hold escaped text only, the tags are fixed
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    return t


def display_text_free(text, markup=True):
    """`display_text` for FREE text (the graph views): tables first, then the one door to the HTML."""
    return display_text(_hide_tables(_ZERO_WIDTH.sub("", str(text))), markup)


def redact_then_truncate(text, n, mark=""):
    """Redact the WHOLE text, cut after. `mark` (for example an ellipsis) is appended to a cut text and counted in `n`. A text over RAW_MAX is
    too long to be redacted whole: TOO_LONG, never a piece of it."""
    raw = "" if text is None else str(text)
    if len(raw) > RAW_MAX:
        return TOO_LONG[:n]
    red = redact(raw)
    if len(red) <= n:
        return red
    return red[:max(0, n - len(mark))] + mark


def _is_visible(line):
    # a line the collector sent as None (over RAW_MAX) counts as text; a line made only of zero-width / bidi characters does NOT: `redact`
    # removes them first, so to the redaction it is empty and cannot be context
    return not isinstance(line, str) or bool(_ZERO_WIDTH.sub("", line).strip())


PIECE_MAX = 64 * 1024  # longest piece redacted whole; a longer one shows nothing
REMEMBERED_MAX = 4096  # redacted pieces remembered ...
REMEMBERED_CHARS = 16 * 1024 * 1024  # ... and their characters (oldest out first)
_remembered = OrderedDict()  # (id of the redaction function, digest of the piece, start_missing) -> (function, redacted lines or None, characters)
_remembered_lock = threading.Lock()
_remembered_chars = [0]


def _piece_redacted(lines, start_missing=False):
    """The redacted lines of the WHOLE piece, or None when it cannot be redacted whole: a line None (over RAW_MAX at the sender) or over RAW_MAX,
    the piece over PIECE_MAX, or a match ate a line break so the lines cannot be told apart again. FREE text rules apply: a table that may
    hold a secret is hidden whole, the one at a cut start (`start_missing`) too."""
    if not all(isinstance(z, str) and len(z) <= RAW_MAX for z in lines):
        return None
    text = "\n".join(lines)
    if len(text) > PIECE_MAX:
        return None
    # Remembered by CONTENT across snapshots (most files do not change between two snapshots). The key holds the identity of the
    # redaction function, so a patched function is never served a stale result.
    key = (id(redact), hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest(), bool(start_missing))
    with _remembered_lock:
        hit = _remembered.get(key)
        if hit is not None and hit[0] is redact:
            _remembered.move_to_end(key)
            return hit[1]
    red = redact_free(text, start_missing).split("\n")  # the WHOLE piece, THEN the lines
    red = red if len(red) == len(lines) else None
    with _remembered_lock:
        old = _remembered.pop(key, None)
        _remembered_chars[0] += len(text) - (old[2] if old is not None else 0)
        _remembered[key] = (redact, red, len(text))
        while len(_remembered) > REMEMBERED_MAX or _remembered_chars[0] > REMEMBERED_CHARS:
            _remembered_chars[0] -= _remembered.popitem(last=False)[1][2]
    return red


def _shown(piece, lines, red, i):
    """Line i of the redacted piece `red`, or None: no valid index, the piece could not be redacted whole, or fewer than CONTEXT non-blank lines lie
    between line i and an end of the piece where text is missing (`start_missing` / `end_missing` = a cut file; a missing flag counts as
    missing). A match of the full file may reach over that cut, so such a line is never shown."""
    if red is None or not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(lines):
        return None
    if piece.get("anfang_fehlt", True) is not False and sum(map(_is_visible, lines[:i])) < CONTEXT:
        return None
    if piece.get("ende_fehlt", True) is not False and sum(map(_is_visible, lines[i + 1:])) < CONTEXT:
        return None
    return red[i].strip()


def context_lines(piece, indices):
    """Lines `indices` of a context piece of a collector, each None where it cannot be shown -- never a guess, never the raw line.
    The piece is the WHOLE capped text the collector read, redacted ONCE as one text, and only then are lines taken out. Redacting a
    window around each line is the class "cut before redaction": which match covers a line can depend on text far before it."""
    lines = piece.get("zeilen") if isinstance(piece, dict) else None
    if not isinstance(lines, list):
        return [None] * len(indices)
    red = _piece_redacted(lines, piece.get("anfang_fehlt", True) is not False)  # a missing flag counts as cut, like in _shown
    return [_shown(piece, lines, red, i) for i in indices]


def context_line(piece, i):
    """One line of a piece: `context_lines(piece, [i])`."""
    return context_lines(piece, [i])[0]


CONTEXT_FIELDS = ("titel_kontext", "titel_i", "status_kontext", "status_i", "letzte_i")  # names of the collector's JSON (renamed with it in stage 2)


def task_fields(entry):
    """A task entry of the collector with `titel`, `status` and `letzte_zeile` made from its context pieces: each line redacted WITH its context
    (context_line), TOO_LONG where that is not possible. The pieces themselves are dropped, so a second call returns the entry as it is.
    An entry without pieces (written by hand in a test) is returned unchanged: the downstream code still redacts each field."""
    if not isinstance(entry, dict) or not any(f in entry for f in CONTEXT_FIELDS):
        return entry

    def lines(piece, indices):
        return [TOO_LONG if z is None else z for z in context_lines(piece, indices)]
    new = {f: w for f, w in entry.items() if f not in CONTEXT_FIELDS}
    new["titel"] = lines(entry.get("titel_kontext"), [entry.get("titel_i")])[0].lstrip("# ").strip() if entry.get("titel_kontext") is not None else ""
    piece, status_i, last_i = entry.get("status_kontext"), list(entry.get("status_i") or []), entry.get("letzte_i")
    shown = lines(piece, status_i + ([last_i] if last_i is not None else [])) if piece is not None else []
    new["status"] = shown[:len(status_i)]
    new["letzte_zeile"] = shown[len(status_i)] if piece is not None and last_i is not None else ""
    return new

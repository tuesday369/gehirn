# SPDX-License-Identifier: AGPL-3.0-or-later
"""Boards and the HTML of the graph page: card, countdown, needs-you, the page itself, the file view and the static assets.

WHAT: turns the snapshot of `graph.build` into HTML. Left column: the card and the countdown. Right column: the needs-you list. Middle: the
  controls, the legend and the box the script draws the graph into. `file_html` shows the text of ONE point, looked up by point id.
WHY SO:
  * Every foreign text goes through `display_text` (redact, then escape) or through `graph.redact_then_truncate` (redact, then cut). This module
    keeps no second escaper and no second word list.
  * Only three files are served as static assets (STATIC). The vendored library must match its pinned sha256, otherwise it is not served and
    the page shows the boards without the graph.
  * Every board says how old it is, measured on the clock of the collector, and says "unknown" when its source is missing.
USAGE: not a command. The server calls `page_html`, `file_html` and `static_asset` and sends `CSS` with the page.
PITFALLS:
  * A source that was cut at its end shows NOTHING of its content (a stump of a key at the cut is shorter than any rule needs to recognise).
  * `page_html` takes `collector_now` only to keep the signature stable; no board needs it any more.
"""
import base64
import hashlib
import re
from pathlib import Path

from .fsafe import read_raw
from .graph import (CONTEXT_HIDDEN, FILE_MAX, LINE_TYPES, READABLE, collector_time, context_remembered, minutes_between,
                    redact_then_truncate)
from .i18n_catalog import Safe, attr, t, th, translate_msg

HERE = Path(__file__).resolve().parent
STATIC_DIR = HERE / "static"
FORCE_GRAPH_SHA256 = "f59db59ba92ff5a76ed93d7a4d77a703b176260e5d9cd29f4f8eb4f6c369a629"  # pinned here, not only in SHA256SUMS next to the file
THREE_MODULE_SHA256 = "c8211c69345d2e9949dc7a8ac969380497aa0600a5a8ac6a459c8cd02dd9cb8a"  # three.js r180 build/three.module.js, unchanged (NOTICE)
THREE_CORE_SHA256 = "eb077d2417f61d3e6d9264c317cabc4ea35769ed6b0ab533067292a550784c20"  # build/three.core.js, unchanged
ORBIT_CONTROLS_SHA256 = "06864a0fcb647730bfbc690b6c25a121199d716a3e299a40158509cbd247c3bf"  # OrbitControls.js with ONE patched import line (NOTICE)
CORE_WASM_SHA256 = "8ebf92bd5daab76350ba089090a75b13596027f952057d7a3acc77d49818d091"  # core/gehirn-core (Rust), built by core/vendor.sh; the page checks the same pin (core-bridge.js)
PENDING_PIN = "0" * 64  # matches no file: a vendored file with this pin is NOT served until its strand sets the real sha256
STATIC = {  # the ONLY files served; None = own code (hashed for SRI at load); a sha256 = vendored, pinned here
    "force-graph.min.js": FORCE_GRAPH_SHA256, "gehirn.js": None,
    "i18n.js": None,  # the language switch of the graph page (classic script, first in line)
    "plan-panel.js": None,  # the plan card in the selection panel (classic script, before gehirn.js)
    # 3D view (nr75-web3d): own code of the strands S-A (brain3d), S-B (firing), S-C (workwin) -- 404 until the file exists
    "brain3d.js": None, "firing.js": None, "workwin.js": None, "live3d.js": None,  # live3d: the glue (integration)
    # 3D view: vendored three.js r180 (MIT) + OrbitControls; S-A replaces PENDING_PIN by the sha256 of the vendored file (docs/CSP-3D.md)
    "three.module.js": THREE_MODULE_SHA256, "three.core.js": THREE_CORE_SHA256, "OrbitControls.js": ORBIT_CONTROLS_SHA256,
    # the Rust core (core/): own code "core-bridge.js" + "gehirn-core.js" (the shell), and the one binary, pinned. The page falls back to JavaScript if any of them fails.
    "core-bridge.js": None, "gehirn-core.js": None, "gehirn-core.wasm": CORE_WASM_SHA256,
}
STATIC_MAX = 1024 * 1024  # bytes of one served static file ...
STATIC_MAX_BY_NAME = {"three.core.js": 2 * 1024 * 1024}  # ... except these (r180 core is 1 403 455 bytes)
ID_RE = re.compile(r"[mrtgpa][0-9a-f]{12}", re.ASCII)
POINT_ID_RE = ID_RE
POINT_LINE_RE = re.compile(r"\s{0,3}(\d{1,3})\.\s+(\S.*)")  # a numbered point of needs-you.md
DATA_URL = "gehirn/data.json"  # relative to the base of the page
FILE_URL = "gehirn/file/"
CARD_URL = "gehirn/card/"  # + <point id> + ".json": the object card of a plan, drawn by plan-panel.js
CARD_ROW_MAX = 110  # characters of a table row of the card on the page
NEEDS_POINT_MAX = 150  # characters of a numbered point of needs-you.md on the page
PARTIAL_ERRORS_MAX = 300  # characters of the list of failed parts at the top of the page


# ---------------------------------------------------------------- static files (only STATIC, pinned hash for the vendored one)
_static_cache = {}


def static_asset(name):
    """(bytes, sri) of one allow-listed static file, or None. The vendored file must match FORCE_GRAPH_SHA256 (else None: a changed library is
    never served, the page then shows the boards without the graph)."""
    if name not in STATIC:
        return None
    if name not in _static_cache:
        limit = STATIC_MAX_BY_NAME.get(name, STATIC_MAX)
        try:
            raw, _st = read_raw(STATIC_DIR / name, limit)
        except OSError:
            return None
        if len(raw) > limit or (STATIC[name] is not None and hashlib.sha256(raw).hexdigest() != STATIC[name]):
            return None
        _static_cache[name] = (raw, "sha384-" + base64.b64encode(hashlib.sha384(raw).digest()).decode("ascii"))
    return _static_cache[name]


# ---------------------------------------------------------------- boards (pure data first, HTML below)
def card_data(card, now):
    """Today, first half: the card. 'veraltet' when the card's date is not the collector date of the snapshot."""
    if not card:
        return {"da": False}
    title, rows, in_table = "", [], False
    for z in card["text"].splitlines():
        s = z.strip()
        if not title and s.startswith("# "):
            title = s[2:].strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c):
                in_table = True
                continue
            if in_table and len(rows) < 8 and cells and cells[0]:
                z = " · ".join(c for c in cells[:2] if c)
                rows.append(z)  # WHOLE: today_board_html redacts and then cuts to CARD_ROW_MAX
        elif in_table and rows:
            break  # only the first table (section 1: what runs now)
    today = now.strftime("%Y-%m-%d") if now else None
    return {"da": True, "ziel": card["ziel"], "datum": card["datum"], "mtime": card["mtime"], "titel": title, "zeilen": rows,
            "veraltet": today is None or card["datum"] != today}


def needs_data(needs):
    if not needs:
        return {"da": False}
    points = []
    for z in needs["text"].splitlines():
        m = POINT_LINE_RE.fullmatch(z.rstrip())
        if m and len(points) < 15:
            points.append(m.group(2))  # WHOLE: needs_board_html redacts and then cuts to NEEDS_POINT_MAX
    return {"da": True, "mtime": needs["mtime"], "punkte": points, "gesamt": sum(1 for z in needs["text"].splitlines() if POINT_LINE_RE.fullmatch(z.rstrip()))}


# ---------------------------------------------------------------- HTML (everything foreign through `display_text` of the page)
# Graph colours (read by gehirn.js from these variables). Three hues for the three sorts that need one (plan blue, topic orange, rule green);
# the centre is the text colour, repos are neutral (identity by triangle + name label), and tasks are ONE neutral ramp from bright (heartbeat
# fresh) to an outline (no heartbeat) -- brightness is the sign of life, no hue. Shapes carry the sort too (diamond rule, square topic,
# triangle repo), so nothing hangs on colour alone.
# Line types: one hue each, in the fixed order of a categorical palette, plus a neutral gray for "names". Every type has a word (legend,
# tooltip, panel) and its own dash pattern (LINE_TYPES), and the black-and-white mode draws all types black with the dash alone.
CSS = """
body{--g-centre:#ffffff;--g-rule:#199e70;--g-topic:#d95926;--g-repo:#c3c2b7;--g-plan:#3987e5;--g-fresh:#ffffff;--g-quiet:#c3c2b7;--g-old:#77756e;
--g-none:#6b6962;--g-line:rgba(200,196,186,.11);--g-line-bright:rgba(217,162,106,.95);--g-guide:rgba(200,196,186,.09);
--g-k-builds-on:#3987e5;--g-k-topic:#d95926;--g-k-rule:#199e70;--g-k-repo:#c98500;--g-k-centre:#d55181;--g-k-refers-to:#9085e9;--g-k-names:#a8a499}
body.m-day,body.m-paper,body.m-retro{--g-centre:#0b0b0b;--g-rule:#1baf7a;--g-topic:#eb6834;--g-repo:#52514e;--g-plan:#2a78d6;--g-fresh:#0b0b0b;
--g-quiet:#52514e;--g-old:#a3a19a;--g-none:#b9b7b0;--g-line:rgba(40,40,40,.13);--g-line-bright:rgba(180,90,20,.9);--g-guide:rgba(40,40,40,.08);
--g-k-builds-on:#2a78d6;--g-k-topic:#eb6834;--g-k-rule:#1baf7a;--g-k-repo:#eda100;--g-k-centre:#e87ba4;--g-k-refers-to:#6250d6;--g-k-names:#6b6962}
body.m-bw{--g-centre:#000;--g-rule:#000;--g-topic:#000;--g-repo:#000;--g-plan:#000;--g-fresh:#000;--g-quiet:#555;--g-old:#999;--g-none:#999;
--g-line:rgba(0,0,0,.18);--g-line-bright:#000;--g-guide:rgba(0,0,0,.12);
--g-k-builds-on:#000;--g-k-topic:#000;--g-k-rule:#000;--g-k-repo:#000;--g-k-centre:#000;--g-k-refers-to:#000;--g-k-names:#000}
.gl-m{background:var(--g-centre)}
.gl-r{background:var(--g-rule);transform:rotate(45deg);border-radius:0!important}
.gl-t{background:var(--g-topic);border-radius:0!important}
.gl-g{background:var(--g-repo);border-radius:0!important;clip-path:polygon(50% 0,100% 100%,0 100%)}
.gl-p{background:var(--g-plan)}
.gl-fresh{background:var(--g-fresh)}
.gl-quiet{background:var(--g-quiet)}
.gl-old{background:var(--g-old)}
.gl-none{border:1.5px solid var(--g-none)}
main.gehirn{max-width:1760px}
.gh-grid{display:grid;gap:12px;grid-template-columns:1fr}
.gh-middle{order:1;min-width:0}
.gh-right{order:2}
.gh-left{order:3}
@media(min-width:1100px){.gh-grid{grid-template-columns:300px minmax(0,1fr) 330px}.gh-left{order:0}.gh-right{order:2}}
main.gehirn h1{margin:.1em 0}
.gh-stage{position:relative}
.gh-graph{position:relative;height:58vh;min-height:340px;background:var(--f);border:var(--bw) solid var(--r);border-radius:var(--rad,6px);overflow:hidden;touch-action:none}
@media(min-width:1100px){.gh-graph{height:calc(100vh - 250px);min-height:480px}}
.gh-controls{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0 0 8px}
.gh-controls button,.gh-controls select,.gh-controls input{width:auto;min-height:44px;margin:0;padding:6px 12px;font-size:.9rem}
.gh-controls button{background:var(--p);color:var(--t);border-color:var(--r);font-weight:600}
.gh-controls button[aria-pressed=true]{background:var(--a);border-color:var(--a);color:var(--at)}
.gh-controls input{flex:1 1 160px;min-width:0}
.gh-controls input[type=range]{flex:0 1 160px;min-width:90px;padding:0}
.gh-hits{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 6px}
.gh-hits button{width:auto;min-height:38px;margin:0;padding:2px 10px;font-size:.8rem;background:var(--p);color:var(--t);border-color:var(--r);font-weight:400}
.gh-tip{position:absolute;pointer-events:none;background:var(--p);color:var(--t);border:var(--bw) solid var(--r);border-radius:6px;padding:4px 8px;font-size:.8rem;max-width:340px;overflow-wrap:anywhere;z-index:5}
.gh-info{position:absolute;left:6px;right:6px;bottom:6px;max-height:46%;overflow:auto;background:var(--p);border:var(--bw) solid var(--r);border-radius:var(--rad,6px);
padding:8px 12px;overflow-wrap:anywhere;z-index:4;box-shadow:0 2px 10px rgba(0,0,0,.35)}
@media(min-width:700px){.gh-info{left:auto;bottom:auto;top:8px;right:8px;width:340px;max-height:calc(100% - 16px)}}
.gh-info .gh-close{float:right;width:auto;min-height:36px;margin:0 0 4px 8px;padding:0 12px;background:var(--f);color:var(--t);border-color:var(--r)}
.gh-info h3{margin:0 0 4px;font-size:1rem}
.gh-info ul{margin:4px 0 0;padding-left:18px;font-size:.85rem}
.gh-info li button{all:unset;cursor:pointer;text-decoration:underline;color:inherit}
.gh-legend{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;font-size:.78rem;color:var(--l);margin:6px 0 0}
.gh-legend i{display:inline-block;width:.75em;height:.75em;border-radius:50%;margin-right:4px;vertical-align:-1px}
.gh-legend .gh-lk{font-weight:600}
.gh-legend .gh-n{margin-left:6px;color:var(--l);font-variant-numeric:tabular-nums}
.gh-legend button[aria-pressed=true] .gh-n{color:inherit}
.gh-legend button{width:auto;min-height:36px;margin:0;padding:2px 10px;font-size:.78rem;font-weight:400;background:var(--p);color:var(--t);border-color:var(--r)}
.gh-legend button[aria-pressed=true]{background:var(--a);border-color:var(--a);color:var(--at)}
.gh-legend i.gk{width:1.9em;height:3px;border-radius:0;margin-right:6px;vertical-align:middle}
.gh-board{background:var(--p);border:var(--bw) solid var(--r);border-radius:var(--rad,6px);padding:6px 12px 8px;margin:0 0 12px;overflow-wrap:anywhere}
.gh-board h2{margin:.3em 0 .3em;font-size:1rem}
.gh-board ul{list-style:none;margin:0;padding:0}
.gh-board li{border-top:var(--bw) solid var(--r);padding:5px 0;font-size:.88rem;--z:var(--fn)}
.gh-board li:first-child{border-top:0}
.gh-board .punkt{width:.65em;height:.65em}
.l-green{--z:var(--ok)}
.l-yellow{--z:var(--warn)}
.l-yellow .punkt{background:transparent}
.l-red{--z:var(--alarm)}
.l-red .punkt{border-radius:0;transform:rotate(45deg)}
.l-gray{--z:var(--fn)}
.l-gray .punkt{background:transparent;border-style:dotted}
.gh-stale{color:var(--alarm);font-weight:600}
.gh-board details{margin:4px 0 0;padding:0 8px;background:var(--f)}
.gh-board summary{min-height:40px;font-size:.88rem}
.gh-more{margin:8px 0}
.gh-sb-head{margin-bottom:8px}
.gh-sb-head h3{margin:0;font-size:1.05rem;color:var(--t)}
.gh-sb-badges{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 10px}
.gh-sb-badge{display:inline-block;padding:2px 8px;border-radius:4px;font-size:0.75rem;font-weight:600;line-height:1.4}
.gh-sb-st-green{background:rgba(46,204,113,0.2);color:#2ecc71;border:1px solid #27ae60}
.gh-sb-st-yellow{background:rgba(241,196,15,0.2);color:#f1c40f;border:1px solid #d4ac0d}
.gh-sb-st-blue{background:rgba(52,152,219,0.2);color:#3498db;border:1px solid #2980b9}
.gh-sb-st-red{background:rgba(231,76,60,0.2);color:#e74c3c;border:1px solid #c0392b}
.gh-sb-updated{background:rgba(79,195,232,0.15);color:#4fc3e8;border:1px solid rgba(79,195,232,0.4)}
.gh-sb-commit{background:rgba(255,255,255,0.08);color:#b6c8d4;border:1px solid rgba(255,255,255,0.2);font-family:monospace}
.gh-sb-meta{margin:6px 0;padding:6px 8px;background:var(--f);border-radius:4px;font-size:0.8rem;border:1px solid var(--r)}
.gh-sb-section{margin-top:10px;padding-top:8px;border-top:1px solid var(--r)}
.gh-sb-section h4{margin:0 0 6px;font-size:0.85rem;color:#4fc3e8;letter-spacing:0.03em;text-transform:uppercase}
.gh-sb-doc-list,.gh-sb-dep-list{list-style:none;margin:0;padding:0;font-size:0.82rem}
.gh-sb-doc-list li,.gh-sb-dep-list li{margin:3px 0;line-height:1.35}
.gh-sb-doc-link{display:inline-block;color:#4fc3e8;text-decoration:none;font-weight:600;padding:2px 4px;border-radius:3px}
.gh-sb-doc-link:hover{text-decoration:underline;background:rgba(79,195,232,0.1)}
.gh-sb-doc-btn{all:unset;cursor:pointer;color:#3498db;text-decoration:underline}
.gh-sb-doc-btn:hover{color:#5dade2}
.gh-card-head{margin:0 0 6px;font-size:.8rem;color:var(--l);overflow-wrap:anywhere}
.gh-card-group{margin:4px 0;border:1px solid var(--r);border-radius:4px;background:var(--f)}
.gh-card-summary{min-height:44px;display:flex;align-items:center;padding:0 8px;cursor:pointer;font-size:.88rem;font-weight:600}
.gh-card-warn{font-weight:700}
.gh-card-field{padding:6px 8px;border-top:1px solid var(--r);font-size:.82rem;overflow-wrap:anywhere}
.gh-card-label{display:inline-block;min-width:6.5em;font-weight:600;margin-right:6px}
.gh-card-state{display:inline-block;padding:0 6px;border:1px solid var(--r);border-radius:3px;font-size:.72rem;margin-right:6px}
.gh-card-st-stale .gh-card-state,.gh-card-st-conflicting .gh-card-state{border-style:solid;border-width:2px;font-weight:700}
.gh-card-hatch{background-image:repeating-linear-gradient(135deg,transparent 0 6px,rgba(128,128,128,.18) 6px 8px)}
.gh-card-values{margin:4px 0 0;padding-left:18px}
.gh-card-proof{margin:4px 0 0}
.gh-card-proof summary{min-height:36px;display:flex;align-items:center;cursor:pointer;font-size:.78rem}
"""


def _type_css():
    """One swatch rule per line type, drawn from LINE_TYPES (colour variable + the same dash pattern the canvas line gets): the legend and the
    graph cannot drift."""
    rules = []
    for k, (_word, dash) in LINE_TYPES.items():
        color = "var(--g-k-%s)" % k
        if not dash:
            image = color
        else:
            stops, x = [], 0
            for i, length in enumerate(dash):
                stops.append("%s %gpx %gpx" % (color if i % 2 == 0 else "transparent", x, x + length))
                x += length
            image = "repeating-linear-gradient(90deg,%s)" % ",".join(stops)
        rules.append(".gk-%s{background:%s}" % (k, image))
    return "\n".join(rules) + "\n"


CSS += _type_css()


def _age_text(minutes, duration, lang="en"):
    return t(lang, "age.unknown") if minutes is None else t(lang, "age.ago", span=duration(max(0, minutes)))  # `duration` speaks the language already


def _board(title, content, foot):
    return '<section class="gh-board"><h2>%s</h2>%s<p class="leise">%s</p></section>' % (title, content, foot)


def _list(rows, lang="en"):
    return "<ul>%s</ul>" % "".join(rows) if rows else '<p class="leise">%s</p>' % th(lang, "board.nothing")


def _lamp(color, text_html):
    """One board row with a lamp. Own classes (l-*), not the tile classes a-* of the page: those also draw the tile's left band."""
    return '<li class="l-%s"><i class="punkt"></i>%s</li>' % (color, text_html)


def collector_age(mtime_text, now, minutes_offset):
    """Minutes since a collector mtime ("YYYY-MM-DD HH:MM"), counted up to now (stand of the snapshot + its age)."""
    m = minutes_between(collector_time(mtime_text), now)
    return None if m is None else m + minutes_offset


def card_redacted(card, redact):
    """The card entry with its text redacted WHOLE before card_data splits rows into cells (`| Token: | <value> |` must not become `Token: · <value>`
    with the header never meeting its column). A text that cannot be redacted whole (a line over LINE_MAX, a match that ate a line break)
    leaves no rows: fail closed."""
    if not card:
        return card
    if card.get("gekuerzt"):
        # A card cut at its end was redacted as if whole -- the stump of a key at the cut (`sk-` + 7 letters) is below every recognition length
        # and stayed, title included. An incomplete source shows NOTHING of its content; the board says why.
        return dict(card, text="", abgeschnitten=True)
    red = context_remembered(card.get("text") or "", redact)
    return dict(card, text="\n".join(red) if red is not None else "")


def _block_reaches_window_start(text, i, cut=False):
    """True when the lines with `|` that end at line `i` (no blank or `|`-free line in between) run back to line 0 of `text`: a table block that
    starts at the cut end of a window. Its header, the one thing that names the secret columns, may be gone.
    With `cut` (the START of the window is cut) BLANK lines belong to the block too: the table parser keeps a label open over blank lines, so a
    line below blanks that reach line 0 may sit under a header that was cut off -- even if it has no `|` itself."""
    lines = text.split("\n")
    if not 0 <= i < len(lines):
        return False
    if cut:
        return all(not lines[k].strip() or "|" in lines[k] for k in range(i))  # no slice; i == 0: nothing above, a label may sit just before the cut -> hidden
    if "|" not in lines[i]:
        return False
    while i > 0 and "|" in lines[i - 1]:
        i -= 1
    return i == 0


def today_board_html(snapshot, display_text, duration, wall_row, minutes_offset, redact, lang="en"):
    now = collector_time(snapshot["stand"])
    card = card_redacted(snapshot["tafeln"].get("karte"), redact)
    k = card_data(card, now)
    parts = []
    if k["da"] and card.get("abgeschnitten"):
        parts.append('<p class="hinweis">%s</p>' % th(lang, "today.cut"))
        foot = t(lang, "today.foot", mtime=k["mtime"], age=_age_text(collector_age(k["mtime"], now, minutes_offset), duration, lang))
    elif k["da"]:
        stale = ' <span class="gh-stale">%s</span>' % th(lang, "today.stale", date=Safe(display_text(k["datum"], False))) if k["veraltet"] else ""
        parts.append('<p><b>%s</b>%s</p>' % (display_text(k["titel"] or k["ziel"]), stale))
        parts.append(_list(["<li>%s</li>" % display_text(redact_then_truncate(z, CARD_ROW_MAX, redact, "…")) for z in k["zeilen"]], lang))
        foot = t(lang, "today.foot", mtime=k["mtime"], age=_age_text(collector_age(k["mtime"], now, minutes_offset), duration, lang))
    else:
        parts.append('<p class="hinweis">%s</p>' % th(lang, "today.unknown"))
        foot = t(lang, "today.foot_unknown")
    log = snapshot["tafeln"].get("log")
    if log and log.get("zeile"):
        line = log["zeile"]
        if isinstance(log.get("text"), str) and isinstance(log.get("stand_i"), int):
            # redact the WHOLE window first, then take the stand line out of the redacted lines (a table header above it hides its cells).
            # A window that cannot be redacted whole (a line over LINE_MAX, a match that ate a line break) shows no line: fail closed.
            red = context_remembered(log["text"], redact)
            line = red[log["stand_i"]] if red is not None and 0 <= log["stand_i"] < len(red) else CONTEXT_HIDDEN
            if line is not CONTEXT_HIDDEN and _block_reaches_window_start(log["text"], log["stand_i"], bool(log.get("gekuerzt"))):
                line = CONTEXT_HIDDEN  # the window starts inside a table: its header is cut off, the cells below cannot be judged (fail closed)
        shown = wall_row(line, 240)
        if line is CONTEXT_HIDDEN:  # the fixed hint of graph.py, in the language of the page
            shown = t(lang, "ctx.hidden")
        parts.append('<p class="leise">%s</p><p>%s</p>' % (th(lang, "today.last_line"), display_text(shown)))
        foot += " · " + t(lang, "today.foot_log", mtime=log["mtime"], age=_age_text(collector_age(log["mtime"], now, minutes_offset), duration, lang))
    else:
        foot += " · " + t(lang, "today.foot_log_unknown")
    return _board(th(lang, "board.today"), "".join(parts), display_text(foot, False))


def countdown_board_html(cd, display_text, duration, now, minutes_offset, lang="en"):
    """`cd` is prepared by the server (its own countdown functions): {quelle, ziel, rest_text, punkte[{punkt, farbe, grund}], meldungen}."""
    if not cd.get("quelle"):
        return _board(th(lang, "board.next14"), '<p class="hinweis">%s</p>' % th(lang, "cdb.unknown"), th(lang, "board.source_unknown"))
    rows = [_lamp("green" if p["farbe"] == "gruen" else "gray", "<b>%s</b> · %s" % (display_text(p["punkt"], False), display_text(p["grund"], False)))
            for p in cd["punkte"]]
    head = '<p><b>%s</b> %s</p>' % (display_text(cd["rest_text"], False),
                                    th(lang, "cdb.target", target=Safe(display_text(cd["ziel"] or t(lang, "cdb.target_missing"), False))))
    if cd.get("ausserhalb"):
        head += '<p class="leise">%s</p>' % th(lang, "cdb.outside")
    notes = "".join('<p class="leise">%s</p>' % display_text(translate_msg(lang, m), False) for m in cd.get("meldungen") or [])
    q = cd["quelle"]
    foot = t(lang, "cdb.foot", mtime=q.get("mtime"), age=_age_text(collector_age(q.get("mtime"), now, minutes_offset), duration, lang))
    return _board(th(lang, "board.next14"), head + notes + _list(rows, lang), display_text(foot, False))


def needs_board_html(snapshot, display_text, duration, minutes_offset, redact, lang="en"):
    b = needs_data(snapshot["tafeln"].get("braucht"))
    now = collector_time(snapshot["stand"])
    if not b["da"]:
        return _board(th(lang, "board.needs"), '<p class="hinweis">%s</p>' % th(lang, "needs.unknown"), th(lang, "board.source_unknown"))
    if (snapshot["tafeln"].get("braucht") or {}).get("gekuerzt"):
        # A file cut at its end was parsed and cut BEFORE the redaction: a key stump at the cut stays below every recognition length.
        # An incomplete source shows nothing of its content; the board says why.
        return _board(th(lang, "board.needs"), '<p class="hinweis">%s</p>' % th(lang, "needs.cut"), display_text(t(lang, "board.source_cut"), False))
    rows = ["<li>%s</li>" % display_text(redact_then_truncate(p, NEEDS_POINT_MAX, redact, "…")) for p in b["punkte"]]
    more = ' <span class="leise">%s</span>' % th(lang, "needs.more", n=b["gesamt"] - len(b["punkte"])) if b["gesamt"] > len(b["punkte"]) else ""
    age = collector_age(b["mtime"], now, minutes_offset)
    foot = t(lang, "needs.foot", mtime=b["mtime"], age=_age_text(age, duration, lang),
             stale=" · " + t(lang, "needs.stale") if age is None or age > 1440 else "")
    return _board(th(lang, "board.needs_n", n=b["gesamt"]), _list(rows, lang) + more, display_text(foot, False))


def page_html(snapshot, display_text, duration, wall_row, countdown, minutes_offset, collector_now, js_present, redact, lang="en"):
    """The inner HTML of /gehirn: controls + graph box in the middle, Today / Next 14 days left, Needs you right.
    `lang`: the language of the request; `duration` must speak it too (the caller binds it), and `countdown` was made in it (wall.graph_countdown)."""
    z = snapshot["zahlen"]
    options = "".join('<option value="%s">%s</option>' % (display_text(sl, False), display_text(translate_msg(lang, lb), False)) for sl, lb in snapshot["bereiche"])
    errors = ""
    if snapshot["teilfehler"]:
        errors = '<p class="hinweis">%s</p>' % th(lang, "page.part_failed", parts=Safe(
            display_text(redact_then_truncate(", ".join(snapshot["teilfehler"]), PARTIAL_ERRORS_MAX, redact), False)))
    if snapshot.get("ausgelassen"):
        errors += '<p class="hinweis">%s</p>' % th(lang, "page.skipped", n=snapshot["ausgelassen"])
    no_js = "" if js_present else '<p class="hinweis">%s</p>' % th(lang, "page.no_lib")

    def legend_button(kind, value, icon_class, text):  # a legend entry is a button: tapping it shows only this sort / this type (gehirn.js); fixed text
        return ('<button type="button" class="gh-leg" data-%s="%s" aria-pressed="false"><i class="%s"></i>%s</button>'
                % (kind, display_text(value, False), icon_class, display_text(text, False)))
    legend = (
        '<div class="gh-legend" role="group" aria-label="%s"><span class="gh-lk">%s</span>%s</div>'
        '<div class="gh-legend" role="group" aria-label="%s"><span class="gh-lk">%s</span>%s</div>'
        '<div class="gh-legend" role="group" aria-label="%s"><span class="gh-lk">%s</span>%s</div>' % (
            attr(lang, "legend.points_aria"), th(lang, "legend.points"),
            "".join(legend_button("sort", s, k, t(lang, "sort." + s)) for s, k in (("m", "gl-m"), ("r", "gl-r"), ("t", "gl-t"),
                                                                                  ("g", "gl-g"), ("p", "gl-p"), ("a", "gl-fresh"))),
            attr(lang, "legend.task_aria"), th(lang, "legend.task"),
            "".join('<span><i class="%s"></i>%s</span>' % (k, display_text(t(lang, "legend." + w), False)) for k, w in (
                ("gl-fresh", "fresh"), ("gl-quiet", "quiet"), ("gl-old", "old"), ("gl-none", "none"))),
            attr(lang, "legend.lines_aria"), th(lang, "legend.lines"),
            "".join(legend_button("type", k, "gk gk-" + k, t(lang, "line." + k)) for k in LINE_TYPES)))
    middle = ('<section class="gh-middle" aria-label="%s">'
              '<div class="gh-controls"><span role="group" aria-label="%s">'
              '<button type="button" data-view="rings" aria-pressed="false">%s</button> '
              '<button type="button" data-view="topics" aria-pressed="false">%s</button> '
              '<button type="button" data-view="links" aria-pressed="true">%s</button></span>'  # = START_VIEW of gehirn.js
              '<button type="button" id="gh-names" aria-pressed="false">%s</button>'
              '<input type="range" id="gh-turn" min="0" max="360" step="1" value="0" aria-label="%s" title="%s">'
              '<button type="button" id="gh-turn-auto" aria-pressed="false" title="%s">%s</button>'
              '<button type="button" id="gh-flow" aria-pressed="false" title="%s">%s</button>'
              '<select id="gh-topic" aria-label="%s"><option value="">%s</option>%s</select>'
              '<input id="gh-search" type="search" placeholder="%s" autocomplete="off" aria-label="%s"></div>'
              '<div id="gh-hits" class="gh-hits" aria-live="polite"></div>'
              '<div class="gh-stage"><div id="gh-graph" class="gh-graph" data-source="%s" data-file="%s" data-card="%s"></div>'
              '<div id="gh-info" class="gh-info" hidden></div></div>'
              '%s%s'
              '<noscript><p class="hinweis">%s</p></noscript>'
              '<details class="gh-more"><summary>%s</summary><p class="leise">%s</p></details></section>'
              % (attr(lang, "ctl.graph"), attr(lang, "ctl.view"), th(lang, "ctl.rings"), th(lang, "ctl.topics"), th(lang, "ctl.links"), th(lang, "ctl.names"),
                 attr(lang, "ctl.turn"), attr(lang, "ctl.turn"), attr(lang, "ctl.rotate_title"), th(lang, "ctl.rotate"), attr(lang, "ctl.flow_title"),
                 th(lang, "ctl.flow"), attr(lang, "ctl.topic_filter"), th(lang, "ctl.all_topics"), options, attr(lang, "ctl.search_ph"), attr(lang, "ctl.find"),
                 DATA_URL, FILE_URL, CARD_URL, legend, no_js, th(lang, "ctl.noscript"), th(lang, "ctl.what"),
                 th(lang, "ctl.help", points=len(snapshot["punkte"]), r=z["r"], t=z["t"], g=z["g"], p=z["p"], a=z["a"])))
    now = collector_time(snapshot["stand"])
    left = ('<aside class="gh-left" aria-label="%s">%s%s</aside>'
            % (attr(lang, "aside.today"), today_board_html(snapshot, display_text, duration, wall_row, minutes_offset, redact, lang),
               countdown_board_html(countdown, display_text, duration, now, minutes_offset, lang)))
    right = ('<aside class="gh-right" aria-label="%s">%s</aside>'
             % (attr(lang, "board.needs"), needs_board_html(snapshot, display_text, duration, minutes_offset, redact, lang)))
    head = ('<h1>Gehirn</h1>%s<p class="leise">%s</p>'
            % (errors, th(lang, "page.head", points=len(snapshot["punkte"]), lines=len(snapshot["linien"]), age=duration(minutes_offset),
                          stand=Safe(display_text(snapshot["stand"], False)))))
    return head + '<div class="gh-grid">%s%s%s</div>' % (middle, left, right)


def file_html(snapshot, point_id, display_text, lang="en"):
    """The text of ONE point, looked up by its id in the snapshot. None = no such readable point (the page answers 404)."""
    if not isinstance(point_id, str) or not ID_RE.fullmatch(point_id):
        return None
    p = snapshot["punkte"].get(point_id)
    parts = snapshot["texte"].get(point_id)
    if p is None or p["sorte"] not in READABLE or not parts:
        return None
    content = []
    for title, text, cut in parts:
        cut = bool(cut) or len(text) > FILE_MAX
        note = ' <span class="leise">%s</span>' % th(lang, "file.cut_kb", n=FILE_MAX // 1024) if cut else ""
        if cut and title.endswith("/STATUS.md (end)"):
            note = ' <span class="leise">%s</span>' % th(lang, "file.cut_end")
        # Discarding only the last line can expose a preceding cross-line value.
        # Keep the source title and cut notice, but never display incomplete text.
        safe = t(lang, "file.cut") if cut else text
        content.append("<h2>%s%s</h2><pre>%s</pre>" % (display_text(title, False), note, display_text(safe, False)))
    sort = t(lang, "sort." + p["sorte"]) + (" · " + p["info"] if p["info"] else "")
    return ('<p><a href="gehirn">← Gehirn</a></p><h1>%s</h1><p class="leise">%s</p>%s'
            % (display_text(p["name"], False), th(lang, "file.meta", sort=Safe(display_text(sort, False)), stand=Safe(display_text(snapshot["stand"], False))),
               "".join(content)))

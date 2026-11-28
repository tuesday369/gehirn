// SPDX-License-Identifier: AGPL-3.0-or-later
// workwin.js -- the coding window of the gehirn page: what one agent does, shown read only.
//
// WHAT: takes the answer of /gehirn/work/<point id>.json and draws, beside the brain: a header (agent, task, lamp, age), the coverage line
//   ("observed: ..." / "not observed: ..."), a step bar (one segment per step, colour AND shape), the list of steps, the six gates T1..T6 with the
//   strength of their proof, and the last change as a diff (+/- lines with line numbers). Also exports the pure helpers the 3D view needs:
//   `gateRing` (the six ring segments of a neuron), `proofInfo`, `barSegments`, `diffRows`, `checkAnswer`.
// WHY SO: our own code, served only with a CSP nonce and an SRI hash. RULE for every line below: foreign text reaches the page ONLY through
//   `setText` (the text-node setter of the DOM) -- no HTML strings are ever built, no markup is parsed, no code is run from data. Attribute names come
//   from a fixed list (`attr`). The answer is checked once more here (`checkAnswer`) even though the server redacted it: a second door costs nothing.
//   Nothing in this file animates: the window is the same with "reduced motion" and without.
// PITFALLS: the answer is data about a folder somebody else wrote; assume every string is hostile. Colour never carries a meaning alone: every
//   state also has a glyph and a word. `privacy` (the "gaze guard" switch) hides names, paths and diff text for screenshots.
//   Language: every visible sentence of this window is in the table `T` (en, de) and is fetched with `tr(key, vars)`; the answer of the server carries
//   codes (kinds, results, proofs), never a translated sentence. `window.gehirnLang` ('en' | 'de', default 'en') says which; the event
//   `gehirn:langchange` on the window redraws the window without a reload. Translations only ever reach the page through `setText` / `attr`.
//   Loaded as a classic script or as a module: the API hangs on `window.GehirnWorkWin`; under node (tests) it is `module.exports`.
(function (root) {
  "use strict";

  var ID_RE = /^[mrtgpa][0-9a-f]{12}$/;
  var GATES = ["T1", "T2", "T3", "T4", "T5", "T6"];
  var STEPS_SHOWN_MAX = 200;
  var DIFF_ROWS_MAX = 1500;
  var TEXT_SHOWN_MAX = 300;
  var ATTRS = { "title": 1, "aria-label": 1, "role": 1, "data-art": 1, "data-gate": 1, "data-proof": 1, "data-result": 1 };  // the ONLY attribute names

  // Visible texts, two languages. Placeholders are written {name}; both languages must carry the same ones (tests check this).
  var T = {
    en: {
      "art.start": "start", "art.end": "waiting", "art.read": "read", "art.write": "write", "art.test": "test", "art.tool": "tool", "art.error": "error",
      "art.step": "step", "art.commit": "commit", "art.gate": "gate",
      "lamp.fresh": "fresh", "lamp.quiet": "quiet", "lamp.old": "old", "lamp.none": "no heartbeat",
      "proof.proven": "proven (red probe seen)", "proof.reported": "reported (red probe not shown)", "proof.unknown": "unknown",
      "result.pass": "pass", "result.fail": "fail", "result.unknown": "unknown", "result.done": "done", "result.stopped": "stopped", "result.failed": "failed",
      "rp.seen": "red probe seen", "rp.notshown": "red probe not shown", "test.count": "{passed} of {total}",
      "age.now": "just now", "age.min": "{n} min ago", "age.hours": "{n} h ago", "age.none": "no heartbeat",
      "head.agent_unknown": "agent unknown", "head.task_hidden": "Task {id}",
      "cov.observed": "observed: {list}", "cov.nothing": "observed: nothing", "cov.not_observed": "not observed: {list}",
      "note.no_stream": "No event stream for this task yet.", "note.cut": "older steps are not shown", "note.unrecognised": "{n} lines not recognised",
      "note.too_long": "{n} lines too long", "note.future": "{n} lines from the future", "note.diff_cut": "The change is too big to show in full.",
      "note.diff_unrecognised": "{n} diff lines not recognised", "empty.no_data": "No work data for this neuron.",
      "aria.window": "Coding window", "aria.steps": "{n} steps", "diff.file_hidden": "file {n}", "diff.text_hidden": "(hidden)", "diff.binary": "(binary)"
    },
    de: {
      "art.start": "Start", "art.end": "wartet", "art.read": "Lesen", "art.write": "Schreiben", "art.test": "Test", "art.tool": "Werkzeug", "art.error": "Fehler",
      "art.step": "Schritt", "art.commit": "Commit", "art.gate": "Tor",
      "lamp.fresh": "frisch", "lamp.quiet": "ruhig", "lamp.old": "alt", "lamp.none": "kein Lebenszeichen",
      "proof.proven": "belegt (Rotprobe gesehen)", "proof.reported": "gemeldet (Rotprobe nicht gezeigt)", "proof.unknown": "unbekannt",
      "result.pass": "bestanden", "result.fail": "durchgefallen", "result.unknown": "unbekannt", "result.done": "erledigt", "result.stopped": "gestoppt", "result.failed": "fehlgeschlagen",
      "rp.seen": "Rotprobe gesehen", "rp.notshown": "Rotprobe nicht gezeigt", "test.count": "{passed} von {total}",
      "age.now": "gerade eben", "age.min": "vor {n} Min.", "age.hours": "vor {n} Std.", "age.none": "kein Lebenszeichen",
      "head.agent_unknown": "Agent unbekannt", "head.task_hidden": "Aufgabe {id}",
      "cov.observed": "beobachtet: {list}", "cov.nothing": "beobachtet: nichts", "cov.not_observed": "nicht beobachtet: {list}",
      "note.no_stream": "Für diese Aufgabe gibt es noch keinen Ereignisstrom.", "note.cut": "ältere Schritte werden nicht gezeigt",
      "note.unrecognised": "{n} Zeilen nicht erkannt", "note.too_long": "{n} Zeilen zu lang", "note.future": "{n} Zeilen aus der Zukunft",
      "note.diff_cut": "Die Änderung ist zu groß, um sie ganz zu zeigen.", "note.diff_unrecognised": "{n} Diff-Zeilen nicht erkannt",
      "empty.no_data": "Keine Arbeitsdaten für dieses Neuron.", "aria.window": "Coding-Fenster", "aria.steps": "{n} Schritte",
      "diff.file_hidden": "Datei {n}", "diff.text_hidden": "(verborgen)", "diff.binary": "(binär)"
    }
  };
  function langOf(lang) { var l = lang || (root && root.gehirnLang); return l === "de" ? "de" : "en"; }
  function tr(key, vars, lang) {
    var table = T[langOf(lang)], text = Object.prototype.hasOwnProperty.call(table, key) ? table[key] : (Object.prototype.hasOwnProperty.call(T.en, key) ? T.en[key] : key);
    return text.replace(/\{(\w+)\}/g, function (m, name) { return vars && Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : m; });
  }
  // The problems of the table: a key missing or empty in one language, or a different set of placeholders. [] = fine.
  function i18nProblems() {
    var out = [], holes = function (t) { return (t.match(/\{\w+\}/g) || []).sort().join(","); };
    Object.keys(T.en).concat(Object.keys(T.de)).filter(function (k, i, a) { return a.indexOf(k) === i; }).forEach(function (k) {
      ["en", "de"].forEach(function (l) {
        if (!Object.prototype.hasOwnProperty.call(T[l], k)) { out.push(l + " lacks " + k); }
        else if (typeof T[l][k] !== "string" || T[l][k].trim() === "") { out.push(l + " empty " + k); }
      });
      if (T.en[k] !== undefined && T.de[k] !== undefined && holes(T.en[k]) !== holes(T.de[k])) { out.push("placeholders differ " + k); }
    });
    return out;
  }

  var ARTS = {  // glyph of a step: the shape and the word carry the meaning when the colour does not
    start: { glyph: "▶" }, end: { glyph: "■" }, read: { glyph: "○" }, write: { glyph: "●" }, test: { glyph: "▲" }, tool: { glyph: "◆" },
    error: { glyph: "✖" }, step: { glyph: "·" }, commit: { glyph: "✔" }, gate: { glyph: "▣" }
  };
  var LAMPS = { fresh: { glyph: "●" }, quiet: { glyph: "▲" }, old: { glyph: "■" }, none: { glyph: "?" } };
  var PROOFS = { proven: { symbol: "◉" }, reported: { symbol: "◐" }, unknown: { symbol: "○" } };  // a word (T) and a symbol, never only a colour
  var RESULTS = { pass: { form: "full", glyph: "●" }, fail: { form: "cross", glyph: "✖" }, unknown: { form: "empty", glyph: "○" } };  // full / cross / empty
  var END_RESULTS = { done: 1, stopped: 1, failed: 1 };
  var RED_PROBES = { "seen": "rp.seen", "not-shown": "rp.notshown" };

  // PURE-BEGIN -- no DOM below this line until PURE-END.
  function isPointId(id) { return typeof id === "string" && ID_RE.test(id); }
  function workUrl(id) { return isPointId(id) ? "gehirn/work/" + id + ".json" : null; }

  function str(v, max) { return typeof v === "string" ? v.slice(0, max) : ""; }
  function int(v) { return typeof v === "number" && isFinite(v) && v >= 0 && Math.floor(v) === v ? v : 0; }
  function own(table, key, fallback) { return typeof key === "string" && Object.prototype.hasOwnProperty.call(table, key) ? table[key] : fallback; }
  function known(table, key) { return typeof key === "string" && Object.prototype.hasOwnProperty.call(table, key); }
  // "12 of 12" is the one fixed notation of a count; shown in the language of the page. Any other text stays as the agent wrote it.
  function countWord(count, lang) {
    var m = typeof count === "string" ? /^(\d{1,9}) of (\d{1,9})$/.exec(count) : null;
    return m ? tr("test.count", { passed: m[1], total: m[2] }, lang) : count;
  }
  function kindWord(kind, lang) { return known(T.en, "art." + kind) ? tr("art." + kind, null, lang) : kind; }

  // The answer once more through a door of our own: unknown keys are dropped, every string is cut, every list is bounded. null = not an answer.
  function checkAnswer(data) {
    if (!data || typeof data !== "object" || data.v !== 1 || !isPointId(data.id)) { return null; }
    var steps = (Array.isArray(data.steps) ? data.steps : []).slice(-STEPS_SHOWN_MAX).map(function (s) {
      s = s && typeof s === "object" ? s : {};
      var out = { at: str(s.at, 19), kind: str(s.kind, 12), art: known(ARTS, s.art) ? s.art : "step", text: str(s.text, TEXT_SHOWN_MAX) };
      if (known(END_RESULTS, s.result) || known(RESULTS, s.result)) { out.result = s.result; }  // end: done|stopped|failed; gate: pass|fail|unknown
      if (typeof s.passed === "number" && typeof s.total === "number") { out.passed = int(s.passed); out.total = int(s.total); }
      if (known(RED_PROBES, s.red_probe)) { out.redProbe = s.red_probe; }
      if (GATES.indexOf(s.gate) >= 0) { out.gate = s.gate; }
      if (typeof s.count === "string") { out.count = s.count.slice(0, 40); }
      return out;
    });
    var files = (Array.isArray(data.files) ? data.files : []).slice(0, 60).map(function (f) {
      f = f && typeof f === "object" ? f : {};
      return { path: str(f.path, 160), add: int(f.add), del: int(f.del) };
    });
    var diff = null;
    if (data.diff && typeof data.diff === "object") {
      var budget = DIFF_ROWS_MAX;
      diff = { cut: data.diff.cut === true, unrecognised: int(data.diff.unrecognised_lines), files: [] };
      (Array.isArray(data.diff.files) ? data.diff.files : []).slice(0, 60).forEach(function (f) {
        f = f && typeof f === "object" ? f : {};
        var out = { path: str(f.path, 160), binary: f.binary === true, hunks: [] };
        (Array.isArray(f.hunks) ? f.hunks : []).forEach(function (h) {
          if (budget <= 0) { diff.cut = true; return; }
          budget -= 1;  // a hunk header is a row, too
          h = h && typeof h === "object" ? h : {};
          var o = Array.isArray(h.old) ? h.old : [], n = Array.isArray(h.new) ? h.new : [];
          var hunk = { old: [int(o[0]), int(o[1])], new: [int(n[0]), int(n[1])], lines: [] };
          (Array.isArray(h.lines) ? h.lines : []).forEach(function (l) {
            if (budget <= 0) { diff.cut = true; return; }
            budget -= 1;
            var sign = Array.isArray(l) ? str(l[0], 1) : "";
            hunk.lines.push([sign === "+" || sign === "-" ? sign : " ", Array.isArray(l) ? str(l[1], 240) : ""]);
          });
          out.hunks.push(hunk);
        });
        diff.files.push(out);
      });
    }
    var gates = null;
    if (data.gates && typeof data.gates === "object" && Array.isArray(data.gates.items)) {
      gates = { branch: data.gates.branch === null ? null : str(data.gates.branch, 120), items: [] };
      data.gates.items.slice(0, 6).forEach(function (g) {
        g = g && typeof g === "object" ? g : {};
        gates.items.push({
          gate: GATES.indexOf(g.gate) >= 0 ? g.gate : "?", result: known(RESULTS, g.result) ? g.result : "unknown",
          count: typeof g.count === "string" ? g.count.slice(0, 40) : null, proof: known(PROOFS, g.proof) ? g.proof : "unknown"
        });
      });
    }
    var kinds = function (list) { return (Array.isArray(list) ? list : []).slice(0, 12).map(function (k) { return str(k, 12); }); };
    return {
      id: data.id, name: str(data.name, 100), agent: data.agent === null || data.agent === undefined ? null : str(data.agent, 20),
      l: known(LAMPS, data.l) ? data.l : "none", la: typeof data.la === "number" && isFinite(data.la) && data.la >= 0 ? Math.floor(data.la) : null,
      stand: str(data.stand, 19), observed: kinds(data.observed), notObserved: kinds(data.not_observed), steps: steps,
      unrecognised: int(data.steps_unrecognised), tooLong: int(data.steps_too_long), future: int(data.steps_future), stepsCut: data.steps_cut === true,
      files: files, diff: diff, gates: gates, hasStream: data.has_stream === true
    };
  }

  function proofInfo(proof, lang) {
    var p = own(PROOFS, proof, null) ? proof : "unknown";
    return { proof: p, symbol: PROOFS[p].symbol, word: tr("proof." + p, null, lang) };
  }

  // The text of a step in the chosen language. end, test and gate are composed from their codes; everything else is the (redacted) text of the answer.
  function stepText(s, lang) {
    // `end` means "the agent waits" (its turn ended), not "finished for good": a plain `done` says nothing more than the word; stopped / failed do
    if (s.kind === "end" && known(END_RESULTS, s.result)) { return s.result === "done" ? "" : tr("result." + s.result, null, lang); }
    if (s.kind === "test" && typeof s.passed === "number" && typeof s.total === "number") {
      var rp = known(RED_PROBES, s.redProbe) ? " · " + (s.redProbe === "seen" ? PROOFS.proven.symbol : PROOFS.reported.symbol) + " " + tr(RED_PROBES[s.redProbe], null, lang) : "";
      return tr("test.count", { passed: s.passed, total: s.total }, lang) + rp;
    }
    if (s.kind === "gate" && GATES.indexOf(s.gate) >= 0 && known(RESULTS, s.result)) { return s.gate + " " + tr("result." + s.result, null, lang) + (s.count ? " " + countWord(s.count, lang) : ""); }
    return s.text;
  }

  // The six segments around a neuron: form (full / cross / empty) AND glyph AND word. Empty list = no gate data = no ring (never guessed).
  function gateRing(gates, lang) {
    if (!gates || !Array.isArray(gates.items)) { return []; }
    return gates.items.map(function (g) {
      var res = known(RESULTS, g.result) ? g.result : "unknown", r = RESULTS[res], p = proofInfo(g.proof, lang), word = tr("result." + res, null, lang);
      return {
        gate: g.gate, result: res, form: r.form, glyph: r.glyph, resultWord: word, proof: p.proof, proofSymbol: p.symbol, proofWord: p.word, count: g.count || null,
        label: g.gate + " " + word + (g.count ? " " + countWord(g.count, lang) : "") + " · " + p.symbol + " " + p.word
      };
    });
  }

  function barSegments(steps, lang) {
    return (steps || []).map(function (s, i) {
      var art = known(ARTS, s.art) ? s.art : "step", text = stepText(s, lang);
      return { art: art, glyph: ARTS[art].glyph, title: (i + 1) + ". " + tr("art." + art, null, lang) + (text ? ": " + text : "") };
    });
  }

  // Rows of one diff file: a hunk header row, then +/-/context rows with their line numbers (old, new). Numbers count on from the hunk header.
  function diffRows(file) {
    var rows = [];
    (file.hunks || []).forEach(function (h) {
      rows.push({ kind: "@", text: "@@ -" + h.old[0] + "," + h.old[1] + " +" + h.new[0] + "," + h.new[1] + " @@" });
      var o = h.old[0], n = h.new[0];
      h.lines.forEach(function (l) {
        var sign = l[0];
        rows.push({ kind: sign, oldNo: sign === "+" ? null : o, newNo: sign === "-" ? null : n, text: l[1] });
        if (sign !== "+") { o += 1; }
        if (sign !== "-") { n += 1; }
      });
    });
    return rows;
  }

  function ageWord(minutes, lang) {
    if (typeof minutes !== "number" || minutes < 0) { return tr("age.none", null, lang); }
    if (minutes < 1) { return tr("age.now", null, lang); }
    return minutes < 120 ? tr("age.min", { n: minutes }, lang) : tr("age.hours", { n: Math.floor(minutes / 60) }, lang);
  }
  function clockOf(at) { return typeof at === "string" && at.length >= 19 ? at.slice(11, 19) : ""; }
  // PURE-END

  // ---------------------------------------------------------------- DOM (only textContent, fixed tag names, fixed attribute names)
  function setText(node, text) { node.textContent = String(text); }
  function attr(node, name, value) {
    if (!Object.prototype.hasOwnProperty.call(ATTRS, name)) { throw new Error("attribute not allowed: " + name); }
    node.setAttribute(name, String(value));
  }
  function el(doc, tag, cls, text) {
    var node = doc.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { setText(node, text); }
    return node;
  }
  function add(parent, child) { parent.appendChild(child); return child; }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }

  var CSS = [
    ".ww{font:13px/1.45 system-ui,sans-serif;color:var(--fg,#e8e8e8);background:var(--bg,#101418);padding:8px;overflow:auto}",
    ".ww-head{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:baseline;border-bottom:1px solid var(--line,#456);padding-bottom:4px}",
    ".ww-cov{color:var(--dim,#9ab);margin:4px 0}",
    ".ww-bar{display:flex;gap:1px;margin:6px 0;min-height:14px}",
    ".ww-seg{flex:1 1 0;min-width:3px;max-width:14px;height:14px;text-align:center;font-size:10px;line-height:14px;overflow:hidden;background:var(--c,#789);color:#000}",
    ".ww-art-read{--c:#5aa0ff}.ww-art-write{--c:#4fc46a}.ww-art-test{--c:#e6c84a}.ww-art-tool{--c:#a77be0}.ww-art-error{--c:#ef5b5b}",
    ".ww-art-commit{--c:#4fc46a}.ww-art-start,.ww-art-end,.ww-art-step,.ww-art-gate{--c:#9aa7b5}",
    ".ww-steps{margin:6px 0;padding:0;list-style:none;max-height:14em;overflow:auto}",
    ".ww-step{display:flex;gap:6px}.ww-step time{color:var(--dim,#9ab);font-variant-numeric:tabular-nums}",
    ".ww-glyph{display:inline-block;width:1.2em;text-align:center}",
    ".ww-gates{display:flex;flex-wrap:wrap;gap:4px;margin:6px 0}.ww-gate{border:1px solid var(--line,#456);padding:1px 6px;border-radius:3px}",
    ".ww-file{margin-top:8px;font-weight:600}",
    ".ww-row{display:flex;white-space:pre;font-family:ui-monospace,monospace;font-size:12px}",
    ".ww-no{display:inline-block;width:3.2em;text-align:right;color:var(--dim,#9ab);padding-right:6px}",
    ".ww-row-plus{background:rgba(79,196,106,.18)}.ww-row-minus{background:rgba(239,91,91,.18)}.ww-row-hunk{color:var(--dim,#9ab)}",
    ".ww-note{color:var(--dim,#9ab);margin:4px 0}"
  ].join("\n");

  function installStyle(doc) {
    var head = doc.head || doc.documentElement;
    var style = el(doc, "style", null, CSS);
    add(head, style);
    return style;
  }

  // Draws `data` (the ANSWER, unchecked) into `container`. opts.privacy hides names, paths, step texts and diff lines; opts.lang is 'en' or 'de'
  // (default: window.gehirnLang). Returns the checked answer or null.
  function render(doc, container, data, opts) {
    opts = opts || {};
    var lang = langOf(opts.lang), d = checkAnswer(data);
    clear(container);
    if (d === null) { add(container, el(doc, "p", "ww-note", tr("empty.no_data", null, lang))); return null; }
    var hide = opts.privacy === true;
    var win = add(container, el(doc, "section", "ww"));
    attr(win, "aria-label", tr("aria.window", null, lang));

    var head = add(win, el(doc, "header", "ww-head"));
    add(head, el(doc, "span", "ww-agent", d.agent || tr("head.agent_unknown", null, lang)));
    add(head, el(doc, "strong", "ww-name", hide ? tr("head.task_hidden", { id: d.id.slice(1, 5) }, lang) : d.name));
    add(head, el(doc, "span", "ww-lamp", LAMPS[d.l].glyph + " " + tr("lamp." + d.l, null, lang)));
    add(head, el(doc, "span", "ww-age", ageWord(d.la, lang)));

    var words = function (list) { return list.map(function (k) { return kindWord(k, lang); }).join(" · "); };
    add(win, el(doc, "div", "ww-cov", (d.observed.length ? tr("cov.observed", { list: words(d.observed) }, lang) : tr("cov.nothing", null, lang)) +
      (d.notObserved.length ? "   " + tr("cov.not_observed", { list: words(d.notObserved) }, lang) : "")));
    if (!d.hasStream) { add(win, el(doc, "p", "ww-note", tr("note.no_stream", null, lang))); }

    var bar = add(win, el(doc, "div", "ww-bar"));
    attr(bar, "role", "img");
    attr(bar, "aria-label", tr("aria.steps", { n: d.steps.length }, lang));
    barSegments(d.steps, lang).forEach(function (seg) {
      var s = add(bar, el(doc, "span", "ww-seg ww-art-" + seg.art, seg.glyph));
      attr(s, "title", hide ? tr("art." + seg.art, null, lang) : seg.title);
      attr(s, "data-art", seg.art);
    });

    var list = add(win, el(doc, "ol", "ww-steps"));
    d.steps.forEach(function (s) {
      var li = add(list, el(doc, "li", "ww-step ww-art-" + s.art));
      add(li, el(doc, "time", null, clockOf(s.at)));
      add(li, el(doc, "span", "ww-glyph", ARTS[s.art].glyph));
      add(li, el(doc, "span", "ww-word", tr("art." + s.art, null, lang)));
      var text = hide ? "" : stepText(s, lang);
      if (text) { add(li, el(doc, "span", "ww-text", text)); }
    });
    var notes = [];
    if (d.stepsCut) { notes.push(tr("note.cut", null, lang)); }
    if (d.unrecognised) { notes.push(tr("note.unrecognised", { n: d.unrecognised }, lang)); }
    if (d.tooLong) { notes.push(tr("note.too_long", { n: d.tooLong }, lang)); }
    if (d.future) { notes.push(tr("note.future", { n: d.future }, lang)); }
    if (notes.length) { add(win, el(doc, "p", "ww-note", notes.join(" · "))); }

    // privacy view: the count of a gate is free text from a file or the stream, so the ring is built without it (review S-C-SEC A3)
    var ring = gateRing(hide && d.gates ? { items: d.gates.items.map(function (g) { return { gate: g.gate, result: g.result, proof: g.proof, count: null }; }) } : d.gates, lang);
    if (ring.length) {
      var gates = add(win, el(doc, "div", "ww-gates"));
      attr(gates, "role", "list");
      ring.forEach(function (g) {
        var box = add(gates, el(doc, "span", "ww-gate", g.glyph + " " + g.label));
        attr(box, "data-gate", g.gate);
        attr(box, "data-result", g.result);
        attr(box, "data-proof", g.proof);
      });
    }

    if (d.diff) {
      if (d.diff.cut) { add(win, el(doc, "p", "ww-note", tr("note.diff_cut", null, lang))); }
      if (d.diff.unrecognised) { add(win, el(doc, "p", "ww-note", tr("note.diff_unrecognised", { n: d.diff.unrecognised }, lang))); }
      d.diff.files.forEach(function (f, i) {
        var sum = d.files[i];
        add(win, el(doc, "div", "ww-file", (hide ? tr("diff.file_hidden", { n: i + 1 }, lang) : f.path) + (sum ? "  +" + sum.add + " −" + sum.del : "") +
          (f.binary ? "  " + tr("diff.binary", null, lang) : "")));
        diffRows(f).forEach(function (r) {
          var row = add(win, el(doc, "div", "ww-row ww-row-" + (r.kind === "+" ? "plus" : r.kind === "-" ? "minus" : r.kind === "@" ? "hunk" : "ctx")));
          if (r.kind === "@") { add(row, el(doc, "span", "ww-text", r.text)); return; }
          add(row, el(doc, "span", "ww-no", r.oldNo === null ? "" : r.oldNo));
          add(row, el(doc, "span", "ww-no", r.newNo === null ? "" : r.newNo));
          add(row, el(doc, "span", "ww-text", r.kind + " " + (hide ? tr("diff.text_hidden", null, lang) : r.text)));
        });
      });
    }
    return d;
  }

  // Binds the window to a container: load(id) fetches the answer of ONE point, newest request wins, a failure shows a fixed sentence (no URL, no
  // status text from the network). The caller decides when to call (selection, timer); this file starts nothing by itself. The language is read from
  // `win.gehirnLang` at every drawing; the event `gehirn:langchange` on `win` redraws what is shown (no reload, no new request).
  function mount(win, container, opts) {
    opts = opts || {};
    var doc = win.document, latest = 0, state = { privacy: opts.privacy === true, last: null, id: null, drawn: false };
    installStyle(doc);
    function draw() { state.drawn = true; render(doc, container, state.last, { privacy: state.privacy, lang: win.gehirnLang }); }
    function show(data) { state.last = data; draw(); }
    function onLang() { if (state.drawn) { draw(); } }
    if (typeof win.addEventListener === "function") { win.addEventListener("gehirn:langchange", onLang); }
    function load(id) {
      var url = workUrl(id), ticket = ++latest;
      state.id = isPointId(id) ? id : null;
      if (url === null) { show(null); return Promise.resolve(null); }
      return win.fetch(url, { credentials: "same-origin", headers: { "Accept": "application/json" } }).then(function (r) {
        if (!r.ok) { throw new Error("no data"); }
        return r.json();
      }).then(function (data) {
        if (ticket === latest) { show(data); }
        return ticket === latest ? data : null;
      }, function () {
        if (ticket === latest) { show(null); }
        return null;
      });
    }
    return {
      load: load,
      reload: function () { return state.id ? load(state.id) : Promise.resolve(null); },
      setPrivacy: function (on) { state.privacy = on === true; if (state.drawn) { draw(); } },
      clear: function () { latest += 1; state.id = null; state.last = null; state.drawn = false; clear(container); },
      dispose: function () { if (typeof win.removeEventListener === "function") { win.removeEventListener("gehirn:langchange", onLang); } }
    };
  }

  var api = {
    isPointId: isPointId, workUrl: workUrl, checkAnswer: checkAnswer, proofInfo: proofInfo, gateRing: gateRing, barSegments: barSegments,
    diffRows: diffRows, ageWord: ageWord, stepText: stepText, tr: tr, T: T, i18nProblems: i18nProblems, render: render, mount: mount,
    installStyle: installStyle, css: CSS, GATES: GATES
  };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; }
  if (root) { root.GehirnWorkWin = api; }
})(typeof window !== "undefined" ? window : null);

// SPDX-License-Identifier: AGPL-3.0-or-later
// plan-panel.js -- the object card of a plan, drawn into a box of the selection panel.
//
// WHAT: `window.gehirnPlanPanel.render(box, card, opts)` draws the card `object-card.v1` (served by /gehirn/card/<point id>.json, docs/METHOD.md) into
//   `box`: a head line (short id, stand, age, counts of suggestions and braindumps) and four groups (details/summary) with the 14 fields. Every field
//   shows its state as a WORD (known / unknown / not applicable / stale / conflicting), not only as colour; `unknown` also carries a hatch class. A group
//   head names its warnings in words, so they are visible while the group is closed. Every field has a foldable proof (source, time of collection).
// WHY SO: read only and without a network of its own (gehirn.js fetches the card and hands it in). RULE for every line below: NO innerHTML, NO
//   insertAdjacentHTML, NO string-built markup; every text from the card goes through textContent, whatever it looks like (a title `<img ...>` is a
//   title). The card is DATA: nothing in it is ever run, followed or turned into a link. Groups stay open or closed as the viewer left them
//   (`opts.state`, harvested from the old DOM before it is replaced). No animation; the groups are native details/summary, so touch, click and keys work.
// PITFALLS: classic script, no module syntax (the page loads it before gehirn.js, which calls it when it exists). Text of both languages lives in L10N.
//   A card whose schema is not `object-card.v1` is shown as "not readable", never guessed at.

(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module && module.exports) { module.exports = api; }
  if (root && typeof root === "object") { root.gehirnPlanPanel = api; }
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";

  var SCHEMA = "object-card.v1";
  var STATES = ["known", "unknown", "not_applicable", "stale", "conflicting"];
  var GROUPS = [
    { key: "what_where", fields: ["what", "where", "when", "who"] },
    { key: "why", fields: ["origin", "purpose", "target"] },
    { key: "state", fields: ["progress", "cost", "eta"] },
    { key: "links_risk", fields: ["links", "confidence", "objections", "missing"] }
  ];
  var LINKS_SHOWN = 16;
  var L10N = {
    en: {
      "g.what_where": "What and where", "g.why": "Why", "g.state": "State", "g.links_risk": "Links and risk",
      "f.what": "What", "f.where": "Where", "f.when": "When", "f.who": "Who", "f.origin": "Origin", "f.purpose": "Purpose", "f.links": "Links",
      "f.progress": "Progress", "f.target": "Target", "f.cost": "Cost", "f.eta": "ETA", "f.confidence": "Confidence", "f.objections": "Objections",
      "f.missing": "Missing",
      "s.known": "known", "s.unknown": "unknown", "s.not_applicable": "not applicable", "s.stale": "stale", "s.conflicting": "conflicting",
      "s.unreadable": "not readable",
      "h.id": "ID {id}", "h.stand": "Stand {t}", "h.age": "Age {n} min", "h.age_unknown": "Age: unknown", "h.counts": "Suggestions: {s} · Braindumps: {b}",
      "p.source": "Source", "p.collected": "Collected {t}", "p.access": "Access: {a}", "p.none": "no source",
      "a.signed_in": "signed in",
      "k.quoted_unverified": "quote of the owner, not verified", "k.recommendation": "recommendation", "k.other": "other",
      "r.author": "author", "r.executor": "executor", "r.reviewer": "reviewer", "r.owner": "owner",
      "v.changed": "changed", "v.created": "created", "v.checked": "checked", "v.local": "local time of the collector",
      "v.goal": "Goal", "v.acceptance": "Acceptance", "v.target": "Target", "v.delivered": "Delivered", "v.evidence": "Evidence", "v.risk": "Risk",
      "v.privacy": "Privacy", "v.rejected": "rejected", "v.objection": "objection", "v.role": "role", "v.next": "next", "v.if": "if", "v.to": "to",
      "v.branch": "branch", "v.commit": "commit", "v.in": "from", "v.out": "to", "v.more": "… and {n} more",
      "c.loading": "Loading the card …", "c.failed": "The card is not available ({msg}).", "c.bad": "The card could not be read.", "c.aria": "Object card"
    },
    de: {
      "g.what_where": "Was und wo", "g.why": "Warum", "g.state": "Stand", "g.links_risk": "Verknüpfung und Risiko",
      "f.what": "Was", "f.where": "Wo", "f.when": "Wann", "f.who": "Wer", "f.origin": "Woher", "f.purpose": "Wozu", "f.links": "Wie verknüpft",
      "f.progress": "Wie weit", "f.target": "Wohin", "f.cost": "Wie viel", "f.eta": "Wann fertig", "f.confidence": "Wie sicher", "f.objections": "Was dagegen",
      "f.missing": "Was fehlt",
      "s.known": "bekannt", "s.unknown": "unbekannt", "s.not_applicable": "nicht zutreffend", "s.stale": "veraltet", "s.conflicting": "widersprüchlich",
      "s.unreadable": "nicht lesbar",
      "h.id": "Kennung {id}", "h.stand": "Stand {t}", "h.age": "Alter {n} Min.", "h.age_unknown": "Alter: unbekannt", "h.counts": "Anregungen: {s} · Braindumps: {b}",
      "p.source": "Beleg", "p.collected": "Erhoben {t}", "p.access": "Zugang: {a}", "p.none": "keine Quelle",
      "a.signed_in": "angemeldet",
      "k.quoted_unverified": "Zitat des Eigentümers, ungeprüft", "k.recommendation": "Empfehlung", "k.other": "Sonstiges",
      "r.author": "Autor", "r.executor": "Ausführende", "r.reviewer": "Prüfer", "r.owner": "Eigentümer",
      "v.changed": "geändert", "v.created": "angelegt", "v.checked": "geprüft", "v.local": "Ortszeit des Sammlers",
      "v.goal": "Ziel", "v.acceptance": "Abnahme", "v.target": "Soll", "v.delivered": "Geliefert", "v.evidence": "Beleg", "v.risk": "Risiko",
      "v.privacy": "Datenschutz", "v.rejected": "verworfen", "v.objection": "Einwand", "v.role": "Rolle", "v.next": "nächster Schritt", "v.if": "wenn", "v.to": "bis",
      "v.branch": "Zweig", "v.commit": "Commit", "v.in": "von", "v.out": "nach", "v.more": "… und {n} weitere",
      "c.loading": "Die Karte wird geladen …", "c.failed": "Die Karte ist nicht verfügbar ({msg}).", "c.bad": "Die Karte ist nicht lesbar.", "c.aria": "Objektkarte"
    }
  };

  function has(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
  function str(x) { return typeof x === "string" ? x : (x === null || x === undefined ? "" : String(x)); }
  function langOf(opts) { return opts && opts.lang === "de" ? "de" : "en"; }
  /** The text of `key` in the language (English when missing there, the key itself when missing everywhere); `{name}` is replaced from params. */
  function tr(lang, key, params) {
    var table = L10N[lang] || L10N.en;
    var text = has(table, key) ? table[key] : (has(L10N.en, key) ? L10N.en[key] : key);
    return text.replace(/\{([a-z]+)\}/g, function (m, name) { return params && has(params, name) ? String(params[name]) : m; });
  }

  function make(doc, tag, text, cls) {
    var e = doc.createElement(tag);
    if (text !== undefined && text !== null) { e.textContent = String(text); }
    if (cls) { e.className = cls; }
    return e;
  }
  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }
  function walk(node, visit) {
    if (!node || !node.children) { return; }
    for (var i = 0; i < node.children.length; i++) { visit(node.children[i]); walk(node.children[i], visit); }
  }
  function stateOf(field) {
    return field && typeof field === "object" && STATES.indexOf(field.state) >= 0 ? field.state : null;
  }
  function isCard(card) {
    return !!card && typeof card === "object" && card.schema === SCHEMA && card.fields && typeof card.fields === "object" && !Array.isArray(card.fields);
  }

  // ---- the lines of text of one field (pure; every item is shown with textContent)
  function pair(label, value) { return value === null || value === undefined || value === "" ? null : label + ": " + str(value); }
  function compact(list) { return list.filter(function (x) { return x !== null && x !== undefined && x !== ""; }); }
  function linesOf(name, field, lang) {
    var v = field.value;
    if (field.state === "conflicting") {
      return (Array.isArray(field.values) ? field.values : []).map(function (x) { return str(x && x.value) + " (" + str(x && x.source) + ")"; });
    }
    if (v === null || v === undefined || typeof v !== "object") { return []; }
    switch (name) {
      case "what": return compact([str(v.name) + (v.title ? " · " + str(v.title) : "")]);
      case "where": return compact([[v.repo, v.branch ? tr(lang, "v.branch") + " " + str(v.branch) : null, v.commit ? tr(lang, "v.commit") + " " + str(v.commit) : null]
        .filter(function (x) { return x; }).join(" · ")]);
      case "when": return compact([
        compact([pair(tr(lang, "v.changed"), v.changed), pair(tr(lang, "v.created"), v.created), pair(tr(lang, "v.checked"), v.checked)]).join(" · ") + " · " + tr(lang, "v.local")]);
      case "who": return compact(["author", "executor", "reviewer", "owner"].map(function (k) { return v[k] ? tr(lang, "r." + k) + ": " + str(v[k]) : null; }));
      case "origin": return compact([(has(L10N.en, "k." + v.kind) ? tr(lang, "k." + v.kind) : tr(lang, "k.other")) + ": " + str(v.quote), v.reading ? str(v.reading) : null]);
      case "purpose": return compact([pair(tr(lang, "v.goal"), v.goal), pair(tr(lang, "v.acceptance"), v.acceptance)]);
      case "progress": return compact([str(v.text)]);
      case "target": return compact([pair(tr(lang, "v.target"), v.target), pair(tr(lang, "v.delivered"), v.delivered)]);
      case "cost": return compact([str(v.amount) + " " + str(v.unit)]);
      case "eta": return compact([str(v.from) + " " + tr(lang, "v.to") + " " + str(v.to) + (v.condition ? " · " + tr(lang, "v.if") + " " + str(v.condition) : "")]);
      case "confidence": return compact([pair(tr(lang, "v.evidence"), v.evidence), pair(tr(lang, "v.risk"), v.risk), pair(tr(lang, "v.privacy"), v.privacy)]);
      case "missing": return compact([str(v.info), pair(tr(lang, "v.role"), v.role), pair(tr(lang, "v.next"), v.next)]);
      default: return [];
    }
  }
  function listLines(name, field, lang) {
    var v = field.value;
    if (!Array.isArray(v)) { return linesOf(name, field, lang); }
    if (name === "links") {
      var shown = v.slice(0, LINKS_SHOWN).map(function (x) {
        return (x && x.direction === "in" ? "← " : "→ ") + str(x && x.other) + " · " + str(x && x.kind) + " · " + str(x && x.found_at);
      });
      if (v.length > LINKS_SHOWN) { shown.push(tr(lang, "v.more", { n: v.length - LINKS_SHOWN })); }
      return shown;
    }
    if (name === "objections") {
      return v.map(function (x) {
        return tr(lang, "v." + (x && x.kind === "rejected" ? "rejected" : "objection")) + (x && x.date ? " " + str(x.date) : "") + ": " + str(x && x.text);
      });
    }
    return [];
  }

  // ---- drawing
  function fieldRow(doc, name, field, lang) {
    var state = stateOf(field);
    var row = make(doc, "div", null, "gh-card-field" + (state ? " gh-card-st-" + state : " gh-card-st-unreadable") + (state === "unknown" ? " gh-card-hatch" : ""));
    row.setAttribute("data-field", name);
    row.setAttribute("data-state", state || "unreadable");
    row.appendChild(make(doc, "span", tr(lang, "f." + name), "gh-card-label"));
    if (state !== "known") { row.appendChild(make(doc, "span", tr(lang, "s." + (state || "unreadable")), "gh-card-state")); }  // a word, never colour alone
    if (!state) { return row; }
    var items = state === "unknown" || state === "not_applicable" ? [] : listLines(name, field, lang);
    if (items.length > 1 || name === "links" || name === "objections" || state === "conflicting") {
      var ul = make(doc, "ul", null, "gh-card-values");
      items.forEach(function (t) { ul.appendChild(make(doc, "li", t)); });
      row.appendChild(ul);
    } else if (items.length === 1) {
      row.appendChild(make(doc, "span", items[0], "gh-card-value"));
    }
    var proof = make(doc, "details", null, "gh-card-proof");
    proof.setAttribute("data-proof", name);
    proof.appendChild(make(doc, "summary", tr(lang, "p.source")));
    var prov = Array.isArray(field.provenance) ? field.provenance : [];
    if (prov.length) {
      var pl = make(doc, "ul", null, "gh-card-prov");
      prov.slice(0, LINKS_SHOWN).forEach(function (p) { pl.appendChild(make(doc, "li", p)); });
      proof.appendChild(pl);
    } else {
      proof.appendChild(make(doc, "p", tr(lang, "p.none"), "leise"));
    }
    proof.appendChild(make(doc, "p", tr(lang, "p.collected", { t: str(field.collected) }) + " · " + tr(lang, "p.access", { a: has(L10N.en, "a." + field.access) ? tr(lang, "a." + field.access) : str(field.access) }), "leise"));
    row.appendChild(proof);
    return row;
  }

  function warningText(group, fields, lang) {
    var counts = {};
    group.fields.forEach(function (name) {
      var s = stateOf(fields[name]) || "unreadable";
      if (s !== "known") { counts[s] = (counts[s] || 0) + 1; }
    });
    return ["conflicting", "stale", "unknown", "not_applicable", "unreadable"].filter(function (s) { return counts[s]; })
      .map(function (s) { return counts[s] + " " + tr(lang, "s." + s); }).join(", ");
  }

  /** Remember which groups are open before the DOM is replaced: {group key: boolean} into `state`. */
  function harvest(box, state) {
    walk(box, function (n) {
      var key = n.getAttribute && n.getAttribute("data-group");
      if (key) { state[key] = !!n.open; }
    });
  }

  /**
   * Draws `card` into `box`. opts: { lang: "en"|"de", doc: the document (default: the global one), state: {group key: open boolean} kept by the caller }.
   * Returns the state object. A card that is not `object-card.v1` draws one sentence ("not readable").
   */
  function render(box, card, opts) {
    var lang = langOf(opts);
    var doc = (opts && opts.doc) || (typeof document !== "undefined" ? document : null);
    var state = (opts && opts.state) || (box.__ghCardState = box.__ghCardState || {});
    harvest(box, state);
    clear(box);
    var wrap = make(doc, "section", null, "gh-card");
    wrap.setAttribute("aria-label", tr(lang, "c.aria"));
    box.appendChild(wrap);
    if (!isCard(card)) {
      wrap.appendChild(make(doc, "p", tr(lang, "c.bad"), "hinweis"));
      return state;
    }
    var panel = card.panel && typeof card.panel === "object" ? card.panel : {};
    var age = typeof panel.age_min === "number" && isFinite(panel.age_min) ? tr(lang, "h.age", { n: panel.age_min }) : tr(lang, "h.age_unknown");
    wrap.appendChild(make(doc, "p", [tr(lang, "h.id", { id: str(card.id).slice(0, 7) }), tr(lang, "h.stand", { t: str(card.as_of) }), age,
      tr(lang, "h.counts", { s: Number(panel.suggestions) || 0, b: Number(panel.braindumps) || 0 })].join(" · "), "gh-card-head"));
    GROUPS.forEach(function (group) {
      var details = make(doc, "details", null, "gh-card-group");
      details.setAttribute("data-group", group.key);
      details.open = !!state[group.key];
      details.addEventListener("toggle", function () { state[group.key] = !!details.open; });
      var warn = warningText(group, card.fields, lang);
      var summary = make(doc, "summary", tr(lang, "g." + group.key) + (warn ? " · " + warn : ""), "gh-card-summary" + (warn ? " gh-card-warn" : ""));
      details.appendChild(summary);
      group.fields.forEach(function (name) { details.appendChild(fieldRow(doc, name, card.fields[name], lang)); });
      wrap.appendChild(details);
    });
    return state;
  }

  /** Draws a short message (loading / failed) into `box`. kind: "loading" | "failed". */
  function message(box, kind, opts, msg) {
    var lang = langOf(opts);
    var doc = (opts && opts.doc) || (typeof document !== "undefined" ? document : null);
    clear(box);
    box.appendChild(make(doc, "p", kind === "failed" ? tr(lang, "c.failed", { msg: str(msg) }) : tr(lang, "c.loading"), kind === "failed" ? "hinweis" : "leise"));
  }

  return { SCHEMA: SCHEMA, STATES: STATES, GROUPS: GROUPS, L10N: L10N, render: render, message: message, tr: tr, linesOf: linesOf };
});

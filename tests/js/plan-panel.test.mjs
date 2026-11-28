// SPDX-License-Identifier: AGPL-3.0-or-later
// Tests of gehirn/static/plan-panel.js (the plan card in the selection panel). Started from Python (tests/test_plan_panel_js.py pins the NUMBER, 10).
//
// WHAT: the 14 fields, `unknown` as a word with a hatch class, every other non-known state as a word, a title like `<img ...>` as text only, the warning in the
//       head of a closed group, both values of a conflict, English and German complete, the existing parts of the panel unchanged, open groups kept across
//       a new load, and nothing but textContent.
// WHY SO: the canvas and the page cannot be read by node, so the panel gets a small fake DOM that RECORDS every forbidden write (innerHTML & co.). The fake
//         parses nothing, except that an innerHTML write containing `<img` makes an `img` child: that is what a browser would do, and what the check
//         "0 img elements" has to see when the renderer is broken (tests/mutation_probe_card.py does exactly that).
// USAGE:  node --test tests/js/plan-panel.test.mjs      (PLAN_PANEL_PATH=<file> tests another copy of the script)
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const PANEL_PATH = process.env.PLAN_PANEL_PATH || path.join(here, "..", "..", "gehirn", "static", "plan-panel.js");
const GEHIRN_JS = path.join(here, "..", "..", "gehirn", "static", "gehirn.js");
const CARDS = JSON.parse(fs.readFileSync(path.join(here, "..", "fixtures", "object-cards.v1.json"), "utf8"));
const panel = createRequire(import.meta.url)(PANEL_PATH);

const FIELDS = ["what", "where", "when", "who", "origin", "purpose", "links", "progress", "target", "cost", "eta", "confidence", "objections", "missing"];
const FORBIDDEN = [];  // every forbidden write of a run: "innerHTML", "outerHTML", "insertAdjacentHTML", "attr:href" ...

class El {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.className = ""; this.open = false; this._text = ""; this.listeners = {}; }
  get firstChild() { return this.children[0] || null; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { if (!/^(data-[a-z-]+|aria-label|role)$/.test(k)) { FORBIDDEN.push("attr:" + k); } this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(n, fn) { (this.listeners[n] = this.listeners[n] || []).push(fn); }
  fire(n) { (this.listeners[n] || []).forEach((fn) => fn({})); }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(" "); }
  set innerHTML(v) {  // what a browser would do with markup: build elements. Recorded as forbidden in any case.
    FORBIDDEN.push("innerHTML");
    this.children = /<img\b/i.test(String(v)) ? [new El("img")] : [];
  }
  set outerHTML(v) { FORBIDDEN.push("outerHTML"); }
  insertAdjacentHTML() { FORBIDDEN.push("insertAdjacentHTML"); }
}
const doc = { createElement: (tag) => new El(tag) };
const all = (node, pred, out = []) => { for (const c of node.children) { if (pred(c)) out.push(c); all(c, pred, out); } return out; };
const draw = (card, opts = {}) => { const box = new El("div"); panel.render(box, card, Object.assign({ doc, lang: "en" }, opts)); return box; };
const row = (box, field) => all(box, (n) => n.getAttribute("data-field") === field)[0];
const group = (box, key) => all(box, (n) => n.getAttribute("data-group") === key)[0];
const plan = (name) => CARDS[name];

test("all 14 fields are on the card, in four groups, with their English labels", () => {
  const box = draw(plan("PLAN-hazel-gauge"));
  const rows = all(box, (n) => n.getAttribute("data-field"));
  assert.deepEqual(rows.map((r) => r.getAttribute("data-field")), ["what", "where", "when", "who", "origin", "purpose", "target", "progress", "cost", "eta", "links", "confidence", "objections", "missing"]);
  assert.deepEqual(rows.map((r) => r.getAttribute("data-field")).sort(), [...FIELDS].sort());
  assert.equal(all(box, (n) => n.tag === "details" && n.getAttribute("data-group")).length, 4);
  const labels = ["What", "Where", "When", "Who", "Origin", "Purpose", "Links", "Progress", "Target", "Cost", "ETA", "Confidence", "Objections", "Missing"];
  for (const l of labels) { assert.ok(box.textContent.includes(l), l); }
  const head = all(box, (n) => n.className === "gh-card-head")[0].textContent;
  assert.match(head, /ID p[0-9a-f]{6}/);
  assert.ok(head.includes("Suggestions: 1 · Braindumps: 1") && head.includes("Age 120 min") && head.includes("Stand 2019-03-04"));
});

test("unknown is a word and carries the hatch class; a known field carries neither", () => {
  const box = draw(plan("PLAN-willow-plain"));
  const unknown = all(box, (n) => n.getAttribute("data-state") === "unknown");
  assert.equal(unknown.length, 13);
  for (const r of unknown) {
    assert.ok(r.className.includes("gh-card-hatch"), r.getAttribute("data-field"));
    assert.equal(all(r, (n) => n.className === "gh-card-state")[0].textContent, "unknown");
  }
  const known = row(box, "what");
  assert.ok(!known.className.includes("gh-card-hatch"));
  assert.equal(all(known, (n) => n.className === "gh-card-state").length, 0);
  assert.ok(draw(plan("PLAN-willow-plain"), { lang: "en" }).textContent.includes("unknown"));
});

test("every state that is not known is a word on the field, never only a colour", () => {
  const wanted = [["PLAN-larch-gauge", "confidence", "stale"], ["PLAN-maple-gauge", "cost", "not applicable"], ["PLAN-danube-ingest", "progress", "conflicting"],
                  ["PLAN-willow-plain", "origin", "unknown"]];
  for (const [name, field, word] of wanted) {
    const r = row(draw(plan(name)), field);
    const badge = all(r, (n) => n.className === "gh-card-state");
    assert.equal(badge.length, 1, name + "." + field);
    assert.equal(badge[0]._text, word);
    assert.ok(r.className.includes("gh-card-st-" + r.getAttribute("data-state")));
  }
});

test("a title like <img ...> is text: 0 img elements, the characters are there, no markup was written", () => {
  FORBIDDEN.length = 0;
  const box = draw(plan("PLAN-volga-crafted"));
  assert.equal(all(box, (n) => n.tag === "img").length, 0);
  assert.ok(row(box, "what").textContent.includes("<img src=x onerror=alert(1)>"));
  assert.ok(row(box, "purpose").textContent.includes("javascript:alert(1)"));  // shown as text, not as a link
  assert.equal(all(box, (n) => n.tag === "a").length, 0);
  assert.deepEqual(FORBIDDEN, []);
});

test("a closed group names its warnings in its head, in words", () => {
  const box = draw(plan("PLAN-danube-ingest"));
  const why = group(box, "why"), state = group(box, "state");
  assert.equal(why.open, false);
  assert.equal(state.open, false);
  const head = (g) => all(g, (n) => n.tag === "summary" && n.className.includes("gh-card-summary"))[0];
  assert.equal(head(why).textContent, "Why · 2 unknown");  // origin is unknown, purpose known, target unknown
  assert.equal(head(state).textContent, "State · 1 conflicting, 2 unknown");
  assert.ok(head(state).className.includes("gh-card-warn"));
  const clean = draw(plan("PLAN-hazel-gauge"));
  assert.equal(all(group(clean, "state"), (n) => n.tag === "summary" && n.className.includes("gh-card-summary"))[0].textContent, "State");
});

test("a conflict shows both values and both sources", () => {
  const r = row(draw(plan("PLAN-danube-ingest")), "progress");
  const items = all(r, (n) => n.tag === "li" && !n.className).map((n) => n.textContent);
  const shown = items.filter((t) => t.includes("slices accepted"));
  assert.equal(shown.length, 2);
  assert.ok(shown[0].includes("3 of 5 slices accepted") && shown[0].includes("plans/PLAN-danube-ingest.md:4"));
  assert.ok(shown[1].includes("4 of 5 slices accepted") && shown[1].includes("done/danube-ingest-parser/TASK.md:7"));
});

test("English and German are complete: same keys, no key shown raw, German words on the page", () => {
  const en = Object.keys(panel.L10N.en).sort(), de = Object.keys(panel.L10N.de).sort();
  assert.deepEqual(en, de);
  assert.ok(en.length >= 60, String(en.length));
  for (const lang of ["en", "de"]) { for (const k of en) { assert.notEqual(panel.L10N[lang][k].trim(), "", lang + " " + k); } }
  for (const name of Object.keys(CARDS)) {
    for (const lang of ["en", "de"]) {
      const text = draw(plan(name), { lang }).textContent;
      assert.ok(!/\b[fghscpkrav]\.[a-z_]+\b/.test(text.replace(/\d+\.\d+/g, "").replace(/\S+\.md/g, "").replace(/\S+\.example/g, "").replace(/f\.t\./g, "")), name + " " + lang + ": a key shows raw");
    }
  }
  const de_ = draw(plan("PLAN-willow-plain"), { lang: "de" }).textContent;
  for (const w of ["Wie weit", "Wie sicher", "Was dagegen", "unbekannt", "Anregungen: 0 · Braindumps: 0"]) { assert.ok(de_.includes(w), w); }
  assert.ok(draw(plan("PLAN-maple-gauge"), { lang: "de" }).textContent.includes("nicht zutreffend"));
  assert.ok(draw(plan("PLAN-larch-gauge"), { lang: "de" }).textContent.includes("veraltet"));
  assert.ok(draw(plan("PLAN-danube-ingest"), { lang: "de" }).textContent.includes("widersprüchlich"));
});

test("the existing parts of the selection panel are untouched; the card is one added call between meta and the documents", () => {
  const src = fs.readFileSync(GEHIRN_JS, "utf8");
  const body = src.slice(src.indexOf("function select(p) {"), src.indexOf("// ---- the object card of a plan"));
  const order = ["info.appendChild(closeButton())", 'el("h3", p.n)', "gh-sb-badges", "gh-sb-meta", "showCard(p)", "gh-sb-doc-list", "tr(\"docs.read\"", "gh-sb-dep-list", "info.appendChild(deps)"];
  let at = -1;
  for (const marker of order) { const i = body.indexOf(marker); assert.ok(i > at, marker + " is missing or out of order"); at = i; }
  for (const keep of ['tr("docs.h")', 'tr("docs.none")', 'tr("deps.h"', 'tr("deps.none")', "link.href = FILE_URL + p.id", 'tr("updated"', 'tr("commit"', "flyButton(q"]) {
    assert.ok(body.includes(keep), keep);
  }
  assert.equal((body.match(/showCard\(/g) || []).length, 1);
  assert.ok(body.includes('p.s === "p"'));  // only plan points ask for a card
  assert.ok(!/innerHTML|insertAdjacentHTML|outerHTML/.test(src.replace(/\/\/[^\n]*/g, "")));
});

test("a new load keeps the groups open as the viewer left them", () => {
  const state = {};
  const box = new El("div");
  panel.render(box, plan("PLAN-hazel-gauge"), { doc, lang: "en", state });
  const g = group(box, "why");
  assert.equal(g.open, false);
  g.open = true; g.fire("toggle");
  assert.deepEqual(state, { why: true });
  const second = new El("div");  // the panel is rebuilt for the next selection: the shared state carries over
  panel.render(second, plan("PLAN-danube-ingest"), { doc, lang: "en", state });
  assert.equal(group(second, "why").open, true);
  assert.equal(group(second, "state").open, false);
  panel.render(box, plan("PLAN-larch-gauge"), { doc, lang: "en" });  // the same box without a state object: harvested from the old DOM
  assert.equal(group(box, "why").open, true);
  assert.equal(box.children.length, 1);  // replaced, not appended
  panel.render(box, { schema: "other" }, { doc, lang: "en", state });
  assert.ok(box.textContent.includes("could not be read"));
});

test("nothing but textContent: no markup writes in a full run, none in the source, no link or handler attributes", () => {
  FORBIDDEN.length = 0;
  for (const name of Object.keys(CARDS)) { for (const lang of ["en", "de"]) { draw(plan(name), { lang }); } }
  const box = new El("div");
  panel.message(box, "failed", { doc, lang: "en" }, "HTTP 404");
  panel.message(box, "loading", { doc, lang: "de" });
  assert.deepEqual(FORBIDDEN, []);
  const source = fs.readFileSync(PANEL_PATH, "utf8").replace(/\/\/[^\n]*/g, "");
  for (const banned of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "setTimeout", "setInterval", "Math.random", "Date.now", "location."]) {
    assert.ok(!source.includes(banned), banned);
  }
  assert.ok(source.includes("textContent"));
});

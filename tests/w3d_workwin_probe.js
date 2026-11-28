// SPDX-License-Identifier: AGPL-3.0-or-later
// w3d_workwin_probe.js -- runs static/workwin.js against a tiny fake DOM and reports what it did (used by tests/test_w3d_workwin.py).
//
// WHAT: a fake `document` that records every element made, every attribute set, and every write to the HTML-string sink; a scenario runner:
//   argv[2] = path of the workwin.js to test (the real one or a mutant copy), stdin = JSON {"op": ..., ...}; stdout = one JSON report.
// WHY SO: node has no DOM and no jsdom in the house. The only property that matters here is "foreign text never becomes markup", and that is
//   observable with a fake: the sink for HTML strings counts every tag-like piece it would have parsed. A mutant that switches the text setter to
//   that sink makes the counter go above 0, which proves the counter is not blind.
// USAGE:  echo '{"op":"render","answer":{...},"privacy":false}' | node tests/w3d_workwin_probe.js static/workwin.js
// PITFALLS: crude by design: it is not a browser, so it makes no claim about layout or CSP (the browser probe of the integration does).
"use strict";
const fs = require("fs");
const path = require("path");

const ALLOWED_TAGS = new Set(["section", "header", "span", "strong", "div", "ol", "li", "time", "p", "style"]);
const log = { created: [], attrs: [], sinkWrites: 0, injected: [] };

class Node {
  constructor(tag) { this.tagName = tag; this.children = []; this.attrs = {}; this.className = ""; this._text = ""; this.parent = null; log.created.push(tag); }
  appendChild(c) { if (c.parent) { c.parent.removeChild(c); } this.children.push(c); c.parent = this; return c; }
  removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) { this.children.splice(i, 1); c.parent = null; } return c; }
  get firstChild() { return this.children.length ? this.children[0] : null; }
  setAttribute(n, v) { this.attrs[n] = String(v); log.attrs.push([n, String(v)]); }
  set textContent(v) { this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  set innerHTML(v) {  // the sink for HTML strings: count what a parser would turn into elements or handlers
    log.sinkWrites += 1;
    this.children = [];
    const re = /<\s*([a-zA-Z][a-zA-Z0-9]*)([^>]*)>/g;
    let m;
    while ((m = re.exec(String(v))) !== null) { log.injected.push(m[1].toLowerCase()); const c = new Node(m[1].toLowerCase()); this.appendChild(c); }
    this._text = String(v).replace(/<[^>]*>/g, "");
  }
}
const doc = { head: new Node("head"), documentElement: new Node("html"), createElement: (t) => new Node(String(t).toLowerCase()) };

function walk(n, f) { f(n); n.children.forEach((c) => walk(c, f)); }

function report(container, extra) {
  const tags = {};
  let nodes = 0, bad = 0, handlers = 0, scheme = 0;
  walk(container, (n) => {
    nodes += 1;
    tags[n.tagName] = (tags[n.tagName] || 0) + 1;
    if (!ALLOWED_TAGS.has(n.tagName)) { bad += 1; }
    Object.keys(n.attrs).forEach((k) => { if (/^on/i.test(k)) { handlers += 1; } if (/^\s*(javascript|data|vbscript):/i.test(n.attrs[k])) { scheme += 1; } });
  });
  const attrNames = Array.from(new Set(log.attrs.map((a) => a[0]))).sort();
  return Object.assign({
    nodes, tags, text: container.textContent, attrNames, sinkWrites: log.sinkWrites, injected: log.injected,
    hits: bad + handlers + scheme + log.sinkWrites + log.injected.length, // every sign that foreign text became markup or code
    unexpectedElements: bad, handlerAttrs: handlers, schemeAttrs: scheme,
  }, extra || {});
}

async function main() {
  const lib = require(path.resolve(process.argv[2]));
  const input = JSON.parse(fs.readFileSync(0, "utf8"));
  const container = new Node("div");
  if (input.op === "render") {
    const d = lib.render(doc, container, input.answer, { privacy: input.privacy === true, lang: input.lang });
    return report(container, { checked: d === null ? null : { name: d.name, steps: d.steps.length, files: d.files.length } });
  }
  if (input.op === "get") { return { result: lib[input.name] }; }
  if (input.op === "pure") {  // evaluate one pure call: {"fn": name, "args": [...]}
    return { result: lib[input.fn].apply(null, input.args) };
  }
  if (input.op === "mount") {
    const calls = [];
    const pending = [];
    const listeners = {};
    const win = {
      document: doc,
      gehirnLang: input.lang,
      addEventListener: (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); },
      removeEventListener: (name, fn) => { listeners[name] = (listeners[name] || []).filter((f) => f !== fn); },
      fetch: (url, opts) => {
        calls.push({ url, opts });
        const script = input.responses[calls.length - 1] || { fail: true };
        return new Promise((resolve, reject) => pending.push({ script, resolve, reject }));
      },
    };
    const w = lib.mount(win, container, { privacy: input.privacy === true });
    const results = [];
    for (const id of input.loads) { results.push(w.load(id)); }
    const order = input.release || pending.map((_p, i) => i);
    for (const i of order) {
      const p = pending[i];
      if (!p) { continue; }
      if (p.script.fail) { p.reject(new Error("boom http://secret.example/" + i)); }
      else { p.resolve({ ok: p.script.ok !== false, status: p.script.status || 200, json: () => Promise.resolve(p.script.body) }); }
      for (let k = 0; k < 5; k++) { await new Promise((r) => setImmediate(r)); }  // let the promise chain of this response settle
    }
    const textBefore = container.textContent, fetchesBefore = calls.length;
    let textAfter = null;
    if (input.switchTo !== undefined) {  // the language switch: set the language, fire the event on the window, no reload
      win.gehirnLang = input.switchTo;
      (listeners["gehirn:langchange"] || []).forEach((fn) => fn({ type: "gehirn:langchange" }));
      textAfter = container.textContent;
    }
    if (input.dispose) { w.dispose(); (listeners["gehirn:langchange"] || []).forEach((fn) => fn({})); }
    return report(container, { calls: calls.map((c) => c.url), credentials: calls.map((c) => c.opts && c.opts.credentials), textBefore, textAfter,
      newFetches: calls.length - fetchesBefore, listeners: Object.keys(listeners).filter((k) => listeners[k].length) });
  }
  throw new Error("unknown op");
}
main().then((r) => { process.stdout.write(JSON.stringify(r)); }, (e) => { process.stdout.write(JSON.stringify({ error: String(e && e.stack || e) })); process.exit(1); });

// SPDX-License-Identifier: AGPL-3.0-or-later
// Node tests of gehirn/static/i18n.js (started from tests/test_i18n_js.py, which pins the NUMBER of tests).
// The browser parts (document, storage, cookie, reload) are small fakes, so every case is exact and needs no browser.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const i18n = require("../../gehirn/static/i18n.js");

class FakeElement {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.listeners = {}; this._text = ""; this.className = ""; this.type = ""; }
  get firstChild() { return this.children[0] || null; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  addEventListener(name, fn) { (this.listeners[name] = this.listeners[name] || []).push(fn); }
  click() { for (const fn of this.listeners.click || []) fn({}); }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text; }
}

function makeEnv({ htmlLang = "en", cookie = "", stored = null, bar = true, session = true, secure = false, navigatorLanguages = [], blockStorage = false, blockCookie = false } = {}) {
  const log = { cookies: [], reloads: 0, events: [], storageWrites: [] };
  const store = new Map(stored === null ? [] : [["gehirn_lang", stored]]);
  const sess = new Map();
  const bars = bar ? [Object.assign(new FakeElement("nav"), { attrs: { "data-lang-bar": "1" } })] : [];
  if (bar) { const old = new FakeElement("a"); old.textContent = "OLD LINK"; bars[0].appendChild(old); }
  let cookieText = cookie;
  const doc = {
    title: "Gehirn: file",
    documentElement: { lang: htmlLang, getAttribute: (k) => (k === "lang" ? htmlLang : null), set lang(v) { htmlLang = v; log.htmlLang = v; }, get lang() { return htmlLang; } },
    querySelector: (sel) => (sel === "[data-lang-bar]" ? bars[0] || null : null),
    querySelectorAll: (sel) => {
      if (sel === "[data-lang-bar]") return bars;
      if (sel === "[data-lang-bar] button[data-lang]") return bars.flatMap((b) => b.children.filter((c) => c.tag === "button"));
      return [];
    },
    createElement: (tag) => new FakeElement(tag),
  };
  const win = { listeners: [], dispatchEvent(ev) { log.events.push(ev); for (const fn of this.listeners) fn(ev); return true; } };
  class CustomEvent { constructor(name, init) { this.type = name; this.detail = init && init.detail; } }
  const env = {
    win, doc, CustomEvent, secure, navigatorLanguages,
    local: { getItem: (k) => { if (blockStorage) throw new Error("blocked"); return store.has(k) ? store.get(k) : null; },
             setItem: (k, v) => { if (blockStorage) throw new Error("blocked"); store.set(k, v); log.storageWrites.push([k, v]); } },
    session: session ? { getItem: (k) => (sess.has(k) ? sess.get(k) : null), setItem: (k, v) => { sess.set(k, v); } } : null,
    cookieText: () => cookieText,
    writeCookie: (t) => { if (blockCookie) throw new Error("blocked"); log.cookies.push(t); const m = /^gehirn_lang=([^;]*)/.exec(t); if (m) cookieText = "gehirn_lang=" + m[1]; },
    reload: () => { log.reloads += 1; },
  };
  return { env, log, store, sess, bars, win, doc };
}

test("checkLang takes exactly en and de and nothing else", () => {
  assert.equal(i18n.checkLang("en"), "en");
  assert.equal(i18n.checkLang("de"), "de");
  for (const bad of ["DE", " de", "de ", "de-AT", "fr", "", null, undefined, 1, {}, [], ["de"], "__proto__", "constructor", "<script>", "de\n", "en,de"]) {
    assert.equal(i18n.checkLang(bad), null, JSON.stringify(bad));
  }
});

test("parseAcceptLanguage follows q-values, regions and the rules of the server", () => {
  const p = i18n.parseAcceptLanguage;
  assert.equal(p("de"), "de");
  assert.equal(p("en-US,en;q=0.9,de;q=0.8"), "en");
  assert.equal(p("de-AT,de;q=0.9,en;q=0.8"), "de");
  assert.equal(p("en;q=0.5,de;q=0.9"), "de");
  assert.equal(p("fr,de;q=0.2"), "de");
  assert.equal(p("de;q=0,en;q=0.1"), "en");        // q=0: not acceptable
  assert.equal(p("de;q=2,en"), "en");               // a bad quality counts as not acceptable, never as 1
  assert.equal(p("de;q=abc,en;q=0.1"), "en");
  assert.equal(p("de;q=0.5,en;q=0.5"), "de");       // a tie: the first one
  assert.equal(p("*"), null);
  assert.equal(p("fr,es;q=0.9"), null);
  assert.equal(p(""), null);
  assert.equal(p(null), null);
  assert.equal(p("de," + "x".repeat(400)), null);   // over the length limit: ignored whole
  assert.equal(p("DE-at;Q=0.7"), "de");
});

test("detect: cookie, then storage, then the html lang, then the browser list, then en", () => {
  const d = i18n.detect;
  assert.equal(d({ cookie: "de", stored: "en", htmlLang: "en", navigatorLanguages: ["en"] }), "de");
  assert.equal(d({ cookie: null, stored: "de", htmlLang: "en" }), "de");
  assert.equal(d({ cookie: "xx", stored: "yy", htmlLang: "de" }), "de");        // junk is ignored, not trusted
  assert.equal(d({ htmlLang: "zz", navigatorLanguages: ["fr-CA", "de-CH"] }), "de");
  assert.equal(d({ navigatorLanguages: ["fr"] }), "en");
  assert.equal(d({}), "en");
  assert.equal(d(), "en");
});

test("titleFor maps the known titles both ways and leaves the rest alone", () => {
  assert.equal(i18n.titleFor("Gehirn: file", "de"), "Gehirn: Datei");
  assert.equal(i18n.titleFor("Gehirn: Datei", "en"), "Gehirn: file");
  assert.equal(i18n.titleFor("Gehirn", "de"), "Gehirn");
  assert.equal(i18n.titleFor("Something else", "de"), "Something else");
  assert.equal(i18n.titleFor("Gehirn: file", "xx"), "Gehirn: file");
});

test("cookieValue finds the exact name only", () => {
  assert.equal(i18n.cookieValue("a=1; gehirn_lang=de; b=2", "gehirn_lang"), "de");
  assert.equal(i18n.cookieValue("xgehirn_lang=de", "gehirn_lang"), null);
  assert.equal(i18n.cookieValue("gehirn_lang_old=de", "gehirn_lang"), null);
  assert.equal(i18n.cookieValue("", "gehirn_lang"), null);
  assert.equal(i18n.cookieValue(undefined, "gehirn_lang"), null);
});

test("init takes the language of the page and writes nothing for an automatic default", () => {
  const t = makeEnv({ htmlLang: "de" });
  const live = i18n.create(t.env);
  live.init();
  assert.equal(t.win.gehirnLang, "de");
  assert.equal(t.win.gehirnI18n, live);
  assert.deepEqual(t.log.cookies, []);
  assert.deepEqual(t.log.storageWrites, []);
  assert.equal(t.log.reloads, 0);
});

test("init copies a cookie choice into the storage and a stored choice into the cookie", () => {
  const a = makeEnv({ htmlLang: "de", cookie: "gehirn_lang=de" });
  i18n.create(a.env).init();
  assert.deepEqual(a.log.storageWrites, [["gehirn_lang", "de"]]);
  const b = makeEnv({ htmlLang: "de", stored: "de" });
  i18n.create(b.env).init();
  assert.equal(b.log.cookies.length, 1);
  assert.match(b.log.cookies[0], /^gehirn_lang=de; Path=\/; Max-Age=31536000; SameSite=Strict$/);
  assert.equal(b.log.reloads, 0);
});

test("init: a stored choice that the server did not see brings the page in line, once per tab session", () => {
  const t = makeEnv({ htmlLang: "en", cookie: "", stored: "de" });
  i18n.create(t.env).init();
  assert.equal(t.log.reloads, 1);
  assert.equal(t.log.cookies.length, 1);
  assert.match(t.log.cookies[0], /^gehirn_lang=de;/);
  // the same tab once more (the server ignored the cookie): no second reload, no loop
  const again = makeEnv({ htmlLang: "en", cookie: "", stored: "de" });
  again.sess.set("gehirn_lang_synced", "1");
  i18n.create(again.env).init();
  assert.equal(again.log.reloads, 0);
  assert.equal(again.win.gehirnLang, "en");
});

test("set switches, keeps the choice in storage and cookie, fires the event once and reloads a server-rendered page", () => {
  const t = makeEnv({ htmlLang: "en" });
  const live = i18n.create(t.env);
  live.init();
  const seen = [];
  t.win.listeners.push((e) => seen.push(e));
  assert.equal(live.set("de"), true);
  assert.equal(t.win.gehirnLang, "de");
  assert.equal(t.doc.documentElement.lang, "de");
  assert.equal(t.doc.title, "Gehirn: Datei");
  assert.deepEqual(t.log.storageWrites.at(-1), ["gehirn_lang", "de"]);
  assert.equal(t.log.cookies.at(-1), "gehirn_lang=de; Path=/; Max-Age=31536000; SameSite=Strict");
  assert.equal(seen.length, 1);
  assert.equal(seen[0].type, "gehirn:langchange");
  assert.deepEqual(seen[0].detail, { lang: "de", previous: "en" });
  assert.equal(t.log.reloads, 1);
});

test("set refuses everything but en and de: nothing written, no event, no reload", () => {
  const t = makeEnv({ htmlLang: "en" });
  const live = i18n.create(t.env);
  live.init();
  for (const bad of ["fr", "DE", "de ", "", null, undefined, 3, {}, "<img src=x onerror=1>", "en; Path=/x"]) {
    assert.equal(live.set(bad), false, JSON.stringify(bad));
  }
  assert.equal(t.win.gehirnLang, "en");
  assert.deepEqual(t.log.cookies, []);
  assert.deepEqual(t.log.storageWrites, []);
  assert.equal(t.log.events.length, 0);
  assert.equal(t.log.reloads, 0);
});

test("set to the language that is already set does nothing", () => {
  const t = makeEnv({ htmlLang: "de" });
  const live = i18n.create(t.env);
  live.init();
  assert.equal(live.set("de"), false);
  assert.equal(t.log.events.length, 0);
  assert.equal(t.log.reloads, 0);
});

test("a page without the language bar gets the event but no reload", () => {
  const t = makeEnv({ htmlLang: "en", bar: false });
  const live = i18n.create(t.env);
  live.init();
  assert.equal(live.set("de"), true);
  assert.equal(t.log.events.length, 1);
  assert.equal(t.log.reloads, 0);
});

test("blocked storage and blocked cookie cost the persistence, not the switch", () => {
  const t = makeEnv({ htmlLang: "en", blockStorage: true, blockCookie: true });
  const live = i18n.create(t.env);
  live.init();
  assert.equal(live.set("de"), true);
  assert.equal(t.win.gehirnLang, "de");
  assert.equal(t.log.events.length, 1);
  assert.equal(t.log.reloads, 1);
});

test("a listener that throws does not stop the reload", () => {
  const t = makeEnv({ htmlLang: "en" });
  const live = i18n.create(t.env);
  live.init();
  t.win.listeners.push(() => { throw new Error("boom"); });
  assert.equal(live.set("de"), true);
  assert.equal(t.log.reloads, 1);
});

test("the cookie carries Secure on https and never HttpOnly", () => {
  const t = makeEnv({ htmlLang: "en", secure: true });
  const live = i18n.create(t.env);
  live.init();
  live.set("de");
  const c = t.log.cookies.at(-1);
  assert.match(c, /; Secure$/);
  assert.doesNotMatch(c, /HttpOnly/i);
});

test("the bar becomes two buttons DE and EN with aria-pressed, built from text only", () => {
  const t = makeEnv({ htmlLang: "de" });
  const live = i18n.create(t.env);
  live.init();
  const bar = t.bars[0];
  assert.equal(bar.getAttribute("role"), "group");
  assert.deepEqual(bar.children.map((b) => b.textContent), ["DE", "EN"]);
  assert.deepEqual(bar.children.map((b) => b.tag), ["button", "button"]);
  assert.deepEqual(bar.children.map((b) => b.type), ["button", "button"]);
  assert.deepEqual(bar.children.map((b) => b.getAttribute("aria-pressed")), ["true", "false"]);
  assert.deepEqual(bar.children.map((b) => b.getAttribute("title")), ["Deutsch", "English"]);
  assert.equal(bar.children.some((b) => b.textContent === "OLD LINK"), false);   // the server-rendered links are gone
  bar.children[1].click();                                                         // EN
  assert.equal(t.win.gehirnLang, "en");
  assert.deepEqual(bar.children.map((b) => b.getAttribute("aria-pressed")), ["false", "true"]);
  assert.equal(t.log.reloads, 1);
});

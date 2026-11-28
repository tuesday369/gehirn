// SPDX-License-Identifier: AGPL-3.0-or-later
// i18n.js -- the language switch of the graph page: which language is chosen, how the choice is kept, and the "DE | EN" buttons.
//
// WHAT: sets `window.gehirnLang` ("en" or "de") before any other script runs, keeps the choice (localStorage and the cookie `gehirn_lang`), turns the
//   two links of the server-rendered language bar into two buttons, and on a switch: sets <html lang> and the document title, fires the event
//   `gehirn:langchange` on `window` (detail: { lang, previous }) and reloads the page, because the boards, legend and controls are rendered by the server
//   in the language of the request. Modules (brain3d, workwin, firing, gehirn.js) keep their OWN tables { en: {}, de: {} } and a local `tr(key)` that reads
//   `window.gehirnLang` at call time; they listen to the event to re-label what they draw.
// WHY SO: * The server decides the first language of a page (cookie, then Accept-Language, then English) and writes it into <html lang>. This script
//   starts from that, so what the script says and what the server rendered never differ on the first view. The browser cannot read the Accept-Language
//   header, so `navigator.languages` stands in for it only when the page carries no usable <html lang>.
//   * Only the two names of LANGS are ever accepted -- from the cookie, from the storage, from a click. Anything else is ignored, never stored, never echoed.
//   * Everything is wrapped so that a blocked storage or cookie (private mode, policy) costs the persistence but never the page.
//   * No innerHTML, no eval, no network: the script builds two buttons with textContent. It is a classic script under the nonce-only CSP of the page.
//   * The pure parts (checkLang, parseAcceptLanguage, detect, titleFor) and a `create(env)` factory with injected browser parts are exported for
//   node tests (tests/js/i18n.test.mjs), so the logic is run without a browser.
// USAGE:  <script src="gehirn/i18n.js" integrity=".." nonce=".."></script> (first script of the page). In another module:
//   const lang = window.gehirnLang; window.addEventListener("gehirn:langchange", (e) => relabel(e.detail.lang));
//   window.gehirnI18n.set("de") switches (the buttons call it).
// PITFALLS: the reload after a switch drops the state of the page (camera, selection); that is the price of server-rendered text. A switch to the
//   language that is already set does nothing (no event, no reload). Cookie and storage are not secrets: they hold one of two words.
(function (root) {
  "use strict";

  var LANGS = ["en", "de"];
  var BAR_ORDER = ["de", "en"];            // the order of the two buttons
  var NAMES = { en: "English", de: "Deutsch" };
  var KEY = "gehirn_lang";                  // localStorage key AND cookie name
  var SYNC_KEY = "gehirn_lang_synced";      // sessionStorage: the one reload that brings the page in line with a stored choice
  var MAX_AGE = 365 * 24 * 3600;
  var EVENT = "gehirn:langchange";
  var ACCEPT_MAX = 300;
  var Q_RE = /^(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)$/;
  // document titles: English title -> German title (the server writes the title in the language of the request)
  var TITLES = { "Gehirn": "Gehirn", "Gehirn: file": "Gehirn: Datei" };

  /** The value when it is exactly "en" or "de", else null. No case folding, no trimming, no region. */
  function checkLang(v) {
    return typeof v === "string" && LANGS.indexOf(v) >= 0 ? v : null;
  }

  /** First of LANGS that a list of language tags prefers (in the given order; a region counts as its primary language), else null. */
  function fromTags(tags) {
    if (!Array.isArray(tags)) return null;
    for (var i = 0; i < tags.length && i < 20; i++) {
      if (typeof tags[i] !== "string") continue;
      var primary = tags[i].trim().toLowerCase().split("-")[0];
      if (LANGS.indexOf(primary) >= 0) return primary;
    }
    return null;
  }

  /** The language an Accept-Language header prefers (q-values; q=0 = not acceptable; a bad q = not acceptable), else null. Same rules as the server. */
  function parseAcceptLanguage(header) {
    if (typeof header !== "string" || header.length > ACCEPT_MAX) return null;
    var best = null;
    var parts = header.split(",").slice(0, 20);
    for (var i = 0; i < parts.length; i++) {
      var pieces = parts[i].trim().split(";");
      var primary = pieces[0].trim().toLowerCase().split("-")[0];
      if (LANGS.indexOf(primary) < 0) continue;
      var q = 1;
      for (var j = 1; j < pieces.length; j++) {
        var kv = pieces[j].trim().split("=");
        if (kv[0].trim().toLowerCase() === "q") {
          var raw = (kv[1] || "").trim();
          q = Q_RE.test(raw) ? parseFloat(raw) : 0;
        }
      }
      if (q > 0 && (best === null || q > best.q)) best = { q: q, lang: primary };
    }
    return best ? best.lang : null;
  }

  /** The language to start with. Sources in order: cookie, storage, the <html lang> the server wrote, the browser's language list, "en". */
  function detect(s) {
    s = s || {};
    return checkLang(s.cookie) || checkLang(s.stored) || checkLang(s.htmlLang) || fromTags(s.navigatorLanguages) || "en";
  }

  /** The title of the page in `lang` (it knows the titles of this page in both directions; an unknown title stays as it is). */
  function titleFor(title, lang) {
    if (typeof title !== "string") return title;
    var l = checkLang(lang) || "en";
    var keys = Object.keys(TITLES);
    for (var i = 0; i < keys.length; i++) {
      if (title === keys[i] || title === TITLES[keys[i]]) return l === "de" ? TITLES[keys[i]] : keys[i];
    }
    return title;
  }

  /** The value of the cookie `name` in a document.cookie string, or null. */
  function cookieValue(cookieText, name) {
    var parts = String(cookieText || "").split(";");
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i].trim();
      if (p.slice(0, name.length + 1) === name + "=") return p.slice(name.length + 1);
    }
    return null;
  }

  /** `create(env)` -> the live object. `env` holds the browser parts so that a test can hand in fakes:
   *  { win, doc, local, session, cookieText(), writeCookie(text), reload(), secure, navigatorLanguages } */
  function create(env) {
    var win = env.win, doc = env.doc;

    function readCookie() { try { return checkLang(cookieValue(env.cookieText(), KEY)); } catch (e) { return null; } }
    function readStored() { try { return checkLang(env.local && env.local.getItem(KEY)); } catch (e) { return null; } }

    function persist(lang) {
      try { if (env.local) env.local.setItem(KEY, lang); } catch (e) { /* storage blocked: the cookie may still work */ }
      try { env.writeCookie(KEY + "=" + lang + "; Path=/; Max-Age=" + MAX_AGE + "; SameSite=Strict" + (env.secure ? "; Secure" : "")); } catch (e) { /* cookie blocked */ }
    }

    var api = {
      LANGS: LANGS.slice(),
      get: function () { return win.gehirnLang; },
      /** Switch the language. Returns true when something changed. */
      set: function (value) {
        var lang = checkLang(value);
        if (!lang || lang === win.gehirnLang) return false;
        var previous = win.gehirnLang;
        win.gehirnLang = lang;
        persist(lang);
        doc.documentElement.lang = lang;
        doc.title = titleFor(doc.title, lang);
        syncBar();
        try {
          win.dispatchEvent(new env.CustomEvent(EVENT, { detail: { lang: lang, previous: previous } }));
        } catch (e) { /* a listener that throws must not stop the reload below */ }
        if (doc.querySelector("[data-lang-bar]")) env.reload();  // the server-rendered text can only follow by a new request
        return true;
      },
    };

    function syncBar() {
      var buttons = doc.querySelectorAll("[data-lang-bar] button[data-lang]");
      for (var i = 0; i < buttons.length; i++) {
        buttons[i].setAttribute("aria-pressed", buttons[i].getAttribute("data-lang") === win.gehirnLang ? "true" : "false");
      }
    }

    /** Replace the content of the server-rendered bar (links and a marker) by two buttons. Nothing of the old content is read as HTML. */
    function enhance() {
      var bars = doc.querySelectorAll("[data-lang-bar]");
      for (var b = 0; b < bars.length; b++) {
        var bar = bars[b];
        while (bar.firstChild) bar.removeChild(bar.firstChild);
        bar.setAttribute("role", "group");
        for (var i = 0; i < BAR_ORDER.length; i++) {
          (function (code) {
            var btn = doc.createElement("button");
            btn.type = "button";
            btn.className = "lang-opt";
            btn.setAttribute("data-lang", code);
            btn.setAttribute("lang", code);
            btn.setAttribute("title", NAMES[code]);
            btn.textContent = code.toUpperCase();
            btn.addEventListener("click", function () { api.set(code); });
            bar.appendChild(btn);
          })(BAR_ORDER[i]);
        }
      }
      syncBar();
    }

    /** Start: decide the language, expose it, and bring the page in line with a stored choice (at most one reload per tab session). */
    api.init = function () {
      var htmlLang = checkLang(doc.documentElement.getAttribute("lang"));
      var cookie = readCookie(), stored = readStored();
      win.gehirnLang = htmlLang || detect({ cookie: cookie, stored: stored, htmlLang: null, navigatorLanguages: env.navigatorLanguages });
      win.gehirnI18n = api;
      if (!cookie && stored && stored !== win.gehirnLang && htmlLang) {  // cookies were cleared but the storage remembers: the server rendered the other language
        var done = false;
        try { done = !!(env.session && env.session.getItem(SYNC_KEY)); } catch (e) { done = true; }
        if (!done && env.session) {
          try { env.session.setItem(SYNC_KEY, "1"); } catch (e) { return enhance(); }
          persist(stored);
          return env.reload();
        }
      }
      // keep the two copies of a CHOICE in line, but never turn the automatic default into a choice (no cookie, no stored value: nothing is written)
      if (cookie && stored !== cookie) persist(cookie);
      else if (!cookie && stored === win.gehirnLang) persist(stored);
      enhance();
    };
    return api;
  }

  var exported = { create: create, checkLang: checkLang, fromTags: fromTags, parseAcceptLanguage: parseAcceptLanguage, detect: detect, titleFor: titleFor,
                   cookieValue: cookieValue, LANGS: LANGS, KEY: KEY, EVENT: EVENT };
  if (typeof module === "object" && module && module.exports) module.exports = exported;  // node test
  if (typeof root.document === "object" && root.document && typeof root.addEventListener === "function") {
    var local = null, session = null;
    try { local = root.localStorage; } catch (e) { local = null; }
    try { session = root.sessionStorage; } catch (e) { session = null; }
    create({
      win: root, doc: root.document, local: local, session: session, CustomEvent: root.CustomEvent,
      cookieText: function () { return root.document.cookie; },
      writeCookie: function (text) { root.document.cookie = text; },
      reload: function () { root.location.reload(); },
      secure: root.location && root.location.protocol === "https:",
      navigatorLanguages: root.navigator ? (root.navigator.languages ? Array.prototype.slice.call(root.navigator.languages) : [root.navigator.language]) : [],
    }).init();
  }
})(typeof window !== "undefined" ? window : this);

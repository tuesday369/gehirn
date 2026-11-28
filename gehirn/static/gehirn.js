// SPDX-License-Identifier: AGPL-3.0-or-later
// gehirn.js -- the moving graph of the gehirn page.
//
// WHAT: loads the points and lines of the snapshot (the URL is in the data-source attribute of the graph box) into force-graph (vendored next to
//   this file) and gives three views (rings, topics, links), the topic filter, search + fly to, a selection panel with the lines and their
//   finding places, and a tooltip. The page opens in "links": the points move; "rings" stands still and is one click away.
//   Every line says WHY it is there. Its type (k) gives colour, dash pattern and arrow (source -> target); hovering it shows
//   "<source> -> <target> . <type> . <file:line> »<the line of the file>«" (w), clicking it opens the same in the panel. Hovering a point dims
//   everything except its neighbours. The legend filters by sort and by type; "Names" shows every name.
// WHY SO: our own code, served only with a CSP nonce and an SRI hash. RULE for every line below: NO innerHTML, NO insertAdjacentHTML, NO
//   string-built markup. Every foreign text goes through textContent or canvas fillText. force-graph's own tooltip renders labels as HTML,
//   and its default label accessor is the attribute `name` -- so nodeLabel/linkLabel are switched off explicitly and the points carry `n`, not
//   `name`. The colours are CSS variables of the page (one set per view mode), read once at start.
// PITFALLS: links arrive as {q, z}; force-graph replaces source/target by the point objects after the first tick -- `endOf()` handles both.
//   Ring coordinates come from the server (rx/ry) so the "rings" picture is the same on every device; the other two views let the forces run.
//   360-degree turn (gh-turn slider, gh-turn-auto button): the COORDINATES are rotated (rotatePositions), never the canvas -- force-graph's
//   shadow canvas for hit-testing would not turn with a CSS/ctx rotation. Everything that holds a position turns together: x/y, vx/vy, fx/fy,
//   rx/ry, anchors.

// ROTATION-BEGIN -- pure, no DOM.
// Rotates every stored position of the graph by delta radians around the origin (rings and centre are invariant under it).
function rotatePositions(points, anchors, delta) {
  "use strict";
  var c = Math.cos(delta), s = Math.sin(delta);
  function turn(o, kx, ky) {
    if (typeof o[kx] !== "number" || typeof o[ky] !== "number") { return; }  // null / undefined = not set (e.g. fx while the point floats)
    var x = o[kx], y = o[ky];
    o[kx] = x * c - y * s;
    o[ky] = x * s + y * c;
  }
  (points || []).forEach(function (p) {
    turn(p, "x", "y"); turn(p, "vx", "vy"); turn(p, "fx", "fy"); turn(p, "rx", "ry");
  });
  Object.keys(anchors || {}).forEach(function (k) { turn(anchors[k], "x", "y"); });
}
// ROTATION-END

// DISPLAY-BEGIN -- pure, no DOM.
// Is a repo point "active"? The NUMBER of worktrees decides when the data carries it (`wt`); otherwise the info text is read with a digit boundary
// in front of the 0, so "10 worktrees" and "20 worktrees" are not taken for none.
function repoActive(wt, info) {
  "use strict";
  if (typeof wt === "number" && isFinite(wt)) { return wt > 0; }
  var t = typeof info === "string" ? info.toLowerCase() : "";
  return !/(^|[^0-9])0 worktrees/.test(t) && (t.indexOf("worktrees") >= 0 || t.indexOf("branches") >= 0);
}
// May the lines show the particle flow? Only when the viewer switched it on (`on`, off by default) AND the system does not ask for reduced motion.
// Perpetual decorative animation is not the default and never runs against that setting.
function flowAllowed(on, reduced) {
  "use strict";
  return on === true && reduced !== true;
}
// DISPLAY-END

(function () {
  "use strict";
  var box = document.getElementById("gh-graph");
  if (!box) { return; }
  var ID_RE = /^[mrtgpa][0-9a-f]{12}$/;
  // I18N-BEGIN
  // ---- language: the texts of this script, one table per language (the server renders the page in the language of the request and i18n.js reloads
  // the page on a switch, so the language is fixed for the life of this script). The keys of the line types are the codes of data.typen.
  var L10N = {
    en: {
      "sort.m": "Centre", "sort.r": "Rule", "sort.t": "Topic", "sort.g": "Repo", "sort.p": "Plan", "sort.a": "Task",
      "alive.fresh": "alive (heartbeat within 30 min)", "alive.quiet": "quiet (heartbeat 30 min to 2 h ago)", "alive.old": "old (heartbeat over 2 h ago)",
      "alive.none": "no heartbeat line",
      "line.builds-on": "builds on plan", "line.refers-to": "refers to plan", "line.rule": "relies on rule", "line.repo": "works in repo",
      "line.centre": "centre file names", "line.topic": "belongs to topic (name rule)", "line.names": "names",
      "lib.missing": "The graph library is not loaded: boards only.", "data.failed": "Graph data not readable ({msg}): boards only.",
      "st.active": "Active", "st.quiet": "Quiet", "st.old": "Old (heartbeat over 2 h)", "st.none": "No heartbeat", "st.idle": "Idle", "st.force": "In force",
      "st.point": "Point", "close": "Close selection", "updated": "Updated {t}", "commit": "Commit: {c}", "ago": ", {n} min ago", "shortlink": " · short link plans/",
      "docs.h": "Linked documents", "docs.read": "Read file ({n})", "docs.none": "No directly linked documents.",
      "deps.h": "Dependencies & connections ({n})", "deps.none": "No line: no file mentions this point, and it mentions none.", "deps.more": "… and {n} more",
      "named": " · named {c} times, this is the first place", "from": "from ", "to": "to ", "degrees": "{n} degrees"
    },
    de: {
      "sort.m": "Mitte", "sort.r": "Regel", "sort.t": "Thema", "sort.g": "Repo", "sort.p": "Plan", "sort.a": "Aufgabe",
      "alive.fresh": "aktiv (Heartbeat innerhalb von 30 Min.)", "alive.quiet": "ruhig (Heartbeat vor 30 Min. bis 2 Std.)", "alive.old": "alt (Heartbeat vor über 2 Std.)",
      "alive.none": "keine Heartbeat-Zeile",
      "line.builds-on": "baut auf Plan auf", "line.refers-to": "verweist auf Plan", "line.rule": "stützt sich auf Regel", "line.repo": "arbeitet in Repo",
      "line.centre": "Datei der Mitte nennt", "line.topic": "gehört zum Thema (Namensregel)", "line.names": "nennt",
      "lib.missing": "Die Graph-Bibliothek ist nicht geladen: nur die Boards.", "data.failed": "Graphdaten nicht lesbar ({msg}): nur die Boards.",
      "st.active": "Aktiv", "st.quiet": "Ruhig", "st.old": "Alt (Heartbeat über 2 Std.)", "st.none": "Kein Heartbeat", "st.idle": "Inaktiv", "st.force": "In Kraft",
      "st.point": "Punkt", "close": "Auswahl schließen", "updated": "Geändert {t}", "commit": "Commit: {c}", "ago": ", vor {n} Min.", "shortlink": " · Kurzlink plans/",
      "docs.h": "Verknüpfte Dokumente", "docs.read": "Datei lesen ({n})", "docs.none": "Keine direkt verknüpften Dokumente.",
      "deps.h": "Abhängigkeiten & Verbindungen ({n})", "deps.none": "Keine Linie: Keine Datei erwähnt diesen Punkt, und er erwähnt keine.", "deps.more": "… und {n} weitere",
      "named": " · {c}-mal genannt, dies ist die erste Fundstelle", "from": "von ", "to": "nach ", "degrees": "{n} Grad"
    }
  };
  function currentLang() { var l = window.gehirnLang || document.documentElement.getAttribute("lang"); return l === "de" ? "de" : "en"; }
  /** The text of `key` in the current language (English when a key is missing there, the key itself when it is missing everywhere); `{name}` is replaced by params[name]. */
  function tr(key, params) {
    var table = L10N[currentLang()];
    var text = Object.prototype.hasOwnProperty.call(table, key) ? table[key] : (Object.prototype.hasOwnProperty.call(L10N.en, key) ? L10N.en[key] : key);
    return text.replace(/\{([a-z]+)\}/g, function (m, name) { return params && Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : m; });
  }
  function sortName(s) { return tr("sort." + s); }
  function aliveText(l) { return tr("alive." + l); }
  // I18N-END
  var RINGS = [110, 250, 400, 600, 740];  // = graph.RING_RADII (rings 1-5)
  var START_VIEW = "links";  // the view at start; boards.page_html presses the same button (aria-pressed) before this script runs
  var TYPE_RE = /^[a-z][a-z-]{0,19}$/;  // a type key lands in a CSS variable name: only this shape is used
  var FILE_URL = box.getAttribute("data-file") || "gehirn/file/";
  var CARD_URL = box.getAttribute("data-card") || "gehirn/card/";  // + <point id> + ".json": the object card of a plan (plan-panel.js draws it)

  function el(tag, text, cls) {
    var e = document.createElement(tag);
    if (text !== undefined && text !== null) { e.textContent = String(text); }
    if (cls) { e.className = cls; }
    return e;
  }
  function notice(text) {
    var p = el("p", text, "hinweis");
    box.parentNode.insertBefore(p, box);
  }
  if (typeof window.ForceGraph !== "function") { notice(tr("lib.missing")); return; }

  var css = getComputedStyle(document.body);
  function v(name, fallback) { var x = css.getPropertyValue(name).trim(); return x || fallback; }
  var COLOR, LINE, LINE_BRIGHT, TEXT, GUIDE, FONT, GROUND;
  function readColors() {
    css = getComputedStyle(document.body);
    COLOR = { m: v("--g-centre", "#ffffff"), r: v("--g-rule", "#199e70"), t: v("--g-topic", "#d95926"), g: v("--g-repo", "#c3c2b7"),
              p: v("--g-plan", "#3987e5"), fresh: v("--g-fresh", "#ffffff"), quiet: v("--g-quiet", "#c3c2b7"), old: v("--g-old", "#77756e"),
              none: v("--g-none", "#5a5852") };
    LINE = v("--g-line", "rgba(200,196,186,0.16)"), LINE_BRIGHT = v("--g-line-bright", "rgba(217,162,106,0.9)");
    TEXT = v("--t", "#d8d4ca"), GUIDE = v("--g-guide", "rgba(200,196,186,0.10)"), FONT = v("--font", "sans-serif");
    GROUND = v("--f", "#262523");  // the halo behind every label: text stays readable over lines and dots
  }
  readColors();

  function withAlpha(color, a) {  // "#rrggbb" / "#rgb" -> rgba(...) with alpha a; anything else is passed through
    var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color);
    if (!m) { return color; }
    var h = m[1].length === 3 ? m[1].replace(/./g, "$&$&") : m[1];
    return "rgba(" + parseInt(h.slice(0, 2), 16) + "," + parseInt(h.slice(2, 4), 16) + "," + parseInt(h.slice(4, 6), 16) + "," + a + ")";
  }
  // The line types: word, dash pattern (from the server table graph.LINE_TYPES, so legend and canvas cannot drift) and the colours of one type in
  // its three states (normal / dim = dimmed while something else is in focus / bright = in focus). Filled from data.typen in start().
  var TYPES = {};
  function buildTypes(types) {
    Object.keys(types || {}).forEach(function (k) {
      if (!TYPE_RE.test(k) || !Array.isArray(types[k])) { return; }
      var color = v("--g-k-" + k, "#a8a499");
      TYPES[k] = { word: L10N.en["line." + k] !== undefined ? tr("line." + k) : String(types[k][0]), dash: (types[k][1] || []).map(Number), color: color, normal: withAlpha(color, 0.5), dim: withAlpha(color, 0.07) };
    });
    if (!TYPES.names) { TYPES.names = { word: tr("line.names"), dash: [], color: "#a8a499", normal: withAlpha("#a8a499", 0.5), dim: withAlpha("#a8a499", 0.07) }; }
  }
  function typeOf(l) { return TYPES[l.k] || TYPES.names; }

  var tip = el("div", null, "gh-tip");  // appended AFTER the graph is built: force-graph empties its container on init
  tip.hidden = true;
  tip.setAttribute("role", "status");
  var info = document.getElementById("gh-info");
  var hits = document.getElementById("gh-hits");
  var searchField = document.getElementById("gh-search");
  var topicSelect = document.getElementById("gh-topic");
  var viewButtons = Array.prototype.slice.call(document.querySelectorAll("[data-view]"));
  var legendSorts = Array.prototype.slice.call(document.querySelectorAll("[data-sort]"));  // legend buttons (boards.page_html): show only this sort
  var legendTypes = Array.prototype.slice.call(document.querySelectorAll("[data-type]"));  // ... only this line type
  var namesButton = document.getElementById("gh-names");
  var turnSlider = document.getElementById("gh-turn");
  var turnAuto = document.getElementById("gh-turn-auto");
  var flowButton = document.getElementById("gh-flow");

  fetch(box.getAttribute("data-source"), { credentials: "same-origin", cache: "no-store" })
    .then(function (r) { if (!r.ok) { throw new Error("HTTP " + r.status); } return r.json(); })
    .then(start)
    .catch(function (e) { notice(tr("data.failed", { msg: e.message })); });

  function start(data) {
    buildTypes(data.typen);
    var points = data.punkte || [], byId = {}, neighbours = {};
    points.forEach(function (p) { byId[p.id] = p; neighbours[p.id] = []; p.rx = p.x; p.ry = p.y; });
    var lines = [], typePoints = {}, countType = {}, countSort = {};
    points.forEach(function (p) { countSort[p.s] = (countSort[p.s] || 0) + 1; });
    (data.linien || []).forEach(function (l) {
      if (!byId[l.q] || !byId[l.z]) { return; }
      var k = TYPES[l.k] ? l.k : "names";
      lines.push({ source: l.q, target: l.z, f: l.f, c: l.c, k: k, w: l.w });
      neighbours[l.q].push({ id: l.z, f: l.f, out: true, k: k });
      neighbours[l.z].push({ id: l.q, f: l.f, out: false, k: k });
      countType[k] = (countType[k] || 0) + 1;
      typePoints[k] = typePoints[k] || {};
      typePoints[k][l.q] = true;
      typePoints[k][l.z] = true;
    });
    var anchors = {}, nt = (data.bereiche || []).length;
    (data.bereiche || []).forEach(function (b, i) {
      var w = -Math.PI / 2 + 2 * Math.PI * i / Math.max(nt, 1);
      anchors[b[0]] = { x: 380 * Math.cos(w), y: 380 * Math.sin(w) };
    });
    var ORIGIN = { x: 0, y: 0 };
    // state. selected / selectedLine = what was clicked (panel open); hoverPoint / hoverLine = what the pointer is on right now.
    // lit = the clicked thing and its neighbours, hoverLit = the hovered point and its neighbours (the rest is dimmed); the click wins.
    var view = START_VIEW, topic = "", filterSort = "", filterType = "", names = false;
    var selected = null, selectedLine = null, lit = null, hoverPoint = null, hoverLit = null, hoverLine = null, mouse = { x: 0, y: 0 };

    var GREEN = "#2ecc71", YELLOW = "#f1c40f", BLUE = "#3498db", RED = "#e74c3c";
    function nodeStatus(p) {  // the badge and the halo of a point: from its sort and, for a task, from its heartbeat only
      if (p.s === "a") {
        if (p.l === "fresh") { return { code: "green", label: tr("st.active"), active: true, color: GREEN }; }
        if (p.l === "quiet") { return { code: "yellow", label: tr("st.quiet"), active: false, color: YELLOW }; }
        if (p.l === "old") { return { code: "red", label: tr("st.old"), active: false, color: RED }; }
        return { code: "blue", label: tr("st.none"), active: false, color: BLUE };
      }
      if (p.s === "g") {
        return repoActive(p.wt, (p.i || "").toLowerCase()) ? { code: "green", label: tr("st.active"), active: true, color: GREEN } : { code: "blue", label: tr("st.idle"), active: false, color: BLUE };
      }
      if (p.s === "m") { return { code: "green", label: tr("st.active"), active: true, color: GREEN }; }
      if (p.s === "r") { return { code: "green", label: tr("st.force"), active: false, color: GREEN }; }
      return { code: "blue", label: L10N.en["sort." + p.s] !== undefined ? sortName(p.s) : tr("st.point"), active: false, color: BLUE };
    }

    function endOf(x) { return typeof x === "object" ? x : byId[x]; }
    function shown(p) {
      if (topic && p.b !== topic && p.s !== "m") { return false; }
      if (filterSort && p.s !== filterSort && p.s !== "m") { return false; }
      return !filterType || !!(typePoints[filterType] && typePoints[filterType][p.id]);
    }
    function lineShown(l) { return (!filterType || l.k === filterType) && shown(endOf(l.source)) && shown(endOf(l.target)); }
    function focus() { return lit || hoverLit; }
    function lineState(l) {  // "bright" (in focus) | "dim" (something else is) | "normal"
      var q = endOf(l.source).id, z = endOf(l.target).id;
      if (selectedLine) { return l === selectedLine ? "bright" : "dim"; }
      var id = selected || hoverPoint;
      if (id) { return q === id || z === id ? "bright" : "dim"; }
      return hoverLine === l ? "bright" : "normal";
    }
    function neighbourMap(p) {
      var m = {};
      m[p.id] = true;
      neighbours[p.id].forEach(function (n) { m[n.id] = true; });
      return m;
    }
    function radius(p) {
      if (p.s === "m") { return 13; }
      if (p.s === "t") { return 7.5; }
      if (p.s === "r" || p.s === "g") { return 6; }
      if (p.s === "p") { return 2.6 + Math.min(p.g, 30) * 0.16; }
      return 2.1 + Math.min(p.g, 10) * 0.22 + (p.l === "fresh" ? 2.6 : p.l === "quiet" ? 1.2 : 0);  // living work is bigger
    }
    function colorOf(p) { return nodeStatus(p).color; }
    function clip(text, n) { return text.length > n ? text.slice(0, n - 1) + "…" : text; }
    function pullTo(target, k) {
      var ns = [];
      function force(alpha) {
        for (var i = 0; i < ns.length; i++) {
          var n = ns[i], z = target(n);
          if (!z || n.fx != null) { continue; }
          n.vx += (z.x - n.x) * k * alpha;
          n.vy += (z.y - n.y) * k * alpha;
        }
      }
      force.initialize = function (n) { ns = n; };
      return force;
    }
    var topicForce = pullTo(function (n) { return anchors[n.b] || ORIGIN; }, 0.09);
    var centreForce = pullTo(function () { return ORIGIN; }, 0.025);

    // the text of a line, for the tooltip and the panel: "<source> -> <target> . <type> . <file:line> »<the line of the file>«".
    // The file:line is left out for the topic type (its finding place IS the sentence w).
    function lineText(l) {
      var q = endOf(l.source), z = endOf(l.target);
      var s = q.n + " → " + z.n + " · " + typeOf(l).word;
      if (l.k !== "topic" && l.f) { s += " · " + l.f; }
      if (l.w) { s += " »" + l.w + "«"; }
      return s;
    }
    function showTip(text, kind) {
      tip.textContent = text;
      tip.setAttribute("data-kind", kind);
      tip.hidden = false;
      var left = Math.min(mouse.x + 14, box.clientWidth - tip.offsetWidth - 4);
      var top = mouse.y - tip.offsetHeight - 12;
      tip.style.left = Math.max(left, 4) + "px";
      tip.style.top = (top >= 4 ? top : mouse.y + 18) + "px";
    }

    var flowOn = false;  // the particle flow on the lines: off until the viewer switches it on (button "Flow"); never with reduced motion
    function reducedMotionNow() {
      return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    }

    var graph = new window.ForceGraph(box)
      .width(box.clientWidth).height(box.clientHeight)
      .nodeId("id").linkSource("source").linkTarget("target")
      .nodeLabel(function () { return null; })   // force-graph would render this as HTML: off, our tooltip uses textContent
      .linkLabel(function () { return null; })
      .nodeVisibility(shown)
      .linkVisibility(lineShown)
      .linkColor(function (l) { var t = typeOf(l), z = lineState(l); return z === "bright" ? t.color : z === "dim" ? t.dim : t.normal; })
      .linkWidth(function (l) { var z = lineState(l); return z === "bright" ? 2 : z === "dim" ? 0.4 : 0.7; })
      .linkLineDash(function (l) { var d = typeOf(l).dash; return d.length ? d : null; })
      .linkDirectionalArrowLength(function (l) { return lineState(l) === "bright" ? 7 : 3.4; })  // graph units: small until you zoom in
      .linkDirectionalArrowRelPos(0.62)
      .linkDirectionalParticles(function (l) {
        if (!flowAllowed(flowOn, reducedMotionNow())) { return 0; }  // no perpetual animation unless switched on and allowed
        var z = lineState(l);
        if (z === "bright") { return 5; }
        if (z === "dim") { return 0; }
        var qs = nodeStatus(endOf(l.source)), zs = nodeStatus(endOf(l.target));
        if (qs.active || zs.active) { return 3; }
        return (l.k === "builds-on" || l.k === "centre" || l.k === "refers-to" || l.k === "repo") ? 2 : 1;
      })
      .linkDirectionalParticleSpeed(function (l) {
        var z = lineState(l);
        if (z === "bright") { return 0.016; }
        var qs = nodeStatus(endOf(l.source)), zs = nodeStatus(endOf(l.target));
        if (qs.active || zs.active) { return 0.011; }
        return 0.006;
      })
      .linkDirectionalParticleWidth(function (l) {
        var z = lineState(l);
        if (z === "bright") { return 3.2; }
        var qs = nodeStatus(endOf(l.source)), zs = nodeStatus(endOf(l.target));
        if (qs.active || zs.active) { return 2.2; }
        return 1.4;
      })
      .linkDirectionalParticleColor(function (l) {
        var z = lineState(l);
        if (z === "bright") { return "#ffffff"; }
        var qs = nodeStatus(endOf(l.source)), zs = nodeStatus(endOf(l.target));
        if (qs.active || zs.active) { return GREEN; }
        return typeOf(l).color;
      })
      .linkPointerAreaPaint(function (l, f, ctx, k) {  // where a line answers to pointer and tap: 14 screen px wide at every zoom (a 0.7 unit line is hopeless at
        if (lineState(l) === "dim") { return; }  // overview zoom) -- and not at all while it is dimmed: with a point selected only ITS lines answer
        var q = endOf(l.source), z = endOf(l.target);
        ctx.strokeStyle = f;
        ctx.lineWidth = 14 / k;
        ctx.beginPath(); ctx.moveTo(q.x, q.y); ctx.lineTo(z.x, z.y); ctx.stroke();
      })
      .autoPauseRedraw(false)
      .cooldownTime(7000)
      .minZoom(0.08).maxZoom(14)
      .nodeCanvasObject(draw)
      .nodePointerAreaPaint(function (p, f, ctx) { ctx.fillStyle = f; ctx.beginPath(); ctx.arc(p.x, p.y, radius(p) + 3, 0, 2 * Math.PI); ctx.fill(); })
      .onRenderFramePre(function (ctx, k) {
        if (view !== "rings") { return; }
        ctx.save();
        ctx.strokeStyle = GUIDE;
        ctx.lineWidth = 1 / k;
        RINGS.forEach(function (r) { ctx.beginPath(); ctx.arc(0, 0, r, 0, 2 * Math.PI); ctx.stroke(); });
        ctx.restore();
      })
      .onNodeHover(function (p) {
        box.style.cursor = p || hoverLine ? "pointer" : "";
        hoverPoint = p ? p.id : null;
        hoverLit = p ? neighbourMap(p) : null;
        box.setAttribute("data-focus", String(Object.keys(focus() || {}).length));
        if (!p) { tip.hidden = true; return; }
        showTip(p.n + " · " + sortName(p.s) + (p.s === "a" ? " · " + (aliveText(p.l) || "") : ""), "point");
      })
      .onLinkHover(function (l) {
        hoverLine = l || null;
        box.style.cursor = l || hoverPoint ? "pointer" : "";
        if (!l) { tip.hidden = true; return; }
        showTip(lineText(l), "line");
      })
      .onNodeClick(function (p) { select(p); })
      .onLinkClick(function (l) { selectLine(l); })
      .onBackgroundClick(function () { select(null); });
    graph.graphData({ nodes: points, links: lines });
    // The 3D view (brain3d.js) sets the class b3-on on the body while it is open: the flat graph then stops drawing (it would use the CPU behind the
    // hidden box and starve the 3D frames) and goes on when the viewer leaves the 3D view. The event is sent by brain3d.js; the class covers "3D was opened first".
    function pauseFor3d(on) { if (on) { graph.pauseAnimation(); } else { graph.resumeAnimation(); } }
    window.addEventListener("gehirn:view3d", function (e) { pauseFor3d(!!(e.detail && e.detail.on)); });
    if (document.body.classList.contains("b3-on")) { pauseFor3d(true); }
    box.appendChild(tip);
    var linkStrength = graph.d3Force("link").strength();
    box.addEventListener("pointermove", function (e) { var r = box.getBoundingClientRect(); mouse.x = e.clientX - r.left; mouse.y = e.clientY - r.top; });
    function resizeGraph() {
      if (box.clientWidth && box.clientHeight) { graph.width(box.clientWidth).height(box.clientHeight); }
    }
    window.addEventListener("resize", resizeGraph);
    if (window.ResizeObserver) { new ResizeObserver(resizeGraph).observe(box); }

    function draw(p, ctx, k) {
      var r = radius(p), f = colorOf(p), fk = focus(), dim = fk && !fk[p.id] ? 0.16 : 1;
      ctx.globalAlpha = dim;
      ctx.beginPath();
      if (p.s === "r") {  // a diamond: rules
        ctx.moveTo(p.x, p.y - r); ctx.lineTo(p.x + r, p.y); ctx.lineTo(p.x, p.y + r); ctx.lineTo(p.x - r, p.y); ctx.closePath();
      } else if (p.s === "t") {  // a square: topics
        ctx.rect(p.x - r * 0.85, p.y - r * 0.85, r * 1.7, r * 1.7);
      } else if (p.s === "g") {  // a triangle: repos
        ctx.moveTo(p.x, p.y - r); ctx.lineTo(p.x + r, p.y + r * 0.8); ctx.lineTo(p.x - r, p.y + r * 0.8); ctx.closePath();
      } else {
        ctx.arc(p.x, p.y, r, 0, 2 * Math.PI);
      }
      if (p.s === "a" && p.l === "none") {
        ctx.strokeStyle = f; ctx.lineWidth = Math.max(0.6, 1 / k); ctx.stroke();
      } else {
        ctx.fillStyle = f; ctx.fill();
      }
      var st = nodeStatus(p);
      if (st.active || st.code === "green" || (p.s === "a" && p.l === "fresh")) {  // halo for active nodes
        ctx.strokeStyle = GREEN;
        ctx.globalAlpha = dim * 0.45;
        ctx.lineWidth = 2.8 / k;
        ctx.beginPath(); ctx.arc(p.x, p.y, r + 3.8 / k + 1.5, 0, 2 * Math.PI); ctx.stroke();
        ctx.globalAlpha = dim;
      }
      if (p.s === "m" || p.id === selected) {
        ctx.strokeStyle = p.id === selected ? LINE_BRIGHT : f;
        ctx.lineWidth = 2 / k;
        ctx.beginPath(); ctx.arc(p.x, p.y, r + 4 / k + 2, 0, 2 * Math.PI); ctx.stroke();
      }
      if ((!fk || fk[p.id]) && labelled(p, k)) {
        var size = p.s === "m" || p.s === "t" ? 12.5 : 11;
        ctx.font = (p.s === "m" || p.s === "t" ? "600 " : "") + size / k + "px " + FONT;
        ctx.fillStyle = TEXT;
        ctx.strokeStyle = GROUND;
        ctx.lineWidth = 3.5 / k;
        ctx.lineJoin = "round";
        var t = clip(p.n, p.s === "a" || p.s === "p" ? 30 : 24);
        if (view === "rings" && p.s !== "m") {  // radial, like a sunburst: neighbours on a ring never cover each other
          var w = Math.atan2(p.y, p.x), left = Math.cos(w) < 0, x = (left ? -1 : 1) * (r + 3.5 / k);
          ctx.save();
          ctx.translate(p.x, p.y);
          ctx.rotate(left ? w + Math.PI : w);
          ctx.textAlign = left ? "right" : "left";
          ctx.textBaseline = "middle";
          ctx.strokeText(t, x, 0);
          ctx.fillText(t, x, 0);
          ctx.restore();
        } else {
          ctx.textAlign = "center";
          ctx.textBaseline = "top";
          ctx.strokeText(t, p.x, p.y + r + 2.5 / k);
          ctx.fillText(t, p.x, p.y + r + 2.5 / k);
        }
      }
      ctx.globalAlpha = 1;
    }

    function labelled(p, k) {
      // which names stand on the canvas at zoom k: few at the overview, more when zoomed in; the selection and its neighbours always;
      // with the switch "Names" every visible point
      if (p.id === selected || p.s === "m" || p.s === "t" || names) { return true; }
      var fk = focus();
      if (fk && fk[p.id]) { return k > 0.9; }
      if (view === "rings") { return (p.s === "g" && k > 0.18) || (p.s === "r" && k > 0.9) || (p.s === "p" && k > 1.6) || (p.s === "a" && k > 2.6); }
      return ((p.s === "g" || p.s === "r") && k > 1.3) || (p.s === "p" && k > 2) || (p.s === "a" && k > 3);
    }

    function setView(a) {
      view = a;
      points.forEach(function (p) {
        if (a === "rings") { p.fx = p.rx; p.fy = p.ry; }
        else if ((a === "topics" && p.s === "t") || p.s === "m") { var w = p.s === "m" ? ORIGIN : (anchors[p.b] || ORIGIN); p.fx = w.x; p.fy = w.y; }
        else { p.fx = null; p.fy = null; }
      });
      graph.d3Force("topic", a === "topics" ? topicForce : null);
      graph.d3Force("centre", a === "links" ? centreForce : null);
      graph.d3Force("link").strength(a === "rings" ? 0 : (a === "topics" ? 0.015 : linkStrength));
      graph.d3Force("charge").strength(a === "rings" ? 0 : -24).distanceMax(320);
      graph.d3ReheatSimulation();
      viewButtons.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-view") === a ? "true" : "false"); });
      setTimeout(function () { graph.zoomToFit(700, 24, shown); }, a === "rings" ? 60 : 2600);
    }

    // ---- selection panel: a point or a line (everything foreign through textContent)
    function clearSelection() {
      selected = null;
      selectedLine = null;
      lit = null;
      info.replaceChildren();
      box.setAttribute("data-focus", String(Object.keys(focus() || {}).length));
    }
    function closeButton() {
      var close = el("button", "×", "gh-close");
      close.type = "button";
      close.setAttribute("aria-label", tr("close"));
      close.addEventListener("click", function () { select(null); });
      return close;
    }
    function flyButton(q, prefix) {
      var li = el("li"), b = el("button", prefix + q.n);
      b.type = "button";
      b.addEventListener("click", function () { fly(q); });
      li.appendChild(b);
      return li;
    }

    function select(p) {
      clearSelection();
      if (!p) { info.hidden = true; return; }
      selected = p.id;
      info.appendChild(closeButton());
      lit = neighbourMap(p);
      box.setAttribute("data-focus", String(Object.keys(lit).length));
      info.hidden = false;
      info.appendChild(el("h3", p.n));

      var st = nodeStatus(p);
      var badges = el("div", null, "gh-sb-badges");
      badges.appendChild(el("span", st.label, "gh-sb-badge gh-sb-st-" + st.code));
      if (p.mtime) { badges.appendChild(el("span", tr("updated", { t: p.mtime }), "gh-sb-badge gh-sb-updated")); }
      var commit = p.commit;
      if (!commit && p.i) {
        var cm = p.i.match(/\b([0-9a-f]{7,40})\b/i);
        if (cm) { commit = cm[1]; }
      }
      if (commit) {
        var cb = el("span", tr("commit", { c: String(commit).slice(0, 8) }), "gh-sb-badge gh-sb-commit");
        cb.title = tr("commit", { c: commit });
        badges.appendChild(cb);
      }
      info.appendChild(badges);

      var meta = el("div", null, "gh-sb-meta");
      var text = sortName(p.s) + (p.i ? " · " + p.i : "") + (p.s === "a" ? " · " + (aliveText(p.l) || "") + (p.la != null ? tr("ago", { n: p.la }) : "") : "");
      if (p.k && p.k.length) { text += tr("shortlink") + p.k.join(", plans/"); }
      meta.appendChild(el("p", text, "leise"));
      info.appendChild(meta);
      if (p.s === "p" && ID_RE.test(p.id)) { showCard(p); }

      var docs = el("div", null, "gh-sb-section");
      docs.appendChild(el("h4", tr("docs.h")));
      var docList = el("ul", null, "gh-sb-doc-list");
      var hasDocs = false;
      if (p.d && ID_RE.test(p.id)) {
        hasDocs = true;
        var li = el("li");
        var link = el("a", tr("docs.read", { n: p.n }), "gh-sb-doc-link");
        link.href = FILE_URL + p.id;
        li.appendChild(link);
        docList.appendChild(li);
      }
      var list = neighbours[p.id] || [];
      list.forEach(function (n) {
        var q = byId[n.id];
        if (q && (n.k === "builds-on" || n.k === "refers-to" || (n.f && n.f.indexOf(".md") >= 0))) {
          hasDocs = true;
          var liDoc = el("li");
          var bDoc = el("button", (n.out ? "→ " : "← ") + q.n, "gh-sb-doc-btn");
          bDoc.type = "button";
          bDoc.addEventListener("click", function () { fly(q); });
          liDoc.appendChild(bDoc);
          if (n.f) { liDoc.appendChild(el("span", " (" + n.f + ")", "leise")); }
          docList.appendChild(liDoc);
        }
      });
      if (!hasDocs) {
        docList.appendChild(el("li", tr("docs.none"), "leise"));
      }
      docs.appendChild(docList);
      info.appendChild(docs);

      var deps = el("div", null, "gh-sb-section");
      deps.appendChild(el("h4", tr("deps.h", { n: list.length })));
      var ul = el("ul", null, "gh-sb-dep-list");
      if (!list.length) {
        ul.appendChild(el("li", tr("deps.none"), "leise"));
      } else {
        list.slice(0, 16).forEach(function (n) {
          var q = byId[n.id], li = flyButton(q, n.out ? "→ " : "← ");
          li.appendChild(el("span", " · " + (TYPES[n.k] || TYPES.names).word + (n.k === "topic" ? "" : " · " + n.f), "leise"));
          ul.appendChild(li);
        });
        if (list.length > 16) { ul.appendChild(el("li", tr("deps.more", { n: list.length - 16 }), "leise")); }
      }
      deps.appendChild(ul);
      info.appendChild(deps);
    }

    // ---- the object card of a plan (plan-panel.js, loaded before this script; without it the panel is what it was): read only, drawn with textContent.
    var cardState = {};  // which groups of the card are open: kept across selections, so that choosing the next plan does not close what was open
    function showCard(p) {
      var panel = window.gehirnPlanPanel;
      if (!panel) { return; }
      var host = el("div", null, "gh-sb-section gh-card-host");
      info.appendChild(host);
      var opts = { lang: currentLang(), doc: document, state: cardState };
      panel.message(host, "loading", opts);
      fetch(CARD_URL + p.id + ".json", { credentials: "same-origin", cache: "no-store" })
        .then(function (r) { if (!r.ok) { throw new Error("HTTP " + r.status); } return r.json(); })
        .then(function (card) { if (selected === p.id && host.parentNode === info) { panel.render(host, card, opts); } })
        .catch(function (e) { if (selected === p.id && host.parentNode === info) { panel.message(host, "failed", opts, e.message); } });
    }

    function selectLine(l) {
      clearSelection();
      var q = endOf(l.source), z = endOf(l.target);
      selectedLine = l;
      tip.hidden = true;  // the panel says the same, in full
      lit = {};
      lit[q.id] = true;
      lit[z.id] = true;
      box.setAttribute("data-focus", "2");
      info.appendChild(closeButton());
      info.hidden = false;
      info.appendChild(el("h3", q.n + " → " + z.n));
      info.appendChild(el("p", typeOf(l).word + (l.k === "topic" || !l.f ? "" : " · " + l.f) + (l.c > 1 ? tr("named", { c: l.c }) : ""), "leise"));
      if (l.w) { info.appendChild(el("p", "»" + l.w + "«")); }
      var ul = el("ul");
      ul.appendChild(flyButton(q, tr("from")));
      ul.appendChild(flyButton(z, tr("to")));
      info.appendChild(ul);
    }

    function fly(p) {
      if (!shown(p)) { resetFilters(); }
      graph.centerAt(p.x, p.y, window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 800);
      graph.zoom(Math.max(graph.zoom(), 3.2), window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 800);
      select(p);
    }

    // ---- filters: topic (select), sort and type (legend buttons: one at a time, tapping it again clears), names switch
    // reportFilter / data-focus: the state as data-* attributes of the graph box -- numbers and ids only, never foreign text. The canvas cannot be
    // read, so a browser test reads these (how many points / lines are shown, which filter is on, how many points are in focus).
    function reportFilter() {
      box.setAttribute("data-f-sort", filterSort);
      box.setAttribute("data-f-type", filterType);
      box.setAttribute("data-f-topic", topic);
      box.setAttribute("data-names", names ? "1" : "0");
      box.setAttribute("data-shown-points", String(points.filter(shown).length));
      box.setAttribute("data-shown-lines", String(lines.filter(lineShown).length));
    }
    function markPressed() {
      legendSorts.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-sort") === filterSort ? "true" : "false"); });
      legendTypes.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-type") === filterType ? "true" : "false"); });
    }
    function filterApplied(refit) {
      if (selected && !shown(byId[selected])) { select(null); }
      if (selectedLine && !lineShown(selectedLine)) { select(null); }
      graph.nodeVisibility(shown);
      graph.linkVisibility(lineShown);
      markPressed();
      reportFilter();
      if (refit) { setTimeout(function () { graph.zoomToFit(600, 24, shown); }, 60); }
    }
    function resetFilters() {
      topic = "";
      filterSort = "";
      filterType = "";
      topicSelect.value = "";
      filterApplied(false);
    }

    function search(text) {
      var q = text.trim().toLowerCase();
      if (q.length < 2) { return []; }
      var out = [];
      points.forEach(function (p) {
        var n = p.n.toLowerCase(), k = p.k || [], rank = -1;
        if (n === q || k.indexOf(q) >= 0 || k.indexOf(q + ".md") >= 0) { rank = 0; }
        else if (n.indexOf(q) === 0 || n.indexOf("plan-" + q) === 0) { rank = 1; }
        else if (k.some(function (x) { return x.indexOf(q) === 0; })) { rank = 2; }
        else if (n.indexOf(q) > 0) { rank = 3; }
        if (rank >= 0) { out.push([rank, n.length, p]); }
      });
      out.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
      return out.slice(0, 8).map(function (x) { return x[2]; });
    }
    function showHits() {
      hits.replaceChildren();
      var q = searchField.value.trim();
      if (q.length < 2) { return; }
      var found = search(q);
      found.forEach(function (p) {
        var b = el("button", p.n + " · " + sortName(p.s));
        b.type = "button";
        b.addEventListener("click", function () { fly(p); });
        hits.appendChild(b);
      });
      if (found.length > 0) {
        var top = found[0];
        hoverPoint = top.id;
        hoverLit = neighbourMap(top);
        box.setAttribute("data-focus", String(Object.keys(hoverLit).length));
        fly(top);
      }
    }
    searchField.addEventListener("input", showHits);
    searchField.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); var t = search(searchField.value); if (t.length) { fly(t[0]); } }
    });
    topicSelect.addEventListener("change", function () {
      topic = topicSelect.value;
      filterApplied(true);
    });
    legendSorts.forEach(function (b) {  // the count of each sort behind its name; a sort without points cannot be chosen
      var s = b.getAttribute("data-sort"), n = countSort[s] || 0;
      b.appendChild(el("span", n, "gh-n"));
      b.disabled = n === 0;
      b.addEventListener("click", function () {
        filterType = "";
        filterSort = filterSort === s ? "" : s;
        filterApplied(true);
      });
    });
    legendTypes.forEach(function (b) {
      var k = b.getAttribute("data-type"), n = countType[k] || 0;
      b.appendChild(el("span", n, "gh-n"));
      b.disabled = n === 0;
      b.addEventListener("click", function () {
        filterSort = "";
        filterType = filterType === k ? "" : k;
        filterApplied(true);
      });
    });
    if (namesButton) {
      namesButton.addEventListener("click", function () {
        names = !names;
        namesButton.setAttribute("aria-pressed", names ? "true" : "false");
        reportFilter();
      });
    }
    viewButtons.forEach(function (b) { b.addEventListener("click", function () { setView(b.getAttribute("data-view")); }); });

    // ---- 360-degree turn: slider = absolute angle, button = slow auto turn (never started by itself; not at all with reduced motion)
    var AUTO_DEG_PER_S = 12;
    var angle = 0, autoRun = false, lastTime = null;
    function reducedMotion() {
      return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    }
    function turnBy(deg, fromSlider) {
      rotatePositions(points, anchors, deg * Math.PI / 180);
      // the slider drives itself: keep its value as dragged (0..360, no write-back that would make the thumb jump from 360 to 0);
      // the auto turn wraps at 360 and moves the slider
      angle = fromSlider ? angle + deg : (((angle + deg) % 360) + 360) % 360;
      var shownAngle = Math.round(angle);
      if (turnSlider && !fromSlider) { turnSlider.value = String(shownAngle % 360); }
      if (turnSlider) { turnSlider.setAttribute("aria-valuetext", tr("degrees", { n: shownAngle })); }
      box.setAttribute("data-turn", String(shownAngle % 360));
    }
    function autoStep(t) {
      if (!autoRun) { return; }
      if (lastTime !== null) { turnBy(AUTO_DEG_PER_S * Math.min((t - lastTime) / 1000, 0.1)); }  // cap: a paused tab must not jump
      lastTime = t;
      window.requestAnimationFrame(autoStep);
    }
    function setAuto(on) {
      if (on && reducedMotion()) { on = false; }
      autoRun = on;
      lastTime = null;
      if (turnAuto) { turnAuto.setAttribute("aria-pressed", on ? "true" : "false"); }
      if (on) { window.requestAnimationFrame(autoStep); }
    }
    if (turnSlider) {
      turnSlider.addEventListener("input", function () {
        var value = Number(turnSlider.value);
        if (!isFinite(value)) { return; }
        turnBy(value - angle, true);  // the slider is an absolute angle: turn by the difference to where the graph stands
      });
    }
    if (flowButton) {  // the flow of particles is a choice, not a default
      flowButton.hidden = reducedMotion();
      flowButton.addEventListener("click", function () {
        flowOn = !flowOn;
        flowButton.setAttribute("aria-pressed", flowOn ? "true" : "false");
        graph.linkDirectionalParticles(graph.linkDirectionalParticles());  // the same function again: force-graph reads the counts anew
      });
      var flowQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
      if (flowQuery && typeof flowQuery.addEventListener === "function") {
        flowQuery.addEventListener("change", function () {
          flowButton.hidden = reducedMotion();
          graph.linkDirectionalParticles(graph.linkDirectionalParticles());
        });
      }
    }
    if (turnAuto) {
      turnAuto.hidden = reducedMotion();
      turnAuto.addEventListener("click", function () { setAuto(!autoRun); });
      var motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
      if (motionQuery && typeof motionQuery.addEventListener === "function") {
        motionQuery.addEventListener("change", function () { if (reducedMotion()) { setAuto(false); } turnAuto.hidden = reducedMotion(); });
      }
    }
    reportFilter();
    setView(START_VIEW);
  }
})();

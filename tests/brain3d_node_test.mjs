// SPDX-License-Identifier: AGPL-3.0-or-later
// Node tests of the pure part of gehirn/static/brain3d.js (started by tests/test_w3d_render.py).
//
// WHAT: loads the module (a copy as .mjs, so node needs no package.json) and runs the layout, projection, picking, LOD, governor, privacy and
//   evidence checks. Prints one JSON line per check {"name", "passed", "total"} and exits 1 if any check has passed < total.
// USAGE: node tests/brain3d_node_test.mjs CASES.json [MODULE.js]
//   CASES.json: made by the Python test: the golden file, a data set with the expected places from tools/brain_layout_ref.py (`layout_all`).
// PITFALLS: no Math.random here -- the pseudo-random ids come from a fixed LCG, so a run is reproducible. A check that proves an absence also
//   runs a case where the thing MUST happen (see "pick: front wins" and "lod: big graph is cut").
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import crypto from "node:crypto";
import { pathToFileURL } from "node:url";

const casesPath = process.argv[2];
const modPath = process.argv[3] || new URL("../gehirn/static/brain3d.js", import.meta.url).pathname;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "b3-"));
const copy = path.join(tmp, "brain3d.mjs");
fs.copyFileSync(modPath, copy);
const source = fs.readFileSync(modPath, "utf8");
const B = await import(pathToFileURL(copy).href);
const cases = JSON.parse(fs.readFileSync(casesPath, "utf8"));

const results = [];
function check(name, total, fn) {
  let passed = 0;
  try { passed = fn(); } catch (e) { results.push({ name, passed: 0, total, error: String(e).slice(0, 200) }); return; }
  results.push({ name, passed, total });
}
const near = (a, b, tol = 1e-6) => Math.abs(a - b) <= tol;
function lcg(seed) { let s = seed >>> 0; return () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; }; }
function hexId(rand, sort) { let h = ""; for (let i = 0; i < 12; i++) { h += Math.floor(rand() * 16).toString(16); } return sort + h; }

// 1. the ten contract points of the golden file (1e-6)
check("golden: 10 contract points", cases.golden.points.length, () => {
  let ok = 0;
  for (const g of cases.golden.points) {
    const xyz = B.place(g.sort, g.sector, g.index, g.count);
    if (xyz.every((v, i) => near(v, g.xyz[i]))) { ok += 1; }
  }
  return ok;
});
// 2. sha256 order of the golden ids
check("golden: sha256 order", 1, () => JSON.stringify(B.rankInGroup(cases.golden.rank.ids.slice().reverse())) === JSON.stringify(cases.golden.rank.ordered) ? 1 : 0);
// 3. sha256 agrees with node's crypto (block boundaries, unicode, empty)
check("sha256 equals node crypto", 14, () => {
  const samples = ["", "a", "abc", "x".repeat(55), "x".repeat(56), "x".repeat(63), "x".repeat(64), "x".repeat(65), "x".repeat(1000), "äöü€𝔘", "a000000000001", "task/ä", "\u0000", "line\nbreak"];
  return samples.filter((s) => B.sha256Hex(s) === crypto.createHash("sha256").update(s, "utf8").digest("hex")).length;
});
// 4. the whole pipeline equals the Python reference (positions and sectors)
check("python reference = js: positions", cases.full.points.length, () => {
  const out = B.layoutAll(cases.full.points, cases.full.areas);
  let ok = 0;
  for (const p of cases.full.points) {
    const e = cases.full.expected[p.id], g = out.pos.get(p.id);
    if (g && e && g.every((v, i) => near(v, e.xyz[i])) && out.sector.get(p.id) === e.sector) { ok += 1; }
  }
  return ok;
});
// 5. the same result for any input order (exact equality)
check("order of the input does not matter", cases.full.points.length, () => {
  const a = B.layoutAll(cases.full.points, cases.full.areas), rev = B.layoutAll(cases.full.points.slice().reverse(), cases.full.areas);
  const rnd = lcg(7), shuffled = cases.full.points.slice();
  for (let i = shuffled.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]]; }
  const b = B.layoutAll(shuffled, cases.full.areas);
  return cases.full.points.filter((p) => JSON.stringify(a.pos.get(p.id)) === JSON.stringify(b.pos.get(p.id)) && JSON.stringify(a.pos.get(p.id)) === JSON.stringify(rev.pos.get(p.id))).length;
});
// 6. no clock, no randomness: two runs give the same bits, and the source never calls Math.random
check("deterministic: two runs equal, no Math.random in the source", 2, () => {
  const a = B.layoutAll(cases.full.points, cases.full.areas), b = B.layoutAll(cases.full.points, cases.full.areas);
  const same = cases.full.points.every((p) => JSON.stringify(a.pos.get(p.id)) === JSON.stringify(b.pos.get(p.id)));
  return (same ? 1 : 0) + (/Math\.random\s*\(/.test(source) ? 0 : 1);
});
// 7. 2000 random ids: in the form, not in the cleft, rings lie deeper for rule/topic/repo/plan than for tasks
const rnd = lcg(20261025);
const SORTS = ["r", "t", "g", "p", "a", "a", "a", "a"];
const big = [];
for (let i = 0; i < 2000; i++) { const s = SORTS[Math.floor(rnd() * SORTS.length)]; big.push({ id: hexId(rnd, s), s, b: ["ops", "site", "docs", "ml", "web", "x" + (i % 3), ""][Math.floor(rnd() * 7)] }); }
big.push({ id: hexId(rnd, "m"), s: "m", b: "" });
const bigAreas = ["ops", "site", "docs", "ml", "web", "a6", "a7", "a8", "a9", "a10"];
const bigLay = B.layoutAll(big, bigAreas);
const bigNeurons = big.filter((p) => p.s !== "m");  // the centre file lies on the midline by contract; every other point is a neuron of a hemisphere
check("2000 random ids: inside the form", bigNeurons.length, () => bigNeurons.filter((p) => { const q = bigLay.pos.get(p.id); return B.inForm(q[0], q[1], q[2]); }).length);
check("2000 random ids: none in the cleft", bigNeurons.length, () => bigNeurons.filter((p) => Math.abs(bigLay.pos.get(p.id)[0]) >= 0.02).length);
check("2000 random ids: depth rings monotone", 4, () => {
  const L = B.LAYOUT;
  const norm = (q) => { const cx = (q[0] >= 0 ? 1 : -1) * (L.GAP / 2 + L.AX); const y = q[1] < L.FLAT_Y ? L.FLAT_Y + (q[1] - L.FLAT_Y) / L.FLAT_K : q[1]; return Math.sqrt(((q[0] - cx) / L.AX) ** 2 + (y / L.AY) ** 2 + (q[2] / L.AZ) ** 2); };
  const range = {};
  for (const p of big) { if (p.s === "m") { continue; } const n = norm(bigLay.pos.get(p.id)); const r = range[p.s] || (range[p.s] = [9, 0]); r[0] = Math.min(r[0], n); r[1] = Math.max(r[1], n); }
  const order = ["r", "t", "g", "p", "a"];
  let ok = 0;
  for (let i = 0; i < 4; i++) { if (range[order[i]][1] < range[order[i + 1]][0]) { ok += 1; } }
  return ok;
});
// 8. the sector of a topic: number i -> sector i mod 8; unknown -> occipital (lobe 3), both sides used
check("sector of a topic", 24 + 2, () => {
  const areas = Array.from({ length: 20 }, (_v, i) => "t" + i);
  let ok = 0;
  for (let i = 0; i < 20; i++) { if (B.sectorOf("t" + i, areas, 0) === i % 8) { ok += 1; } }
  for (let i = 0; i < 4; i++) { const s = B.sectorOf("nope", areas, i); if (Math.floor(s / 2) === 3 && s % 2 === i % 2) { ok += 1; } }
  const sides = new Set([B.sectorOf("nope", areas, 0) % 2, B.sectorOf("nope", areas, 1) % 2]);
  return ok + (sides.size === 2 ? 2 : 0);
});
// 9. every placed neuron lies under the shell the view draws (same constants)
check("neurons lie inside the drawn shell", bigNeurons.length, () => {
  // sample the shell surface of both hemispheres and require: every neuron is nearer to the hemisphere centre than the shell vertex in its direction
  return bigNeurons.filter((p) => {
    const q = bigLay.pos.get(p.id);
    const side = q[0] >= 0 ? 1 : 0, cx = (side ? 1 : -1) * (B.LAYOUT.GAP / 2 + B.LAYOUT.AX);
    const v = [q[0] - cx, q[1], q[2]], len = Math.hypot(...v);
    let best = Infinity;  // the shell vertex whose direction is closest: its distance from the centre must be >= the neuron's
    const psi = Math.acos(Math.max(-1, Math.min(1, v[2] / (len || 1))));
    for (let i = -2; i <= 2; i++) {
      const sv = B.shellVertex(Math.max(0, Math.min(Math.PI, psi + i * 0.02)), Math.atan2(v[0], v[1]), side);
      best = Math.min(best, Math.hypot(sv[0] - cx, sv[1], sv[2]));
    }
    return len <= best * 1.0;
  }).length;
});
check("camera fit: the whole brain is in frame, a portrait view needs more distance", 5, () => {
  const wide = B.fitDistance(16 / 9), square = B.fitDistance(1), tall = B.fitDistance(0.45);
  const half = (d, aspect) => { const v = 42 * Math.PI / 180, h = 2 * Math.atan(Math.tan(v / 2) * aspect); return Math.min(Math.asin(1.2 / d) , Math.PI) <= Math.min(v, h) / 2 + 1e-9 ? 1 : 0; };
  return (tall > square ? 1 : 0) + (square >= wide - 1e-9 ? 1 : 0) + half(tall, 0.45) + half(wide, 16 / 9) + (wide < 3.5 ? 1 : 0);
});
check("density: small graphs keep full size, crowds shrink, never below 0.4", 4, () => (B.densityFactor(29) === 1 ? 1 : 0) + (B.densityFactor(800) < 0.6 ? 1 : 0) + (B.densityFactor(2000) === 0.4 ? 1 : 0) + (B.densityFactor(400) > B.densityFactor(800) ? 1 : 0));
// 10. projection
check("projection: centre, depth, behind", 5, () => {
  const proj = B.perspective(42, 2, 0.05, 40), view = B.lookAt([0, 0, 4], [0, 0, 0], [0, 1, 0]), vp = B.mul4(proj, view);
  let ok = 0;
  const c = B.projectPoint(vp, 0, 0, 0, 800, 400);
  if (c.ok && near(c.x, 400, 1e-6) && near(c.y, 200, 1e-6)) { ok += 1; }
  const left = B.projectPoint(vp, -1, 0, 0, 800, 400), right = B.projectPoint(vp, 1, 0, 0, 800, 400);
  if (left.x < c.x && right.x > c.x) { ok += 1; }
  const near3 = B.projectPoint(vp, 0, 0, 1, 800, 400), far3 = B.projectPoint(vp, 0, 0, -1, 800, 400);
  if (near3.depth < far3.depth) { ok += 1; }
  if (!B.projectPoint(vp, 0, 0, 10, 800, 400).ok) { ok += 1; }  // behind the camera
  const up = B.projectPoint(vp, 0, 1, 0, 800, 400);
  if (up.y < c.y) { ok += 1; }  // y grows downwards on the screen
  return ok;
});
// 11. picking: the front one wins; a hit area is at least 24 px; the grid agrees with a brute-force search
check("pick: front wins, 24 px, equals brute force", 4, () => {
  let ok = 0;
  const items = [{ id: "back", x: 100, y: 100, depth: 0.8, r: B.hitRadius(5) }, { id: "front", x: 104, y: 100, depth: 0.2, r: B.hitRadius(5) }];
  const grid = B.buildPickGrid(items);
  if (B.pickAt(grid, 102, 100) === "front") { ok += 1; }
  if (B.hitRadius(2) >= 12 && B.hitRadius(40) >= 24) { ok += 1; }
  if (B.pickAt(grid, 100 + 11, 100) !== null && B.pickAt(grid, 300, 300) === null) { ok += 1; }  // 11 px away from a 5 px point still hits (radius 12); far away is null
  const r = lcg(3), many = [];
  for (let i = 0; i < 500; i++) { many.push({ id: "p" + i, x: r() * 800, y: r() * 600, depth: r(), r: B.hitRadius(5 + r() * 30) }); }
  const g2 = B.buildPickGrid(many);
  let agree = 0;
  for (let i = 0; i < 400; i++) {
    const x = r() * 800, y = r() * 600;
    let best = null;
    for (const it of many) { if (Math.hypot(it.x - x, it.y - y) <= it.r && (!best || it.depth < best.depth)) { best = it; } }
    if ((best ? best.id : null) === B.pickAt(g2, x, y)) { agree += 1; }
  }
  if (agree === 400) { ok += 1; }
  return ok;
});
// 12. level of detail
check("lod: big graph is cut, small is not, focus survives, cap holds", 6, () => {
  let ok = 0;
  const mk = (n, ring) => Array.from({ length: n }, (_v, i) => ({ a: "x" + i, b: "y" + i, ra: ring, rb: ring }));
  const small = B.selectLines(mk(500, 5), { visible: () => true });
  if (small.indices.length === 500 && !small.lod) { ok += 1; }
  const bigTask = B.selectLines(mk(1000, 5), { visible: () => true });
  if (bigTask.lod && bigTask.indices.length === 0) { ok += 1; }  // task-to-task lines are cut over 600
  const focus = B.selectLines(mk(1000, 5), { visible: () => true, focus: new Set([3, 4]) });
  if (focus.indices.length === 2) { ok += 1; }
  const all = B.selectLines(mk(1000, 5), { visible: () => true, allLines: true });
  if (all.indices.length === 1000 && !all.lod) { ok += 1; }
  const huge = B.selectLines(mk(9000, 2), { visible: () => true, allLines: true, focus: new Set([5]) });
  if (huge.indices.length <= B.LOD.MAX_LINES && huge.thinned && huge.indices.includes(5)) { ok += 1; }
  const inner = B.selectLines(mk(1000, 3), { visible: () => true });
  if (inner.indices.length === 1000 && inner.lod) { ok += 1; }  // ring <= 3 stays
  return ok;
});
check("labels: only the 12 nearest", 2, () => {
  const items = Array.from({ length: 50 }, (_v, i) => ({ id: "n" + i, x: 10 + i, y: 10, depth: 1 - i / 100, ok: true }));
  const l = B.nearestLabels(items, 12, 800, 600);
  return (l.length === 12 ? 1 : 0) + (l[0] === "n49" ? 1 : 0);
});
// 13. frame-budget governor
check("governor: slow frames lower the quality, fast ones do not, bounded", 3, () => {
  const slow = new B.QualityGovernor({ window: 10 }), fast = new B.QualityGovernor({ window: 10 });
  let ok = 0;
  for (let i = 0; i < 10; i++) { slow.push(40); fast.push(12); }
  if (slow.level === 1 && fast.level === 0) { ok += 1; }
  for (let i = 0; i < 100; i++) { slow.push(40); }
  if (slow.level === 2) { ok += 1; }
  if (B.percentile([1, 2, 3, 4, 100], 0.95) === 100) { ok += 1; }
  return ok;
});
check("governor: three calm windows bring the quality back, a middling window does not", 3, () => {
  const g = new B.QualityGovernor({ window: 5 });
  let ok = 0;
  for (let i = 0; i < 5; i++) { g.push(40); }
  if (g.level === 1) { ok += 1; }
  for (let i = 0; i < 10; i++) { g.push(10); }
  if (g.level === 1) { ok += 1; }  // two calm windows are not enough
  for (let i = 0; i < 5; i++) { g.push(10); }
  if (g.level === 0) { ok += 1; }
  return ok;
});
// 14. privacy view: neutral names, nothing real
const pts = cases.full.points.map((p, i) => ({ id: p.id, s: p.s, n: "RealName-" + i + "-secret", b: p.b }));
check("privacy: no real name comes out, numbering is stable", 4, () => {
  let ok = 0;
  const names = B.neutralNames(pts), rev = B.neutralNames(pts.slice().reverse());
  if (pts.every((p) => !B.displayName(p, names, true).includes("RealName") && B.displayName(p, names, false) === p.n)) { ok += 1; }
  if (pts.every((p) => names.get(p.id) === rev.get(p.id))) { ok += 1; }
  if (new Set(pts.filter((p) => p.s === "a").map((p) => names.get(p.id))).size === pts.filter((p) => p.s === "a").length) { ok += 1; }  // unique per sort
  if (!B.matchesText(pts[1], names, true, "realname") && B.matchesText(pts[1], names, false, "realname")) { ok += 1; }  // a real name cannot be found while the privacy view is on
  return ok;
});
// 15. gates and evidence strength (C66)
check("evidence: proven / reported / unknown; six segments", 6, () => {
  let ok = 0;
  if (B.evidenceOf("seen").code === "proven") { ok += 1; }
  if (B.evidenceOf("not-shown").code === "reported") { ok += 1; }
  if (B.evidenceOf(undefined).code === "unknown" && B.evidenceOf("").code === "unknown") { ok += 1; }
  const segs = B.gateSegments([{ id: "T1", result: "pass", red_probe: "seen" }, { id: "T2", result: "fail", red_probe: "not-shown" }, { id: "T9", result: "pass" }]);
  if (segs.length === 6 && segs[0].form === "full" && segs[1].form === "cross" && segs[2].form === "empty") { ok += 1; }
  if (segs[0].evidence.code === "proven" && segs[1].evidence.code === "reported" && segs[5].evidence.code === "unknown") { ok += 1; }
  if (B.gateSegments(null).every((s) => s.form === "empty")) { ok += 1; }
  return ok;
});
// 16. state words
check("state: word and symbol, never colour alone", 4, () => {
  const w = (l) => B.statusOf({ s: "a", l });
  return [w("fresh"), w("quiet"), w("old"), w("none")].filter((s) => s.word && s.symbol).length;
});

// 17. the texts: two languages, same keys, same placeholders (rule of the gehirn page: window.gehirnLang + event gehirn:langchange)
const SAME_IN_BOTH = new Set(["tip", "panel.commit", "sort.g", "sort.p", "col.name", "region", "side.0", "side.1"]);  // words that are the same in German
const textKeys = new Set([...Object.keys(B.TEXTS.en), ...Object.keys(B.TEXTS.de)]);
const holders = (text) => JSON.stringify([...String(text).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort());
check("texts: every key in en and de, not empty, same placeholders, German differs", textKeys.size, () => {
  let ok = 0;
  for (const key of textKeys) {
    const en = B.TEXTS.en[key], de = B.TEXTS.de[key];
    if (typeof en === "string" && typeof de === "string" && en.trim() && de.trim() && holders(en) === holders(de) && (de !== en || SAME_IN_BOTH.has(key))) { ok += 1; }
  }
  return ok;
});
check("texts: tr() fills placeholders and falls back (en, then the key)", 5, () => {
  let ok = 0;
  if (B.tr("count", { n: 3, total: 9 }, "en") === "3 of 9 neurons listed") { ok += 1; }
  if (B.tr("count", { n: 3, total: 9 }, "de") === "3 von 9 Neuronen aufgelistet") { ok += 1; }
  if (B.tr("count", { n: 3, total: 9 }, "fr") === "3 of 9 neurons listed") { ok += 1; }  // an unknown language is English
  if (B.tr("no.such.key", null, "de") === "no.such.key") { ok += 1; }
  globalThis.gehirnLang = "de";
  if (B.tr("list") === "Liste") { ok += 1; }  // the language comes from window.gehirnLang when none is given
  delete globalThis.gehirnLang;
  return ok;
});
check("texts: no markup in any text (they only go to textContent / setAttribute)", textKeys.size, () => [...textKeys].filter((k) => !/[<>]/.test(B.TEXTS.en[k] + B.TEXTS.de[k])).length);

// 18. the drawn brain (nr75-web3d-a2): a recognisable form that holds every neuron
const F = B.FORM, L = B.LAYOUT;
const meshes = { left: B.hemisphereMesh(0, 0), right: B.hemisphereMesh(1, 0), leftC: B.hemisphereMesh(0, 1), cereb: B.cerebellumMesh(0), stem: B.brainstemMesh(0) };
const verts = (m) => { const out = []; for (let i = 0; i < m.pos.length; i += 3) { out.push([m.pos[i], m.pos[i + 1], m.pos[i + 2]]); } return out; };
const demoNeurons = cases.full.points.filter((p) => p.s !== "m");
const demoLay = B.layoutAll(cases.full.points, cases.full.areas);
check("form: every neuron lies inside the drawn hull (2000 random ids + the test data)", bigNeurons.length + demoNeurons.length, () =>
  bigNeurons.filter((p) => B.inHull(...bigLay.pos.get(p.id))).length + demoNeurons.filter((p) => B.inHull(...demoLay.pos.get(p.id))).length);
check("form: the hull never comes nearer than FLOOR, and FLOOR lies outside the deepest neuron (0.98 * (1 + FURROW))", 3, () => {
  let minS = 9;
  for (const m of [meshes.left, meshes.right, meshes.leftC]) {
    const side = m === meshes.right ? 1 : 0, cx = (side ? 1 : -1) * (L.GAP / 2 + L.AX);
    for (const v of verts(m)) {
      const yy = v[1] < L.FLAT_Y ? L.FLAT_Y + (v[1] - L.FLAT_Y) / L.FLAT_K : v[1];
      minS = Math.min(minS, Math.hypot((v[0] - cx) / L.AX, yy / L.AY, v[2] / L.AZ));
    }
  }
  return (minS >= F.FLOOR - 1e-6 ? 1 : 0) + (F.FLOOR > 0.98 * (1 + L.FURROW) + 0.01 ? 1 : 0) + (B.inHull(0.5, 0, 1.2) === false && B.inHull(-0.46, 0, 0) ? 1 : 0);
});
check("form: the longitudinal cleft -- every left vertex has x < 0, every right vertex x > 0, the inner faces lie flat against it", 3, () => {
  let flat = 0;
  for (let i = 0; i < 20; i++) {  // inner face, 23 degrees off its middle: within 0.1 of the midline (the round ellipsoid leaves >= 0.125 there: a wedge)
    const psi = 1.0 + i * 0.06, chi = 1.5 * Math.PI + (i % 2 ? 0.4 : -0.4), h = B.hullFactor(psi, chi, 1).s;
    if (B.hullPoint(psi, chi, 1, h)[0] < 0.1) { flat += 1; }
  }
  return (verts(meshes.left).every((v) => v[0] < -0.002) ? 1 : 0) + (verts(meshes.right).every((v) => v[0] > 0.002) ? 1 : 0) + (flat === 20 ? 1 : 0);
});
check("form: furrows -- 15 to 60 % of the cortex lies in a sulcus, >= 6 separate frontal sulci, sulci at least 0.04 deep, both halves differ", 3, () => {
  let inSulcus = 0, lateral = 0;  // the outer face only (the inner face is drawn dark on purpose: the cleft)
  for (let i = 0; i < 3000; i++) { const h = B.hullFactor(0.3 + 2.5 * (i % 89) / 89, Math.PI * (0.05 + 0.9 * (i * 0.618 % 1)), 0); lateral += 1; if (h.cav > 0.35) { inSulcus += 1; } }
  const share = inSulcus / lateral;
  let lo = 9, hi = 0;
  for (let i = 0; i < 4000; i++) { const h = B.hullFactor(0.3 + 2.5 * (i % 97) / 97, 2 * Math.PI * (i * 0.618 % 1), 0).s; lo = Math.min(lo, h); hi = Math.max(hi, h); }
  let differ = 0;
  for (let i = 0; i < 200; i++) { if (Math.abs(B.hullFactor(1 + i * 0.005, 1.2, 0).s - B.hullFactor(1 + i * 0.005, 1.2, 1).s) > 0.005) { differ += 1; } }
  // separate sulci along lines over the frontal lobe, away from the Sylvian fissure and the central sulcus: the noise furrows themselves
  let dips = 0;
  for (const c of [0.15 * Math.PI, 0.3 * Math.PI, 0.45 * Math.PI]) {
    const line = Array.from({ length: 300 }, (_v, i) => B.hullFactor(0.25 + 0.8 * i / 299, c, 0).s), top = Math.max(...line);
    let inDip = false;
    for (const v of line) { const d = v < top - 0.03; if (d && !inDip) { dips += 1; } inDip = d; }
  }
  return (share > 0.15 && share < 0.6 && dips >= 6 ? 1 : 0) + (hi - lo >= 0.04 ? 1 : 0) + (differ > 20 ? 1 : 0);
});
check("form: Sylvian fissure and temporal lobe -- the hull dips along the fissure, the lobe below it bulges out", 2, () => {
  let dips = 0, above = 0, below = 0, n = 0;
  for (let i = 0; i < 10; i++) {
    const psi = 1.0 + i * 0.06, c = B.sylvianChi(psi);
    if (B.hullFactor(psi, c, 1).s < Math.min(B.hullFactor(psi, c - 0.35, 1).s, B.hullFactor(psi, c + 0.3, 1).s) - 0.02) { dips += 1; }
    for (let k = 0; k < 12; k++) { below += B.hullFactor(psi, c + 0.15 + 0.025 * k, 1).s; above += B.hullFactor(psi, c - 0.2 - 0.025 * k, 1).s; n += 1; }
  }
  return (dips >= 8 ? 1 : 0) + (below / n - above / n > 0.03 ? 1 : 0);
});
check("form: cerebellum under the occipital lobes with >= 16 folia across; brainstem lowest, under the centre", 4, () => {
  const C = F.CEREBELLUM;
  let ridges = 0, prev = null;
  for (let i = 0; i <= 720; i++) { const r = B.cerebellumPoint(Math.PI / 2, Math.PI * i / 720)[3] > 0.275; if (prev !== null && r !== prev) { ridges += 1; } prev = r; }  // from top to bottom across the midline, front side
  for (let i = 0; i <= 720; i++) { const r = B.cerebellumPoint(-Math.PI / 2, Math.PI * i / 720)[3] > 0.275; if (prev !== null && r !== prev) { ridges += 1; } prev = r; }  // and down the back
  const minY = (m) => Math.min(...verts(m).map((v) => v[1]));
  const stemTop = B.brainstemPoint(0, 0);
  return (C.C[1] < -0.5 && C.C[2] < -0.4 ? 1 : 0) + (ridges / 2 >= 16 ? 1 : 0) + (minY(meshes.stem) < Math.min(minY(meshes.left), minY(meshes.cereb)) ? 1 : 0) + (Math.abs(stemTop[2]) < 0.3 && stemTop[1] < 0 ? 1 : 0);
});
check("form: deterministic (two builds equal byte for byte), another seed gives other furrows", 2, () => {
  const a = B.hemisphereMesh(0, 1), b = B.hemisphereMesh(0, 1);
  const same = a.pos.every((v, i) => v === b.pos[i]) && a.cav.every((v, i) => v === b.cav[i]);
  const n1 = B.makeNoise(F.SEED), n2 = B.makeNoise(F.SEED + 1);
  let diff = 0;
  for (let i = 0; i < 50; i++) { if (Math.abs(n1(i * 0.37, i * 0.11, 0.5) - n2(i * 0.37, i * 0.11, 0.5)) > 1e-6) { diff += 1; } }
  return (same ? 1 : 0) + (diff > 25 ? 1 : 0);
});
check("form: the whole brain fits the camera sphere around FORM.TARGET; the home view frames it fully and fills it", 4, () => {
  const all = [meshes.left, meshes.right, meshes.cereb, meshes.stem].flatMap(verts);
  let ok = all.every((v) => Math.hypot(v[0] - F.TARGET[0], v[1] - F.TARGET[1], v[2] - F.TARGET[2]) <= F.RADIUS) ? 1 : 0;
  const dirRaw = [2.7, 0.8, 0.95], dl = Math.hypot(...dirRaw), dir = dirRaw.map((v) => v / dl), outline = B.brainOutline();
  for (const aspect of [16 / 9, 1, 0.45]) {
    const d = B.fitToView(outline, dir, F.TARGET, aspect, 42);
    const vp = B.mul4(B.perspective(42, aspect, 0.05, 60), B.lookAt(F.TARGET.map((t, k) => t + dir[k] * d), F.TARGET, [0, 1, 0]));
    let mx = 0, my = 0;
    for (const v of all) { const q = B.projectPoint(vp, v[0], v[1], v[2], 2, 2); mx = Math.max(mx, Math.abs(q.x - 1)); my = Math.max(my, Math.abs(q.y - 1)); }
    if (mx <= 0.97 && my <= 0.97 && Math.max(mx, my) >= 0.85) { ok += 1; }  // every vertex inside, and the brain spans >= 85 % in one direction
  }
  return ok;
});
check("arcs: start and end on the neurons, bend into the brain", 3, () => {
  const A = [0.6, 0.3, 0.5], Bp = [-0.6, 0.2, -0.4], arc = B.arcPoints(A, Bp, 10);
  const mid = [arc[15], arc[16], arc[17]], chord = [(A[0] + Bp[0]) / 2, (A[1] + Bp[1]) / 2, (A[2] + Bp[2]) / 2];
  const dist = (q) => Math.hypot(q[0] - F.TARGET[0], q[1] - F.TARGET[1], q[2] - F.TARGET[2]);
  return (arc.length === 33 ? 1 : 0) + ([0, 1, 2].every((k) => arc[k] === A[k] && Math.abs(arc[30 + k] - Bp[k]) < 1e-12) ? 1 : 0) + (dist(mid) < dist(chord) - 0.05 ? 1 : 0);
});
check("firing: at most 3 pulses start per second, the 4th waits; after a second there is room again", 3, () => {
  const lim = new B.PulseLimiter(3, 1000);
  const first = [lim.allow(0), lim.allow(100), lim.allow(200), lim.allow(300)];
  let burst = 0;
  for (let t = 0; t < 10000; t += 50) { if (lim.allow(1000 + t)) { burst += 1; } }
  return (first.join() === "true,true,true,false" ? 1 : 0) + (lim.allow(1250) === false ? 1 : 0) + (burst <= 30 && burst >= 27 ? 1 : 0);
});
check("labels: placed boxes never overlap, stay inside the view, the selection is always placed, the limit holds, no box covers another neuron", 5, () => {
  const r = lcg(11), cands = [];
  for (let i = 0; i < 300; i++) { cands.push({ id: "n" + i, x: r() * 800, y: r() * 500, w: 40 + r() * 120, h: 17, prio: i, forced: false }); }
  cands.push({ id: "sel", x: 400, y: 250, w: 150, h: 17, prio: 0, forced: true });
  const placed = B.placeLabels(cands, 800, 500, 10);
  let overlaps = 0;
  for (let i = 0; i < placed.length; i++) { for (let j = i + 1; j < placed.length; j++) { const a = placed[i], b = placed[j]; if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) { overlaps += 1; } } }
  const inside = placed.every((b) => b.x >= 0 && b.y >= 0 && b.x + b.w <= 800 && b.y + b.h <= 500);
  // a neuron right below "a" and right above "b": "a" must not go below (it would cover it), "b" must not go above; their own orbs do not count
  const orbs = [{ id: "a", x: 200, y: 200, r: 6 }, { id: "x", x: 200, y: 218, r: 6 }, { id: "b", x: 600, y: 300, r: 6 }, { id: "y", x: 600, y: 282, r: 6 }];
  const two = B.placeLabels([{ id: "a", x: 200, y: 200, w: 60, h: 17, prio: 1 }, { id: "b", x: 600, y: 300, w: 60, h: 17, prio: 2 }], 800, 500, 10, 2, orbs);
  const covers = two.filter((bx) => orbs.some((o) => o.id !== bx.id && o.x > bx.x - o.r && o.x < bx.x + bx.w + o.r && o.y > bx.y - o.r && o.y < bx.y + bx.h + o.r)).length;
  return (overlaps === 0 && placed.length >= 5 ? 1 : 0) + (inside ? 1 : 0) + (placed.some((b) => b.id === "sel") ? 1 : 0) + (placed.filter((b) => b.id !== "sel").length <= 10 ? 1 : 0) +
    (two.length === 2 && covers === 0 ? 1 : 0);
});

// 19. the hologram style (nr75-web3d-h)
const H = B.HOLO;
check("form: front view without a wedge -- near the frontal and the occipital pole the inner faces lie within 0.12 of the midline", 2, () => {
  let front = 0, back = 0;
  for (let i = 0; i < 8; i++) {
    const chi = 1.5 * Math.PI + (i % 2 ? 0.3 : -0.3), pf = 0.25 + i * 0.05, pb = Math.PI - pf;
    if (B.hullPoint(pf, chi, 1, B.hullFactor(pf, chi, 1).s)[0] < 0.12) { front += 1; }
    if (B.hullPoint(pb, chi, 0, B.hullFactor(pb, chi, 0).s)[0] > -0.12) { back += 1; }
  }
  return (front === 8 ? 1 : 0) + (back === 8 ? 1 : 0);
});
check("form: front view -- the temporal lobes hang: the outer underside lies >= 0.1 below the middle one (coronal slab psi 1.15..1.65)", 1, () => {
  let outer = 9, medial = 9;
  for (let i = 0; i <= 40; i++) {
    const psi = 1.15 + 0.5 * i / 40;
    for (let j = 0; j < 400; j++) {
      const chi = 2 * Math.PI * j / 400, q = B.hullPoint(psi, chi, 1, B.hullFactor(psi, chi, 1).s);
      if (q[0] > 0.62) { outer = Math.min(outer, q[1]); }
      if (q[0] < 0.25) { medial = Math.min(medial, q[1]); }
    }
  }
  return medial - outer >= 0.1 ? 1 : 0;
});
check("form: front view -- no deep notch on top (near the midline the crown is at most 0.1 lower) and the drawn underside is rounder than the contract's", 2, () => {
  let crown = -9, near = -9;
  for (let i = 0; i <= 120; i++) {
    const psi = 0.6 + 1.9 * i / 120;
    for (let j = 0; j < 480; j++) {
      const chi = 2 * Math.PI * j / 480, q = B.hullPoint(psi, chi, 1, B.hullFactor(psi, chi, 1).s);
      crown = Math.max(crown, q[1]);
      if (q[0] > 0.06 && q[0] < 0.12) { near = Math.max(near, q[1]); }
    }
  }
  return (crown - near <= 0.1 ? 1 : 0) + (F.HULL_FLAT_K >= L.FLAT_K && F.HULL_FLAT_K < 1 ? 1 : 0);
});
check("holo: the home view of a wide screen centres the whole installation vertically and keeps all of it in frame", 2, () => {
  const dirRaw = [2.7, 0.8, 0.95], dl = Math.hypot(...dirRaw), dir = dirRaw.map((v) => v / dl), pts = B.holoOutline(7, 1);
  const r = B.fitCentred(pts, dir, H.TARGET, 1.4, 42);
  const vp = B.mul4(B.perspective(42, 1.4, 0.05, 60), B.lookAt(r.target.map((t, k) => t + dir[k] * r.distance), r.target, [0, 1, 0]));
  let lo = 9, hi = -9, inside = true;
  for (let i = 0; i < pts.length; i += 3) { const q = B.projectPoint(vp, pts[i], pts[i + 1], pts[i + 2], 2, 2); lo = Math.min(lo, q.y); hi = Math.max(hi, q.y); if (Math.abs(q.x - 1) > 0.93 || Math.abs(q.y - 1) > 0.93) { inside = false; } }
  return (Math.abs((lo + hi) / 2 - 1) < 0.03 ? 1 : 0) + (inside ? 1 : 0);
});
check("holo: the work mode is the default, the hologram (immersive mode) only when chosen, black-and-white mode always draws the work mode", 4, () =>
  (B.styleFor("holo", false) === "holo" ? 1 : 0) + (B.styleFor(undefined, false) === "classic" ? 1 : 0) + (B.styleFor("holo", true) === "classic" ? 1 : 0) + (B.styleFor("classic", false) === "classic" ? 1 : 0));
check("quality: pixel ratio capped at 1.5 on touch devices and 2 on the desktop; the choices auto / high / medium / low map to auto / 0 / 1 / 2", 4, () =>
  (B.pixelCap(2.625, true) === 1.5 && B.pixelCap(3, false) === 2 ? 1 : 0) + (B.pixelCap(1, true) === 1 && B.pixelCap(0, false) === 1 ? 1 : 0) +
  (JSON.stringify(B.QUALITY_CHOICES) === JSON.stringify(["auto", "high", "medium", "low"]) ? 1 : 0) + (B.QUALITY_CHOICES.map(B.qualityLevel).join() === ",0,1,2" && B.qualityLevel("auto") === null ? 1 : 0));
check("holo: colours -- a failed gate is red, a live task fires orange, a quiet one is calm cyan, the sorts keep their tint, every tone has a colour", 5, () => {
  const task = (l) => ({ id: "a0", s: "a", l });
  return (B.holoTone(task("fresh"), [{ id: "T1", result: "pass" }, { id: "T3", result: "fail" }]) === "fail" ? 1 : 0) + (B.holoTone(task("fresh"), [{ id: "T1", result: "pass" }]) === "fire" ? 1 : 0) +
    (["quiet", "old", "none"].every((l) => B.holoTone(task(l)) === "calm") ? 1 : 0) + (["m", "r", "t", "g", "p"].every((s) => B.holoTone({ s }) === s) ? 1 : 0) +
    (["fire", "calm", "fail", "m", "r", "t", "g", "p"].every((k) => /^#[0-9a-f]{6}$/.test(H.TONE[k])) && H.TONE.fire !== H.TONE.calm && H.TONE.fail !== H.TONE.fire ? 1 : 0);
});
check("holo: knowledge graph -- topics first, then repos and rules, capped; same ids same ring; every node outside the brain and apart; links only to its own neurons", 6, () => {
  const pts = cases.full.points, areas = cases.full.areas, nodes = B.haloNodes(pts, areas), again = B.haloNodes(pts.slice().reverse(), areas);
  let ok = (nodes.slice(0, areas.length).every((n, i) => n.kind === "t" && n.area === areas[i]) && nodes.slice(areas.length).every((n) => n.kind === "g" || n.kind === "r") ? 1 : 0);
  ok += nodes.length === Math.min(H.HALO.MAX, areas.length + pts.filter((p) => p.s === "g" || p.s === "r").length) && JSON.stringify(nodes) === JSON.stringify(again) ? 1 : 0;
  let outside = true, apart = Infinity;
  for (const n of [6, 13, 24]) {
    const xyz = Array.from({ length: n }, (_v, i) => B.haloPlace(i, n));
    xyz.forEach((q, i) => {
      if (B.inHull(...q) || Math.hypot(q[0] - F.TARGET[0], q[2] - F.TARGET[2]) < 1.05) { outside = false; }
      const r = xyz[(i + 1) % n]; apart = Math.min(apart, Math.hypot(q[0] - r[0], q[1] - r[1], q[2] - r[2]));
    });
  }
  ok += outside ? 1 : 0;
  ok += apart > 0.3 ? 1 : 0;
  const topic = nodes[0], links = B.haloLinks(topic, pts, []);
  ok += links.length > 0 && links.length <= H.HALO.LINKS && links.every((id) => pts.find((p) => p.id === id).b === topic.area) ? 1 : 0;
  const repo = nodes.find((n) => n.kind === "g"), fake = [{ a: repo.id, b: pts[5].id }, { a: pts[7].id, b: repo.id }, { a: pts[8].id, b: pts[9].id }];
  ok += JSON.stringify(B.haloLinks(repo, pts, fake).sort()) === JSON.stringify([pts[5].id, pts[7].id].sort()) ? 1 : 0;
  return ok;
});
check("holo: the brainstem bundle -- every fibre starts inside a hemisphere, falls all the way, and ends inside the light column", 3, () => {
  const fibres = B.bundleFibres(), C = H.COLUMN;
  let start = 0, falls = 0, end = 0;
  for (const f of fibres) {
    if (B.inHull(f[0], f[1], f[2])) { start += 1; }
    let mono = true;
    for (let i = 4; i < f.length; i += 3) { if (f[i] > f[i - 3] + 1e-12) { mono = false; } }
    if (mono) { falls += 1; }
    const n = f.length;
    if (Math.hypot(f[n - 3], f[n - 1] - C.Z) <= C.R + 1e-9 && Math.abs(f[n - 2] - C.TOP) < 1e-9) { end += 1; }
  }
  return (start === fibres.length && fibres.length >= 24 ? 1 : 0) + (falls === fibres.length ? 1 : 0) + (end === fibres.length ? 1 : 0);
});
check("holo: the rings turn only with drawn frames -- a long pause does not make them jump, reduced motion keeps them still", 3, () =>
  (B.ringTurn(0, 16, 0.35, false) > 0 ? 1 : 0) + (B.ringTurn(0, 60000, 0.35, false) <= 0.35 * 0.05 + 1e-12 && B.ringTurn(0, -5, 0.35, false) === 0 ? 1 : 0) + (B.ringTurn(1.5, 16, 0.35, true) === 1.5 ? 1 : 0));
check("holo: firing sparks are fine (R4) -- world size <= 0.02 in the hologram and below the classic one, smallest drawn size <= 2 px", 3, () =>
  (H.SPARK.HOLO <= 0.02 ? 1 : 0) + (H.SPARK.HOLO < H.SPARK.CLASSIC && H.SPARK.CLASSIC <= 0.03 ? 1 : 0) + (H.SPARK.MIN_PX <= 2 ? 1 : 0));

check("holo: knowledge-graph names stay off the brain -- convex hull of the silhouette, inside / outside / padding", 4, () => {
  const pts = [[0, 0], [100, 0], [100, 60], [0, 60], [50, 30], [20, 10], [100, 30]], hull = B.convexHull2d(pts);
  const corners = JSON.stringify(hull.map((q) => q.join(",")).sort()) === JSON.stringify(["0,0", "0,60", "100,0", "100,60"]);
  return (corners ? 1 : 0) + (B.insideConvex(hull, 50, 30) && B.insideConvex(hull, 1, 59) ? 1 : 0) + (!B.insideConvex(hull, 105, 30) && !B.insideConvex(hull, -1, 30) ? 1 : 0) + (B.insideConvex(hull, 104, 30, 6) && !B.insideConvex(hull, 110, 30, 6) ? 1 : 0);
});
for (const r of results) { console.log(JSON.stringify(r)); }
fs.rmSync(tmp, { recursive: true, force: true });
process.exit(results.every((r) => r.passed === r.total && !r.error) ? 0 : 1);

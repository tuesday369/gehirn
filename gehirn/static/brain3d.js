// SPDX-License-Identifier: AGPL-3.0-or-later
// brain3d.js -- the "Brain 3D" view of the gehirn page.
//
// WHAT: one ES module in two parts. PART 1 (pure, no DOM, no three.js, importable by node) holds the brain layout of docs/BRAIN-LAYOUT.md
//   (`layoutAll`, `place`, `sha256Hex`), the projection and the picking grid, the level of detail for big graphs, the frame-budget governor, the
//   neutral names of the privacy view and the evidence words of the gates. PART 2 (DOM) draws the view with the vendored three.js r180 +
//   OrbitControls: a rotatable, zoomable brain made of two hemispheres, every point of the graph is a neuron, a list of the same neurons is the
//   equal alternative to the canvas, and everything can be done with the keyboard.
// WHY SO: the layout is a contract shared with the Pi view and the Android app (tools/brain_layout_ref.py + tests/fixtures/brain-layout.v1.json), so
//   it is plain functions that a test runs under node and compares with the Python reference. three.js is imported only inside the DOM part
//   (dynamic `import()`), so node never loads it. Rule for every line below (like gehirn.js): NO innerHTML, NO insertAdjacentHTML, no string-built
//   markup -- every foreign text goes through textContent. The module reads only `gehirn/data.json` (same origin) and never writes anything.
// PITFALLS: (1) the module tag of the page carries the CSP nonce; the imports of ./three.module.js and ./OrbitControls.js ride on it (measured,
//   docs/CSP-3D.md). (2) The unit sphere of the shell and the places of the neurons use the SAME constants: change one and the neurons float off
//   the surface (tests/test_w3d_render.py checks that every placed neuron lies inside the shell). (3) Rendering is on demand: no frame is drawn
//   while nothing moves. (4) Points are drawn as one THREE.Points; hit-testing does not raycast but looks up a screen-space grid (`pickAt`).
// CONTRACT NOTE (layout glue the contract page leaves open): groups are (sort, sector); the centre file `m` forms ONE group for all sectors; a point
//   whose topic is not in `bereiche` takes the `rank` of `sectorOf` from its place among the unknown-topic points OF THE SAME SORT in sha256 order.

// ====================================================================================================================================
// PART 1 -- pure (no DOM). Exported for the tests.
// ====================================================================================================================================

export const LAYOUT = Object.freeze({
  GAP: 0.08, AX: 0.42, AY: 0.72, AZ: 1.0, FLAT_Y: -0.45, FLAT_K: 0.6, FURROW: 0.035,
  RHO: Object.freeze({ r: 0.25, t: 0.5, g: 0.65, p: 0.8 }), CORTEX: Object.freeze([0.9, 0.98]), GOLDEN: 0.6180339887498949,
  OTHER_LOBE: 3,
  LOBES: Object.freeze([
    Object.freeze([0.2, 1.0, -0.3 * Math.PI, 0.95 * Math.PI]),
    Object.freeze([1.0, 1.9, -0.3 * Math.PI, 0.45 * Math.PI]),
    Object.freeze([1.0, 1.9, 0.5 * Math.PI, 0.95 * Math.PI]),
    Object.freeze([1.9, 2.9, -0.3 * Math.PI, 0.95 * Math.PI]),
  ]),
});
export const LOBE_NAMES = Object.freeze(["Frontal", "Parietal", "Temporal", "Occipital"]);
export const RING_OF_SORT = Object.freeze({ m: 0, r: 1, t: 2, g: 3, p: 4, a: 5 });  // depth rings 0..5 (BRAIN-LAYOUT: centre, rule, topic, repo, plan, task)

// ---- sha256 (synchronous: the browser's crypto.subtle is async and the layout must be a plain function) ----
const K256 = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

export function sha256Hex(text) {
  const data = new TextEncoder().encode(String(text));
  const total = ((data.length + 9 + 63) >> 6) << 6;
  const buf = new Uint8Array(total);
  buf.set(data);
  buf[data.length] = 0x80;
  const bits = data.length * 8;
  const view = new DataView(buf.buffer);
  view.setUint32(total - 8, Math.floor(bits / 4294967296));
  view.setUint32(total - 4, bits >>> 0);
  const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const w = new Uint32Array(64);
  const rotr = (x, n) => (x >>> n) | (x << (32 - n));
  for (let off = 0; off < total; off += 64) {
    for (let i = 0; i < 16; i++) { w[i] = view.getUint32(off + i * 4); }
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (hh + S1 + ch + K256[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
  }
  return Array.from(h, (x) => x.toString(16).padStart(8, "0")).join("");
}

/** The ids ordered by the hex digest of sha256(id): same ids, same order, whatever order they arrive in. */
export function rankInGroup(ids) {
  const keyed = ids.map((id) => [sha256Hex(id), id]);
  keyed.sort((p, q) => (p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : 0));
  return keyed.map((k) => k[1]);
}

/** Sector 0..7 = 2 * lobe + hemisphere. Topic number i of the list -> sector i mod 8; an unknown topic -> occipital, side from the parity of `rank`. */
export function sectorOf(area, areas, rank) {
  const i = areas.indexOf(area);
  if (i >= 0) { return i % 8; }
  return 2 * LAYOUT.OTHER_LOBE + ((rank | 0) % 2);
}

function furrow(psi, chi) {
  return (Math.sin(5 * psi + 0.7 * chi) + Math.sin(3 * chi - 2 * psi + 1.3) + Math.sin(7 * psi - 2 * chi + 0.4)) / 3;
}
function round9(v) { return Math.round(v * 1e9) / 1e9; }

/** [x, y, z] of neuron number `index` (0-based, by sha256 rank) of `count` in this sector and sort. */
export function place(sort, sector, index, count) {
  const L = LAYOUT;
  if (sort === "m") { return [round9((index - (count - 1) / 2) * 0.02), 0, 0]; }
  const lobe = Math.floor(sector / 2), side = sector % 2;
  const sx = side ? 1 : -1;
  const [psi0, psi1, chi0, chi1] = L.LOBES[lobe];
  const frac = (index + 0.5) / count;
  const psi = psi0 + (psi1 - psi0) * frac;
  const chi = chi0 + (chi1 - chi0) * (((index + 0.5) * L.GOLDEN) % 1.0);
  const rho = Object.prototype.hasOwnProperty.call(L.RHO, sort) ? L.RHO[sort] : L.CORTEX[0] + (L.CORTEX[1] - L.CORTEX[0]) * frac;
  const k = 1 + L.FURROW * furrow(psi, chi);
  const lat = L.AX * Math.sin(psi) * Math.sin(chi) * k;
  let up = L.AY * Math.sin(psi) * Math.cos(chi) * k;
  const front = L.AZ * Math.cos(psi) * k;
  if (up < L.FLAT_Y) { up = L.FLAT_Y + (up - L.FLAT_Y) * L.FLAT_K; }
  return [round9(sx * (L.GAP / 2 + L.AX + rho * lat)), round9(rho * up), round9(rho * front)];
}

/** Places for a list of points ({id, s, b}) and the list of topic slugs. Returns {pos: Map id -> [x,y,z], sector: Map id -> 0..7}. */
export function layoutAll(points, areas) {
  const unknownBySort = new Map();
  for (const p of points) {
    if (p.s !== "m" && areas.indexOf(p.b) < 0) {
      if (!unknownBySort.has(p.s)) { unknownBySort.set(p.s, []); }
      unknownBySort.get(p.s).push(p.id);
    }
  }
  const unknownRank = new Map();
  for (const ids of unknownBySort.values()) { rankInGroup(ids).forEach((id, i) => unknownRank.set(id, i)); }
  const groups = new Map();
  const sector = new Map();
  for (const p of points) {
    const sec = p.s === "m" ? 0 : sectorOf(p.b, areas, unknownRank.get(p.id) || 0);
    sector.set(p.id, sec);
    const key = (p.s === "m" ? "m" : p.s) + ":" + (p.s === "m" ? 0 : sec);
    if (!groups.has(key)) { groups.set(key, { sort: p.s, sec, ids: [] }); }
    groups.get(key).ids.push(p.id);
  }
  const pos = new Map();
  for (const g of groups.values()) {
    const ordered = rankInGroup(g.ids);
    ordered.forEach((id, i) => pos.set(id, place(g.sort, g.sec, i, ordered.length)));
  }
  return { pos, sector };
}

/** A vertex of the hemisphere shell (the surface the neurons lie under): psi 0..pi from the frontal pole, chi 0..2pi around the front-back axis. */
export function surfaceVertex(psi, chi, side, scale = 1) {
  const L = LAYOUT;
  const sx = side ? 1 : -1;
  const k = 1 + L.FURROW * furrow(psi, chi);
  const lat = L.AX * Math.sin(psi) * Math.sin(chi) * k * scale;
  let up = L.AY * Math.sin(psi) * Math.cos(chi) * k * scale;
  const front = L.AZ * Math.cos(psi) * k * scale;
  if (up < L.FLAT_Y) { up = L.FLAT_Y + (up - L.FLAT_Y) * L.FLAT_K; }
  return [sx * (L.GAP / 2 + L.AX + lat), up, front];
}

/** A vertex of the DRAWN hemisphere hull (see hullFactor below): never nearer to the centre than FORM.FLOOR, so every neuron (rho <= 0.98) lies under it. */
export function shellVertex(psi, chi, side, lift = 0) {
  return hullPoint(psi, chi, side, hullFactor(psi, chi, side).s + lift);
}
/** Distance of the camera from the centre at which the whole brain (bounding sphere `radius`) fits a view of this aspect (width / height). */
export function fitDistance(aspect, fovDeg = 42, radius = FORM.RADIUS) {
  const v = (fovDeg * Math.PI) / 180, h = 2 * Math.atan(Math.tan(v / 2) * aspect);
  return radius / Math.sin(Math.min(v, h) / 2);
}

/**
 * Camera distance at which every point (flat array x,y,z,...) seen from direction `dir` (unit vector from the target to the camera) lies inside
 * `margin` of the frame of a view with this aspect. The home view uses it with the outline of the drawn brain: tighter than the bounding sphere.
 */
export function fitToView(pts, dir, target, aspect, fovDeg = 42, margin = 0.92) {
  const proj = perspective(fovDeg, aspect, 0.05, 60);
  const fits = (d) => {
    const vp = mul4(proj, lookAt([target[0] + dir[0] * d, target[1] + dir[1] * d, target[2] + dir[2] * d], target, [0, 1, 0]));
    for (let i = 0; i < pts.length; i += 3) {
      const x = pts[i], y = pts[i + 1], z = pts[i + 2];
      const cw = vp[3] * x + vp[7] * y + vp[11] * z + vp[15];
      if (!(cw > 0)) { return false; }
      if (Math.abs((vp[0] * x + vp[4] * y + vp[8] * z + vp[12]) / cw) > margin || Math.abs((vp[1] * x + vp[5] * y + vp[9] * z + vp[13]) / cw) > margin) { return false; }
    }
    return true;
  };
  let lo = 0.5, hi = 40;
  for (let k = 0; k < 40; k++) { const mid = (lo + hi) / 2; if (fits(mid)) { hi = mid; } else { lo = mid; } }
  return hi;
}
/**
 * fitToView with the target moved up or down so that the outline sits in the middle of the frame (a scene seen from above projects
 * unevenly around a fixed point). Returns {target, distance}. Two rounds are enough: the shift changes the projection only a little.
 */
export function fitCentred(pts, dir, target, aspect, fovDeg = 42, margin = 0.92) {
  let t = target.slice(), d = fitToView(pts, dir, t, aspect, fovDeg, margin);
  for (let round = 0; round < 3; round++) {
    const vp = mul4(perspective(fovDeg, aspect, 0.05, 60), lookAt([t[0] + dir[0] * d, t[1] + dir[1] * d, t[2] + dir[2] * d], t, [0, 1, 0]));
    let lo = Infinity, hi = -Infinity;
    for (let i = 0; i < pts.length; i += 3) { const q = projectPoint(vp, pts[i], pts[i + 1], pts[i + 2], 2, 2); lo = Math.min(lo, q.y); hi = Math.max(hi, q.y); }
    const shift = ((lo + hi) / 2 - 1) * Math.tan((fovDeg * Math.PI) / 360) * d;  // screen units (y down, -1..1 -> 0..2) to world units at the target
    t = [t[0], t[1] - shift, t[2]];
    d = fitToView(pts, dir, t, aspect, fovDeg, margin);
  }
  return { target: t, distance: d };
}
/** The outline points of the drawn brain (every `step`-th vertex of the coarse meshes) for fitToView. */
export function brainOutline(step = 7) {
  const out = [];
  [hemisphereMesh(0, 1), hemisphereMesh(1, 1), cerebellumMesh(1), brainstemMesh(1)].forEach((m) => { for (let i = 0; i < m.pos.length; i += 3 * step) { out.push(m.pos[i], m.pos[i + 1], m.pos[i + 2]); } });
  return out;
}

/** Is (x, y, z) inside the envelope of the two hemispheres (surface pushed out by the furrow depth)? Used to prove every neuron lies in the form. */
export function inForm(x, y, z, tol = 1e-9) {
  const L = LAYOUT;
  const side = x >= 0 ? 1 : 0;
  const cx = (side ? 1 : -1) * (L.GAP / 2 + L.AX);
  const yy = y < L.FLAT_Y ? L.FLAT_Y + (y - L.FLAT_Y) / L.FLAT_K : y;  // undo the flattening of the underside
  const q = ((x - cx) / L.AX) ** 2 + (yy / L.AY) ** 2 + (z / L.AZ) ** 2;
  const bound = (1 + L.FURROW) ** 2 + tol;
  return q <= bound && (side ? x > 0 : x < 0);
}

// ---- the DRAWN brain (procedural, deterministic, no asset; the neurons' places above do NOT depend on any of it) ----
// The hemispheres of the picture are the contract's hemispheres in brain directions (psi, chi), pushed out to BASE and carved by furrows (the zero
// lines of a seeded gradient noise make winding sulci, like a real cortex), a lateral (Sylvian) fissure with the temporal lobe bulging below it, a
// central sulcus, plus a cerebellum with transverse folia and a brainstem. The hull never comes nearer to the hemisphere centre than FLOOR (in units
// of the contract ellipsoid), and every neuron lies at most 0.98 * (1 + FURROW) from it -- that is the proof that every neuron is inside the form.
export const FORM = Object.freeze({
  SEED: 20261025, BASE: 1.085, LATERAL: 0.045, FLOOR: 1.03,
  MAJOR: Object.freeze([3.9, 0.13, 0.065]), MINOR: Object.freeze([9, 0.1, 0.012]), STRETCH: 0.6,  // STRETCH < 1: gyri run front to back  // [frequency per brain unit, sulcus width in noise units, depth]
  SYLVIAN: 0.1, CENTRAL: 0.065, TEMPORAL: 0.09, HANG: 0.12, DOME: 0.025, MEDIAL: 0.42, MEDIAL_K: 3, EDGE_K: 3,  // MEDIAL, MEDIAL_K, EDGE_K: the inner face against the cleft (hullPoint)
  HULL_FLAT_K: 0.8,  // the drawn underside is flattened less than the contract's (LAYOUT.FLAT_K): rounder, and lower, so it still holds every neuron
  CEREBELLUM: Object.freeze({ C: Object.freeze([0, -0.76, -0.58]), A: Object.freeze([0.56, 0.22, 0.34]), FOLIA: 44, HUB: 0.1, DEPTH: 0.022 }),  // FOLIA: grooves around the full turn
  STEM: Object.freeze({ P0: Object.freeze([0, -0.36, -0.08]), P1: Object.freeze([0, -1.02, -0.36]), R0: 0.12, R1: 0.065, PONS: 0.11 }),
  TARGET: Object.freeze([0, -0.06, 0]), RADIUS: 1.25,
  DETAIL: Object.freeze([Object.freeze([150, 240]), Object.freeze([84, 132])]),  // hemisphere grid [psi rows, chi columns] for quality 0 and >= 1
});

function lcgRand(seed) { let s = seed >>> 0; return () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; }; }
/** Gradient noise (Perlin's improved noise) with a permutation shuffled by a fixed LCG: the same seed gives the same function everywhere. */
export function makeNoise(seed) {
  const rnd = lcgRand(seed), base = Array.from({ length: 256 }, (_v, i) => i), p = new Uint8Array(512);
  for (let i = 255; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); const t = base[i]; base[i] = base[j]; base[j] = t; }
  for (let i = 0; i < 512; i++) { p[i] = base[i & 255]; }
  const fade = (t) => t * t * t * (t * (t * 6 - 15) + 10);
  const lerp = (t, a, b) => a + t * (b - a);
  const grad = (h, x, y, z) => { const u = h < 8 ? x : y, v = h < 4 ? y : (h === 12 || h === 14 ? x : z); return ((h & 1) ? -u : u) + ((h & 2) ? -v : v); };
  return (x, y, z) => {
    const fx = Math.floor(x), fy = Math.floor(y), fz = Math.floor(z);
    const X = fx & 255, Y = fy & 255, Z = fz & 255;
    x -= fx; y -= fy; z -= fz;
    const u = fade(x), v = fade(y), w = fade(z);
    const A = p[X] + Y, AA = p[A] + Z, AB = p[A + 1] + Z, B = p[X + 1] + Y, BA = p[B] + Z, BB = p[B + 1] + Z;
    return lerp(w, lerp(v, lerp(u, grad(p[AA] & 15, x, y, z), grad(p[BA] & 15, x - 1, y, z)), lerp(u, grad(p[AB] & 15, x, y - 1, z), grad(p[BB] & 15, x - 1, y - 1, z))),
      lerp(v, lerp(u, grad(p[AA + 1] & 15, x, y, z - 1), grad(p[BA + 1] & 15, x - 1, y, z - 1)), lerp(u, grad(p[AB + 1] & 15, x, y - 1, z - 1), grad(p[BB + 1] & 15, x - 1, y - 1, z - 1))));
  };
}
const NOISE = makeNoise(FORM.SEED);
const gauss = (d, w) => Math.exp(-(d / w) * (d / w));
const smooth01 = (e0, e1, x) => { const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0))); return t * t * (3 - 2 * t); };
function flattenY(up) { const L = LAYOUT; return up < L.FLAT_Y ? L.FLAT_Y + (up - L.FLAT_Y) * L.FLAT_K : up; }
function unflattenY(y) { const L = LAYOUT; return y < L.FLAT_Y ? L.FLAT_Y + (y - L.FLAT_Y) / L.FLAT_K : y; }

/** The Sylvian fissure on the lateral face: chi of the fissure line at psi (it runs from the front-bottom backwards and up). */
export function sylvianChi(psi) { return Math.PI * (0.72 - 0.3 * (psi - 0.75) / 1.1); }
/** The central sulcus: psi of the line at chi (from the top, slightly behind the middle, forwards and down to the fissure). */
export function centralPsi(chi) { return 1.68 - 0.36 * Math.min(1, chi / (0.6 * Math.PI)); }

/**
 * The drawn hemisphere in the direction (psi, chi) of the contract ellipsoid: {s, cav}. s = radius factor (>= FORM.FLOOR), cav = how deep the
 * point lies in a furrow (0 crown of a gyrus .. 1 bottom of a sulcus; the shader darkens it).
 */
export function hullFactor(psi, chi, side) {
  const F = FORM, L = LAYOUT;
  const sp = Math.sin(psi), lat = sp * Math.sin(chi), up = sp * Math.cos(chi), fr = Math.cos(psi);
  const px = L.AX * lat + (side ? 41.3 : 0), py = L.AY * up, pz = L.AZ * fr;  // each hemisphere its own furrows (a real brain is not mirrored)
  const wx = 0.22 * NOISE(px * 1.6 + 5.2, py * 1.6, pz * 1.6), wy = 0.22 * NOISE(px * 1.6, py * 1.6 + 9.1, pz * 1.6), wz = 0.22 * NOISE(px * 1.6, py * 1.6, pz * 1.6 + 3.7);
  const n1 = NOISE((px + wx) * F.MAJOR[0], (py + wy) * F.MAJOR[0], (pz + wz) * F.MAJOR[0] * F.STRETCH);
  const n2 = NOISE(px * F.MINOR[0] + 11.3, py * F.MINOR[0] + 2.9, pz * F.MINOR[0] * F.STRETCH);
  let groove = F.MAJOR[2] * gauss(n1, F.MAJOR[1]) + F.MINOR[2] * gauss(n2, F.MINOR[1]);
  let bulge = 0;
  const c = ((chi % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);  // 0 up, pi/2 outwards, pi down, 3pi/2 towards the other hemisphere
  const lateral = c < Math.PI;
  if (lateral) {
    const span = smooth01(0.72, 0.9, psi) * (1 - smooth01(1.8, 1.98, psi));
    const dChi = c - sylvianChi(psi);
    groove += F.SYLVIAN * gauss(dChi, 0.065) * span;
    bulge += F.TEMPORAL * smooth01(0.0, 0.4, dChi) * (1 - smooth01(0.86 * Math.PI, 1.0 * Math.PI, c)) * smooth01(0.66, 0.95, psi) * (1 - smooth01(1.75, 2.15, psi));
    groove += F.CENTRAL * gauss(psi - centralPsi(c), 0.06) * (1 - smooth01(0.5 * Math.PI, 0.62 * Math.PI, c));
    // the lower outer face hangs down and out (the temporal lobes): seen from the front the outline narrows to the middle at the bottom
    bulge += F.HANG * smooth01(0.55 * Math.PI, 0.75 * Math.PI, c) * (1 - smooth01(0.92 * Math.PI, Math.PI, c)) * smooth01(0.6, 0.95, psi) * (1 - smooth01(1.9, 2.3, psi));
  }
  bulge += F.DOME * gauss(psi - 1.85, 0.55) * Math.max(0, Math.cos(c));  // the parietal dome
  const base = F.BASE + F.LATERAL * smooth01(-0.3, 0.5, Math.sin(c));  // fuller on the outside; the inner face stays flat (the cleft between the halves)
  const s = Math.max(F.FLOOR, base + bulge - groove);
  const inner = smooth01(-0.75, -0.97, Math.sin(c));  // the inner face lies in the cleft: drawn dark, so the cleft reads as a gap, not as glass
  return { s, cav: Math.min(1, groove / (F.MAJOR[2] + F.MINOR[2] * 0.5)), inner };
}
/**
 * World position of the drawn hemisphere surface at (psi, chi) with radius factor s. The inner face (towards the other half) is flattened against the
 * cleft: its sideways share |lat| = sin(psi) |sin(chi)| becomes (1 - (1 - |sin chi|)^EDGE_K) * (1 - (1 - sin(psi)^MEDIAL)^MEDIAL_K) (>= |lat|), which
 * only moves inner points towards the midline -- never across it: flat in the middle, round in a narrow band at the top and bottom edge (R3: a
 * wide round shoulder left a deep V-notch on top in the front view). The second step (nr75-web3d-h) also pulls the inner face near the frontal and occipital poles to the midline: with the power alone the
 * poles stayed at the centre of their own half and the front view showed a wedge between the hemispheres.
 */
export function hullPoint(psi, chi, side, s) {
  const L = LAYOUT, sx = side ? 1 : -1, sp = Math.sin(psi);
  let lat = sp * Math.sin(chi);
  if (lat < 0) {  // flat against the cleft in its middle and up to near the poles; round only in a narrow band at the top and bottom edge
    const across = 1 - Math.pow(1 - Math.abs(Math.sin(chi)), FORM.EDGE_K), along = 1 - Math.pow(1 - Math.pow(sp, FORM.MEDIAL), FORM.MEDIAL_K);
    lat = -Math.max(-lat, across * along);  // each factor is >= its share of |lat|, and the max keeps it so: points only move towards the cleft
  }
  const off = Math.max(L.AX * s * lat, 0.004 - (L.GAP / 2 + L.AX));
  const up = L.AY * s * sp * Math.cos(chi);
  return [sx * (L.GAP / 2 + L.AX + off), up < L.FLAT_Y ? L.FLAT_Y + (up - L.FLAT_Y) * FORM.HULL_FLAT_K : up, L.AZ * s * Math.cos(psi)];
}
/**
 * Is (x, y, z) inside the hemisphere hull? Tests the hull WITHOUT the flattening of the inner face; the flattening only pushes the inner face
 * outwards (towards the cleft) at the same height and depth, so the drawn hull contains this one -- the test is on the safe side.
 */
export function inHull(x, y, z) {
  const L = LAYOUT, side = x >= 0 ? 1 : 0, sx = side ? 1 : -1;
  const latN = (sx * x - L.GAP / 2 - L.AX) / L.AX, upN = unflattenY(y) / L.AY, frN = z / L.AZ;
  const q = Math.hypot(latN, upN, frN);
  if (q < 1e-12) { return sx * x > 0; }
  const psi = Math.acos(Math.max(-1, Math.min(1, frN / q))), chi = Math.atan2(latN, upN);
  return sx * x > 0 && q <= hullFactor(psi, chi, side).s * (1 - 1e-6);
}

/** A grid mesh: rows 0..nV (v from 0 to 1, both ends included), columns 0..nU-1 wrapping around (no seam). at(u, v) -> [x, y, z, cav]. */
function gridMesh(nU, nV, at) {
  const pos = new Float32Array((nV + 1) * nU * 3), cav = new Float32Array((nV + 1) * nU);
  for (let i = 0; i <= nV; i++) {
    for (let j = 0; j < nU; j++) {
      const r = at(j / nU, i / nV), k = i * nU + j;
      pos[k * 3] = r[0]; pos[k * 3 + 1] = r[1]; pos[k * 3 + 2] = r[2]; cav[k] = r[3];
    }
  }
  const index = new Uint32Array(nV * nU * 6);
  let o = 0;
  for (let i = 0; i < nV; i++) {
    for (let j = 0; j < nU; j++) {
      const a = i * nU + j, b = i * nU + ((j + 1) % nU), c2 = a + nU, d = b + nU;
      index[o++] = a; index[o++] = c2; index[o++] = b; index[o++] = b; index[o++] = c2; index[o++] = d;
    }
  }
  return { pos, cav, index };
}
/** The mesh of one drawn hemisphere (quality 0 = fine, 1 = coarse). */
export function hemisphereMesh(side, quality = 0) {
  const [nPsi, nChi] = FORM.DETAIL[quality ? 1 : 0];
  return gridMesh(nChi, nPsi, (u, v) => {
    const psi = Math.PI * v, chi = 2 * Math.PI * u, h = hullFactor(psi, chi, side);
    const p = hullPoint(psi, chi, side, h.s);
    return [p[0], p[1], p[2], Math.max(h.cav, 0.7 * h.inner)];
  });
}
/** The cerebellum: a flattened two-lobed body under the occipital lobes, its folia run across (left-right), like a real one. */
export function cerebellumPoint(alpha, beta) {
  const C = FORM.CEREBELLUM;
  // the grid's poles sit on the vertical axis (top hidden under the occipital lobes, bottom below): its rows then run along the folia (with the
  // poles on the sides, the rows were circles around the visible side and the folia aliased into rings)
  const sb = Math.sin(beta), dy = Math.cos(beta), dx = sb * Math.cos(alpha), dz = sb * Math.sin(alpha);
  // folia: grooves at fixed angles around a left-right axis just in front of the centre, so they wrap the body from top over the back to the
  // bottom like real folia (planes cut a body in rings with a visible bullseye); towards the outer ends, where they would converge, they fade
  const theta = Math.atan2(C.A[1] * dy, C.A[2] * dz - C.HUB) + 0.05 * NOISE(dx * 4 + 3.1, dy * 4, dz * 4);
  const ridge = (0.5 - 0.5 * Math.cos(C.FOLIA * theta)) * (1 - smooth01(0.62, 0.9, Math.abs(dx)));  // 0 on a folium, 1 in the groove between two
  let r = 1 - C.DEPTH * ridge;
  r *= 1 - 0.26 * gauss(dx, 0.13) * (Math.max(0, -dz) + 0.7 * Math.max(0, -dy));  // the vermis notch between the two lobes, at the back and below
  r *= 1 - 0.22 * Math.max(0, dz) * Math.max(0, dz);    // the front face is flatter (it lies against the brainstem)
  return [C.C[0] + C.A[0] * r * dx, C.C[1] + C.A[1] * r * dy, C.C[2] + C.A[2] * r * dz, 0.4 * ridge];  // folia: a soft shade, not drawn lines
}
export function cerebellumMesh(quality = 0) {
  return gridMesh(quality ? 96 : 160, quality ? 72 : 140, (u, v) => cerebellumPoint(2 * Math.PI * u, Math.PI * v));
}
/** The brainstem: a tube from under the centre down and slightly back, with the pons bulging forward; rounded at the lower end. */
export function brainstemPoint(t, phi) {
  const S = FORM.STEM;
  const pons = gauss(t - 0.26, 0.13), front = Math.max(0, -Math.sin(phi));  // sin(phi) = -1 is the front of the tube
  const cy = S.P0[1] + (S.P1[1] - S.P0[1]) * t, cz = S.P0[2] + (S.P1[2] - S.P0[2]) * t;
  let r = S.R0 + (S.R1 - S.R0) * t + S.PONS * pons * (0.35 + 0.65 * front);  // the pons bulges forward, the medulla below is slimmer
  const fissure = gauss(Math.cos(phi), 0.13) * front * smooth01(0.42, 0.55, t);  // the front median fissure of the medulla
  r *= 1 - 0.14 * fissure;
  if (t > 0.9) { r *= Math.sqrt(Math.max(0, 1 - ((t - 0.9) / 0.1) ** 2)); }
  const ty = S.P1[1] - S.P0[1], tz = S.P1[2] - S.P0[2], tl = Math.hypot(ty, tz);  // the normal of the tube axis in the y-z plane
  const ny = -tz / tl, nz = ty / tl;
  return [1.15 * r * Math.cos(phi), cy + r * Math.sin(phi) * ny, cz + r * Math.sin(phi) * nz, Math.min(1, 0.35 * pons * front + fissure)];
}
export function brainstemMesh(quality = 0) {
  return gridMesh(quality ? 24 : 40, quality ? 24 : 40, (u, v) => brainstemPoint(v, 2 * Math.PI * u));
}

/** Points of a connection drawn as an arc that bends INTO the brain (like a fibre tract): a quadratic curve from A to B, n segments. */
export function arcPoints(A, B, n, bend = 0.45) {
  const mx = (A[0] + B[0]) / 2, my = (A[1] + B[1]) / 2, mz = (A[2] + B[2]) / 2;
  const T = FORM.TARGET, k = 1 - bend;  // the control point: the midpoint pulled towards the centre of the brain
  const cx = T[0] + (mx - T[0]) * k, cy = T[1] + (my - T[1]) * k, cz = T[2] + (mz - T[2]) * k;
  const out = new Array((n + 1) * 3);
  for (let i = 0; i <= n; i++) {
    const t = i / n, a = (1 - t) * (1 - t), b = 2 * (1 - t) * t, c = t * t;
    out[i * 3] = a * A[0] + b * cx + c * B[0]; out[i * 3 + 1] = a * A[1] + b * cy + c * B[1]; out[i * 3 + 2] = a * A[2] + b * cz + c * B[2];
  }
  return out;
}

/** Firing: at most `max` pulses start within any `windowMs` (3 per second). allow(now) -> true when this one may start. */
export class PulseLimiter {
  constructor(max = 3, windowMs = 1000) { this.max = max; this.windowMs = windowMs; this.starts = []; }
  allow(now) {
    this.starts = this.starts.filter((t) => now - t < this.windowMs);
    if (this.starts.length >= this.max) { return false; }
    this.starts.push(now);
    return true;
  }
}

// ---- the hologram style (nr75-web3d-h): pure geometry and rules; PART 2 draws them ----
// The picture the owner asked for: a see-through brain of light in cyan, orange neurons that fire, the brainstem as a bundle of light fibres that runs
// into a vertical light column, slowly turning rings, a lit platform below, and the knowledge graph (topics, repos, rules) as a ring around it.
export const HOLO = Object.freeze({
  TARGET: Object.freeze([0, -0.3, 0]),  // the camera turns around this point: the brain plus the column and the platform below it
  COLUMN: Object.freeze({ Z: -0.24, TOP: -1.04, R: 0.045, BEAM: 1.55 }),  // the light column under the brainstem; BEAM: top of the faint beam above the brain
  PLATFORM: Object.freeze({ Y: -1.46, R: 0.92 }),
  RINGS: Object.freeze([Object.freeze([0.24, -1.1, 0.4]), Object.freeze([0.36, -1.22, -0.3]), Object.freeze([0.5, -1.34, 0.22]), Object.freeze([1.1, -0.98, 0.12])]),  // [radius, height, turn rad/s]; floating around the column, all below the brain
  BUNDLE: Object.freeze({ FIBRES: 40, SEG: 16 }),
  HALO: Object.freeze({ RX: 1.45, RZ: 1.7, Y: 0.12, TILT: 0.3, MAX: 24, LINKS: 10 }),  // the ring of the knowledge graph around the brain
  SPARK: Object.freeze({ HOLO: 0.012, CLASSIC: 0.026, MIN_PX: 1.5 }),  // world size of a firing spark and its smallest drawn size (R4: the comets were too thick)
  TONE: Object.freeze({ fire: "#ffb15c", calm: "#5bdcff", fail: "#ff6775", m: "#e8f3fb", r: "#c9b8ff", t: "#8fd0ff", g: "#a9bcff", p: "#318dff" }),  // design tokens of the spec (4)
});
/**
 * The style of the 3D view. "classic" is the calm work mode and the default; "holo" is the immersive mode, only when chosen (owner decision 26.10., spec
 * Neural Command UI 4: opt-in). Black-and-white mode always draws the work mode (it has precedence).
 */
export function styleFor(chosen, bw) { return bw ? "classic" : chosen === "holo" ? "holo" : "classic"; }
/** Device pixels per CSS pixel the renderer may use: capped at 1.5 on touch devices and 2 on the desktop (spec 10; start values, not measured optima). */
export function pixelCap(dpr, mobile) { return Math.min(dpr > 0 ? dpr : 1, mobile ? 1.5 : 2); }
/** The quality choices of the button, in their order; "auto" follows the frame-time governor, the others fix its level (0 high .. 2 low). */
export const QUALITY_CHOICES = Object.freeze(["auto", "high", "medium", "low"]);
export function qualityLevel(choice) { return choice === "high" ? 0 : choice === "medium" ? 1 : choice === "low" ? 2 : null; }
/**
 * The colour word of a neuron in the hologram (a key of HOLO.TONE): a failed gate is red, a live task fires orange, a quiet, old or silent task is
 * calm cyan; rules, topics, repos, plans and the centre keep a tint of their own (their shape inside the orb carries the sort, not the colour).
 */
export function holoTone(p, gates) {
  if (Array.isArray(gates) && gates.some((g) => g && g.result === "fail")) { return "fail"; }
  if (p.s === "a") { return p.l === "fresh" ? "fire" : "calm"; }
  return Object.prototype.hasOwnProperty.call(HOLO.TONE, p.s) ? p.s : "calm";
}
/**
 * The turn of a light ring after one drawn frame. Rendering stays on demand: the rings turn only while frames are drawn anyway (a drag, a pulse);
 * a long pause between two frames does not make them jump (the step is capped at 50 ms), and reduced motion keeps them still.
 */
export function ringTurn(phase, dtMs, speed, still) { return still ? phase : phase + (speed * Math.min(Math.max(dtMs, 0), 50)) / 1000; }
/**
 * The brainstem as a bundle of light fibres: each starts deep inside one hemisphere (around the thalamus), runs down along the brainstem and ends in
 * the light column. Returns `n` fibres, each a flat array of seg + 1 points (x, y, z). Deterministic: golden-angle spread, no random numbers.
 */
export function bundleFibres(n = HOLO.BUNDLE.FIBRES, seg = HOLO.BUNDLE.SEG) {
  const S = FORM.STEM, C = HOLO.COLUMN, out = [];
  for (let k = 0; k < n; k++) {
    const a = k * 2.399963229728653, r = Math.sqrt((k + 0.5) / n), side = k % 2 ? 1 : -1;
    const start = [side * (0.12 + 0.22 * r), -0.02 - 0.16 * r * (0.5 + 0.5 * Math.sin(a)), 0.2 * r * Math.cos(a) - 0.12];
    const c1 = [0.05 * Math.cos(a), S.P0[1] + 0.02, S.P0[2] + 0.05 * Math.sin(a)];
    const c2 = [0.035 * Math.cos(a), S.P1[1] + 0.08, S.P1[2] + 0.035 * Math.sin(a)];
    const end = [0.6 * C.R * Math.cos(a), C.TOP, C.Z + 0.6 * C.R * Math.sin(a)];
    const f = new Array((seg + 1) * 3);
    for (let i = 0; i <= seg; i++) {  // a cubic Bezier: its control points fall monotonically, so the fibre does too
      const t = i / seg, u = 1 - t, b0 = u * u * u, b1 = 3 * u * u * t, b2 = 3 * u * t * t, b3 = t * t * t;
      for (let d = 0; d < 3; d++) { f[i * 3 + d] = b0 * start[d] + b1 * c1[d] + b2 * c2[d] + b3 * end[d]; }
    }
    out.push(f);
  }
  return out;
}
/**
 * The knowledge graph around the brain: the topics of the data first (in their order), then the repo points and the rule points (each in sha256
 * order), at most `max`. A node is {key, kind: "t" topic | "g" repo | "r" rule, area (topics) | id (points)}.
 */
export function haloNodes(points, areas, max = HOLO.HALO.MAX) {
  const out = areas.map((a) => ({ key: "area:" + a, kind: "t", area: a }));
  for (const sort of ["g", "r"]) { rankInGroup(points.filter((p) => p.s === sort).map((p) => p.id)).forEach((id) => out.push({ key: id, kind: sort, id })); }
  return out.slice(0, max);
}
/** Place of halo node i of n: evenly on a tilted ellipse around the brain, outside the drawn hull. */
export function haloPlace(i, n) {
  const H = HOLO.HALO, a = (2 * Math.PI * (i + 0.5)) / Math.max(1, n) + 0.3;
  return [H.RX * Math.cos(a), H.Y + H.TILT * Math.sin(a), H.RZ * Math.sin(a)];
}
/**
 * The neurons one halo node is linked to by a fine line: a topic -> the points of that topic (not the centre file); a repo or rule point -> its
 * neighbours along the lines of the graph. lines: [{a, b}] (point ids). At most `cap`, in sha256 order (the same ids give the same links).
 */
export function haloLinks(node, points, lines, cap = HOLO.HALO.LINKS) {
  let ids;
  if (node.kind === "t") { ids = points.filter((p) => p.s !== "m" && p.b === node.area).map((p) => p.id); }
  else { const s = new Set(); lines.forEach((l) => { if (l.a === node.id) { s.add(l.b); } else if (l.b === node.id) { s.add(l.a); } }); ids = [...s]; }
  return rankInGroup(ids).slice(0, cap);
}
/** Convex hull (Andrew's monotone chain) of screen points [[x, y], ...]: the silhouette of the brain, so that no knowledge-graph name sits on it. */
export function convexHull2d(pts) {
  const p = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (p.length < 3) { return p; }
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [], upper = [];
  for (const q of p) { while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], q) <= 0) { lower.pop(); } lower.push(q); }
  for (let i = p.length - 1; i >= 0; i--) { const q = p[i]; while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], q) <= 0) { upper.pop(); } upper.push(q); }
  upper.pop(); lower.pop();
  return lower.concat(upper);
}
/** Is (x, y) inside the convex polygon from convexHull2d, or at most `pad` px outside it? */
export function insideConvex(poly, x, y, pad = 0) {
  if (poly.length < 3) { return false; }
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    if ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) < -pad * Math.hypot(b[0] - a[0], b[1] - a[1])) { return false; }
  }
  return true;
}
/** Outline of the whole hologram (brain, platform rim, ring of the knowledge graph) for the home view: everything of it in frame. */
export function holoOutline(step = 7, haloScale = 1) {
  const out = brainOutline(step), P = HOLO.PLATFORM, C = HOLO.COLUMN;
  for (let i = 0; i < 24; i++) {
    const a = (2 * Math.PI * i) / 24, h = haloPlace(i, 24);
    out.push(P.R * Math.cos(a), P.Y, C.Z + P.R * Math.sin(a), 0.86 * haloScale * h[0], h[1], 0.86 * haloScale * h[2]);  // the ring at 86 %: its far ends may touch the frame
  }
  return out;
}

/**
 * Collision-free labels. cands: [{id, x, y, w, h, prio, forced}] (screen px; x, y = the anchor, a neuron or a region centre); obstacles: [{id, x, y, r}]
 * = the drawn neurons (a label never covers a neuron other than its own). Each label tries
 * below, above, right and left of its anchor; it is placed only where it overlaps no placed label and lies inside the view. Forced ones (the
 * selection) come first and are always placed. At most `limit` labels besides the forced ones. Returns [{id, x, y, w, h}] (x, y = top left).
 */
export function placeLabels(cands, width, height, limit = 8, gap = 2, obstacles = []) {
  const placed = [];
  const hitsOrb = (b) => obstacles.some((o) => o.id !== b.id && Math.hypot(Math.max(b.x - o.x, 0, o.x - b.x - b.w), Math.max(b.y - o.y, 0, o.y - b.y - b.h)) < o.r);
  const free = (b) => !hitsOrb(b) && placed.every((p) => b.x + b.w + gap <= p.x || p.x + p.w + gap <= b.x || b.y + b.h + gap <= p.y || p.y + p.h + gap <= b.y);
  const inside = (b) => b.x >= 0 && b.y >= 0 && b.x + b.w <= width && b.y + b.h <= height;
  const order = cands.slice().sort((a, b) => (b.forced ? 1 : 0) - (a.forced ? 1 : 0) || a.prio - b.prio);
  let free_n = 0;
  for (const c of order) {
    if (!c.forced && free_n >= limit) { continue; }
    const spots = [[c.x - c.w / 2, c.y + 9], [c.x - c.w / 2, c.y - 9 - c.h], [c.x + 10, c.y - c.h / 2], [c.x - 10 - c.w, c.y - c.h / 2]];
    let done = false;
    for (const [sx, sy] of spots) {
      const b = { id: c.id, x: sx, y: sy, w: c.w, h: c.h };
      if (inside(b) && free(b)) { placed.push(b); done = true; break; }
    }
    if (!done && c.forced) {
      const b = { id: c.id, x: Math.min(Math.max(0, c.x - c.w / 2), Math.max(0, width - c.w)), y: Math.min(Math.max(0, c.y + 9), Math.max(0, height - c.h)), w: c.w, h: c.h };
      placed.push(b); done = true;
    }
    if (done && !c.forced) { free_n += 1; }
  }
  return placed;
}

// ---- projection and picking (no three.js: the DOM part hands in the matrices of its camera) ----
export function mul4(a, b) {  // column-major 4x4: result = a * b
  const o = new Array(16);
  for (let c = 0; c < 4; c++) { for (let r = 0; r < 4; r++) { let s = 0; for (let k = 0; k < 4; k++) { s += a[k * 4 + r] * b[c * 4 + k]; } o[c * 4 + r] = s; } }
  return o;
}
export function perspective(fovDeg, aspect, near, far) {
  const f = 1 / Math.tan((fovDeg * Math.PI) / 360), nf = 1 / (near - far);
  return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0];
}
export function lookAt(eye, target, up) {
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const norm = (a) => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const z = norm(sub(eye, target)), x = norm(cross(up, z)), y = cross(z, x);
  return [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
}
/** Screen position (CSS px, y down) and depth (0 near .. 1 far) of a world point; ok=false when it is behind the camera or outside the depth range. */
export function projectPoint(vp, x, y, z, width, height) {
  const cx = vp[0] * x + vp[4] * y + vp[8] * z + vp[12], cy = vp[1] * x + vp[5] * y + vp[9] * z + vp[13];
  const cz = vp[2] * x + vp[6] * y + vp[10] * z + vp[14], cw = vp[3] * x + vp[7] * y + vp[11] * z + vp[15];
  if (!(cw > 0)) { return { x: 0, y: 0, depth: 1, ok: false }; }
  const nx = cx / cw, ny = cy / cw, nz = cz / cw;
  return { x: (nx * 0.5 + 0.5) * width, y: (1 - (ny * 0.5 + 0.5)) * height, depth: nz * 0.5 + 0.5, ok: nz >= -1 && nz <= 1 };
}
/** Drawn size of a point in CSS px (the vertex shader uses the same formula): world diameter * projection scale / distance, clamped. */
export function pointPixels(worldSize, distance, projScale, minPx = 5, maxPx = 44) {
  return Math.min(maxPx, Math.max(minPx, (worldSize * projScale) / Math.max(distance, 0.01)));
}
export const FEED_MS = 5000;  // how often the open view asks /gehirn/pulse.json (plan 3.3)
export const HIT_MIN_PX = 24;  // C204: a target is at least 24 x 24 CSS px, whatever the drawn size
export function hitRadius(drawnPx) { return Math.max(HIT_MIN_PX / 2, drawnPx / 2 + 4); }

/** Screen-space grid for hit-testing. items: [{id, x, y, depth, r}] (r = hit radius in px). Cells are 24 px; an item is entered into every cell its circle touches. */
export function buildPickGrid(items, cell = HIT_MIN_PX) {
  const cells = new Map();
  for (const it of items) {
    const x0 = Math.floor((it.x - it.r) / cell), x1 = Math.floor((it.x + it.r) / cell);
    const y0 = Math.floor((it.y - it.r) / cell), y1 = Math.floor((it.y + it.r) / cell);
    for (let gx = x0; gx <= x1; gx++) {
      for (let gy = y0; gy <= y1; gy++) {
        const key = gx * 65536 + gy;
        const list = cells.get(key);
        if (list) { list.push(it); } else { cells.set(key, [it]); }
      }
    }
  }
  return { cell, cells };
}
/** The id under (x, y): of all circles that contain the position the FRONT one wins (smaller depth); ties by distance. null when none. */
export function pickAt(grid, x, y) {
  const list = grid.cells.get(Math.floor(x / grid.cell) * 65536 + Math.floor(y / grid.cell));
  if (!list) { return null; }
  let best = null, bestDepth = Infinity, bestDist = Infinity;
  for (const it of list) {
    const d = Math.hypot(it.x - x, it.y - y);
    if (d > it.r) { continue; }
    if (it.depth < bestDepth - 1e-9 || (Math.abs(it.depth - bestDepth) <= 1e-9 && d < bestDist)) { best = it; bestDepth = it.depth; bestDist = d; }
  }
  return best ? best.id : null;
}

// ---- level of detail for big graphs ----
export const LOD = Object.freeze({ LINES_ABOVE: 600, MAX_LINES: 6000, MAX_POINTS: 2000, LABELS: 9 });
/** Size factor for crowded graphs: up to 200 points everything is drawn at full size, beyond that the small points shrink with the square root of the crowd (floor 0.4). */
export function densityFactor(n) { return n <= 200 ? 1 : Math.max(0.4, Math.sqrt(200 / n)); }
/**
 * Which lines are drawn. lines: [{a, b, ra, rb}] (ra/rb = depth rings of the ends, 0..5); opts: {visible(i) -> bool, focus: Set of line indices to keep
 * always, allLines: bool}. Over LINES_ABOVE visible lines only those with both ends up to ring 3 (plus the focus lines) are drawn unless allLines;
 * never more than MAX_LINES (an even thinning, the focus lines survive). Returns {indices, lod, thinned, total}.
 */
export function selectLines(lines, opts) {
  const visible = [];
  for (let i = 0; i < lines.length; i++) { if (!opts.visible || opts.visible(i)) { visible.push(i); } }
  const focus = opts.focus || new Set();
  let keep = visible, lod = false;
  if (visible.length > LOD.LINES_ABOVE && !opts.allLines) {
    keep = visible.filter((i) => focus.has(i) || (lines[i].ra <= 3 && lines[i].rb <= 3));
    lod = true;
  }
  let thinned = false;
  if (keep.length > LOD.MAX_LINES) {
    const fixed = keep.filter((i) => focus.has(i)), rest = keep.filter((i) => !focus.has(i));
    const room = Math.max(0, LOD.MAX_LINES - fixed.length), stride = Math.ceil(rest.length / Math.max(room, 1));
    keep = fixed.concat(rest.filter((_i, n) => n % stride === 0).slice(0, room)).sort((p, q) => p - q);
    thinned = true;
  }
  return { indices: keep, lod, thinned, total: visible.length };
}
/** The n nearest (smallest depth) of the projected items that are on screen: the only ones that get a name label. */
export function nearestLabels(items, n, width, height) {
  return items.filter((it) => it.ok !== false && it.x >= 0 && it.y >= 0 && it.x <= width && it.y <= height).sort((p, q) => p.depth - q.depth).slice(0, n).map((it) => it.id);
}

/** Frame-budget governor: feed it the milliseconds between two drawn frames WHILE the view moves; it answers with a quality level 0 (full) .. 2 (lean). */
export class QualityGovernor {
  constructor(opts = {}) {
    this.limitMs = opts.limitMs || 24; this.window = opts.window || 45; this.max = opts.max === undefined ? 2 : opts.max; this.min = opts.min || 0;
    this.samples = []; this.level = 0; this.calm = 0;
  }
  push(ms) {
    this.samples.push(ms);
    if (this.samples.length < this.window) { return this.level; }
    const sorted = this.samples.slice().sort((a, b) => a - b);
    const p95 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))];
    this.samples = [];
    if (p95 > this.limitMs) { this.calm = 0; if (this.level < this.max) { this.level += 1; } }
    else if (p95 < this.limitMs * 0.6 && this.level > this.min) { this.calm += 1; if (this.calm >= 3) { this.level -= 1; this.calm = 0; } }  // three calm windows in a row: one step back up
    else { this.calm = 0; }
    return this.level;
  }
}
export function percentile(values, q) {
  if (!values.length) { return 0; }
  const s = values.slice().sort((a, b) => a - b);
  return s[Math.min(s.length - 1, Math.floor(s.length * q))];
}

// ---- texts: every visible word of the view, in two languages (rule of the gehirn page: window.gehirnLang 'en' | 'de', event 'gehirn:langchange') ----
export const TEXTS = {
  en: {
    "open": "Brain 3D", "bar.label": "Brain 3D controls", "reset": "Reset view", "reset.label": "Reset the view (key 0)", "zoomin.label": "Zoom in (key +)",
    "zoomout.label": "Zoom out (key minus)", "alllines": "All lines", "privacy": "Privacy view", "privacy.title": "Replace names by neutral labels (for screenshots and demos)",
    "feed.say": "{n} neurons fired", "fire.on": "Firing on", "fire.off": "Firing off", "fire.title": "Turn the firing animation off", "list": "List", "list.title": "The list holds the same neurons as the picture",
    "status": "{n} neurons · {l} lines", "status.lod": " · big graph: lines up to the repo ring and those of the selection are drawn (button All lines shows every line)",
    "status.thinned": " · thinned to {max}", "status.folded": " · {h} tasks folded into collective nodes", "canvas.label": "3D brain with {n} neurons. The list below holds the same neurons.",
    "nowebgl": "WebGL is not available here, so the 3D picture cannot be drawn. The list below holds the same neurons; the flat views still work.",
    "dataerror": "Brain 3D: graph data not readable ({e}).",
    "help": "Drag to turn, wheel or pinch to zoom, tap a neuron to select it. Keys: arrows turn, plus and minus zoom, 0 resets.",
    "legend.label": "Legend of the brain view", "legend.rule": "rule", "legend.topic": "topic", "legend.repo": "repo", "legend.plan": "plan / task / centre",
    "legend.alive": "task alive", "legend.quiet": "task quiet", "legend.old": "task old", "legend.none": "task without heartbeat (ring)",
    "legend.evidence": "evidence: proven / reported / unknown", "legend.gate": "gate: pass / fail / unknown (six segments T1-T6)",
    "count": "{n} of {total} neurons listed", "count.hidden": " ({h} hidden by the filter)", "table.label": "Neurons of the brain view (the same points as the picture)",
    "col.name": "Name", "col.kind": "Kind", "col.topic": "Topic", "col.state": "State", "col.gates": "Gates", "col.last": "Last step",
    "sort.m": "Centre", "sort.r": "Rule", "sort.t": "Topic", "sort.g": "Repo", "sort.p": "Plan", "sort.a": "Task", "sort.x": "Point",
    "state.fresh": "alive", "state.quiet": "quiet", "state.old": "old", "state.none": "no heartbeat", "state.ago": ", {n} min ago",
    "topic.n": "Topic {n}", "na": "n/a", "hiddenprivacy": "hidden in privacy view",
    "panel.close": "Close selection", "panel.commit": "Commit: {sha}", "panel.gates": "Gates", "panel.evidence": "Evidence: {words}. proven = red probe seen; reported = claimed without it; unknown = no information.",
    "panel.nogates": "No gate data for this neuron (not observed).", "panel.readfile": "Read file", "panel.lines": "Lines ({n})", "panel.more": "… and {n} more",
    "sammel.name": "{topic}: {n} tasks", "sammel.kind": "Collective node", "sammel.state": "{a} active · {x} blocked of {n}", "sammel.fold": "Fold the {n} tasks", "sammel.unfold": "Unfold the {n} tasks", "sammel.opened": "{name} unfolded", "sammel.closed": "{name} folded", "sammel.help": "A collective node stands for all tasks of one topic. Active = running with a sign of life. Blocked = the last status line says blocked.",
    "evidence.proven": "proven", "evidence.reported": "reported", "evidence.unknown": "unknown",
    "tip": "{name} · {sort} · {state}", "selected": "Selected {name}", "region": "{lobe} {side}",
    "lobe.0": "Frontal", "lobe.1": "Parietal", "lobe.2": "Temporal", "lobe.3": "Occipital", "side.0": "L", "side.1": "R",
    "type.builds-on": "builds on plan", "type.refers-to": "refers to plan", "type.rule": "relies on rule", "type.repo": "works in repo", "type.centre": "centre file names",
    "type.topic": "belongs to topic (name rule)", "type.names": "names",
    "style": "Immersive mode", "style.title": "Immersive mode: the brain as a hologram (off: the calm work mode); selection and filters stay", "style.bw": "Black-and-white mode draws the work mode",
    "motion": "Animations off", "motion.title": "Stops turning rings, damping and moving pulses (a pulse still lights up); also follows the system setting for reduced motion",
    "quality": "Quality: {q}", "quality.title": "Picture quality: auto follows the frame time; low drops glow, particles and fine geometry first, never labels or functions",
    "quality.auto": "auto", "quality.high": "high", "quality.medium": "medium", "quality.low": "low",
  },
  de: {
    "open": "Gehirn 3D", "bar.label": "Steuerung Gehirn 3D", "reset": "Ansicht zurücksetzen", "reset.label": "Ansicht zurücksetzen (Taste 0)", "zoomin.label": "Vergrößern (Taste +)",
    "zoomout.label": "Verkleinern (Taste Minus)", "alllines": "Alle Linien", "privacy": "Blickschutz", "privacy.title": "Namen durch neutrale Bezeichnungen ersetzen (für Bildschirmfotos und Vorführungen)",
    "feed.say": "{n} Neuronen haben gefeuert", "fire.on": "Feuern an", "fire.off": "Feuern aus", "fire.title": "Feuer-Animation ausschalten", "list": "Liste", "list.title": "Die Liste enthält dieselben Neuronen wie das Bild",
    "status": "{n} Neuronen · {l} Linien", "status.lod": " · großer Graph: gezeichnet werden die Linien bis zum Repo-Ring und die der Auswahl (der Knopf „Alle Linien“ zeigt jede Linie)",
    "status.thinned": " · auf {max} ausgedünnt", "status.folded": " · {h} Aufgaben in Sammelknoten eingeklappt", "canvas.label": "3D-Gehirn mit {n} Neuronen. Die Liste darunter enthält dieselben Neuronen.",
    "nowebgl": "WebGL ist hier nicht verfügbar, das 3D-Bild kann nicht gezeichnet werden. Die Liste darunter enthält dieselben Neuronen; die flachen Ansichten funktionieren weiter.",
    "dataerror": "Gehirn 3D: Die Graphdaten sind nicht lesbar ({e}).",
    "help": "Ziehen zum Drehen, Mausrad oder Zwei-Finger-Geste zum Zoomen, ein Neuron antippen zum Auswählen. Tasten: Pfeile drehen, Plus und Minus zoomen, 0 setzt zurück.",
    "legend.label": "Legende der Gehirn-Ansicht", "legend.rule": "Regel", "legend.topic": "Thema", "legend.repo": "Repo", "legend.plan": "Plan / Aufgabe / Mitte",
    "legend.alive": "Aufgabe aktiv", "legend.quiet": "Aufgabe ruhig", "legend.old": "Aufgabe alt", "legend.none": "Aufgabe ohne Lebenszeichen (Ring)",
    "legend.evidence": "Nachweis: belegt / gemeldet / unbekannt", "legend.gate": "Tor: bestanden / durchgefallen / unbekannt (sechs Segmente T1–T6)",
    "count": "{n} von {total} Neuronen aufgelistet", "count.hidden": " ({h} durch den Filter ausgeblendet)", "table.label": "Neuronen der Gehirn-Ansicht (dieselben Punkte wie im Bild)",
    "col.name": "Name", "col.kind": "Art", "col.topic": "Thema", "col.state": "Zustand", "col.gates": "Tore", "col.last": "Letzter Schritt",
    "sort.m": "Mitte", "sort.r": "Regel", "sort.t": "Thema", "sort.g": "Repo", "sort.p": "Plan", "sort.a": "Aufgabe", "sort.x": "Punkt",
    "state.fresh": "aktiv", "state.quiet": "ruhig", "state.old": "alt", "state.none": "kein Lebenszeichen", "state.ago": ", vor {n} min",
    "topic.n": "Thema {n}", "na": "k. A.", "hiddenprivacy": "im Blickschutz verborgen",
    "panel.close": "Auswahl schließen", "panel.commit": "Commit: {sha}", "panel.gates": "Tore", "panel.evidence": "Nachweis: {words}. belegt = Rotprobe gesehen; gemeldet = ohne Rotprobe behauptet; unbekannt = keine Angabe.",
    "panel.nogates": "Zu diesem Neuron liegen keine Tor-Daten vor (nicht beobachtet).", "panel.readfile": "Datei lesen", "panel.lines": "Linien ({n})", "panel.more": "… und {n} weitere",
    "sammel.name": "{topic}: {n} Aufgaben", "sammel.kind": "Sammelknoten", "sammel.state": "{a} aktiv · {x} blockiert von {n}", "sammel.fold": "Die {n} Aufgaben einklappen", "sammel.unfold": "Die {n} Aufgaben aufklappen", "sammel.opened": "{name} aufgeklappt", "sammel.closed": "{name} eingeklappt", "sammel.help": "Ein Sammelknoten steht für alle Aufgaben eines Themas. Aktiv = läuft mit Lebenszeichen. Blockiert = die letzte Statuszeile sagt blockiert.",
    "evidence.proven": "belegt", "evidence.reported": "gemeldet", "evidence.unknown": "unbekannt",
    "tip": "{name} · {sort} · {state}", "selected": "Ausgewählt: {name}", "region": "{lobe} {side}",
    "lobe.0": "Stirn", "lobe.1": "Scheitel", "lobe.2": "Schläfe", "lobe.3": "Hinterhaupt", "side.0": "L", "side.1": "R",
    "type.builds-on": "baut auf Plan auf", "type.refers-to": "verweist auf Plan", "type.rule": "stützt sich auf Regel", "type.repo": "arbeitet im Repo", "type.centre": "Mittendatei nennt",
    "type.topic": "gehört zum Thema (Namensregel)", "type.names": "nennt",
    "style": "Immersivmodus", "style.title": "Immersivmodus: das Gehirn als Hologramm (aus: der ruhige Arbeitsmodus); Auswahl und Filter bleiben", "style.bw": "Im Schwarz-Weiß-Modus wird der Arbeitsmodus gezeichnet",
    "motion": "Animationen aus", "motion.title": "Hält drehende Ringe, Nachlauf und wandernde Impulse an (ein Impuls leuchtet trotzdem auf); folgt auch der Systemeinstellung für reduzierte Bewegung",
    "quality": "Qualität: {q}", "quality.title": "Bildqualität: automatisch folgt der Bildzeit; niedrig lässt zuerst Glühen, Partikel und feine Geometrie weg, nie Beschriftungen oder Funktionen",
    "quality.auto": "automatisch", "quality.high": "hoch", "quality.medium": "mittel", "quality.low": "niedrig",
  },
};
/** The text for `key` in the language of the page (window.gehirnLang, default 'en'); a key missing in German falls back to English, then to the key itself. */
export function tr(key, vars, lang) {
  const chosen = lang || (typeof globalThis !== "undefined" && globalThis.gehirnLang) || "en";
  let text = (TEXTS[chosen] || TEXTS.en)[key] ?? TEXTS.en[key] ?? key;
  if (vars) { text = text.replace(/\{(\w+)\}/g, (m, name) => (vars[name] === undefined ? m : String(vars[name]))); }
  return text;
}

// ---- words: states, evidence strength (C66), privacy view (C222) ----
export const SORT_WORDS = Object.freeze({ m: "Centre", r: "Rule", t: "Topic", g: "Repo", p: "Plan", a: "Task" });
export const SORT_SHAPES = Object.freeze({ m: "●", r: "◆", t: "■", g: "▲", p: "●", a: "●" });  // the symbols of the list; the canvas draws the same shapes
export function statusOf(p) {
  if (p.s === "a") {
    if (p.l === "fresh") { return { code: "fresh", word: "alive", symbol: "●" }; }
    if (p.l === "quiet") { return { code: "quiet", word: "quiet", symbol: "▲" }; }
    if (p.l === "old") { return { code: "old", word: "old", symbol: "■" }; }
    return { code: "none", word: "no heartbeat", symbol: "?" };
  }
  return { code: "static", word: SORT_WORDS[p.s] || "Point", symbol: SORT_SHAPES[p.s] || "●" };
}
/** Evidence strength of a gate or test result from its red-probe field: proven = the probe was seen red, reported = claimed without the probe, unknown = no field. */
export function evidenceOf(redProbe) {
  if (redProbe === "seen") { return { code: "proven", word: "proven", symbol: "◆", note: "red probe seen" }; }
  if (redProbe === "not-shown" || redProbe === "not shown") { return { code: "reported", word: "reported", symbol: "◇", note: "red probe not shown" }; }
  return { code: "unknown", word: "unknown", symbol: "○", note: "no information on the red probe" };
}
/** The six gate segments T1..T6 of a neuron: result pass/fail/unknown -> form full/cross/empty, plus the evidence of each. Missing gates are "unknown". */
export function gateSegments(gates) {
  const byId = new Map();
  for (const g of Array.isArray(gates) ? gates : []) { if (g && typeof g.id === "string") { byId.set(g.id, g); } }
  const out = [];
  for (let i = 1; i <= 6; i++) {
    const g = byId.get("T" + i) || {};
    const result = g.result === "pass" || g.result === "fail" ? g.result : "unknown";
    out.push({ id: "T" + i, result, form: result === "pass" ? "full" : result === "fail" ? "cross" : "empty", evidence: evidenceOf(g.red_probe), count: typeof g.count === "string" ? g.count : "" });
  }
  return out;
}
/** Neutral names for the privacy view: "Task 7", "Topic 2" ... numbered by sha256 rank inside the sort, so the number does not reveal the real order. */
export function neutralNames(points, wordOf = (sort) => SORT_WORDS[sort] || "Point") {
  const bySort = new Map();
  for (const p of points) { if (!bySort.has(p.s)) { bySort.set(p.s, []); } bySort.get(p.s).push(p.id); }
  const names = new Map();
  for (const [sort, ids] of bySort) { rankInGroup(ids).forEach((id, i) => names.set(id, wordOf(sort) + " " + (i + 1))); }
  return names;
}
/** The one door for a name shown to a viewer: the real name, or the neutral one when the privacy view is on. */
export function displayName(p, neutral, privacy) { return privacy ? (neutral.get(p.id) || "Point") : String(p.n); }
/** Does the point match the text of the filter box? In privacy view only the neutral name is searched (a real name must not be found by typing it). */
export function matchesText(p, neutral, privacy, text) {
  const q = String(text || "").trim().toLowerCase();
  return q.length < 2 || displayName(p, neutral, privacy).toLowerCase().indexOf(q) >= 0;
}

// ---- collective nodes (A63): a crowded topic is one node with the working numbers; unfolding shows the single tasks ----
export const SAMMEL_ID_RE = /^k[0-9a-f]{12}$/;
const sammelCount = (v) => Number.isInteger(v) && v >= 0 && v <= 1000000;
/**
 * The collective nodes the server sent (data.sammel: [{id, b, n, a, x}]; the tasks they hold carry `sg` = the id) as neurons: one point per node, at the
 * centre of its members. A group is refused (never guessed) when its id has another shape, it was listed twice, no member carries it, or its numbers
 * cannot be true (not whole, negative, active + blocked above all). layout: {pos: Map id -> [x,y,z], sector: Map id -> n}; nameOf(group) -> shown name.
 * Returns [{point, pos, sector}]; nothing changes in the inputs.
 */
export function sammelPoints(groups, points, layout, nameOf) {
  if (!Array.isArray(groups)) { return []; }
  const members = new Map();
  for (const p of points) {
    if (typeof p.sg === "string" && SAMMEL_ID_RE.test(p.sg)) { if (!members.has(p.sg)) { members.set(p.sg, []); } members.get(p.sg).push(p); }
  }
  const out = [], seen = new Set();
  for (const g of groups) {
    if (!g || !SAMMEL_ID_RE.test(String(g.id)) || seen.has(g.id)) { continue; }
    if (!sammelCount(g.n) || !sammelCount(g.a) || !sammelCount(g.x) || g.a + g.x > g.n) { continue; }
    const list = members.get(g.id);
    if (!list) { continue; }
    const places = list.map((p) => layout.pos.get(p.id)).filter((xyz) => Array.isArray(xyz));
    if (!places.length) { continue; }
    seen.add(g.id);
    const pos = [0, 1, 2].map((k) => round9(places.reduce((sum, xyz) => sum + xyz[k], 0) / places.length));
    const point = { id: g.id, s: "a", n: String(nameOf(g)), b: String(g.b || ""), r: 5, g: 0, d: 0, l: g.a > 0 ? "fresh" : "none", sam: { n: g.n, a: g.a, x: g.x } };
    out.push({ point, pos, sector: layout.sector.get(list[0].id) });
  }
  return out;
}
/** The ids of the tasks that are folded away: members of a collective node that is not in the `expanded` set. `known` (optional): only nodes in this set fold. */
export function hiddenMembers(points, expanded, known) {
  const hidden = new Set();
  for (const p of points) {
    if (typeof p.sg === "string" && SAMMEL_ID_RE.test(p.sg) && !expanded.has(p.sg) && (!known || known.has(p.sg))) { hidden.add(p.id); }
  }
  return hidden;
}

/**
 * Does the fold hide this point right now? A folded task stays hidden unless the user LOOKS for it: a search of 2 or more letters, or a line-type
 * filter (then the tasks that have such a line show, folded or not -- a folded node has no lines of its own). `folded`: the set of hiddenMembers.
 */
export function hiddenByFold(p, folded, text, type) {
  return folded.has(p.id) && String(text || "").trim().length < 2 && !type;
}

// ====================================================================================================================================
// PART 2 -- the view (DOM + three.js). Runs only on the gehirn page (the box #gh-graph exists), never under node.
// ====================================================================================================================================


function boot(box) {
  "use strict";
  const ID_RE = /^[mrtgpa][0-9a-f]{12}$/;
  const FILE_URL = box.getAttribute("data-file") || "gehirn/file/";
  const TYPE_RE = /^[a-z][a-z-]{0,19}$/;
  const reduced = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if (text !== undefined && text !== null) { e.textContent = String(text); }
    if (cls) { e.className = cls; }
    return e;
  }
  function button(text, cls, label) {
    const b = el("button", text, cls);
    b.type = "button";
    if (label) { b.setAttribute("aria-label", label); }
    return b;
  }

  // ---- the controls that already exist on the page (gehirn.js owns them; we only read their state) ----
  const stage = box.parentNode;
  const firstView = document.querySelector('[role="group"] [data-view]');  // by structure, not by its label: the label is translated (DE "Ansicht")
  const viewGroup = firstView ? firstView.parentNode : null;
  const topicSelect = document.getElementById("gh-topic");
  const searchField = document.getElementById("gh-search");
  const legendSorts = Array.prototype.slice.call(document.querySelectorAll("[data-sort]"));
  const legendTypes = Array.prototype.slice.call(document.querySelectorAll("[data-type]"));
  if (!viewGroup || !stage) { return; }

  // ---- the view container (built once, filled on first use) ----
  const root = el("div", null, "gh-3d");
  root.id = "gh-3d";
  root.hidden = true;
  root.setAttribute("data-state", "idle");
  stage.appendChild(root);
  const styleEl = document.createElement("style");
  styleEl.textContent = STYLE;
  document.head.appendChild(styleEl);

  const openButton = button(tr("open"), null);
  openButton.id = "gh-3d-open";
  openButton.setAttribute("aria-pressed", "false");
  openButton.setAttribute("aria-controls", "gh-3d");
  window.addEventListener("gehirn:langchange", () => { openButton.textContent = tr("open"); });  // the rest of the view relabels itself in build()
  viewGroup.appendChild(document.createTextNode(" "));
  viewGroup.appendChild(openButton);

  let active = false, started = false;
  const viewButtons2d = Array.prototype.slice.call(document.querySelectorAll("[data-view]"));
  function unpress2d() { viewButtons2d.forEach((b) => { if (b.getAttribute("aria-pressed") !== "false") { b.setAttribute("aria-pressed", "false"); } }); }
  if (window.MutationObserver) {  // gehirn.js presses its own view button when it has loaded: while the 3D view is open that must not show
    const keep = new MutationObserver(() => { if (active) { unpress2d(); } });
    viewButtons2d.forEach((b) => keep.observe(b, { attributes: true, attributeFilter: ["aria-pressed"] }));
  }
  function setActive(on) {
    if (on === active) { return; }
    active = on;
    openButton.setAttribute("aria-pressed", on ? "true" : "false");
    box.style.display = on ? "none" : "";
    root.hidden = !on;
    const info = document.getElementById("gh-info");
    if (info && on) { info.hidden = true; }
    document.body.classList.toggle("b3-on", on);
    window.dispatchEvent(new CustomEvent("gehirn:view3d", { detail: { on } }));  // gehirn.js pauses the flat graph while this view is open  // the CSS hides the controls that only the flat graph has; this also holds when gehirn.js finishes loading later
    if (on) { unpress2d(); }
    if (on) { start(); if (api.__resume) { api.__resume(); } } else if (api.__pause) { api.__pause(); }
    root.setAttribute("data-state", on ? (started ? "open" : "loading") : "idle");
  }
  openButton.addEventListener("click", () => setActive(true));
  Array.prototype.slice.call(document.querySelectorAll("[data-view]")).forEach((b) => b.addEventListener("click", () => setActive(false), true));  // capture: before gehirn.js presses its button

  const listeners = { select: [] };
  const api = {
    version: 1,
    state: () => ({ active, started }),
    open: () => setActive(true),
    close: () => setActive(false),
    onSelect: (fn) => { if (typeof fn === "function") { listeners.select.push(fn); } },
    // filled by start():
    select: () => {}, pulse: () => {}, setActivity: () => {}, setPrivacy: () => {}, benchmark: () => Promise.resolve(null), __resume: null, __pause: null,
  };
  Object.defineProperty(window, "gehirn3d", { value: api, configurable: false, enumerable: false });
  if (location.hash === "#brain3d") { setActive(true); }

  // ---- the Rust core (optional): loaded once, its sha256 checked before it is compiled; the JavaScript versions are the fallback, same answers ----
  let enginePromise = null;
  function getEngine() {
    if (!enginePromise) {
      enginePromise = (async () => {
        const plain = { state: "js", reason: "bridge", firing: false, layoutAll: (points, areas) => layoutAll(points, areas) };
        try {
          const [bridge, firing] = await Promise.all([import("./core-bridge.js"), import("./firing.js").catch(() => null)]);
          const wasmUrl = (box.getAttribute("data-source") || "gehirn/data.json").replace(/[^/]*$/, "gehirn-core.wasm");  // same origin, relative to the page
          const loaded = await bridge.loadCoreVerified({
            fetchBytes: () => bridge.fetchBytesSameOrigin(wasmUrl),
            importShell: () => import("./gehirn-core.js"),
          });
          const engine = bridge.createEngine(loaded.core, { layoutAll: (points, areas) => layoutAll(points, areas), firing });
          engine.reason = loaded.reason;
          return engine;
        } catch (e) {
          return plain;
        }
      })();
    }
    return enginePromise;
  }

  // ===================================================================================================================================
  function start() {
    if (started) { return; }
    started = true;
    fetch(box.getAttribute("data-source"), { credentials: "same-origin", cache: "no-store" })
      .then((r) => { if (!r.ok) { throw new Error("HTTP " + r.status); } return r.json(); })
      .then(build)
      .catch((e) => { root.setAttribute("data-state", "error"); root.appendChild(el("p", tr("dataerror", { e: e.message }), "hinweis")); });
  }

  async function build(data) {
    const points = (data.punkte || []).filter((p) => ID_RE.test(String(p.id))).slice(0, LOD.MAX_POINTS);
    const areas = (data.bereiche || []).map((b) => b[0]);
    const areaLabel = new Map((data.bereiche || []).map((b) => [b[0], String(b[1] || b[0])]));
    const byId = new Map(points.map((p) => [p.id, p]));
    const index = new Map(points.map((p, i) => [p.id, i]));
    const engine = await getEngine();
    const layout = engine.layoutAll(points, areas);
    // collective nodes (A63): placed at the centre of their tasks AFTER the layout, so the contract layout of the other points is untouched
    const nodeName = (g) => tr("sammel.name", { topic: areaLabel.get(g.b) || g.b || "-", n: g.n });
    const nodeGroups = new Map((Array.isArray(data.sammel) ? data.sammel : []).filter((g) => g && typeof g.id === "string").map((g) => [g.id, g]));
    const nodeIds = new Set(), unfolded = new Set();
    sammelPoints(data.sammel, points, layout, nodeName).forEach(({ point, pos, sector }) => {
      points.push(point); byId.set(point.id, point); index.set(point.id, points.length - 1); nodeIds.add(point.id);
      layout.pos.set(point.id, pos); layout.sector.set(point.id, sector);
    });
    let folded = hiddenMembers(points, unfolded, nodeIds);
    root.setAttribute("data-core", engine.state);  // "wasm" = the Rust core placed the neurons, "js" = the JavaScript layout (data-core-reason says why)
    if (engine.reason) { root.setAttribute("data-core-reason", engine.reason); }
    root.setAttribute("data-core-fallbacks", String(engine.fallbacks || 0));  // calls the core could not answer and JavaScript did (0 = the core did all of them)
    let neutral = neutralNames(points, (s) => tr("sort." + s));
    const types = {};
    Object.keys(data.typen || {}).forEach((k) => { if (TYPE_RE.test(k) && Array.isArray(data.typen[k])) { types[k] = String(data.typen[k][0]); } });
    const lines = [];
    const neighbours = new Map(points.map((p) => [p.id, []]));
    (data.linien || []).forEach((l) => {
      if (!byId.has(l.q) || !byId.has(l.z)) { return; }
      const k = types[l.k] ? l.k : "names";
      const i = lines.length;
      lines.push({ a: l.q, b: l.z, k, f: l.f || "", ra: RING_OF_SORT[byId.get(l.q).s] ?? 5, rb: RING_OF_SORT[byId.get(l.z).s] ?? 5 });
      neighbours.get(l.q).push({ id: l.z, line: i, out: true });
      neighbours.get(l.z).push({ id: l.q, line: i, out: false });
    });
    types.names = types.names || "names";
    const typePoints = {};
    lines.forEach((l) => { (typePoints[l.k] = typePoints[l.k] || new Set()).add(l.a).add(l.b); });

    root.replaceChildren();
    let privacy = false, allLines = false, fireOff = false, selected = null, hover = null, showList = true, motionOff = false, qualityChoice = "auto";
    const still = () => motionOff || reduced();  // the switch "Animations off" or the system setting (read anew each time: it may change during the session)
    const activity = new Map();

    // ---- DOM skeleton ----
    const bar = el("div", null, "b3-bar");
    bar.setAttribute("role", "toolbar");
    const bReset = button("", null);
    const bIn = button("+", "b3-small");
    const bOut = button("−", "b3-small");
    const bLines = button("", null);
    bLines.setAttribute("aria-pressed", "false");
    const bPrivacy = button("", null);
    bPrivacy.setAttribute("aria-pressed", "false");
    const bFire = button("", null);
    bFire.setAttribute("aria-pressed", "false");
    const bList = button("", null);
    bList.setAttribute("aria-pressed", "true");
    const bStyle = button("", null);
    bStyle.setAttribute("aria-pressed", "false");
    const bMotion = button("", null);
    bMotion.setAttribute("aria-pressed", "false");
    const bQuality = button("", null);
    [bReset, bIn, bOut, bLines, bPrivacy, bFire, bList, bStyle, bMotion, bQuality].forEach((b, i) => { if (i) { bar.appendChild(document.createTextNode(" ")); } bar.appendChild(b); });
    const status = el("p", null, "b3-status leise");
    status.setAttribute("role", "status");

    const view = el("div", null, "b3-view");
    const canvas = document.createElement("canvas");
    canvas.tabIndex = 0;
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-describedby", "b3-help");
    view.appendChild(canvas);
    const labelLayer = el("div", null, "b3-labels");
    labelLayer.setAttribute("aria-hidden", "true");
    view.appendChild(labelLayer);
    const tip = el("div", null, "b3-tip");
    tip.hidden = true;
    view.appendChild(tip);
    const hint = el("div", null, "b3-hint");
    hint.hidden = true;
    view.appendChild(hint);
    const panel = el("div", null, "b3-panel");
    panel.hidden = true;
    view.appendChild(panel);
    const help = el("p", "", "leise b3-help");
    help.id = "b3-help";
    const announce = el("div", null, "b3-announce");
    announce.setAttribute("aria-live", "polite");
    announce.className = "b3-announce b3-sr";

    const legend = el("div", null, "b3-legend");
    legend.setAttribute("role", "group");
    const LEGEND = [["◆", "legend.rule"], ["■", "legend.topic"], ["▲", "legend.repo"], ["●", "legend.plan"], ["●", "legend.alive"], ["▲", "legend.quiet"], ["■", "legend.old"],
                    ["?", "legend.none"], ["◆ ◇ ○", "legend.evidence"], ["●✕○", "legend.gate"]];
    const legendTexts = LEGEND.map(([symbol, key]) => { const s = el("span"), t = document.createTextNode(""); s.appendChild(el("b", symbol, "b3-sym")); s.appendChild(t); legend.appendChild(s); return [t, key]; });

    const listWrap = el("div", null, "b3-listwrap");
    const listHead = el("p", null, "b3-count");
    listHead.setAttribute("role", "status");
    const table = el("table", null, "b3-table");
    const thead = el("thead");
    const hr = el("tr");
    const headCells = ["col.name", "col.kind", "col.topic", "col.state", "col.gates", "col.last"].map((key) => { const th = el("th", ""); th.scope = "col"; hr.appendChild(th); return [th, key]; });
    thead.appendChild(hr);
    const tbody = el("tbody");
    table.appendChild(thead);
    table.appendChild(tbody);
    listWrap.appendChild(listHead);
    listWrap.appendChild(table);

    root.appendChild(bar);
    root.appendChild(status);
    root.appendChild(view);
    root.appendChild(help);
    root.appendChild(announce);
    root.appendChild(legend);
    root.appendChild(listWrap);

    // ---- texts in the language of the page (window.gehirnLang); everything visible goes through tr() ----
    const sortWord = (sort) => tr("sort." + (SORT_WORDS[sort] ? sort : "x"));
    const stateWord = (p) => (p.s === "a" ? tr("state." + statusOf(p).code) : "-");
    const typeWord = (k) => (TEXTS.en["type." + k] ? tr("type." + k) : (types[k] || k));
    function setTexts() {  // all texts that do not depend on a neuron; called at start and when the language changes
      openButton.textContent = tr("open");
      bar.setAttribute("aria-label", tr("bar.label"));
      bReset.textContent = tr("reset"); bReset.setAttribute("aria-label", tr("reset.label"));
      bIn.setAttribute("aria-label", tr("zoomin.label")); bOut.setAttribute("aria-label", tr("zoomout.label"));
      bLines.textContent = tr("alllines");
      bPrivacy.textContent = tr("privacy"); bPrivacy.title = tr("privacy.title");
      bFire.textContent = fireOff ? tr("fire.off") : tr("fire.on"); bFire.title = tr("fire.title");
      bList.textContent = tr("list"); bList.title = tr("list.title");
      bStyle.textContent = tr("style"); bStyle.title = bw ? tr("style.bw") : tr("style.title");
      bMotion.textContent = tr("motion"); bMotion.title = tr("motion.title");
      bQuality.textContent = tr("quality", { q: tr("quality." + qualityChoice) }); bQuality.title = tr("quality.title");
      help.textContent = tr("help");
      legend.setAttribute("aria-label", tr("legend.label"));
      legendTexts.forEach(([node, key]) => { node.textContent = " " + tr(key); });
      table.setAttribute("aria-label", tr("table.label"));
      headCells.forEach(([th, key]) => { th.textContent = tr(key); });
      canvas.setAttribute("aria-label", tr("canvas.label", { n: points.length }));
      hint.textContent = tr("nowebgl");
      nodeIds.forEach((id) => { byId.get(id).n = nodeName(nodeGroups.get(id)); });
      neutral = neutralNames(points, (s) => tr("sort." + s));
      root.setAttribute("data-lang", window.gehirnLang === "de" ? "de" : "en");
    }

    // ---- list rows (one per point, built once, filtered by the `hidden` property) ----
    const rows = new Map();
    function sortKey(p) { return (RING_OF_SORT[p.s] ?? 5) * 1e6 + (index.get(p.id) || 0); }
    points.slice().sort((p, q) => sortKey(p) - sortKey(q)).forEach((p) => {
      const tr = el("tr");
      const nameCell = el("td");
      const open = button("", "b3-rowbtn");
      open.setAttribute("data-id", p.id);
      open.addEventListener("click", () => select(p.id, true));
      nameCell.appendChild(open);
      const kind = el("td"), topic = el("td"), state = el("td"), gates = el("td"), last = el("td");
      [nameCell, kind, topic, state, gates, last].forEach((c) => tr.appendChild(c));
      tbody.appendChild(tr);
      rows.set(p.id, { tr, open, kind, topic, state, gates, last });
    });
    function paintRows() {
      points.forEach((p) => {
        const r = rows.get(p.id), st = statusOf(p), act = activity.get(p.id) || {};
        r.open.textContent = displayName(p, neutral, privacy);
        r.kind.textContent = p.sam ? "Σ " + tr("sammel.kind") : SORT_SHAPES[p.s] + " " + sortWord(p.s);
        r.topic.textContent = privacy ? (areas.indexOf(p.b) >= 0 ? tr("topic.n", { n: areas.indexOf(p.b) + 1 }) : "-") : (areaLabel.get(p.b) || (p.b ? String(p.b) : "-"));
        r.state.textContent = p.sam ? tr("sammel.state", p.sam) : st.symbol + " " + stateWord(p) + (p.s === "a" && p.la != null ? tr("state.ago", { n: p.la }) : "");
        r.gates.textContent = act.gates ? gateSegments(act.gates).map((g) => g.id + (g.form === "full" ? "●" : g.form === "cross" ? "✕" : "○") + g.evidence.symbol).join(" ") : tr("na");
        r.last.textContent = act.lastStep && !privacy ? String(act.lastStep).slice(0, 160) : (act.lastStep ? tr("hiddenprivacy") : tr("na"));
        r.tr.classList.toggle("b3-sel", p.id === selected);
        r.open.setAttribute("aria-current", p.id === selected ? "true" : "false");
      });
    }

    // ---- filters (read from the page: the legend buttons, the topic select, the search field) ----
    function filters() {
      const pressed = (list, attr) => { const b = list.find((x) => x.getAttribute("aria-pressed") === "true"); return b ? b.getAttribute(attr) : ""; };
      return { sort: pressed(legendSorts, "data-sort"), type: pressed(legendTypes, "data-type"), topic: topicSelect ? topicSelect.value : "", text: searchField ? searchField.value : "" };
    }
    let flt = filters();
    function shown(p) { return !hiddenByFold(p, folded, flt.text, flt.type) && passesFilters(p); }
    function passesFilters(p) {  // everything but the fold
      if (flt.topic && p.b !== flt.topic && p.s !== "m") { return false; }
      if (flt.sort && p.s !== flt.sort && p.s !== "m") { return false; }
      if (flt.type && !(typePoints[flt.type] && typePoints[flt.type].has(p.id))) { return false; }
      return matchesText(p, neutral, privacy, flt.text) || p.s === "m";
    }
    function foldedAway(id) { return folded.has(id) && !shown(byId.get(id)); }
    function lineVisible(i) { const l = lines[i]; return (!flt.type || l.k === flt.type) && shown(byId.get(l.a)) && shown(byId.get(l.b)); }

    // ---- three.js ----
    let THREE = null, OrbitControls = null, renderer = null, software = false;
    function softwareRenderer() {  // a renderer without a graphics card (SwiftShader, llvmpipe) pays per pixel: no multisampling there (measured 4x the cost)
      try {
        const gl = document.createElement("canvas").getContext("webgl");
        if (!gl) { return false; }
        const ext = gl.getExtension("WEBGL_debug_renderer_info"), name = String(ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER));
        const lose = gl.getExtension("WEBGL_lose_context");
        if (lose) { lose.loseContext(); }
        return /swiftshader|llvmpipe|softpipe|software/i.test(name);
      } catch (e) { return false; }
    }
    try {
      THREE = await import("./three.module.js");
      ({ OrbitControls } = await import("./OrbitControls.js"));
      software = softwareRenderer();
      renderer = new THREE.WebGLRenderer({ canvas, antialias: !software, alpha: true, powerPreference: "high-performance" });
    } catch (e) {
      THREE = null;
      renderer = null;
    }
    root.setAttribute("data-webgl", renderer ? "1" : "0");
    root.setAttribute("data-software-gl", software ? "1" : "0");
    root.setAttribute("data-points", String(points.length));  // the points of data.json PLUS the collective nodes (data-nodes of them)
    root.setAttribute("data-nodes", String(nodeIds.size));
    if (!renderer) {
      hint.hidden = false;
      canvas.style.display = "none";
    }

    // colours and metrics from the page's variables
    const css = getComputedStyle(document.body);
    const cv = (name, fallback) => (css.getPropertyValue(name).trim() || fallback);
    const bw = document.body.classList.contains("m-bw");
    let chosenStyle = "classic", style = styleFor(chosenStyle, bw), styleScene = () => {}, motionScene = () => {}, qualityScene = () => {};  // the work mode first; styleScene: filled when WebGL is there
    bStyle.disabled = bw;
    function applyStyle() {  // the hologram is the default; black-and-white mode keeps the classic style (styleFor), the privacy view applies in both
      style = styleFor(chosenStyle, bw);
      root.classList.toggle("b3-holo", style === "holo");
      document.body.classList.toggle("b3-holo", style === "holo");  // the glass HUD of the side boards (CSS: only while the 3D view is open)
      root.setAttribute("data-style", style);
      bStyle.setAttribute("aria-pressed", style === "holo" ? "true" : "false");
      styleScene();
    }
    function colorOf(p) {
      const parse = (c) => { const t = document.createElement("canvas").getContext("2d"); t.fillStyle = "#000"; t.fillStyle = c; return new THREE.Color(t.fillStyle); };
      return parse(p);
    }
    const cache = new Map();
    function themeColor(name, fallback) {
      const key = name + fallback;
      if (!cache.has(key)) { cache.set(key, colorOf(cv(name, fallback))); }
      return cache.get(key);
    }
    const AMPEL = { fresh: ["#2ecc71", "--g-fresh"], quiet: ["#f1c40f", "--g-quiet"], old: ["#e74c3c", "--g-old"], none: ["#3498db", "--g-none"] };
    const toneCache = new Map();
    function pointColor(p) {
      if (style === "holo") {
        const act = activity.get(p.id), tone = holoTone(p, act && act.gates);
        if (!toneCache.has(tone)) { toneCache.set(tone, new THREE.Color(HOLO.TONE[tone])); }
        return toneCache.get(tone);
      }
      if (p.s === "a") { const a = AMPEL[statusOf(p).code]; return bw ? themeColor(a[1], "#888888") : themeColor("--no-such", a[0]); }
      return themeColor({ m: "--g-centre", r: "--g-rule", t: "--g-topic", g: "--g-repo", p: "--g-plan" }[p.s] || "--g-fresh", "#c3c2b7");
    }
    function worldSize(p) {
      if (p.s === "m") { return 0.09; }
      if (p.s === "t") { return 0.07; }
      if (p.s === "r" || p.s === "g") { return 0.055; }
      if (p.s === "p") { return 0.03 + Math.min(p.g || 0, 30) * 0.0012; }
      if (p.sam) { return 0.05; }  // a collective node is bigger than a single task
      return 0.022 + Math.min(p.g || 0, 10) * 0.0025 + (p.l === "fresh" ? 0.016 : p.l === "quiet" ? 0.008 : 0);
    }
    const dens = densityFactor(points.length), minPx = 7 * Math.max(0.4, dens);  // a crowd of small points must not become one blob
    const SHAPE = { r: 1, t: 2, g: 3 };
    function shapeOf(p) { return p.s === "a" && p.l === "none" ? 4 : (SHAPE[p.s] || 0); }

    // ---- selection / hover / panel ----
    function neighbourSet(id) { const s = new Set([id]); (neighbours.get(id) || []).forEach((n) => s.add(n.id)); return s; }
    function focusSet() { return selected ? neighbourSet(selected) : hover ? neighbourSet(hover) : null; }
    function say(text) { announce.textContent = text; }

    function select(id, fly) {
      selected = id && byId.has(id) ? id : null;
      if (selected && !shown(byId.get(selected))) { /* a filtered-out neuron cannot be selected from outside */ selected = null; }
      root.setAttribute("data-selected", selected ? (privacy ? neutral.get(selected) : selected) : "");
      paintRows();
      renderPanel();
      if (selected && fly && scene) { frameOn(selected); }
      if (selected) { say(tr("selected", { name: displayName(byId.get(selected), neutral, privacy) })); }
      dirtyAttrs = true;
      requestRender();
      listeners.select.forEach((fn) => { try { fn(selected); } catch (e) { /* a listener must not break the view */ } });
      root.dispatchEvent(new CustomEvent("gehirn3d:select", { detail: { id: selected } }));
    }
    function unfoldFor(id) {  // a link to a folded task opens its node first: `select` refuses what `shown` hides (only when no filter would hide it anyway)
      const q = byId.get(id);
      if (!q || !folded.has(id) || !nodeIds.has(q.sg) || !passesFilters(q)) { return; }
      unfolded.add(q.sg);
      folded = hiddenMembers(points, unfolded, nodeIds);
      refresh();
    }
    function toggleNode(id) {
      if (!nodeIds.has(id)) { return; }
      if (unfolded.has(id)) { unfolded.delete(id); } else { unfolded.add(id); }
      folded = hiddenMembers(points, unfolded, nodeIds);
      say(tr(unfolded.has(id) ? "sammel.opened" : "sammel.closed", { name: displayName(byId.get(id), neutral, privacy) }));
      refresh(); renderPanel();
    }
    api.toggleNode = toggleNode;  // test hook and for a later keyboard shortcut
    function renderPanel() {
      panel.replaceChildren();
      view.classList.toggle("b3-has-panel", !!selected);
      if (!selected) { panel.hidden = true; return; }
      const p = byId.get(selected), st = statusOf(p), act = activity.get(selected) || {};
      panel.hidden = false;
      const close = button("×", "b3-close", tr("panel.close"));
      close.addEventListener("click", () => select(null));
      panel.appendChild(close);
      panel.appendChild(el("h3", displayName(p, neutral, privacy)));
      if (p.sam) {  // a collective node: the working numbers and the fold button; no gates, no file
        panel.appendChild(el("p", "Σ " + tr("sammel.kind") + " · " + tr("sammel.state", p.sam), "leise"));
        const fold = button(tr(unfolded.has(p.id) ? "sammel.fold" : "sammel.unfold", { n: p.sam.n }), "b3-link");
        fold.setAttribute("aria-expanded", unfolded.has(p.id) ? "true" : "false");
        fold.addEventListener("click", () => toggleNode(p.id));
        panel.appendChild(fold);
        panel.appendChild(el("p", tr("sammel.help"), "leise"));
        return;
      }
      panel.appendChild(el("p", SORT_SHAPES[p.s] + " " + sortWord(p.s) + (p.s === "a" ? " · " + st.symbol + " " + stateWord(p) + (p.la != null ? tr("state.ago", { n: p.la }) : "") : ""), "leise"));
      if (!privacy && p.i) { panel.appendChild(el("p", String(p.i).slice(0, 200), "leise")); }
      if (!privacy && p.commit) { panel.appendChild(el("p", tr("panel.commit", { sha: String(p.commit).slice(0, 8) }), "leise")); }
      const gs = gateSegments(act.gates);
      const gp = el("p", null, "b3-gates");
      gs.forEach((g) => { gp.appendChild(el("span", g.id + " " + (g.form === "full" ? "●" : g.form === "cross" ? "✕" : "○") + " " + g.evidence.symbol, "b3-gate b3-gate-" + g.result)); gp.appendChild(document.createTextNode(" ")); });
      panel.appendChild(el("h4", tr("panel.gates")));
      if (act.gates) {
        panel.appendChild(gp);
        const worst = new Set(gs.map((g) => tr("evidence." + g.evidence.code)));
        panel.appendChild(el("p", tr("panel.evidence", { words: Array.from(worst).join(", ") }), "leise"));
      } else {
        panel.appendChild(el("p", tr("panel.nogates"), "leise"));
      }
      if (!privacy && p.d && ID_RE.test(p.id)) {
        const a = el("a", tr("panel.readfile"));
        a.href = FILE_URL + p.id;
        panel.appendChild(a);
      }
      const list = neighbours.get(selected) || [];
      panel.appendChild(el("h4", tr("panel.lines", { n: list.length })));
      const ul = el("ul");
      list.slice(0, 12).forEach((n) => {
        const li = el("li"), b = button((n.out ? "→ " : "← ") + displayName(byId.get(n.id), neutral, privacy), "b3-link");
        b.addEventListener("click", () => { unfoldFor(n.id); select(n.id, true); });
        li.appendChild(b);
        li.appendChild(el("span", " · " + typeWord(lines[n.line].k), "leise"));
        ul.appendChild(li);
      });
      if (list.length > 12) { ul.appendChild(el("li", tr("panel.more", { n: list.length - 12 }), "leise")); }
      panel.appendChild(ul);
    }

    // ---- no WebGL: the list alone is the view ----
    let scene = null, camera = null, controls = null, pointsObj = null, lineObj = null, attr = null, dirtyAttrs = true, dirtyLines = true;
    let lineInfo = { lod: false, thinned: false, drawn: 0, total: 0 }, frameOn = () => {}, frameFn = null;
    let frames = 0, rendering = false, lastDrawn = 0, pulses = [], governor = new QualityGovernor(), quality = 0, benchmarking = false, cpuTimes = [], gateSprites = new Map();
    let proj = { vp: null, w: 1, h: 1, items: [], grid: null, scale: 1 };
    const wake = [];
    function requestRender() { if (!renderer || !active) { return; } if (!rendering) { rendering = true; requestAnimationFrame(frameFn); } }

    function sizes() {  // the canvas, not the box: the detail sheet takes its room from the canvas instead of covering the brain
      const w = Math.max(1, Math.round(canvas.clientWidth || view.clientWidth)), h = Math.max(1, Math.round(canvas.clientHeight || view.clientHeight));
      return [w, h];
    }

    if (renderer) {
      if (software) { quality = 1; governor.level = 1; governor.min = 1; }  // start lean; the governor still goes up again after calm frames
      scene = new THREE.Scene();
      const [w0, h0] = sizes();
      camera = new THREE.PerspectiveCamera(42, w0 / h0, 0.05, 40);
      const HOME_DIR = new THREE.Vector3(2.7, 0.8, 0.95).normalize();  // from the right, a little from the front and above: the classic side view (frontal lobe left)
      let userMoved = false;
      const OUTLINE = brainOutline();
      const targetOf = () => (style === "holo" ? HOLO.TARGET : FORM.TARGET);  // the hologram turns around the brain AND its column and platform
      const TARGET = new THREE.Vector3(...targetOf()), BRAIN_CENTRE = new THREE.Vector3(...FORM.TARGET);
      let haloScale = 1, haloRescale = () => {};  // filled with the hologram: on a narrow (portrait) view the ring of the knowledge graph is drawn smaller
      const homePosition = () => {  // the home view; in the hologram the target moves up or down so that brain, column and platform sit in the middle
        const dir = [HOME_DIR.x, HOME_DIR.y, HOME_DIR.z];
        // a wide view centres the whole installation (the brain about 10 % larger than around a fixed point); a narrow one keeps the brain in the middle
        const fit = style !== "holo" ? { target: FORM.TARGET, distance: fitToView(OUTLINE, dir, FORM.TARGET, camera.aspect, camera.fov) }
          : camera.aspect >= 1.2 ? fitCentred(holoOutline(7, haloScale), dir, HOLO.TARGET, camera.aspect, camera.fov)
            : { target: HOLO.TARGET, distance: fitToView(holoOutline(7, haloScale), dir, HOLO.TARGET, camera.aspect, camera.fov) };
        TARGET.set(...fit.target);
        if (controls) { controls.target.copy(TARGET); }
        return HOME_DIR.clone().multiplyScalar(fit.distance).add(TARGET);
      };
      camera.position.copy(homePosition());
      camera.lookAt(0, 0, 0);
      controls = new OrbitControls(camera, canvas);
      controls.enablePan = false;
      controls.minDistance = 1.2;
      controls.maxDistance = 9;
      controls.target.copy(TARGET);
      camera.lookAt(TARGET);
      controls.enableDamping = !still();
      controls.dampingFactor = 0.12;
      controls.rotateSpeed = 0.7;
      controls.addEventListener("change", () => { requestRender(); });
      controls.addEventListener("start", () => { userMoved = true; });
      const mobile = !!(window.matchMedia && window.matchMedia("(pointer: coarse)").matches);
      const ratio = () => pixelCap(window.devicePixelRatio || 1, mobile) * (quality >= 2 ? 0.6 : quality === 1 ? 0.8 : 1);
      let brainLevels = [];  // filled below (fine and coarse meshes); resize() switches between them with the quality level
      function resize() {
        const [w, h] = sizes();
        renderer.setPixelRatio(ratio());
        renderer.setSize(w, h, false);
        const before = fitDistance(camera.aspect), dist = camera.position.distanceTo(controls.target);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        haloRescale(camera.aspect < 0.9 ? 0.82 : 1);
        showBrainLevel();
        if (!userMoved) { camera.position.copy(homePosition()); camera.lookAt(controls.target); controls.update(); }  // an untouched view keeps the whole brain in frame
        else if (Math.abs(before - fitDistance(camera.aspect)) > 1e-9) {  // the frame changed (detail sheet, rotation of the phone): keep the zoom relative to it
          const off = camera.position.clone().sub(controls.target);
          off.setLength(Math.min(controls.maxDistance, Math.max(controls.minDistance, dist * fitDistance(camera.aspect) / before)));
          camera.position.copy(controls.target).add(off);
          controls.update();
        }
        requestRender();
      }
      if (window.ResizeObserver) { const ro = new ResizeObserver(resize); ro.observe(view); ro.observe(canvas); }
      window.addEventListener("resize", resize);
      renderer.setClearColor(0x000000, 0);

      // the brain: two hemispheres with furrows, cerebellum, brainstem (procedural, PART 1). Drawn twice: the far side faint, then the near side.
      const ink = themeColor("--t", "#d8d4ca");
      const ground = themeColor("--f", "#1f1e1c");
      const darkGround = 0.2126 * ground.r + 0.7152 * ground.g + 0.0722 * ground.b < 0.45;
      const tissue = bw ? ink.clone() : ink.clone().lerp(new THREE.Color(darkGround ? "#f5c4bb" : "#7a4a52"), 0.45);
      function shellMaterial(side, strength, rim = 1) {
        return new THREE.ShaderMaterial({
          transparent: true, depthWrite: false, side, blending: THREE.NormalBlending,
          uniforms: { uColor: { value: tissue }, uStrength: { value: strength }, uDark: { value: darkGround ? 1 : 0 }, uBack: { value: side === THREE.BackSide ? 1 : 0 }, uRim: { value: rim } },
          vertexShader: SHELL_VS, fragmentShader: SHELL_FS,
        });
      }
      const backMat = shellMaterial(THREE.BackSide, 0.35), frontMat = shellMaterial(THREE.FrontSide, 1.0), solidMat = shellMaterial(THREE.FrontSide, 1.3, 0.35);
      solidMat.depthWrite = true;  // cerebellum and brainstem are drawn FIRST with depth, so the cortex lies over them where it is in front
      function meshGeometry(m) {
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.BufferAttribute(m.pos, 3));
        g.setAttribute("aCav", new THREE.BufferAttribute(m.cav, 1));
        g.setIndex(new THREE.BufferAttribute(m.index, 1));
        g.computeVertexNormals();
        return g;
      }
      brainLevels = [0, 1].map((q) => {
        const group = new THREE.Group();
        [hemisphereMesh(0, q), hemisphereMesh(1, q)].map(meshGeometry).forEach((g) => {  // the cortex: glass, its far side faintly through it
          const back = new THREE.Mesh(g, backMat), front = new THREE.Mesh(g, frontMat);
          back.renderOrder = 0; front.renderOrder = 1; back.userData.back = true;
          group.add(back); group.add(front);
        });
        [cerebellumMesh(q), brainstemMesh(q)].map(meshGeometry).forEach((g) => {  // cerebellum and brainstem denser and near side only (seen through, the folia of both sides crossed like a wire ball)
          const m = new THREE.Mesh(g, solidMat);
          m.renderOrder = -2;
          group.add(m);
        });
        scene.add(group);
        return group;
      });
      let holoLevels = [], holoGroup = null;  // filled below (the hologram); shown instead of the classic brain while style === "holo"
      showBrainLevel();
      function showBrainLevel() {  // quality 0: fine mesh, far side drawn too; >= 1: coarse mesh, near side only (the far side doubled the fill cost)
        const holo = style === "holo";
        brainLevels.forEach((g, q) => { g.visible = !holo && q === Math.min(quality, 1); g.children.forEach((m) => { if (m.userData.back) { m.visible = quality === 0; } }); });
        holoLevels.forEach((g, q) => { g.visible = holo && q === Math.min(quality, 1); g.children.forEach((m) => { if (m.userData.back) { m.visible = quality === 0; } }); });
        if (holoGroup) {
          holoGroup.visible = holo;
          const lean = quality >= 2 || (quality >= 1 && points.length > 300);  // low quality, or a big graph on the lean level: no glow, no particles, no glow beams
          holoGroup.children.forEach((o) => { if (o.userData.deco) { o.visible = !lean; } });
        }
      }

      // neurons: ONE Points object
      const n = points.length;
      const position = new Float32Array(n * 3), colorA = new Float32Array(n * 3), sizeA = new Float32Array(n), shapeA = new Float32Array(n);
      const alphaA = new Float32Array(n), glowA = new Float32Array(n), haloA = new Float32Array(n), baseSize = new Float32Array(n);
      points.forEach((p, i) => {
        const xyz = layout.pos.get(p.id);
        position.set(xyz, i * 3);
        const c = pointColor(p);
        colorA.set([c.r, c.g, c.b], i * 3);
        sizeA[i] = worldSize(p) * (p.s === "a" || p.s === "p" ? dens : 1);
        baseSize[i] = sizeA[i];
        shapeA[i] = shapeOf(p);
      });
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(position, 3));
      attr = {
        aColor: new THREE.BufferAttribute(colorA, 3), aSize: new THREE.BufferAttribute(sizeA, 1), aShape: new THREE.BufferAttribute(shapeA, 1),
        aAlpha: new THREE.BufferAttribute(alphaA, 1).setUsage(THREE.DynamicDrawUsage), aGlow: new THREE.BufferAttribute(glowA, 1).setUsage(THREE.DynamicDrawUsage),
        aHalo: new THREE.BufferAttribute(haloA, 1).setUsage(THREE.DynamicDrawUsage),
      };
      Object.keys(attr).forEach((k) => geo.setAttribute(k, attr[k]));
      const pointMat = new THREE.ShaderMaterial({  // glowing orbs: added light on a dark ground, plain blending on a light one (added light would vanish there)
        transparent: true, depthWrite: false, blending: darkGround ? THREE.AdditiveBlending : THREE.NormalBlending,
        uniforms: { uProj: { value: 600 }, uMinPx: { value: 5 }, uMaxPx: { value: 44 }, uDpr: { value: 1 }, uMid: { value: 3 }, uDark: { value: darkGround ? 1 : 0 }, uHolo: { value: 0 } }, vertexShader: POINT_VS, fragmentShader: POINT_FS,
      });
      pointsObj = new THREE.Points(geo, pointMat);
      pointsObj.frustumCulled = false;
      pointsObj.renderOrder = 3;
      scene.add(pointsObj);

      // ---- the hologram (style "holo", nr75-web3d-h): a brain of light, the brainstem as a bundle of fibres that runs into a light column, turning
      // rings, a lit platform, a glow, and the knowledge graph as a ring around it. Every part ADDS light (additive blending): no sorting and no
      // "porridge" of half-transparent layers (R4), and the far side shines through like in a real hologram.
      const ADD = THREE.AdditiveBlending;
      const holoEdge = new THREE.Color("#c4f5ff");
      function holoMaterial(side, strength, color, wall = 1, innerFade = 1) {
        return new THREE.ShaderMaterial({
          transparent: true, depthWrite: false, side, blending: ADD,
          uniforms: { uColor: { value: new THREE.Color(color) }, uEdge: { value: holoEdge }, uStrength: { value: strength }, uBack: { value: side === THREE.BackSide ? 1 : 0 }, uWall: { value: wall }, uInner: { value: innerFade } },
          vertexShader: HOLO_VS, fragmentShader: HOLO_FS,
        });
      }
      const holoFront = holoMaterial(THREE.FrontSide, 1.0, "#3fcfff"), holoBack = holoMaterial(THREE.BackSide, 0.5, "#2a9fff");
      const holoCereb = holoMaterial(THREE.FrontSide, 1.2, "#63c4ff", 0.12, 0), holoStem = holoMaterial(THREE.FrontSide, 0.3, "#7fe0ff", 0.2, 0);
      holoGroup = new THREE.Group();
      scene.add(holoGroup);
      holoLevels = brainLevels.map((classic) => {  // the same geometry as the classic brain (children: hemisphere 0 back/front, 1 back/front, cerebellum, brainstem)
        const group = new THREE.Group(), kids = classic.children;
        [kids[0].geometry, kids[2].geometry].forEach((g) => {
          const back = new THREE.Mesh(g, holoBack), front = new THREE.Mesh(g, holoFront);
          back.userData.back = true;
          group.add(back); group.add(front);
        });
        group.add(new THREE.Mesh(kids[4].geometry, holoCereb));
        group.add(new THREE.Mesh(kids[5].geometry, holoStem));
        holoGroup.add(group);
        return group;
      });
      // a fine grid of light points on the cortex and the cerebellum (every second vertex of the coarse meshes); furrows stay darker
      const dotPos = [], dotCav = [];
      [0, 2].forEach((c) => {  // the hemispheres only: on the cerebellum the grid rows read as a wire ball
        const g = brainLevels[1].children[c].geometry, P = g.attributes.position.array, K = g.attributes.aCav.array;
        for (let i = 0; i < K.length; i += 3) {
          const j1 = ((i * 0.6180339887) % 1) - 0.5, j2 = ((i * 0.7548776662) % 1) - 0.5, j3 = ((i * 0.5698402910) % 1) - 0.5;  // fixed jitter: no regular screen
          dotPos.push(P[i * 3] + 0.022 * j1, P[i * 3 + 1] + 0.022 * j2, P[i * 3 + 2] + 0.022 * j3); dotCav.push(K[i]);
        }
      });
      const C = HOLO.COLUMN, PL = HOLO.PLATFORM;
      for (let k = 0; k < 90; k++) {  // sparks of light inside the column (fixed places, golden angle)
        const a = k * 2.399963229728653, r = C.R * 2.2 * Math.sqrt(((k * 0.618034) % 1));
        dotPos.push(r * Math.cos(a), PL.Y + (C.TOP - PL.Y) * ((k + 0.5) / 90), C.Z + r * Math.sin(a)); dotCav.push(0);
      }
      const dotGeo = new THREE.BufferGeometry();
      dotGeo.setAttribute("position", new THREE.Float32BufferAttribute(dotPos, 3));
      dotGeo.setAttribute("aCav", new THREE.Float32BufferAttribute(dotCav, 1));
      const dotMat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, blending: ADD, uniforms: { uColor: { value: new THREE.Color("#9aecff") }, uDpr: { value: 1 }, uMid: { value: 3 } },
        vertexShader: DOT_VS, fragmentShader: DOT_FS });
      const dots = new THREE.Points(dotGeo, dotMat);
      dots.frustumCulled = false;
      dots.userData.deco = true;
      holoGroup.add(dots);
      // the brainstem: a bundle of light fibres (PART 1 bundleFibres), every fifth one warm, brighter towards the column
      const bPos = [], bCol = [];
      bundleFibres().forEach((f, k) => {
        const c = new THREE.Color(k % 3 === 1 ? HOLO.TONE.fire : "#86e8ff"), n = f.length / 3;
        for (let i = 0; i < n - 1; i++) {
          bPos.push(f[i * 3], f[i * 3 + 1], f[i * 3 + 2], f[i * 3 + 3], f[i * 3 + 4], f[i * 3 + 5]);
          bCol.push(c.r, c.g, c.b, 0.16 + 0.5 * (i / (n - 1)), c.r, c.g, c.b, 0.16 + 0.5 * ((i + 1) / (n - 1)));
        }
      });
      const bGeo = new THREE.BufferGeometry();
      bGeo.setAttribute("position", new THREE.Float32BufferAttribute(bPos, 3));
      bGeo.setAttribute("color", new THREE.Float32BufferAttribute(bCol, 4));
      const bundle = new THREE.LineSegments(bGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: ADD }));
      bundle.frustumCulled = false;
      holoGroup.add(bundle);
      // the light column under the brainstem (core + glow) and a faint beam above the brain
      function beam(r, y0, y1, color, strength, fadeTop, deco = false) {
        const g = new THREE.CylinderGeometry(r, r, y1 - y0, 24, 1, true);
        g.translate(0, (y0 + y1) / 2, C.Z);
        const m = new THREE.Mesh(g, new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: ADD,
          uniforms: { uColor: { value: new THREE.Color(color) }, uStrength: { value: strength }, uY0: { value: y0 }, uY1: { value: y1 }, uFadeTop: { value: fadeTop } },
          vertexShader: BEAM_VS, fragmentShader: SHELL_FS }));
        m.frustumCulled = false;
        m.userData.deco = deco;
        holoGroup.add(m);
      }
      beam(C.R, PL.Y, C.TOP + 0.03, "#e2f9ff", 1.0, 0);
      beam(C.R * 3.2, PL.Y, C.TOP + 0.05, "#2fb6ff", 0.32, 0, true);
      beam(C.R * 0.6, C.TOP, 0.75, "#7fdcff", 0.1, 0);  // the column runs on through the brain, faint inside it
      beam(C.R * 0.8, 0.72, C.BEAM, "#9fe6ff", 0.38, 1);
      beam(C.R * 2.6, 0.72, C.BEAM, "#2fb6ff", 0.2, 1, true);
      // the platform: concentric rings of light with ticks on the rim, brightest at the foot of the column
      const platGeo = new THREE.CircleGeometry(PL.R, 96);
      platGeo.rotateX(-Math.PI / 2);
      platGeo.translate(0, PL.Y, C.Z);
      const plat = new THREE.Mesh(platGeo, new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: ADD,
        uniforms: { uColor: { value: new THREE.Color("#2fbfff") }, uHot: { value: new THREE.Color("#e6fbff") }, uR: { value: PL.R }, uCentre: { value: new THREE.Vector2(0, C.Z) } },
        vertexShader: PLAT_VS, fragmentShader: PLAT_FS }));
      plat.frustumCulled = false;
      holoGroup.add(plat);
      // rings of light that turn slowly (only while frames are drawn anyway; PART 1 ringTurn)
      const ringObjs = HOLO.RINGS.map(([r, y, speed], k) => {
        const w = 0.007 + 0.004 * k, g = new THREE.RingGeometry(r - w, r + w, 160, 1);
        g.rotateX(-Math.PI / 2);
        const mesh = new THREE.Mesh(g, new THREE.ShaderMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: ADD,
          uniforms: { uColor: { value: new THREE.Color(k === 3 ? "#4fc8ff" : "#a6f0ff") }, uSeg: { value: [14, 20, 30, 44][k] }, uAlpha: { value: [0.85, 0.7, 0.55, 0.38][k] } },
          vertexShader: RING_VS, fragmentShader: RING_FS }));
        mesh.position.set(0, y, k === 3 ? 0 : C.Z);
        mesh.frustumCulled = false;
        holoGroup.add(mesh);
        return { mesh, speed };
      });
      // glow without a post-processing pass: soft additive sprites behind the brain, on the platform and where the bundle enters the column
      const glowCanvas = document.createElement("canvas");
      glowCanvas.width = glowCanvas.height = 128;
      const gctx = glowCanvas.getContext("2d"), grad = gctx.createRadialGradient(64, 64, 0, 64, 64, 64);
      [[0, 1], [0.22, 0.5], [0.55, 0.12], [1, 0]].forEach(([at, a]) => grad.addColorStop(at, "rgba(255,255,255," + a + ")"));
      gctx.fillStyle = grad;
      gctx.fillRect(0, 0, 128, 128);
      const glowTex = new THREE.CanvasTexture(glowCanvas);
      [[0, -0.04, 0, 2.4, "#1b86d0", 0.24], [0, -0.12, -0.05, 1.05, "#ffd2a0", 0.22], [0, -0.1, -0.05, 0.5, "#fff1dc", 0.25], [0, PL.Y + 0.02, C.Z, 1.3, "#33c4ff", 0.5], [0, C.TOP, C.Z, 0.42, "#d4f7ff", 0.55]].forEach(([x, y, z, s, color, opacity]) => {
        const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color: new THREE.Color(color), transparent: true, opacity, depthWrite: false, depthTest: false, blending: ADD }));
        sp.position.set(x, y, z);
        sp.scale.set(s, s, 1);
        sp.renderOrder = -5;
        sp.userData.deco = true;
        holoGroup.add(sp);
      });
      // the knowledge graph around the brain (PART 1 haloNodes / haloPlace / haloLinks): topics, repos and rules on a tilted ring, fine lines to their neurons
      const halo = haloNodes(points, areas), haloXYZ = halo.map((_h, i) => haloPlace(i, halo.length)), SIL = brainOutline(13);
      const haloLinkIds = halo.map((h) => haloLinks(h, points, lines));
      const hn = halo.length, hPos = new Float32Array(hn * 3), hCol = new Float32Array(hn * 3), hSize = new Float32Array(hn), hShape = new Float32Array(hn);
      const hAlpha = new Float32Array(hn).fill(0.95), hZero = new Float32Array(hn);
      halo.forEach((h, i) => {
        const c = new THREE.Color(HOLO.TONE[h.kind]);
        hPos.set(haloXYZ[i], i * 3); hCol.set([c.r, c.g, c.b], i * 3);
        hSize[i] = h.kind === "t" ? 0.075 : 0.06;
        hShape[i] = SHAPE[h.kind];
      });
      const hGeo = new THREE.BufferGeometry();
      hGeo.setAttribute("position", new THREE.BufferAttribute(hPos, 3));
      [["aColor", hCol, 3], ["aSize", hSize, 1], ["aShape", hShape, 1], ["aAlpha", hAlpha, 1], ["aGlow", hZero, 1], ["aHalo", hZero, 1]].forEach(([k, a, s]) => hGeo.setAttribute(k, new THREE.BufferAttribute(a, s)));
      const haloPts = new THREE.Points(hGeo, pointMat);
      haloPts.frustumCulled = false;
      haloPts.renderOrder = 3;
      holoGroup.add(haloPts);
      const orbitPts = [];
      for (let i = 0; i <= 128; i++) { const a = (2 * Math.PI * i) / 128; orbitPts.push(HOLO.HALO.RX * Math.cos(a), HOLO.HALO.Y + HOLO.HALO.TILT * Math.sin(a), HOLO.HALO.RZ * Math.sin(a)); }
      const orbitGeo = new THREE.BufferGeometry();
      orbitGeo.setAttribute("position", new THREE.Float32BufferAttribute(orbitPts, 3));
      const orbitLine = new THREE.Line(orbitGeo, new THREE.LineBasicMaterial({ color: new THREE.Color("#3cc6ff"), transparent: true, opacity: 0.55, depthWrite: false, blending: ADD }));
      orbitLine.frustumCulled = false;
      holoGroup.add(orbitLine);
      haloRescale = (sc) => {  // the ring of the knowledge graph at `sc` of its size (x and z): on a portrait view it would leave the frame
        if (sc === haloScale) { return; }
        haloScale = sc;
        halo.forEach((_h, i) => { const q = haloPlace(i, halo.length); haloXYZ[i] = [q[0] * sc, q[1], q[2] * sc]; hPos.set(haloXYZ[i], i * 3); });
        hGeo.attributes.position.needsUpdate = true;
        const op = orbitGeo.attributes.position.array;
        for (let i = 0; i < op.length; i += 3) { const a = (2 * Math.PI * (i / 3)) / 128; op[i] = HOLO.HALO.RX * sc * Math.cos(a); op[i + 2] = HOLO.HALO.RZ * sc * Math.sin(a); }
        orbitGeo.attributes.position.needsUpdate = true;
        dirtyLines = true;
      };
      const HL = Math.max(1, hn * HOLO.HALO.LINKS * 2), hlPos = new Float32Array(HL * 3), hlCol = new Float32Array(HL * 4);
      const hlGeo = new THREE.BufferGeometry();
      hlGeo.setAttribute("position", new THREE.BufferAttribute(hlPos, 3).setUsage(THREE.DynamicDrawUsage));
      hlGeo.setAttribute("color", new THREE.BufferAttribute(hlCol, 4).setUsage(THREE.DynamicDrawUsage));
      hlGeo.setDrawRange(0, 0);
      const haloLinkObj = new THREE.LineSegments(hlGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: ADD }));
      haloLinkObj.frustumCulled = false;
      holoGroup.add(haloLinkObj);
      const linkCool = new THREE.Color(HOLO.TONE.calm), linkWarm = new THREE.Color(HOLO.TONE.fire);
      function rebuildHaloLinks(focus) {  // only to neurons the filter shows; the ones of the selection or hover light up
        let v = 0;
        halo.forEach((_h, i) => {
          haloLinkIds[i].forEach((id) => {
            const p = byId.get(id);
            if (!p || !shown(p)) { return; }
            const to = layout.pos.get(id), lit = focus && focus.has(id), c = p.s === "a" && p.l === "fresh" ? linkWarm : linkCool;
            const a0 = focus ? (lit ? 0.75 : 0.03) : 0.42, a1 = focus ? (lit ? 0.55 : 0.02) : 0.12;
            hlPos.set(haloXYZ[i], v * 3); hlCol.set([c.r, c.g, c.b, a0], v * 4); v++;
            hlPos.set(to, v * 3); hlCol.set([c.r, c.g, c.b, a1], v * 4); v++;
          });
        });
        hlGeo.setDrawRange(0, v);
        hlGeo.attributes.position.needsUpdate = true;
        hlGeo.attributes.color.needsUpdate = true;
      }
      function recolor() {  // the colours of the neurons follow the style (and in the hologram the gates: a failed gate is red); live tasks glow larger there
        const holo = style === "holo";
        points.forEach((p, i) => {
          const c = pointColor(p); colorA[i * 3] = c.r; colorA[i * 3 + 1] = c.g; colorA[i * 3 + 2] = c.b;
          sizeA[i] = baseSize[i] * (holo && p.s === "a" && p.l === "fresh" && points.length <= 300 ? 1.6 : 1);  // a crowd of live tasks stays small (fill cost)
        });
        attr.aColor.needsUpdate = true; attr.aSize.needsUpdate = true;
        pointMat.uniforms.uHolo.value = holo ? 1 : 0;
      }

      // lines: ONE LineSegments buffer of arcs (fibre tracts bend into the brain), rebuilt when the filter, the focus or the LOD changes
      const ARC_FINE = 10, ARC_COARSE = 4, MAXV = LOD.MAX_LINES * 2 * ARC_COARSE;
      const lPos = new Float32Array(MAXV * 3), lCol = new Float32Array(MAXV * 4);
      const lGeo = new THREE.BufferGeometry();
      lGeo.setAttribute("position", new THREE.BufferAttribute(lPos, 3).setUsage(THREE.DynamicDrawUsage));
      lGeo.setAttribute("color", new THREE.BufferAttribute(lCol, 4).setUsage(THREE.DynamicDrawUsage));
      lineObj = new THREE.LineSegments(lGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: darkGround ? THREE.AdditiveBlending : THREE.NormalBlending }));
      lineObj.frustumCulled = false;
      lineObj.renderOrder = 2;
      scene.add(lineObj);
      const typeColor = (k) => themeColor("--g-k-" + k, "#a8a499");
      const arcCache = new Map();
      function arcOf(li, seg) {  // the arc of line li with `seg` segments (cached: the places never move)
        const key = li * 16 + seg;
        if (!arcCache.has(key)) { arcCache.set(key, arcPoints(layout.pos.get(lines[li].a), layout.pos.get(lines[li].b), seg)); }
        return arcCache.get(key);
      }
      let fillWarm = () => {};  // the hologram's warm glow along the lines of live tasks (filled where the spark material exists)
      function rebuildLines() {
        const focus = focusSet();
        const touch = new Set();
        if (focus) { (neighbours.get(selected || hover) || []).forEach((nb) => touch.add(nb.line)); }
        const sel = selectLines(lines, { visible: lineVisible, focus: touch, allLines });
        const seg = sel.indices.length <= LOD.LINES_ABOVE ? ARC_FINE : ARC_COARSE;
        let v = 0;
        const holo = style === "holo", warm = (id) => { const q = byId.get(id); return q.s === "a" && q.l === "fresh"; };
        sel.indices.forEach((li) => {
          const l = lines[li], c = holo ? (warm(l.a) || warm(l.b) ? linkWarm : linkCool) : typeColor(l.k), arc = arcOf(li, seg);
          const bright = touch.has(li), dim = focus && !bright;
          const alpha = bright ? 0.9 : dim ? 0.02 : holo ? (c === linkWarm ? 0.6 : sel.lod ? 0.1 : 0.12) : (sel.lod ? 0.18 : 0.11);
          for (let k = 0; k < seg; k++) {
            lPos[v * 3] = arc[k * 3]; lPos[v * 3 + 1] = arc[k * 3 + 1]; lPos[v * 3 + 2] = arc[k * 3 + 2]; lCol.set([c.r, c.g, c.b, alpha], v * 4); v++;
            lPos[v * 3] = arc[k * 3 + 3]; lPos[v * 3 + 1] = arc[k * 3 + 4]; lPos[v * 3 + 2] = arc[k * 3 + 5]; lCol.set([c.r, c.g, c.b, alpha], v * 4); v++;
          }
        });
        lGeo.setDrawRange(0, v);
        lGeo.attributes.position.needsUpdate = true;
        lGeo.attributes.color.needsUpdate = true;
        const drawnLines = sel.indices.length;
        lineInfo = { lod: sel.lod, thinned: sel.thinned || quality > 0, drawn: drawnLines, total: sel.total };
        if (quality > 0 && v > 0) { const keep = Math.floor(drawnLines / (quality === 1 ? 2 : 4)); lGeo.setDrawRange(0, keep * seg * 2); lineInfo.drawn = keep; }
        if (holo) { rebuildHaloLinks(focus); }
        fillWarm(holo ? sel.indices.filter((li) => (warm(lines[li].a) || warm(lines[li].b)) && !(focus && !touch.has(li))) : []);
        dirtyLines = false;
      }
      function paintAttrs() {
        const focus = focusSet();
        points.forEach((p, i) => {
          const vis = shown(p);
          const base = p.s === "a" ? (p.l === "fresh" ? 1 : p.l === "quiet" ? 0.8 : p.l === "old" ? 0.62 : 0.7) : 0.95;
          alphaA[i] = !vis ? 0 : focus && !focus.has(p.id) ? 0.12 : base;
          haloA[i] = p.id === selected ? 2 : ((p.s === "a" && p.l === "fresh" && points.length <= 300) || p.s === "m") ? 1 : 0;
        });
        attr.aAlpha.needsUpdate = true;
        attr.aHalo.needsUpdate = true;
        dirtyAttrs = false;
      }

      // firing: a spark (head + trail) runs along the arc from a neighbour to the neuron, the arc lights up, then the neuron flashes
      const MAX_PULSES = 64, TRAIL = 14, PULSE_SEG = 16, TRAVEL_MS = 1000, FLASH_MS = 700;  // one firing ends within 1.7 s
      const sPos = new Float32Array(MAX_PULSES * TRAIL * 3), sCol = new Float32Array(MAX_PULSES * TRAIL * 3), sSize = new Float32Array(MAX_PULSES * TRAIL);
      const sAlpha = new Float32Array(MAX_PULSES * TRAIL), sGlow = new Float32Array(MAX_PULSES * TRAIL).fill(0.12), sZero = new Float32Array(MAX_PULSES * TRAIL);
      const sGeo = new THREE.BufferGeometry();
      sGeo.setAttribute("position", new THREE.BufferAttribute(sPos, 3).setUsage(THREE.DynamicDrawUsage));
      sGeo.setAttribute("aColor", new THREE.BufferAttribute(sCol, 3).setUsage(THREE.DynamicDrawUsage));
      sGeo.setAttribute("aSize", new THREE.BufferAttribute(sSize, 1).setUsage(THREE.DynamicDrawUsage));
      sGeo.setAttribute("aAlpha", new THREE.BufferAttribute(sAlpha, 1).setUsage(THREE.DynamicDrawUsage));
      sGeo.setAttribute("aGlow", new THREE.BufferAttribute(sGlow, 1).setUsage(THREE.DynamicDrawUsage));
      sGeo.setAttribute("aShape", new THREE.BufferAttribute(sZero, 1));
      sGeo.setAttribute("aHalo", new THREE.BufferAttribute(sZero, 1));
      sGeo.setDrawRange(0, 0);
      const sparkMat = pointMat.clone();  // its own minimum size: the neurons' minimum (7 px) made every spark a thick comet (R4)
      sparkMat.uniforms.uMinPx.value = HOLO.SPARK.MIN_PX;
      const sparkObj = new THREE.Points(sGeo, sparkMat);
      // a line 1 px wide is all WebGL draws, so the lines of live tasks get a row of small warm lights along their arc (only where a task is live)
      const WARM_MAX = 3000, WARM_PER = 3, wPos = new Float32Array(WARM_MAX * 3), wCol = new Float32Array(WARM_MAX * 3), wSize = new Float32Array(WARM_MAX).fill(0.009);
      const wAlpha = new Float32Array(WARM_MAX).fill(0.55), wZero = new Float32Array(WARM_MAX), wGeo = new THREE.BufferGeometry(), amber = new THREE.Color(HOLO.TONE.fire);
      wGeo.setAttribute("position", new THREE.BufferAttribute(wPos, 3).setUsage(THREE.DynamicDrawUsage));
      [["aColor", wCol, 3], ["aSize", wSize, 1], ["aShape", wZero, 1], ["aAlpha", wAlpha, 1], ["aGlow", wZero, 1], ["aHalo", wZero, 1]].forEach(([k, a, s]) => wGeo.setAttribute(k, new THREE.BufferAttribute(a, s)));
      for (let i = 0; i < WARM_MAX; i++) { wCol.set([amber.r, amber.g, amber.b], i * 3); }
      wGeo.setDrawRange(0, 0);
      const warmObj = new THREE.Points(wGeo, sparkMat);
      warmObj.frustumCulled = false;
      warmObj.renderOrder = 4;
      scene.add(warmObj);
      fillWarm = (indices) => {
        let w = 0;
        indices.forEach((li) => {
          const arc = arcOf(li, ARC_FINE);
          for (let k = 0; k < ARC_FINE && w < WARM_MAX; k++) {
            for (let s = 0; s < WARM_PER && w < WARM_MAX; s++) {
              const f = s / WARM_PER;
              wPos[w * 3] = arc[k * 3] + (arc[k * 3 + 3] - arc[k * 3]) * f; wPos[w * 3 + 1] = arc[k * 3 + 1] + (arc[k * 3 + 4] - arc[k * 3 + 1]) * f; wPos[w * 3 + 2] = arc[k * 3 + 2] + (arc[k * 3 + 5] - arc[k * 3 + 2]) * f;
              w++;
            }
          }
        });
        wGeo.setDrawRange(0, w);
        wGeo.attributes.position.needsUpdate = true;
      };
      sparkObj.frustumCulled = false;
      sparkObj.renderOrder = 5;
      scene.add(sparkObj);
      const pPos = new Float32Array(MAX_PULSES * PULSE_SEG * 2 * 3), pCol = new Float32Array(MAX_PULSES * PULSE_SEG * 2 * 4);
      const pGeo = new THREE.BufferGeometry();
      pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3).setUsage(THREE.DynamicDrawUsage));
      pGeo.setAttribute("color", new THREE.BufferAttribute(pCol, 4).setUsage(THREE.DynamicDrawUsage));
      pGeo.setDrawRange(0, 0);
      const pulseLineObj = new THREE.LineSegments(pGeo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, blending: darkGround ? THREE.AdditiveBlending : THREE.NormalBlending }));
      pulseLineObj.frustumCulled = false;
      pulseLineObj.renderOrder = 4;
      scene.add(pulseLineObj);
      const sparkColor = darkGround ? new THREE.Color("#fff3c4") : new THREE.Color("#c25b00"), pulseColor = sparkColor.clone();
      function along(path, t) {  // point at share t (0..1) of a polyline of PULSE_SEG segments
        const f = Math.min(PULSE_SEG, Math.max(0, t * PULSE_SEG)), k = Math.min(PULSE_SEG - 1, Math.floor(f)), r = f - k;
        return [path[k * 3] + (path[k * 3 + 3] - path[k * 3]) * r, path[k * 3 + 1] + (path[k * 3 + 4] - path[k * 3 + 1]) * r, path[k * 3 + 2] + (path[k * 3 + 5] - path[k * 3 + 2]) * r];
      }

      // gate rings: a sprite per neuron that has gate data (canvas texture, cached by its 6 results)
      const spriteTex = new Map();
      function gateTexture(segs) {
        const key = segs.map((s) => s.form[0] + s.evidence.code[0]).join("");
        if (spriteTex.has(key)) { return spriteTex.get(key); }
        const c = document.createElement("canvas");
        c.width = c.height = 128;
        const g = c.getContext("2d");
        g.lineCap = "butt";
        segs.forEach((s, i) => {
          const a0 = -Math.PI / 2 + i * Math.PI / 3 + 0.07, a1 = a0 + Math.PI / 3 - 0.14;
          g.beginPath(); g.arc(64, 64, 52, a0, a1);
          g.lineWidth = s.form === "empty" ? 5 : 10;
          g.strokeStyle = s.form === "full" ? "#2ecc71" : s.form === "cross" ? "#e74c3c" : "#9a9890";
          g.setLineDash(s.evidence.code === "proven" ? [] : s.evidence.code === "reported" ? [7, 4] : [2, 5]);
          g.stroke();
          if (s.form === "cross") {  // a cross mark in the middle of the segment: the form carries the fail even without colour
            const am = (a0 + a1) / 2, cx = 64 + 52 * Math.cos(am), cy = 64 + 52 * Math.sin(am);
            g.setLineDash([]); g.lineWidth = 3; g.strokeStyle = "#ffffff";
            g.beginPath(); g.moveTo(cx - 5, cy - 5); g.lineTo(cx + 5, cy + 5); g.moveTo(cx + 5, cy - 5); g.lineTo(cx - 5, cy + 5); g.stroke();
          }
        });
        const t = new THREE.CanvasTexture(c);
        spriteTex.set(key, t);
        return t;
      }
      function setGateSprite(id) {
        const act = activity.get(id);
        const old = gateSprites.get(id);
        if (old) { scene.remove(old); old.material.dispose(); gateSprites.delete(id); }
        if (!act || !act.gates) { return; }
        const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: gateTexture(gateSegments(act.gates)), transparent: true, depthWrite: false }));
        const xyz = layout.pos.get(id);
        sp.position.set(xyz[0], xyz[1], xyz[2]);
        sp.scale.setScalar(0.11);
        sp.renderOrder = 4;
        sp.visible = !foldedAway(id);
        scene.add(sp);
        gateSprites.set(id, sp);
      }

      // ---- frame ----
      function projectAll() {
        const [w, h] = sizes();
        camera.updateMatrixWorld();
        const vp = mul4(Array.from(camera.projectionMatrix.elements), Array.from(camera.matrixWorldInverse.elements));
        const scale = h / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2));
        const items = [];
        const eye = camera.position;
        points.forEach((p, i) => {
          if (alphaA[i] === 0) { return; }
          const xyz = layout.pos.get(p.id), q = projectPoint(vp, xyz[0], xyz[1], xyz[2], w, h);
          if (!q.ok) { return; }
          const dist = Math.hypot(xyz[0] - eye.x, xyz[1] - eye.y, xyz[2] - eye.z);
          items.push({ id: p.id, x: q.x, y: q.y, depth: q.depth, r: hitRadius(pointPixels(sizeA[i], dist, scale, minPx)), ok: true });
        });
        proj = { vp, w, h, items, grid: buildPickGrid(items), scale };
        pointMat.uniforms.uProj.value = scale;
        pointMat.uniforms.uMinPx.value = minPx;
        pointMat.uniforms.uDpr.value = renderer.getPixelRatio();
        pointMat.uniforms.uMid.value = camera.position.distanceTo(BRAIN_CENTRE);  // the sizes above are CSS px; gl_PointSize counts device pixels
        ["uProj", "uDpr", "uMid"].forEach((k) => { sparkMat.uniforms[k].value = pointMat.uniforms[k].value; });
        dotMat.uniforms.uDpr.value = pointMat.uniforms.uDpr.value; dotMat.uniforms.uMid.value = pointMat.uniforms.uMid.value;
      }
      const measure = document.createElement("canvas").getContext("2d"), widths = new Map();
      function textWidth(text, cls) {  // label width in px from the computed font (no layout pass per frame)
        const key = cls + "|" + text;
        if (!widths.has(key)) {
          const probe = el("span", "", cls);
          labelLayer.appendChild(probe);
          const st = getComputedStyle(probe);
          measure.font = st.fontWeight + " " + st.fontSize + " " + st.fontFamily;
          const spacing = parseFloat(st.letterSpacing) || 0, upper = st.textTransform === "uppercase";
          probe.remove();
          widths.set(key, Math.ceil(measure.measureText(upper ? text.toUpperCase() : text).width + spacing * text.length) + 8);
        }
        return widths.get(key);
      }
      function drawLabels() {  // names: the selection, the hovered one and the nearest few -- only where they collide with nothing (PART 1 placeLabels)
        labelLayer.replaceChildren();
        const focus = focusSet(), phone = proj.w < 560, cands = [];
        const byItem = new Map(proj.items.map((it) => [it.id, it]));
        const add = (id, prio, forced) => {
          const it = byItem.get(id);
          if (!it || (focus && !focus.has(id) && !forced)) { return; }
          const text = displayName(byId.get(id), neutral, privacy), cls = "b3-label" + (id === selected ? " b3-label-sel" : "");
          cands.push({ id, text, cls, x: it.x, y: it.y, w: textWidth(text, cls), h: 17, prio, forced });
        };
        if (selected) { add(selected, 0, true); }
        if (hover && hover !== selected) { add(hover, 1, true); }
        const holoView = style === "holo";  // the hologram names only tasks and plans inside (topics, repos and rules carry their name on the ring outside)
        const inner = holoView ? proj.items.filter((it) => { const s = byId.get(it.id).s; return s === "a" || s === "p"; }) : proj.items;
        nearestLabels(inner, holoView ? (phone ? 2 : 3) : (phone ? 4 : 6), proj.w, proj.h).forEach((id, k) => { if (id !== selected && id !== hover) { add(id, 10 + k, false); } });
        const haloScreen = style === "holo" ? halo.map((h, i) => ({ h, q: projectPoint(proj.vp, ...haloXYZ[i], proj.w, proj.h) })) : [];
        const focusId = selected || hover;
        if (style === "holo") {  // the knowledge graph: topic names (privacy view: "Topic n"), repo and rule names through the one door displayName
          const sil = [];  // the silhouette of the brain on screen: a name of the knowledge graph is only written beside it, never on it
          for (let k = 0; k < SIL.length; k += 3) { const s = projectPoint(proj.vp, SIL[k], SIL[k + 1], SIL[k + 2], proj.w, proj.h); if (s.ok) { sil.push([s.x, s.y]); } }
          const hull = convexHull2d(sil);
          haloScreen.forEach(({ h, q }, i) => {
            if (!q.ok || insideConvex(hull, q.x, q.y, 6)) { return; }
            if (focus && !(h.id === focusId || haloLinkIds[i].indexOf(focusId) >= 0)) { return; }  // with a selection: only the nodes it belongs to
            const text = h.kind === "t" ? (privacy ? tr("topic.n", { n: areas.indexOf(h.area) + 1 }) : (areaLabel.get(h.area) || String(h.area))) : displayName(byId.get(h.id), neutral, privacy);
            cands.push({ id: "halo:" + h.key, text, cls: "b3-halo", x: q.x, y: q.y, w: textWidth(text, "b3-halo"), h: 15, prio: 40 + i, forced: false });
          });
        }
        if (style !== "holo" && !privacy && !phone && !focus) {  // region names: one per sector, at the centre of its neurons -- only for the sectors on the near side
          const sums = new Map(), eye = camera.position, tDist = eye.distanceTo(TARGET);
          points.forEach((p, i) => {
            if (p.s === "m" || alphaA[i] === 0) { return; }
            const sec = layout.sector.get(p.id), xyz = layout.pos.get(p.id), it = projectPoint(proj.vp, ...xyz, proj.w, proj.h);
            if (!it.ok) { return; }
            const sm = sums.get(sec) || { x: 0, y: 0, n: 0, d: 0 };
            sm.x += it.x; sm.y += it.y; sm.n += 1; sm.d += Math.hypot(xyz[0] - eye.x, xyz[1] - eye.y, xyz[2] - eye.z);
            sums.set(sec, sm);
          });
          sums.forEach((sm, sec) => {
            if (sm.d / sm.n > tDist - 0.15) { return; }  // a lobe on the far side would put "occipital" next to "frontal"
            const area = areas[sec], text = tr("region", { lobe: tr("lobe." + Math.floor(sec / 2)), side: tr("side." + (sec % 2)) }) + (area !== undefined ? " · " + (areaLabel.get(area) || area) : "");
            cands.push({ id: "region:" + sec, text, cls: "b3-region", x: sm.x / sm.n, y: sm.y / sm.n, w: textWidth(text, "b3-region"), h: 15, prio: 100 + sec, forced: false });
          });
        }
        const byId2 = new Map(cands.map((c) => [c.id, c]));
        const orbs = proj.items.map((it) => ({ id: it.id, x: it.x, y: it.y, r: Math.max(5, it.r - 8) }));  // the drawn orb, not the bigger tap area
        haloScreen.forEach(({ h, q }) => { if (q.ok) { orbs.push({ id: "halo:" + h.key, x: q.x, y: q.y, r: 6 }); } });
        placeLabels(cands, proj.w, proj.h, style === "holo" ? (phone ? 5 : 14) : (phone ? 4 : 10), 10, orbs).forEach((b) => {
          const c = byId2.get(b.id), lab = el("span", c.text, c.cls);
          lab.style.left = Math.round(b.x) + "px";
          lab.style.top = Math.round(b.y) + "px";
          labelLayer.appendChild(lab);
        });
      }
      let lastFrameAt = 0, lastRingAt = 0, glowActive = false, pulsesShown = false;
      function updatePulses(now) {
        glowActive = false;
        if (!pulses.length && !pulsesShown) { return; }
        glowA.fill(0);
        let sp = 0, pv = 0;
        pulses = pulses.filter((pl) => {
          const age = now - pl.t0;
          if (age >= pl.ms) { return false; }
          const i = index.get(pl.id);
          if (pl.still) {  // reduced motion: the arc and the neuron light up and stay still; no animation frames (one at the start, one at the end)
            glowA[i] = Math.max(glowA[i], 0.9);
          } else {
            glowActive = true;
            const travel = pl.path ? TRAVEL_MS : 0, head = travel ? Math.min(1, age / travel) : 1;
            if (age >= travel) { glowA[i] = Math.max(glowA[i], 1 - (age - travel) / FLASH_MS); }
            if (pl.src !== undefined && age < travel) { glowA[pl.src] = Math.max(glowA[pl.src], 0.5 * (1 - age / travel)); }
            if (pl.path && age < travel + 120) {
              for (let k = 0; k < TRAIL && sp < MAX_PULSES * TRAIL; k++) {
                const t = head - k * 0.03;
                if (t < 0) { break; }
                const q = along(pl.path, t);
                sPos.set(q, sp * 3); sCol.set([sparkColor.r, sparkColor.g, sparkColor.b], sp * 3);
                sSize[sp] = (style === "holo" ? HOLO.SPARK.HOLO : HOLO.SPARK.CLASSIC) * (k === 0 ? 3.2 : 1 - k * 0.05);  // a bright head, a thin fading tail
                sGlow[sp] = k === 0 ? 1 : 0.12; sAlpha[sp] = (1 - k / TRAIL) * (age < travel ? 1 : 1 - (age - travel) / 120);
                sp++;
              }
            }
          }
          if (pl.path) {  // the arc of the pulse: bright while the spark runs, fading with the flash
            const fade = pl.still ? 0.75 : Math.max(0, 1 - age / pl.ms) * 0.95;
            for (let k = 0; k < PULSE_SEG && pv < MAX_PULSES * PULSE_SEG * 2; k++) {
              const lit = pl.still ? 1 : Math.max(0, Math.min(1, ((age / TRAVEL_MS) - k / PULSE_SEG) * 4));
              for (const e of [k, k + 1]) {
                pPos[pv * 3] = pl.path[e * 3]; pPos[pv * 3 + 1] = pl.path[e * 3 + 1]; pPos[pv * 3 + 2] = pl.path[e * 3 + 2];
                pCol.set([pulseColor.r, pulseColor.g, pulseColor.b, fade * lit], pv * 4); pv++;
              }
            }
          }
          return true;
        });
        pulsesShown = pulses.length > 0;
        sGeo.setDrawRange(0, sp); pGeo.setDrawRange(0, pv);
        ["position", "aColor", "aSize", "aAlpha", "aGlow"].forEach((k) => { sGeo.attributes[k].needsUpdate = true; });
        pGeo.attributes.position.needsUpdate = true; pGeo.attributes.color.needsUpdate = true;
        attr.aGlow.needsUpdate = true;
      }
      function frame(now) {
        rendering = false;
        if (!active || document.hidden) { return; }  // a hidden tab draws nothing; visibilitychange asks for one frame when it is shown again
        const t0 = performance.now();
        const moved = controls.update();
        if (dirtyAttrs) { paintAttrs(); }
        if (dirtyLines) { rebuildLines(); statusLine(); }
        updatePulses(now);
        if (style === "holo") { const dt = lastRingAt ? now - lastRingAt : 0, still2 = still(); ringObjs.forEach((r) => { r.mesh.rotation.y = ringTurn(r.mesh.rotation.y, dt, r.speed, still2); }); }
        lastRingAt = now;
        projectAll();
        renderer.render(scene, camera);
        drawLabels();
        const cpu = performance.now() - t0;
        if (benchmarking) { cpuTimes.push(cpu); }
        frames += 1;
        root.setAttribute("data-frames", String(frames));
        root.setAttribute("data-lines-drawn", String(lineInfo.drawn));
        root.setAttribute("data-lod", lineInfo.lod ? "1" : "0");
        root.setAttribute("data-quality", String(quality));
        root.setAttribute("data-shown", String(points.filter(shown).length));
        if (lastFrameAt && (moved || benchmarking)) {
          const lvl = governor.push(now - lastFrameAt);
          if (lvl !== quality && !benchmarking) { quality = lvl; dirtyLines = true; resize(); }
        }
        lastFrameAt = now;
        if (moved || glowActive || benchmarking) { requestRender(); } else { lastFrameAt = 0; }
      }

      frameFn = frame;
      motionScene = () => { controls.enableDamping = !still(); requestRender(); };
      const softMin = software ? 1 : 0;
      qualityScene = () => {  // auto: the governor decides (a software renderer starts lean); a fixed choice pins it
        const fixed = qualityLevel(qualityChoice);
        if (fixed === null) { governor.min = softMin; governor.max = 2; } else { governor.min = governor.max = fixed; governor.level = fixed; quality = fixed; }
        dirtyLines = true; resize();
      };
      styleScene = () => {  // switch everything the style changes: brain, colours, blending, camera target (an untouched view is framed anew)
        const holo = style === "holo", add = holo || darkGround;
        [pointMat, sparkMat].forEach((m) => { m.blending = add ? THREE.AdditiveBlending : THREE.NormalBlending; m.uniforms.uDark.value = add ? 1 : 0; });
        [lineObj.material, pulseLineObj.material].forEach((m) => { m.blending = add ? THREE.AdditiveBlending : THREE.NormalBlending; });
        sparkColor.set(holo ? "#ffb15c" : darkGround ? "#fff3c4" : "#c25b00");
        pulseColor.set(holo ? HOLO.TONE.fire : sparkColor);
        recolor();
        showBrainLevel();
        TARGET.set(...targetOf());
        controls.target.copy(TARGET);
        if (!userMoved) { camera.position.copy(homePosition()); }
        camera.lookAt(TARGET);
        controls.update();
        dirtyLines = true; dirtyAttrs = true;
        requestRender();
      };

      // ---- pointer: hover (30 Hz), tap = select ----
      let lastMove = 0, down = null;
      canvas.addEventListener("pointermove", (e) => {
        const t = performance.now();
        if (t - lastMove < 33 || (e.buttons && e.pointerType === "mouse")) { return; }
        lastMove = t;
        const r = canvas.getBoundingClientRect();
        const id = proj.grid ? pickAt(proj.grid, e.clientX - r.left, e.clientY - r.top) : null;
        if (id !== hover) {
          hover = id;
          dirtyAttrs = true; dirtyLines = true;
          canvas.style.cursor = id ? "pointer" : "";
          if (id) { tip.textContent = tr("tip", { name: displayName(byId.get(id), neutral, privacy), sort: sortWord(byId.get(id).s), state: stateWord(byId.get(id)) }); tip.hidden = false; }
          else { tip.hidden = true; }
          requestRender();
        }
        if (id) { tip.style.left = Math.min(e.clientX - r.left + 12, r.width - 200) + "px"; tip.style.top = Math.max(e.clientY - r.top - 30, 4) + "px"; }
      });
      canvas.addEventListener("pointerleave", () => { if (hover) { hover = null; tip.hidden = true; dirtyAttrs = true; dirtyLines = true; requestRender(); } });
      canvas.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY, t: performance.now() }; });
      canvas.addEventListener("pointerup", (e) => {
        if (!down) { return; }
        const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y), dt = performance.now() - down.t;
        down = null;
        if (moved > 6 || dt > 700) { return; }
        const r = canvas.getBoundingClientRect();
        projectAll();
        const id = pickAt(proj.grid, e.clientX - r.left, e.clientY - r.top);
        if (id) { select(id === selected ? null : id); } else if (selected) { select(null); }
        dirtyAttrs = true; dirtyLines = true;
        requestRender();
      });

      // ---- keyboard ----
      const spherical = new THREE.Spherical(), offset = new THREE.Vector3();
      function orbit(dAz, dPol) {
        userMoved = true;
        offset.copy(camera.position).sub(controls.target);
        spherical.setFromVector3(offset);
        spherical.theta += dAz;
        spherical.phi = Math.min(Math.PI - 0.05, Math.max(0.05, spherical.phi + dPol));
        offset.setFromSpherical(spherical);
        camera.position.copy(controls.target).add(offset);
        camera.lookAt(controls.target);
        controls.update();
        requestRender();
      }
      function zoomBy(f) {
        userMoved = true;
        offset.copy(camera.position).sub(controls.target);
        const len = Math.min(controls.maxDistance, Math.max(controls.minDistance, offset.length() * f));
        offset.setLength(len);
        camera.position.copy(controls.target).add(offset);
        controls.update();
        requestRender();
      }
      function resetView() {
        // the damping leaves a tiny rest of the last drag in the controls; drain it first so that the reset gives exactly the first picture
        const damping = controls.enableDamping;
        controls.enableDamping = false;
        controls.update();
        userMoved = false;
        camera.position.copy(homePosition());
        controls.target.copy(TARGET);
        camera.lookAt(controls.target);
        controls.update();
        controls.enableDamping = damping;
        ringObjs.forEach((r) => { r.mesh.rotation.y = 0; });
        requestRender();
      }
      frameOn = (id) => {  // turn the brain so the neuron faces the camera (no animation: a jump, which is also the reduced-motion form)
        const xyz = layout.pos.get(id);
        offset.copy(camera.position).sub(controls.target);
        const len = Math.min(offset.length(), 3.4);
        const dir = new THREE.Vector3(xyz[0], xyz[1], xyz[2]);
        if (dir.length() < 0.05) { return; }
        dir.normalize().multiplyScalar(len);
        camera.position.copy(controls.target).add(dir);
        camera.lookAt(controls.target);
        controls.update();
      };
      canvas.addEventListener("keydown", (e) => {
        const step = e.shiftKey ? 0.35 : 0.12;
        const k = e.key;
        if (k === "ArrowLeft") { orbit(-step, 0); } else if (k === "ArrowRight") { orbit(step, 0); } else if (k === "ArrowUp") { orbit(0, -step); } else if (k === "ArrowDown") { orbit(0, step); }
        else if (k === "+" || k === "=") { zoomBy(0.85); } else if (k === "-" || k === "_") { zoomBy(1.18); } else if (k === "0" || k === "Home") { resetView(); }
        else if (k === "Escape") { select(null); } else { return; }
        e.preventDefault();
      });
      bReset.addEventListener("click", resetView);
      bIn.addEventListener("click", () => zoomBy(0.85));
      bOut.addEventListener("click", () => zoomBy(1.18));

      api.__resume = () => { resize(); dirtyAttrs = true; dirtyLines = true; requestRender(); };
      api.__pause = () => { rendering = false; };
      api.setActivity = (id, act) => {
        if (!byId.has(id) || !act || typeof act !== "object") { return; }
        activity.set(id, { gates: Array.isArray(act.gates) ? act.gates.slice(0, 6) : undefined, lastStep: typeof act.lastStep === "string" ? act.lastStep : undefined });
        setGateSprite(id);
        if (style === "holo") { recolor(); }
        paintRows();
        if (id === selected) { renderPanel(); }
        requestRender();
      };
      const limiter = new PulseLimiter(3, 1000), pulseTurn = new Map();
      api.pulse = (id, opts) => {  // one firing: a spark runs from a neighbour (opts.from, else the next neighbour in turn) to the neuron; at most 3 per second
        if (fireOff || !index.has(id) || foldedAway(id)) { return false; }  // a folded task has no place in the picture to fire in
        const t0 = performance.now();
        if (!limiter.allow(t0)) { return false; }
        const o = opts || {};
        const near = (neighbours.get(id) || []).filter((nb) => shown(byId.get(nb.id)));
        let from = near.find((nb) => nb.id === o.from);
        if (!from && near.length) { const turn = pulseTurn.get(id) || 0; from = near[turn % near.length]; pulseTurn.set(id, turn + 1); }
        const path = from ? arcPoints(layout.pos.get(from.id), layout.pos.get(id), PULSE_SEG) : null;
        pulses = pulses.filter((pl) => pl.id !== id);
        if (pulses.length >= MAX_PULSES) { pulses.shift(); }
        const calm = still();
        pulses.push({ id, src: from ? index.get(from.id) : undefined, path, t0, ms: calm ? 1500 : (path ? TRAVEL_MS : 0) + FLASH_MS, still: calm });
        requestRender();
        if (calm) { setTimeout(requestRender, 1560); }
        return true;
      };
      api.benchmark = (ms) => new Promise((resolve) => {
        const intervals = [];
        cpuTimes = [];
        benchmarking = true;
        let last = 0;
        const t0 = performance.now();
        const saveQ = quality;
        function tick(now) {
          if (last) { intervals.push(now - last); }
          last = now;
          offset.copy(camera.position).sub(controls.target);
          spherical.setFromVector3(offset);
          spherical.theta += 0.012;
          offset.setFromSpherical(spherical);
          camera.position.copy(controls.target).add(offset);
          camera.lookAt(controls.target);
          dirtyLines = true;
          requestRender();
          if (now - t0 < ms) { requestAnimationFrame(tick); return; }
          benchmarking = false; quality = saveQ;
          resolve({ frames: intervals.length, intervalP50: percentile(intervals, 0.5), intervalP95: percentile(intervals, 0.95), cpuP50: percentile(cpuTimes, 0.5), cpuP95: percentile(cpuTimes, 0.95), points: points.length, lines: lineInfo.drawn });
        }
        requestAnimationFrame(tick);
      });
      // test hooks (read-only): the pixels of the canvas and the state of the camera
      api.lockQuality = (level) => { governor.max = level; governor.level = Math.min(governor.level, level); quality = governor.level; dirtyLines = true; resize(); };  // test hook: a slow software renderer must not change the picture
      api.pixelStats = () => {
        renderer.render(scene, camera);  // the drawing buffer is not preserved, so it is read in the same task as the render
        const gl = renderer.getContext(), w = gl.drawingBufferWidth, h = gl.drawingBufferHeight, px = new Uint8Array(w * h * 4);
        gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
        let lit = 0, hash = 2166136261;
        const sig = [];
        for (let i = 3; i < px.length; i += 16) { if (px[i] > 16) { lit += 1; } }
        for (let gy = 0; gy < 32; gy++) {
          for (let gx = 0; gx < 32; gx++) {
            const o = ((Math.floor((gy + 0.5) * h / 32)) * w + Math.floor((gx + 0.5) * w / 32)) * 4;
            hash = Math.imul(hash ^ px[o], 16777619); hash = Math.imul(hash ^ px[o + 1], 16777619); hash = Math.imul(hash ^ px[o + 2], 16777619); hash = Math.imul(hash ^ px[o + 3], 16777619);
            sig.push(px[o + 3]);
          }
        }
        return { w, h, lit, hash: hash >>> 0, sig };
      };
      api.sparkInfo = () => ({ n: sGeo.drawRange.count, first: sGeo.drawRange.count ? [sPos[0], sPos[1], sPos[2]].map((v) => Math.round(v * 1e4) / 1e4) : null });
      api.centreOnScreen = () => {  // where the centre of the brain is drawn, as a share of the canvas (0.5, 0.5 = middle)
        projectAll();
        const q = projectPoint(proj.vp, FORM.TARGET[0], FORM.TARGET[1], FORM.TARGET[2], proj.w, proj.h);
        return q.ok ? { fx: Math.round((q.x / proj.w) * 1000) / 1000, fy: Math.round((q.y / proj.h) * 1000) / 1000 } : null;
      };
      api.shaderInfo = () => { const progs = renderer.info.programs || []; return { programs: progs.length, failed: progs.filter((pr) => pr.diagnostics && pr.diagnostics.runnable === false).length }; };  // a shader that does not link draws nothing and throws nothing
      api.cameraInfo = () => ({ distance: camera.position.distanceTo(controls.target), x: camera.position.x, y: camera.position.y, z: camera.position.z, damping: controls.enableDamping, quality, frames });
      api.glInfo = () => { const gl = renderer.getContext(), ext = gl.getExtension("WEBGL_debug_renderer_info"); return { version: gl.getParameter(gl.VERSION), renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : "n/a" }; };
      api.screenOf = (id) => { projectAll(); const it = proj.items.find((x) => x.id === id); return it ? { x: it.x, y: it.y, r: it.r } : null; };
      api.rotate = (dAz, dPol) => orbit(dAz, dPol || 0);
      api.zoom = (f) => zoomBy(f);
    }

    // ---- controls that do not need WebGL ----
    api.select = (id) => select(id, true);
    api.setPrivacy = (on) => {
      privacy = !!on;
      tip.textContent = ""; tip.hidden = true; hover = null;  // a hidden tooltip and the labels of the last frame would still hold real names
      if (privacy) announce.textContent = "";  // the screen-reader live region would still hold the real name of the selection
      labelLayer.replaceChildren();
      bPrivacy.setAttribute("aria-pressed", privacy ? "true" : "false");
      root.setAttribute("data-privacy", privacy ? "1" : "0");
      if (selected) { root.setAttribute("data-selected", privacy ? neutral.get(selected) : selected); }
      neutral = neutralNames(points, (s) => tr("sort." + s));
      paintRows(); renderPanel(); refresh();
    };
    function refresh() {
      flt = filters();
      let hiddenCount = 0;
      points.forEach((p) => { const vis = shown(p); rows.get(p.id).tr.hidden = !vis; if (!vis) { hiddenCount += 1; } });
      listHead.textContent = tr("count", { n: points.length - hiddenCount, total: points.length }) + (hiddenCount ? tr("count.hidden", { h: hiddenCount }) : "");
      root.setAttribute("data-listed", String(points.length - hiddenCount));
      root.setAttribute("data-folded", String(folded.size));
      gateSprites.forEach((sp, id) => { sp.visible = !foldedAway(id); });  // the ring of a task that is not drawn would hang in empty space
      if (selected && !shown(byId.get(selected))) { select(null); }
      dirtyAttrs = true; dirtyLines = true;
      requestRender();
      statusLine();
    }
    // the status line says what the picture leaves out (LOD is explained, never silent)
    function statusLine() {
      const li = lineInfo;
      const foldedLines = lines.filter((l) => folded.has(l.a) || folded.has(l.b)).length;  // the picture leaves out what a fold hides
      status.textContent = tr("status", { n: points.length - folded.size, l: lines.length - foldedLines }) + (folded.size ? tr("status.folded", { h: folded.size }) : "") + (li.lod ? tr("status.lod") : "") + (li.thinned && li.total > LOD.MAX_LINES ? tr("status.thinned", { max: LOD.MAX_LINES }) : "");
    }
    bLines.addEventListener("click", () => { allLines = !allLines; bLines.setAttribute("aria-pressed", allLines ? "true" : "false"); refresh(); });
    bPrivacy.addEventListener("click", () => api.setPrivacy(!privacy));
    bFire.addEventListener("click", () => { fireOff = !fireOff; bFire.setAttribute("aria-pressed", fireOff ? "true" : "false"); bFire.textContent = fireOff ? tr("fire.off") : tr("fire.on"); root.setAttribute("data-fire", fireOff ? "0" : "1"); });
    bStyle.addEventListener("click", () => { if (!bw) { chosenStyle = style === "holo" ? "classic" : "holo"; applyStyle(); } });
    function applyMotion() {
      bMotion.setAttribute("aria-pressed", motionOff ? "true" : "false");
      root.setAttribute("data-reduced", still() ? "1" : "0");
      motionScene();
    }
    bMotion.addEventListener("click", () => { motionOff = !motionOff; applyMotion(); });
    bQuality.addEventListener("click", () => {
      qualityChoice = QUALITY_CHOICES[(QUALITY_CHOICES.indexOf(qualityChoice) + 1) % QUALITY_CHOICES.length];
      bQuality.textContent = tr("quality", { q: tr("quality." + qualityChoice) });
      root.setAttribute("data-quality-choice", qualityChoice);
      qualityScene();
    });
    api.setStyle = (name) => { chosenStyle = name === "classic" ? "classic" : "holo"; applyStyle(); return style; };  // test hook and for a later setting
    api.style = () => style;
    bList.addEventListener("click", () => { showList = !showList; bList.setAttribute("aria-pressed", showList ? "true" : "false"); listWrap.hidden = !showList; });
    // the page's own controls: read their state when they change (gehirn.js sets aria-pressed AFTER our listeners ran, so we watch the attribute)
    if (window.MutationObserver) {
      const mo = new MutationObserver(() => { if (active) { refresh(); } });
      legendSorts.concat(legendTypes).forEach((b) => mo.observe(b, { attributes: true, attributeFilter: ["aria-pressed"] }));
    }
    if (topicSelect) { topicSelect.addEventListener("change", () => { if (active) { refresh(); } }); }
    if (searchField) {
      searchField.addEventListener("input", () => { if (active) { refresh(); } });
      searchField.addEventListener("keydown", (e) => {
        if (!active || e.key !== "Enter") { return; }
        const first = points.find((p) => shown(p) && p.s !== "m" && matchesText(p, neutral, privacy, searchField.value));
        if (first) { e.preventDefault(); select(first.id, true); }
      });
    }
    document.addEventListener("visibilitychange", () => { if (!document.hidden && active) { requestRender(); } });
    setTexts();
    applyStyle();
    window.addEventListener("gehirn:langchange", () => { setTexts(); paintRows(); renderPanel(); refresh(); dirtyAttrs = true; requestRender(); });
    root.setAttribute("data-state", "open");
    applyMotion();
    const motionQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
    if (motionQuery && motionQuery.addEventListener) { motionQuery.addEventListener("change", applyMotion); }  // a change of the system setting during the session
    root.setAttribute("data-fire", "1");
    paintRows();
    refresh();
    if (active && renderer) { api.__resume(); }
    // ---- firing feed: the logic of firing.js (through the engine) on the answers of pulse.json, one poll every FEED_MS while the view is open ----
    const pulseUrl = (box.getAttribute("data-source") || "gehirn/data.json").replace(/[^/]*$/, "pulse.json");
    const feed = engine.firing ? engine.createFeed() : null;
    let polls = 0, fired = 0;
    root.setAttribute("data-feed", feed ? "on" : "off");
    async function pollOnce() {
      if (!feed || !active || document.hidden) { return; }
      try {
        const res = await fetch(pulseUrl, { credentials: "same-origin", cache: "no-store" });
        if (!res.ok) { return; }
        const motionless = reduced();
        const shown = feed.step(await res.json(), performance.now(), { reduced: motionless, firing: !fireOff });
        polls++;
        (motionless ? shown.tints : shown.flashes).forEach((f) => { if (api.pulse(f.id)) { fired++; } });  // reduced motion: still pulses, no flashes
        if (shown.list.length) { say(tr("feed.say", { n: shown.list.length })); }
        root.setAttribute("data-feed-polls", String(polls));
        root.setAttribute("data-feed-fired", String(fired));
      } catch (e) { /* the next poll tries again */ }
    }
    if (feed) { setInterval(pollOnce, FEED_MS); pollOnce(); }
    root.dispatchEvent(new CustomEvent("gehirn3d:ready", { detail: { points: points.length, lines: lines.length, webgl: !!renderer } }));
  }
}

// ---- shaders and styles (fixed text) ----
const POINT_VS = `
attribute vec3 aColor; attribute float aSize; attribute float aShape; attribute float aAlpha; attribute float aGlow; attribute float aHalo;
uniform float uProj; uniform float uMinPx; uniform float uMaxPx; uniform float uDpr; uniform float uMid; uniform float uHolo;
varying vec3 vColor; varying float vShape; varying float vAlpha; varying float vGlow; varying float vHalo; varying float vHolo;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mv;
  float px = clamp(aSize * uProj / max(-mv.z, 0.01), uMinPx, uMaxPx) * (1.0 + 0.5 * aGlow) * (aHalo > 1.5 && uHolo > 0.5 ? 1.4 : 1.0);
  gl_PointSize = px * 3.0 * uDpr;
  float behind = clamp((-mv.z - uMid) / 0.9, 0.0, 1.0);  // neurons beyond the middle of the brain glow fainter: light inside the tissue, not stickers on it
  vHolo = uHolo;  // a varying, not a uniform in both shaders: their float precision differs (highp / mediump) and the program would not link
  vColor = aColor; vShape = aShape; vAlpha = aAlpha * (1.0 - 0.55 * behind * (1.0 - aGlow)); vGlow = aGlow; vHalo = aHalo;
}`;
// a neuron is a lit orb with a soft glow around it (the glow grows while it fires); rule/topic/repo carry their legend shape inside the orb,
// a task without heartbeat is a ring -- the form carries the meaning, not only the colour (B/W mode)
const POINT_FS = `
precision mediump float;
uniform float uDark;
varying vec3 vColor; varying float vShape; varying float vAlpha; varying float vGlow; varying float vHalo; varying float vHolo;
void main() {
  if (vAlpha < 0.01) { discard; }
  vec2 q = (gl_PointCoord * 2.0 - 1.0) * 3.0; q.y = -q.y;
  float r = length(q);
  float act = clamp(vGlow, 0.0, 1.0);
  float body = 1.0 - smoothstep(0.86, 1.04, r);
  if (vShape > 3.5) { body = 1.0 - smoothstep(0.1, 0.22, abs(r - 0.78)); }
  vec2 s = q * 0.96;
  vec3 nrm = vec3(s, sqrt(max(0.0, 1.0 - dot(s, s))));
  float shade = 0.5 + 0.5 * max(dot(nrm, normalize(vec3(-0.45, 0.55, 0.7))), 0.0);
  float spec = pow(max(dot(nrm, normalize(vec3(-0.25, 0.4, 0.88))), 0.0), 22.0);
  float glyph = 0.0;
  if (vShape > 0.5 && vShape < 3.5) {
    float d;
    if (vShape < 1.5) { d = (abs(q.x) + abs(q.y)) - 0.7; }
    else if (vShape < 2.5) { d = max(abs(q.x), abs(q.y)) - 0.5; }
    else { vec2 t = q * 1.55; d = max(max(0.874 * t.x + 0.486 * (t.y - 1.0), -0.874 * t.x + 0.486 * (t.y - 1.0)), -(t.y + 0.8)) / 1.55; }
    glyph = 1.0 - smoothstep(-0.05, 0.06, d);
  }
  vec3 core = vColor * (0.55 + 0.6 * shade) + vec3(spec * 0.7);
  core = mix(core, core * 0.18, glyph * (vHolo > 0.5 ? 0.5 : 0.95));
  core = mix(core, vec3(1.0), act * 0.75);
  float halo = (0.3 + 0.7 * act) * exp(-(r * r) / (1.8 + 2.4 * act)) * (uDark > 0.5 ? 1.0 : 0.55) * (1.0 - smoothstep(2.2, 2.95, r));  // 0 at the sprite edge: no square
  float ringW = vHalo > 1.5 ? 0.16 : 0.1;
  float ring = vHalo > 0.5 ? (1.0 - smoothstep(ringW * 0.5, ringW, abs(r - 1.55))) : 0.0;
  vec3 ringCol = vHalo > 1.5 ? mix(vec3(1.0), vColor, 0.7 * vHolo) : vColor;
  halo *= vHalo > 1.5 && vHolo > 0.5 ? 1.8 : 1.0;
  vec3 glowCol = mix(vColor, vec3(1.0), 0.25 + 0.5 * act);
  float wave = act > 0.01 ? (1.0 - smoothstep(0.0, 0.22, abs(r - (1.15 + 1.7 * (1.0 - act))))) * act : 0.0;  // firing: a ring of light runs outwards
  float a = max(max(max(body, ring * (vHalo > 1.5 ? 1.0 : 0.55)), halo), wave) * vAlpha;
  if (a < 0.015) { discard; }
  vec3 col = mix(glowCol, core, body);
  col = mix(col, ringCol, ring * (1.0 - body));
  col = mix(col, vec3(1.0, 0.97, 0.85), wave * (1.0 - body));
  gl_FragColor = vec4(col, a);
}`;
// the tissue, lit per vertex (a software renderer pays per pixel, so the pixel shader only writes the colour): light from the upper left of the
// viewer, furrows darker and thinner, a Fresnel rim (the silhouette glows, the face stays clear glass)
const SHELL_VS = `
attribute float aCav;
uniform vec3 uColor; uniform float uStrength; uniform float uDark; uniform float uBack; uniform float uRim;
varying vec4 vRGBA;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vec3 n = normalize(normalMatrix * normal) * (uBack > 0.5 ? -1.0 : 1.0);
  vec3 v = normalize(-mv.xyz);
  float ndv = abs(dot(n, v));
  float rim = 1.0 - ndv;
  float fres = rim * rim * sqrt(rim);
  vec3 l = vec3(-0.4682, 0.7803, 0.5722);
  float dif = max(dot(n, l), 0.0);
  float spec = pow(max(dot(n, normalize(l + v)), 0.0), 28.0);
  float cav = smoothstep(0.12, 0.8, aCav);
  float rimLit = fres * (1.0 - 0.8 * cav) * uRim;
  vec3 col = uColor * (0.5 + 0.75 * dif) * (1.0 - 0.72 * cav) + vec3(spec * 0.4) + uDark * rimLit * 1.1 * vec3(0.7, 0.86, 1.0);
  float a = ((0.04 + 0.18 * dif) * (1.0 - 0.6 * cav) + 0.75 * rimLit + spec * 0.22) * uStrength;
  vRGBA = vec4(col, clamp(a, 0.0, 0.8));
  gl_Position = projectionMatrix * mv;
}`;
const SHELL_FS = `
precision mediump float;
varying vec4 vRGBA;
void main() { gl_FragColor = vRGBA; }`;
// the hologram (nr75-web3d-h). Light only: every shader writes colour and a SMALL alpha, the blending adds it up, so the page's dark glass shows
// through. Work per vertex where possible (a software renderer pays per pixel).
// HOLO: the cortex as light -- a Fresnel rim, the walls of the furrows as contour lines of the relief, the crowns faintly lit, dezent scanlines.
const HOLO_VS = `
attribute float aCav;
uniform vec3 uColor; uniform vec3 uEdge; uniform float uStrength; uniform float uBack; uniform float uWall; uniform float uInner;
varying vec4 vRGBA;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vec3 n = normalize(normalMatrix * normal) * (uBack > 0.5 ? -1.0 : 1.0);
  float ndv = abs(dot(n, normalize(-mv.xyz)));
  float rim = 1.0 - ndv;
  float fres = rim * rim;
  float cav = smoothstep(0.1, 0.85, aCav);
  float wall = smoothstep(0.16, 0.4, aCav) * (1.0 - smoothstep(0.55, 0.92, aCav)) * uWall;
  float inner = uInner * (1.0 - smoothstep(0.03, 0.16, abs(position.x)));  // the faces in the cleft: seen edge-on they would glow as a wall
  float a = (0.03 + 0.62 * fres * (1.0 - 0.6 * cav) + 0.1 * wall + 0.04 * (1.0 - cav)) * uStrength * (1.0 - 0.88 * inner);
  vRGBA = vec4(uColor * (0.6 + 0.7 * fres) + uEdge * wall * 0.5, clamp(a, 0.0, 1.0));
  gl_Position = projectionMatrix * mv;
}`;
const HOLO_FS = `
precision mediump float;
varying vec4 vRGBA;
void main() { gl_FragColor = vec4(vRGBA.rgb, vRGBA.a * (0.8 + 0.2 * step(0.5, fract(gl_FragCoord.y * 0.25)))); }`;
// DOT: the grid of light points on the cortex (and the sparks inside the column)
const DOT_VS = `
attribute float aCav;
uniform vec3 uColor; uniform float uDpr; uniform float uMid;
varying vec4 vRGBA;
void main() {
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = 2.0 * uDpr;
  float behind = clamp((-mv.z - uMid) / 0.9, 0.0, 1.0);
  vRGBA = vec4(uColor, (0.45 - 0.35 * smoothstep(0.15, 0.8, aCav)) * (1.0 - 0.55 * behind));
}`;
const DOT_FS = `
precision mediump float;
varying vec4 vRGBA;
void main() { vec2 q = gl_PointCoord * 2.0 - 1.0; float d = dot(q, q); if (d > 1.0) { discard; } gl_FragColor = vec4(vRGBA.rgb, vRGBA.a * (1.0 - d)); }`;
// BEAM: a cylinder of light, bright along its axis (inverse Fresnel), optionally fading towards its top
const BEAM_VS = `
uniform vec3 uColor; uniform float uStrength; uniform float uY0; uniform float uY1; uniform float uFadeTop;
varying vec4 vRGBA;
void main() {
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vec4 mv = viewMatrix * wp;
  float ndv = abs(dot(normalize(normalMatrix * normal), normalize(-mv.xyz)));
  float t = clamp((wp.y - uY0) / (uY1 - uY0), 0.0, 1.0);
  vRGBA = vec4(uColor, pow(ndv, 2.5) * uStrength * mix(1.0, 1.0 - t, uFadeTop));
  gl_Position = projectionMatrix * mv;
}`;
// PLAT: the platform -- rings, ticks on the rim, a hot centre (the pattern needs the pixel shader; the disc covers few pixels)
const PLAT_VS = `
uniform float uR; uniform vec2 uCentre;
varying vec2 vP;
void main() { vec4 wp = modelMatrix * vec4(position, 1.0); vP = (wp.xz - uCentre) / uR; gl_Position = projectionMatrix * viewMatrix * wp; }`;
const PLAT_FS = `
precision mediump float;
uniform vec3 uColor; uniform vec3 uHot;
varying vec2 vP;
float band(float r, float at, float w) { return 1.0 - smoothstep(0.0, w, abs(r - at)); }
void main() {
  float r = length(vP);
  float b = band(r, 0.985, 0.012) + 0.8 * band(r, 0.86, 0.01) + 0.55 * band(r, 0.62, 0.02) + 0.5 * band(r, 0.38, 0.012) + 0.4 * band(r, 0.2, 0.01);
  float ang = atan(vP.y, vP.x);
  float ticks = step(0.89, r) * step(r, 0.95) * step(0.55, fract(ang * 11.459156));
  float core = pow(max(0.0, 1.0 - r / 0.42), 2.0);
  float a = clamp(0.5 * b + 0.35 * ticks + 0.6 * core + 0.06 * (1.0 - r), 0.0, 1.0);
  gl_FragColor = vec4(mix(uColor, uHot, core), a);
}`;
// RING: a thin dashed ring of light with three longer gaps (so the eye sees it turn)
const RING_VS = `
varying vec2 vP;
void main() { vP = position.xz; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const RING_FS = `
precision mediump float;
uniform vec3 uColor; uniform float uSeg; uniform float uAlpha;
varying vec2 vP;
void main() {
  float ang = atan(vP.y, vP.x) / 6.2831853 + 0.5;
  float f = fract(ang * uSeg);
  gl_FragColor = vec4(uColor, uAlpha * step(0.18, f) * (1.0 - step(0.86, f)) * step(0.07, fract(ang * 3.0)));
}`;
const STYLE = `
body.b3-on #gh-names,body.b3-on #gh-turn,body.b3-on #gh-turn-auto,body.b3-on #gh-flow,body.b3-on #gh-hits{display:none!important}
.gh-3d{display:flex;flex-direction:column;gap:8px;min-width:0}
.gh-3d[hidden]{display:none}
.b3-bar{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.b3-bar button{width:auto;min-height:44px;margin:0;padding:6px 12px;font-size:.9rem;background:var(--p);color:var(--t);border-color:var(--r);font-weight:600}
.b3-bar button.b3-small{min-width:44px;padding:6px 8px}
.b3-bar button[aria-pressed=true]{background:var(--a);border-color:var(--a);color:var(--at)}
.b3-status{margin:0;font-size:.82rem}
.b3-view{position:relative;height:58vh;min-height:340px;background:var(--f);border:var(--bw) solid var(--r);border-radius:var(--rad,6px);overflow:hidden;touch-action:none}
@media(min-width:1100px){.b3-view{height:calc(100vh - 330px);min-height:460px}}
.b3-view canvas{position:absolute;left:0;top:0;width:100%;height:100%;display:block;touch-action:none;outline-offset:-3px}
.b3-view.b3-has-panel canvas{height:54%}
.b3-view.b3-has-panel .b3-labels{bottom:46%}
.b3-view canvas:focus-visible{outline:3px solid var(--a)}
.b3-labels{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.b3-label,.b3-region{position:absolute;white-space:nowrap;font-size:.74rem;line-height:17px;padding:0 4px;color:var(--t);text-shadow:0 0 3px var(--f),0 0 3px var(--f),0 0 3px var(--f)}
.b3-label{background:color-mix(in srgb,var(--f) 62%,transparent);border-radius:4px}
.b3-region{opacity:.6;font-size:.66rem;line-height:15px;letter-spacing:.06em;text-transform:uppercase}
.b3-label-sel{font-weight:700}
.b3-tip{position:absolute;pointer-events:none;background:var(--p);color:var(--t);border:var(--bw) solid var(--r);border-radius:6px;padding:4px 8px;font-size:.8rem;max-width:300px;overflow-wrap:anywhere;z-index:5}
.b3-hint{position:absolute;left:12px;right:12px;top:12px;background:var(--p);border:var(--bw) solid var(--r);border-radius:6px;padding:8px 12px;font-size:.9rem;z-index:4}
.b3-panel{position:absolute;left:0;right:0;bottom:0;height:46%;overflow:auto;background:var(--p);color:var(--t);border-top:var(--bw) solid var(--r);border-radius:14px 14px 0 0;padding:14px 14px 10px;z-index:6;font-size:.85rem;box-shadow:0 -6px 18px rgba(0,0,0,.25)}
.b3-panel::before{content:"";position:absolute;left:50%;top:5px;width:40px;height:4px;margin-left:-20px;border-radius:2px;background:var(--r)}
@media(min-width:700px){.b3-view.b3-has-panel canvas{height:100%;width:calc(100% - 336px)}.b3-view.b3-has-panel .b3-labels{bottom:0;right:336px}
.b3-panel{left:auto;bottom:8px;top:8px;right:8px;width:320px;height:auto;border:var(--bw) solid var(--r);border-radius:var(--rad,6px);padding:8px 12px;box-shadow:none}.b3-panel::before{display:none}}
.b3-panel h3{margin:0 0 4px;font-size:1rem}
.b3-panel h4{margin:8px 0 4px;font-size:.78rem;text-transform:uppercase;letter-spacing:.03em}
.b3-panel ul{margin:4px 0 0;padding-left:18px}
.b3-panel .b3-close{float:right;width:auto;min-height:36px;margin:0 0 4px 8px;padding:0 12px;background:var(--f);color:var(--t);border-color:var(--r)}
.b3-panel .b3-link{all:unset;cursor:pointer;text-decoration:underline}
.b3-gate{display:inline-block;padding:1px 6px;border:1px solid var(--r);border-radius:4px;font-variant-numeric:tabular-nums}
.b3-gate-pass{border-color:#2ecc71}.b3-gate-fail{border-color:#e74c3c}
.b3-help{margin:0;font-size:.8rem}
.b3-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.b3-legend{display:flex;flex-wrap:wrap;gap:4px 14px;font-size:.78rem;color:var(--l)}
.b3-sym{display:inline-block;min-width:1.2em;text-align:center;color:var(--t)}
.b3-count{margin:0;font-size:.82rem}
.b3-listwrap{max-height:340px;overflow:auto;border:var(--bw) solid var(--r);border-radius:var(--rad,6px);padding:4px 8px}
.b3-table{width:100%;border-collapse:collapse;font-size:.82rem}
.b3-table th,.b3-table td{text-align:left;padding:3px 8px 3px 0;border-top:1px solid var(--r);vertical-align:top;overflow-wrap:break-word}
.b3-table thead th{position:sticky;top:0;background:var(--p);border-top:0}
.b3-table .b3-rowbtn{all:unset;cursor:pointer;text-decoration:underline;color:var(--t);min-height:24px;display:inline-block}
.b3-table .b3-rowbtn:focus-visible{outline:3px solid var(--a)}
.b3-table tr.b3-sel td{background:var(--p);font-weight:700}
.b3-table tr[hidden]{display:none}
body.b3-on.b3-holo{--neural-bg:#050910;--neural-surface:#0c1725;--neural-text:#e8f3fb;--neural-muted:#9cb3c9;--neural-cyan:#5bdcff;--neural-blue:#318dff;--neural-amber:#ffb15c;--neural-danger:#ff6775}
.gh-3d.b3-holo .b3-view{background:radial-gradient(ellipse at 50% 40%,#0c2c44 0%,#071a2b 42%,var(--neural-bg) 100%);border-color:rgba(95,217,255,.5);box-shadow:inset 0 0 40px rgba(0,150,255,.12)}
.gh-3d.b3-holo .b3-label{background:none;color:#e6fbff;border:0;text-shadow:0 0 4px #000,0 0 8px rgba(40,180,255,.9),0 0 2px #000}
.gh-3d.b3-holo .b3-label-sel{color:var(--neural-amber)}
body.b3-on.b3-holo{background:radial-gradient(ellipse at 50% 28%,#0b2236 0%,#06111e 55%,var(--neural-bg) 100%) fixed;color:var(--neural-text)}
body.b3-on.b3-holo .gh-controls button,body.b3-on.b3-holo .gh-controls select,body.b3-on.b3-holo .gh-controls input,.gh-3d.b3-holo .b3-bar button{background:rgba(8,26,40,.82);color:#cdefff;border:1px solid rgba(95,217,255,.4)}
body.b3-on.b3-holo .gh-controls button[aria-pressed=true],.gh-3d.b3-holo .b3-bar button[aria-pressed=true]{background:rgba(64,200,255,.2);border-color:#5fd9ff;color:#f0fdff;box-shadow:0 0 10px rgba(64,200,255,.35)}
body.b3-on.b3-holo .modi a,body.b3-on.b3-holo .modi b{border-color:rgba(95,217,255,.35)}
body.b3-on.b3-holo .leise,body.b3-on.b3-holo .b3-legend{color:var(--neural-muted)}
@media(min-width:1100px){.gh-3d.b3-holo .b3-view{height:max(440px,calc(100vh - 385px))}}
.gh-3d.b3-holo .b3-halo{position:absolute;white-space:nowrap;font-size:.62rem;line-height:15px;padding:0 4px;letter-spacing:.14em;text-transform:uppercase;color:#8fe6ff;text-shadow:0 0 3px #000,0 0 3px #000,0 0 8px rgba(60,200,255,.7)}
.gh-3d.b3-holo .b3-panel,.gh-3d.b3-holo .b3-tip,body.b3-on.b3-holo .gh-board,body.b3-on.b3-holo section.ww{background:linear-gradient(160deg,rgba(12,36,54,.86),rgba(4,13,23,.9));color:#d8f5ff;border:1px solid rgba(95,217,255,.45);box-shadow:inset 0 0 0 1px rgba(95,217,255,.06),0 0 18px rgba(0,170,255,.12)}
body.b3-on.b3-holo .gh-board,body.b3-on.b3-holo section.ww{position:relative;border-radius:3px}
body.b3-on.b3-holo .gh-board::before,body.b3-on.b3-holo .gh-board::after{content:"";position:absolute;width:12px;height:12px;pointer-events:none}
body.b3-on.b3-holo .gh-board::before{left:-1px;top:-1px;border-left:2px solid #6fe3ff;border-top:2px solid #6fe3ff}
body.b3-on.b3-holo .gh-board::after{right:-1px;bottom:-1px;border-right:2px solid #6fe3ff;border-bottom:2px solid #6fe3ff}
body.b3-on.b3-holo .gh-board h2,.gh-3d.b3-holo .b3-panel h4{color:#7fe6ff;text-transform:uppercase;letter-spacing:.16em;font-size:.8rem;text-shadow:0 0 6px rgba(60,200,255,.6)}
body.b3-on.b3-holo .gh-board .leise,.gh-3d.b3-holo .b3-panel .leise{color:#8fb8c8}
body.b3-on.b3-holo .gh-board li{border-color:rgba(95,217,255,.18)}
.gh-3d.b3-holo .b3-listwrap{background:rgba(4,14,24,.6);border-color:rgba(95,217,255,.35)}
.gh-3d.b3-holo .b3-table thead th{background:#06192a;color:#7fe6ff;letter-spacing:.08em}
.gh-3d.b3-holo .b3-panel::before{background:#5fd9ff}
.gh-3d.b3-holo .b3-panel .b3-close{background:rgba(8,26,40,.9);color:#cdefff;border-color:rgba(95,217,255,.4)}
@media(max-width:700px){.b3-table th:nth-child(n+5),.b3-table td:nth-child(n+5){display:none}.b3-view{height:46vh;min-height:300px}.b3-view.b3-has-panel{height:72vh}}
`;

// started last: the constants above (shaders, STYLE) must exist before boot() reads them
const PAGE_ROOT = typeof document !== "undefined" && document.getElementById ? document.getElementById("gh-graph") : null;
if (PAGE_ROOT) { boot(PAGE_ROOT); }

// SPDX-License-Identifier: AGPL-3.0-or-later
// core-bridge.js -- connects the Rust core (gehirn-core.wasm) to the 3D view, with the JavaScript versions as the fallback.
//
// WHAT: (1) `loadCoreVerified` fetches the wasm file, checks its sha256 against the pin BEFORE compiling it, loads it through the vendored shell
//   (gehirn-core.js) and runs a known-answer self-test; any failure gives `{core: null, state: "js", reason}`. (2) `createEngine(core, js)` returns one
//   object with `layoutAll` and the firing functions: each call goes to the core when there is one and falls back to the JavaScript version when the
//   core is missing or throws -- the answers are the same (tests/test_w3d_core_bridge.py proves it on random inputs). (3) `createFeed(engine)` keeps the
//   previous answer of /gehirn/pulse.json and the flash times between two polls.
// WHY SO: the core is an OPTIMISATION and a second implementation of the contract, never a requirement: the page must work exactly the same when the
//   browser refuses WebAssembly (the page policy without 'wasm-unsafe-eval', an old browser), when the file is not the pinned one, or when the core
//   fails at run time. The pin is checked here in the page as well as by the server (boards.py), so a file swapped on the way is refused twice.
//   Pure functions with injected `fetchBytes` / `importShell` so node can drive every failure; no DOM, no clock, no random.
// USAGE:  const r = await loadCoreVerified({ fetchBytes, importShell, expectedSha: CORE_WASM_SHA256 });   // never rejects
//         const engine = createEngine(r.core, { layoutAll: jsLayoutAll, firing: jsFiringModule });
//         engine.layoutAll(points, areas) -> { pos: Map id -> [x, y, z], sector: Map id -> 0..7 }       (same shape as brain3d.js layoutAll)
// PITFALLS: (1) CORE_WASM_SHA256 must equal the sha256 of gehirn-core.wasm, of boards.CORE_WASM_SHA256 and of the line in SHA256SUMS (a test checks all
//   four). (2) `state` / `reason` are for data-* attributes and tests, never shown as text. (3) The core is called through JSON: use it for the once-per-load
//   layout and the once-per-poll firing, not for per-frame maths.
export const CORE_WASM_URL = "gehirn/gehirn-core.wasm";
export const CORE_WASM_SHA256 = "8ebf92bd5daab76350ba089090a75b13596027f952057d7a3acc77d49818d091";
export const CORE_WASM_MAX_BYTES = 1024 * 1024;
export const LOAD_TIMEOUT_MS = 4000;
export const SELFTEST_INPUT = "abc";
export const SELFTEST_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";

// ---- sha256 over bytes (the page cannot rely on crypto.subtle: it exists only in secure contexts, and the check must not depend on the network setup) ----
const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe,
  0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
  0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

/** Lower-case hex sha256 of a Uint8Array (what Python's hashlib.sha256(...).hexdigest() gives). */
export function sha256Bytes(data) {
  const n = data.length;
  const total = ((n + 9 + 63) >> 6) << 6;
  const buf = new Uint8Array(total);
  buf.set(data);
  buf[n] = 0x80;
  const view = new DataView(buf.buffer);
  view.setUint32(total - 8, Math.floor(n / 0x20000000), false);  // bit length, high word
  view.setUint32(total - 4, (n << 3) >>> 0, false);
  const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const w = new Uint32Array(64);
  const rotr = (x, k) => (x >>> k) | (x << (32 - k));
  for (let off = 0; off < total; off += 64) {
    for (let i = 0; i < 16; i++) { w[i] = view.getUint32(off + 4 * i, false); }
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
    for (let i = 0; i < 64; i++) {
      const t1 = (hh + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
      const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      hh = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
  }
  return Array.from(h, (v) => (v >>> 0).toString(16).padStart(8, "0")).join("");
}

function withTimeout(promise, ms, what) {
  let timer;
  const limit = new Promise((_resolve, reject) => { timer = setTimeout(() => reject(Object.assign(new Error(what + " timed out"), { gehirn: "timeout" })), ms); });
  return Promise.race([promise, limit]).finally(() => clearTimeout(timer));
}

/** Fetch -> check the pin -> load -> self-test. Never rejects. state "wasm" with `core`, or state "js" with a reason:
 *  fetch | size | hash | import | compile (CompileError / LinkError: e.g. the page policy lacks 'wasm-unsafe-eval') | selftest | timeout. */
export async function loadCoreVerified(opts) {
  const o = opts || {};
  const ms = o.timeoutMs || LOAD_TIMEOUT_MS;
  const expected = o.expectedSha || CORE_WASM_SHA256;
  const fail = (reason, e) => ({ core: null, state: "js", reason, detail: e && e.message ? String(e.message).slice(0, 160) : "" });
  let bytes;
  try { bytes = await withTimeout(Promise.resolve().then(o.fetchBytes), ms, "fetch"); } catch (e) { return fail(e && e.gehirn === "timeout" ? "timeout" : "fetch", e); }
  if (!(bytes instanceof Uint8Array) || bytes.length === 0 || bytes.length > (o.maxBytes || CORE_WASM_MAX_BYTES)) { return fail("size"); }
  if (sha256Bytes(bytes) !== expected) { return fail("hash"); }  // before anything is compiled
  let shell;
  try { shell = await withTimeout(Promise.resolve().then(o.importShell), ms, "import"); } catch (e) { return fail(e && e.gehirn === "timeout" ? "timeout" : "import", e); }
  let core;
  try { core = await withTimeout(Promise.resolve().then(() => shell.loadCore(bytes)), ms, "compile"); } catch (e) { return fail(e && e.gehirn === "timeout" ? "timeout" : "compile", e); }
  try {
    if (core.sha256(SELFTEST_INPUT) !== SELFTEST_SHA256) { return fail("selftest"); }
  } catch (e) { return fail("selftest", e); }
  return { core, state: "wasm", reason: "", detail: "" };
}

/** Browser helper: fetch the pinned file as bytes from the same origin (credentials, no cache tricks). */
export async function fetchBytesSameOrigin(url) {
  const res = await fetch(url, { credentials: "same-origin", cache: "no-store" });
  if (!res.ok) { throw new Error("HTTP " + res.status); }
  return new Uint8Array(await res.arrayBuffer());
}

const FIRING_FUNCTIONS = ["spikesFrom", "limit", "present", "decay", "halo", "activePulses", "needsFrame"];

/** One object for the view. `core` may be null. `js` = { layoutAll(points, areas), firing: the module static/firing.js (may be missing) }.
 *  Every call tries the core first and, if it throws, runs the JavaScript version and counts a fallback. */
export function createEngine(core, js) {
  const engine = { state: core ? "wasm" : "js", fallbacks: 0, lastError: "", firing: !!(js && js.firing) || !!core };
  function route(name, viaCore, viaJs) {
    engine[name] = (...args) => {
      if (core) {
        try { return viaCore(...args); } catch (e) { engine.fallbacks++; engine.lastError = String(e && e.message).slice(0, 120); }
      }
      if (!viaJs) { throw new Error(name + " is not available"); }
      return viaJs(...args);
    };
  }
  route("layoutAll", (points, areas) => {
    const placed = core.layoutAll(points.map((p) => ({ id: p.id, s: p.s, b: p.b })), areas);
    const pos = new Map(), sector = new Map();
    points.forEach((p, i) => { pos.set(p.id, placed[i].xyz); sector.set(p.id, placed[i].sector); });
    return { pos, sector };
  }, js && js.layoutAll);
  for (const name of FIRING_FUNCTIONS) {
    route(name, (...a) => core[name](...a), js && js.firing && js.firing[name] ? (...a) => js.firing[name](...a) : null);
  }
  engine.createFeed = () => createFeed(engine);
  return engine;
}

/** The state between two polls of /gehirn/pulse.json: the previous answer and the start times of the flashes already shown. */
export function createFeed(engine) {
  let prev = null, times = [];
  return {
    /** answer = the parsed JSON; returns the result of `present` (flashes, list, more, tints, animated). The first answer gives no spike. */
    step(answer, nowMs, opts) {
      const o = opts || {};
      const spikes = prev === null ? [] : engine.spikesFrom(prev, answer);
      prev = answer;
      const shown = engine.present(spikes, { nowMs, times, reduced: o.reduced === true, firing: o.firing !== false });
      times = Array.isArray(shown.times) ? shown.times : [];
      return shown;
    },
  };
}

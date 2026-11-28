// SPDX-License-Identifier: AGPL-3.0-or-later
// Node tests of gehirn/static/core-bridge.js with the REAL gehirn-core.wasm (started by tests/test_w3d_core_bridge.py).
//
// WHAT: prints one JSON line per check {"name", "passed", "total"} and exits 1 if any check has passed < total. Checks: sha256 over bytes against node's crypto; the
//   happy path; every failure of the loader (each must give state "js" with its own reason, and a changed file must be refused BEFORE it is compiled); the
//   engine with the core and the engine without it give identical answers on random layouts and random firing sequences; a core that throws falls back to
//   JavaScript with the same answer; the real core refuses duplicate ids and the engine then still answers like the JavaScript layout.
// USAGE: node tests/core_bridge_node_test.mjs
// PITFALLS: no Math.random (a fixed LCG), so a run is reproducible. The JavaScript side is brain3d.js and firing.js copied as .mjs (node needs no package.json).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import crypto from "node:crypto";
import { pathToFileURL } from "node:url";

const STATIC = new URL("../gehirn/static/", import.meta.url).pathname;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "cb-"));
for (const [src, dst] of [["brain3d.js", "brain3d.mjs"], ["firing.js", "firing.mjs"], ["core-bridge.js", "core-bridge.mjs"], ["gehirn-core.js", "gehirn-core.mjs"]]) {
  fs.copyFileSync(path.join(STATIC, src), path.join(tmp, dst));
}
const load = (name) => import(pathToFileURL(path.join(tmp, name)).href);
const B = await load("brain3d.mjs");
const F = await load("firing.mjs");
const CB = await load("core-bridge.mjs");
const SHELL = await load("gehirn-core.mjs");
const wasm = new Uint8Array(fs.readFileSync(path.join(STATIC, "gehirn-core.wasm")));

const results = [];
function check(name, total, fn) {
  let passed = 0;
  try { passed = fn(); } catch (e) { results.push({ name, passed: 0, total, error: String(e).slice(0, 200) }); return; }
  results.push({ name, passed, total });
}
async function checkAsync(name, total, fn) {
  let passed = 0;
  try { passed = await fn(); } catch (e) { results.push({ name, passed: 0, total, error: String(e).slice(0, 200) }); return; }
  results.push({ name, passed, total });
}
let seed = 20261026;
const rnd = () => { seed = (Math.imul(seed, 1103515245) + 12345) >>> 0; return seed / 4294967296; };
const pick = (list) => list[Math.floor(rnd() * list.length)];
// canonical text: object keys sorted (the core and the JavaScript build their objects in a different key order, the content is what counts), -0 kept apart from 0
const canon = (v) => (Array.isArray(v) ? "[" + v.map(canon).join(",") + "]"
  : v && typeof v === "object" ? "{" + Object.keys(v).sort().map((k) => JSON.stringify(k) + ":" + canon(v[k])).join(",") + "}"
  : Object.is(v, -0) ? "-0" : JSON.stringify(v));
const same = (a, b) => canon(a) === canon(b);
const layoutJson = (r) => canon([[...r.pos.entries()].sort((x, y) => (x[0] < y[0] ? -1 : 1)), [...r.sector.entries()].sort((x, y) => (x[0] < y[0] ? -1 : 1))]);

check("sha256Bytes equals node crypto", 14, () => {
  let ok = 0;
  for (const n of [0, 1, 3, 54, 55, 56, 57, 63, 64, 65, 119, 120, 1000, wasm.length]) {
    const data = n === wasm.length ? wasm : new Uint8Array(crypto.randomBytes(n));
    if (CB.sha256Bytes(data) === crypto.createHash("sha256").update(data).digest("hex")) { ok++; }
  }
  return ok;
});
check("the pin in core-bridge.js is the sha256 of the vendored file", 1, () => (CB.CORE_WASM_SHA256 === crypto.createHash("sha256").update(wasm).digest("hex") ? 1 : 0));

const good = { fetchBytes: async () => wasm, importShell: async () => SHELL };
const realCore = (await CB.loadCoreVerified(good));
check("loader: the happy path gives the wasm core", 3, () => (realCore.state === "wasm" ? 1 : 0) + (realCore.reason === "" ? 1 : 0) + (realCore.core && typeof realCore.core.place === "function" ? 1 : 0));

// every failure: state js, no core, its own reason; the compile step must not even be reached for a wrong hash
let shellCalls = 0;
const spyShell = async () => { shellCalls++; return SHELL; };
const flipped = new Uint8Array(wasm); flipped[flipped.length >> 1] ^= 1;
const oversized = new Uint8Array(CB.CORE_WASM_MAX_BYTES + 1);
const cases = [
  ["fetch", { fetchBytes: async () => { throw new Error("HTTP 404"); }, importShell: spyShell }],
  ["size", { fetchBytes: async () => new Uint8Array(0), importShell: spyShell }],
  ["size", { fetchBytes: async () => oversized, importShell: spyShell }],
  ["size", { fetchBytes: async () => "not bytes", importShell: spyShell }],
  ["hash", { fetchBytes: async () => flipped, importShell: spyShell }],
  ["hash", { fetchBytes: async () => wasm, importShell: spyShell, expectedSha: "0".repeat(64) }],
  ["import", { fetchBytes: async () => wasm, importShell: async () => { throw new Error("no such module"); } }],
  ["compile", { fetchBytes: async () => wasm, importShell: async () => ({ loadCore: async () => { throw new WebAssembly.CompileError("blocked by the page policy"); } }) }],
  ["selftest", { fetchBytes: async () => wasm, importShell: async () => ({ loadCore: async () => ({ sha256: () => "00" }) }) }],
  ["selftest", { fetchBytes: async () => wasm, importShell: async () => ({ loadCore: async () => ({ sha256: () => { throw new Error("boom"); } }) }) }],
  ["timeout", { fetchBytes: () => new Promise(() => {}), importShell: spyShell, timeoutMs: 40 }],
  ["timeout", { fetchBytes: async () => wasm, importShell: () => new Promise(() => {}), timeoutMs: 40 }],
];
await checkAsync("loader: every failure gives state js with its own reason", cases.length * 3, async () => {
  let ok = 0;
  for (const [reason, opts] of cases) {
    const r = await CB.loadCoreVerified(opts);
    ok += (r.state === "js" ? 1 : 0) + (r.core === null ? 1 : 0) + (r.reason === reason ? 1 : 0);
  }
  return ok;
});
await checkAsync("loader: a changed file is refused before it is compiled (the shell is never asked)", 1, async () => {
  shellCalls = 0;
  await CB.loadCoreVerified({ fetchBytes: async () => flipped, importShell: spyShell });
  const refused = shellCalls === 0 ? 1 : 0;
  await CB.loadCoreVerified({ fetchBytes: async () => wasm, importShell: spyShell });  // twin: the right file does reach the shell
  return refused && shellCalls === 1 ? 1 : 0;
});

// ---- the engine with and without the core
const jsSide = { layoutAll: B.layoutAll, firing: F };
const withCore = CB.createEngine(realCore.core, jsSide);
const without = CB.createEngine(null, jsSide);
function randomPoints(n) {
  const areas = []; const na = pick([0, 1, 3, 8, 9, 12]);
  for (let i = 0; i < na; i++) { areas.push("area-" + i); }
  const points = [];
  const used = new Set();
  for (let i = 0; i < n; i++) {
    let id; do { id = pick(["m", "r", "t", "g", "p", "a", "a", "a"]) + Math.floor(rnd() * 0xffffffffffff).toString(16).padStart(12, "0"); } while (used.has(id));
    used.add(id);
    const p = { id, s: id[0] };
    const r = rnd();
    if (r < 0.6 && areas.length) { p.b = pick(areas); } else if (r < 0.85) { p.b = "other-" + Math.floor(rnd() * 4); }
    p.n = "name " + i;  // fields the core must not need
    points.push(p);
  }
  return { points, areas };
}
check("engine: layouts with the core equal the JavaScript layouts (60 random graphs)", 60, () => {
  let ok = 0;
  for (let k = 0; k < 60; k++) {
    const { points, areas } = randomPoints(pick([0, 1, 5, 40, 150, 400]));
    if (layoutJson(withCore.layoutAll(points, areas)) === layoutJson(without.layoutAll(points, areas))) { ok++; }
  }
  return ok;
});
check("engine: the core was really used (no fallback happened, state wasm)", 2, () => (withCore.fallbacks === 0 ? 1 : 0) + (withCore.state === "wasm" && without.state === "js" ? 1 : 0));
check("engine: every call really goes to the core (a spy counts them) and not to JavaScript", 8, () => {
  const calls = {};
  const spy = {};  // a plain object (the loaded core is frozen, a Proxy over it may not invent values)
  for (const name of Object.keys(realCore.core)) { const f = realCore.core[name]; spy[name] = typeof f === "function" ? (...a) => { calls[name] = (calls[name] || 0) + 1; return f(...a); } : f; }
  const e = CB.createEngine(spy, { layoutAll: () => { throw new Error("JavaScript layout must not run"); }, firing: new Proxy({}, { get() { return () => { throw new Error("JavaScript firing must not run"); }; } }) });
  const { points, areas } = randomPoints(20);
  e.layoutAll(points, areas);
  const a = { tasks: [{ id: "t1", l: "fresh", alive_n: 1 }], repos: [] }, b = { tasks: [{ id: "t1", l: "fresh", alive_n: 2 }], repos: [] };
  const spikes = e.spikesFrom(a, b);
  e.limit(spikes, 1000, []); e.present(spikes, { nowMs: 1000 }); e.decay(10); e.halo(1); e.activePulses([], 1000); e.needsFrame([], 1000, {});
  return ["layoutAll", "spikesFrom", "limit", "present", "decay", "halo", "activePulses", "needsFrame"].filter((n) => calls[n] === 1).length;
});
check("engine: duplicate ids make the core throw, the engine answers like the JavaScript layout", 3, () => {
  const dup = [{ id: "a000000000001", s: "a", b: "x" }, { id: "a000000000001", s: "a", b: "x" }, { id: "a000000000002", s: "a", b: "x" }];
  const e = CB.createEngine(realCore.core, jsSide);
  const got = e.layoutAll(dup, ["x"]);
  return (layoutJson(got) === layoutJson(B.layoutAll(dup, ["x"])) ? 1 : 0) + (e.fallbacks === 1 ? 1 : 0) + (/dup-id/.test(e.lastError) ? 1 : 0);
});
check("engine: a core that throws at run time falls back to JavaScript", 3, () => {
  const broken = { layoutAll() { throw new Error("memory access out of bounds"); }, spikesFrom() { throw new Error("x"); } };
  const e = CB.createEngine(broken, jsSide);
  const { points, areas } = randomPoints(30);
  const a = layoutJson(e.layoutAll(points, areas)) === layoutJson(B.layoutAll(points, areas)) ? 1 : 0;
  const prev = { tasks: [{ id: "t1", l: "fresh", alive_n: 1 }], repos: [] }, next = { tasks: [{ id: "t1", l: "fresh", alive_n: 2 }], repos: [] };
  const b = same(e.spikesFrom(prev, next), F.spikesFrom(prev, next)) ? 1 : 0;
  return a + b + (e.fallbacks === 2 ? 1 : 0);
});
check("engine: without the core and without firing.js a firing call is an error, not a wrong answer", 2, () => {
  const e = CB.createEngine(null, { layoutAll: B.layoutAll, firing: null });
  let threw = false;
  try { e.spikesFrom({}, {}); } catch (err) { threw = true; }
  return (threw ? 1 : 0) + (e.firing === false ? 1 : 0);
});

// ---- firing sequences through the feed: core engine and JavaScript engine must give identical results at every step
const LIGHTS = ["fresh", "quiet", "old"], KINDS = ["step", "tool", "test", "error", "commit", "gate", "start", "end"];
function randomAnswer(prev) {
  const ids = ["t1", "t2", "t3", "t4", "t5", "t6"];
  const tasks = (prev ? prev.tasks.map((t) => ({ ...t })) : ids.map((id) => ({ id, l: pick(LIGHTS), la: 3, alive_n: 2, steps_n: 1, last_kind: "step", last_at: "2026-10-25T10:00:00", last_text: "Read a.py" })));
  for (const t of tasks) {
    if (rnd() < 0.3) { t.alive_n += 1; }
    if (rnd() < 0.3) { t.steps_n += Math.floor(rnd() * 3); t.last_kind = pick(KINDS); t.last_text = pick(["Edit a.py", "Read b.py", "Bash ls", "12 of 12"]); t.last_at = "2026-10-25T10:0" + Math.floor(rnd() * 9) + ":00"; }
    if (rnd() < 0.2) { t.l = pick(LIGHTS); }
    if (rnd() < 0.2) { t.gates = { T1: pick(["pass", "fail", "unknown"]), T4: pick(["pass", "fail"]) }; }
  }
  const repos = [{ id: "g1", commit: pick(["aaa1111", "bbb2222"]) }, { id: "g2", commit: pick(["ccc3333", "ddd4444"]) }];
  return { tasks, repos };
}
check("feed: 120 random sequences of 8 polls give identical results with the core and without it", 120, () => {
  let ok = 0;
  for (let k = 0; k < 120; k++) {
    const fa = withCore.createFeed(), fb = without.createFeed();
    let ans = null, same_ = true, flashed = 0;
    for (let step = 0; step < 8; step++) {
      ans = randomAnswer(ans);
      const opts = { reduced: rnd() < 0.2, firing: rnd() < 0.9 };
      const now = 1000 + step * 400 + k * 100000;
      const ra = fa.step(ans, now, opts), rb = fb.step(ans, now, opts);
      if (!same(ra, rb)) { same_ = false; }
      flashed += ra.flashes.length;
    }
    if (same_) { ok++; }
  }
  return ok;
});
check("feed: the first answer gives no flash, a change gives one, reduced motion gives tints and no flash", 4, () => {
  const feed = without.createFeed();
  const a = { tasks: [{ id: "t1", l: "fresh", alive_n: 1 }], repos: [] }, b = { tasks: [{ id: "t1", l: "fresh", alive_n: 2 }], repos: [] };
  const r1 = feed.step(a, 1000, {}), r2 = feed.step(b, 2000, {});
  const f2 = without.createFeed(); f2.step(a, 1000, {});
  const r3 = f2.step(b, 2000, { reduced: true });
  return (r1.flashes.length === 0 ? 1 : 0) + (r2.flashes.length === 1 ? 1 : 0) + (r3.flashes.length === 0 ? 1 : 0) + (r3.tints.length === 1 ? 1 : 0);
});

for (const r of results) { console.log(JSON.stringify(r)); }
process.exit(results.every((r) => r.passed === r.total && !r.error) ? 0 : 1);

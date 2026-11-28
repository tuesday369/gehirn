// SPDX-License-Identifier: AGPL-3.0-or-later
// layout_bench.mjs -- speed of `layoutAll`: the JavaScript layout of brain3d.js against the Rust core (through core-bridge.js, JSON marshalling included).
//
// WHAT: for 50, 500 and 2000 points it times both implementations on the SAME points, `runs` times each (default 40, after `warmup` runs), interleaved
//   (JavaScript, core, JavaScript, core ...) so a slow machine moment hits both. Reports median, P90 (nearest rank), min and max in ms, the ratio of the medians,
//   and that both gave the same answer. It also times the start cost of the core: the sha256 pin check over the file, then compile + instantiate + self test.
// WHY SO: the core is only worth keeping on the page if it is not slower where it matters; the numbers are an "Hinweis" (n = 40 per case, one machine, one
//   engine, no GPU involved -- layoutAll is plain arithmetic), not a statement about a graphics card or other devices. The module is shared by the node tool
//   and the browser page (core/tools/bench_page.py) so both measure the same code.
// USAGE:  node layout_bench.mjs [--static DIR] [--runs N] [--sizes 50,500,2000] [--out FILE.json]       DIR = gehirn/static of the tree
// PITFALLS: timing uses performance.now (clock resolution in browsers is coarsened to 0.1 ms, so tiny cases show it); the first runs include JIT warm-up: they are
//   run but not counted. Do not run it on a loaded machine: check the load before and quote it with the numbers.
export function lcg(seed) {
  let s = seed >>> 0;
  return () => { s = (Math.imul(s, 1103515245) + 12345) >>> 0; return s / 4294967296; };
}

export function makePoints(n, seed) {
  const rnd = lcg(seed);
  const areas = Array.from({ length: 9 }, (_, i) => "area-" + i);
  const sorts = ["r", "t", "g", "p", "a", "a", "a", "a", "a"];
  const used = new Set();
  const points = [];
  for (let i = 0; i < n; i++) {
    const s = sorts[Math.floor(rnd() * sorts.length)];
    let id;
    do { id = s + Math.floor(rnd() * 0xffffffffffff).toString(16).padStart(12, "0"); } while (used.has(id));
    used.add(id);
    points.push({ id, s, b: rnd() < 0.9 ? areas[Math.floor(rnd() * areas.length)] : "other", n: "name " + i });
  }
  return { points, areas };
}

export function nearestRank(sorted, q) {
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(q * sorted.length) - 1))];
}

export function summary(values) {
  const v = values.slice().sort((a, b) => a - b);
  return { median: nearestRank(v, 0.5), p90: nearestRank(v, 0.9), min: v[0], max: v[v.length - 1], n: v.length };
}

const canon = (r) => JSON.stringify([[...r.pos.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1)), [...r.sector.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1))]);

/** js = { layoutAll }, core = an engine with the core (CB.createEngine(core, js)). now() = performance.now. */
export function measureLayout({ js, engine, now, sizes = [50, 500, 2000], runs = 40, warmup = 5 }) {
  const rows = [];
  for (const n of sizes) {
    const { points, areas } = makePoints(n, 20261026 + n);
    const equal = canon(js.layoutAll(points, areas)) === canon(engine.layoutAll(points, areas));
    for (let i = 0; i < warmup; i++) { js.layoutAll(points, areas); engine.layoutAll(points, areas); }
    const tj = [], tc = [];
    for (let i = 0; i < runs; i++) {
      let t0 = now(); js.layoutAll(points, areas); tj.push(now() - t0);
      t0 = now(); engine.layoutAll(points, areas); tc.push(now() - t0);
    }
    const a = summary(tj), b = summary(tc);
    rows.push({ points: n, runs, equal, js: a, core: b, ratio_of_medians: a.median / b.median, core_fallbacks: engine.fallbacks });
  }
  return rows;
}

export async function measureStart({ CB, shell, wasm, now, runs = 30 }) {
  const sha = [], load = [];
  for (let i = 0; i < runs; i++) {
    let t0 = now(); const ok = CB.sha256Bytes(wasm) === CB.CORE_WASM_SHA256; sha.push(now() - t0);
    t0 = now(); const r = await CB.loadCoreVerified({ fetchBytes: async () => wasm, importShell: async () => shell }); load.push(now() - t0);
    if (!ok || r.state !== "wasm") { throw new Error("the start cost can only be measured with the real file"); }
  }
  return { sha256_pin_check_ms: summary(sha), whole_load_ms_with_pin_check_compile_selftest: summary(load) };
}

// ---- node command line (the browser page imports the functions above and does not run this part)
if (typeof process !== "undefined" && process.argv && import.meta.url === new URL(process.argv[1], "file://").href) {
  const fs = await import("node:fs");
  const os = await import("node:os");
  const path = await import("node:path");
  const { pathToFileURL, fileURLToPath } = await import("node:url");
  const arg = (name, dflt) => { const i = process.argv.indexOf("--" + name); return i >= 0 ? process.argv[i + 1] : dflt; };
  const staticDir = arg("static", path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "gehirn", "static"));
  const runs = parseInt(arg("runs", "40"), 10);
  const sizes = arg("sizes", "50,500,2000").split(",").map((x) => parseInt(x, 10));
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "lb-"));
  for (const [src, dst] of [["brain3d.js", "brain3d.mjs"], ["core-bridge.js", "core-bridge.mjs"], ["gehirn-core.js", "gehirn-core.mjs"], ["firing.js", "firing.mjs"]]) {
    fs.copyFileSync(path.join(staticDir, src), path.join(tmp, dst));
  }
  const load = (n) => import(pathToFileURL(path.join(tmp, n)).href);
  const [B, CB, SHELL, F] = [await load("brain3d.mjs"), await load("core-bridge.mjs"), await load("gehirn-core.mjs"), await load("firing.mjs")];
  const wasm = new Uint8Array(fs.readFileSync(path.join(staticDir, "gehirn-core.wasm")));
  const r = await CB.loadCoreVerified({ fetchBytes: async () => wasm, importShell: async () => SHELL });
  if (r.state !== "wasm") { throw new Error("the core did not load: " + r.reason); }
  const js = { layoutAll: B.layoutAll, firing: F };
  const engine = CB.createEngine(r.core, js);
  const now = () => performance.now();
  const layout = measureLayout({ js, engine, now, sizes, runs });
  const start = await measureStart({ CB, shell: SHELL, wasm, now });
  const load1 = os.loadavg()[0];
  const report = { where: "node " + process.version, load_average_1min: load1, wasm_bytes: wasm.length, layout, start };
  if (arg("out", "")) { fs.writeFileSync(arg("out", ""), JSON.stringify(report, null, 1) + "\n"); }
  console.log(`layoutAll, ${runs} runs per case, median / P90 in ms (JavaScript | Rust core incl. JSON), load average ${load1.toFixed(2)}`);
  for (const row of layout) {
    console.log(`${String(row.points).padStart(5)} points: JS ${row.js.median.toFixed(3)} / ${row.js.p90.toFixed(3)}   core ${row.core.median.toFixed(3)} / ${row.core.p90.toFixed(3)}   ratio of medians ${row.ratio_of_medians.toFixed(2)}   same answer: ${row.equal}`);
  }
  console.log(`start cost: pin check ${start.sha256_pin_check_ms.median.toFixed(2)} ms, whole load ${start.whole_load_ms_with_pin_check_compile_selftest.median.toFixed(2)} ms (medians of 30)`);
  process.exit(layout.every((r) => r.equal) ? 0 : 1);
}

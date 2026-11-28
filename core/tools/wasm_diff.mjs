// SPDX-License-Identifier: AGPL-3.0-or-later
// WHAT: differential test, wasm side: loads gehirn-core.wasm through gehirn-core.js and runs every case of a corpus (tools/gen_corpus.py) against
//   the reference answers; prints "DIFFTEST wasm <op> cases N differences D" and exits 1 on any difference.
// WHY SO: the browser runs the wasm build, not the native one; libm (sin, cos, exp) is the compiler's own in wasm, so only a run in node (V8) can
//   show that the wasm answers equal the references. Same corpus as tests/diff_native.rs.
// USAGE:  node wasm_diff.mjs CORPUS.jsonl gehirn_core.wasm
// PITFALLS: numbers compare bit for bit for the layout (Object.is), within 1e-12 for halo, as numbers (-0 == 0) otherwise.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const { loadCore } = await import(join(here, "..", "gehirn-core.js"));
const [corpusPath, wasmPath] = process.argv.slice(2);
const core = await loadCore(readFileSync(wasmPath));

const hexBytes = (h) => Uint8Array.from(h.match(/../g) ?? [], (x) => parseInt(x, 16));
const RUN = {
  1: (x) => core.sha256(hexBytes(x)),
  2: (x) => core.place(x.sort, x.sector, x.index, x.count),
  3: (x) => core.layoutAll(x.points, x.areas),
  4: (x) => core.validateEvent(x),
  6: (x) => core.spikesFrom(x.prev, x.next),
  7: (x) => core.limit(x.spikes, x.nowMs, x.times),
  8: (x) => core.present(x.spikes, x.opts),
  9: (x) => core.decay(x.ageMs, x.durMs),
  10: (x) => core.halo(x.ageMin),
  11: (x) => core.activePulses(x.flashes, x.nowMs, x.max),
  12: (x) => core.needsFrame(x.flashes, x.nowMs, x.state),
};
const MODE = (op) => (op === 2 || op === 3 ? "bits" : op === 10 ? "tol" : "eq");

function same(a, b, mode) {
  if (typeof a === "number" && typeof b === "number") {
    return mode === "bits" ? Object.is(a, b) : mode === "tol" ? Math.abs(a - b) <= 1e-12 : a === b;
  }
  if (Array.isArray(a) || Array.isArray(b)) { return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((v, i) => same(v, b[i], mode)); }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const ka = Object.keys(a).sort(), kb = Object.keys(b).sort();
    return ka.length === kb.length && ka.every((k, i) => k === kb[i] && same(a[k], b[k], mode));
  }
  return a === b;
}

const per = new Map();
let shown = 0;
for (const line of readFileSync(corpusPath, "utf8").split("\n")) {
  if (!line) continue;
  const c = JSON.parse(line);
  const rec = per.get(c.name) ?? { n: 0, d: 0 };
  per.set(c.name, rec);
  rec.n++;
  let ok;
  let got;
  try {
    got = RUN[c.op](c.in);
    ok = c.op === 3 && c.expect === null ? false : same(got, c.expect, MODE(c.op));
  } catch (e) {
    ok = c.op === 3 && c.expect === null && /dup-id/.test(String(e.message));  // the duplicate-id case must throw
    got = "throws " + e.message;
  }
  if (!ok) {
    rec.d++;
    if (shown++ < 8) console.error("DIFF", c.name, JSON.stringify(c.in).slice(0, 200), "::", JSON.stringify(got)?.slice(0, 200), "expected", JSON.stringify(c.expect)?.slice(0, 200));
  }
}
let total = 0, diffs = 0;
for (const [name, r] of [...per].sort()) {
  console.log(`DIFFTEST wasm ${name.padEnd(16)} cases ${String(r.n).padStart(6)} differences ${r.d}`);
  total += r.n; diffs += r.d;
}
console.log(`DIFFTEST wasm TOTAL cases ${total} differences ${diffs}`);
process.exit(diffs === 0 && total >= 15000 ? 0 : 1);

// SPDX-License-Identifier: AGPL-3.0-or-later
// WHAT: informational comparison of the JavaScript layout of strand S-A (static/brain3d.js: `place`, `layoutAll`) with the Rust core (through wasm) on the
//   layout cases of a corpus. Prints how many cases are bit-identical and the largest absolute difference. Exit 0 always (it is a finding, not a gate).
// WHY SO: the contract says "the same place on every machine"; the Python reference is the contract. brain3d.js rounds with Math.round(v * 1e9) / 1e9,
//   the reference with round(v, 9) (exact decimal rounding), so rare last-digit differences (1e-9) are expected; this tool measures how rare.
// USAGE:  node brain3d_vs_core.mjs CORPUS.jsonl gehirn_core.wasm path/to/brain3d.js
import { readFileSync, copyFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { loadCore } = await import(join(here, "..", "gehirn-core.js"));
const [corpusPath, wasmPath, jsPath] = process.argv.slice(2);
const tmp = mkdtempSync(join(tmpdir(), "b3d-"));
copyFileSync(jsPath, join(tmp, "brain3d.mjs"));  // the file has the extension .js and no package.json next to it: load a copy as .mjs
const B = await import(pathToFileURL(join(tmp, "brain3d.mjs")).href);
const core = await loadCore(readFileSync(wasmPath));

let n = 0, exact = 0, maxDiff = 0, worstCases = [];
let ln = 0, lexact = 0, lmax = 0;
for (const line of readFileSync(corpusPath, "utf8").split("\n")) {
  if (!line) continue;
  const c = JSON.parse(line);
  if (c.op === 2) {
    const js = B.place(c.in.sort, c.in.sector, c.in.index, c.in.count);
    const rs = core.place(c.in.sort, c.in.sector, c.in.index, c.in.count);
    n++;
    const d = Math.max(...js.map((v, i) => Math.abs(v - rs[i])));
    if (js.every((v, i) => Object.is(v, rs[i]))) exact++;
    if (d > maxDiff) maxDiff = d;
    if (d > 0 && worstCases.length < 3) worstCases.push({ in: c.in, js, rust: rs });
  } else if (c.op === 3 && c.expect !== null) {
    const js = B.layoutAll(c.in.points, c.in.areas);
    const rs = core.layoutAll(c.in.points, c.in.areas);
    c.in.points.forEach((p, i) => {
      ln++;
      const a = js.pos.get(p.id), b = rs[i].xyz;
      if (a.every((v, k) => Object.is(v, b[k])) && js.sector.get(p.id) === rs[i].sector) lexact++;
      lmax = Math.max(lmax, ...a.map((v, k) => Math.abs(v - b[k])));
    });
  }
}
console.log(`brain3d.js place:     ${n} cases, ${exact} bit-identical to the Rust core, max |difference| ${maxDiff}`);
console.log(`brain3d.js layoutAll: ${ln} points, ${lexact} identical (place and sector), max |difference| ${lmax}`);
for (const w of worstCases) console.log("example", JSON.stringify(w));

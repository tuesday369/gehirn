// SPDX-License-Identifier: AGPL-3.0-or-later
// WHAT: runs the JavaScript reference (a vendored copy of static/firing.js, see ../gehirn-core/tests/reference/SOURCE.txt) on the inputs of a corpus.
// WHY SO: the differential test needs the answers of the ORIGINAL code, not of a second port. gen_corpus.py writes the cases, this script adds "expect".
// USAGE:  node firing_ref.mjs IN.jsonl OUT.jsonl     (each line {"op":N,"in":{...}}; OUT gets the same line plus "expect")
// PITFALLS: JSON.stringify prints -0 as 0; the comparers treat -0 and 0 as equal for these operations.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const F = await import(join(here, "..", "gehirn-core", "tests", "reference", "firing.js"));

function run(op, x) {
  switch (op) {
    case 6: return F.spikesFrom(x.prev, x.next);
    case 7: return F.limit(x.spikes, x.nowMs, x.times);
    case 8: return F.present(x.spikes, x.opts);
    case 9: return x.durMs === undefined ? F.decay(x.ageMs) : F.decay(x.ageMs, x.durMs);
    case 10: return F.halo(x.ageMin);
    case 11: return x.max === undefined ? F.activePulses(x.flashes, x.nowMs) : F.activePulses(x.flashes, x.nowMs, x.max);
    case 12: return F.needsFrame(x.flashes, x.nowMs, x.state);
    default: throw new Error("unknown op " + op);
  }
}

const [inPath, outPath] = process.argv.slice(2);
const lines = readFileSync(inPath, "utf8").split("\n").filter((l) => l.length > 0);
const out = [];
for (const line of lines) {
  const c = JSON.parse(line);
  c.expect = run(c.op, c.in);
  out.push(JSON.stringify(c));
}
writeFileSync(outPath, out.join("\n") + "\n");

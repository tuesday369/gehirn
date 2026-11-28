// SPDX-License-Identifier: AGPL-3.0-or-later
// gehirn-core.js -- the small JavaScript shell around gehirn-core.wasm (no wasm-bindgen).
//
// WHAT: `loadCore(source)` instantiates the module and returns plain functions: sha256, place, layoutAll, validateEvent, scanTail, spikesFrom,
//   limit, present, decay, halo, activePulses, needsFrame. Inputs and outputs are ordinary JavaScript values (JSON in the module's memory).
// WHY SO: the module exports five bare functions (gc_in, gc_op, gc_out_ptr, gc_out_len, gc_version); everything else is JSON bytes, so there is no
//   generated glue to audit. This file is the whole glue. It never uses innerHTML or eval and imports nothing.
// USAGE:  import { loadCore } from "./gehirn-core.js";
//         const core = await loadCore("gehirn-core.wasm");            // browser: a URL string (fetched, streamed)
//         const core = await loadCore(bytesOrModule);                 // node/tests: Uint8Array, ArrayBuffer or WebAssembly.Module
//         core.place("a", 0, 0, 5) -> [x, y, z]
// PITFALLS: (1) a page that loads WebAssembly needs 'wasm-unsafe-eval' in script-src (core/README.md, "CSP"); without it loadCore rejects with a
//   CompileError. (2) After every call the module's memory may have grown and old views are detached: this shell takes a fresh view each time.
//   (3) The functions throw Error(reason) with the short reason word of the core (e.g. "bad-index", "dup-id").
const OP = Object.freeze({ SHA256: 1, PLACE: 2, LAYOUT_ALL: 3, VALIDATE_EVENT: 4, SCAN_TAIL: 5, SPIKES_FROM: 6, LIMIT: 7, PRESENT: 8, DECAY: 9, HALO: 10,
  ACTIVE_PULSES: 11, NEEDS_FRAME: 12 });
export const INTERFACE_VERSION = 1;
const enc = new TextEncoder();
const dec = new TextDecoder("utf-8", { fatal: false });

async function instantiate(source) {
  if (typeof source === "string" || (typeof URL !== "undefined" && source instanceof URL)) {
    const res = fetch(source);
    if (typeof WebAssembly.instantiateStreaming === "function") {
      try { return (await WebAssembly.instantiateStreaming(res, {})).instance; } catch (e) { if (!(e instanceof TypeError)) throw e; /* wrong MIME type: fall back */ }
    }
    return (await WebAssembly.instantiate(await (await fetch(source)).arrayBuffer(), {})).instance;
  }
  if (source instanceof WebAssembly.Module) { return new WebAssembly.Instance(source, {}); }
  return (await WebAssembly.instantiate(source, {})).instance;
}

export async function loadCore(source) {
  const ex = (await instantiate(source)).exports;
  if (typeof ex.gc_version !== "function" || ex.gc_version() !== INTERFACE_VERSION) { throw new Error("gehirn-core: interface version mismatch"); }

  function raw(op, bytes) {
    const ptr = ex.gc_in(bytes.length);
    new Uint8Array(ex.memory.buffer, ptr, bytes.length).set(bytes);
    const code = ex.gc_op(op);
    const out = new Uint8Array(ex.memory.buffer, ex.gc_out_ptr(), ex.gc_out_len()).slice();  // copy: the module may reuse its buffer
    if (code < 0) { throw new Error(dec.decode(out)); }
    return out;
  }
  const json = (op, value) => JSON.parse(dec.decode(raw(op, enc.encode(JSON.stringify(value)))));
  const hex = (u8) => Array.from(u8, (b) => b.toString(16).padStart(2, "0")).join("");

  return Object.freeze({
    raw,
    version: ex.gc_version(),
    wasmBytes: undefined,
    /** SHA-256 of a string (UTF-8) or Uint8Array; lower-case hex like Python's hexdigest(). */
    sha256: (data) => hex(raw(OP.SHA256, typeof data === "string" ? enc.encode(data) : data)),
    /** [x, y, z] of neuron `index` of `count` in a sector (0..7) and sort ("m","r","t","g","p","a"). */
    place: (sort, sector, index, count) => json(OP.PLACE, { sort, sector, index, count }),
    /** [{sector, xyz}] in the order of `points` ({id, s, b}); `areas` = topic slugs. Throws "dup-id" if two points share an id. */
    layoutAll: (points, areas) => json(OP.LAYOUT_ALL, { points, areas }),
    /** {ok: true, event} or {ok: false, reason} for one raw line of events.jsonl (string). */
    validateEvent: (line) => JSON.parse(dec.decode(raw(OP.VALIDATE_EVENT, enc.encode(line)))),
    /** counts of a tail window of events.jsonl: {lines, dropped_first_partial_line, valid, rejected, reasons, future}. */
    scanTail: (text, cut = true, nowMin = null) => json(OP.SCAN_TAIL, { text, cut, now_min: nowMin }),
    spikesFrom: (prev, next) => json(OP.SPIKES_FROM, { prev, next }),
    limit: (spikes, nowMs, times) => json(OP.LIMIT, times === undefined ? { spikes, nowMs } : { spikes, nowMs, times }),
    present: (spikes, opts) => json(OP.PRESENT, { spikes, opts }),
    decay: (ageMs, durMs) => json(OP.DECAY, durMs === undefined ? { ageMs } : { ageMs, durMs }),
    halo: (ageMin) => json(OP.HALO, { ageMin }),
    activePulses: (flashes, nowMs, max) => json(OP.ACTIVE_PULSES, max === undefined ? { flashes, nowMs } : { flashes, nowMs, max }),
    needsFrame: (flashes, nowMs, state) => json(OP.NEEDS_FRAME, { flashes, nowMs, state }),
  });
}

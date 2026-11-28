# core/ -- the Rust core of the control room

Status: **built, measured and connected to the 3D view, with the JavaScript versions as the fallback.** The page loads `gehirn/static/gehirn-core.wasm` from its own
origin, checks its sha256 against a pin before compiling it, and uses the core for the layout of the neurons and for the firing logic; if anything goes wrong it runs the
same code as before (`static/brain3d.js`, `static/firing.js`) and draws the same picture. Project rule: cores in Rust, Python and JavaScript only as glue.

## What is here

| Path | What |
|---|---|
| `gehirn-core/` | the crate (Rust 2021, **no dependencies**): `layout`, `firing`, `events`, `sha256`, `json`, `api` (one entry point), `ffi` (the wasm exports) |
| `gehirn-core.js` | the whole JavaScript shell around the wasm file (no wasm-bindgen, no generated glue) |
| `vendor.sh` | builds the module and copies it with its shell into `gehirn/static/` (reproducible bytes, so a changed pin means changed code) |
| `build.sh`, `diff.sh`, `gehirn-core/rotprobe.sh` | build (native and wasm), the whole acceptance run, the red probe of the Rust code |
| `tools/gen_corpus.py`, `tools/wasm_diff.mjs` | the test corpus (random inputs with the answers of the references) and the differential test of the wasm module in node |
| `tools/csp_wasm_probe.py`, `tools/core_page_probe.py` | the page policy in headless Chrome, and the real `/gehirn` page with the core (active, and six ways to fall back) |
| `tools/layout_bench.mjs`, `tools/bench_page.py` | speed of `layoutAll`: JavaScript against the core, in node and in Chrome |
| `tools/brain3d_vs_core.mjs` | informational: `static/brain3d.js` against the core |

The page side lives in `gehirn/static/core-bridge.js` (loader, pin check, engine, feed) and in the DOM part of `static/brain3d.js`; the tests are
`tests/test_w3d_core_bridge.py`, `tests/core_bridge_node_test.mjs`, `tests/test_w3d_csp_wasm.py` and the mutation probe `tests/mutation_probe_core_bridge.py`.

## How the page uses the core

1. `brain3d.js` imports `core-bridge.js` dynamically (its pure part stays importable on its own) and asks it for an **engine**.
2. The loader fetches `gehirn/gehirn-core.wasm` (same origin, credentials, no cache), refuses a wrong size, computes the sha256 and compares it with the pin **before anything is
   compiled**, loads the shell, compiles, instantiates and runs a known-answer self test (`sha256("abc")`).
3. The engine routes `layoutAll` and the firing functions to the core and to the JavaScript version if the core is missing or throws (a counter says how often).
4. While the 3D view is open and the tab is visible, the page asks `pulse.json` every 5 s; the engine turns two answers into flashes (`spikesFrom`, `present`; at most 3 flashes per
   second, reduced motion gives still marks) and `window.gehirn3d.pulse` draws them.

`data-core` on `#gh-3d` says which engine runs (`wasm` or `js`), `data-core-reason` why not (never shown as text):

| Reason | Cause |
|---|---|
| `fetch` | the file could not be fetched (not served, for instance because the server's own pin refused a changed file) |
| `size` | empty, or larger than 1 MiB |
| `hash` | the sha256 is not the pinned one: nothing is compiled |
| `import` | the shell could not be loaded |
| `compile` | the browser refused the module (not WebAssembly, or the page policy lacks `'wasm-unsafe-eval'`) |
| `selftest` | the module loaded but answered the known question wrongly |
| `timeout` | a step took longer than 4 s |
| `bridge` | `core-bridge.js` itself could not be loaded: the page runs on its own JavaScript, without the firing feed |

The pin is the same in four places (`gehirn/static/gehirn-core.wasm`, `gehirn/boards.py`, `gehirn/static/core-bridge.js`, `gehirn/static/SHA256SUMS`); a test compares them.
The server serves the file as `application/wasm` and only under its pin (a changed copy is a 404).

## The three pieces and their references

* **`layout`** = contract `brain-layout.v1` (`docs/BRAIN-LAYOUT.md`). Reference: `tools/brain_layout_ref.py`. Same constants, same order of every floating point
  operation, own SHA-256, and `round9` = Python's `round(x, 9)`. `layout_all` is the glue of `static/brain3d.js::layoutAll`.
* **`firing`** = plan section 3.2. Reference: `static/firing.js` (strand S-B): `spikes_from`, `limit`, `present`, `decay`, `halo`, `active_pulses`, `needs_frame`.
* **`events`** = schema `gehirn-event.v1` (`docs/EVENTS.md`). Reference: `gehirn.events.validate_event` after `json.loads`.

The wasm module exports `gc_version`, `gc_in`, `gc_op`, `gc_out_ptr`, `gc_out_len` and its memory, has **no imports**, and takes and gives JSON text. The crate root says
`#![deny(unsafe_code)]`, every logic module `#![forbid(unsafe_code)]`; `ffi.rs` is exempt only because every `#[no_mangle]` export trips the lint, and it holds no `unsafe` block.

## Run it

```
core/vendor.sh                                  # build and vendor the module (prints the new sha256; the pins must match it)
core/diff.sh [LOGDIR]                           # cargo test, wasm build, wasm differential on the SAME corpus, policy probe
core/gehirn-core/rotprobe.sh                    # 24 mutants of the Rust code
python3 tools/core_page_probe.py --out DIR      # the real page: core active, six ways to fall back
python3 -m tests.mutation_probe_core_bridge --browser   # 18 mutants of the connection
python3 core/tools/bench_page.py                # speed of layoutAll in Chrome (node: node core/tools/layout_bench.mjs)
```

Never build inside the tree: `tests/test_no_private_addresses.py` walks every file, so a `target/` folder there turns the suite red. The scripts use a target directory outside it.

## What was measured

Build 25.10.2026, rustc 1.98.1, node 22.22.1, Chrome 156, one machine, software rendering (no graphics card involved anywhere in this page).

| Check | Result |
|---|---|
| `cargo test --offline --locked` | **38 of 38** |
| differential test, native and wasm, against the references (Python and node), one corpus | **0 differences in 24,311** random cases each (layout bit-identical, only `halo` within 1e-12) |
| red probe of the Rust code | **24 of 24** mutants red |
| node checks of the bridge (`tests/core_bridge_node_test.mjs`) | **13 of 13 checks**: every failure of the loader falls back with its own reason, a changed file is refused before compiling, the engine with and without the core gives identical layouts (60 graphs) and identical firing sequences (120) |
| the real page (`tools/core_page_probe.py`) | **51 of 51 checks**: core active with 0 CSP violations; the picture (the screen position of every neuron) is identical in all 5 fallback runs |
| mutation probe of the connection | **18 of 18** mutants red (fallback, pin check, engine, serving, policy, Chrome, real page) |
| whole Python suite on this branch | **522 of 522 tests, 0 skipped** |

### Speed of `layoutAll` (a hint, not a finding)

40 runs per case after 5 warm-up runs, interleaved, median / P90 in ms, the core including the JSON in and out. n = 40 per case and one machine are below the measuring
standard of the project, and layoutAll is plain arithmetic: **the numbers say nothing about a graphics card or other devices.** Chrome's timer is coarsened to 0.1 ms.

| Points | node: JavaScript | node: core | Chrome: JavaScript | Chrome: core |
|---|---|---|---|---|
| 50 | 0.714 / 2.188 | 0.535 / 0.691 | 0.7 / 1.3 | 0.9 / 1.0 |
| 500 | 5.047 / 5.538 | 3.910 / 4.256 | 4.3 / 5.1 | 3.3 / 3.9 |
| 2000 | 18.533 / 19.577 | 14.609 / 15.093 | 17.5 / 21.5 | 11.9 / 13.2 |

The core is 1.3 to 1.5 times faster from 500 points on and not faster at 50 (the marshalling costs as much as the work). Start cost once per page load: pin check about 1.5 ms,
the whole load (check, compile, self test) about 2.3 ms. The module is 171,858 bytes (73,199 gzip). The honest reason to have the core is the second implementation of the
contract kept equal by the differential test, not speed.

## CSP: the one added source

Measured with `tools/csp_wasm_probe.py` (headless Chrome, the real header of the page), 7 variants:

| Policy | Violations | Result |
|---|---|---|
| the real policy (nonce and `'wasm-unsafe-eval'`) | 0 | **the core runs**, right answers |
| the real policy, file served as `text/plain` | 0 | runs through the fallback `arrayBuffer()` |
| the real policy, then `eval('1+1')` and `new Function` | 2 | **both refused** |
| the same policy **without** `'wasm-unsafe-eval'` | 1 (`script-src wasm-eval`) | **refused** with `CompileError`: the page falls back to JavaScript |
| `'strict-dynamic'` instead of the token | 1 | refused |
| `'unsafe-eval'` instead of the token | 0 | runs, but opens `eval` and `Function`: far too broad |
| module script without its nonce | 1 | refused: the nonce rule is untouched |

The addition is its own commit (`CSP: add wasm-unsafe-eval to script-src of the graph page, nothing else`; a later commit only rewrites a comment). `tests/test_w3d_csp_wasm.py`
pins the policy string as the old policy plus exactly that source, and runs the table above in Chrome. To take it back: revert that commit; the page then falls back to
JavaScript (`data-core-reason` is `compile`, tested by the real page run).

## Open points

* The privacy gate G0 of the release accepts only text files and PNG pictures; `gehirn-core.wasm` (the one binary) needs an entry in `RELEASE-DATEIEN.txt` and a decision.
* `NOTICE` names what the compiled module contains (parts of the Rust standard library); the exact third-party texts should be compared with the toolchain before publishing.
* `docs/evidence/facts.json` and the numbers in the pages with fact markers are measured over the whole integrated tree, not here; the integration remeasures them.
* The wasm file is built by `core/vendor.sh`, not by the suite: after a change of the Rust code run it and update the pins in the same commit.

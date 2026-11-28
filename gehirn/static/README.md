# gehirn/static -- the scripts of the graph page

Served by `gehirn.server` under `/gehirn/<name>`, and only the names in `gehirn.boards.STATIC`. The page loads both with an SRI hash
(`integrity="sha384-..."`) and a CSP nonce; `force-graph.min.js` is additionally pinned by its sha256 in `gehirn/boards.py`
(`FORCE_GRAPH_SHA256`) -- a file that does not match is never served and the page shows the boards without the graph.

| File | Version | Licence | Source | sha256 |
|---|---|---|---|---|
| `force-graph.min.js` | force-graph 1.52.0 (vasturiano), `dist/force-graph.min.js`, unchanged | MIT (`LICENSE-force-graph.txt`); the bundle holds 28 more packages (MIT, ISC, one BSD-3-Clause), named with version and licence in `NOTICE` | registry.npmjs.org/force-graph/-/force-graph-1.52.0.tgz | see `SHA256SUMS` |
| `i18n.js` | own code: the language switch (DE / EN buttons, `window.gehirnLang`, event `gehirn:langchange`, cookie and storage `gehirn_lang`) | AGPL-3.0-or-later (like the repo) | this repository | changes with the code; the SRI hash is computed at load |
| `gehirn.js` | own code: three views, typed lines, hover tooltip, legend filter, rotation | AGPL-3.0-or-later (like the repo) | this repository | changes with the code; the SRI hash is computed at load |
| `core-bridge.js` | own code: loads the Rust core, checks its sha256 pin before compiling, falls back to JavaScript | AGPL-3.0-or-later | this repository | changes with the code; the SRI hash is computed at load |
| `gehirn-core.js` | own code: the small shell around the wasm file (copy of `core/gehirn-core.js`, a test checks they are equal) | AGPL-3.0-or-later | this repository | changes with the code |
| `gehirn-core.wasm` | own code, compiled from `core/gehirn-core` (Rust, no dependencies) by `core/vendor.sh`; no imports; reproducible build | AGPL-3.0-or-later | this repository | see `SHA256SUMS`; pinned in `gehirn/boards.py` (`CORE_WASM_SHA256`) and in `core-bridge.js` |

The source release does not contain `gehirn-core.wasm`; it is built with `core/vendor.sh`. There, check the shipped files with
`sha256sum -c --ignore-missing SHA256SUMS`.

## Check of force-graph 1.52.0

* The tarball was fetched into an empty folder; its sha512 equals the registry's `dist.integrity`
  (`sha512-0fpxrZzW6qwm9zM7wgh54d7GbxQfQSDV71I0apo+75PVYQPpPHGVPQFLsE9WAu+hOS4VdLd53g0Hua/bxDJKSg==`).
* The licence is MIT, Copyright (c) 2018 Vasco Asturiano.
* The bundle is 173 081 bytes. Searched for in the bundle: `fetch(`, `XMLHttpRequest`, `WebSocket`, `eval(`, `new Function`, `importScripts`,
  `Worker(`, `sendBeacon`, `localStorage`, `document.cookie`: 0 hits each. The `http(s)://` strings are XML namespace names and the version
  comment, no address that is fetched. `Function("return this")()` (lodash) is only reached when neither `globalThis` nor `self` exist, which
  never happens in a browser, so a CSP without 'unsafe-eval' holds.
* `innerHTML` occurs 8 times: the d3 selection `.html()`, the tooltip renderer and the container reset. The tooltip renders `nodeLabel` /
  `linkLabel` as HTML -- `gehirn.js` sets both to `() => null` and draws its own tooltip with `textContent`.
* The bundle injects one `<style>` element (cursor rules): allowed by the page's `style-src 'unsafe-inline'`.

## Update

Never by hand-editing. A new version needs a new check (same steps), a new `FORCE_GRAPH_SHA256` in `gehirn/boards.py`, a new `SHA256SUMS`
and a green test of the pinned hash.

## 360-degree turn (`gh-turn`, `gh-turn-auto`)

The graph can be turned all the way round. Two controls in the `.gh-controls` bar:

* **Slider `#gh-turn`** (range 0-360, step 1): an absolute angle. Dragging turns the graph by the difference.
* **Button `#gh-turn-auto`** ("Rotate"): turns slowly (12 degrees per second, `requestAnimationFrame`, one frame capped at 0.1 s so that a
  paused tab does not jump). It is never started by itself. With `prefers-reduced-motion: reduce` the button is hidden and only the slider
  remains. The slider follows the auto turn.

The **coordinates** are rotated (`rotatePositions`, a pure function at the top of `gehirn.js`), not the canvas: a canvas or CSS rotation would
not turn force-graph's shadow canvas that does the hit-testing, and clicks would land beside the points. Everything that holds a position turns
around the origin together: `x/y`, `vx/vy`, `fx/fy` (only when set), `rx/ry` (the rings view) and the topic anchors. Rings and the centre are
invariant under the turn, so the three views stay consistent after a view change. The current angle is on `#gh-graph` as `data-turn`.

## three.js r180 (the 3D view, `brain3d.js`)

Served as ES modules: `<script type="module" src integrity nonce>` for `brain3d.js`; it imports `./three.module.js` (which imports
`./three.core.js`) and `./OrbitControls.js` by relative path, so the nonce of the module tag carries over (measured, `docs/CSP-3D.md`). The page
writes the module tag only if all four files pass their pin (`boards.THREE_MODULE_SHA256`, `THREE_CORE_SHA256`, `ORBIT_CONTROLS_SHA256`).

| File | Source | Licence | Change |
|---|---|---|---|
| `three.module.js` | npm `three@0.180.0`, `build/three.module.js` | MIT (`LICENSE-three.txt`) | none |
| `three.core.js` | same tarball, `build/three.core.js` | MIT | none |
| `OrbitControls.js` | same tarball, `examples/jsm/controls/OrbitControls.js` | MIT | one line: `} from 'three';` became `} from './three.module.js';` |
| `brain3d.js` | own code | AGPL-3.0-or-later | -- |

Check (tests/test_w3d_render.py repeats the greps): the tarball was fetched into an empty folder; its sha512 equals the registry's `dist.integrity`
(`sha512-o+qycAMZrh+TsE01GqWUxUIKR1AL0S8pq7zDkYOQw8GqfX8b8VoCKYUoHbhiX5j+7hr8XsuHDVU6+gkQJQKg9w==`). `three.module.js` and `three.core.js` are
used unchanged; `OrbitControls.js` imports the library by the bare name `three`, which a browser cannot resolve here, so it is patched in the one line above (sha256 of the original `b97879c7...`, of the shipped file `06864a0f...`, both in
`NOTICE`). Searched for in all three files: `eval(`, `new Function`, `importScripts`, `WebSocket`, `sendBeacon`, `localStorage`, `document.cookie`,
`innerHTML`, `Worker(`: 0 hits each. `fetch(` occurs 3 times and `XMLHttpRequest` 4 times in `three.core.js`, all in the loaders of the library
(`FileLoader`, `ImageBitmapLoader`), which `brain3d.js` never calls; the policy allows `connect-src 'self'` only. `Function(` occurs 6 times in
`three.module.js` as part of the names `getTexelEncodingFunction` and `getToneMappingFunction`, not as a constructor call.

Update: never by hand-editing; same steps, new pins in `gehirn/boards.py`, new `SHA256SUMS`, `NOTICE`, and the green test of the pins.

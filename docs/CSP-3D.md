# Loading three.js under the nonce-only policy (measured)

**Result: yes.** three.js needs no change to the policy of the graph page (`script-src 'nonce-...'`; no `'self'`, no `'strict-dynamic'`, no `'unsafe-inline'`,
no `'unsafe-eval'`). Since the Rust core (commit 62281f2, [core/README.md](../core/README.md) "CSP") the page also carries the one source `'wasm-unsafe-eval'`,
which allows compiling WebAssembly and nothing else. Measured with headless Chrome 156 by `tools/csp_probe.py` (the policy
header comes from the real `gehirn.server.csp`). The probe counts the page's own `securitypolicyviolation` events:

| variant | meaning | violations |
|---|---|---|
| `module-relative` | `<script type="module" nonce src>` imports `./three.module.js` (which imports `./three.core.js`); also a dynamic `import()` and a WebGL context | 0 |
| `module-importmap-orbit` | an inline `<script type="importmap" nonce>` plus the same module importing `three` and `OrbitControls.js` | 0 |
| `control-no-nonce` | the module tag WITHOUT its nonce | 1 (blocked) |
| `control-importmap-no-nonce` | the import map WITHOUT its nonce; `import 'three'` then fails | 1 (blocked) |

So the nonce on the first module tag carries over to everything that module imports, and an import map with the nonce is accepted. The controls prove the
counter is not blind. Run: `python3 tools/csp_probe.py --three-dir DIR` (DIR holds `three.module.js`, `three.core.js`, `OrbitControls.js`); exit 0 means the table above holds.

## What this means for the code

* **Nothing to change in the CSP.** The file names are listed in `MODULE_SCRIPTS` and `MODULE_DEPS` in `gehirn/server.py`; `graph_page` writes the module tags with SRI and the nonce
  only if every file passes `boards.static_asset` (its pin).
* **Pins.** `boards.STATIC` lists `three.module.js`, `three.core.js` and `OrbitControls.js`, each with the sha256 of the shipped file; a file that does not match is not served.
  `three.core.js` is larger than 1 MiB (1 403 455 bytes in r180), so the cap for it is 2 MiB (`STATIC_MAX_BY_NAME`); the default stays 1 MiB.
* **SRI covers only the tag.** Files that a module imports are not checked by the browser against an integrity value (only the server's pin guards them).
* **`OrbitControls.js` of the npm package imports the bare name `'three'`** (`} from 'three';`). A browser cannot resolve a bare name without an import map, and the
  page has none. Two ways: patch that one line to `./three.module.js` when vendoring (done; the sha256 of the original and of the shipped file are in `NOTICE` and
  `gehirn/static/SHA256SUMS`), or add the import map entry `"three": "<served three.module.js>"` with the nonce (this is what the probe measured).
* **Import map and `connect-src`.** The page needs an inline import map with the nonce only for the second way; the policy does not change either way.
* Vendored r180 files (strand S-A): taken from the npm tarball `three-0.180.0.tgz` (its sha512 equals the registry's `dist.integrity`), MIT, "Copyright 2010-2025 Three.js Authors".
  `three.module.js` sha256 `c8211c69345d2e9949dc7a8ac969380497aa0600a5a8ac6a459c8cd02dd9cb8a` (603 113 B) and
  `three.core.js` sha256 `eb077d2417f61d3e6d9264c317cabc4ea35769ed6b0ab533067292a550784c20` (1 403 455 B) are unchanged;
  `OrbitControls.js` is patched in the one import line (original `b97879c748170baadeb3fb84cea1ffdf4674e283dc06042f34e2acb95a76042c`, shipped
  `06864a0fcb647730bfbc690b6c25a121199d716a3e299a40158509cbd247c3bf`); `LICENSE-three.txt` sha256 `bfe119ea4fd413f5f7ca3fcd63adb0c4a073ed39daa2fe7d3e6b769e21272601`.
  The pins are in `gehirn/boards.py`; the review of the files is in `gehirn/static/README.md`.

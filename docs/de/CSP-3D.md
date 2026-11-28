[English](../CSP-3D.md) · **Deutsch** <!--lang-->

# three.js unter der reinen Nonce-Policy laden (gemessen)

**Ergebnis: ja.** three.js braucht keine Änderung der Policy der Graph-Seite (`script-src 'nonce-...'`; kein `'self'`, kein `'strict-dynamic'`, kein `'unsafe-inline'`,
kein `'unsafe-eval'`). Seit dem Rust-Kern (Commit 62281f2, [core/README.md](../../core/README.md) „CSP“) trägt die Seite zusätzlich die eine Quelle `'wasm-unsafe-eval'`,
die das Übersetzen von WebAssembly erlaubt und sonst nichts. Gemessen mit Headless-Chrome 156 durch `tools/csp_probe.py` (die Kopfzeile der Policy
kommt aus dem echten `gehirn.server.csp`). Die Probe zählt die eigenen `securitypolicyviolation`-Ereignisse der Seite:

| Variante | Bedeutung | Verstöße |
|---|---|---|
| `module-relative` | `<script type="module" nonce src>` importiert `./three.module.js` (das `./three.core.js` importiert); außerdem ein dynamisches `import()` und ein WebGL-Kontext | 0 |
| `module-importmap-orbit` | ein Inline-`<script type="importmap" nonce>` plus dasselbe Modul, das `three` und `OrbitControls.js` importiert | 0 |
| `control-no-nonce` | das Modul-Tag OHNE seine Nonce | 1 (blockiert) |
| `control-importmap-no-nonce` | die Import-Map OHNE ihre Nonce; `import 'three'` scheitert dann | 1 (blockiert) |

Die Nonce am ersten Modul-Tag gilt also für alles, was dieses Modul importiert, und eine Import-Map mit Nonce wird akzeptiert. Die Kontrollen beweisen, dass der
Zähler nicht blind ist. Ausführen: `python3 tools/csp_probe.py --three-dir DIR` (DIR enthält `three.module.js`, `three.core.js`, `OrbitControls.js`); Exit 0 heißt, die Tabelle oben gilt.

## Was das für den Code bedeutet

* **An der CSP ist nichts zu ändern.** Die Dateinamen stehen in `MODULE_SCRIPTS` und `MODULE_DEPS` in `gehirn/server.py`; `graph_page` schreibt die Modul-Tags mit SRI und der Nonce nur,
  wenn jede Datei `boards.static_asset` besteht (ihre Festlegung).
* **Festlegungen.** `boards.STATIC` listet `three.module.js`, `three.core.js` und `OrbitControls.js`, jede mit dem sha256 der ausgelieferten Datei; eine Datei, die nicht passt, wird nicht ausgeliefert.
  `three.core.js` ist größer als 1 MiB (1 403 455 Bytes in r180), deshalb liegt die Obergrenze dafür bei 2 MiB (`STATIC_MAX_BY_NAME`); die Voreinstellung bleibt 1 MiB.
* **SRI deckt nur das Tag ab.** Dateien, die ein Modul importiert, prüft der Browser nicht gegen einen Integritätswert (nur die Festlegung des Servers schützt sie).
* **`OrbitControls.js` aus dem npm-Paket importiert den nackten Namen `'three'`** (`} from 'three';`). Ein Browser kann einen nackten Namen ohne Import-Map nicht auflösen, und die
  Seite hat keine. Zwei Wege: diese eine Zeile beim Mitliefern auf `./three.module.js` ändern (so gemacht; der sha256 des Originals und der ausgelieferten Datei steht in `NOTICE` und
  `gehirn/static/SHA256SUMS`), oder den Import-Map-Eintrag `"three": "<served three.module.js>"` mit der Nonce ergänzen (das hat die Probe gemessen).
* **Import-Map und `connect-src`.** Die Seite braucht nur für den zweiten Weg eine Inline-Import-Map mit Nonce; die Policy ändert sich in beiden Fällen nicht.
* Mitgelieferte r180-Dateien (Strang S-A): aus dem npm-Tarball `three-0.180.0.tgz` (sein sha512 gleicht dem `dist.integrity` der Registry), MIT, „Copyright 2010-2025 Three.js Authors“.
  `three.module.js` sha256 `c8211c69345d2e9949dc7a8ac969380497aa0600a5a8ac6a459c8cd02dd9cb8a` (603 113 B) und
  `three.core.js` sha256 `eb077d2417f61d3e6d9264c317cabc4ea35769ed6b0ab533067292a550784c20` (1 403 455 B) sind unverändert;
  `OrbitControls.js` ist in der einen Importzeile geändert (Original `b97879c748170baadeb3fb84cea1ffdf4674e283dc06042f34e2acb95a76042c`, ausgeliefert
  `06864a0fcb647730bfbc690b6c25a121199d716a3e299a40158509cbd247c3bf`); `LICENSE-three.txt` sha256 `bfe119ea4fd413f5f7ca3fcd63adb0c4a073ed39daa2fe7d3e6b769e21272601`.
  Die Festlegungen stehen in `gehirn/boards.py`; die Durchsicht der Dateien steht in `gehirn/static/README.md`.

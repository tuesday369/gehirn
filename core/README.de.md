# core/ -- der Rust-Kern der Leitstelle

Stand: **gebaut, gemessen und an die 3D-Ansicht angeschlossen, mit den JavaScript-Fassungen als Rückfall.** Die Seite lädt `gehirn/static/gehirn-core.wasm` vom eigenen
Ursprung, prüft die sha256 gegen einen Pin, bevor sie das Modul übersetzt, und nutzt den Kern für die Lage der Neuronen und für die Feuer-Logik; geht etwas schief, läuft
derselbe Code wie vorher (`static/brain3d.js`, `static/firing.js`) und zeichnet dasselbe Bild. Projektregel: Kerne in Rust, Python und JavaScript nur als Kleber.

## Was hier liegt

| Pfad | Was |
|---|---|
| `gehirn-core/` | die Crate (Rust 2021, **keine Abhängigkeiten**): `layout`, `firing`, `events`, `sha256`, `json`, `api` (ein Einstieg), `ffi` (die wasm-Exporte) |
| `gehirn-core.js` | die ganze JavaScript-Hülle um die wasm-Datei (kein wasm-bindgen, kein erzeugter Kleber) |
| `vendor.sh` | baut das Modul und kopiert es mit seiner Hülle nach `gehirn/static/` (reproduzierbare Bytes: ein geänderter Pin heißt geänderter Code) |
| `build.sh`, `diff.sh`, `gehirn-core/rotprobe.sh` | Bau (nativ und wasm), der ganze Abnahmelauf, die Rotprobe des Rust-Codes |
| `tools/gen_corpus.py`, `tools/wasm_diff.mjs` | der Testkorpus (Zufallseingaben mit den Antworten der Referenzen) und der Differenztest des wasm-Moduls in node |
| `tools/csp_wasm_probe.py`, `tools/core_page_probe.py` | die Seitenregel in Headless-Chrome und die echte `/gehirn`-Seite mit dem Kern (aktiv, und sechs Wege zum Rückfall) |
| `tools/layout_bench.mjs`, `tools/bench_page.py` | Geschwindigkeit von `layoutAll`: JavaScript gegen den Kern, in node und in Chrome |
| `tools/brain3d_vs_core.mjs` | zur Information: `static/brain3d.js` gegen den Kern |

Die Seitenseite liegt in `gehirn/static/core-bridge.js` (Lader, Pin-Prüfung, Engine, Feed) und im DOM-Teil von `static/brain3d.js`; die Tests sind
`tests/test_w3d_core_bridge.py`, `tests/core_bridge_node_test.mjs`, `tests/test_w3d_csp_wasm.py` und die Mutationsprobe `tests/mutation_probe_core_bridge.py`.

## Wie die Seite den Kern nutzt

1. `brain3d.js` importiert `core-bridge.js` dynamisch (der reine Teil bleibt allein importierbar) und bittet es um eine **Engine**.
2. Der Lader holt `gehirn/gehirn-core.wasm` (gleicher Ursprung, Zugangsdaten, kein Cache), weist eine falsche Größe ab, berechnet die sha256 und vergleicht sie mit dem Pin,
   **bevor irgendetwas übersetzt wird**, lädt die Hülle, übersetzt, instanziiert und fährt einen Selbsttest mit bekannter Antwort (`sha256("abc")`).
3. Die Engine leitet `layoutAll` und die Feuer-Funktionen an den Kern und, fehlt der Kern oder wirft er einen Fehler, an die JavaScript-Fassung (ein Zähler sagt, wie oft).
4. Solange die 3D-Ansicht offen und der Tab sichtbar ist, fragt die Seite alle 5 s `pulse.json`; die Engine macht aus zwei Antworten Blitze (`spikesFrom`, `present`; höchstens
   3 Blitze pro Sekunde, reduzierte Bewegung gibt ruhige Marken) und `window.gehirn3d.pulse` zeichnet sie.

`data-core` an `#gh-3d` sagt, welche Engine läuft (`wasm` oder `js`), `data-core-reason` warum nicht (nie als Text gezeigt):

| Grund | Ursache |
|---|---|
| `fetch` | die Datei war nicht zu holen (nicht ausgeliefert, etwa weil der eigene Pin des Servers eine geänderte Datei abgewiesen hat) |
| `size` | leer oder größer als 1 MiB |
| `hash` | die sha256 ist nicht die angeheftete: nichts wird übersetzt |
| `import` | die Hülle war nicht zu laden |
| `compile` | der Browser hat das Modul abgelehnt (kein WebAssembly, oder die Seitenregel kennt `'wasm-unsafe-eval'` nicht) |
| `selftest` | das Modul lud, beantwortete die bekannte Frage aber falsch |
| `timeout` | ein Schritt dauerte länger als 4 s |
| `bridge` | `core-bridge.js` selbst war nicht zu laden: die Seite läuft auf ihrem eigenen JavaScript, ohne den Feuer-Feed |

Der Pin steht an vier Stellen gleich (`gehirn/static/gehirn-core.wasm`, `gehirn/boards.py`, `gehirn/static/core-bridge.js`, `gehirn/static/SHA256SUMS`); ein Test vergleicht sie.
Der Server liefert die Datei als `application/wasm` und nur unter ihrem Pin (eine geänderte Kopie ist ein 404).

## Die drei Teile und ihre Referenzen

* **`layout`** = Vertrag `brain-layout.v1` (`docs/BRAIN-LAYOUT.md`). Referenz: `tools/brain_layout_ref.py`. Gleiche Konstanten, gleiche Reihenfolge jeder
  Gleitkomma-Rechnung, eigenes SHA-256, und `round9` = Pythons `round(x, 9)`. `layout_all` ist der Kleber aus `static/brain3d.js::layoutAll`.
* **`firing`** = Plan Abschnitt 3.2. Referenz: `static/firing.js` (Strang S-B): `spikes_from`, `limit`, `present`, `decay`, `halo`, `active_pulses`, `needs_frame`.
* **`events`** = Schema `gehirn-event.v1` (`docs/EVENTS.md`). Referenz: `gehirn.events.validate_event` nach `json.loads`.

Das wasm-Modul exportiert `gc_version`, `gc_in`, `gc_op`, `gc_out_ptr`, `gc_out_len` und seinen Speicher, hat **keine Importe** und nimmt und gibt JSON-Text. Die Wurzel der Crate sagt
`#![deny(unsafe_code)]`, jedes Logikmodul `#![forbid(unsafe_code)]`; `ffi.rs` ist nur deshalb ausgenommen, weil jeder `#[no_mangle]`-Export die Lint-Warnung auslöst, und enthält keinen `unsafe`-Block.

## So läuft es

```
core/vendor.sh                                  # Modul bauen und einbinden (druckt die neue sha256; die Pins müssen sie tragen)
core/diff.sh [LOGDIR]                           # cargo test, wasm-Bau, wasm-Differenz auf DEMSELBEN Korpus, Regelprobe
core/gehirn-core/rotprobe.sh                    # 24 Mutanten des Rust-Codes
python3 tools/core_page_probe.py --out DIR      # die echte Seite: Kern aktiv, sechs Wege zum Rückfall
python3 -m tests.mutation_probe_core_bridge --browser   # 18 Mutanten der Anbindung
python3 core/tools/bench_page.py                # Geschwindigkeit von layoutAll in Chrome (node: node core/tools/layout_bench.mjs)
```

Nie im Baum bauen: `tests/test_no_private_addresses.py` geht durch jede Datei, ein Ordner `target/` dort macht die Suite rot. Die Skripte benutzen ein Zielverzeichnis außerhalb.

## Was gemessen wurde

Bau am 25.10.2026, rustc 1.98.1, node 22.22.1, Chrome 156, eine Maschine, Software-Rendering (auf dieser Seite ist nirgends eine Grafikkarte beteiligt).

| Prüfung | Ergebnis |
|---|---|
| `cargo test --offline --locked` | **38 von 38** |
| Differenztest, nativ und wasm, gegen die Referenzen (Python und node), ein Korpus | **0 Unterschiede in je 24.311** Zufallsfällen (Layout bit-gleich, nur `halo` innerhalb 1e-12) |
| Rotprobe des Rust-Codes | **24 von 24** Mutanten rot |
| Node-Prüfungen der Brücke (`tests/core_bridge_node_test.mjs`) | **13 von 13 Prüfungen**: jeder Fehler des Laders fällt mit eigenem Grund zurück, eine geänderte Datei wird vor dem Übersetzen abgewiesen, die Engine mit und ohne Kern liefert gleiche Lagen (60 Graphen) und gleiche Feuerfolgen (120) |
| die echte Seite (`tools/core_page_probe.py`) | **51 von 51 Prüfungen**: Kern aktiv mit 0 CSP-Verstößen; das Bild (die Bildschirmposition jedes Neurons) ist in allen 5 Rückfall-Läufen gleich |
| Mutationsprobe der Anbindung | **18 von 18** Mutanten rot (Rückfall, Pin-Prüfung, Engine, Auslieferung, Regel, Chrome, echte Seite) |
| ganze Python-Suite auf diesem Zweig | **522 von 522 Tests, 0 übersprungen** |

### Geschwindigkeit von `layoutAll` (ein Hinweis, kein Befund)

40 Läufe je Fall nach 5 Aufwärmläufen, abwechselnd, Median / P90 in ms, der Kern einschließlich JSON hin und zurück. n = 40 je Fall und eine Maschine liegen unter dem Messstandard des Projekts,
und layoutAll ist reine Arithmetik: **die Zahlen sagen nichts über eine Grafikkarte oder andere Geräte.** Der Zeitgeber von Chrome ist auf 0,1 ms vergröbert.

| Punkte | node: JavaScript | node: Kern | Chrome: JavaScript | Chrome: Kern |
|---|---|---|---|---|
| 50 | 0,714 / 2,188 | 0,535 / 0,691 | 0,7 / 1,3 | 0,9 / 1,0 |
| 500 | 5,047 / 5,538 | 3,910 / 4,256 | 4,3 / 5,1 | 3,3 / 3,9 |
| 2000 | 18,533 / 19,577 | 14,609 / 15,093 | 17,5 / 21,5 | 11,9 / 13,2 |

Der Kern ist ab 500 Punkten 1,3- bis 1,5-mal so schnell und bei 50 nicht schneller (das Hin- und Herreichen kostet so viel wie die Arbeit). Startkosten einmal je Seitenaufruf: Pin-Prüfung etwa 1,5 ms,
das ganze Laden (Prüfung, Übersetzen, Selbsttest) etwa 2,3 ms. Das Modul hat 171.858 Bytes (73.199 gzip). Der ehrliche Grund für den Kern ist die zweite Umsetzung des
Vertrags, die der Differenztest gleich hält, nicht die Geschwindigkeit.

## CSP: die eine hinzugefügte Quelle

Gemessen mit `tools/csp_wasm_probe.py` (Headless-Chrome, der echte Kopf der Seite), 7 Varianten:

| Regel | Verstöße | Ergebnis |
|---|---|---|
| die echte Regel (Nonce und `'wasm-unsafe-eval'`) | 0 | **der Kern läuft**, richtige Antworten |
| die echte Regel, Datei als `text/plain` ausgeliefert | 0 | läuft über den Rückfall `arrayBuffer()` |
| die echte Regel, danach `eval('1+1')` und `new Function` | 2 | **beide abgewiesen** |
| dieselbe Regel **ohne** `'wasm-unsafe-eval'` | 1 (`script-src wasm-eval`) | **abgewiesen** mit `CompileError`: die Seite fällt auf JavaScript zurück |
| `'strict-dynamic'` statt des Tokens | 1 | abgewiesen |
| `'unsafe-eval'` statt des Tokens | 0 | läuft, öffnet aber `eval` und `Function`: viel zu breit |
| Modul-Skript ohne seine Nonce | 1 | abgewiesen: die Nonce-Regel bleibt unberührt |

Die Ergänzung ist ein eigener Commit (`CSP: add wasm-unsafe-eval to script-src of the graph page, nothing else`; ein späterer Commit schreibt nur einen Kommentar um). `tests/test_w3d_csp_wasm.py`
heftet die Regelzeile als die alte Regel plus genau diese Quelle an und fährt die Tabelle oben in Chrome. Zurücknehmen: diesen Commit zurückdrehen; die Seite fällt dann auf
JavaScript zurück (`data-core-reason` ist `compile`, getestet im Lauf der echten Seite).

## Offene Punkte

* Das Datenschutz-Tor G0 des Releases lässt nur Textdateien und PNG-Bilder zu; `gehirn-core.wasm` (die eine Binärdatei) braucht einen Eintrag in `RELEASE-DATEIEN.txt` und eine Entscheidung.
* `NOTICE` nennt, was das übersetzte Modul enthält (Teile der Rust-Standardbibliothek); die genauen Fremdtexte sollten vor der Veröffentlichung mit der Toolchain verglichen werden.
* `docs/evidence/facts.json` und die Zahlen in den Seiten mit Fakten-Markern werden über den ganzen zusammengeführten Baum gemessen, nicht hier; die Integration misst sie neu.
* Die wasm-Datei baut `core/vendor.sh`, nicht die Suite: nach einer Änderung des Rust-Codes ausführen und die Pins im selben Commit nachziehen.

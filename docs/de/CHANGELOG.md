[English](../../CHANGELOG.md) · **Deutsch** <!--lang-->

# Changelog

Alle nennenswerten Änderungen dieses Projekts stehen hier. Das Format folgt [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
und das Projekt benutzt [Semantic Versioning](https://semver.org/), sobald es die Preview verlässt.

## 0.1.0 (Preview)

Erste öffentliche Version. Sie ist ein verkleinerter, bereinigter Auszug aus einem Werkzeug, das täglich privat im Einsatz war; alles Private
wurde weggelassen, die verbliebenen Teile wurden mit ihren Tests übernommen, und die Daten, die man in der Demo sieht, sind erfunden.

### Hinzugefügt

- Die Plan-Karte: Wer im Graphen einen Plan auswählt, sieht im vorhandenen Auswahlfeld 14 Felder (Was, Wo, Wann, Wer, Woher, Wozu, Wie verknüpft, Wie weit, Wohin,
  Wie viel, Wann fertig, Wie sicher, Was dagegen, Was fehlt), jedes als bekannt, unbekannt, nicht zutreffend, veraltet oder widersprüchlich, mit der Zeile, aus der es
  gelesen wurde. Nur lesend, von `/gehirn/card/<point id>.json` (Schema `object-card.v1`); die Zeilen stehen in [der Methode](METHOD.md#referenz-der-ordner-den-gehirn-liest). Der Ordner
  `inputs/<plan>/` wird nach Dateinamen gezählt und nie geöffnet; `Visibility: withheld` lässt den Plan selbst ganz weg (kein Punkt, keine Linie, keine Zählung, keine Karte); eine Erwähnung von ihm im Text eines anderen Plans, der gezeigt wird, bleibt sichtbar (die bekannte Grenze in der Methode).
- `python3 -m gehirn demo [--live] [--seed N]`: baut ein erfundenes Projekt in einem temporären Ordner, liefert es aus und löscht es beim Beenden.
  `--live` simuliert Agenten, die Heartbeat-Zeilen schreiben, von denen einer verstummt.
- `python3 -m gehirn serve --root DIR [--port N]`: derselbe Viewer für einen eigenen Ordner im dokumentierten Aufbau.
- `python3 -m gehirn doctor [--root DIR]`: Python-Version, Ablehnung anderer Adressen als Loopback, Skript-Hashes, lesbarer Ordner; gibt `SKIPPED` statt `OK`
  aus für alles, was nicht geprüft werden konnte.
- Seiten: Start, Wand der laufenden Aufgaben mit Heartbeat-Lampen (`/arms`), Countdown (`/countdown`), Graph mit Boards (`/gehirn`),
  sechs Ansichtsmodi.
- Das 3D-Gehirn, eine vierte Ansicht auf `/gehirn` ([Vertrag für den Aufbau](BRAIN-LAYOUT.md)): zwei Hemisphären mit einem Spalt, jede Aufgabe ein Neuron in der Rinde, Regeln, Themen,
  Repositories und Pläne tiefer darin; Drehen und Zoomen mit Maus, Berührung oder Tastatur; eine Liste aller Neuronen als gleichwertige Alternative; ein Schalter *Privacy view*, der Namen durch neutrale
  Bezeichnungen ersetzt; standardmäßig der ruhige Arbeitsmodus, ein *Immersivmodus* (das Gehirn als Hologramm) nur auf Wunsch, *Animationen aus* und eine Qualitätswahl
  (automatisch, hoch, mittel, niedrig); bei verstecktem Tab wird nichts gezeichnet; die flachen Ansichten bleiben und sind der Rückfall ohne WebGL. three.js r180 und `OrbitControls` (MIT) sind mitgeliefert und festgelegt.
- Feuern: Ein Neuron feuert, wenn sein Agent ein Lebenszeichen, einen Schritt, einen Commit oder ein Gate-Ergebnis schreibt oder wenn sich seine Lampe ändert; höchstens drei Blitze pro Sekunde, keine bei
  reduzierter Bewegung. Die Seite fragt alle 5 Sekunden `/gehirn/pulse.json` ab.
- Das Coding-Fenster: die Schritte einer Aufgabe und ihr letzter Diff, nur lesend und geschwärzt, aus `/gehirn/work/<id>.json`; ein Ring der sechs Gates um das Neuron, mit der Stärke des
  Nachweises hinter jedem einzelnen.
- Der Ereignisstrom `events.jsonl` (Schema `gehirn-event.v1`, [Format](EVENTS.md)) und der eine Befehl, der ihn schreibt, `python3 -m gehirn event`; `contrib/git-post-commit`
  und `contrib/claude-code-hook.py` als Beispiele.
- Dokumentation: [Wörter und Daten](WORDS.md), [Gehirn-Aufbau](BRAIN-LAYOUT.md), [Ereignisstrom](EVENTS.md), [CSP für three.js](CSP-3D.md) und der Abschnitt
  „Agenten anschließen“ in der [README](../../README.de.md#agenten-anschließen).
- Werkzeuge: `tools/brain_layout_ref.py` (die Formel des Aufbaus als Code, gegen ihre Golden-Datei) und `tools/csp_probe.py` (three.js unter der Nonce-Policy, mit Kontrollen).
- Sprache: jede Seite auf Englisch und Deutsch, mit einem Umschalter DE | EN im Kopf jeder Seite; die Wahl steht im Cookie `gehirn_lang`
  (nur der Umschalter setzt es). Browser-Proben in Headless-Chrome: `tools/brain3d_probe.py` (die 3D-Ansicht), `tools/workwin_browser_probe.py` (das Coding-Fenster),
  `tools/lang_probe.py` (der Umschalter) und `tools/integration_probe.py` (die ganze Seite mit der Live-Demo: Feuern, Gate-Ringe, ein Klick, der das Coding-Fenster öffnet,
  Blickschutz, Deutsch).
- Die Schwärzung (verbergen vor dem Zeigen, verbergen vor dem Kürzen), der nur auf Loopback lauschende Server mit Token-Session und Content Security
  Policy mit Nonce, die Collectors, der Graph.
- Demo: Ereignisströme, Diffs und Gate-Dateien für die erfundenen Aufgaben; `--live` fügt Schritte, Commits und Gate-Wechsel hinzu.
- Dokumentation: [README](../../README.de.md), [Methode](METHOD.md), [Architektur](ARCHITECTURE.md), [Demo](DEMO.md),
  [Sicherheit](SECURITY.md).
- Werkzeuge: `tools/facts.py` (jede gemessene Zahl in der Doku stammt aus einer an den Code gebundenen Messung),
  `tools/check_links.py`, `tools/redaction_cases.py` (die Tabelle der bekannten Schwärzungslücken gegen den Code), `tools/screenshots.py`,
  `tools/docs_selftest.py` (jedes davon an einem absichtlich eingesetzten Fehler scheitern gesehen).
- Tests: eine Suite mit einem festgehaltenen Soll und drei Mutationsproben (Demo, Graph-Seite, Schwärzung und Server). Die Suite braucht keine private Datei.
- `tools/blocklist_scan.py`: vergleicht fünf Quelldateien mit einer privaten Wortliste außerhalb des Repositorys (`GEHIRN_BLOCKLIST`); sagt ohne Liste „nicht geprüft“ (Exit 2),
  nennt bei einem gelisteten Wort nur die Datei und eine Zahl (Exit 1), nie das Wort. `tests/test_blocklist_decoy.py` belegt das mit einer erfundenen Liste.
- `tools/embedded_scan.py`: liest, was ein Textscanner nicht lesen kann: Base64 in Textdateien (dekodiert und mit den Schwärzungsregeln geprüft) und das WebAssembly-Modul (Pin, keine Importe, erwartete Exporte, Zeichenketten und ein Neubau aus `core/`, der dieselben Bytes liefern muss); nennt Datei, Zeile und Klasse, nie einen Wert. `tests/test_embedded_scan.py` belegt das mit eingesetzten Fällen, `tests/mutation_probe_embedded.py` hat 20 Mutanten.

### Geändert gegenüber dem privaten Original

- Jeder sichtbare Text, jeder Kommentar und jeder Bezeichner der öffentlichen Schnittstelle ist englisch.
- Der Ordneraufbau und das Heartbeat-Wort sind englisch (`tasks/running/<name>/STATUS.md`, `ALIVE <date> <time>`).
- Die Routen sind englisch.
- Der Zugang erfolgt über einen Token, der bei jedem Start erzeugt und einmal ausgegeben wird.
- Die Wortlisten der Schwärzung enthalten allgemeine Kategoriewörter auf Englisch und Deutsch (nie Namen); das Original konnte außerdem eine Liste
  eigener Muster aus einer Datei laden, diese Version kann das nicht.

### Bekannte Lücken

- Schwärzungslücken sind in [SECURITY.md](SECURITY.md#die-schwärzung-ist-ein-hinweis-kein-beweis) aufgelistet und gemessen. Eine Reihe zusätzlicher Regeln
  des Originals (nationale Telefonnummern, Positionen mit einem Wort zwischen den Zahlen, Grad und Hemisphären-Buchstaben, Namen nach
  Familienwörtern, private Netzwerknamen und Adressen) ist noch nicht übernommen.
- Interne Namen, die noch deutsch sind: die Feldnamen der Daten zwischen den Collectors und den Seiten (`auftraege`, `zustand`,
  `lebt_alter_min`, `tafeln`, …), die CSS-Klassen und -Variablen des gemeinsamen Stylesheets (`kachel`, `leise`, `--bg` und so weiter) und
  die Namen von Testmethoden und -klassen. Die Umbenennung erfordert, dass Python-Code und Browser-Skript in einem Schritt geändert werden; sie ist
  für 0.2 geplant, mit einer geprüften Zuordnungstabelle und unveränderter Suite und unveränderten Proben vorher und nachher.
- Der Gate-Ring wird nur für eine Aufgabe gezeichnet, deren Branch genau `build/<task name>` heißt (oder bei der ein `gate`-Ereignis das Gate nennt); Gate-Dateien anderer Form brauchen einen Adapter.
- Kein Push-Strom. Die 3D-Ansicht fragt alle 5 Sekunden; die älteren Seiten aktualisieren sich, wenn eine Seite angefordert wird.
- Die Hooks wurden nur mit aufgezeichneten Eingaben und erfundenen Aufgaben geprüft. Der Claude-Code-Hook wurde nicht in einer laufenden Sitzung gemessen, und nichts wurde gegen Codex, agy,
  DeepSeek oder Qwen ausgeführt; für sie werden Werkzeugaufrufe nicht beobachtet, und jedes Neuron sagt das.
- Die 3D-Ansicht wurde in einem Headless-Browser ausprobiert, auch in der Größe eines Telefons mit emulierter Berührung; auf einer Reihe echter Geräte wurde sie nicht ausprobiert.
- Geplant, nicht gebaut: ein Replay des letzten Tages, eine Kontingent-Anzeige, ein Stopp-Knopf für Agenten (mit Absicht weggelassen: Er beendete das Versprechen, dass der Viewer nur liest), dieselbe
  3D-Ansicht in anderen Viewern, die den Vertrag für den Aufbau wiederverwenden.
- Der Zeitstempel eines Heartbeats hat keine Zeitzone; in der Stunde, in der die Uhren zurückgestellt werden, kann eine Restzeit um eine Stunde danebenliegen.
- Getestet nur mit CPython unter Linux.
- Die Versionsangabe in `gehirn/__init__.py` lautet noch `0.1.0.dev0`; sie wird auf `0.1.0` gesetzt, wenn das Release getaggt wird.

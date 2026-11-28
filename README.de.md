[English](README.md) · **Deutsch** <!--lang-->

*Deutsche Fassung der Dokumentation. Die Zahlen werden wie in der englischen Fassung gemessen und geprüft (`tools/facts.py check`, `tools/twins.py`); bei Abweichungen gilt der englische Text.* <!--lang-->

# gehirn

Ein nur lesender Leitstand für KI-Coding-Agenten, mit Nachweis-Gates statt „sieht grün aus“ und mit einem 3D-Gehirn, in dem jede laufende Aufgabe ein Neuron ist.

<table>
  <tr>
    <td width="50%"><a href="docs/de/DEMO.md"><img src="docs/img/gehirn.png" alt="Die Graph-Seite (Demo, englische Oberfläche): Pläne, Regeln, Repositories und Aufgaben als Graph, mit Boards für heute, den Countdown und das, was ein menschliches Eingreifen braucht"></a></td>
    <td width="50%"><a href="docs/de/DEMO.md"><img src="docs/img/arms.png" alt="Die Wand der laufenden Aufgaben (Demo, englische Oberfläche), gruppiert nach dem Alter des letzten Heartbeats"></a></td>
  </tr>
</table>

*Beide Bilder zeigen die eingebaute Demo, mit englischer Oberfläche und englischen Demo-Texten. Alles darin ist erfunden.*

**Was es ist.** gehirn ist eine kleine Webseite auf dem eigenen Rechner. Sie liest einen Ordner mit Plänen, Regeln, Aufgabenordnern
und Git-Repositories und zeigt, wie es um ein Projekt mit KI-Agenten steht: ein Graph dessen, was was erwähnt (flach oder als 3D-Gehirn, das man dreht und
zoomt), eine Wand der laufenden Aufgaben mit einer Lampe für das Alter des letzten Heartbeats (Lebenszeichens) jeder Aufgabe, ein Countdown und, je Aufgabe, ein nur lesendes
Fenster mit den Schritten und dem letzten Diff ihres Agenten. Es glaubt Dateien,
nicht Worten: Eine Lampe wird rot, wenn eine Aufgabe keine Heartbeat-Zeilen mehr schreibt, was auch immer ihre letzte Meldung sagt,
und was sich nicht feststellen lässt, zeigt es als unbekannt. Es liest nur, es lauscht ausschließlich auf `127.0.0.1`, es verbirgt
Schlüssel und Kontaktdaten, bevor es Text zeigt oder kürzt, und es braucht nichts außer Python.

**Wofür es da ist.** Man verfolgt damit die *eigenen* Agenten: Claude Code, Codex, agy, DeepSeek, Qwen oder jeden anderen, der eine Zeile in eine
Datei schreiben kann. Die Demo ist erfunden, das Werkzeug hat keinen Netzwerk-Client, und der eigene Ordner bleibt auf der eigenen Maschine. Wie ein Agent ins Bild kommt und wo das aufhört,
steht unter [Agenten anschließen](#agenten-anschließen).

> **Status: Preview (0.1).** Es funktioniert, es ist so getestet wie unten beschrieben, und es hat Lücken, die aufgeschrieben sind
> ([was fehlt](#was-fehlt)). Die 3D-Ansicht und der Ereignisstrom sind ihre jüngsten Teile. Nicht auf einen Ordner richten, dessen Dateien man nicht auf dem eigenen
> Bildschirm zeigen würde.

## Schnellstart

Benötigt werden Python 3.11 oder neuer und ein Browser. Keine Installation, keine Pakete.

```
git clone <this repository>
cd gehirn
python3 -m gehirn demo
```

Der Befehl schreibt ein erfundenes Projekt in einen temporären Ordner, startet den Viewer und gibt eine Adresse und einen Token (einen bei jedem Start neu erzeugten Zugangscode) aus
(die Ausgabe ist englisch; die Adresse ist hier abgekürzt):

```
gehirn is running on http://<loopback address>:<port>/ (Ctrl-C stops it)
token (shown only now, enter it on the login page): ...
```

Die Adresse öffnen, den Token auf der Login-Seite einfügen, sich umsehen ([was die Demo zeigt](docs/de/DEMO.md)). Strg-C beendet die Demo
und löscht den temporären Ordner. `python3 -m gehirn demo --live` fügt simulierte Agenten hinzu, die Heartbeat-Zeilen, Schritte, Commits und Gate-Ergebnisse schreiben, während man
zusieht; einer davon verstummt. `python3 -m gehirn doctor` prüft die Einrichtung. Das 3D-Gehirn ist die Schaltfläche *Brain 3D* auf der Graph-Seite; es braucht einen Browser mit WebGL,
und ohne einen bleiben die flachen Ansichten.

## Was man sieht

- **Graph** (`/gehirn`). Regeln, Pläne, Themen, Repositories und Aufgaben als Punkte; eine Linie gibt es nur dort, wo eine Datei eine
  andere erwähnt, und sie trägt die Stelle (`file:line`) und den Grund. Drei Ansichten (Ringe, Themen, Verknüpfungen; in der
  Oberfläche *Rings*, *Topics*, *Links*), Filter nach Art oder Thema, Suche, ein Seitenfeld mit dem Text eines Punktes. Ein Thema
  mit mehr als 12 Aufgaben wird als ein Sammelknoten gezeigt, der die Arbeitszahlen trägt; seine Aufgaben falten sich in ihn hinein.
- **Plankarte** (einen Plan im Graph auswählen). 14 Felder (was, wo, wann, wer, Herkunft, Zweck, Verweise, Fortschritt, Ziel, Kosten,
  ETA, Zuversicht, Einwände, Fehlendes), je als bekannt, unbekannt, nicht zutreffend, veraltet oder widersprüchlich gekennzeichnet, mit der
  Zeile, aus der es gelesen wurde. Nur lesend.
- **3D-Gehirn** (die vierte Ansicht auf `/gehirn`). Dieselben Punkte und Linien, in zwei Hemisphären mit einem Spalt dazwischen angeordnet; der
  Ort jedes Punktes ergibt sich aus einer Formel, sodass dieselben Daten überall dasselbe Bild ergeben
  ([der Vertrag](docs/de/BRAIN-LAYOUT.md)). Der Kern (Regeln, Themen, Repositories, Pläne) liegt tief, die Aufgaben liegen in der Rinde. Man
  dreht es mit der Maus oder einem Finger, zoomt mit dem Mausrad oder zwei Fingern und bedient es mit der Tastatur; eine Liste aller Neuronen ist die
  gleichwertige Alternative zum Bild (die Schaltfläche *List*). Eine Aufgabe, deren Agent ein Lebenszeichen, einen Schritt, einen Commit oder ein Gate-Ergebnis schreibt, **feuert**: ein kurzer Puls an ihrem Neuron, höchstens
  drei Blitze pro Sekunde auf dem ganzen Bild, und gar keine, wenn das System reduzierte Bewegung verlangt (dann ändern sich nur Farbe,
  Form und eine Liste). Die flachen Ansichten bleiben, wie sie waren.
- **Coding-Fenster** (Klick auf ein Neuron). Die Schritte der Aufgabe als nur lesende Liste (lesen, schreiben, testen, Werkzeug, Fehler) mit einer Leiste aus
  Farben darüber, der letzte Diff und ein Ring der sechs Gates um das Neuron mit der Stärke des Nachweises hinter jedem einzelnen
  ([Wörter](docs/de/WORDS.md)). Es zeigt, was der Agent in seinen Ordner geschrieben hat, und sonst nichts: In den Agenten sieht es nicht hinein.
- **Wand** (`/arms`). Eine Kachel je laufender Aufgabe, in drei Gruppen nach dem Alter ihres letzten Lebenszeichens: alive (30 Minuten
  oder weniger), quiet (bis zu 2 Stunden), none (länger). Die Lampe ergibt sich aus diesem Alter und aus nichts sonst; was das Log
  sagt, färbt nichts.
- **Boards.** Heute, die nächsten 14 Tage mit einem Countdown, dessen Einträge nur so lange grün sind, wie ihre Aufgabe einen frischen
  Heartbeat hat, und eine Liste dessen, was auf einen Menschen wartet. Sechs Ansichtsmodi, von Nacht bis zu einem Desktop von 1998.
- **Sprache und Datenschutz-Ansicht.** Jede Seite gibt es auf Englisch und Deutsch (Umschalter im Kopf). Die *Privacy view* ersetzt
  Namen und Pfade durch neutrale Bezeichnungen, für ein Foto des Bildschirms.

## Wie es zusammenhängt

```mermaid
flowchart LR
    agents["die eigenen Agenten<br/>Heartbeat, Ereigniszeile, Diff-Datei"] -->|"schreiben in ihren eigenen Aufgabenordner"| folder
    folder["der Ordner<br/>Pläne, Regeln, Aufgaben, Repos, Boards"] -->|"nur lesend"| collectors["collectors"]
    collectors --> pages["Graph, 3D-Gehirn, Coding-Fenster, Wand, Boards"]
    redaction["Schwärzung<br/>Schlüssel, Kontaktdaten, Steuerzeichen"] -->|"bevor ein Text gezeigt oder gekürzt wird"| pages
    pages --> server["server<br/>nur 127.0.0.1, Token, CSP"]
    server --> browser["der Browser"]
```

Mehr in [docs/de/ARCHITECTURE.md](docs/de/ARCHITECTURE.md). Der Server liest nur; der eine Befehl, der in einen Aufgabenordner schreibt, ist ein eigener,
den ein Agent selbst aufruft ([Agenten anschließen](#agenten-anschließen)).

## Agenten anschließen

gehirn beobachtet **Dateien**. Ein Agent taucht darin auf, wenn er oder etwas neben ihm sie schreibt. Nichts hängt sich an einen laufenden Agenten,
nichts liest ein Transkript, und nichts wird für einen in einen Agenten eingebaut. Es gibt vier Wege zu schreiben, vom billigsten zum
reichsten; man nimmt einen oder mehrere:

1. **Eine Heartbeat-Zeile.** `ALIVE <date> <time> <what you do>` an `STATUS.md` des Aufgabenordners anhängen
   ([die Methode](docs/de/METHOD.md#der-heartbeat)). Jeder Agent, der eine Zeile anhängen kann, schafft das. Es ergibt die Lampe und die erste Art des Feuerns.
2. **Eine Ereigniszeile.** `python3 -m gehirn event --root DIR --task DIR --kind step --text "reading the config"` hängt eine Zeile an
   `events.jsonl` im Aufgabenordner an ([das Format](docs/de/EVENTS.md)). Es ergibt die Schritte im Coding-Fenster und die übrigen Arten des Feuerns. Die
   Variable `GEHIRN_TASK_DIR` nennt den Aufgabenordner, wenn `--task` fehlt.
3. **Ein Git-Hook.** `contrib/git-post-commit` ruft nach jedem Commit `gehirn event --kind commit` auf.
4. **Ein Hook für Claude Code.** `contrib/claude-code-hook.py` ist ein Beispiel für die Hook-Ereignisse `PostToolUse`, `SessionStart`, `SessionEnd`, `Stop`,
   `SubagentStart` und `SubagentStop`. Er schreibt den Namen des Werkzeugs und, bei Dateiwerkzeugen, den relativen Pfad, den Start und das Ende, und **nie** einen Befehl, einen Prompt oder
   Dateiinhalt. Scheitert er selbst, endet er mit 0, und der Agent macht weiter. Wer den Agenten startet, setzt `GEHIRN_ROOT` und `GEHIRN_TASK_DIR` für ihn; ohne sie tun die Hooks nichts.
   Alle Einzelheiten, die einzufügenden Einstellungen und was jeder Agent liefert, stehen in [docs/de/AGENTS.md](docs/de/AGENTS.md).

Ein Diff erscheint im Coding-Fenster, wenn der Aufgabenordner `CHANGES.diff` enthält (zum Beispiel aus `git diff > CHANGES.diff`). gehirn startet nie
git, um einen zu erzeugen.

**Was heute geht und was nicht**

| Agent | Was er heute liefern kann | Was nicht beobachtet wird |
|---|---|---|
| Claude Code | Heartbeat, Ereigniszeile, Git-Hook und der Beispiel-Hook (Werkzeugname und Pfad, Start, Ende); den Hook trägt man selbst in die eigenen Claude-Code-Einstellungen ein, nichts tut das für einen | der Inhalt eines Werkzeugaufrufs und alles, was der Agent denkt |
| Codex, agy, DeepSeek, Qwen | Heartbeat, Ereigniszeile rund um einen Lauf (`start` davor, `end` danach), Git-Hook | Werkzeugaufrufe: Für sie ist kein Hook geschrieben; ihre Schritte erscheinen nur, wenn der Agent oder ein Wrapper-Skript sie schreibt |
| Jeder andere Agent | dasselbe wie die Zeile darüber | dasselbe |

- Das Feld jedes Neurons sagt, welche Arten von Ereignis in seinem Strom vorgekommen sind („observed: tool · commit“), und sagt „not observed“ für eine Werkzeug-, Commit- oder Testzeile, die nie kam,
  sodass eine Lücke nie wie Ruhe aussieht.
- Die Befehle und die Hooks sind mit aufgezeichneten Eingaben und mit erfundenen Aufgaben getestet. **Keiner davon wurde gegen eine laufende Codex-, agy-,
  DeepSeek- oder Qwen-Sitzung ausgeführt**, und der Claude-Code-Hook wurde auch noch nicht in einer laufenden Sitzung gemessen. Das steht im
  [Changelog](docs/de/CHANGELOG.md#bekannte-lücken).
- Der Strom ist, was der Agent über sich *sagt*. Die Lampe kommt vom Heartbeat und der Gate-Ring aus Gate-Dateien; ein Schritt, den ein Agent
  schreibt, ist eine Behauptung, und das Fenster zeigt ihn als eine.
- Geplant, nicht gebaut: ein Stopp-Knopf und ein Adapter, der die Kontingent-Anzeige aus den eigenen Verbrauchswerkzeugen füllt.

## Ein eigener Ordner

```
python3 -m gehirn serve --root ./my-project-folder [--port 8123]
```

Der Viewer liest einen festen Aufbau (`RULES.md`, `rules/`, `plans/`, `tasks/<state>/<name>/`, `repos/`, `boards/`), der mit den Formaten
in der [Methode](docs/de/METHOD.md#referenz-der-ordner-den-gehirn-liest) beschrieben ist. Der Ordner ist die Konfiguration; eine andere gibt es nicht.

## Die Methode

Der Viewer ist um eine Arbeitsweise herum gebaut: **Arbeit ist ein Ordner, ein Agent beweist mit einem Heartbeat, dass er lebt, ein Branch
durchläuft sechs Gates (Prüfstufen), jede Zahl lautet „N von M“, wobei das Soll vorher aufgeschrieben wurde, und eine Prüfung zählt erst, nachdem man sie
einmal scheitern gesehen hat.**
Die sechs Gates: merge-bereit, Review, Vereinfachen, die Suite mit ihrer Rotprobe, ein zweites Review durch jemand anderen und ein Red Team
auf dem zusammengeführten Ergebnis. Einzelheiten und die Gründe in [docs/de/METHOD.md](docs/de/METHOD.md).

## Wie dieses Repository geprüft wird

Jede gemessene Zahl auf dieser Seite wird von einem Programm aus einer Messung in die Seite geschrieben und per Hash an den Code gebunden:
`python3 tools/facts.py check` schlägt fehl, wenn sich der Code nach der Messung geändert hat oder wenn eine Zahl hier von Hand bearbeitet wurde.
Die Messung ist [docs/evidence/facts.json](docs/evidence/facts.json).

| Was | Ergebnis | Wiederholen mit |
|---|---|---|
| Testsuite | <!--fact:tests-->840 von 840<!--/fact--> Tests bestehen mit gebautem Rust-Modul (`core/vendor.sh`); der veröffentlichte Stand enthält das Modul nicht, dort bestehen 830 und 10 werden übersprungen (ein übersprungener Test ist kein bestandener), unter Python <!--fact:pythons-->3.11, 3.13 und 3.14<!--/fact--> | `python3 -m unittest discover` |
| Mutationsproben | <!--fact:mutants-->113 von 113<!--/fact--> absichtlich beschädigte Varianten des Codes werden erkannt (jede lässt mindestens einen Test rot werden) | `python3 -m tests.mutation_probe_demo`, `python3 tests/mutation_probe_graph.py`, `python3 tests/mutation_probe_server.py` |
| Abhängigkeiten | <!--fact:third_party-->0<!--/fact--> Importe außerhalb der Python-Standardbibliothek | `python3 tools/facts.py check` |
| Umfang | <!--fact:python_lines-->6.609<!--/fact--> Zeilen Python in <!--fact:python_files-->18<!--/fact--> Modulen, <!--fact:javascript_lines-->777<!--/fact--> Zeilen im Browser-Skript `gehirn.js` (die Skripte der 3D-Ansicht sind hier nicht mitgezählt) | dasselbe |
| 3D-Aufbau | der Ort eines Neurons ist eine Formel mit zehn festen Testpunkten (Toleranz 1e-6); der Referenzcode und der Browsercode müssen beide sie reproduzieren | `python3 tools/brain_layout_ref.py --check`, [der Vertrag](docs/de/BRAIN-LAYOUT.md) |
| Dokumentationslinks | <!--fact:links-->0 von 128 tot<!--/fact--> relative Links (externe Links werden aufgelistet, nicht bewertet) | `python3 tools/check_links.py` |
| Die Prüfwerkzeuge selbst | jedes wird an einem absichtlich eingesetzten Fehler scheitern gesehen | `python3 tools/docs_selftest.py` |

„N von M“ heißt: N Tests bestanden von M vorhandenen; ein übersprungener Test ist kein bestandener, und die Liste der Testnamen wird in die
Messung eingehasht, damit ein verlorener Test sich nicht hinter einem kleineren M verstecken kann. Eine Mutante, deren Änderung nichts trifft,
wird als „no effect“ gemeldet und nicht als erkannt gezählt. Andere als die aufgeführten Python-Versionen sind nicht getestet.

Die Suite braucht keine private Datei. (Auf einem Rechner ohne `node` oder ohne `/proc` oder als root überspringen sich einige Tests; ein übersprungener Test zählt nicht als bestanden.) Eine weitere Prüfung braucht eine: [tools/blocklist_scan.py](tools/blocklist_scan.py) vergleicht fünf
Quelldateien mit einer Wortliste, die der Betreiber außerhalb des Repositorys hält (`GEHIRN_BLOCKLIST=/absolute/path/words.txt python3 tools/blocklist_scan.py`;
Exit 0 sauber, 1 ein gelistetes Wort gefunden, 2 nicht geprüft, weil es keine Liste gibt). [tests/test_blocklist_decoy.py](tests/test_blocklist_decoy.py) zeigt
mit einer erfundenen Liste, dass das Werkzeug ein gelistetes Wort findet, die Datei und eine Zahl nennt und das Wort nie ausgibt.

Der Rust-Kern ist optional. Der veröffentlichte Stand enthält seinen Quelltext (`core/`), aber nicht das übersetzte Modul `gehirn/static/gehirn-core.wasm`: ohne es läuft die 3D-Ansicht auf ihrem eigenen JavaScript und zeichnet dasselbe Bild (die Seite vermerkt den Grund `fetch`). Um das Modul selbst zu bauen, führe `core/vendor.sh` aus (Rust mit dem Ziel `wasm32-unknown-unknown`); es gibt den sha256 aus, der dem Pin in `gehirn/boards.py` entsprechen muss. 10 Tests brauchen das Modul und überspringen sich, bis es existiert (ein übersprungener Test zählt nicht als bestanden). [tools/embedded_scan.py](tools/embedded_scan.py) liest die Stellen, die ein Textscanner nicht lesen kann (Base64 in Textdateien und das Modul: Pin, Importe, Zeichenketten und ein Neubau aus `core/`, der dieselben Bytes liefern muss).

## Sicherheit in Kürze

Nur Loopback (nur vom eigenen Rechner aus erreichbar); ein Token, das bei jedem Start neu ist; ein nur lesender Server; eine Tür für fremden Text (schwärzen, dann escapen), auch für die
Schritte und Diffs des Coding-Fensters; eine Content Security Policy, die ein Skript nur auf einer Seite erlaubt, mit Nonce, von der 3D-Ansicht unverändert gelassen; die Graph-Bibliothek und three.js
per Hash festgelegt und nie aus dem Netz geladen. Der eine Befehl, der schreibt (`gehirn event`), ist vom Server getrennt und wird für sich geprüft. **Die Schwärzung ist ein Hinweis,
kein Beweis:** Sie ist eine Sperrliste, sie hat Lücken, und diese sind in [SECURITY.md](docs/de/SECURITY.md) aufgelistet und gemessen.

## Was fehlt

- Kein Push-Strom aus einem laufenden System: Die 3D-Ansicht fragt alle 5 Sekunden nach Neuigkeiten, und die älteren Ansichten aktualisieren sich, wenn eine Seite
  angefordert wird. Die `--live`-Demo ist eine Simulation.
- Das Coding-Fenster zeigt die *letzte* Änderung und eine Liste von Schritten, nicht das Tippen, während es geschieht; es gibt keine Syntaxfärbung und keinen Terminal-Spiegel. Einen Diff
  gibt es nur, wenn der Agent `CHANGES.diff` schreibt; gehirn liest weder Git-Objekte noch Transkripte.
- Der Gate-Ring zeigt eine Aufgabe nur dort, wo ihr Branch genau `build/<task name>` heißt (oder ein `gate`-Ereignis es sagt); Gate-Dateien in anderer
  Form brauchen einen Adapter, den es noch nicht gibt.
- Das Gehirn ist eine aus einer Formel gezeichnete Form, kein anatomisches Modell. Es braucht WebGL. Es wurde in einem Headless-Browser ausprobiert, auch in der
  Größe eines Telefons mit emulierter Berührung, aber nicht auf einer Reihe echter Geräte.
- Geplant, nicht gebaut: ein Replay des letzten Tages, eine Kontingent-Anzeige und ein Stopp-Knopf für Agenten (mit Absicht weggelassen, weil er das Versprechen beendete, dass der
  Viewer nur liest).
- Einige interne Namen (JSON-Felder zwischen den Modulen, CSS-Klassen, Namen von Testmethoden) sind noch deutsch; ihre Übersetzung wird im
  [Changelog](docs/de/CHANGELOG.md) verfolgt.
- Die Wortlisten der Schwärzung enthalten englische und deutsche Wörter, sonst nichts, und eine eigene Liste gibt es nicht.
- Der Zeitstempel eines Heartbeats hat keine Zeitzone: In der Stunde, in der die Uhren zurückgestellt werden, kann eine Restzeit um eine Stunde danebenliegen.
- Getestet nur unter Linux mit CPython.

## Aufbau dieses Repositorys

```
gehirn/        das Paket: server, wall, graph, boards, redact, fsafe, collect, collect_wall, demo, doctor, pulse, activity, events, event
gehirn/static/ die Browser-Skripte und die mitgelieferten Bibliotheken (Graph-Bibliothek, three.js; festgelegt)
contrib/       Hook-Beispiele für Agenten (Git, Claude Code)
tests/         die Suite und die drei Mutationsproben
tools/         Screenshots, Linkprüfung, Faktenprüfung, Schwärzungsfälle, Referenz für den 3D-Aufbau, Selbsttest dieser Werkzeuge
docs/          METHOD, ARCHITECTURE, DEMO, AGENTS, WORDS, BRAIN-LAYOUT, EVENTS, CSP-3D, Bilder, Belege
```

[Architektur](docs/de/ARCHITECTURE.md) · [Methode](docs/de/METHOD.md) · [Demo](docs/de/DEMO.md) · [Agenten](docs/de/AGENTS.md) · [Wörter und Daten](docs/de/WORDS.md) · [Gehirn-Aufbau](docs/de/BRAIN-LAYOUT.md) · [Ereignisstrom](docs/de/EVENTS.md) · [Sicherheit](docs/de/SECURITY.md) · [Changelog](docs/de/CHANGELOG.md)

## Lizenz

AGPL-3.0-or-later, siehe [LICENSE](LICENSE). Die mitgelieferte Graph-Bibliothek (force-graph 1.52.0, MIT) bündelt 28 weitere Pakete (MIT, ISC und eines unter BSD-3-Clause);
ihre Urheber und Lizenztexte stehen in [NOTICE](NOTICE). Die 3D-Ansicht benutzt three.js (r180, MIT) und dessen `OrbitControls`; die Hashes der
ausgelieferten Dateien und jede an ihnen vorgenommene Änderung stehen in [NOTICE](NOTICE) und in [gehirn/static/README.md](gehirn/static/README.md).

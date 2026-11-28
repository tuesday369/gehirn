[English](../ARCHITECTURE.md) · **Deutsch** <!--lang-->

# Architektur

gehirn ist ein kleines Python-Paket (<!--fact:python_files-->18<!--/fact--> Module, <!--fact:python_lines-->6.609<!--/fact--> Zeilen, nur Standardbibliothek)
plus die Browser-Skripte und zwei mitgelieferte Bibliotheken (die Graph-Bibliothek und three.js). Es liest einen Ordner, macht aus dem Gefundenen Daten und liefert diese als wenige Seiten auf `127.0.0.1` aus.
Der Viewer schreibt nie in den Ordner, den er liest; ein eigener Befehl, den ein Agent selbst aufruft, hängt Ereigniszeilen an einen Aufgabenordner an.

## Das große Bild

```mermaid
flowchart LR
    subgraph disk["Der Ordner (nur lesend)"]
        files["RULES.md, rules, plans,<br/>tasks, repos, boards"]
    end

    subgraph collect_side["Lesen"]
        fsafe["fsafe<br/>kein Link wird verfolgt"]
        collect_wall["collect_wall<br/>ein Eintrag je Aufgabe"]
        collect["collect<br/>alles, was der Graph braucht"]
    end

    subgraph build_side["Bauen"]
        wall["wall<br/>Lampen, Countdown, Seitenrahmen"]
        gr["graph<br/>Punkte und Linien"]
        boards["boards<br/>Graph-Seite, Dateiansicht"]
        pulse["pulse und activity<br/>Neuigkeiten, Schritte, Diff, Gates"]
        card["card<br/>ein Plan als 14 Felder"]
    end

    writer["event<br/>der eine Schreiber, von einem Agenten aufgerufen"]
    redact["redact<br/>die eine Tür für fremden Text"]
    server["server<br/>127.0.0.1, Token, CSP"]
    browser["Browser<br/>gehirn.js, brain3d.js + three.js"]

    writer -->|"hängt eine Zeile an"| files
    files --> fsafe
    fsafe --> collect_wall
    fsafe --> collect
    fsafe --> pulse
    collect_wall --> wall
    collect --> gr --> boards
    gr --> card
    wall --> server
    boards --> server
    pulse --> server
    card --> server
    redact -. "als Funktion übergeben" .-> gr
    redact -. "als Funktion übergeben" .-> boards
    redact -. "als Funktion übergeben" .-> pulse
    redact -. "als Funktion übergeben" .-> card
    redact --> wall
    redact --> server
    server -->|"HTML, JSON, Skripte"| browser
```

Vier Regeln bestimmen, wo die Trennlinien verlaufen:

1. **Lesen und Bauen sind getrennt.** Die Collectors liefern einfache Daten und entscheiden nie etwas; `graph` und `wall` berühren nie eine Datei.
2. **Fremder Text hat eine Tür.** `graph` und `boards` importieren `redact` nicht; der Server übergibt ihnen die Schwärzungsfunktion als
   Argument. Es gibt genau eine Wortliste, und kein Modul kann unbemerkt eine zweite bekommen.
3. **Der Server ist das einzige Modul, das lauscht.** Jede Anfrage, die er beantwortet, liest nur; der einzige POST ist das Login-Formular.
4. **Schreiben ist ein eigener Befehl.** `event` hängt eine Zeile an `events.jsonl` an und wird von einem Agenten (oder einem Hook neben ihm) in seinem
   eigenen Aufgabenordner aufgerufen. Der Server ruft ihn nie auf, und die lesenden Module importieren ihn nicht; was er schreibt, wird über
   `fsafe` zurückgelesen, geprüft und geschwärzt wie jeder andere fremde Text.

## Die Module

| Modul | Aufgabe |
|---|---|
| `__main__` | die Kommandozeile: `demo`, `serve`, `doctor`, `event`; übergibt an das Modul, dem der Befehl gehört |
| `demo` | schreibt aus einem Seed einen erfundenen Ordner (zwölf Aufgaben, sechs Pläne und sechs weitere, die die Zustände der Plan-Karte zeigen (einer davon gesperrt), zwei Git-Repositories, vier Boards, Ereignisströme, Diffs und Gate-Dateien), liefert ihn aus und löscht ihn beim Beenden; `--live` fügt simulierte Heartbeats, Schritte, Commits und Gate-Wechsel hinzu |
| `server` | bindet nur Loopback, Token-Session, Content Security Policy mit Nonce, strikter Request-Parser, die Routen |
| `wall` | die Heartbeat-Lampen, die Kacheln der Wand, der Countdown, der Seitenrahmen mit seinen sechs Ansichtsmodi |
| `fsafe` | die eine Stelle, die das Dateisystem berührt: öffnet jeden Pfad unterhalb der Wurzel Komponente für Komponente, ohne einem Link zu folgen, und verweigert, was keine reguläre Datei ist |
| `collect_wall` | liest `tasks/<state>/<name>/` und `boards/countdown.md` über `fsafe`; schreibt nie, startet nie einen Prozess, folgt nie einem Link |
| `collect` | liest Regeln, Pläne, Aufgaben, Repositories und Boards in einem Durchgang aus einer festen Tabelle von Orten (`LAYOUT`), über `fsafe` |
| `graph` | macht aus den gesammelten Daten Punkte und typisierte Linien mit ihrer Stelle (`file:line`); schwärzt, dann kürzt |
| `boards` | das HTML der Graph-Seite und der Dateiansicht; liefert die Skripte aus, jedes per Hash festgelegt (`STATIC` ist die einzige Liste von Dateien, die ausgeliefert werden) |
| `pulse` | die kleine Antwort für `/gehirn/pulse.json`: je laufender Aufgabe die Zähler der Lebenszeichen, Art und Zeit des neuesten Ereignisses, und je Repository die Spitze seines Branches; ein Snapshot je 5 Sekunden |
| `activity` | die Antwort für `/gehirn/work/<id>.json`: die Schritte einer Aufgabe, ihre `CHANGES.diff` und ihre Gate-Dateien; schwärzt, dann kürzt |
| `card` | die Objektkarte eines Plans für `/gehirn/card/<id>.json`: 14 Felder, je bekannt, unbekannt, nicht zutreffend, veraltet oder widersprüchlich, mit der Zeile, aus der es gelesen wurde; allein aus dem Snapshot gebaut (keine Datei wird erneut geöffnet), schwärzt sie den ganzen Text, bevor sie ihn liest oder kürzt; ein gesperrter Plan hat keinen Punkt und damit keine Karte |
| `events` | das Format `gehirn-event.v1`: die Konstanten, die Grenzen und die eine Funktion, die entscheidet, ob eine Zeile ein Ereignis ist (`validate_event`); Leser und Schreiber benutzen dieselbe Tür |
| `event` | der Befehl `python3 -m gehirn event`: hängt eine gültige Zeile an `events.jsonl` eines Aufgabenordners unter `<root>/tasks/` an; das einzige Modul, das schreibt |
| `redact` | verbirgt Schlüssel, Mailadressen, Telefonnummern, Koordinaten, Home-Pfade, Familien- und Ortswörter und die Werte neben Signalwörtern für Geheimnisse; escaped für HTML |
| `doctor` | prüft Python-Version, Loopback-Bindung, Skript-Hashes und den Ordner |
| `i18n_catalog` | jeder sichtbare feste Text der Seiten auf Englisch und Deutsch, und die Sprache einer Anfrage: `?lang=`, sonst das Cookie `gehirn_lang`, sonst `Accept-Language`, sonst Englisch |
| `static/` | `gehirn.js` (eigener Code: drei flache Ansichten, Filter, Suche, Seitenfeld), `brain3d.js` (die Formel, das Zeichnen, das Auswählen), `firing.js` (welche Pulse eine neue Antwort auslöst; kein Zeichnen), `workwin.js` (das Coding-Fenster; nur Text), `plan-panel.js` (die Plan-Karte im Auswahlfeld; nur Text), `live3d.js` (der Kleber: Puls-Antworten zum Renderer, ein Klick auf eine Aufgabe zum Coding-Fenster, Gates zum Ring), `i18n.js` (der Umschalter DE | EN) und die mitgelieferten `force-graph.min.js`, `three.module.js`, `three.core.js` und `OrbitControls.js` (MIT, festgelegt) |

## Eine Anfrage, Schritt für Schritt

Ein Seitenaufruf von `/gehirn`:

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server
    participant C as collect und graph
    participant R as redact

    B->>S: GET /gehirn (Session-Cookie)
    S->>S: strikter Parser, Token-Session, Origin-Prüfungen
    S->>C: Snapshot (wiederverwendet, solange er jünger als sein Zeitlimit ist)
    C->>C: Dateien mit O_NOFOLLOW lesen, eine Erlaubnisliste von Orten
    C->>R: jeder Text, der das Modul verlässt
    R-->>C: geschwärzter Text, dann auf Länge gekürzt
    S->>R: jeder Text der Boards (schwärzen, dann escapen)
    S-->>B: HTML mit CSP-Nonce, zwei Skripte mit SRI-Hashes
    B->>S: GET /gehirn/data.json
    S-->>B: Punkte und Linien, bereits geschwärzt
    B->>B: gehirn.js zeichnet den Graph auf eine Canvas
```

Die 3D-Ansicht fügt dem zwei Anfragen hinzu. Die Seite fragt alle 5 Sekunden `/gehirn/pulse.json` ab (und hört auf zu fragen, solange der Tab verborgen ist); der
Unterschied zwischen zwei Antworten lässt ein Neuron feuern. Ein Klick auf ein Neuron fragt einmal `/gehirn/work/<id>.json` ab:

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server
    participant P as pulse und activity
    participant R as redact

    B->>S: GET /gehirn/pulse.json (alle 5 Sekunden)
    S->>P: Snapshot (5 Sekunden wiederverwendet)
    P->>P: Heartbeat-Zähler, das Ende von events.jsonl, Branch-Spitzen
    P->>R: die eine Textzeile, die gezeigt wird
    S-->>B: kleines JSON, höchstens 64 KiB
    B->>B: firing.js vergleicht es mit der letzten Antwort
    B->>S: GET /gehirn/work/<id>.json (bei einem Klick)
    S->>P: die Punkt-Id muss im Snapshot vorkommen
    P->>R: jeder Schritttext und jede Zeile des Diffs
    R-->>P: geschwärzter Text, dann auf Länge gekürzt
    S-->>B: Schritte, Diff, Gates
    B->>B: workwin.js schreibt sie als Text
```

Die Routen, alle `GET` außer dem Login:

| Route | Antwort |
|---|---|
| `/` | Startseite: Zähler der Aufgaben |
| `/arms` | die Wand der laufenden Aufgaben (`?topic=<slug>` filtert) |
| `/countdown` | die Countdown-Liste |
| `/gehirn` | die Graph-Seite, die einzige Seite, die ein Skript ausführt |
| `/gehirn/data.json` | Punkte und Linien für das Skript |
| `/gehirn/pulse.json` | die Neuigkeiten fürs Feuern: Zähler und das neueste Ereignis je Aufgabe, die Spitze des Branches jedes Repositorys; kein Dateitext außer einer geschwärzten Zeile |
| `/gehirn/work/<id>.json` | das Coding-Fenster einer Aufgabe: Schritte, letzter Diff, Gates; gefunden über die Punkt-Id aus dem Snapshot, nie über einen Pfad |
| `/gehirn/card/<id>.json` | die Objektkarte eines Plans: 14 Felder, je mit Zustand und der Zeile, aus der es gelesen wurde; gefunden über die Punkt-Id aus dem Snapshot, nie über einen Pfad; eine erfundene Id, ein Punkt, der kein Plan ist, und ein gesperrter Plan bekommen dasselbe 404 |
| `/gehirn/file/<id>` | der Text eines Punktes, gefunden über seine Id im Snapshot, nie über einen Pfad |
| `/gehirn/<name>` für die Namen in `boards.STATIC` | die Skripte und Bibliotheken der Graph-Seite (`gehirn.js`, `brain3d.js`, `firing.js`, `workwin.js`, `live3d.js`, `i18n.js`, `plan-panel.js`, `force-graph.min.js`, `three.module.js`, `three.core.js`, `OrbitControls.js`); sonst wird nichts als Datei ausgeliefert, und eine Datei, deren Hash nicht zu ihrer Festlegung passt, wird nicht ausgeliefert |
| `/login` | `POST` des Tokens |

Jede Seite akzeptiert `?mode=night|day|bw|paper|terminal|retro`; die Wahl wird in einem Cookie gehalten, das nur dieses eine Wort enthält.

## Entwurfsentscheidungen

| Entscheidung | Warum | Wo es durchgesetzt wird |
|---|---|---|
| Nur Loopback; jede andere Adresse lehnt die Server-Klasse selbst ab | ein falsches Argument oder eine spätere Änderung kann die Seite nicht für ein Netzwerk öffnen | `server.check_address`, der Befehl `doctor`, Tests und zwei Mutanten |
| Ein Token pro Start, einmal ausgegeben, im Speicher gehalten | kein Geheimnis auf der Platte, nichts, was aus einem Backup lecken kann | `server.new_token`, `server.Auth` |
| Schwärzen, dann kürzen; eine Tür für fremden Text | ein Schnitt vor dem Schwärzen lässt den Stumpf eines Schlüssels stehen | `redact.redact_then_truncate`, `redact.display_text`, Mutanten „cut before redacting“ und „display_text without redaction“ |
| Dateien werden über eine Erlaubnisliste von Orten gelesen, jede Pfadkomponente über genau ein Modul mit `O_NOFOLLOW` geöffnet | ein Link irgendwo unterhalb des Ordners kann keine fremde Datei in eine Seite ziehen | `fsafe`, `collect.LAYOUT`, Mutanten `links-are-followed` und `folder-links-followed`; der Preis steht in [SECURITY.md](SECURITY.md#bekannte-grenzen) |
| Die Seite liest eine Datei nur über eine Punkt-Id aus ihrem eigenen Snapshot | ein Besucher wählt nie einen Pfad | `boards.file_html`, Route `/gehirn/file/<id>` |
| Eine Skriptseite, CSP mit Nonce, Hash der Bibliothek festgelegt | eingeschleuster Code läuft auch bei vergessenem Escaping nicht; eine ausgetauschte Bibliothek wird nicht ausgeliefert | `server.csp`, `boards.static_asset`, Mutanten „fixed nonce“ und „library pin off“ |
| Die Demo ist der echte Codepfad auf einem erfundenen Ordner | kein Mock-Server, kein Sonderfall in den Seiten | `demo.py` schreibt den dokumentierten Aufbau und ruft `server.serve` auf |
| Der Ort eines Neurons ist eine Formel, mit festen Testpunkten | keine Modelldatei, der man trauen muss, keine Zufallszahlen, und eine zweite Umsetzung (ein anderer Viewer) kann beweisen, dass sie übereinstimmt | [BRAIN-LAYOUT.md](BRAIN-LAYOUT.md), `tools/brain_layout_ref.py`, die Golden-Datei in `tests/fixtures/` |
| three.js wird als Modul unter der unveränderten Nonce-Policy geladen | die Policy, die die Graph-Seite schützt, wird für die 3D-Ansicht nicht schwächer | gemessen in [CSP-3D.md](CSP-3D.md) mit einer Kontrolle, die blockiert werden muss |
| Das Feuern wird aus dem Unterschied zweier Antworten berechnet, in einer Funktion, die nichts zeichnet | es lässt sich ohne Browser testen, und „nichts geändert“ ergibt keinen Puls | `firing.js`, Tests der Übergänge |
| Eine Ratenbegrenzung und ein Schalter für reduzierte Bewegung an jedem Puls | nicht mehr als drei Blitze pro Sekunde auf dem ganzen Bild, keiner, wenn das System reduzierte Bewegung verlangt | `firing.js`, Tests |
| Abfrage alle 5 Sekunden, kein SSE, kein WebSocket | kein Thread je Betrachter und keine neue offene Verbindung am Server | `pulse.py`, die Routentabelle oben |
| Der Diff ist eine Datei, die der Agent schreibt, nichts, was gehirn berechnet | der Viewer startet keinen Prozess und liest keine Git-Objekte | `activity.py`, `fsafe`; ein Test, der den Quelltext nach Prozessaufrufen durchsucht |
| Schritte und Diffs werden beim Lesen geschwärzt, nicht beim Schreiben | eine Wortliste; der Schreiber kann keine zweite bekommen | die Aufrufstellen von `activity.redact`, Mutante „cut before redacting“ für die neuen Pfade |
| Der Schreiber ist ein eigener Befehl mit eigenen Prüfungen | das Nur-lesend-Versprechen des Servers bleibt wahr, und der Schreiber lässt sich für sich prüfen | `event.py`: der Ordner muss unter `<root>/tasks/` liegen und darf kein Link sein, ein `write` je Zeile, höchstens 4 KiB |
| Das Alter des Heartbeats, nicht die Worte des Logs, färbt eine Lampe | ein Log kann stundenlang „running“ sagen | `wall.sign_of_life`, `graph.alive_state` |

## Was hier nicht ist

- **Kein Schreibpfad im Server.** Er hat ein `POST`, das Login-Formular. Der einzige Code, der in einen Ordner schreibt, ist der eigene Befehl `event`, und er schreibt nur
  eine Art Zeile in eine Datei eines Aufgabenordners.
- **Kein Push-Strom.** Die 3D-Ansicht fragt alle 5 Sekunden nach Neuigkeiten. Es gibt kein SSE, kein WebSocket und nichts, was ein Betrachter offen halten könnte. Die simulierten Heartbeats der
  Demo sind Dateiänderungen, die die nächste Antwort aufgreift. Die älteren Seiten aktualisieren sich, wenn eine Seite angefordert wird.
- **Kein Blick in einen laufenden Agenten.** gehirn liest Dateien, die ein Agent (oder ein Hook) geschrieben hat. Es liest kein Transkript und hängt sich an keinen Prozess. Ein Werkzeug,
  das ein Agent ohne Hook benutzt, wird nicht beobachtet, und das Neuron sagt das.
- **Kein Git-Prozess und kein Parser für Git-Objekte.** Repositories werden als einfache Dateien gelesen (Branch-Spitzen, Worktrees); ein Diff steht nur deshalb im Fenster, weil der Agent
  `CHANGES.diff` geschrieben hat.
- **Kein Stopp-Knopf.** Ein Agent lässt sich von hier aus nicht pausieren oder anhalten. Das ist mit Absicht weggelassen: Es beendete das Versprechen, dass der Viewer nur liest, und ohne einen Wächter
  auf der Seite des Agenten bewirkte es nichts. Geplant als eigenes, optionales Modul, das standardmäßig aus ist.
- **Kein Replay, keine Kontingent-Anzeige.** Beides ist geplant (ein Tag Ereignisse, schnell abgespielt; ein Balken für die Nutzungsgrenzen der eigenen Agenten, gefüllt aus einer Datei, die man
  selbst schreibt). Beides ist nicht gebaut.
- **Keine Datenbank, kein Netzwerk-Client, keine Konfigurationsdatei** (der Ordner ist die Konfiguration), kein zeitgesteuerter Collector.
- **Keine Messung der Geschwindigkeit der 3D-Ansicht auf der eigenen Maschine.** Sie zeichnet nur, wenn sich etwas ändert, aber wie flüssig das geht, hängt von der Grafikhardware ab; die
  Entwurfsgrenzen (etwa 2.000 Neuronen und 6.000 Linien) sind Ziele, kein Versprechen.

Daten werden gesammelt, wenn eine Seite sie anfordert. Ein Snapshot, der älter als sein Zeitlimit ist (die Wand: zwei Minuten, der Graph: zehn Minuten), wird noch einmal
gezeigt, während hinter der Ansicht ein neuer gesammelt wird; ist ein Snapshot älter als das Doppelte des Limits, wird erst ein neuer gesammelt und dann gezeigt. Jede Seite sagt, wie alt
ihre Daten sind, gemessen an der Uhr der Maschine, die sie gesammelt hat.

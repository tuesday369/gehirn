[English](../WORDS.md) · **Deutsch** <!--lang-->

# Wörter und Daten

Die Wörter, die gehirn in seinen Seiten und Dokumenten benutzt, und welche Datei welche Anzeige speist. Überrascht eine Zahl oder eine Lampe auf einer Seite, sagt die zweite Tabelle, woher sie kommt.

- [Wörter](#wörter)
- [Welche Datei welche Anzeige speist](#welche-datei-welche-anzeige-speist)
- [Was gehirn nicht liest](#was-gehirn-nicht-liest)

## Wörter

| Wort | Was es hier bedeutet |
|---|---|
| **Agent** | das Programm, das an einer Aufgabe arbeitet: Claude Code, Codex, agy, DeepSeek, Qwen oder ein anderes. gehirn kennt einen Agenten nur an dem, was er in seinen Aufgabenordner schreibt, und am Feld `agent` seiner Ereignisse |
| **Aufgabe** (task) | ein Ordner `tasks/<state>/<name>/` mit einer `TASK.md` und einer `STATUS.md`; in der 3D-Ansicht ist eine Aufgabe ein Neuron |
| **Zustand** (state) | `ready`, `running` oder `done`: der Zustandsordner, in dem die Aufgabe liegt |
| **Heartbeat** (`ALIVE`) | eine Zeile `ALIVE <date> <time> ...` in `STATUS.md`; die neueste ist das letzte Lebenszeichen ([Methode](METHOD.md#der-heartbeat)) |
| **Lampe** | alive (30 Minuten oder weniger), quiet (bis zu 120 Minuten), old (länger), none (nie ein Heartbeat); sie ergibt sich aus dem Alter des letzten Lebenszeichens und aus nichts sonst |
| **Neuron** | eine Aufgabe in der 3D-Ansicht. Regeln, Themen, Repositories und Pläne sind auch Punkte, aber sie liegen tiefer im Gehirn und feuern nicht |
| **Rinde, Kern** | die Tiefe in der 3D-Ansicht: Regeln liegen am nächsten zur Mitte, dann Themen, Repositories und Pläne, und die Aufgaben in der Rinde an der Oberfläche |
| **Hemisphäre, Sektor** | das 3D-Gehirn hat zwei Hemisphären mit je vier Lappen (frontal, parietal, temporal, okzipital), also acht Sektoren; das Thema einer Aufgabe bestimmt den Sektor ([Vertrag](BRAIN-LAYOUT.md)) |
| **Feuern, Puls** | ein kurzes Leuchten an einem Neuron, wenn Neuigkeiten über seine Aufgabe eintreffen: ein neues Lebenszeichen, ein neues Ereignis, eine geänderte Lampe oder ein neuer Commit in seinem Repository. Höchstens drei Blitze pro Sekunde auf dem ganzen Bild; keine bei reduzierter Bewegung |
| **reduzierte Bewegung** | die Einstellung des Systems (`prefers-reduced-motion`). gehirn bewegt dann nichts: Stattdessen ändern sich Farbe, Form und die Liste |
| **Ereignis** (event) | eine Zeile von `events.jsonl`: `start`, `end`, `step`, `tool`, `commit`, `test`, `gate` oder `error` ([Format](EVENTS.md)) |
| **Schritt** (step) | was das Coding-Fenster für eine Aufgabe auflistet: ihre letzten Ereignisse, höchstens 200 |
| **beobachtet, nicht beobachtet** | je Neuron: welche Arten von Ereignis in seinem Strom vorgekommen sind (zum Beispiel `tool` und `commit`), und „not observed“ für eine Werkzeug-, Commit- oder Testzeile, die nie kam. Eine Art, die nicht beobachtet wird, ist eine Lücke, nie ein Zeichen von Ruhe |
| **Gate** | eine Frage, die eine Datei mit einer Zahl beantwortet; T1 bis T6 sind die sechs Gates der Methode ([Methode](METHOD.md#sechs-gates)). Das Ergebnis ist `pass`, `fail` oder `unknown` |
| **Gate-Ring** | die sechs Segmente um ein Neuron: gefüllt für pass, durchkreuzt für fail, leer für unknown |
| **Rotprobe** | der Beweis, dass eine Prüfung scheitern kann: Man hat sie absichtlich scheitern lassen und einmal rot gesehen. Eine Prüfung, die nie rot gesehen wurde, beweist nichts |
| **„N von M“** | N Prüfungen bestanden von M, die vorhanden sein müssen; M wird vor dem Lauf aufgeschrieben ([Methode](METHOD.md#n-von-m)) |
| **Stärke des Nachweises** | für ein Gate-Ergebnis: *bewiesen* (die Datei sagt, dass die Rotprobe gesehen wurde), *gemeldet* (sie sagt, dass die Probe nicht gezeigt wurde), *unbekannt* (sie sagt nichts). Gezeigt als Wort und Symbol, nie nur durch Farbe |
| **Snapshot** | die Daten, die der Server aus dem Ordner gesammelt hat und die er kurz wiederverwendet, damit ein Seitenaufruf nicht den ganzen Ordner erneut liest |
| **Schwärzung** | das Verbergen dessen, was wie ein Schlüssel oder ein Kontaktdatum aussieht, bevor ein Text gezeigt oder gekürzt wird ([Sicherheit](SECURITY.md#die-schwärzung-ist-ein-hinweis-kein-beweis)) |
| **Hinweis, Befund** | ein Hinweis ist ein Lauf, ein Prüfer oder eine Musterliste; ein Befund braucht eine Messung, die auch anders hätte ausgehen können ([Methode](METHOD.md#hinweise-und-befunde)) |
| **Privacy view** | der Schalter der 3D-Ansicht (*Privacy view*), der Namen, Titel und Pfade durch neutrale Bezeichnungen ersetzt und im Coding-Fenster Schritttexte und Diff-Zeilen verbirgt; für ein Foto des Bildschirms, keine Garantie |

## Welche Datei welche Anzeige speist

Alles ist eine Datei im ausgelieferten Ordner (`--root`); der Viewer liest sie und schreibt sie nie. Die Spalte „Grenzen“ listet die Schnitte auf, damit man eine kurze Datei von einer abgeschnittenen unterscheiden kann.

| Was man sieht | Datei | Geschrieben von | Grenzen |
|---|---|---|---|
| Punkte des Graphen und des Gehirns (Regeln, Pläne, Themen, Repositories, Aufgaben) | `RULES.md`, `rules/`, `plans/`, `tasks/<state>/<name>/TASK.md`, `repos/` | man selbst und die eigenen Agenten | 64 KiB einer Plan- oder Aufgabendatei, 5.000 Aufgaben |
| Linien zwischen Punkten | Erwähnungen in diesen Dateien, jede mit `file:line` | man selbst und die eigenen Agenten | was hinter einem Schnitt liegt, ergibt keine Linie |
| Lampe einer Aufgabe | `ALIVE`-Zeilen in `STATUS.md` | der Agent | die letzten 8 KiB von `STATUS.md` |
| Kachel der Wand | dasselbe, und die Zeit der letzten Änderung von `STATUS.md` | der Agent | dasselbe |
| Countdown | `boards/countdown.md` | man selbst | ein Eintrag ist grün, solange seine Aufgabe einen Heartbeat hat, der höchstens 15 Minuten alt ist |
| Feuern: Lebenszeichen | die neueste `ALIVE`-Zeile | der Agent | eine Antwort alle 5 Sekunden |
| Feuern: Schritt, Werkzeug, Test, Fehler | `events.jsonl` im Aufgabenordner | `python3 -m gehirn event`, ein Hook | die letzten 256 KiB; eine Zeile von höchstens 4 KiB; ein Text von höchstens 300 Zeichen |
| Feuern: Commit | die Spitze des Branches in `repos/<name>/` | Git, in der Demo ein erfundener Commit | als einfache Dateien gelesen, kein Git-Prozess |
| Feuern: Lampe geändert | das Feld `l` in zwei aufeinanderfolgenden Antworten | (berechnet) | eine Antwort alle 5 Sekunden |
| Schritte im Coding-Fenster | `events.jsonl` | `python3 -m gehirn event`, ein Hook | die letzten 200 Schritte |
| Diff im Coding-Fenster | `CHANGES.diff` im Aufgabenordner | der Agent (zum Beispiel `git diff > CHANGES.diff`) | höchstens 64 KiB; ein längerer Diff wird als Ganzes zurückgehalten |
| Gate-Ring und Stärke des Nachweises | `gates/gates-<branch>.json` oder `gate`-Ereignisse | der Agent oder ein eigenes Gate-Werkzeug | nur für den Branch `build/<task name>`, den genauen Namen |
| „beobachtet“ und „nicht beobachtet“ | die Arten von Ereignis, die in `events.jsonl` vorkommen | (berechnet) | eine Aufgabe ohne Strom zeigt nichts Beobachtetes |
| Kontingent-Balken (geplant, nicht gebaut) | `boards/quota.json` | ein eigenes Werkzeug | nie eine Zahl ohne ihre Zeit |
| Replay des letzten Tages (geplant, nicht gebaut) | die Ereignisströme | `python3 -m gehirn event`, ein Hook | nicht gebaut |

Das Einzige, was in den Ordner schreibt, sind die eigenen Agenten, die eigenen Hooks und der eine Befehl `python3 -m gehirn event`; der Server schreibt nichts.

## Was gehirn nicht liest

- die Transkripte oder das Gedächtnis eines Agenten und die Befehle oder Dateiinhalte, mit denen er arbeitet;
- die Objekte in einem Git-Repository (kein Diff wird berechnet; `CHANGES.diff` ist eine Datei, die jemand geschrieben hat);
- alles außerhalb des ausgelieferten Ordners und jede Datei, die ein Link ist;
- das Netzwerk.

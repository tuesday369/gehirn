[English](../METHOD.md) · **Deutsch** <!--lang-->

# Die Methode

gehirn ist ein Viewer, aber er ist um eine Arbeitsweise mit KI-Coding-Agenten herum gebaut. Diese Seite beschreibt die Arbeitsweise für
sich, sodass man sie mit oder ohne den Viewer verwenden kann. Nichts hier ist an eine bestimmte Maschine, einen Hersteller oder ein Modell gebunden.

Die Kurzfassung: **Ein Agent, der „fertig“ sagt, hat eine Behauptung aufgestellt; eine Datei, die man lesen kann, ist ein Beleg.** Alles
Folgende sind Regeln, die Behauptungen in Dateien und Dateien in Zahlen verwandeln.

- [Arbeit ist ein Ordner](#arbeit-ist-ein-ordner)
- [Der Heartbeat](#der-heartbeat)
- [Sechs Gates](#sechs-gates)
- [„N von M“](#n-von-m)
- [Eine Prüfung zählt erst, nachdem man sie scheitern gesehen hat](#eine-prüfung-zählt-erst-nachdem-man-sie-scheitern-gesehen-hat)
- [Erst schwärzen, dann kürzen](#erst-schwärzen-dann-kürzen)
- [Hinweise und Befunde](#hinweise-und-befunde)
- [Referenz: der Ordner, den gehirn liest](#referenz-der-ordner-den-gehirn-liest)

## Arbeit ist ein Ordner

Jede Arbeit ist eine **Aufgabe**: ein Ordner mit einer kurzen Beschreibung (`TASK.md`: Umfang, Abnahme, Plan, Repository) und einem Log
(`STATUS.md`). Der Ordner liegt in einem von drei Zustandsordnern, `ready`, `running`, `done`, und ihn zu verschieben ist die Art, wie eine
Aufgabe den Zustand wechselt. Eine Anweisung an eine laufende Aufgabe kommt in eine Datei daneben (`PAUSE.md`), nie nur in einen Chat: Ein
Chat übersteht keinen Neustart, eine Datei schon.

Warum ein Ordner und kein Ticketsystem: Er braucht keinen Server, ein Mensch und ein Agent schreiben ihn mit denselben Werkzeugen, er wird
zusammen mit allem anderen versioniert, und ein Viewer kann ihn lesen, ohne jemanden zu fragen.

## Der Heartbeat

Eine laufende Aufgabe hängt zu Beginn jedes Schritts und mindestens alle zehn Minuten eine Zeile an ihre `STATUS.md` an:

```
ALIVE 2026-10-25 13:28 step 4: checking the diff
```

Der Viewer färbt eine Aufgabe nach dem **Alter ihres letzten Lebenszeichens und nach nichts sonst**:

| Lampe | Alter des letzten Lebenszeichens |
|---|---|
| alive | 30 Minuten oder weniger |
| quiet | bis zu 120 Minuten |
| old | mehr als 120 Minuten |
| none | die Aufgabe hat nie einen Heartbeat geschrieben (der Graph zeigt diese Lampe; die Wand fasst old und none in einer roten Gruppe zusammen) |

Was die letzte Zeile *sagt* („running“, „almost done“), färbt nichts. Ein toter Agent kann keinen frischen Zeitstempel schreiben, und ein
Agent, der nur „running“ meldet, kann das stundenlang sagen. Der Viewer traut auch einem Heartbeat nicht, der weit in der Zukunft datiert ist. Das letzte Lebenszeichen ist die neueste `ALIVE`-Zeile; auf der
Wand ist es die neuere von dieser und dem Zeitpunkt, zu dem `STATUS.md` zuletzt geändert wurde, und die Kachel nennt, welche der zwei sie benutzt hat. Der Graph und der
Countdown zählen allein die `ALIVE`-Zeile.

Ein Heartbeat beweist, dass etwas lebt, nicht dass es vorankommt. Dafür sind die Gates da.

## Sechs Gates

Ein **Gate** ist eine Frage, die von einer Datei mit einer Zahl darin beantwortet wird. Ein Branch durchläuft sie in dieser Reihenfolge:

| Gate | Frage | Beleg |
|---|---|---|
| 1 merge-bereit | Ist der Branch auf dem Stand der Hauptlinie, baut er, ist er frei von Konflikten? | die Ausgabe der Prüfung |
| 2 Review | Hat jemand, der die Änderung nicht geschrieben hat, den Diff geprüft? | die Befunde, jeweils mit Schweregrad |
| 3 Vereinfachen | Ist die Suite nach einem Aufräumdurchgang (Wiederverwendung, Vereinfachung) noch grün? | das Ergebnis der Suite, vorher und nachher |
| 4 Suite | Läuft die Suite mit dem **vor dem Lauf aufgeschriebenen Soll**, und wurde jede neue Prüfung einmal rot gesehen? | „N von M“ und die Rotprobe |
| 5 Zweitreview | Hat ein *anderer* Prüfer (ein anderes Modell oder eine andere Person) hingesehen, und gab es zusätzlich eine Sicherheitsprüfung, falls die Änderung Sicherheit berührt? | die Befunde |
| 6 Red Team | Hat nach dem Merge ein Angriff auf die zusammengeführte Hauptlinie Erfolg? | jeder Angriff mit erwartetem und beobachtetem Ergebnis |

Regeln rund um die Gates:

- Der Merge ist ein Fast-Forward und geschieht nur, wenn die Gates 1 bis 5 grün sind. Ein Konflikt ist eine Frage an einen Menschen; ein Werkzeug löst ihn nie auf.
- Gate 6 läuft auf dem zusammengeführten Ergebnis. Wird es rot, wird der Merge mit einem Revert-Commit zurückgenommen. Die Historie wird nie
  umgeschrieben, und nichts wird mit `--force` gepusht.
- Ein Gate-Ergebnis ist `pass`, `fail` oder `unknown`. **`unknown` ist ein Ergebnis; Raten ist keines.** Ein Gate, das sich nicht prüfen ließ, wird
  als unbekannt gezeigt, nie als grün.
- Der Demo-Ordner zeigt das Format (`gates/gates-<branch>.json`: Gate-Id, Name, Ergebnis, und für die Suite eine Zahl und die Rotprobe; das `/` des
  Branch-Namens steht im Dateinamen als `-`). gehirn zeichnet sie als Ring aus sechs Segmenten um das Neuron der Aufgabe, deren Branch genau
  `build/<task name>` heißt; eine Aufgabe ohne eine solche Datei hat keinen Ring, und nichts wird erraten. Neben jedem Ergebnis steht die **Stärke seines Nachweises**: *bewiesen*, wenn die Datei sagt, dass der Test einmal
  rot gesehen wurde, *gemeldet*, wenn sie sagt, dass er nicht gezeigt wurde, *unbekannt*, wenn die Datei nichts sagt ([Wörter](WORDS.md)).

## „N von M“

Eine Zahl ohne ihr Soll ist kein Ergebnis. „Alles grün“ und „34 Tests bestehen“ können beide wahr sein für eine Suite, die die Hälfte ihrer Tests verloren hat.

- **M steht vor dem Lauf fest** (das Soll: wie viele Prüfungen es geben muss) und **N wird aus der Ausgabe des Laufs gezählt**, nicht aus der
  Erinnerung.
- Ein übersprungener Test ist kein bestandener. Ein Lauf, in dem null Prüfungen liefen, ist rot.
- Die Zählung wird in beide Richtungen geprüft: Zu jeder erwarteten Prüfung gibt es einen Lauf, und jeder Lauf gehört zu einer erwarteten Prüfung.
- Jeder Bericht nennt `N von M` und sagt, wo die Ausgabe liegt und auf welchem Commit der Lauf stattfand.

## Eine Prüfung zählt erst, nachdem man sie scheitern gesehen hat

Ein Test, der nie rot war, kann womöglich nicht scheitern: Ein leerer Rumpf besteht, ein falscher Pfad besteht, ein Mock, der den Aufruf
verschluckt, besteht. Deshalb wird jede neue Prüfung einmal absichtlich rot gezeigt, bevor ihr Grün zählt. Bei einem Test ist das eine
**Rotprobe** (red probe). Bei einem Prüfwerkzeug ist es ein **absichtlich eingesetzter Fehler** (planted defect). Bei einer ganzen Suite ist es eine **Mutationsprobe**
(Mutation Testing): den Code auf eine realistische Weise kaputt machen, die Tests laufen lassen und ein Scheitern verlangen.

Die Probe selbst braucht Regeln, denn auch eine Probe kann lügen:

1. **Die unbeschädigte Kopie läuft zuerst und muss grün sein.** Sonst bedeutet „rot“ nichts.
2. **Eine Mutante muss wirken.** Die Treffer des ersetzten Textes vorher zählen (genau die geplante Zahl) und nachher (keiner); prüfen, dass sich die
   Datei geändert hat. Eine Mutante, die nichts ändert, wird als „no effect“ gemeldet und lässt den Lauf scheitern. Sie wird nie als erkannt gezählt.
3. **Eine Mutante einer Python-Datei muss noch kompilieren.** Ein Syntaxfehler macht jeden Test rot und beweist nichts.
4. **Blinde Flecken melden.** Nach einem vollständigen Lauf sind die Tests, die keine Mutante je rot gemacht hat, grün, aber unbewiesen. Die Probe
   dieses Repositorys listet sie auf.

Dieses Repository enthält drei Proben ([Demo](../../tests/mutation_probe_demo.py), [Graph-Seite](../../tests/mutation_probe_graph.py),
[Schwärzung und Server](../../tests/mutation_probe_server.py)); die Zahlen stehen im [README](../../README.de.md#wie-dieses-repository-geprüft-wird).
Derselbe Gedanke gilt für die Dokumentation: Die Zahl der toten Links wird von einem Programm gemessen, und dieses Programm hat Tests, die einen
toten Link einbauen und verlangen, dass er gefunden wird ([tools/docs_selftest.py](../../tools/docs_selftest.py)).

## Erst schwärzen, dann kürzen

Zwei Klassen von Fehlern erklären die Regel besser als jedes Argument. Beide sind in diesem Repository durch Tests und Mutanten abgesichert.

- Ein Text wird gekürzt, damit er auf eine Kachel passt, und *dann* auf Geheimnisse geprüft. Der Schnitt lässt `sk-` und neun Zeichen eines
  Schlüssels stehen: zu kurz, als dass irgendeine Regel es erkennt, aber immer noch ein Stück des Schlüssels. Deshalb arbeitet hier jedes Kürzen
  mit Text, der schon geschwärzt wurde (`redact_then_truncate`), und ein Text, der zu lang ist, um als Ganzes geschwärzt zu werden, wird als Ganzes
  ersetzt, nie teilweise gezeigt.
- Eine Seite maskiert (escaped) ihre Ausgabe an einer Stelle und vergisst eine andere. Deshalb gelangt fremder Text über **eine Tür** in HTML
  (`display_text`: schwärzen, dann escapen), und die Content Security Policy der Seite verbietet Skripte auf jeder Seite, die keine braucht, sodass
  eingeschleuster Code auch bei vergessenem Escaping nicht ausgeführt würde.

Die allgemeine Form: *Die Prüfung an die letzte Tür setzen, die Tür zur einzigen Tür machen und im Zweifel sperren (fail closed).* Konnte ein Teil einer
Quelle nicht gelesen werden oder wurde er an seinem Ende abgeschnitten, zeigt der Viewer nichts davon an, auch nicht den gelesenen Teil.

## Hinweise und Befunde

Ein Lauf, ein Prüfer, eine Musterliste ist ein **Hinweis**. Ein Befund braucht eine Messung, die auch anders hätte ausgehen können: eine
Kontrolle, eine Wiederholung, zuerst den Versuch, ihn zu widerlegen. Die Sperrliste der Schwärzung ist ein Hinweis und sagt das auch
([SECURITY.md](SECURITY.md#die-schwärzung-ist-ein-hinweis-kein-beweis)). Das README behauptet nicht, dass diese Methode Agenten besser macht; es
zeigt, wie dieses Repository geprüft wurde, und überlässt den Vergleich dem, der ihn misst.

## Referenz: der Ordner, den gehirn liest

`python3 -m gehirn serve --root DIR` liest diesen Aufbau. Alles ist optional; ein fehlender Teil wird als fehlend gezeigt, nicht erraten.
`python3 -m gehirn demo` schreibt ein vollständiges Beispiel in einen temporären Ordner: Man kann es beim Lesen daneben ansehen.

```
<root>/
  RULES.md                       die Mitte des Graphen; nennt Regeln, Pläne und Repositories
  rules/*.md                     eine Datei je Regel
  plans/PLAN-*.md                eine Datei je Plan; plans/<short>.md kann ein Link auf einen Plan sein; `Visibility: withheld` in den ersten Zeilen lässt ihn weg
  inputs/<plan>/                 optional; suggestion-*.md und braindump-*.md: nur die NAMEN werden gezählt, die Dateien werden nie geöffnet
  tasks/<state>/<name>/          state = ready | running | done
      TASK.md                      erste Überschrift = Titel der Aufgabe
      STATUS.md                    das Log; Zeilen `ALIVE <date> <time>` sind der Heartbeat
      PAUSE.md                     optional; ihr Vorhandensein markiert die Aufgabe als pausiert
      events.jsonl                 optional; der Ereignisstrom, eine JSON-Zeile je Ereignis (siehe EVENTS.md)
      CHANGES.diff                 optional; die letzte Änderung der Aufgabe als Unified Diff, vom Agenten geschrieben
  repos/<name>/                  Git-Repositories, als einfache Dateien gelesen (Branches, Worktrees, aktueller Commit)
  boards/today.md                eine Markdown-Tabelle für das Feld „Today“
  boards/countdown.md            Zielzeit und eine Liste von Einträgen, siehe unten
  boards/needs-you.md            eine nummerierte Liste dessen, was auf einen Menschen wartet
  boards/log.md                  optional; seine letzte Zeile `- YYYY-MM-DD HH:MM text` wird unter „Today“ gezeigt
  topics.txt                     optional; `slug: regulärer Ausdruck auf den Aufgabennamen`, eine je Zeile, `#` für Kommentare; ein wiederholter Slug und
                                 der Slug `other` werden ignoriert; es muss eine reguläre Datei von höchstens 64 KiB sein;
                                 nur eine kleine sichere Teilmenge von Mustern wird genommen, siehe Grenze 9 in SECURITY.md
  gates/gates-<branch>.json      optional; Nachweis der Gates (als Ring des Neurons gezeichnet)
```

**Graph.** Punkte sind die Mittedatei, die Regeln, die Themen, die Repositories, die Pläne und die Aufgaben. Eine **Linie** gibt es nur dort, wo
eine Datei eine andere erwähnt, und jede Linie trägt die Stelle (`file:line`) und den Grund:

| Linie (Text der Oberfläche) | Grund |
|---|---|
| builds on plan | eine Aufgabendatei nennt `PLAN-<name>.md` (oder `plans/<short>.md`) |
| refers to plan | ein Plan nennt einen anderen Plan |
| relies on rule | eine Datei nennt eine Regel als `` `stem` ``, `rules/stem.md` oder `stem.md` (ein einfaches Wort ist keine Erwähnung) |
| works in repo | eine Datei nennt ein Repository mit seinem genauen Namen |
| centre file names | `RULES.md` nennt etwas |
| belongs to topic | der Aufgabenname passt auf den Ausdruck eines Themas in `topics.txt` |
| names | ein Paar, das niemand geplant hat; es wird gezählt und als solches gezeigt, nicht verborgen |

Eine Erwähnung von etwas, das nicht existiert, ergibt keine Linie.

**Plan-Karte.** Wer einen Plan-Punkt auswählt, sieht im selben Feld wie die Linien und die Datei eine Karte mit 14 Feldern: Was, Wo, Wann, Wer, Woher,
Wozu, Wie verknüpft, Wie weit, Wohin, Wie viel, Wann fertig, Wie sicher, Was dagegen und Was fehlt. Sie ist nur lesend. Der Server liefert sie als
`/gehirn/card/<point id>.json` (Schema `object-card.v1`) an einen angemeldeten Browser; der Browser zeichnet sie mit `textContent` und nichts sonst. Jedes
Feld hat einen von fünf Zuständen, als Wort geschrieben und nie nur als Farbe:

| Zustand | Bedeutung |
|---|---|
| `known` | eine Zeile sagt es; das Feld nennt die Zeile (`file:line`) und den Zeitpunkt der Erhebung |
| `unknown` | keine Zeile sagt es; nichts wird geraten und nichts aus einem Dateinamen genommen |
| `not_applicable` | der Plan sagt absichtlich `n/a` |
| `stale` | der Beleg ist älter als seine Quelle (`Checked:` liegt vor `Updated:`) |
| `conflicting` | der Plan und eine Aufgabe, die auf ihm aufbaut, sagen Verschiedenes; beide Werte werden gezeigt |

Die Karte liest den Text des Plans aus dem Abbild, ganz geschwärzt, bevor eine Zeile gelesen oder gekürzt wird. Eine Quelle, die an ihrem Ende abgeschnitten
wurde, liefert gar keinen Kartentext. Alle Zeilen sind optional, und eine fehlende Zeile ist `unknown`, nie „kein Einwand“ oder „null Kosten“:

| Zeile | Feld | Regel |
|---|---|---|
| `Updated:` `Created:` `Checked:` | when | bekannt, wenn `Updated:` ein gültiges `YYYY-MM-DD HH:MM` ist; die Zone ist immer null, die Zeiten sind die Ortszeit des Sammlers |
| `Repo:` `Branch:` `Commit:` | where | bekannt, wenn `Repo:` ganz aus `[A-Za-z0-9._-]+` besteht; sonst unbekannt, damit ein Feld nie Shell-Text trägt |
| `Roles: author=x; executor=y; reviewer=z; owner=w` | who | nur `lead`, `operator`, `builder`, `reviewer`, `red-team` zählen; alles andere ist null und wird nirgends behalten |
| `Origin:` `Reading:` | origin | Art `quoted_unverified`, wenn die Zeile `[owner]` enthält, `recommendation` bei `[proposal]`, sonst `other`; nie eine Entscheidung |
| `Goal:` `Acceptance:` | purpose | nie aus dem Dateinamen gebildet |
| `Progress: N of M <definition>` | progress | bekannt nur, wenn N höchstens M ist, M mindestens eins ist und die Definition nicht leer ist; `n/a` ist nicht zutreffend |
| `Target:` `Delivered:` | target | `n/a` ist nicht zutreffend |
| `Cost: <number> agent-h` oder `min` | cost | ein fehlender Betrag ist unbekannt, nie 0 |
| `Eta: <date> to <date>[, if <condition>]` | eta | `not computable` und alles andere ist unbekannt |
| `Evidence:` `Risk:` `Privacy:` | confidence | drei getrennte Aussagen, keine Gesamtnote; veraltet, wenn `Checked:` vor `Updated:` liegt |
| `Rejected <date> <text>` `Objection: <text>` | objections | keine Zeile ist unbekannt, nicht „keine Einwände“ |
| `Missing: <info> \| role: <role> \| next: <step>` | missing | |
| Linien des Graphen | links | beide Richtungen, mit Art, dem anderen Punkt und der Fundstelle; keine Linie ist unbekannt |
| `Visibility: withheld` in den ersten 20 Zeilen | | der Plan wird ganz weggelassen: kein Punkt, keine Linie, keine Zählung, keine Karte, und seine Route antwortet wie auf eine erfundene Kennung |

Hat eine Aufgabe mit einer Linie der Art „baut auf Plan auf“ eine `Progress:`-Zeile, die vom Plan abweicht, ist `progress` `conflicting` und zeigt beide
Werte mit ihren Quellen, den Plan zuerst. Der Ordner `inputs/<plan>/` ergibt zwei Zahlen auf der Karte (Anregungen und Braindumps); die Dateien werden
nach Namen gezählt und nie geöffnet, ihr Text kann also nicht auf die Seite gelangen. Die Karte trägt außerdem das Alter des Plans in Minuten (null nur, wenn der
Sammler keine Änderungszeit hat).

**Bekannte Grenze.** `Visibility: withheld` versteckt den Plan, nicht seine Erwähnung im Text eines anderen Plans, der gezeigt wird. Gemessen am Demo-Ordner: Die Dateiansicht dieses
Plans enthält den Satz weiterhin; steht die Erwähnung auf einer Verweiszeile eines gezeigten Plans, enthält sie der Auszug dieser Zeile in `data.json` (1 Treffer); und eine Erwähnung in einer `Objection:`-Zeile eines gezeigten Plans landet auf der Karte dieses Plans (1 Treffer). Man schreibt in einen gezeigten Plan nicht, was verborgen bleiben muss.

**Countdown.** `boards/countdown.md`:

```
Target: 2026-10-25 21:40
Duration: 8 hours (free text)

| Item | Task |
|---|---|
| Cache layer ready | alder-cache-layer |
| Release notes | (no task yet) |
```

Die Zielzeit ist die Ortszeit der Maschine, auf der gehirn läuft. Ein Eintrag ist grün, solange der Heartbeat seiner Aufgabe höchstens 15 Minuten
alt ist; ein Eintrag ohne Aufgabe ist grau.

**Grenzen.** Der Graph liest höchstens 64 KiB einer Plan- oder Aufgabendatei, die letzten 8 KiB von `STATUS.md` (am Ende steht der neueste
Heartbeat) und 5.000 Aufgaben. Eine Quelle, die länger als ihre Grenze ist, wird mit einem sichtbaren Hinweis gezeigt, und was hinter dem
Schnitt liegt, ergibt keine Linie. Das Coding-Fenster liest die letzten 256 KiB von `events.jsonl` (eine Zeile über 4 KiB ist kein Ereignis) und eine `CHANGES.diff` von höchstens 64 KiB; ein längerer Diff wird als Ganzes zurückgehalten. Die Daten für die Graph-Seite müssen unter 1 MiB bleiben; ist ein Ordner so groß, dass sie es nicht täten,
antwortet die Seite mit 503, statt einen Teil zu senden.

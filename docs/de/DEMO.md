[English](../DEMO.md) · **Deutsch** <!--lang-->

*Die Screenshots zeigen die englische Oberfläche mit englischen Demo-Texten; sie wurden nicht übersetzt.* <!--lang-->

# Die Demo

```
python3 -m gehirn demo
```

baut ein kleines erfundenes Projekt in einem temporären Ordner, startet den Viewer darauf und entfernt den Ordner, wenn man Strg-C drückt.
**Alles darin ist erfunden.** Keine Seite liest etwas von der Maschine, auf der sie läuft, außer der Uhr.

- [Was im erfundenen Projekt steckt](#was-im-erfundenen-projekt-steckt)
- [Ein Rundgang](#ein-rundgang)
- [Die Geheimnisse, die gefunden werden sollen](#die-geheimnisse-die-gefunden-werden-sollen)
- [Live-Modus](#live-modus)
- [Optionen und was man erwarten kann](#optionen-und-was-man-erwarten-kann)
- [Wie die Bilder entstanden sind](#wie-die-bilder-entstanden-sind)

## Was im erfundenen Projekt steckt

Es benutzt genau den Aufbau, den `serve --root` liest ([Referenz](METHOD.md#referenz-der-ordner-den-gehirn-liest)):

- ein `RULES.md`, das vier Regeln und sechs Pläne nennt, und vier Regeldateien (Heartbeat, Nachweis-Gates, kleine Schritte, nur lesend);
- sechs Pläne mit Verweisen aufeinander und sechs weitere Pläne, die die Zustände der Plan-Karte zeigen ([Referenz](METHOD.md#referenz-der-ordner-den-gehirn-liest)):
  einer mit jeder Zeile gefüllt, einer, dessen Beleg älter ist als seine Quelle, einer mit `n/a`-Zeilen, einer, der nur ein Titel ist, einer, der wie
  Markup und Befehle aussehen soll (er bleibt Text), und einer, der gesperrt ist, sodass der Viewer weder Punkt noch Linie noch Zählung noch Karte dafür zeigt (eine Notiz im Plan `hazel-gauge` nennt ihn aber weiter, und die Dateiansicht dieses Plans zeigt die Notiz: eine bekannte Grenze, siehe [die Methode](METHOD.md#referenz-der-ordner-den-gehirn-liest)). Eine Fortschrittszeile eines Plans und
  eine einer seiner Aufgaben widersprechen sich absichtlich;
- ein Ordner `inputs/` mit Anregungs- und Braindump-Dateien für jeden Plan, geschrieben mit einem Köder-Text, den keine Seite zeigen darf: Der Viewer zählt
  ihre Namen und öffnet sie nie;
- zwölf Aufgaben: neun laufend, eine bereit, zwei fertig. Jede hat ein `TASK.md` und ein `STATUS.md` mit Heartbeat-Zeilen; eine Aufgabe ist pausiert
  (`PAUSE.md`), und zwei haben kein frisches Lebenszeichen, eine davon hat nie einen Heartbeat geschrieben;
- zwei Git-Repositories (mit `git init` erzeugt, erfundene Commits, ein fester erfundener Autor und ein festes Datum) und ein verknüpfter Worktree, drei
  Branches;
- vier Boards: today, countdown, needs-you und eine Log-Zeile;
- sieben Gate-Dateien, die das Format des Belegs zeigen (grün mit gesehener Rotprobe, grün ohne eine, rot, teilweise unbekannt, erledigt), benannt nach dem
  Branch der Aufgabe, zu der sie gehören, damit die 3D-Ansicht ihren Ring zeichnen kann;
- ein Ereignisstrom (`events.jsonl`, [das Format](EVENTS.md)) für acht der zwölf Aufgaben, mit jeder Art von Ereignis und fünf Arten von Agenten, und ein
  letzter Diff (`CHANGES.diff`) für sechs davon. Das sind die Dateien, die die Neuronen und das Coding-Fenster speisen;
- eine Datei `boards/quota.json` mit erfundenen Nutzungszahlen, als simuliert gekennzeichnet. Noch zeigt sie nichts an; sie ist das Beispiel für die geplante Kontingent-Anzeige.

Die Namen stammen aus einer festen erfundenen Liste: Bäume und Flüsse für Projekte, `agent-01` und so weiter für Agenten, drei Rollen. Es gibt darin keine
Vornamen, keine Orte und keine Firmen.

Derselbe Seed ergibt denselben Ordner, Byte für Byte (die Alter der Heartbeats sind relativ zu „jetzt“; der Test vergleicht sie als Alter). `--seed N` ergibt
ein anderes erfundenes Projekt.

## Ein Rundgang

**Startseite** (`/`). Eine Zählung der Aufgaben nach Lampe.

![Die Startseite (Demo, englische Oberfläche): neun Aufgaben laufen, vier alive, drei quiet, zwei ohne Lebenszeichen](../img/home.png)

**Wand** (`/arms`). Eine Kachel je laufender Aufgabe, nach Lampe gruppiert. Die Lampe ergibt sich aus dem Alter des letzten Lebenszeichens (das neuere von der letzten `ALIVE`-Zeile
und der letzten Änderung von `STATUS.md`); die Kachel sagt, welche Quelle sie benutzt hat. Die pausierte Aufgabe trägt eine Markierung. Eine Aufgabe ganz ohne Heartbeat fällt auf das Alter von `STATUS.md` zurück und sagt das.
Die Themen-Tabs kommen aus der `topics.txt` des Demo-Ordners.

![Die Wand (Demo, englische Oberfläche): neun Kacheln in drei Gruppen](../img/arms.png)

**Countdown** (`/countdown`). Eine Zielzeit und sechs Einträge. Ein Eintrag ist nur grün, solange seine Aufgabe einen Heartbeat hat, der höchstens 15
Minuten alt ist; einer hat gar keine Aufgabe, einer hat eine Aufgabe, die nie einen Heartbeat geschrieben hat.

![Der Countdown (Demo, englische Oberfläche): sechs Einträge, zwei davon mit frischem Lebenszeichen](../img/countdown.png)

**Graph** (`/gehirn`). Regeln, Pläne, Themen, Repositories und Aufgaben als Punkte; die Linien sagen, warum zwei Punkte zusammenhängen. Ein Klick auf einen
Punkt zeigt seine Linien und seinen Text; über einer Linie zu schweben zeigt die Stelle in der Datei, an der der eine den anderen nennt. Zum Ausprobieren:

- die Schaltflächen *Rings*, *Topics*, *Links* (drei Anordnungen derselben Daten);
- die Legende: Jede Art von Punkt und jede Art von Linie lässt sich abschalten; jeder Linientyp hat sein eigenes Strichmuster, sodass er auch in
  Schwarz-Weiß lesbar ist;
- das Suchfeld (`alder`);
- *Rotate* und die Ansichtsmodi oben (night, day, black and white, paper, Terminal, Retro).

![Die Graph-Seite (Demo, englische Oberfläche)](../img/gehirn.png)

**3D-Gehirn** (`/gehirn`, die Schaltfläche *Brain 3D* neben den drei flachen Ansichten). Dieselben Punkte, in zwei Hemisphären angeordnet ([wie](BRAIN-LAYOUT.md)). Zum Ausprobieren:

- ziehen zum Drehen, Mausrad oder zwei Finger zum Zoomen, auf der Tastatur die Pfeiltasten, `+`, `-` und `0` (*Reset view* ist dasselbe wie `0`); die Schaltfläche *List*, die alle Neuronen als Liste zeigt und für jeden, der das Bild nicht benutzen kann,
  dasselbe leistet wie das Bild; die Schaltfläche *All lines*: In einem großen Graphen werden nur die Linien bis zum Repository-Ring und die der Auswahl gezeichnet, und diese Schaltfläche zeichnet jede Linie;
- die Farbe eines Neurons ist seine Lampe, seine Größe wächst mit der Zahl seiner Linien, und ein Ring aus sechs Segmenten darum ist der Gate-Nachweis der Aufgabe, falls
  es einen gibt (gefüllt: pass, durchkreuzt: fail, leer: unknown; die Form trägt die Bedeutung, nicht nur die Farbe);
- die Schaltfläche *Firing on*, die das Feuern ausschaltet, und die Einstellung „reduzierte Bewegung“ des Systems, die dasselbe tut;
- die Schaltfläche *Privacy view*, die Namen und Pfade durch neutrale Bezeichnungen ersetzt („Task 7“), für ein Foto des Bildschirms;
- ein Klick auf ein Neuron: das Coding-Fenster.

**Coding-Fenster.** Die letzten Schritte der gewählten Aufgabe als farbige Leiste und als Liste (lesen, schreiben, testen, Werkzeug, Fehler); darunter der letzte Diff mit
seinen hinzugefügten und entfernten Zeilen und der Gate-Ring mit der Stärke des Nachweises als Wort und Symbol. Alles ist Text; die sechs Köder-Geheimnisse unten erscheinen darin nur als
`[key]`, `[email]` und so weiter. Aufgaben ohne Ereignisstrom zeigen ein leeres Fenster und sagen, was nicht beobachtet wird.

## Die Geheimnisse, die gefunden werden sollen

Sechs erfundene Geheimnisse liegen **im Klartext** in den Demo-Dateien, mit Absicht, auch in den Ereignisströmen und den Diffs: ein Schlüssel (`sk-demo-` und 40 Zeichen), eine Mailadresse, eine
Telefonnummer (`+1 555 0100`), ein Koordinatenpaar, ein Schlüssel, der zu lang ist, um in einem Stück geschwärzt zu werden, und ein Signalwort für Geheimnisse, geschrieben mit einem versteckten
Rechts-nach-links-Zeichen. Die Seiten zeigen sie als `[key]`, `[email]`, `[phone]`, `[position]` oder gar nicht. Zwei davon sieht man in den
Bildern oben: die Zeile *debug output: [key]* auf einer Kachel und die Telefonnummer im Feld *Needs you*.

Um die Rohdateien zu sehen, den Ordner bauen, ohne ihn auszuliefern (und ihn danach löschen):

```
python3 -c "from gehirn import demo; print(demo.create().root)"
```

Die Tests belegen beide Seiten: `tests/test_demo.py` verlangt, dass jedes der sechs im Rohtext steht und nach der echten Schwärzung weg ist, und seine
Mutationsprobe ([tests/mutation_probe_demo.py](../../tests/mutation_probe_demo.py)) schaltet die Schwärzung ab und verlangt, dass alle sechs Prüfungen rot werden.
Was die Schwärzung *nicht* erkennt, steht in [SECURITY.md](SECURITY.md#die-schwärzung-ist-ein-hinweis-kein-beweis).

## Live-Modus

```
python3 -m gehirn demo --live
```

Ein Hintergrund-Thread spielt die Agenten: Alle 20 Sekunden hängen ein bis drei der laufenden Aufgaben eine Heartbeat-Zeile und ein Ereignis an. In jeder dritten Runde landet
ein erfundener Commit in einem Demo-Repository, und nach sechs Runden ändert sich ein Gate-Ergebnis, sodass jede Art von Neuigkeit in der 3D-Ansicht auftaucht. Nach drei
Minuten verstummt `agent-07`. Eine echte Stille bräuchte zwei Stunden, bis die Lampe rot wird, deshalb verschiebt die Simulation die eigenen
Zeitstempel dieses Agenten in die Vergangenheit zurück (auf ein Alter von 45 Minuten, eine Minute später auf 150), und die Lampe wird gelb, dann rot, während man zusieht. Das ist eine
Simulation, und sie sagt das auf der Konsole und auf jedem Board. Sie berührt nur Dateien des temporären Ordners.

Eine Seite neu laden, um die Änderung zu sehen; die Wand aktualisiert ihre Daten höchstens alle zwei Minuten, der Graph alle zehn. Die 3D-Ansicht fragt von selbst alle 5 Sekunden nach Neuigkeiten, sodass ihre
Neuronen feuern, während man zusieht.

## Optionen und was man erwarten kann

| Befehl | Wirkung |
|---|---|
| `python3 -m gehirn demo` | Seed 7, statisch |
| `python3 -m gehirn demo --seed 3` | ein anderes erfundenes Projekt |
| `python3 -m gehirn demo --live` | simulierte Heartbeats, ein Agent stirbt |
| `python3 -m gehirn doctor` | prüft Python, die Ablehnung anderer Adressen als Loopback und die Skript-Hashes |

Die Adresse benutzt einen freien Port, und der Token ist bei jedem Start neu; den Token auf der Login-Seite einfügen. Gehen Port oder Token verloren,
die Demo stoppen (Strg-C) und neu starten. Die Demo braucht `git` für die zwei erfundenen Repositories.

## Wie die Bilder entstanden sind

`python3 tools/screenshots.py` startet die Demo mit dem obigen Befehl, meldet sich mit dem ausgegebenen Token an, öffnet jede Seite in Headless-Chrome
bei 1440 Pixeln Breite und speichert die PNG-Dateien in `docs/img/`, wobei jeder Text- und Zeit-Chunk aus der Datei entfernt wird. Die Bilder
zeigen die Daten der Demo und sonst nichts; jedes wurde angesehen, bevor es eingecheckt wurde.

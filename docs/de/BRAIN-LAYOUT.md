[English](../BRAIN-LAYOUT.md) · **Deutsch** <!--lang-->

# Gehirn-Aufbau (Vertrag `brain-layout.v1`)

Diese Seite ist der Vertrag dafür, wo ein Neuron in der 3D-Ansicht des Gehirns sitzt. Der Browser-Renderer und jeder andere Viewer, der dasselbe Bild haben will, platzieren ein
Neuron mit derselben Formel, und jede Umsetzung beweist sie an den zehn Testpunkten unten (Toleranz 1e-6). Die Formel steht auch als Code in
`tools/brain_layout_ref.py`; die Golden-Datei `tests/fixtures/brain-layout.v1.json` wird aus diesem Code erzeugt, und
`tests/test_w3d_scaffold.py` scheitert, wenn diese Seite, der Code und die Golden-Datei auseinanderlaufen.

Die Form wird berechnet, nicht geladen: keine Modelldatei, keine Zufallszahlen, keine Uhr. Dieselben Daten ergeben auf jeder Maschine dasselbe Bild.

## Koordinaten

* x = links (-) nach rechts (+), y = unten (-) nach oben (+), z = hinten (-) nach vorn (+, der Frontalpol). Einheit 1 = die halbe Länge des Gehirns.
* Zwei Hemisphären, jede eine gestauchte Kugel mit den Halbachsen `ax = 0.42` (Breite), `ay = 0.72` (Höhe), `az = 1.00` (Länge). Sie sind zentriert bei
  `x = -(gap / 2 + ax)` (links, Seite 0) und `x = +(gap / 2 + ax)` (rechts, Seite 1) mit einem Spalt `gap = 0.08` dazwischen.
  (0,42 ergibt eine Breite von 1,76 bei einer Länge von 2,00, nahe an einem echten Gehirn; eine breitere Kugel machte das Gehirn breiter als lang.)
* Die Unterseite ist abgeflacht: Eine Höhe unter `y = -0.45` wird mit `0.6` skaliert (nur der Teil unterhalb der Linie).
* Furchen: Die Oberfläche wird um 3,5 Prozent ihres Radius hinein- und herausgedrückt (`FURROW` im Code), dem Verlauf von `f` folgend, dem Mittelwert dreier fester Sinuswellen (siehe den Code).

## Welches Neuron wohin kommt

1. **Art und Tiefe.** Die Art eines Punktes (`s` in `data.json`) legt fest, wie tief er liegt, als Anteil `rho` des Weges von der Mitte seiner
   Hemisphäre zur Oberfläche: Regel `r` 0,25, Thema `t` 0,50, Repo `g` 0,65, Plan `p` 0,80, Aufgabe `a` 0,90 bis 0,98 (die Rinde; der Anteil wächst mit dem
   Index in seiner Gruppe). Die Mittendatei `m` sitzt in der Mitte (x = y = z = 0; mehrere werden in Schritten von 0,02 entlang x aufgereiht).
2. **Sektor.** Es gibt acht Sektoren, `sector = 2 * lobe + side`, Lappen 0 frontal, 1 parietal, 2 temporal, 3 okzipital, Seite 0 links, 1 rechts.
   Das Thema (Feld `b`) eines Punktes wird in der Liste `bereiche` von `data.json` nachgeschlagen: Der n-te Eintrag (von 0 an gezählt) ergibt den Sektor `n mod 8`.
   Ein Punkt, dessen Thema nicht in der Liste steht, kommt in den Hinterhauptslappen, die Seite ergibt sich aus der Parität seines Index (sodass sie sich auf beide Seiten verteilen).
   Jeder Lappen ist ein Fenster von Winkeln (`psi` vom Frontalpol aus, `chi` um die Vorn-Hinten-Achse: 0 oben, pi/2 seitlich, pi unten), im Code aufgelistet.
3. **Platz innerhalb eines Sektors.** Die Punkte desselben Sektors und derselben Art werden nach dem Hex-Digest von `sha256(id)` (UTF-8) geordnet. Der Index eines Punktes ist sein
   Platz in dieser Ordnung, `count` die Größe der Gruppe. Dann ergibt `place(sort, sector, index, count)` x, y, z: `psi` läuft linear mit
   `(index + 0.5) / count`, `chi` läuft mit der Goldener-Schnitt-Folge `((index + 0.5) * 0.6180339887498949) mod 1`. Ein neuer Punkt verschiebt deshalb
   nur seine Nachbarn im selben Sektor und in derselben Art.
4. **Gruppen.** Eine Gruppe ist das Paar (Art, Sektor); die Mittendateien `m` bilden eine Gruppe über alle Sektoren. Für einen Punkt, dessen Thema nicht in `bereiche` steht,
   ist der Index, der seine Seite wählt, sein Platz unter den Punkten derselben Art mit unbekanntem Thema, in sha256-Ordnung. Der Browsercode und
   `layout_all` in `tools/brain_layout_ref.py` tun genau das; jede andere Umsetzung muss es ebenso tun.

Kein Punkt darf im Spalt liegen: Jeder Punkt außer der Mittendatei hat `|x| >= 0.02` (der Code und die Tests prüfen das an 2000 erzeugten Punkten).

## Die zehn Testpunkte

| # | name | sort | sector | index / count | x | y | z |
|---|---|---|---|---|---|---|---|
| 1 | centre | m | 0 | 0 / 1 | 0.000000 | 0.000000 | 0.000000 |
| 2 | rule-core | r | 0 | 0 / 1 | -0.475863 | 0.097868 | 0.206213 |
| 3 | topic-frontal-right | t | 1 | 0 / 3 | 0.478989 | 0.117152 | 0.487722 |
| 4 | repo-parietal-left | g | 2 | 1 / 4 | -0.718712 | 0.151398 | 0.154665 |
| 5 | plan-temporal-right | p | 5 | 0 / 2 | 0.743052 | -0.226581 | 0.267966 |
| 6 | task-frontal-left-first | a | 0 | 0 / 5 | -0.489193 | 0.180105 | 0.902868 |
| 7 | task-frontal-right-last | a | 1 | 4 / 5 | 0.735831 | -0.292718 | 0.588148 |
| 8 | task-temporal-left-mid | a | 4 | 2 / 7 | -0.729239 | -0.435995 | 0.227533 |
| 9 | task-occipital-right-alone | a | 7 | 0 / 1 | 0.530045 | 0.432139 | -0.680046 |
| 10 | task-parietal-left-of-nine | a | 2 | 3 / 9 | -0.260252 | 0.548444 | 0.201563 |

Ordnungsprobe (sha256-Rang): Die Ids `a000000000004, a000000000002, a000000000001, a000000000003` ergeben
`a000000000001, a000000000003, a000000000002, a000000000004`.

## Was eine Umsetzung zeigen muss

* die zehn Punkte auf 1e-6 (die Golden-Datei hat die genauen Zahlen und die Konstanten);
* dasselbe Ergebnis, wenn die Eingabepunkte in anderer Reihenfolge ankommen;
* keinen Punkt im Spalt, und Ringe, die für Regel, Thema, Repo und Plan tiefer liegen als für eine Aufgabe.

Nicht Teil dieser Fassung des Vertrags: eine zusätzliche Schläfenwölbung und die Furchenlinien als eigene Geometrie (ein Renderer darf
sie zeichnen; die Orte der Neuronen hängen nicht davon ab).

[English](../EVENTS.md) · **Deutsch** <!--lang-->

# Ereignisstrom (Schema `gehirn-event.v1`)

Jeder Aufgabenordner darf eine `events.jsonl` enthalten: ein JSON-Objekt je Zeile, nur anhängend, geschrieben von dem Agenten, der in diesem Ordner arbeitet (oder von einem Hook oder einem
Git-Hook in seinem Auftrag). Der Leitstand liest sie nur. Er zeigt die Zeilen als Schritte im Coding-Fenster, als feuernde Neuronen und als Gate-Ringe.
Die Heartbeat-Zeile `ALIVE ...` in `STATUS.md` bleibt, wie sie ist; der Strom ergänzt sie.

## Eine Zeile

```json
{"v":1,"at":"2026-10-25T20:31:10","kind":"tool","agent":"claude-code","src":"hook","name":"Edit","path":"gehirn/cache.py"}
```

Immer: `v` (die Zahl 1), `at` (Ortszeit `YYYY-MM-DDTHH:MM:SS`, ohne Zone), `kind`, `agent`, `src`.
`agent` ist einer von `claude-code`, `codex`, `agy`, `deepseek`, `qwen`, `other`. `src` ist einer von `hook`, `cli`, `git`, `wrapper`, `demo`.

| `kind` | weitere Felder (erforderlich, sofern nicht als optional gekennzeichnet) |
|---|---|
| `start` | keine |
| `end` | `result`: `done`, `stopped` oder `failed` |
| `step` | `text` |
| `tool` | `name` (Buchstaben, Ziffern, `_.:-`, höchstens 60), `path` (optional; relativ zum Repo, kein `..`) |
| `commit` | `repo` (Name), `sha` (7 bis 40 Hex-Ziffern), `subject` |
| `test` | `passed`, `total` (ganze Zahlen, `passed <= total`), `red_probe`: `seen` oder `not-shown` |
| `gate` | `gate`: `T1` bis `T6`, `result`: `pass`, `fail` oder `unknown`, `count` (optional; Text wie `12 of 12`) |
| `error` | `text` |

## Grenzen

* Eine Zeile hat höchstens 4096 Bytes; der Schreiber lehnt eine längere ab, der Leser zählt sie und zeigt nie ein Stück davon.
* Jeder Text hat höchstens 300 Zeichen. Ein Pfad ist ein Text.
* Der Leser sieht nur die letzten 256 KiB von `events.jsonl` und verwirft die erste Zeile dieses Fensters (sie kann abgeschnitten sein). Das Replay darf auch `events.1.jsonl` lesen.
* Der Schreiber benennt `events.jsonl` bei 1 MiB in `events.1.jsonl` um (eine Generation). Er kürzt nie eine Datei. Er legt die Datei mit Modus 0600 an.
* Einen Text mit einem einzelnen Surrogat (ein Byte, das kein UTF-8 ist) lehnt der Schreiber ab, und der Leser nimmt ihn nicht an.
* Eine leere Zeile wird übersprungen, nicht gezählt. Der Schreiber schreibt nie eine; ein Schreiber, der die Sperre nicht beachtet, kann eine hinterlassen.
* Eine Zeile, die der Leser nicht versteht (kein JSON, unbekannte `kind`, fehlendes oder falsches Feld), wird als „nicht erkannt“ gezählt und nicht gezeigt. Ein unbekannter zusätzlicher Schlüssel
  wird verworfen. Ein `at`, das mehr als 5 Minuten vor der Uhr des Collectors liegt, zählt als „Zukunft“.

## Was nie geschrieben wird

* Keine Werkzeugeingabe, kein Shell-Befehl, kein Dateiinhalt. Eine `tool`-Zeile trägt den Werkzeugnamen und, falls es einen gibt, den relativen Pfad, sonst nichts.
* Kein Geheimnis: Texte werden beim LESEN geschwärzt (die eine Tür `gehirn.redact`), und der Schreiber führt keine zweite Wortliste. Trotzdem keine Geheimnisse in
  `text` schreiben; die Schwärzung ist ein Sicherheitsnetz, keine Erlaubnis.

## Schreiben

`python3 -m gehirn event --root DIR --task DIR --kind step --text "reading the config"` hängt eine Zeile an. Der Aufgabenordner muss unter `<root>/tasks/` liegen
und darf kein Link sein. `GEHIRN_TASK_DIR` nennt den Aufgabenordner, wenn `--task` fehlt. Eine Zeile wird mit einem einzigen `write` im Anhänge-Modus geschrieben, sodass zwei
gleichzeitige Schreiber nie eine Zeile zerreißen. Die gemeinsame Prüftür für Schreiber und Leser ist `gehirn.events.validate_event`.

## Fixtures

`tests/fixtures/events.v1.jsonl` ist ein erfundener Strom mit den sechs Köder-Geheimnissen aus `tests/fixtures/w3d-baits.json` in den Texten, einer abgeschnittenen ersten Zeile, einer unbekannten
Art, einem fehlenden Feld, einer Zeile, die kein JSON ist, und einer Zeile aus der Zukunft. `events.v1.expect.json` nennt, wie viele Zeilen als was zählen. Kein Köder-Fragment darf in
irgendeiner Ausgabe erscheinen, die aus dieser Datei gebaut wird.

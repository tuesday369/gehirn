[English](../AGENTS.md) · **Deutsch** <!--lang-->

# Agenten an den Ereignisstrom anschließen

Der Leitstand kann zeigen, was ein Agent tut, während er arbeitet: Schritte, Werkzeuge, Commits, Tests, Gate-Ergebnisse. Dafür schreibt der Agent (oder etwas, das neben ihm läuft)
eine Zeile je Ereignis in `events.jsonl` in seinem eigenen Aufgabenordner; das Format steht in [EVENTS.md](EVENTS.md). Der Leitstand selbst
liest nur. Diese Seite sagt, wie jeder Agent angeschlossen wird, was jeder liefert und, ebenso wichtig, was **nicht** beobachtet wird.

## Die drei Wege hinein

| Weg | Was es ist | Wer ihn benutzt |
|---|---|---|
| `python3 -m gehirn event` | der Schreiber: ein Befehl, eine Zeile | jeder Agent und jedes Skript; die anderen zwei Wege rufen ihn auf |
| `contrib/claude-code-hook.py` | ein Claude-Code-Hook: Werkzeugnamen, Sitzungsstart und -ende | Claude Code |
| `contrib/git-post-commit` | ein Git-Hook: eine `commit`-Zeile je Commit | jeder Agent, der in einem Repository committet, das ihn hat |

Der Schreiber ist die einzige Stelle dieses Projekts, die in einen Ordner schreibt, in dem ein Agent arbeitet, deshalb ist er streng. Er hängt an `<task>/events.jsonl` an und an nichts sonst:

* der Aufgabenordner muss genau `<root>/tasks/<state>/<name>` sein (`<state>` ist `running`, `ready` oder `done`); er wird nie angelegt;
* kein `..` im Ordnertext, kein Link auf dem Weg und keiner an der Stelle der Stromdatei, kein zweiter Name für sie (ein harter Link), keine FIFO, kein Ordner;
* eine Zeile wird mit derselben Tür geprüft, die der Leser benutzt (`gehirn.events.validate_event`), und mit einem einzigen `write` im Anhänge-Modus geschrieben, während eine Sperre gehalten wird;
* eine volle Datei (1 MiB) wird in `events.1.jsonl` umbenannt, nie gekürzt; eine halbe Zeile, die ein abgestürzter Schreiber hinterlässt, bleibt eine Zeile für sich;
* eine Ablehnung endet mit Status 1, schreibt **nirgends** etwas und gibt ein festes Grundwort aus, nie einen Wert, den man übergeben hat.

## Die Umgebung

| Variable | Bedeutung |
|---|---|
| `GEHIRN_ROOT` | der Ordner im dokumentierten Aufbau (`--root`) |
| `GEHIRN_TASK_DIR` | der Aufgabenordner dieses Agenten (`--task`) |
| `GEHIRN_AGENT` | `claude-code`, `codex`, `agy`, `deepseek`, `qwen` oder `other` (nur der Git-Hook; die anderen Wege nennen den Agenten selbst) |
| `GEHIRN_HOME` | optional: der Klon dieses Projekts, wenn `gehirn` nicht im Importpfad liegt |

Wer den Agenten startet, setzt `GEHIRN_ROOT` und `GEHIRN_TASK_DIR` für ihn. Ohne beide tun die Hooks nichts, und zwar still.

## Claude Code

Der Hook macht aus Hook-Ereignissen Zeilen:

| Hook-Ereignis von Claude Code | Zeile |
|---|---|
| `PostToolUse` | `tool` mit dem Werkzeugnamen und, bei Dateiwerkzeugen, dem Pfad relativ zur git-Wurzel des Arbeitsverzeichnisses |
| `SessionStart` | `start` |
| `SessionEnd` | `end` mit dem Ergebnis `done` |
| `Stop` | `end` mit dem Ergebnis `stopped` (der Agent wartet auf einen; die nächste Werkzeugzeile zeigt, dass er wieder arbeitet) |
| `SubagentStart`, `SubagentStop` | `step` mit den festen Wörtern „subagent started“ und „subagent stopped“ (das Ende eines Subagenten ist nicht das Ende der Aufgabe) |

Was der Hook nie schreibt: einen Befehl, einen Prompt, einen Dateiinhalt, eine Werkzeugantwort, einen Transkriptpfad, den Namen eines Subagenten. Von diesen Feldern führt kein Codepfad
zur Zeile, das Versprechen hängt also nicht von einer Wortliste ab. Werkzeugnamen stammen aus einer festen Liste; ein Werkzeug eines MCP-Servers wird als `mcp` geschrieben, jedes andere
Werkzeug als `other`. Ein Pfad wird nur geschrieben, wenn er unterhalb des Arbeitsverzeichnisses der Sitzung liegt und dieses Verzeichnis in einem git-Arbeitsbaum liegt; er ist relativ zur
Wurzel dieses Arbeitsbaums und hat kein `..`. Ohne Arbeitsbaum, oder wenn die Wurzel `/` oder der Heimatordner ist (oder ein Ordner darüber), trägt die Zeile keinen Pfad: Eine Sitzung, die
im Heimatordner gestartet wurde, bringt nie die Namen privater Dateien auf eine Seite.

Der Hook ist fehlertolerant: Geht er kaputt, gibt er eine kurze Notiz auf stderr aus und endet mit 0, sodass ein kaputter Hook nie einen Agenten anhält. Eine Ablehnung des Schreibers zählt als solcher Defekt.

**Der Einbau ist ein manueller Schritt, und dieses Repository nimmt ihn nie vor.** Den Hook in die eigenen Claude-Code-Einstellungen eintragen; die genaue Form gegen die Dokumentation der eigenen Version prüfen:

```json
{
  "hooks": {
    "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SessionStart": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SessionEnd": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SubagentStart": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "python3 -I /path/to/gehirn/contrib/claude-code-hook.py"}]}]
  }
}
```

`python3 -I` führt den Hook isoliert aus (keine `PYTHON*`-Variablen, kein Nutzer-site-Ordner), sodass nur `GEHIRN_HOME` und der Klon entscheiden, welches `gehirn` geladen wird.

Dann die Sitzung mit den zwei gesetzten Variablen starten:

```sh
GEHIRN_ROOT=/path/to/root GEHIRN_TASK_DIR=/path/to/root/tasks/running/my-task claude
```

Ohne Claude Code ausprobieren: `echo '{"hook_event_name":"Stop"}' | GEHIRN_ROOT=... GEHIRN_TASK_DIR=... python3 contrib/claude-code-hook.py`.

## Git-Hook (jeder Agent, der committet)

```sh
ln -s /path/to/gehirn/contrib/git-post-commit /path/to/repo/.git/hooks/post-commit
```

Nach jedem Commit schreibt er eine `commit`-Zeile: den Namen des Repository-Ordners, den vollen sha von `HEAD` und die erste Zeile der Nachricht (bei 300 Zeichen gekürzt).
Er ist in Python geschrieben und ruft git mit einer Argumentliste auf, sodass eine Nachricht mit Anführungszeichen oder `$(...)` nur Text ist. Er lässt nie einen Commit scheitern. `GEHIRN_AGENT`
in der Umgebung des Agenten setzen, damit die Zeile den richtigen nennt; ohne sie steht `other` in der Zeile. Wer den Hook kopiert statt ihn zu verlinken, setzt `GEHIRN_HOME`.

## Codex, agy, DeepSeek und Qwen: ein Wrapper und der Git-Hook

Diese Agenten werden von außen angeschlossen: ein paar Zeilen um den Lauf herum, dazu der Git-Hook für Commits.

```sh
export GEHIRN_ROOT=/path/to/root GEHIRN_TASK_DIR=/path/to/root/tasks/running/my-task GEHIRN_AGENT=codex
python3 -m gehirn event --kind start --agent codex --src wrapper
codex exec "the task"          # oder der Befehl des eigenen Agenten
if [ $? -eq 0 ]; then result=done; else result=failed; fi
python3 -m gehirn event --kind end --agent codex --src wrapper --result "$result"
```

Für die anderen `--agent agy`, `--agent deepseek` oder `--agent qwen` benutzen. Ein Skript, das Tests ausführt, kann eine `test`-Zeile ergänzen, ein Gate-Runner eine `gate`-Zeile:

```sh
python3 -m gehirn event --kind test --passed 11 --total 12 --red-probe seen
python3 -m gehirn event --kind gate --gate T4 --result pass --count "12 of 12"
```

Codex hat einen eigenen Hook-Mechanismus. Sein Ereignisformat wurde für dieses Projekt nicht gemessen, deshalb werden für ihn keine Werkzeugzeilen behauptet und keine geschrieben.

## Was jeder Agent liefert (Abdeckung)

„Ja“ heißt: Die Zeilenart wird ohne Zutun des Agenten geschrieben. „Auf Aufruf“ heißt: Die Zeile gibt es nur, wenn ein Skript oder der Agent selbst `gehirn event` aufruft. „Nicht beobachtet“ heißt:
nichts in diesem Aufbau kann es sehen, und der Leitstand sagt das im Feld des Neurons („not observed: tool“), statt eine Lücke zu zeigen, die wie Ruhe aussieht.

| Art | Claude Code | Codex | agy | DeepSeek | Qwen |
|---|---|---|---|---|---|
| `start` | ja (Sitzungsstart) | ja (Wrapper) | ja (Wrapper) | ja (Wrapper) | ja (Wrapper) |
| `end` | ja (Sitzungsende, Stopp) | ja (Wrapper) | ja (Wrapper) | ja (Wrapper) | ja (Wrapper) |
| `tool` | ja (Name, Pfad bei Dateiwerkzeugen) | nicht beobachtet | nicht beobachtet | nicht beobachtet | nicht beobachtet |
| `commit` | ja (Git-Hook) | ja (Git-Hook) | ja (Git-Hook) | ja (Git-Hook) | ja (Git-Hook) |
| `step` | nur Start und Stopp von Subagenten | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf |
| `test` | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf |
| `gate` | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf |
| `error` | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf | auf Aufruf |

Was kein Agent liefert, mit Absicht: Überlegungen, Prompts, Dateiinhalte, Befehlszeilen und Befehlsausgaben. Eine `tool`-Zeile sagt, welches Werkzeug an welcher Datei gearbeitet hat, nie, was es dort getan hat.
Ebenfalls fehlt: Der Wrapper sieht nur den ganzen Lauf, nicht seine Schritte, und `commit` braucht den Git-Hook in jedem Repository, in dem der Agent committet.
Eine von Hand mit `--text` geschriebene Zeile trägt, was man ihr gibt; der Leser schwärzt Texte beim Lesen, aber man schreibt keine Geheimnisse hinein.

## Ohne einen echten Agenten prüfen

```sh
python3 -m unittest tests.test_w3d_event_writer tests.test_w3d_hooks
python3 -m tests.mutation_probe_event
```

Die Hook-Tests füttern das echte Skript mit erfundenen Hook-Eingaben, die in jedem Feld, das Inhalt tragen könnte, geheim aussehende Werte haben, und verlangen, dass kein Teil davon im Strom
auftaucht. Die Probe bricht den Schreiber und die Hooks absichtlich, ein Stück nach dem anderen, und verlangt, dass die Tests rot werden.

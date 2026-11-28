[English](../../SECURITY.md) · **Deutsch** <!--lang-->

# Sicherheit

gehirn ist ein **lokales Werkzeug für eine Person auf einer Maschine**. Es liest Dateien und zeigt sie in einem Browser-Tab. Es ist nicht für mehrere
Nutzer, für ein Netzwerk oder für das Internet gebaut: nicht hinter einen öffentlichen Proxy stellen.

- [Ein Problem melden](#ein-problem-melden)
- [Bedrohungsmodell](#bedrohungsmodell)
- [Was vorhanden ist](#was-vorhanden-ist)
- [Die Schwärzung ist ein Hinweis, kein Beweis](#die-schwärzung-ist-ein-hinweis-kein-beweis)
- [Bekannte Grenzen](#bekannte-grenzen)
- [Wie man diese Aussagen prüft](#wie-man-diese-aussagen-prüft)

## Ein Problem melden

Wer einen Weg an einem der unten genannten Schutzmechanismen vorbei findet, meldet ihn bitte **privat** (über die private Security Advisory der
Hosting-Seite, falls sie eine anbietet) und ohne die Einzelheiten zuvor zu veröffentlichen. Am nützlichsten ist eine Meldung mit minimaler
Reproduktion und der Ausgabe von `python3 -m gehirn doctor`. Dies ist ein Preview-Release, das von einer Person betreut wird; mit einer Antwort ist in Tagen
zu rechnen, nicht in Stunden.

## Bedrohungsmodell

**Was schützenswert ist.** Der Inhalt des Ordners, auf den gehirn gerichtet wird (Pläne, Aufgabendateien, Logs und die Schritte und Diffs, die Agenten in ihre Aufgabenordner schreiben, können versehentlich
einen Schlüssel oder ein Kontaktdatum enthalten), und der Token der laufenden Instanz.

**Wogegen es verteidigt**

| Angreifer | Verteidigung |
|---|---|
| Eine Webseite im Browser, die versucht, mit dem lokalen Server zu sprechen | Origin- und Fetch-Site-Prüfungen beim Login, `SameSite=Strict`-Cookie, strikte Content Security Policy, für alles ist der Token nötig |
| Ein anderer Nutzer oder Prozess auf der Maschine, der den Token nicht kennt | die Session-Sperre bei jeder Anfrage; der Token wird einmal ausgegeben und nur im Speicher gehalten (zum Cookie aber siehe [Grenze 2](#bekannte-grenzen)) |
| Feindlicher Text in den gezeigten Dateien (Markup, Skripte, Steuer- und bidirektionale Zeichen, sehr lange Zeilen) | eine Tür für fremden Text (schwärzen, dann escapen), eine CSP, die auf keiner Seite außer der Graph-Seite ein Skript erlaubt, eine Nonce auf den zwei Skripten dieser Seite |
| Ein feindlicher Ordner (Links statt Dateien oder Ordner, riesige Dateien, Spezialdateien) | eine nur lesende Erlaubnisliste von Orten; jeder Pfad unterhalb des ausgelieferten Ordners wird Komponente für Komponente mit `O_NOFOLLOW` geöffnet, sodass ein Link irgendwo darunter abgelehnt wird (`gehirn/fsafe.py`; [Grenze 7](#bekannte-grenzen)); eine benannte Pipe kann eine Seite nicht blockieren; Größengrenzen; ein `topics.txt`-Muster außerhalb einer kleinen sicheren Teilmenge wird ignoriert (siehe [Grenze 9](#bekannte-grenzen)); ein `.git`-Zeiger aus dem Ordner heraus wird nicht verfolgt |
| Feindlicher oder nachlässiger Text in den Dateien des Coding-Fensters (`events.jsonl`, `CHANGES.diff`): Markup, Steuerzeichen, riesige Zeilen, ein Schlüssel in einem Diff, eine in der Mitte abgeschnittene Zeile, ein Link statt einer Datei | das Format prüft eine Funktion, die Leser und Schreiber teilen (`events.validate_event`); eine Zeile über 4 KiB wird abgelehnt, ein Text über 300 Zeichen wird gekürzt, nur die letzten 256 KiB des Stroms werden gelesen und die erste, möglicherweise angeschnittene Zeile wird verworfen; ein Diff über 64 KiB wird als Ganzes zurückgehalten; Schwärzen vor dem Kürzen; kein Link wird verfolgt (`fsafe`); der Browser schreibt Schritte und Diffs als reinen Text und nie als Markup (der Prüfer durchsucht die neuen Skripte nach `innerHTML` und `insertAdjacentHTML`); eine Aufgabe wird über ihre Punkt-Id aus dem Snapshot gefunden, nie über einen Pfad aus der Anfrage |
| Ein ausgetauschtes oder manipuliertes three.js oder ein ausgetauschtes Modul, das es importiert | jedes ausgelieferte Skript ist per sha256 in `gehirn/boards.py` festgelegt; eine Datei, die nicht passt, wird nicht ausgeliefert; das Tag des ersten Moduls trägt einen SRI-Hash |
| Eine Anfrage, die gebaut ist, um den Server zu verwirren (einzelnes CR ohne LF in einem Header, eine Content-Length, die keine Zahl ist, ein Chunked-Body, jede Methode außer GET und POST) | ein strikter Request-Parser, der ablehnt, bevor er ein Byte des Bodys liest |
| Das Netzwerk | der Server bindet `127.0.0.1` und lehnt jede andere Adresse ab, Wildcard und Hostnamen eingeschlossen |

**Wogegen es nicht verteidigt**

- Jeden, der Code **unter dem eigenen Benutzerkonto** auf der Maschine ausführen kann. Er kann den Ordner direkt lesen, den Token aus dem Terminal oder der
  Prozessliste lesen und sich mit Loopback verbinden.
- Jeden, der das Terminal oder dessen Scrollback sieht, solange der Token darauf steht.
- Eine Browser-Erweiterung, die Seiten liest.
- Ein Geheimnis, das die Schwärzung nicht erkennt (nächster Abschnitt). Die Schwärzung schützt vor Versehen, nicht vor Absicht.
- Einen Agenten, der **unwahre** Ereignisse schreibt. Der Strom ist, was der Agent über sich sagt; der Prüfer beweist sein Format, nicht seine Wahrheit. Die Lampe kommt vom Heartbeat und
  der Gate-Ring aus Gate-Dateien, und das Fenster kennzeichnet einen Schritt als gemeldet, nie als bewiesen.
- Jeden, der `gehirn event` unter dem eigenen Benutzerkonto ausführen und einen Aufgabenordner unter dem ausgelieferten Ordner nennen kann: Der Befehl prüft den Ordner, nicht den Aufrufer ([Grenze 11](#bekannte-grenzen)).

## Was vorhanden ist

| Eigenschaft | Mechanismus | Beleg |
|---|---|---|
| Bindet nur an Loopback | `server.check_address` lehnt alles außer einer Loopback-IP ab, an der Server-Klasse selbst, sodass eine spätere Änderung eines Arguments sie nicht öffnen kann | `python3 -m gehirn doctor`; Tests `tests/test_server_*.py`; Mutanten „binding 0.0.0.0“ (zwei Varianten) |
| Login mit einem Token, der bei jedem Start neu ist | `secrets.token_urlsafe`, einmal ausgegeben, verglichen mit `hmac.compare_digest`; das Session-Cookie ist mit einem aus dem Token abgeleiteten Schlüssel signiert, sodass ein Neustart alle Sessions beendet | Mutanten „token compared with ==“, „session signature not checked“, „session never expires“ |
| Cookie | `HttpOnly`, `SameSite=Strict`, `Path=/`; `Secure` nur hinter einem vorgeschalteten HTTPS-Proxy (von der Kommandozeile aus nicht verfügbar). Das Sprach-Cookie `gehirn_lang` ist ein zweites Cookie: Es enthält eines der zwei Wörter `en` und `de`, wird nur vom Sprachumschalter gesetzt und ist nicht `HttpOnly`, weil das Seitenskript es schreibt; jeder andere Wert wird ignoriert | Mutanten „session cookie without HttpOnly“, „session cookie SameSite dropped“ |
| Begrenzung der Login-Versuche | 5 fehlgeschlagene Logins pro 5 Minuten, gezählt **nach** der Origin-Prüfung | Mutante „no login rate limit“ |
| Origin- und Fetch-Site-Prüfungen | ein Login von einem anderen Origin oder ein Cross-Site-Fetch wird abgelehnt | Mutanten „origin not checked“, „fetch-site not checked“ |
| Nur lesend | das einzige `POST` ist das Login-Formular; die Graph-Routen lehnen Schreibzugriffe ab; die Collectors schreiben nichts und starten keinen Prozess | Mutanten „graph routes accept writes“, `collector-writes`, `collector-starts-process`; ein Test, der den Quelltext nach Prozessaufrufen durchsucht |
| Strikter Request-Parser | lehnt einen kaputten Header-Block, ein einzelnes CR (ohne LF), eine ungültige `Content-Length`, einen Chunked-Body, einen Body über 64 KiB und jede Methode außer GET und POST ab | Mutanten „bare CR accepted“, „body size not limited“, „any method accepted without the gate“ |
| Content Security Policy | `default-src 'none'` auf jeder Seite; allein die Graph-Seite bekommt `script-src` mit einer Nonce je Antwort und der einen Quelle `'wasm-unsafe-eval'` für den Rust-Kern (kein `'self'`, kein `'unsafe-inline'`, kein `'unsafe-eval'`: `eval` und `new Function` bleiben gesperrt, gemessen) und `connect-src 'self'`; jedes Skript-Tag trägt einen SRI-Hash; ein Modul, das ein anderes Modul importiert, wird durch die Festlegung des Servers geschützt, nicht durch SRI. Das Laden von three.js als Modul brauchte **keine Änderung** dieser Policy: gemessen mit einer Kontrolle, die blockiert werden muss ([docs/CSP-3D.md](CSP-3D.md)) | Mutanten „strict CSP dropped“, „fixed nonce“; `tools/csp_probe.py` |
| Header | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store`, kein Servername | Mutante „server name shown“ |
| Die mitgelieferten Bibliotheken sind festgelegt | die Graph-Bibliothek und three.js (mit `OrbitControls`) werden nur ausgeliefert, wenn ihr sha256 dem in `gehirn/boards.py` festgelegten gleicht; die Graph-Bibliothek macht keine Netzwerkaufrufe, und ihr HTML-Tooltip ist zugunsten eines Tooltips abgeschaltet, der reinen Text schreibt; was in jeder Bibliothek durchsucht wurde und wie three.js mit seinem veröffentlichten Paket verglichen wurde, steht in [gehirn/static/README.md](../../gehirn/static/README.md). Nichts wird aus dem Netz geladen | Mutante `library-pin-off`; ein Test, der eine Datei mit falscher Festlegung ausliefert |
| Die neuen Lesepfade lesen nur und werden über eine Id gefunden | `/gehirn/pulse.json`, `/gehirn/work/<id>.json` und `/gehirn/card/<id>.json` brauchen den Login, akzeptieren nur `GET`, antworten mit 404 für eine Id, die nicht im Snapshot steht, und nehmen nie einen Pfad; die Antwort der ersten ist höchstens 64 KiB groß und wird einmal je 5 Sekunden gebaut. Die Karten-Route passt auf ihre Adresse als Ganzes, liest den Plan aus dem Snapshot und nicht aus der Datei und antwortet auf eine erfundene Id, auf einen Punkt, der kein Plan ist, und auf einen gesperrten Plan mit demselben Status, denselben Headern und demselben Rumpf | die Tests der drei Routen und ihre Mutanten; `tests/test_card.py`, `tests/mutation_probe_card.py` |
| Der Ereignisstrom wird beim Lesen und beim Schreiben geprüft | eine Funktion entscheidet, was eine Zeile ist (Art, Pflichtfelder, Grenzen); eine unbekannte Art, ein fehlendes Feld oder eine Zeile, die kein JSON ist, wird als „nicht erkannt“ gezählt und nicht gezeigt; eine Zeit mehr als 5 Minuten in der Zukunft ist „Zukunft“ | die Tests von `gehirn/events.py` und die Mutanten der Stränge, die den Strom lesen |
| Der Schreiber ist getrennt und eng | `python3 -m gehirn event` hängt eine gültige Zeile von höchstens 4 KiB mit einem `write` an; der Aufgabenordner muss unter `<root>/tasks/` liegen und darf kein Link sein; die Datei wird mit `O_APPEND` und `O_NOFOLLOW` geöffnet; er schreibt nie eine Werkzeugeingabe, einen Befehl oder Dateiinhalt; er benennt `events.jsonl` bei 1 MiB in `events.1.jsonl` um und kürzt nie eine Datei | die Tests von `gehirn/event.py` (ein Ordner außerhalb von `tasks/`, ein Link und `..` schreiben 0 Zeilen; zwei gleichzeitige Schreiber zerreißen keine Zeile) |
| Schritte und Diffs werden beim Lesen geschwärzt | jeder Text geht durch `redact` und wird dann gekürzt; ein Diff wird als Ganzes geschwärzt, bevor er gekürzt wird | die Mutante „cut before redacting“, auf die neuen Pfade angewandt |
| Der Browser schreibt Text, kein Markup | das Coding-Fenster, die Neuronenliste und die Plan-Karte benutzen `textContent`; kein `innerHTML`, kein `insertAdjacentHTML` in den neuen Skripten | ein Prüfer, der die neuen Skripte durchsucht, und eine Mutante, die `innerHTML` in das Fenster setzt; für die Plan-Karte die Node-Tests `tests/js/plan-panel.test.mjs` (sie zeichnen jeden verbotenen Schreibzugriff auf) und eine Mutante in `tests/mutation_probe_card.py` |
| Lesen bleibt unterhalb des ausgelieferten Ordners | ein Modul öffnet jeden Pfad unterhalb der Wurzel Komponente für Komponente mit `O_NOFOLLOW` und ohne Lücke zwischen Prüfen und Öffnen; ein Link in der Mitte oder am Ende eines Pfades wird abgelehnt (die Kurznamen der Pläne werden als Text gelesen, nie geöffnet); eine Datei, die nicht regulär ist (eine benannte Pipe), wird abgelehnt, ohne zu warten; `topics.txt` hat eine Größengrenze | `tests/test_fsafe.py`, `tests/test_collect_confined.py`, `tests/test_topics_file.py`; Mutanten der Graph-Probe `links-are-followed`, `folder-links-followed`, `plans-folder-leaves-root`, `git-pointer-leaves-root` |
| Kein Pfad von einem Besucher | eine Datei wird nur über eine Punkt-Id aus dem eigenen Snapshot des Servers gezeigt (`/gehirn/file/<id>`) | `tests/test_boards_*.py` |
| Schwärzen, dann kürzen | jedes Kürzen arbeitet mit geschwärztem Text; eine Zeile, die zu lang ist, um als Ganzes geschwärzt zu werden, wird als Ganzes ersetzt | Mutanten „cut before redacting“, `cut-before-redaction`, `excerpt-not-redacted` |
| Eine Tür für fremden Text | `display_text` = schwärzen, escapen | Mutanten „display_text without redaction“, „display_text without escaping“ |
| Daten für den Browser können kein Script-Tag schließen | `<`, `>` und `&` werden im JSON, das die Seite lädt, escaped | Mutante `data-json-angle-brackets` |

Die Mutanten stehen in [tests/mutation_probe_server.py](../../tests/mutation_probe_server.py) und
[tests/mutation_probe_graph.py](../../tests/mutation_probe_graph.py); jede bricht den Code auf eine Weise und verlangt, dass ein Test scheitert
([wie das funktioniert](METHOD.md#eine-prüfung-zählt-erst-nachdem-man-sie-scheitern-gesehen-hat)).

## Die Schwärzung ist ein Hinweis, kein Beweis

Bevor ein Text gezeigt oder gekürzt wird, verbirgt gehirn, was aussieht wie:

- Schlüssel: ein bekanntes Präfix (`sk-`, `ghp_`, `gho_`, `ghs_`, `hf_`, `xox…`), gefolgt von 16 oder mehr Zeichen, `AKIA` plus 16, und jede Folge von 32 oder
  mehr Buchstaben, Ziffern, `_` und `-`, die Groß- und Kleinbuchstaben und eine Ziffer enthält;
- der **Wert** nach einem Signalwort für Geheimnisse (`password`, `passwd`, `passphrase`, `token`, `secret`, `api key`, `bearer`) und einem `:` oder `=`;
- Mailadressen, Telefonnummern, die mit `+` beginnen (gleich, welches Unicode-Leerzeichen oder welcher Tabulator die Gruppen verbindet, also auch ein geschütztes, schmales oder ideografisches), Koordinatenpaare
  mit mindestens vier Dezimalstellen je Wert, Home-Ordner in Pfaden;
- Familien- und Ortswörter auf Englisch und Deutsch (`daughter`, `wife`, `family`, `location`, `birthday`, `Familie`, `Geburtstag`,
  `Standort`, …), und in Tabellen die Zelle neben einem solchen Wort oder die ganze Spalte darunter;
- Steuerzeichen (alle außer Zeilenumbruch, Wagenrücklauf und Tabulator), Zeichen der Breite null, Format- und Tag-Zeichen, bidirektionale Markierungen,
  Variationsselektoren und unsichtbare Füllzeichen (sie werden entfernt, bevor die Muster laufen, sodass `Pass<U+0001>word: x` als das Wort gelesen wird, das es
  zu sein scheint).

Das ist eine **Sperrliste**. Freier Text lässt sich nicht auf eine Erlaubnisliste setzen, also ist eine Sperrliste das Beste, was dieses Werkzeug kann, und sie
hat Lücken. Die folgenden Fälle sind gemessen, nicht geraten: [docs/evidence/redaction-cases.tsv](../evidence/redaction-cases.tsv) enthält erfundene Beispiele
für jede Zeile, und `python3 tools/redaction_cases.py` schlägt fehl, wenn Code und diese Tabelle je auseinanderlaufen (in beide Richtungen: Eine Lücke zu
schließen macht es rot, bis die Zeile verschoben ist).

| Nicht erkannt | Beispiel (erfunden) |
|---|---|
| ein Signalwort für Geheimnisse ohne `:` oder `=` | `my password is hunter2`, `Authorization: Bearer abc.def.ghi` |
| ein Signalwort für Geheimnisse, das anders geschrieben ist | ein ähnlich aussehender Buchstabe aus einem anderen Alphabet, auseinandergezogene Buchstaben, ein Wort in einer anderen Sprache als Englisch und Deutsch |
| hexadezimale Zeichenfolgen ohne Großbuchstaben | 40 Hexziffern (mit Absicht stehen gelassen: eine Commit-Id sieht genauso aus) |
| Kontaktdaten in anderer Gestalt | `someone at example dot org`, `0171 3920004`, `(030) 23125123` |
| Positionen in anderer Gestalt | zwei Dezimalstellen, Grad und Minuten, ein Beschriftungswort zwischen den Zahlen |
| Netzwerknamen | IP-Adressen (auch die eines privaten VPN), Hostnamen |
| Namen von Personen | der Name nach einem Familienwort: `my [private] Anna` ist der günstigste Fall |
| Straßenadressen | `address: 1 Example Street` außerhalb einer Tabelle |
| ein Schlüssel, der durch ein Leerzeichen geteilt ist | der erste Teil wird verborgen, der Rest bleibt stehen |
| ein deutsches Signalwort für Geheimnisse außer `Passwort` | `Kennwort: hunter2` |
| ein URL-kodierter Schlüssel | `token%3Dhunter2` |
| Positionen mit Dezimalkomma | ein Zahlenpaar mit Komma als Dezimalzeichen, je vier Dezimalstellen |
| ein Familienwort innerhalb eines längeren Wortes oder im Plural | `Stieftochter`, `stepdaughter`, `sons` |
| ein Geheimwort in Anführungszeichen, in einem längeren Namen oder in Kurzform | `{"password": "…"}`, `cfg = {'secret': '…'}`, `DB_PASSWORD_PROD = "…"`, `db_pass: "…"` |
| eine Anmeldung in einem Header, ein kurzer Token, ein Schlüssel mit Schrägstrich | `Authorization: Basic …`, `glpat-…` unter 32 Zeichen, `aws_secret_access_key = …/…` |
| der Inhalt eines privaten Schlüsselblocks | die Base64-Zeilen zwischen `BEGIN … PRIVATE KEY` und `END` |
| Heimatordner anderer Systeme | `/Users/<name>/…`, `C:\Users\<name>\…` |

Drei weitere Dinge folgen aus dem Entwurf:

- **Falschtreffer.** Die Familien- und Ortswörter werden als Wörter gematcht, sodass auch gewöhnlicher Text wie „the location of the file“ oder eine
  Variable namens `family` verborgen wird. Das Werkzeug zieht ein Loch in einem Satz einem Leck vor.
- **Lange Zeilen.** Eine Zeile über 4.000 Zeichen kann nicht als Ganzes geschwärzt werden und wird durch `(too long)` ersetzt; eine Quelldatei, die an ihrer
  Größengrenze abgeschnitten wurde, zeigt einen Hinweis statt eines Auszugs.
- **Schritte und Diffs.** Dieselbe Sperrliste wird auf jeden Schritttext und jede Zeile eines Diffs angewandt, bevor etwas gekürzt wird. Ein Diff zeigt Zeilen von Quelltext und
  Konfiguration, die öfter Schlüssel enthalten als Prosa, und jede Lücke der Tabelle oben ist auch dort offen. Ein Diff über 64 KiB wird nicht teilweise gezeigt.
  **Das Coding-Fenster zeigt Diffs also weitgehend ungeschwärzt.** Es ist für den eigenen Rechner gedacht (der Server antwortet nur auf Loopback), nicht für einen geteilten
  Bildschirm: Geheimwörter in Anführungszeichen, private Schlüsselblöcke, Heimatordner anderer Systeme, VPN-Adressen und Personennamen kommen durch, wie die Zeilen oben und die
  Tabelle der Fälle zeigen. Regeln für diese Formen sind für eine spätere Version geplant. Für Bildschirmfotos den Blickschutz einschalten; er verbirgt Schritttexte und Diffzeilen.

**Keine eigene Liste.** Die Wortlisten sind fest im Code. Das Werkzeug, aus dem dieses hervorging, konnte zusätzliche Muster aus einer Datei laden, sodass
man eigene Namen ergänzen konnte; diese Preview tut das mit Absicht nicht. Wenn Namen eine Rolle spielen, sie an der Quelle verbergen oder eine Regel zu
`_DENY_RULES` in [gehirn/redact.py](../../gehirn/redact.py) und eine Zeile zur Tabelle der Fälle hinzufügen.

**Was man damit tun sollte.** gehirn nicht auf einen Ordner richten, dessen Dateien man nicht auf dem eigenen Bildschirm sehen wollte. Einen Screenshot
ansehen, bevor man ihn teilt; die 3D-Ansicht hat einen Schalter (*Privacy view*), der Namen, Titel und Pfade durch neutrale Bezeichnungen ersetzt und im Coding-Fenster Schritttexte und Diff-Zeilen verbirgt, was bei einem Foto des
Bildschirms hilft und keine Garantie ist. Enthalten die Dateien Dinge in den oben genannten Gestalten, sie an der Quelle verbergen.

## Bekannte Grenzen

1. **Der Login-Zähler wird von jedem lokalen Client geteilt.** Alle erreichen den Server von `127.0.0.1` aus, sodass die Grenze von 5 fehlgeschlagenen
   Logins pro 5 Minuten ein Zähler für die ganze Maschine ist. Ein lokales Skript, das falsche Token *ohne* `Origin`-Header sendet, kann den Login
   für fünf Minuten sperren. Das ist ein Denial of Service für die Login-Seite, kein Weg hinein. Eine fremde Webseite kann es nicht:
   Ihre Anfrage wird von der Origin-Prüfung abgelehnt, **bevor** sie gezählt wird.
2. **Das Session-Cookie geht an jeden Port auf `127.0.0.1`.** Browser binden ein Cookie nicht an einen Port, sodass jeder andere Webserver auf dieser
   Maschine, den man im selben Browser öffnet, das Cookie `gehirn-session` mit der Anfrage erhält. Ein Skript auf den Seiten kann es nicht lesen
   (es ist `HttpOnly`), Cross-Site-Anfragen werden weiterhin abgelehnt, und ein Neustart beendet die Session; aber auf einer Maschine mit anderen Nutzern
   deren lokale Server nicht in dem Browser aufrufen, der eine Session hält.
3. **Der Token steht im Terminal.** Er wird beim Start einmal ausgegeben. Scrollback, ein Terminal-Log oder ein eingefügter Screenshot des Terminals
   enthalten ihn, bis der Server gestoppt wird; ein Neustart erzeugt einen neuen.
4. **Der Server sieht den `Host`-Header nicht an.** Eine Seite, die per DNS-Rebinding einen Namen auf `127.0.0.1` umleitet, kann höchstens das Login-Formular abrufen: Das
   Session-Cookie ist an die echte Adresse gebunden, der Login braucht den Token und muss die Origin-Prüfung bestehen. Kein Test deckt diesen Fall bisher ab.
5. **Klartext-HTTP.** Auf Loopback ist das in Ordnung; für einen vorgeschalteten HTTPS-Proxy setzt `App(secure_cookie=True)` das Flag `Secure`, aber die Kommandozeile
   hat keinen Schalter dafür. Das Werkzeug ist nicht dafür gedacht, über einen Proxy erreichbar gemacht zu werden.
6. **Die Preview hat kein externes Audit durchlaufen.** Was sie durchlaufen hat, steht in
   [Wie dieses Repository geprüft wird](../../README.de.md#wie-dieses-repository-geprüft-wird) und in der [Methode](METHOD.md): Reviews, Mutationsproben
   und ein Red-Team-Durchgang sind Arbeitspraxis, kein Zertifikat.
7. **Kein Link wird verfolgt, auch kein harmloser.** Jeder Pfad unterhalb des ausgelieferten Ordners wird Komponente für Komponente geöffnet, ohne Links zu
   folgen, sodass ein Plan-Ordner, ein Aufgabenordner oder eine einzelne Datei, die ein Link ist, als fehlend behandelt wird, auch wenn er auf einen
   anderen Ort im selben Ordner zeigt. Die einzige Ausnahme ist der Kurzname eines Plans (`plans/<short>.md`, der auf eine danebenliegende
   `PLAN-*.md` zeigt): Sein Zieltext wird als Name gelesen und nie über den Link geöffnet. Wer andere Dinge als Links hält, kopiert sie hinein. Der
   ausgelieferte Ordner selbst darf ein Link sein (das ist die eigene Entscheidung). Das ist der Preis einer Regel ohne Ausnahmen. Ein Ordner, den jemand
   anderes ändern kann, kann weiterhin Text enthalten, den die Schwärzung nicht erkennt (siehe oben), und Dateien bis zu den Größengrenzen, also nur Ordner
   ausliefern, die man auch auf dem eigenen Bildschirm zeigen würde.
8. **Schwärzungslücken** (oben). Einige Härtungen des Codes, aus dem dieser hervorging, für nationale Telefonnummern, Positionen mit einem Wort zwischen den
   Zahlen, Hemisphären-Buchstaben und Namen nach Familienwörtern, sind noch nicht übernommen. Sie stehen als Lücken in der Tabelle und werden in einem späteren
   Release geschlossen.

9. **Die Muster in `topics.txt` sind begrenzt, nicht als harmlos bewiesen.** Python kann einen regulären Ausdruck nicht unterbrechen, deshalb wird ein
   Muster nur genommen, wenn es Literale, Klassen, Anker und höchstens acht Alternativen verwendet und entweder bis zu zwei Gruppen (nie mit Quantor)
   und keinen Quantor hat oder einen Quantor und keine Gruppe; es ist höchstens 100 Zeichen lang und wird auf die ersten 80 Zeichen eines
   Aufgabennamens angewandt; höchstens 50 Themen werden gelesen. Das beseitigt den exponentiellen Fall (`^(a+)+$` brauchte 5 s bei 27 Zeichen) und den
   Fall, den die erste Fassung dieser Teilmenge noch zuließ (zwei Gruppen und zwei Quantoren: 55 bis 66 ms je Aufgabenname und Thema, 19,8 s für drei
   Aufgabenordner und 50 solche Zeilen). Übrig bleibt ein je Aufruf kleiner und in der Summe gedeckelter Aufwand: Die langsamsten angenommenen Muster,
   die eine Suche über die erlaubte Grammatik fand, brauchen bis zu etwa 1 ms je Aufruf auf 80 Zeichen (die Suche liefert eine Untergrenze, keinen
   Beweis), und ein Schnappschuss verbringt insgesamt höchstens eine Sekunde in den Musteraufrufen: die Summe ihrer Dauern, nicht die Zeit seit der
   ersten Antwort, sodass die übrige Arbeit drumherum (Kürzen und Schwärzen der Statuszeilen) nicht zählt und ein großer, harmloser Ordner seine
   Themen behält; danach landen die übrigen Aufgabennamen im Thema `other`. Gemessen auf der Entwicklungsmaschine (Python 3.11 und 3.14, 25. Oktober
   2026, keine Garantie): drei Aufgabenordner mit 50 solchen Zeilen bauen in 15 ms, 200 Aufgabennamen gegen 50 solche Themen brauchen 0,1 bis 0,4 s,
   und 5.000 Namen gegen 50 Themen enden nach 1,0 s am Budget. Ein feindlicher Ordner kann eine Seite also um etwa eine Sekunde verzögern, nicht um
   Stunden. Ein Muster außerhalb der Teilmenge wird wie ein kaputtes ohne Meldung ignoriert.
10. **Der Ereignisstrom und der Diff sind die eigene Aussage des Agenten.** Ein Schritt, der „tests pass“ sagt, ist eine Zeile, die jemand geschrieben hat. Das Fenster zeigt die Stärke des Nachweises
    eines Gates (bewiesen, gemeldet, unbekannt) und macht aus einem gemeldeten Schritt nie einen bewiesenen. Wenn es darauf ankommt, die Gate-Datei und die Testausgabe selbst lesen.
11. **Der Schreiber prüft den Ordner, nicht den Aufrufer.** Wer `python3 -m gehirn event` unter dem eigenen Benutzerkonto ausführen kann, kann gültige Zeilen an jeden Aufgabenordner unter dem
    ausgelieferten Ordner anhängen, und wer dort eine Datei schreiben kann, kann `events.jsonl` oder `CHANGES.diff` direkt schreiben. Das ist dasselbe Vertrauen wie bei der Heartbeat-Zeile; es ist kein Weg
    am Browser vorbei, und was sie schreiben, wird beim Lesen geprüft und geschwärzt.
12. **Der Hook für Claude Code ist ein Beispiel, das man selbst einbaut.** Er läuft bei jedem Werkzeugaufruf des Agenten, also vor dem Einbau in die Einstellungen lesen. Er
    schreibt nie einen Befehl oder Dateiinhalt und endet mit 0, wenn er selbst scheitert, sodass ein kaputter Hook still ist. Er wurde mit aufgezeichneten Eingaben geprüft, noch nicht in einer laufenden Sitzung.
13. **Neuigkeiten kommen spät.** Die 3D-Ansicht fragt alle 5 Sekunden, und der Server verwendet seine Antwort 5 Sekunden lang wieder, sodass ein Neuron bis zu etwa zehn Sekunden nach dem Ereignis feuern kann. Die Wand und der Graph
    behalten ihre älteren Zeitlimits.

## Wie man diese Aussagen prüft

```
python3 -m gehirn doctor                 # Python-Version, Ablehnung anderer Adressen als Loopback, Skript-Hashes
python3 -m unittest discover             # die ganze Suite (enthält die Server- und Schwärzungstests)
python3 tests/mutation_probe_server.py   # den Code auf viele Arten brechen, eine nach der anderen; jede muss einen Test rot machen
python3 tools/redaction_cases.py         # die Tabelle der bekannten Lücken gegen den Code
python3 tools/facts.py check             # die Zahlen in der Doku gegen die Messung dieses Codes
python3 tools/brain_layout_ref.py --check  # die Formel des 3D-Aufbaus gegen ihre Golden-Datei (zehn Testpunkte)
python3 tools/csp_probe.py --three-dir DIR # three.js unter der Nonce-Policy, mit Kontrollen (braucht Headless-Chrome)
```

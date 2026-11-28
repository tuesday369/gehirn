# SPDX-License-Identifier: AGPL-3.0-or-later
"""The language of the server-rendered pages: one catalog (en / de), the choice per request, and the two ways text reaches the HTML.

WHAT: * `CATALOG` = {"en": {key: text}, "de": {key: text}}: every visible fixed text of the pages, written once per language (see `_ROWS`).
      * `pick_lang(query, cookie, accept)` = the language of ONE request: `?lang=` (a GET), else the cookie `gehirn_lang`, else the header
        `Accept-Language` (q-values), else "en". Only the two names of `LANGS` are ever taken; anything else counts as absent.
      * `t(lang, key, **params)` = plain text (for a place that escapes later, e.g. `display_text`); `th(...)` = escaped text for a text node,
        `attr(...)` = escaped text for an attribute value. `Safe` marks a parameter that is already HTML (made by `display_text` or by code).
      * `translate_msg(lang, text)` = the German (or any) version of a FIXED English message that was stored in a cached snapshot or raised
        as the reason of a refusal; an unknown text comes back unchanged (English), never an error.
WHY SO: * English is the source language and the default, so the answers for "en" stay byte-for-byte what they were before the catalog.
        * The catalog holds PLAIN text, never markup: `<`, `>` and `&` are forbidden in it (a test checks it). Markup is code, so a translator cannot
          open a hole. Every parameter is escaped unless it is a `Safe`; the key is never printed (an unknown key raises KeyError in the tests and
          shows the English text at run time -- a missing translation must not take a page down).
        * Placeholders are `{name}` and nothing else (no format spec, no attribute access): `str.format` on a text with a hostile parameter name
          or `{0.__class__}` is a classic hole; here a small regular expression replaces `{name}` by `str(param)` and that is all.
        * The choice of language is its own cookie, set only by an explicit `?lang=` (a GET) and never from `Accept-Language` alone, so a plain
          read sets no cookie. It is no secret and holds one of two words; the browser script may write it, so it is not HttpOnly.
USAGE:  from .i18n_catalog import t, th, attr, Safe, pick_lang; th("de", "nav.home")  ->  "Start"
PITFALLS: * A key that exists in "en" must exist in "de" with the same placeholders: `problems()` lists every gap and the tests demand []. When you
            add a text, add BOTH rows in `_ROWS`.
          * `translate_msg` matches the English text of the entries whose key starts with `msg.` against the stored text; change an English message
            in the code and you must change its row here, else the German version silently shows English (graceful, but a bug).
          * Keep the German natural and the terms as in docs/de/WORDS.md (Aufgabe, Lebenszeichen, Lampe, Wand, Kachel, Heartbeat).
"""
import html
import re

LANGS = ("en", "de")
LANG_BAR_ORDER = ("de", "en")  # the order of the two buttons / links in the language bar
DEFAULT_LANG = "en"
LANG_COOKIE = "gehirn_lang"
LANG_SECONDS = 365 * 86400
LANG_NAMES = {"en": "English", "de": "Deutsch"}  # each language in its own words: they do not change with the page language
ACCEPT_MAX = 300  # longest Accept-Language header that is read at all (a longer one is ignored, not cut)
ACCEPT_ENTRIES = 20  # entries of the header that are read
_Q_RE = re.compile(r"(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)", re.ASCII)
_PARAM_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class Safe(str):
    """Text that is already HTML (made by `display_text` or by the code that calls). Anything that is not a `Safe` gets escaped."""


# ---------------------------------------------------------------- the rows: key, English, German
_ROWS = [
    # --- shell: language bar, view bar, navigation, titles
    ("shell.lang", "Language", "Sprache"),
    ("shell.view", "View", "Ansicht"),
    ("mode.night", "Night", "Nacht"),
    ("mode.day", "Day", "Tag"),
    ("mode.bw", "B/W", "S/W"),
    ("mode.paper", "Paper", "Papier"),
    ("mode.terminal", "Terminal", "Terminal"),
    ("mode.retro", "Retro", "Retro"),
    ("nav.home", "Home", "Start"),
    ("nav.arms", "Arms", "Wand"),
    ("nav.countdown", "Countdown", "Countdown"),
    ("nav.gehirn", "Gehirn", "Gehirn"),
    ("title.home", "gehirn", "gehirn"),
    ("title.login", "Login", "Anmeldung"),
    ("title.error", "Error", "Fehler"),
    ("title.file", "Gehirn: file", "Gehirn: Datei"),
    # --- login and error pages
    ("login.intro", "Access with the token printed when the server started.", "Zugang mit dem Token, der beim Start des Servers ausgegeben wurde."),
    ("login.token", "Token", "Token"),
    ("login.submit", "Log in", "Anmelden"),
    ("error.h1", "Not possible", "Nicht möglich"),
    ("error.back", "Back to the start", "Zurück zum Start"),
    # --- refusals and other fixed messages (matched back from their English text by translate_msg)
    ("msg.wrong_token", "Wrong token.", "Falscher Token."),
    ("msg.transfer_encoding", "Transfer encoding not supported.", "Diese Übertragungskodierung wird nicht unterstützt."),
    ("msg.length_missing", "Length missing.", "Die Längenangabe fehlt."),
    ("msg.length_twice", "Length given more than once.", "Die Längenangabe steht mehrfach da."),
    ("msg.length_unreadable", "Length not readable.", "Die Längenangabe ist nicht lesbar."),
    ("msg.too_large", "Request too large.", "Die Anfrage ist zu groß."),
    ("msg.content_type", "Content type not supported.", "Dieser Inhaltstyp wird nicht unterstützt."),
    ("msg.form_unreadable", "Form not readable.", "Das Formular ist nicht lesbar."),
    ("msg.origin", "Origin not allowed.", "Dieser Ursprung ist nicht erlaubt."),
    ("msg.too_many_attempts", "Too many failed attempts. Try again later.", "Zu viele Fehlversuche. Bitte später noch einmal versuchen."),
    ("msg.file_not_served", "This file is not served (missing, or the checksum does not match).",
     "Diese Datei wird nicht ausgeliefert (sie fehlt, oder die Prüfsumme stimmt nicht)."),
    ("msg.no_page", "This page does not exist.", "Diese Seite gibt es nicht."),
    ("msg.no_data", "This data is not available.", "Diese Daten sind nicht verfügbar."),
    ("msg.no_point", "This point does not exist, or it has no file to read.", "Diesen Punkt gibt es nicht, oder er hat keine Datei zum Lesen."),
    ("msg.read_only", "This view is read-only.", "Diese Ansicht ist nur lesbar."),
    ("msg.no_method", "This method does not exist here.", "Diese Methode gibt es hier nicht."),
    ("msg.data_unreadable", "The data is not readable right now. Try again later.",
     "Die Daten sind im Moment nicht lesbar. Bitte später noch einmal versuchen."),
    ("msg.internal", "Internal error.", "Interner Fehler."),
    # --- fixed notes that are stored in a cached snapshot (the countdown list, the wall)
    ("msg.target_unreadable", "Target time not readable (not a real date or time): {s}", "Zielzeit nicht lesbar (kein echtes Datum, keine echte Uhrzeit): {s}"),
    ("msg.target_year", "Target time not readable (year outside {a} to {b}): {s}", "Zielzeit nicht lesbar (Jahr außerhalb von {a} bis {b}): {s}"),
    ("msg.target_twice", "Several target lines: the first one counts.", "Mehrere Zielzeilen: Es zählt die erste."),
    ("msg.rows_more", "More than {n} rows in the list: the rest is not shown.", "Mehr als {n} Zeilen in der Liste: Der Rest wird nicht gezeigt."),
    ("msg.target_missing", "No line `Target: YYYY-MM-DD HH:MM` in the list.", "Keine Zeile `Target: YYYY-MM-DD HH:MM` in der Liste."),
    ("msg.no_items", "No items in the list (table rows `| Item | Task |`).", "Keine Einträge in der Liste (Tabellenzeilen `| Item | Task |`)."),
    ("msg.cd_not_delivered", "countdown.md was not delivered (file missing or not readable).",
     "countdown.md wurde nicht geliefert (Datei fehlt oder ist nicht lesbar)."),
    ("msg.cd_cut", "countdown.md is cut off (over the read limit): its content cannot be checked safely and is not shown.",
     "countdown.md ist abgeschnitten (über der Lesegrenze): ihr Inhalt lässt sich nicht sicher prüfen und wird nicht gezeigt."),
    ("msg.no_name", "(no name)", "(ohne Namen)"),
    ("msg.unreadable_task", "(unreadable: a file in the folder could not be read)", "(nicht lesbar: Eine Datei im Ordner konnte nicht gelesen werden)"),
    ("msg.other", "Other", "Sonstige"),
    # --- time: spans and ages
    ("dur.min", "{n} min", "{n} Min."),
    ("dur.h", "{n} h", "{n} Std."),
    ("dur.d", "{n} d", "{n} Tg."),
    ("dur.dh", "{d} d {h} h", "{d} Tg. {h} Std."),
    ("dur.hm", "{h} h {m} min", "{h} Std. {m} Min."),
    ("age.unknown", "unknown", "unbekannt"),
    ("age.ago", "{span} ago", "vor {span}"),
    ("rem.reached", "target time reached", "Zielzeit erreicht"),
    ("rem.left", "{span} left", "noch {span}"),
    ("rem.passed", "target time passed {span} ago", "Zielzeit vor {span} überschritten"),
    ("rem.no_target", "no target time in the list", "keine Zielzeit in der Liste"),
    ("rem.no_clock", "collector time of the snapshot not readable", "Collector-Zeit des Snapshots nicht lesbar"),
    ("rem.range", "target time is outside the range the time arithmetic knows", "Zielzeit liegt außerhalb des Bereichs, den die Zeitrechnung kennt"),
    ("rem.zone", "Time zone data is missing on this machine: the remaining time can be an hour off around a clock change.",
     "Zeitzonendaten fehlen auf diesem Rechner: Die Restzeit kann rund um eine Zeitumstellung eine Stunde danebenliegen."),
    # --- lamps, states, sources
    ("lamp.gruen", "alive", "aktiv"),
    ("lamp.gelb", "quiet", "ruhig"),
    ("lamp.rot", "NO sign of life", "KEIN Lebenszeichen"),
    ("clamp.gruen", "alive", "aktiv"),
    ("clamp.grau", "no fresh sign of life", "kein frisches Lebenszeichen"),
    ("state.running", "running", "läuft"),
    ("state.waiting", "waiting for you", "wartet auf ein Eingreifen"),
    ("state.blocked", "blocked", "blockiert"),
    ("state.paused", "paused", "pausiert"),
    ("state.done", "done", "fertig"),
    ("src.alive", "ALIVE line", "ALIVE-Zeile"),
    ("src.status", "STATUS.md modified", "STATUS.md geändert"),
    ("life.none", "no sign of life: no STATUS.md", "kein Lebenszeichen: keine STATUS.md"),
    ("life.text", "last sign of life {age} ago, source: {source}", "letztes Lebenszeichen vor {age}, Quelle: {source}"),
    ("item.no_alive", "no ALIVE line found", "keine ALIVE-Zeile gefunden"),
    ("item.future", "the ALIVE time lies in the future", "die ALIVE-Zeit liegt in der Zukunft"),
    ("item.alive_ago", "ALIVE {age} ago", "ALIVE vor {age}"),
    ("item.older", "{text}, older than {n} min", "{text}, älter als {n} Min."),
    ("item.no_task", "no task assigned", "keine Aufgabe zugeordnet"),
    ("item.bad_name", "task name not readable as a folder name", "Aufgabenname nicht als Ordnername lesbar"),
    ("item.not_found", "task folder not found (neither ready nor running nor done)", "Aufgabenordner nicht gefunden (weder ready noch running noch done)"),
    ("item.unreadable", "task folder not readable", "Aufgabenordner nicht lesbar"),
    ("item.done", "task done: a finished task never counts as alive", "Aufgabe fertig: Eine beendete Aufgabe zählt nie als aktiv"),
    # --- home, wall, countdown pages
    ("home.intro", "A read-only control room for AI coding agents. Everything on these pages is a view of files under one root folder.",
     "Eine nur lesende Leitstelle für KI-Coding-Agenten. Alles auf diesen Seiten ist eine Ansicht von Dateien unter einem Wurzelordner."),
    ("home.summary", "{n} tasks running: {alive} alive, {quiet} quiet, {red} without a sign of life.",
     "{n} Aufgaben laufen: {alive} aktiv, {quiet} ruhig, {red} ohne Lebenszeichen."),
    ("home.others", "Other tasks: {others}.", "Weitere Aufgaben: {others}."),
    ("home.none", "none", "keine"),
    ("stale.lead", "Old data:", "Alte Daten:"),
    ("stale.body", "fetched {age} ago. Ages and lamps are counted up to now; reloading fetches fresh data.",
     "vor {age} abgerufen. Alter und Lampen sind bis jetzt hochgerechnet; Neuladen holt frische Daten."),
    ("warn.source", "Data source currently not reachable ({error}). Showing the data of {stand}.",
     "Die Datenquelle ist im Moment nicht erreichbar ({error}). Gezeigt werden die Daten von {stand}."),
    ("arms.bad_topic", "This topic does not exist; showing all.", "Dieses Thema gibt es nicht; gezeigt wird alles."),
    ("arms.all", "All", "Alle"),
    ("arms.g_needs", "Needs you (waiting / blocked)", "Eingreifen nötig (wartet / blockiert)"),
    ("arms.g_alive", "Alive (at most {n} min)", "Aktiv (höchstens {n} Min.)"),
    ("arms.g_quiet", "Quiet ({a} to {b} min)", "Ruhig ({a} bis {b} Min.)"),
    ("arms.g_red", "No sign of life (over {n} min)", "Kein Lebenszeichen (über {n} Min.)"),
    ("arms.g_dormant", "No line for over 2 days", "Seit über 2 Tagen keine Zeile"),
    ("arms.topic_part", " · topic {topic}", " · Thema {topic}"),
    ("arms.intro",
     "{n} of {m} tiles{topic}. One tile per running task folder. Data {age} old (fetched {stand} collector time); ages and lamp are counted up to now. "
     "The lamp comes from the age of the last sign of life alone; \"last line says\" is a hint by keywords, quotes in the line are hidden.",
     "{n} von {m} Kacheln{topic}. Eine Kachel je laufendem Aufgabenordner. Die Daten sind {age} alt (abgerufen {stand} Collector-Zeit); "
     "Alter und Lampe sind bis jetzt hochgerechnet. Die Lampe ergibt sich allein aus dem Alter des letzten Lebenszeichens; "
     "„letzte Zeile sagt“ ist ein Hinweis anhand von Schlüsselwörtern, Zitate in der Zeile sind ausgeblendet."),
    ("tile.says", "last line says: {state}", "letzte Zeile sagt: {state}"),
    ("tile.no_line", "(no STATUS line)", "(keine STATUS-Zeile)"),
    ("cd.target", "(target {target} collector time)", "(Ziel {target} Collector-Zeit)"),
    ("cd.rest_unknown", "Remaining time unknown", "Restzeit unbekannt"),
    ("cd.duration", "Duration: {text}", "Dauer: {text}"),
    ("cd.list", "List: {path} (as of {mtime})", "Liste: {path} (Stand {mtime})"),
    ("cd.list_missing", "List: not found", "Liste: nicht gefunden"),
    ("cd.error", "The countdown part failed while fetching ({error}); the other pages are not affected.",
     "Der Countdown-Teil ist beim Abrufen fehlgeschlagen ({error}); die anderen Seiten sind nicht betroffen."),
    ("cd.intro",
     "{green} of {total} items with a fresh sign of life (ALIVE line at most {n} min old). The colour comes from the ALIVE line of the task alone; "
     "what the text says (also \"running\") and a merely touched STATUS.md do not count. {source} · data {age} old (fetched {stand} collector time), "
     "the remaining time is counted up to now.",
     "{green} von {total} Einträgen mit frischem Lebenszeichen (ALIVE-Zeile höchstens {n} Min. alt). Die Farbe ergibt sich allein aus der ALIVE-Zeile "
     "der Aufgabe; was der Text sagt (auch „running“) und eine bloß berührte STATUS.md zählen nicht. {source} · Daten {age} alt "
     "(abgerufen {stand} Collector-Zeit), die Restzeit ist bis jetzt hochgerechnet."),
    # --- the graph page
    ("board.nothing", "nothing", "nichts"),
    ("board.today", "Today", "Heute"),
    ("board.next14", "Next 14 days", "Nächste 14 Tage"),
    ("board.needs", "Needs you", "Eingreifen nötig"),
    ("board.needs_n", "Needs you ({n})", "Eingreifen nötig ({n})"),
    ("board.source_unknown", "Source: unknown", "Quelle: unbekannt"),
    ("board.source_cut", "Source: cut", "Quelle: abgeschnitten"),
    ("today.cut", "today.md: file cut, content not safe to check and therefore not shown.",
     "today.md: Datei abgeschnitten, Inhalt nicht sicher prüfbar und deshalb nicht gezeigt."),
    ("today.foot", "today.md updated {mtime} (collector clock), {age}", "today.md geändert {mtime} (Collector-Uhr), {age}"),
    ("today.stale", "stale: card from {date}, not from today", "veraltet: Karte vom {date}, nicht von heute"),
    ("today.unknown", "today.md: unknown (file missing or not a regular file).", "today.md: unbekannt (Datei fehlt oder ist keine reguläre Datei)."),
    ("today.foot_unknown", "today.md: unknown", "today.md: unbekannt"),
    ("today.last_line", "Last stand line of the log:", "Letzte Stand-Zeile des Logs:"),
    ("today.foot_log", "log.md updated {mtime}, {age}", "log.md geändert {mtime}, {age}"),
    ("today.foot_log_unknown", "log.md: unknown", "log.md: unbekannt"),
    ("ctx.hidden", "… (source context not safe to check, excerpt hidden) …", "… (Quellkontext nicht sicher prüfbar, Auszug verborgen) …"),
    ("file.cut", "… (source cut, content not safe to check) …", "… (Quelle abgeschnitten, Inhalt nicht sicher prüfbar) …"),
    ("cdb.unknown", "countdown.md: unknown (not delivered).", "countdown.md: unbekannt (nicht geliefert)."),
    ("cdb.target", "(target time {target}, collector clock)", "(Zielzeit {target}, Collector-Uhr)"),
    ("cdb.target_missing", "missing", "fehlt"),
    ("cdb.outside", "Outside the next 14 days; it is the only date a file holds.", "Außerhalb der nächsten 14 Tage; es ist das einzige Datum, das eine Datei enthält."),
    ("cdb.foot", "countdown.md updated {mtime} (collector clock), {age} · green only with a heartbeat of at most 15 min",
     "countdown.md geändert {mtime} (Collector-Uhr), {age} · grün nur mit einem Heartbeat von höchstens 15 Min."),
    ("needs.unknown", "needs-you.md: unknown.", "needs-you.md: unbekannt."),
    ("needs.cut", "needs-you.md: file cut, content not safe to check and therefore not shown.",
     "needs-you.md: Datei abgeschnitten, Inhalt nicht sicher prüfbar und deshalb nicht gezeigt."),
    ("needs.more", "({n} more in the file)", "({n} weitere in der Datei)"),
    ("needs.foot", "needs-you.md updated {mtime} (collector clock), {age}{stale} · nothing is ticked off here",
     "needs-you.md geändert {mtime} (Collector-Uhr), {age}{stale} · hier wird nichts abgehakt"),
    ("needs.stale", "stale (over 24 h)", "veraltet (über 24 Std.)"),
    ("page.part_failed", "Part failed: {parts}", "Teil fehlgeschlagen: {parts}"),
    ("page.skipped", "{n} task folders with an unusual name are not shown.", "{n} Aufgabenordner mit ungewöhnlichem Namen werden nicht gezeigt."),
    ("page.no_lib", "The graph library is not available (checksum differs or file missing): boards only.",
     "Die Graph-Bibliothek ist nicht verfügbar (Prüfsumme weicht ab oder Datei fehlt): nur die Boards."),
    ("page.head", "{points} points, {lines} lines with a finding place · collected {age} ago (collector clock {stand})",
     "{points} Punkte, {lines} Linien mit Fundstelle · gesammelt vor {age} (Collector-Uhr {stand})"),
    ("legend.points_aria", "Points: tap to show only this sort", "Punkte: Antippen zeigt nur diese Sorte"),
    ("legend.points", "Points", "Punkte"),
    ("legend.task_aria", "Brightness of a task", "Helligkeit einer Aufgabe"),
    ("legend.task", "Task", "Aufgabe"),
    ("legend.lines_aria", "Lines: tap to show only this reason", "Linien: Antippen zeigt nur diesen Grund"),
    ("legend.lines", "Lines", "Linien"),
    ("legend.fresh", "alive (≤ 30 min)", "aktiv (≤ 30 Min.)"),
    ("legend.quiet", "quiet (≤ 2 h)", "ruhig (≤ 2 Std.)"),
    ("legend.old", "old", "alt"),
    ("legend.none", "no heartbeat", "kein Heartbeat"),
    ("sort.m", "Centre", "Mitte"),
    ("sort.r", "Rule", "Regel"),
    ("sort.t", "Topic", "Thema"),
    ("sort.g", "Repo", "Repo"),
    ("sort.p", "Plan", "Plan"),
    ("sort.a", "Task", "Aufgabe"),
    ("line.builds-on", "builds on plan", "baut auf Plan auf"),
    ("line.refers-to", "refers to plan", "verweist auf Plan"),
    ("line.rule", "relies on rule", "stützt sich auf Regel"),
    ("line.repo", "works in repo", "arbeitet in Repo"),
    ("line.centre", "centre file names", "Datei der Mitte nennt"),
    ("line.topic", "belongs to topic (name rule)", "gehört zum Thema (Namensregel)"),
    ("line.names", "names", "nennt"),
    ("ctl.graph", "Graph", "Graph"),
    ("ctl.view", "View", "Ansicht"),
    ("ctl.rings", "Rings", "Ringe"),
    ("ctl.topics", "Topics", "Themen"),
    ("ctl.links", "Links", "Verbindungen"),
    ("ctl.names", "Names", "Namen"),
    ("ctl.turn", "Rotation in degrees", "Drehung in Grad"),
    ("ctl.rotate", "Rotate", "Drehen"),
    ("ctl.rotate_title", "Rotate the graph slowly", "Den Graph langsam drehen"),
    ("ctl.flow", "Flow", "Fluss"),
    ("ctl.flow_title", "Particle flow on the lines (off until you switch it on)", "Teilchenfluss auf den Linien (aus, bis man ihn einschaltet)"),
    ("ctl.topic_filter", "Filter by topic", "Nach Thema filtern"),
    ("ctl.all_topics", "all topics", "alle Themen"),
    ("ctl.search_ph", "Search, e.g. alder", "Suchen, z. B. alder"),
    ("ctl.find", "Find a point", "Punkt finden"),
    ("ctl.noscript", "Without JavaScript the graph stays off; the boards are still there.",
     "Ohne JavaScript bleibt der Graph aus; die Boards sind trotzdem da."),
    ("ctl.what", "What is this?", "Was ist das?"),
    ("ctl.help",
     "{points} points: rules {r}, topics {t}, repos {g}, plans {p}, tasks {a}. A line exists only where one file mentions another (finding place file:line) "
     "or where the name of a task matches the name rule of a topic. Colour and dash of a line say why it is there (legend \"Lines\"); the arrow points from "
     "the one that names to the one that is named; hovering or tapping shows the finding place and the line from the file. The brightness of a task comes "
     "from its last ALIVE line alone. The page only reads; it stores nothing and ticks nothing off. Tapping a point shows its lines, \"Read file\" its text.",
     "{points} Punkte: Regeln {r}, Themen {t}, Repos {g}, Pläne {p}, Aufgaben {a}. Eine Linie gibt es nur dort, wo eine Datei eine andere erwähnt "
     "(Fundstelle Datei:Zeile) oder wo der Name einer Aufgabe zur Namensregel eines Themas passt. Farbe und Strichart einer Linie sagen, warum sie da ist "
     "(Legende „Linien“); der Pfeil zeigt von dem, der nennt, auf den, der genannt wird; Darüberfahren oder Antippen zeigt die Fundstelle und die Zeile aus "
     "der Datei. Die Helligkeit einer Aufgabe ergibt sich allein aus ihrer letzten ALIVE-Zeile. Die Seite liest nur; sie speichert nichts und hakt nichts ab. "
     "Antippen eines Punkts zeigt seine Linien, „Datei lesen“ seinen Text."),
    ("aside.today", "Today, next 14 days", "Heute, nächste 14 Tage"),
    ("file.cut_kb", "(cut after {n} KB)", "(nach {n} KB abgeschnitten)"),
    ("file.cut_end", "(cut to 8 KiB from the end; the start is missing)", "(auf 8 KiB vom Ende gekürzt; der Anfang fehlt)"),
    ("file.meta", "{sort} · read only, collected {stand} (collector clock)", "{sort} · nur lesend, gesammelt {stand} (Collector-Uhr)"),
]

CATALOG = {"en": {k: en for k, en, _de in _ROWS}, "de": {k: de for k, _en, de in _ROWS}}
assert len(CATALOG["en"]) == len(_ROWS), "duplicate key in _ROWS"


# ---------------------------------------------------------------- the choice of language
def check_lang(value):
    """`value` when it is exactly one of LANGS, else None. Strict on purpose: no case folding, no trimming, no prefix (`de-DE` is not `de`)."""
    return value if isinstance(value, str) and value in LANGS else None  # PROTECT:lang-list


def parse_accept_language(header):
    """The language an Accept-Language header prefers among LANGS, or None. Quality values are honoured (`q=0` = not acceptable); a region
    (`de-AT`) counts as its primary language; `*` and everything unknown count as nothing; a header over ACCEPT_MAX characters is ignored whole."""
    if not isinstance(header, str) or len(header) > ACCEPT_MAX:
        return None
    best = None  # (quality, -position, language)
    for position, part in enumerate(header.split(",")[:ACCEPT_ENTRIES]):
        tag, _, rest = part.strip().partition(";")
        language = tag.strip().lower().split("-")[0]
        if language not in LANGS:
            continue
        quality = 1.0
        for param in rest.split(";"):
            name, _, value = param.strip().partition("=")
            if name.strip().lower() == "q":
                value = value.strip()
                quality = float(value) if _Q_RE.fullmatch(value) else 0.0  # an unreadable quality means "not acceptable", never "1"
        if quality > 0 and (best is None or (quality, -position) > best[:2]):
            best = (quality, -position, language)
    return best[2] if best else None


def pick_lang(query=None, cookie=None, accept=None):
    """The language of one request: the query value, else the cookie value, else Accept-Language, else English."""
    return check_lang(query) or check_lang(cookie) or parse_accept_language(accept) or DEFAULT_LANG  # PROTECT:lang-order


# ---------------------------------------------------------------- text
def _fill(template, params, convert):
    def one(match):
        name = match.group(1)
        if name not in params:
            raise KeyError(name)
        return convert(params[name])
    return _PARAM_RE.sub(one, template)


def _text(lang, key):
    table = CATALOG.get(lang) if isinstance(lang, str) else None
    if table is None or key not in table:  # an unknown language shows English; an unknown key is a bug the tests find
        table = CATALOG[DEFAULT_LANG]
    return table[key]


def t(lang, key, **params):
    """Plain text of `key` in `lang` (English when the language is unknown), the parameters as str(). NOT escaped: hand it to an escaper."""
    return _fill(_text(lang, key), params, str)


def th(lang, key, **params):
    """The text of `key` escaped for a TEXT NODE (quotes stay as they are, like the literals this replaced). A `Safe` parameter is inserted as it
    is; every other parameter is escaped."""
    return _fill(html.escape(_text(lang, key), quote=False), params,
                 lambda v: str(v) if isinstance(v, Safe) else html.escape(str(v), quote=False))


def attr(lang, key, **params):
    """The text of `key` escaped for an ATTRIBUTE VALUE in double quotes (quotes escaped)."""
    return _fill(html.escape(_text(lang, key), quote=True), params, lambda v: html.escape(str(v), quote=True))


# ---------------------------------------------------------------- stored English messages
def _compile_msgs():
    out = []
    for key, en in CATALOG["en"].items():
        if not key.startswith("msg."):
            continue
        pattern = "".join("(?P<%s>.*)" % part if i % 2 else re.escape(part) for i, part in enumerate(_PARAM_RE.split(en)))
        out.append((len(_PARAM_RE.sub("", en)), key, re.compile(pattern, re.DOTALL)))
    return [(key, rx) for _n, key, rx in sorted(out, key=lambda x: -x[0])]  # the most specific template (most fixed characters) first


_MSGS = _compile_msgs()


def translate_msg(lang, text):
    """A FIXED English message (stored in a snapshot, or the reason of a refusal) in `lang`; unknown text and English come back unchanged."""
    if lang == DEFAULT_LANG or lang not in CATALOG or not isinstance(text, str):
        return text
    for key, rx in _MSGS:
        m = rx.fullmatch(text)
        if m:
            return t(lang, key, **m.groupdict())
    return text


# ---------------------------------------------------------------- checks (used by the tests and by anyone who edits the catalog)
def problems(catalog=None):
    """Every defect of a catalog as a list of text lines; [] = complete. A key in one language only, an empty text, markup characters,
    placeholders that differ between the languages, and a colon-before-placeholder mismatch (`Duration: {text}` vs `Dauer {text}`)."""
    catalog = CATALOG if catalog is None else catalog
    out = []
    base = catalog.get(DEFAULT_LANG, {})
    for lang in LANGS:
        table = catalog.get(lang)
        if not isinstance(table, dict):
            out.append("no table for %s" % lang)
            continue
        for key in base:
            if key not in table:
                out.append("%s: key missing: %s" % (lang, key))
        for key in table:
            if key not in base:
                out.append("%s: key without English: %s" % (lang, key))
    for key, en in base.items():
        for lang in LANGS:
            text = catalog.get(lang, {}).get(key)
            if text is None:
                continue
            if not isinstance(text, str) or not text.strip():
                out.append("%s: empty: %s" % (lang, key))
                continue
            if re.search(r"[<>&]", text):
                out.append("%s: markup character in: %s" % (lang, key))
            if set(_PARAM_RE.findall(text)) != set(_PARAM_RE.findall(en)):
                out.append("%s: placeholders differ: %s" % (lang, key))
            for stray in re.findall(r"[{}]", _PARAM_RE.sub("", text)):
                out.append("%s: stray brace %r in: %s" % (lang, stray, key))
            if re.search(r":\s*\{[a-z0-9_]+\}", en) and not re.search(r":\s*\{[a-z0-9_]+\}", text):
                out.append("%s: colon before a placeholder is missing in: %s" % (lang, key))
    return out

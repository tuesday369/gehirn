# SPDX-License-Identifier: AGPL-3.0-or-later
"""The language of the pages: catalog, choice per request, escaping, and the pages in both languages.

WHAT: * the catalog (gehirn/i18n_catalog.py) is complete: every key in en AND de, not empty, same placeholders, no markup characters, no copied English
        in the German column, German with real umlauts; the English column agrees with the constants the code still carries;
      * the fixed messages that are raised or stored (refusals, countdown notes) all have a catalog row (found by reading the source, not by a list);
      * the choice of language: `?lang=` on a GET (kept in a cookie), else the cookie, else Accept-Language with q-values, else English; anything
        foreign is ignored and never echoed, never put into a header;
      * text reaches the HTML escaped (a parameter is escaped unless it is `Safe`), the catalog is never markup;
      * every server-rendered page speaks German on request, the language bar is on every page, the JSON routes stay language-neutral.
WHY SO: the pages are the first thing a stranger sees. A German page with an English corner, a language chosen by a header that injects a cookie, or a
        catalog row that opens markup are each one line of drift away; these tests make the drift loud. Every absence test has a twin that demands
        the presence (an empty page would pass the absence tests).
USAGE:  python3 -m unittest tests.test_i18n -v
PITFALLS: the English output of the pages must stay what the older tests pin; those tests run unchanged in the same suite.
"""
import ast
import re
import unittest
from pathlib import Path

from gehirn import boards, graph, i18n_catalog as ic, server, wall
from gehirn import redact as rd
from tests.support_server import Environment, graph_stand_ins, task
from tests.test_graph_core import Fixtur

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_KEYS = 188  # N of the catalog; a row added or lost turns this red on purpose (and the German column must follow)
SAME_IN_BOTH = {"mode.terminal", "mode.retro", "nav.countdown", "nav.gehirn", "title.home", "login.token", "sort.g", "sort.p", "ctl.graph"}
TASKS = [task("physics-b0", "- 03.10. 15:40: PROGRESS physics", 10, 5), task("coding-lever", "waiting for you: decision needed", 45),
         task("old-one", "- x", 500, None)]
GRAPH = {"stand": "2026-10-03 15:00:00", "tafeln": {"countdown": None}, "countdown_auftraege": []}
ENGLISH_LEFTOVERS = ("Needs you", "Next 14 days", "Rotate", "What is this?", "builds on plan", "Without JavaScript", "Search, e.g.", "collector clock",
                     "Part failed", "Back to the start", "Not possible", "Remaining time", "sign of life", "Alive (", "tiles")


class TestCatalog(unittest.TestCase):
    def test_complete_and_pinned(self):
        self.assertEqual(ic.problems(), [])
        self.assertEqual(len(ic.CATALOG["en"]), EXPECTED_KEYS)  # N von M: the catalog has exactly this many rows ...
        self.assertEqual(set(ic.CATALOG["en"]), set(ic.CATALOG["de"]))  # ... in both languages

    def test_problems_finds_every_kind_of_defect(self):  # the twin of the test above: the checker is able to be red
        def broken(mutate):
            catalog = {lang: dict(table) for lang, table in ic.CATALOG.items()}
            mutate(catalog)
            return ic.problems(catalog)
        self.assertTrue(any("key missing" in p for p in broken(lambda c: c["de"].pop("nav.home"))))
        self.assertTrue(any("without English" in p for p in broken(lambda c: c["de"].update({"extra.key": "x"}))))
        self.assertTrue(any("empty" in p for p in broken(lambda c: c["de"].update({"nav.home": "  "}))))
        self.assertTrue(any("markup" in p for p in broken(lambda c: c["de"].update({"nav.home": "<b>Start</b>"}))))
        self.assertTrue(any("markup" in p for p in broken(lambda c: c["en"].update({"nav.home": "A & B"}))))
        self.assertTrue(any("placeholders differ" in p for p in broken(lambda c: c["de"].update({"age.ago": "vor {zeit}"}))))
        self.assertTrue(any("stray brace" in p for p in broken(lambda c: c["de"].update({"age.ago": "vor {span} {"}))))
        self.assertTrue(any("colon" in p for p in broken(lambda c: c["de"].update({"cd.duration": "Dauer {text}"}))))

    def test_german_is_german(self):
        same = {k for k in ic.CATALOG["en"] if ic.CATALOG["en"][k] == ic.CATALOG["de"][k]}
        self.assertEqual(same - SAME_IN_BOTH, set(), "German text copied from English")
        self.assertTrue(SAME_IN_BOTH <= same, SAME_IN_BOTH - same)  # the allow-list is not stale
        for key, text in ic.CATALOG["de"].items():
            self.assertIsNone(re.search(r"\b\w*(?:fuer|ueber|moeglich|koennen|Aenderung|zurueck|nachste|naechste)\b", text), (key, text))  # umlauts, not ue/oe/ae
        self.assertIn("ä", "".join(ic.CATALOG["de"].values()))  # twin: real umlauts are there
        self.assertIn("ü", "".join(ic.CATALOG["de"].values()))

    def test_english_column_agrees_with_the_constants_in_the_code(self):
        en = ic.CATALOG["en"]
        for state, word in wall.STATE_LABEL.items():
            self.assertEqual(en["state." + state], word)
        for lamp, word in wall.LAMP_LABEL.items():
            self.assertEqual(en["lamp." + lamp], word)
        for lamp, word in wall.COUNT_LAMP_LABEL.items():
            self.assertEqual(en["clamp." + lamp], word)
        for mode, word in wall.MODE_LABEL.items():
            self.assertEqual(en["mode." + mode], word)
        for sort, word in graph.SORTS.items():
            self.assertEqual(en["sort." + sort], word)
        for kind, (word, _dash) in graph.LINE_TYPES.items():
            self.assertEqual(en["line." + kind], word)
        self.assertEqual(en["ctx.hidden"], graph.CONTEXT_HIDDEN)
        self.assertEqual(en["file.cut"], graph.SOURCE_CUT)
        self.assertEqual(en["src.alive"], wall.SOURCE_HEARTBEAT)
        self.assertEqual(en["src.status"], wall.SOURCE_STATUS)
        self.assertEqual(set(wall.SOURCE_KEY), {wall.SOURCE_HEARTBEAT, wall.SOURCE_STATUS})
        self.assertEqual(set(wall.MODES), set(wall.MODE_LABEL))

    def test_every_refusal_and_login_message_of_the_server_has_a_row(self):
        tree = ast.parse((ROOT / "gehirn" / "server.py").read_text(encoding="utf-8"))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("Rejection", "error_page", "login_page") and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    found.add(first.value)
        self.assertGreaterEqual(len(found), 15, found)  # the scan really found the call sites (N von M)
        en_texts = {text for key, text in ic.CATALOG["en"].items() if key.startswith("msg.")}
        self.assertEqual(found - en_texts, set(), "a message that is raised or shown has no catalog row")
        for text in found:
            self.assertNotEqual(ic.translate_msg("de", text), text, text)

    def test_every_stored_note_of_the_wall_has_a_row(self):
        tree = ast.parse((ROOT / "gehirn" / "wall.py").read_text(encoding="utf-8"))
        found = set()

        def template(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                return node.value
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
                return node.left.value
            return None
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "append" and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == "notes" and node.args and template(node.args[0]):
                found.add(template(node.args[0]))
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "notes" and isinstance(value, ast.List):
                        found |= {template(v) for v in value.elts if template(v)}
        self.assertGreaterEqual(len(found), 8, found)
        for text in found:
            sample = re.sub(r"%[sd]", "x", text)
            self.assertNotEqual(ic.translate_msg("de", sample), sample, text)
        source = (ROOT / "gehirn" / "wall.py").read_text(encoding="utf-8")
        for key in ("msg.no_name", "msg.unreadable_task", "msg.other"):  # the three stored texts that are not notes
            self.assertIn('"%s"' % ic.CATALOG["en"][key], source, key)

    def test_stored_notes_come_out_in_german(self):
        cd = wall.parse_countdown("Target: 2026-02-30 12:00\nTarget: 2026-10-25 12:00\n\n| Item | Task |\n|---|---|\n| a | x |\n")
        self.assertTrue(cd["notes"])
        translated = [ic.translate_msg("de", n) for n in cd["notes"]]
        self.assertTrue(all(a != b for a, b in zip(cd["notes"], translated)), (cd["notes"], translated))
        self.assertTrue(any("Zielzeit nicht lesbar" in n and "2026-02-30" in n for n in translated), translated)  # the foreign part is carried over
        self.assertEqual([ic.translate_msg("en", n) for n in cd["notes"]], cd["notes"])
        self.assertEqual(ic.translate_msg("de", "some text nobody wrote"), "some text nobody wrote")  # unknown: unchanged, no error
        self.assertEqual(ic.translate_msg("de", None), None)


class TestChoice(unittest.TestCase):
    def test_check_lang_is_strict(self):
        self.assertEqual((ic.check_lang("en"), ic.check_lang("de")), ("en", "de"))
        for bad in ("EN", "De", " de", "de ", "de-AT", "fr", "", None, 1, ["de"], "de\r\nSet-Cookie: x=y", "__proto__", "en,de"):
            self.assertIsNone(ic.check_lang(bad), repr(bad))

    def test_accept_language_with_q_values(self):
        p = ic.parse_accept_language
        for header, want in (("de", "de"), ("en-US,en;q=0.9,de;q=0.8", "en"), ("de-AT,de;q=0.9,en;q=0.8", "de"), ("en;q=0.5,de;q=0.9", "de"),
                             ("fr,de;q=0.2", "de"), ("de;q=0,en;q=0.1", "en"), ("de;q=2,en", "en"), ("de;q=abc,en;q=0.1", "en"), ("de;q=0.5,en;q=0.5", "de"),
                             ("*", None), ("fr,es;q=0.9", None), ("", None), ("DE-at;Q=0.7", "de"), ("de;q=nan,en;q=0.01", "en"), ("de;q=1e9,en", "en")):
            self.assertEqual(p(header), want, header)
        self.assertIsNone(p("de," + "x" * 400))  # over the limit: ignored whole
        self.assertIsNone(p(None))
        self.assertIsNone(p(5))
        self.assertEqual(p(",".join(["fr"] * 25 + ["de"])), None)  # only the first 20 entries are read

    def test_order_query_cookie_header_default(self):
        self.assertEqual(ic.pick_lang("de", "en", "en"), "de")
        self.assertEqual(ic.pick_lang(None, "de", "en"), "de")
        self.assertEqual(ic.pick_lang("xx", "de", "en"), "de")  # a foreign query value counts as absent
        self.assertEqual(ic.pick_lang(None, "xx", "de"), "de")
        self.assertEqual(ic.pick_lang(None, None, "de"), "de")
        self.assertEqual(ic.pick_lang(None, None, None), "en")
        self.assertEqual(ic.pick_lang("zz", "yy", "fr"), "en")
        self.assertEqual(ic.pick_lang(), "en")


class TestText(unittest.TestCase):
    def test_parameters_are_escaped_unless_safe(self):
        hostile = '<script>alert(1)</script>"\'&'
        out = ic.th("en", "home.others", others=hostile)
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)
        self.assertEqual(ic.th("en", "home.others", others=ic.Safe("<b>x</b>")), "Other tasks: <b>x</b>.")  # twin: Safe goes in as it is
        self.assertEqual(ic.attr("en", "age.ago", span='"x"'), "&quot;x&quot; ago")
        self.assertNotIn('"x"', ic.attr("en", "age.ago", span='"x"'))
        self.assertEqual(ic.t("en", "age.ago", span="<b>"), "<b> ago")  # plain text is not escaped: the caller escapes it (display_text)

    def test_placeholders_are_not_a_format_language(self):
        out = ic.t("en", "home.others", others="{__class__} {0.__class__} {others}")
        self.assertEqual(out, "Other tasks: {__class__} {0.__class__} {others}.")  # the value is inserted once, never interpreted
        with self.assertRaises(KeyError):
            ic.t("en", "home.others")  # a missing parameter is a bug the tests find
        with self.assertRaises(KeyError):
            ic.t("en", "no.such.key")

    def test_unknown_language_shows_english(self):
        self.assertEqual(ic.t("fr", "nav.home"), "Home")
        self.assertEqual(ic.t(None, "nav.home"), "Home")
        self.assertEqual(ic.t("de", "nav.home"), "Start")

    def test_the_catalog_is_text_not_markup(self):
        for lang in ic.LANGS:
            for key, text in ic.CATALOG[lang].items():
                self.assertIsNone(re.search(r"[<>&]", text), (lang, key))
        self.assertEqual(ic.th("en", "arms.intro", n=1, m=2, topic="", age="3 min", stand="x").count('"'), 2)  # the two quotes of the sentence stay raw in a text node


class TestPages(unittest.TestCase):
    def setUp(self):
        self.env = Environment(TASKS, countdown={"pfad": "boards/countdown.md", "mtime": "2026-10-08 08:00",
                                                   "text": "Target: 2026-10-25 12:00\n\n| Item | Task |\n|---|---|\n| Build | physics-b0 |\n| Ship | (no task yet) |\n"},
                           topics="physics: physics\n")
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def get(self, path, extra_cookie="", **headers):
        return self.env.req("GET", path, cookie=self.cookie + extra_cookie, headers=headers or None)

    def test_english_is_the_default_and_sets_no_cookie(self):
        status, text, h = self.get("/arms")
        self.assertEqual(status, 200)
        self.assertIn('<html lang="en">', text)
        self.assertIn("<h1>Arms</h1>", text)
        self.assertIn("Needs you (waiting / blocked)", text)
        self.assertNotIn("set-cookie", h)

    def test_accept_language_chooses_but_does_not_stick(self):
        status, text, h = self.get("/arms", **{"Accept-Language": "de-DE,de;q=0.9,en;q=0.5"})
        self.assertIn('<html lang="de">', text)
        self.assertIn("<h1>Wand</h1>", text)
        self.assertIn("Eingreifen nötig (wartet / blockiert)", text)
        self.assertNotIn("set-cookie", h)  # the header alone is no choice: no cookie
        self.assertIn('<html lang="en">', self.get("/arms", **{"Accept-Language": "en;q=0.9,de;q=0.1"})[1])
        self.assertIn('<html lang="en">', self.get("/arms", **{"Accept-Language": "fr-FR,fr;q=0.9"})[1])

    def test_query_sets_a_cookie_that_the_next_request_uses(self):
        status, text, h = self.get("/?lang=de")
        self.assertEqual(status, 200)
        self.assertIn('<html lang="de">', text)
        cookie = h["set-cookie"]
        self.assertEqual(cookie, "gehirn_lang=de; SameSite=Strict; Path=/; Max-Age=31536000")
        self.assertNotIn("HttpOnly", cookie)  # the script of the graph page writes the same cookie
        status, text, h = self.get("/arms", extra_cookie="; gehirn_lang=de")
        self.assertIn("<h1>Wand</h1>", text)
        self.assertNotIn("set-cookie", h)
        self.assertIn("<h1>Arms</h1>", self.get("/arms?lang=en", extra_cookie="; gehirn_lang=de")[1])  # the query beats the cookie
        self.assertIn("<h1>Wand</h1>", self.get("/arms", extra_cookie="; gehirn_lang=de", **{"Accept-Language": "en"})[1])  # the cookie beats the header

    def test_secure_flag_follows_the_session_cookie_setting(self):
        env = Environment(TASKS, secure_cookie=True)
        self.addCleanup(env.close)
        c = env.login()
        self.assertIn("; Secure;", env.req("GET", "/?lang=de", cookie=c)[2]["set-cookie"])

    def test_foreign_values_are_ignored_and_never_echoed(self):
        for foreign in ("%22%3E%3Cscript%3Ealert(1)%3C/script%3E", "DE", "de%20", "fr", "de-AT", "de%0d%0aSet-Cookie:%20x=y", "%00", "de&lang=en", ""):
            status, text, h = self.get("/?lang=" + foreign)
            self.assertEqual(status, 200, foreign)
            self.assertNotIn("alert(1)", text, foreign)
            self.assertNotIn("x=y", repr(h), foreign)
            if foreign != "de&lang=en":
                self.assertIn('<html lang="en">', text, foreign)
                self.assertNotIn("gehirn_lang", h.get("set-cookie", ""), foreign)  # an ignored value sets nothing
        for cookie in ('; gehirn_lang="><script>alert(2)</script>', "; gehirn_lang=DE", "; gehirn_lang=de-AT", "; gehirn_lang=", "; gehirn_lang=de; gehirn_lang=en"):
            text = self.get("/", extra_cookie=cookie)[1]
            self.assertNotIn("alert(2)", text, cookie)
            self.assertIn('<html lang="%s">' % ("de" if cookie.endswith("=de; gehirn_lang=en") else "en"), text, cookie)  # the first cookie of that name counts
        for header in ("<script>alert(3)</script>", "de;q=" + "9" * 400, "x" * 5000, ",,,;;;===", "de\x00"):
            status, text, _h = self.get("/", **{"Accept-Language": header})
            self.assertEqual(status, 200)
            self.assertNotIn("alert(3)", text)

    def test_post_never_sets_the_language_cookie(self):
        from urllib.parse import urlencode
        status, _t, h = self.env.req("POST", "/login?lang=de", urlencode({"token": self.env.token}))
        self.assertEqual(status, 303)
        self.assertNotIn("gehirn_lang", h["set-cookie"])

    def test_the_language_bar_is_on_every_page_de_first(self):
        for path, here in (("/", "./?"), ("/arms", "arms?"), ("/arms?topic=physics", "arms?topic=physics&amp;"), ("/countdown", "countdown?"), ("/nope", "./?")):
            text = self.get(path)[1]
            self.assertIn('data-lang-bar="1"', text, path)
            self.assertLess(text.index('data-lang="de"'), text.index('data-lang="en"'), path)  # DE | EN
            self.assertIn('<a href="%slang=de" lang="de" hreflang="de" title="Deutsch" data-lang="de">DE</a>' % here, text, path)
            self.assertIn('<b lang="en" title="English" aria-current="true" data-lang="en">EN</b>', text, path)  # the current one is not a link
            de = self.get(path, extra_cookie="; gehirn_lang=de")[1]
            self.assertIn('<a href="%slang=en" lang="en" hreflang="en" title="English" data-lang="en">EN</a>' % here, de, path)
            self.assertIn('<b lang="de" title="Deutsch" aria-current="true" data-lang="de">DE</b>', de, path)
            self.assertIn('aria-label="Sprache"', de)
            self.assertIn('aria-label="Language"', text)
        status, text, _h = self.env.req("GET", "/arms?lang=de")  # the login form carries the bar as well, and speaks the language
        self.assertEqual(status, 401)
        self.assertIn("Zugang mit dem Token", text)
        self.assertIn("<title>Anmeldung</title>", text)
        self.assertIn('<button type="submit">Anmelden</button>', text)
        self.assertNotIn("physics-b0", text)

    def test_no_script_on_the_server_pages(self):
        for path in ("/", "/arms", "/countdown"):
            for extra in ("", "; gehirn_lang=de"):
                self.assertNotIn("<script", self.get(path, extra_cookie=extra)[1].lower(), path)

    def test_every_page_is_german_without_english_leftovers(self):
        for path in ("/", "/arms", "/arms?topic=nope", "/countdown", "/nope"):
            text = self.get(path, extra_cookie="; gehirn_lang=de")[1]
            body = text.split("</style>", 1)[1]
            for word in ENGLISH_LEFTOVERS:
                self.assertNotIn(word, body, (path, word))
            self.assertIn('<html lang="de">', text)
        home = self.get("/", extra_cookie="; gehirn_lang=de")[1]
        self.assertIn("3 Aufgaben laufen: 1 aktiv, 1 ruhig, 1 ohne Lebenszeichen.", home.replace("<b>", "").replace("</b>", ""))
        self.assertIn("Weitere Aufgaben: keine.", home)
        self.assertIn("<a href=\"arms\">Wand</a>", home)
        arms = self.get("/arms", extra_cookie="; gehirn_lang=de")[1]
        self.assertIn("Aktiv (höchstens 30 Min.)", arms)
        self.assertIn("letzte Zeile sagt: wartet auf ein Eingreifen", arms)
        self.assertIn("letztes Lebenszeichen vor 5 Min., Quelle: ALIVE-Zeile", arms)
        self.assertIn("letztes Lebenszeichen vor 45 Min., Quelle: STATUS.md geändert", arms)
        self.assertIn("KEIN Lebenszeichen", arms)
        self.assertIn("Nacht", arms)  # the view bar speaks German too
        self.assertIn("Dieses Thema gibt es nicht; gezeigt wird alles.", self.get("/arms?topic=nope", extra_cookie="; gehirn_lang=de")[1])
        countdown = self.get("/countdown", extra_cookie="; gehirn_lang=de")[1]
        self.assertIn("keine Aufgabe zugeordnet", countdown)
        self.assertIn("noch 21 Tg. 22 Std.", countdown)
        self.assertIn("(Ziel 2026-10-25 12:00 Collector-Zeit)", countdown)
        self.assertIn("aktiv · ALIVE vor 5 Min.", countdown)

    def test_notes_that_were_stored_in_the_snapshot_come_out_in_german(self):
        env = Environment(TASKS, countdown={"pfad": "boards/countdown.md", "mtime": "2026-10-08 08:00",
                                            "text": "Target: 2026-02-30 12:00\nTarget: 2026-10-25 12:00\n\n| Item | Task |\n|---|---|\n| (a) | has space! |\n|  | not ok! |\n"})
        self.addCleanup(env.close)
        c = env.login()
        de = env.req("GET", "/countdown", cookie=c + "; gehirn_lang=de")[1]
        en = env.req("GET", "/countdown", cookie=c)[1]
        self.assertIn("Zielzeit nicht lesbar (kein echtes Datum, keine echte Uhrzeit): Target: 2026-02-30 12:00", de)  # the foreign part is carried over
        self.assertIn("Target time not readable (not a real date or time): Target: 2026-02-30 12:00", en)  # twin
        self.assertNotIn("Target time not readable", de)
        self.assertIn("Aufgabenname nicht als Ordnername lesbar", de)
        self.assertIn("(ohne Namen)", de)
        self.assertIn("(no name)", en)

    def test_refusals_and_errors_speak_german(self):
        for path, status, text in (("/nope", 404, "Diese Seite gibt es nicht."), ("/gehirn/work/zzz", 404, "Diese Seite gibt es nicht.")):
            s, body, _h = self.get(path, extra_cookie="; gehirn_lang=de")
            self.assertEqual(s, status, path)
            self.assertIn(text, body)
            self.assertIn("<h1>Nicht möglich</h1>", body)
            self.assertIn("Zurück zum Start", body)
            self.assertIn("<title>Fehler</title>", body)
        s, body, _h = self.env.req("POST", "/login", "token=wrong", headers={"Accept-Language": "de"})
        self.assertEqual(s, 401)
        self.assertIn("Falscher Token.", body)
        s, body, _h = self.env.req("POST", "/login", "token=wrong")
        self.assertIn("Wrong token.", body)
        self.assertEqual(self.get("/arms", extra_cookie="; gehirn_lang=de")[0], 200)

    def test_json_routes_stay_language_neutral(self):
        env = Environment(TASKS, graph=GRAPH)
        self.addCleanup(env.close)
        c = env.login()
        with graph_stand_ins():
            a = env.req("GET", "/gehirn/data.json", cookie=c)
            b = env.req("GET", "/gehirn/data.json", cookie=c + "; gehirn_lang=de", headers={"Accept-Language": "de"})
        self.assertEqual((a[0], b[0]), (200, 200))
        self.assertEqual(a[1], b[1])
        self.assertEqual(a[2]["content-type"], b[2]["content-type"])
        self.assertNotIn("set-cookie", b[2])

    def test_the_graph_page_script_tag_and_the_title(self):
        files = {"force-graph.min.js": (b"/* lib */", "sha384-AAAA"), "gehirn.js": (b"/* own */", "sha384-BBBB"), "i18n.js": (b"/* lang */", "sha384-LLLL")}
        nonce = server.new_nonce()
        with graph_stand_ins(files=files):
            text = server.graph_page(GRAPH, None, nonce, lang="de")
        first = text.index("<script ")
        self.assertTrue(text[first:].startswith('<script src="gehirn/i18n.js" integrity="sha384-LLLL" nonce="%s"></script>' % nonce))  # first, a classic script
        self.assertLess(text.index("i18n.js"), text.index("force-graph.min.js"))
        self.assertEqual(text.count('nonce="%s"' % nonce), 3)
        self.assertIn('<html lang="de">', text)
        without = dict(files)
        del without["i18n.js"]
        with graph_stand_ins(files=without):
            self.assertNotIn("i18n.js", server.graph_page(GRAPH, None, nonce))  # a script that fails its pin is not written; the links still work
        no_lib = dict(files)
        del no_lib["force-graph.min.js"]
        with graph_stand_ins(files=no_lib):
            page = server.graph_page(GRAPH, None, nonce)
        self.assertNotIn("<script", page)  # the library fails its pin: no script at all, the language links are all there is
        self.assertIn('data-lang-bar="1"', page)


class TestGraphPage(Fixtur):
    def render(self, lang):
        countdown = wall.graph_countdown(self.snap, 0, lang)
        from functools import partial
        return boards.page_html(self.snap, rd.display_text_free, partial(wall.duration, lang=lang), lambda t, n=110: t, countdown, 0, 0.0, True, rd.redact_free, lang)

    def test_german_page_has_no_english_corner(self):
        de = self.render("de")
        en = self.render("en")
        for word in ENGLISH_LEFTOVERS:
            self.assertNotIn(word, de, word)
            if word not in ("Part failed", "Back to the start", "Not possible", "Remaining time", "sign of life", "Alive (", "tiles"):
                self.assertIn(word, en, word)  # twin: the English page has them
        for text in ("Eingreifen nötig", "Heute", "Nächste 14 Tage", "baut auf Plan auf", "Ohne JavaScript bleibt der Graph aus", "Was ist das?",
                     "„Datei lesen“", "Suchen, z. B. alder", 'aria-label="Drehung in Grad"', ">Drehen<", ">Fluss<", "Nach Thema filtern", "alle Themen",
                     "Helligkeit einer Aufgabe", "aktiv (≤ 30 Min.)", "kein Heartbeat"):
            self.assertIn(text, de, text)
        self.assertEqual(len(re.findall(r'<button type="button" class="gh-leg" data-type="([\w-]+)"', de)), len(graph.LINE_TYPES))  # the filter values stay codes

    def test_data_attributes_and_ids_do_not_change_with_the_language(self):
        pattern = r'(?:id|data-[a-z]+|class|type|value|min|max|step)="[^"]*"'
        self.assertEqual(re.findall(pattern, self.render("en")), re.findall(pattern, self.render("de")))

    def test_the_file_view_speaks_the_language(self):
        pid = next(i for i, p in self.snap["punkte"].items() if p["sorte"] in graph.READABLE and self.snap["texte"].get(i))
        de = boards.file_html(self.snap, pid, rd.display_text_free, "de")
        en = boards.file_html(self.snap, pid, rd.display_text_free, "en")
        self.assertIn("nur lesend, gesammelt", de)
        self.assertIn("read only, collected", en)
        self.assertEqual(boards.file_html(self.snap, pid, rd.display_text_free), en)  # English is the default argument


if __name__ == "__main__":
    unittest.main()

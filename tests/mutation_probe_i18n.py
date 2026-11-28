# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of the language work: break the code in a throw-away copy, one defect at a time; the language tests must turn red.

WHAT: for each mutant it copies the package and the tests into a temporary folder, applies ONE text replacement, and runs the language tests there
      (tests.test_i18n, tests.test_i18n_js, tests.test_i18n_gehirn_js, plus the node tests they start). A mutant is "red" when at least one test fails.
WHY SO: a test that was never red proves nothing. Each replacement is counted BEFORE (it must hit the source exactly as often as the mutant says) and
        AFTER (the old text must be gone): a mutant whose replacement hits 0 places changes nothing and is reported as "NO EFFECT", never as red.
        The unmutated copy is run first and must be green, or the table means nothing.
USAGE:  python3 tests/mutation_probe_i18n.py     (exit 0 only if the baseline is green and every mutant is red)
PITFALLS: the run takes a few minutes (about 10 s of tests per mutant).
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ["tests.test_i18n", "tests.test_i18n_js", "tests.test_i18n_gehirn_js"]

# (name, required, file, old text, new text, number of places the old text must hit)
MUTANTS = [
    # ---- the choice of language
    ("cookie / query value taken unchecked", True, "gehirn/i18n_catalog.py", "    return value if isinstance(value, str) and value in LANGS else None  # PROTECT:lang-list",
     "    return value if isinstance(value, str) and value else None  # PROTECT:lang-list", 1),
    ("Accept-Language before the cookie", False, "gehirn/i18n_catalog.py", "check_lang(query) or check_lang(cookie) or parse_accept_language(accept) or DEFAULT_LANG",
     "check_lang(query) or parse_accept_language(accept) or check_lang(cookie) or DEFAULT_LANG", 1),
    ("quality values ignored", False, "gehirn/i18n_catalog.py", "quality = float(value) if _Q_RE.fullmatch(value) else 0.0", "quality = 1.0", 1),
    ("an unreadable quality counts as acceptable", False, "gehirn/i18n_catalog.py", "quality = float(value) if _Q_RE.fullmatch(value) else 0.0",
     "quality = float(value) if _Q_RE.fullmatch(value) else 1.0", 1),
    ("default language German", False, "gehirn/i18n_catalog.py", 'DEFAULT_LANG = "en"', 'DEFAULT_LANG = "de"', 1),
    ("?lang= taken without the check", True, "gehirn/server.py", 'chosen = check_lang((parse_qs(urlsplit(self.path).query).get("lang") or [None])[0])',
     'chosen = (parse_qs(urlsplit(self.path).query).get("lang") or [None])[0]', 1),
    ("a POST may choose the language", False, "gehirn/server.py", '        if method == "GET":\n            chosen = check_lang(', '        if True:\n            chosen = check_lang(', 1),
    ("Accept-Language alone sets the cookie", False, "gehirn/server.py",
     '        self.lang = pick_lang(None, self._cookie(LANG_COOKIE), self.headers.get("Accept-Language"))',
     '        self.lang = pick_lang(None, self._cookie(LANG_COOKIE), self.headers.get("Accept-Language"))\n        self.remember_lang = True', 1),
    ("language cookie is HttpOnly", False, "gehirn/server.py", '"%s=%s; SameSite=Strict; Path=/%s; Max-Age=%d" % (', '"%s=%s; HttpOnly; SameSite=Strict; Path=/%s; Max-Age=%d" % (', 1),
    ("language cookie loses SameSite", False, "gehirn/server.py", '"%s=%s; SameSite=Strict; Path=/%s; Max-Age=%d" % (', '"%s=%s; Path=/%s; Max-Age=%d" % (', 1),
    # ---- escaping
    ("parameters not escaped", True, "gehirn/i18n_catalog.py", "lambda v: str(v) if isinstance(v, Safe) else html.escape(str(v), quote=False))",
     "lambda v: str(v))", 1),
    ("Safe parameters escaped as well", False, "gehirn/i18n_catalog.py", "lambda v: str(v) if isinstance(v, Safe) else html.escape(str(v), quote=False))",
     "lambda v: html.escape(str(v), quote=False))", 1),
    ("attribute text not escaped", False, "gehirn/i18n_catalog.py", "return _fill(html.escape(_text(lang, key), quote=True), params, lambda v: html.escape(str(v), quote=True))",
     "return _fill(html.escape(_text(lang, key), quote=True), params, lambda v: str(v))", 1),
    ("a missing parameter is ignored", False, "gehirn/i18n_catalog.py", "            raise KeyError(name)", "            return match.group(0)", 1),
    # ---- the catalog
    ("a German row is missing", True, "gehirn/i18n_catalog.py", '"de": {k: de for k, _en, de in _ROWS}}', '"de": {k: de for k, _en, de in _ROWS if k != "nav.home"}}', 1),
    ("placeholder renamed in German", False, "gehirn/i18n_catalog.py", '("age.ago", "{span} ago", "vor {span}")', '("age.ago", "{span} ago", "vor {zeit}")', 1),
    ("English copied into the German column", False, "gehirn/i18n_catalog.py", '("nav.home", "Home", "Start")', '("nav.home", "Home", "Home")', 1),
    ("markup in the catalog", False, "gehirn/i18n_catalog.py", '("nav.home", "Home", "Start")', '("nav.home", "Home", "<b>Start</b>")', 1),
    ("stored messages not translated", False, "gehirn/i18n_catalog.py", "        m = rx.fullmatch(text)\n        if m:", "        m = rx.fullmatch(text)\n        if False:", 1),
    ("refusals shown in English", False, "gehirn/server.py", "display_text(translate_msg(lang, text), False), th(lang, \"error.back\")", "display_text(text, False), th(lang, \"error.back\")", 1),
    ("countdown notes not translated", False, "gehirn/wall.py", 'notes = [translate_msg(lang, n) for n in cd.get("notes") or []]', 'notes = list(cd.get("notes") or [])', 1),
    ("lamp words not translated", False, "gehirn/wall.py", 'lamp = " · ".join(x for x in (t(lang, "lamp." + k["lamp"]), k["lamp_text"], word) if x)',
     'lamp = " · ".join(x for x in (t("en", "lamp." + k["lamp"]), k["lamp_text"], word) if x)', 1),
    ("html lang attribute fixed", False, "gehirn/wall.py", "'<!doctype html><html lang=\"%s\"><head>", "'<!doctype html><html lang=\"en\"><head>", 1),
    ("language bar missing", False, "gehirn/wall.py", "               lang_bar(lang, here), content, scripts))", "               \"\", content, scripts))", 1),
    # ---- the script of the graph page
    ("i18n.js takes any value", True, "gehirn/static/i18n.js", 'return typeof v === "string" && LANGS.indexOf(v) >= 0 ? v : null;', 'return typeof v === "string" ? v : null;', 1),
    ("i18n.js: event not fired", False, "gehirn/static/i18n.js", "win.dispatchEvent(new env.CustomEvent(EVENT, { detail: { lang: lang, previous: previous } }));", "void 0;", 1),
    ("i18n.js: switch to the same language", False, "gehirn/static/i18n.js", "if (!lang || lang === win.gehirnLang) return false;", "if (!lang) return false;", 1),
    ("i18n.js: q-values ignored", False, "gehirn/static/i18n.js", "q = Q_RE.test(raw) ? parseFloat(raw) : 0;", "q = 1;", 1),
    ("i18n.js: storage before cookie", False, "gehirn/static/i18n.js", "return checkLang(s.cookie) || checkLang(s.stored) ||", "return checkLang(s.stored) || checkLang(s.cookie) ||", 1),
    ("i18n.js: no guard against a reload loop", False, "gehirn/static/i18n.js", "if (!done && env.session) {", "if (env.session) {", 1),
    ("i18n.js: choice not kept", False, "gehirn/static/i18n.js", "        persist(lang);\n        doc.documentElement.lang = lang;", "        doc.documentElement.lang = lang;", 1),
    ("i18n.js: buttons built as markup", False, "gehirn/static/i18n.js", "btn.textContent = code.toUpperCase();", "btn.innerHTML = code.toUpperCase();", 1),
    ("i18n.js: no reload after a switch", False, "gehirn/static/i18n.js", 'if (doc.querySelector("[data-lang-bar]")) env.reload();', "", 1),
    ("gehirn.js: a German row is missing", False, "gehirn/static/gehirn.js", '"st.point": "Punkt", "close": "Auswahl schließen",', '"st.point": "Punkt",', 1),
    ("gehirn.js: tr reads prototype names", False, "gehirn/static/gehirn.js", "var text = Object.prototype.hasOwnProperty.call(table, key) ? table[key] :", "var text = table[key] !== undefined ? table[key] :", 1),
]


def make_copy(dest):
    shutil.copytree(ROOT / "gehirn", dest / "gehirn", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "tests", dest / "tests", ignore=shutil.ignore_patterns("__pycache__"))


def run_tests(tree, timeout=900):
    r = subprocess.run([sys.executable, "-m", "unittest", "-f", *TESTS], cwd=tree, capture_output=True, text=True, timeout=timeout,
                       env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(tree)})
    return r.returncode, r.stderr


def first_failure(stderr):
    for line in stderr.splitlines():
        if line.startswith(("FAIL:", "ERROR:")):
            return line.split(" (", 1)[0]
    return ""


def main(argv):
    results = []
    with tempfile.TemporaryDirectory(prefix="gh-mut-i18n-") as tmp:
        base = Path(tmp) / "base"
        base.mkdir()
        make_copy(base)
        code, err = run_tests(base)
        print("unmutated copy: %s" % ("green" if code == 0 else "RED -- the table below means nothing"))
        if code != 0:
            print(err[-2000:])
            return 2
        for name, required, filename, old, new, expected in MUTANTS:
            tree = Path(tmp) / "m"
            shutil.rmtree(tree, ignore_errors=True)
            tree.mkdir()
            make_copy(tree)
            path = tree / filename
            text = path.read_text(encoding="utf-8")
            before = text.count(old)
            mutated = text.replace(old, new)
            after = mutated.count(old) if old not in new else 0
            path.write_text(mutated, encoding="utf-8")
            t0 = time.time()
            if before != expected or mutated == text:
                status, detail = "NO EFFECT", ""
            else:
                code, err = run_tests(tree)
                status, detail = ("red", first_failure(err)) if code != 0 else ("STILL GREEN", "")
            results.append((name, required, status))
            print("%-48s %-11s hits before %d / after %d  %5.1f s  %s" % (name + (" *" if required else ""), status, before, after, time.time() - t0, detail), flush=True)
    red = sum(1 for _n, _r, s in results if s == "red")
    req = [(n, s) for n, r, s in results if r]
    print("required mutants red: %d of %d | all mutants red: %d of %d" % (sum(1 for _n, s in req if s == "red"), len(req), red, len(results)))
    return 0 if red == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

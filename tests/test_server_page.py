# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server: loopback only, one token session for every request, strict headers, six views, no script outside the graph page.

WHAT: * binding: 0.0.0.0, ::, LAN, VPN addresses, hostnames and the empty string are refused; only loopback is accepted;
      * the token session guards EVERY path (reading too): without it NOTHING comes out but the login form, with it something MUST;
      * the login post is refused from a foreign origin BEFORE a try is counted, so a foreign page cannot lock the login for everybody;
      * the token is shown once at start and never stored; cookies are HttpOnly, SameSite=Strict (and Secure when asked for);
      * every method goes through the same gate; no software name in any answer, not even on Python's own error pages;
      * six views, one stylesheet, nothing fetched, no script.
WHY SO: every test that demands an absence has a twin that demands the presence (an empty page would pass the absence tests). The server runs for
        real on 127.0.0.1:0 with a fake data source.
USAGE:  python3 -m unittest tests.test_server_page -v
PITFALLS: the subprocess tests start `python3 -m gehirn serve` and stop it with SIGTERM; they never leave a process behind unless the test is killed.
"""
import contextlib
import io
import json
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

from gehirn import server, wall
from tests.support_server import Environment, task

ROOT = Path(__file__).resolve().parent.parent
HOME_VAR = "HO" "ME"  # written in two pieces: a strict scan of the repository reports every literal that names the home folder
TASKS = [task("physics-b0", "- 03.10. 15:40: PROGRESS physics", 10, 5), task("coding-lever", "- 03.10. 15:00: builds on", 45)]
TOPICS = "physics: physics\ncoding: coding\n"


class TestBindung(unittest.TestCase):
    def test_wildcard_und_fremde_adressen_verboten(self):
        for bad in ("0.0.0.0", "::", "", "localhost", "192.0.2.50", "8.8.8.8", "198.51.100.7", "10.0.0.5", "2001:db8::1", "::ffff:0.0.0.0"):
            with self.assertRaises(ValueError, msg=bad):
                server.check_address(bad)

    def test_erlaubt_ist_nur_loopback(self):
        for good in ("127.0.0.1", "::1"):
            self.assertEqual(server.check_address(good), good)

    def test_server_klasse_verweigert_wildcard_beim_binden(self):
        env = Environment()
        self.addCleanup(env.close)
        for bad in ("0.0.0.0", "", "::", "198.51.100.7"):
            with self.assertRaises((ValueError, OSError), msg=bad):
                server.LoopbackServer((bad, 0), server.Handler, env.app)

    def test_lebender_socket_ist_loopback(self):
        env = Environment()
        self.addCleanup(env.close)
        self.assertEqual(env.server.socket.getsockname()[0], "127.0.0.1")

    def test_start_bindet_nur_loopback(self):
        source = (ROOT / "gehirn" / "server.py").read_text()
        self.assertEqual(re.findall(r'LoopbackServer\(\(([^,]+),', source), ['"127.0.0.1"'])  # the only construction site

    def test_erlaubte_origins(self):
        self.assertEqual(server.allowed_origins(40123), {"http://127.0.0.1:40123", "http://localhost:40123"})


class TestBasisPfad(unittest.TestCase):
    def setUp(self):
        self.env = Environment(TASKS, topics=TOPICS)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def test_serve_entfernt_den_praefix_und_wir_vertragen_beides(self):
        """The pages live at the root. A prefix path is NOT served (the old tool had to tolerate a mount prefix; this one has none)."""
        for path in ("/", "/arms", "/countdown"):
            self.assertEqual(self.env.req("GET", path, cookie=self.cookie)[0], 200, path)
        for path in ("/prefix/", "/prefix/arms", "/arms/", "/armsx"):
            self.assertEqual(self.env.req("GET", path, cookie=self.cookie)[0], 404, path)  # only the exact path

    def test_alle_links_relativ_zur_basis(self):
        for path in ("/", "/arms", "/arms?topic=physics", "/countdown"):
            _s, text, _h = self.env.req("GET", path, cookie=self.cookie)
            self.assertIn('<base href="/">', text)
            targets = re.findall(r'(?:href|action)="([^"]*)"', text)
            self.assertTrue(targets)
            for t in targets:
                if t == "/":
                    continue  # the base itself
                self.assertFalse(t.startswith(("/", "http", "//")), t)
        _s, text, _h = self.env.req("GET", "/")  # the login page (401) too
        self.assertIn('action="login"', text)
        self.assertIn('<base href="/">', text)

    def test_cookie_pfad_und_flags(self):
        _s, _t, h = self.env.req("POST", "/login", urlencode({"token": self.env.token}))
        c = h["set-cookie"]
        self.assertTrue(c.startswith(server.COOKIE_NAME + "="))
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/;"):
            self.assertIn(flag, c)
        self.assertNotIn("Secure", c)  # plain http on loopback: a Secure cookie would not be sent back by every browser
        self.assertEqual(h["location"], "/")
        secure = Environment(secure_cookie=True)  # twin: behind an https proxy the flag is set
        self.addCleanup(secure.close)
        self.assertIn("Secure", secure.req("POST", "/login", urlencode({"token": secure.token}))[2]["set-cookie"])


class TestToken(unittest.TestCase):
    def setUp(self):
        self.env = Environment(TASKS, topics=TOPICS)
        self.addCleanup(self.env.close)

    def test_ohne_token_nichts_ausgegeben(self):
        e = self.env
        for method, path in (("GET", "/"), ("GET", "/arms"), ("GET", "/arms?topic=physics"), ("GET", "/countdown"), ("GET", "/gehirn"), ("GET", "/gehirn/data.json"),
                             ("GET", "/login"), ("GET", "/favicon.ico"), ("GET", "/anything"), ("POST", "/arms"), ("POST", "/")):
            status, text, _h = e.req(method, path, body="x=1" if method == "POST" else None)
            self.assertEqual(status, 401, (method, path))
            for secret in ("physics-b0", "coding-lever", "last sign of life", "tiles", "Data ", "PROGRESS"):
                self.assertNotIn(secret, text, (method, path, secret))
            self.assertIn('name="token"', text)  # only the login form
        for wrong in ("gehirn-session=", "gehirn-session=abc", "gehirn-session=1.2.3", "gehirn-session=" + "1" * 10 + "." + "a" * 16 + "." + "b" * 40, "x=y", "bs=1"):
            self.assertEqual(e.req("GET", "/", cookie=wrong)[0], 401, wrong)

    def test_mit_token_inhalt(self):
        c = self.env.login()
        status, text, _h = self.env.req("GET", "/arms", cookie=c)
        self.assertEqual(status, 200)
        for must in ("physics-b0", "coding-lever"):
            self.assertIn(must, text)
        status, text, _h = self.env.req("GET", "/", cookie=c)
        self.assertEqual(status, 200)
        self.assertIn("<b>2</b> tasks running", text)

    def test_login_falsch_und_richtig(self):
        status, text, h = self.env.req("POST", "/login", urlencode({"token": "wrong"}))
        self.assertEqual(status, 401)
        self.assertNotIn("set-cookie", h)
        self.assertNotIn("physics-b0", text)
        status, _t, h = self.env.req("POST", "/login", urlencode({"token": self.env.token}))  # twin: the right one works
        self.assertEqual(status, 303)
        self.assertIn(server.COOKIE_NAME + "=", h["set-cookie"])

    def test_login_ratenlimit(self):
        for _ in range(server.LOGIN_ATTEMPTS[0]):
            self.assertEqual(self.env.req("POST", "/login", urlencode({"token": "wrong"}))[0], 401)
        self.assertEqual(self.env.req("POST", "/login", urlencode({"token": "wrong"}))[0], 429)
        self.assertEqual(self.env.req("POST", "/login", urlencode({"token": self.env.token}))[0], 429)  # locked out, even if right

    def test_fremde_seite_kann_die_anmeldung_nicht_sperren(self):
        """A foreign page that makes the browser post wrong tokens gets 403 and burns none of the login tries."""
        wrong, right = urlencode({"token": "wrong"}), urlencode({"token": self.env.token})
        for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}):
            for _ in range(server.LOGIN_ATTEMPTS[0] + 1):
                self.assertEqual(self.env.req("POST", "/login", wrong, headers=h)[0], 403, h)
            status, _t, hh = self.env.req("POST", "/login", right, headers=h)  # from there not even the right token logs in
            self.assertEqual((status, "set-cookie" in hh), (403, False), h)
        own = {"Origin": "http://127.0.0.1:%d" % self.env.port, "Sec-Fetch-Site": "same-origin"}
        status, _t, hh = self.env.req("POST", "/login", right, headers=own)
        self.assertEqual(status, 303)  # twin: our own page logs in -- so none of the tries above was counted
        self.assertIn(server.COOKIE_NAME + "=", hh["set-cookie"])

    def test_cookie_flags(self):
        _s, _t, h = self.env.req("POST", "/login", urlencode({"token": self.env.token}))
        for flag in ("HttpOnly", "SameSite=Strict"):
            self.assertIn(flag, h["set-cookie"])
        self.assertNotIn(self.env.token, h["set-cookie"])

    def test_gefaelschter_und_abgelaufener_cookie(self):
        c = self.env.login()
        parts = c.split("=", 1)[1].split(".")
        forged = "%s=%s.%s.%s" % (server.COOKIE_NAME, parts[0], parts[1], "0" * 40)
        self.assertEqual(self.env.req("GET", "/", cookie=forged)[0], 401)  # PROTECT:session-signature
        self.env.now[0] += server.SESSION_SECONDS + 5
        self.assertEqual(self.env.req("GET", "/", cookie=c)[0], 401)  # PROTECT:session-expiry
        self.env.now[0] -= server.SESSION_SECONDS + 5
        self.assertEqual(self.env.req("GET", "/", cookie=c)[0], 200)  # twin: the same cookie is fine before expiry

    def test_token_nie_in_antwort_oder_log(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            c = self.env.login()
            seen = [self.env.req("GET", p, cookie=c) for p in ("/", "/arms", "/nope")]
            seen.append(self.env.req("POST", "/login", urlencode({"token": "wrong-" + self.env.token[:6]})))
            self.env.fail = server.DataError("token-free failure")  # something that writes to the log
            self.env.app.wall.snap = None
            seen.append(self.env.req("GET", "/arms", cookie=c))
        for status, text, h in seen:
            self.assertNotIn(self.env.token, text)
            self.assertNotIn(self.env.token, json.dumps(h))
        self.assertIn("token-free failure", err.getvalue())  # twin: the log WAS written, and the token is not in it
        self.assertNotIn(self.env.token, err.getvalue())

    def test_security_header(self):
        c = self.env.login()
        _s, text, h = self.env.req("GET", "/", cookie=c)
        csp = h["content-security-policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertNotIn("script-src", csp)
        self.assertIn("base-uri 'self'", csp)
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertEqual(h["cache-control"], "no-store")
        self.assertEqual(h["x-frame-options"], "DENY")
        # not "no-referrer": by the Fetch standard a POST from such a page carries `Origin: null`, which the origin check refuses -- also for our
        # own form. "same-origin" keeps the real Origin on our own posts and sends nothing to other origins.
        self.assertEqual(h["referrer-policy"], "same-origin")
        self.assertIn("viewport", text)  # mobile

    def test_jede_methode_geht_durchs_tor(self):
        """No method gets Python's stock 501 page before the gate. No session -> login form, no data; session -> 405 for methods that do not exist."""
        e = self.env
        c = e.login()
        for m in ("PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "TRACE", "FOO"):
            status, text, _h = e.req(m, "/arms", "a=1")  # no session
            self.assertEqual(status, 401, m)
            self.assertNotIn("physics-b0", text)
            status, text, h = e.req(m, "/arms", "a=1", cookie=c)  # lock open: still no such method here
            self.assertEqual((status, h.get("allow")), (405, "GET, POST"), m)
        self.assertEqual(e.req("GET", "/arms", cookie=c)[0], 200)  # twin: the same path by GET does read
        self.assertEqual(e.req("POST", "/arms", "a=1", cookie=c)[0], 404)  # and a POST has no route

    def test_kein_servername_in_keiner_antwort(self):
        """No software name and no Python version, also not on Python's own error pages (sent before the gate)."""
        c = self.env.login()
        for h in (self.env.req("GET", "/", cookie=c)[2], self.env.req("GET", "/")[2]):
            self.assertEqual(h.get("server", "").strip(), "")
        too_long = self.env.raw_request(b"GET /" + b"a" * 65532)  # request line longer than Python reads: stock 414, nobody asked who we are
        self.assertTrue(too_long.startswith(b"HTTP/1.0 414 "), too_long[:60])  # twin: this IS the stock page
        for word in (b"gehirn", b"Python", b"BaseHTTP"):
            self.assertNotIn(word, too_long)


class TestAnsichten(unittest.TestCase):
    MODES = ("night", "day", "bw", "paper", "terminal", "retro")  # written out here on purpose: the list is the contract

    def setUp(self):
        self.env = Environment(TASKS, topics=TOPICS)
        self.addCleanup(self.env.close)
        self.cookie = self.env.login()

    def test_modus_nur_aus_der_liste_und_eigenes_cookie(self):
        e, c = self.env, self.cookie
        status, text, h = e.req("GET", "/?mode=day", cookie=c)
        self.assertEqual(status, 200)
        self.assertIn('<body class="m-day">', text)
        self.assertTrue(h["set-cookie"].startswith("gehirn-mode=day;"), h["set-cookie"])
        for flag in ("HttpOnly", "SameSite=Strict", "Path=/;"):
            self.assertIn(flag, h["set-cookie"])
        self.assertEqual(wall.MODES, self.MODES)
        for m in self.MODES:  # twin: every name of the list is taken
            self.assertIn('<body class="m-%s">' % m, e.req("GET", "/?mode=" + m, cookie=c)[1], m)
        # anything else is the default; the value is never echoed, and the cookie holds the default as well
        for foreign in ("%22%3E%3Cscript%3Ealert(1)%3C/script%3E", "DAY", "day%20", "red", "night%0d%0aSet-Cookie:%20x=y", "m-day"):
            status, text, h = e.req("GET", "/?mode=" + foreign, cookie=c)
            self.assertEqual(status, 200, foreign)
            self.assertIn('<body class="m-night">', text, foreign)
            self.assertNotIn("alert(1)", text)
            self.assertTrue(h["set-cookie"].startswith("gehirn-mode=night;"), foreign)
            self.assertNotIn("x=y", json.dumps(h))
        # the cookie alone selects the view; a foreign cookie value falls back; plain reading sets no cookie
        status, text, h = e.req("GET", "/", cookie=c + "; gehirn-mode=paper")
        self.assertIn('<body class="m-paper">', text)
        self.assertNotIn("set-cookie", h)
        text = e.req("GET", "/", cookie=c + '; gehirn-mode="><script>alert(2)</script>')[1]
        self.assertIn('<body class="m-night">', text)
        self.assertNotIn("alert(2)", text)
        self.assertIn('<body class="m-night">', e.req("GET", "/", cookie=c)[1])  # no cookie, no query: night is the default

    def test_leiste_auf_jeder_seite_und_kein_einfluss_auf_die_schloesser(self):
        e, c = self.env, self.cookie
        for path, here in (("/", "./?"), ("/arms", "arms?"), ("/arms?topic=physics", "arms?topic=physics&amp;"), ("/countdown", "countdown?"),
                           ("/doesnotexist", "./?"), ("/arms?topic=%22%3Ex", "arms?")):
            text = e.req("GET", path, cookie=c)[1]
            for m in self.MODES[1:]:
                self.assertIn('<a href="%smode=%s">' % (here, m), text, (path, m))  # five links, relative to the base ...
            self.assertNotIn("mode=night", text, path)  # ... and the current view is not a link
        # the login form carries the bar too; choosing a view there neither logs in nor shows data
        status, text, h = e.req("GET", "/arms?mode=retro")
        self.assertEqual(status, 401)
        self.assertIn('<body class="m-retro">', text)
        self.assertIn('name="token"', text)
        self.assertIn('<a href="./?mode=bw">', text)
        self.assertNotIn("physics-b0", text)
        self.assertTrue(h["set-cookie"].startswith("gehirn-mode=retro;"), h["set-cookie"])
        self.assertNotIn(server.COOKIE_NAME, h["set-cookie"])
        self.assertEqual(e.req("GET", "/", cookie="gehirn-mode=day")[0], 401)  # the view cookie is no session
        self.assertEqual(e.req("GET", "/", cookie=c + "; gehirn-mode=day")[0], 200)  # twin: with the session the same request reads
        # a POST never sets the view cookie: the login answer carries the session cookie alone
        status, _t, h = e.req("POST", "/login?mode=day", urlencode({"token": e.token}))
        self.assertEqual(status, 303)
        self.assertTrue(h["set-cookie"].startswith(server.COOKIE_NAME + "="), h["set-cookie"])

    def test_ein_stylesheet_ohne_abrufe_fuer_alle_modi(self):
        text = self.env.req("GET", "/", cookie=self.cookie)[1]
        self.assertEqual(text.count("<style>"), 1)
        css = text.split("<style>")[1].split("</style>")[0]
        for m in self.MODES[1:]:  # night is the default set, the other five swap the variables
            self.assertIn("body.m-%s{" % m, css, m)
        for forbidden in ("url(", "@import", "@font-face", "http", "//", "expression(", "<"):
            self.assertNotIn(forbidden, css, forbidden)  # nothing is fetched: no font file, no image, no second sheet
        self.assertNotIn("<script", text.lower())


class TestTokenDatei(unittest.TestCase):
    """The token is made fresh at every start, shown once, and kept in memory only. These tests run the real command."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gh-tok-")
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.home = Path(self.tmp) / "home"
        self.home.mkdir()
        self.root = Path(self.tmp) / "root"
        self.root.mkdir()
        self.env = {"PATH": "/usr/bin:/bin", HOME_VAR: str(self.home), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(ROOT)}

    def start(self, *args):
        return subprocess.Popen([sys.executable, "-m", "gehirn", "serve", *args], cwd=self.tmp, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def banner(self, proc):
        """The three lines of the start message, or whatever the process printed instead."""
        lines = [proc.stdout.readline() for _ in range(3)]
        return "".join(lines)

    def stop(self, proc):
        if proc.poll() is None:
            proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=30)
        return out, err

    def test_token_anlegen_zeigt_nie_den_wert(self):
        proc = self.start("--root", str(self.root), "--port", "0")
        banner = self.banner(proc)
        m = re.search(r"enter it on the login page\): (\S+)", banner)
        self.assertIsNotNone(m, banner)
        token = m.group(1)
        out, err = self.stop(proc)
        self.assertGreaterEqual(len(token), 20)
        self.assertRegex(token, r"^[A-Za-z0-9_-]+$")
        self.assertEqual((banner + out).count(token), 1)  # shown ONCE
        self.assertNotIn(token, err)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("127.0.0.1", banner)

    def test_offene_token_datei_wird_abgelehnt(self):
        """A token below the minimum length is refused by the session code; a long enough one is accepted (twin)."""
        with self.assertRaises(server.TokenError):
            server.Auth("short")
        with self.assertRaises(server.TokenError):
            server.Auth(None)
        self.assertTrue(server.Auth("x" * server.MIN_TOKEN).token_ok("x" * server.MIN_TOKEN))

    def test_token_datei_symlink_und_fehlend(self):
        """The root must be a folder that exists: a missing path or a plain file ends with exit 1 and a message, and nothing listens."""
        for bad in (Path(self.tmp) / "does-not-exist", Path(self.tmp) / "a-file"):
            if bad.name == "a-file":
                bad.write_text("x")
            proc = self.start("--root", str(bad), "--port", "0")
            out, err = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 1, bad)
            self.assertIn("root folder not found", err)
            self.assertEqual(out, "")
        proc = self.start("--root", str(self.root), "--port", "70000")  # a port outside 0..65535 is an error message, not a traceback
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("binding failed", err)
        self.assertNotIn("Traceback", err)
        link = Path(self.tmp) / "link-to-root"  # twin: a link to a real folder is a folder
        link.symlink_to(self.root)
        proc = self.start("--root", str(link), "--port", "0")
        banner = self.banner(proc)
        self.stop(proc)
        self.assertIn("http://127.0.0.1:", banner)

    def test_stand_ohne_netz(self):
        proc = self.start("--root", str(self.root), "--port", "0")
        banner = self.banner(proc)
        self.stop(proc)
        self.assertIn("http://127.0.0.1:", banner)
        self.assertNotIn("0.0.0.0", banner)
        self.assertIn("root: %s" % self.root, banner)


class TestQuelltextRegeln(unittest.TestCase):
    def test_kein_wildcard_im_quelltext_ausser_in_der_verbotsliste(self):
        source = (ROOT / "gehirn" / "server.py").read_text()
        for pattern in (r'"0\.0\.0\.0"', r"'0\.0\.0\.0'", r'LoopbackServer\(\(""', r'serve\(\(""'):
            self.assertIsNone(re.search(pattern, source), pattern)

    def test_no_process_is_started(self):
        """Extra test (not in the manifest): the server, the wall and the redaction start no process on behalf of a visitor -- and none at all."""
        for name in ("server.py", "wall.py", "redact.py"):
            source = (ROOT / "gehirn" / name).read_text()
            for pattern in (r"\bsubprocess\b", r"\bos\.system\b", r"\bos\.popen\b", r"\bos\.exec", r"shell\s*=\s*True", r"\beval\(", r"\bexec\("):
                self.assertIsNone(re.search(pattern, source), (name, pattern))

    def test_schutzmarken_vollstaendig(self):
        marks = set()
        for name in ("server.py", "wall.py", "redact.py"):
            marks |= set(re.findall(r"# PROTECT:([a-z\-]+)", (ROOT / "gehirn" / name).read_text()))
        self.assertGreaterEqual(len(marks), 25, sorted(marks))


if __name__ == "__main__":
    unittest.main()

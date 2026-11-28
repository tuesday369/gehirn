# SPDX-License-Identifier: AGPL-3.0-or-later
"""Loopback-only HTTP server: token session, content security policy with nonce, read-only routes.

WHAT: serves the wall (`/arms`), the countdown (`/countdown`) and the graph page (`/gehirn`, with its data and file views) for ONE root folder.
      It only reads. The only POST is the login form.
WHY SO: * Binding: ONLY 127.0.0.1, never 0.0.0.0. The server class refuses every other address (`check_address`), so a wrong argument or a
          later edit cannot open the page to the network.
        * One lock for EVERY request, reading too: a token session. The token is made fresh at every start, printed ONCE, kept in memory only.
          The session cookie is HMAC-signed (no server state), HttpOnly, SameSite=Strict.
        * Everything shown is foreign text and passes `display_text` (redact, escape). The CSP forbids all scripts on every answer except the
          graph page, so even a missed escape would not run there.
        * The graph page is the ONE page with JavaScript: the vendored library and `gehirn.js`, both pinned by hash (SRI). ONLY that answer carries
          the looser CSP `csp(nonce)`: `script-src` is one nonce per answer, set on exactly the two script tags -- not 'self', not 'unsafe-inline'.
        * The request parser is made strict: a broken header block, a bare CR, a Content-Length that is not one plain number, a chunked body are refused
          BEFORE a byte of the body is read. No software name in any answer.
USAGE:  serve(root, port)   (called by `python3 -m gehirn serve --root DIR`); prints the address and the token once, runs until SIGINT/SIGTERM
PITFALLS: the token is the only secret. Anybody who can run code on this machine can connect to loopback; the lock keeps out other web pages
          in your browser (origin check on the login, SameSite cookie, CSP) and other local users who do not have the token, not a local attacker
          with your account. A browser does not bind a cookie to a PORT: every other web server on 127.0.0.1 that you open in the same browser gets
          the session cookie too, and whoever runs it can replay it until it expires. On a machine with other users, open no foreign loopback
          server in this browser while the session lasts. Set `secure_cookie=True` on `App` only when an https proxy sits in front.
"""
import hashlib
import hmac
import ipaddress
import re
import secrets
import signal
import socketserver
import sys
import threading
import time
from collections import deque
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import wall
from .i18n_catalog import LANG_COOKIE, LANG_SECONDS, check_lang, pick_lang, t, th, translate_msg
from .redact import display_text, display_text_free, redact_free

# ---------------------------------------------------------------- configuration
COOKIE_NAME = "gehirn-session"
MODE_COOKIE = "gehirn-mode"  # holds one name of wall.MODES and nothing else; no part of session or token
MODE_SECONDS = 365 * 86400
SESSION_SECONDS = 30 * 86400
LOGIN_ATTEMPTS = (5, 300)  # 5 failed logins per client per 5 min
MAX_BODY = 64 * 1024  # bytes of a POST body
CACHE_TTL = 120  # seconds until a page view triggers a background refresh
MIN_TOKEN = 16
GRAPH_SCRIPTS = ("force-graph.min.js", "gehirn.js")  # load order: the library first
PANEL_SCRIPT = "plan-panel.js"  # the plan card in the selection panel (window.gehirnPlanPanel); a classic script after the language switch, skipped like it when it fails its pin: the panel then shows no card
LANG_SCRIPT = "i18n.js"  # the language switch of the graph page (window.gehirnLang, event gehirn:langchange); loaded FIRST, skipped when it fails its pin: the links of the language bar still work
# 3D view (nr75-web3d). ES modules under the nonce-only CSP WORK without changing it (measured, docs/CSP-3D.md): a `<script type="module">` with the
# nonce may `import` further files and use an import map that carries the nonce. Strand S-A fills these two tuples; empty = no module tag is written.
MODULE_SCRIPTS = ("brain3d.js", "live3d.js")  # names in STATIC rendered as <script type="module" src integrity nonce>, in this order (S-A: the 3D view; live3d: its glue, needs window.gehirn3d)
MODULE_DEPS = ("three.module.js", "three.core.js", "OrbitControls.js", "firing.js", "workwin.js")  # names in STATIC the modules import (served, pinned); the module tags appear only if ALL of them pass boards.static_asset()
# The CSP of every answer except the graph page (that one gets csp(nonce), which adds script-src 'nonce-..' and connect-src 'self').
CSP_STANDARD = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'"
# CSP of the graph page ONLY: script-src is ONE nonce per answer, NOT 'self'. A nonce is new with each answer, so a script tag that
# graph_page() did not render carries none and is blocked. Besides the nonce the one source 'wasm-unsafe-eval': it allows compiling WebAssembly (the Rust core,
# core/) and nothing else -- string-to-code evaluation stays blocked (measured, tests/test_w3d_csp_wasm.py). No 'unsafe-inline' and no 'unsafe-eval'; data stays same-origin (connect-src 'self');
# everything else as strict as on the other pages (default-src 'none').
NONCE_RE = re.compile(r"[A-Za-z0-9_-]{16,64}", re.ASCII)  # token_urlsafe(16) = 22 chars; goes into a header and an attribute without escaping
CSP_REST = "connect-src 'self'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'"
POINT_ROUTE_RE = re.compile(r"file/([mrtgpa][0-9a-f]{12})")  # a point id of the graph: never a path
WORK_ROUTE_RE = re.compile(r"work/([mrtgpa][0-9a-f]{12})\.json")  # the coding window of one task: a point id again, never a path
CARD_ROUTE_RE = re.compile(r"card/([mrtgpa][0-9a-f]{12})\.json")  # the object card of one plan point: a point id again, never a path
PULSE_ROUTE = "pulse.json"  # the small answer the browser asks every few seconds to see which neurons fire
ASSET_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,60}\.(?:js|css|wasm)")


def new_nonce():
    """A fresh nonce for ONE answer (16 random bytes, base64url). Never reuse it: the page and its CSP header must carry the same one."""
    return secrets.token_urlsafe(16)


def check_nonce(nonce):
    """The nonce itself, or ValueError: it lands in a header and in an attribute, so any other shape is refused."""
    if not isinstance(nonce, str) or not NONCE_RE.fullmatch(nonce):
        raise ValueError("invalid nonce")
    return nonce


def csp(nonce):
    """The Content-Security-Policy of the graph page for this answer's nonce."""
    return "default-src 'none'; script-src 'nonce-%s' 'wasm-unsafe-eval'; %s" % (check_nonce(nonce), CSP_REST)


class Rejection(Exception):
    """A request is refused; `reason` is a FIXED text that is safe to show (never echoes user input)."""

    def __init__(self, reason, status=400):
        super().__init__(reason)
        self.reason = reason
        self.status = status


class TokenError(Exception):
    pass


class DataError(Exception):
    pass


LENGTH_RE = re.compile(r"-?[0-9]+", re.ASCII)  # a Content-Length as written; int() also takes "+5", "1_0", " 5", non-ASCII digits


def body_length(headers, missing=None):
    """The checked Content-Length of a request -- BEFORE a byte of the body is read. The old reading `except ValueError: length = 0` turned "abc",
    a chunked body and a length of 5000 nines (over Python's int() digit limit, a ValueError and NOT the 413 of the cap) into an empty,
    successful request. Now: Transfer-Encoding 411 (400 next to a Content-Length: two framings of one body), several or unreadable lengths 400,
    a negative one or one over MAX_BODY 413 (counted in DIGITS first, so no huge int() is ever built). `missing`: what a missing Content-Length
    means (None = refused with 411)."""
    if headers.get("Transfer-Encoding") is not None:
        raise Rejection("Transfer encoding not supported.", 400 if headers.get("Content-Length") is not None else 411)
    values = headers.get_all("Content-Length") or []
    if not values:
        if missing is None:
            raise Rejection("Length missing.", 411)
        return missing
    if len(values) > 1:
        raise Rejection("Length given more than once.", 400)
    value = values[0].strip()
    if not LENGTH_RE.fullmatch(value):
        raise Rejection("Length not readable.", 400)
    digits = value.lstrip("-").lstrip("0") or "0"
    if value.startswith("-") or len(digits) > len(str(MAX_BODY)) or int(digits) > MAX_BODY:  # PROTECT:body-limit
        raise Rejection("Request too large.", 413)
    return int(digits)


# ---------------------------------------------------------------- binding
def check_address(address):
    """Only loopback may ever be bound; wildcard, LAN, VPN addresses and hostnames are refused."""
    ip = ipaddress.ip_address(address)  # '' / hostnames raise ValueError -> refused as well
    if ip.is_unspecified or not ip.is_loopback:  # PROTECT:bind-check
        raise ValueError("binding to %r is forbidden: loopback (127.0.0.1) only" % address)
    return str(ip)


def allowed_origins(port):
    """Origins that may post the login form: the page's own address, nothing else."""
    return {"http://127.0.0.1:%d" % port, "http://localhost:%d" % port}


class LoopbackServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, app):
        self.app = app
        super().__init__(address, handler)

    def server_bind(self):
        check_address(self.server_address[0])
        socketserver.TCPServer.server_bind(self)  # not HTTPServer's: its getfqdn() can hang
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        """A reader that has left (a double click aborts the first request, a phone loses the net) is no error of ours: the stock handler would
        write a whole traceback for each one. Everything else still gets it."""
        kind = sys.exc_info()[0]
        if kind is not None and issubclass(kind, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)):  # PROTECT:abort-quiet
            return
        super().handle_error(request, client_address)


# ---------------------------------------------------------------- token, session, limits
class Auth:
    def __init__(self, token, clock=time.time):
        if not isinstance(token, str) or len(token) < MIN_TOKEN:
            raise TokenError("token too short (at least %d characters)" % MIN_TOKEN)
        self.token = token.encode()
        self.key = hashlib.sha256(b"gehirn-session-v1\0" + self.token).digest()
        self.clock = clock

    def _sig(self, text):
        return hmac.new(self.key, text.encode(), hashlib.sha256).hexdigest()[:40]

    def token_ok(self, given):
        return hmac.compare_digest(given.encode(), self.token)  # PROTECT:token-compare

    def new_session(self):
        core = "%d.%s" % (int(self.clock()) + SESSION_SECONDS, secrets.token_hex(8))
        return "%s.%s" % (core, self._sig(core))

    def session_ok(self, cookie):
        m = re.fullmatch(r"(\d{9,12})\.([0-9a-f]{16})\.([0-9a-f]{40})", cookie or "")
        if not m:
            return False
        if not hmac.compare_digest(self._sig("%s.%s" % (m.group(1), m.group(2))), m.group(3)):  # PROTECT:session-signature
            return False
        return int(m.group(1)) > self.clock()  # PROTECT:session-expiry


def new_token():
    """A fresh token for one start of the server."""
    return secrets.token_urlsafe(18)


class Limiter:
    def __init__(self, maximum, window, clock=time.monotonic):
        self.maximum, self.window, self.clock = maximum, window, clock
        self.entries = {}
        self.lock = threading.Lock()

    def _fresh(self, key):
        q = self.entries.setdefault(key, deque())
        while q and self.clock() - q[0] > self.window:
            q.popleft()
        return q

    def free(self, key=""):
        with self.lock:
            return len(self._fresh(key)) < self.maximum

    def count(self, key=""):
        with self.lock:
            self._fresh(key).append(self.clock())
            if len(self.entries) > 2000:
                self.entries = {k: q for k, q in self.entries.items() if q}


class SnapshotCache:
    """Cached snapshot. Older than ttl: shown, and refreshed behind the view. Older than 2x ttl (the first view after a pause): fetched NOW, in the
    request -- an old wall must not look fresh. If that fetch fails the old snapshot stays, the page says how old it is, and the next try in the
    request waits one ttl."""

    def __init__(self, builder, ttl=CACHE_TTL, clock=time.monotonic):
        self.builder, self.ttl, self.clock = builder, ttl, clock
        self.snap, self.fetched, self.tried, self.error = None, 0.0, 0.0, None
        self.lock = threading.Lock()

    def _refresh(self):
        self.tried = self.clock()
        try:
            snap = self.builder()
            snap["fetched"] = self.clock()  # travels with the snapshot: the age shown always belongs to the data shown
            self.snap, self.fetched, self.error = snap, snap["fetched"], None
        except Exception as e:  # keep the last good snapshot, show the failure
            self.error = "%s" % type(e).__name__
            print("gehirn: fetching data failed: %s: %s" % (type(e).__name__, e), file=sys.stderr, flush=True)

    def get(self):
        if self.snap is None:
            with self.lock:
                if self.snap is None:
                    self._refresh()
            if self.snap is None:
                raise DataError(self.error or "unknown")
            return self.snap
        age = self.clock() - self.fetched
        if age > 2 * self.ttl and self.clock() - self.tried > self.ttl:  # PROTECT:stale-now
            with self.lock:
                if self.clock() - self.fetched > 2 * self.ttl:  # nobody else fetched it meanwhile
                    self._refresh()
        elif age > self.ttl and self.lock.acquire(blocking=False):
            def run():
                try:
                    self._refresh()
                finally:
                    self.lock.release()
            threading.Thread(target=run, daemon=True).start()
        return self.snap

    def stand(self, snap):
        """(age of this snapshot in minutes, too old to be shown without a note)."""
        age = max(0.0, self.clock() - snap.get("fetched", self.fetched))
        return int(age // 60), age > 2 * self.ttl  # PROTECT:stale-note


# ---------------------------------------------------------------- pages that belong to the server
def login_page(error=None, mode=wall.MODES[0], lang="en"):
    note = '<p class="hinweis">%s</p>' % display_text(translate_msg(lang, error), False) if error else ""
    return wall.page(t(lang, "title.login"), '<h1>gehirn</h1><p class="leise">%s</p>%s'
                     '<form method="post" action="login"><label for="t">%s</label>'
                     '<input id="t" name="token" type="password" autocomplete="current-password" required>'
                     '<button type="submit">%s</button></form>' % (th(lang, "login.intro"), note, th(lang, "login.token"), th(lang, "login.submit")),
                     mode=mode, lang=lang)


def error_page(text, mode=wall.MODES[0], lang="en"):
    return wall.page(t(lang, "title.error"), '<h1>%s</h1><p class="hinweis">%s</p><p><a href="./">%s</a></p>'
                     % (th(lang, "error.h1"), display_text(translate_msg(lang, text), False), th(lang, "error.back")), mode=mode, lang=lang)


def graph_page(snap, data_error, nonce, mode=wall.MODES[0], stand=(0, False), collector_now=None, lang="en"):
    """The graph page. The two scripts are named only when BOTH pass boards.static_asset() (pinned hash); each tag carries its SRI hash AND the
    nonce of this answer (the same one as in csp(nonce) of the header; the handler makes both from one new_nonce())."""
    from . import boards
    check_nonce(nonce)  # refuses a nonce of the wrong shape before it is written into an attribute
    files = [boards.static_asset(n) for n in GRAPH_SCRIPTS]
    js_present = all(files)
    scripts = "".join('<script src="gehirn/%s" integrity="%s" nonce="%s"></script>' % (n, f[1], nonce) for n, f in zip(GRAPH_SCRIPTS, files)) if js_present else ""
    lang_file = boards.static_asset(LANG_SCRIPT)  # a CLASSIC script, first in line: window.gehirnLang exists before gehirn.js and the modules read it
    if js_present and lang_file:  # all or none, like the two graph scripts: a page whose library fails its pin carries no script at all
        scripts = '<script src="gehirn/%s" integrity="%s" nonce="%s"></script>' % (LANG_SCRIPT, lang_file[1], nonce) + scripts
    panel_file = boards.static_asset(PANEL_SCRIPT)  # classic, after the language switch and before gehirn.js, which calls window.gehirnPlanPanel when it exists
    if js_present and panel_file:
        tag = '<script src="gehirn/%s" integrity="%s" nonce="%s"></script>' % (PANEL_SCRIPT, panel_file[1], nonce)
        first_graph_tag = scripts.find('<script src="gehirn/%s"' % GRAPH_SCRIPTS[0])
        scripts = scripts[:first_graph_tag] + tag + scripts[first_graph_tag:]
    modules = [boards.static_asset(n) for n in MODULE_SCRIPTS]
    if MODULE_SCRIPTS and all(modules) and all(boards.static_asset(n) for n in MODULE_DEPS):  # a module or a dependency that fails its pin: no module tag at all
        scripts += "".join('<script type="module" src="gehirn/%s" integrity="%s" nonce="%s"></script>' % (n, f[1], nonce) for n, f in zip(MODULE_SCRIPTS, modules))
    # the graph shows FREE text (plans, task files, boards): a table that may hold a secret is hidden whole
    inner = boards.page_html(snap, display_text_free, partial(wall.duration, lang=lang), wall.wall_row, wall.graph_countdown(snap, stand[0], lang), stand[0],
                             time.time() if collector_now is None else collector_now, js_present, redact_free, lang)
    return wall.page(t(lang, "nav.gehirn"), wall.nav("gehirn", lang) + wall.data_warning(data_error, snap, lang) + wall.stale_note(stand, lang) + inner,
                     wide=True, mode=mode, here="gehirn", css_extra=boards.CSS, scripts=scripts, main_class="gehirn", lang=lang)


# ---------------------------------------------------------------- app + handler
class App:
    """Everything the handler needs. `wall_source()` returns the wall collector's answer, `graph_source()` the graph snapshot; by default both read
    `root` (tests hand in functions)."""

    def __init__(self, root, token, origins, wall_source=None, graph_source=None, topics_path=None, ttl=CACHE_TTL, clock=time.time,
                 mono=time.monotonic, secure_cookie=False):
        self.root = root
        self.origins = set(origins)
        self.auth = Auth(token, clock)
        self.clock = clock
        self.secure_cookie = secure_cookie
        self.topics_path = topics_path if topics_path is not None else (Path(root) / "topics.txt" if root is not None else None)
        self.wall_source = wall_source or self._collect_wall
        self.graph_source = graph_source or self._build_graph
        self.wall = SnapshotCache(lambda: wall.build_snapshot(self.wall_source(), wall.load_topics(self.topics_path)), ttl, mono)
        self.graph = SnapshotCache(self.graph_source, self._graph_ttl(ttl), mono)
        self.login_limit = Limiter(*LOGIN_ATTEMPTS, clock=mono)

    @staticmethod
    def _graph_ttl(ttl):
        try:
            from . import graph
            return getattr(graph, "TTL", ttl)
        except ImportError:
            return ttl

    def _collect_wall(self):
        from . import collect_wall
        return collect_wall.collect(self.root)

    def _build_graph(self):
        from . import collect, graph
        return graph.build(collect.collect(self.root), wall.load_topics(self.topics_path), wall.topic_of)


class _Transcript:
    """The request reader while the header block is parsed: passes every line through and keeps the raw bytes. The parser only calls
    readline(); what it made of a line (two headers from one line with a bare CR) can be told only from the raw bytes."""

    def __init__(self, reader):
        self._reader = reader
        self.raw = bytearray()

    def readline(self, *args):
        line = self._reader.readline(*args)
        self.raw += line
        return line


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    timeout = 15
    # No software name and no version in any answer: the defaults put them into the Server header of every answer, also of Python's stock
    # error pages (400, 414, 431), which are sent BEFORE the gate, to anybody.
    server_version = ""  # PROTECT:server-name
    sys_version = ""
    mode = wall.MODES[0]  # the view of this request: always a name of wall.MODES, never the raw value
    remember_mode = False  # True when the request chose a view by ?mode=: the answer then sets the view cookie
    lang = "en"  # the language of this request: always one of i18n_catalog.LANGS, never the raw value
    remember_lang = False  # True when the request chose a language by ?lang=: the answer then sets the language cookie
    raw_headers = b""  # the raw header block of this request (set in parse_request); b"" for a request without one

    def log_message(self, fmt, *args):  # no access log: nothing from a request (cookie, body, query) is ever logged
        pass

    # -- helpers
    def _cookie_attrs(self):
        return "HttpOnly%s; SameSite=Strict; Path=/" % ("; Secure" if self.server.app.secure_cookie else "")

    def _send(self, status, body, ctype="text/html; charset=utf-8", extra=(), csp_value=CSP_STANDARD):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # same-origin, not no-referrer: by the Fetch standard a POST from a page with no-referrer carries `Origin: null` -- our own login form
        # would then fail the origin check. same-origin keeps the real Origin on our own posts; nothing leaves the origin.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", csp_value)  # PROTECT:csp
        for k, v in extra:
            self.send_header(k, v)
        if self.remember_mode:  # an own cookie with nothing but a name of the fixed list; the session cookie is not touched
            self.send_header("Set-Cookie", "%s=%s; %s; Max-Age=%d" % (MODE_COOKIE, wall.check_mode(self.mode), self._cookie_attrs(), MODE_SECONDS))
        if self.remember_lang:  # likewise: one of two words. NOT HttpOnly -- the browser script of the graph page writes the same cookie on a switch
            self.send_header("Set-Cookie", "%s=%s; SameSite=Strict; Path=/%s; Max-Age=%d" % (
                LANG_COOKIE, check_lang(self.lang) or "en", "; Secure" if self.server.app.secure_cookie else "", LANG_SECONDS))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _redirect(self, target, extra=()):
        self._send(303, "", extra=[("Location", target), *extra])

    def _cookie(self, name=COOKIE_NAME):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return None

    def _choose_mode(self, method):
        """The view of this request: `?mode=` on a GET (then it is also remembered), else the view cookie, else the default.
        Both sources go through the fixed list. It decides nothing but the stylesheet set."""
        if method == "GET":
            values = parse_qs(urlsplit(self.path).query).get("mode")
            if values:
                self.mode, self.remember_mode = wall.check_mode(values[0]), True
                return
        self.mode = wall.check_mode(self._cookie(MODE_COOKIE))

    def _choose_lang(self, method):
        """The language of this request: `?lang=` on a GET (then it is also remembered), else the language cookie, else Accept-Language, else English.
        Every source goes through the fixed list of two names; a foreign value counts as absent, and it is never echoed."""
        if method == "GET":
            chosen = check_lang((parse_qs(urlsplit(self.path).query).get("lang") or [None])[0])
            if chosen:
                self.lang, self.remember_lang = chosen, True
                return
        self.lang = pick_lang(None, self._cookie(LANG_COOKIE), self.headers.get("Accept-Language"))

    def _logged_in(self):
        return self.server.app.auth.session_ok(self._cookie())

    def _read_form(self):
        length = body_length(self.headers)  # framing, form and cap of the length: one door
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
            raise Rejection("Content type not supported.", 415)
        try:
            raw = self.rfile.read(length).decode("utf-8")
            return {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True, max_num_fields=20).items()}
        except (UnicodeDecodeError, ValueError):
            raise Rejection("Form not readable.", 400)

    def parse_request(self):
        """The stock parsing, with the raw header bytes kept for _header_ok."""
        real = self.rfile
        transcript = self.rfile = _Transcript(real)
        try:
            return super().parse_request()
        finally:
            self.rfile = real
            self.raw_headers = bytes(transcript.raw)

    def _header_ok(self):
        """False when the parser could not read the header block to its end, or there is none (HTTP/0.9). A malformed line ENDS the block for
        Python's parser and every header after it is gone -- possibly the Origin header of a browser. So a broken block proves nothing and is
        refused. Also refused: a bare CR (not followed by LF) anywhere in the block: Python 3.11 reads `X-A: a\\rOrigin: x` as TWO clean header
        lines. A real header block has CR only as CRLF."""
        h = self.headers
        if not (hasattr(h, "get_all") and not h.defects and not h.get_payload()):
            return False
        if re.search(rb"\r(?!\n)", self.raw_headers):  # PROTECT:header-bare-cr
            return False
        return True

    # -- dispatch
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def __getattr__(self, name):
        """Every other method (PUT, HEAD, OPTIONS, anything) takes the same way through the gate; without this the base class answers them with
        its stock 501 page before the gate."""
        if name.startswith("do_"):  # PROTECT:all-methods
            return lambda: self._dispatch(name[3:])
        raise AttributeError(name)

    def _path(self):
        return urlsplit(self.path).path

    def _dispatch(self, method):
        try:
            if not self._header_ok():  # PROTECT:header-broken
                return self._send(400, "", ctype="text/plain; charset=utf-8")
            path = self._path()
            self._choose_mode(method)
            self._choose_lang(method)
            if method == "POST" and path == "/login":
                return self._login()
            if not self._logged_in():  # PROTECT:login-required
                return self._send(401, login_page(mode=self.mode, lang=self.lang))  # nothing but the login form: no data, no stand
            if path == "/gehirn" or path.startswith("/gehirn/"):  # behind the lock, like every other view
                if method != "GET":  # the graph only reads: no write path, whatever the method
                    return self._send(405, error_page("This view is read-only.", self.mode, self.lang), extra=[("Allow", "GET")])
                return self._gehirn(path)
            if method not in ("GET", "POST"):  # PROTECT:methods
                return self._send(405, error_page("This method does not exist here.", self.mode, self.lang), extra=[("Allow", "GET, POST")])
            if method == "GET":
                if path == "/":
                    return self._home()
                if path == "/arms":
                    return self._arms()
                if path == "/countdown":
                    return self._countdown()
            return self._send(404, error_page("This page does not exist.", self.mode, self.lang))
        except Rejection as r:
            return self._send(r.status, error_page(r.reason, self.mode, self.lang))
        except DataError as e:
            print("gehirn: %s" % e, file=sys.stderr, flush=True)
            return self._send(503, error_page("The data is not readable right now. Try again later.", self.mode, self.lang))
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except Exception as e:
            print("gehirn: internal error %s: %s" % (type(e).__name__, e), file=sys.stderr, flush=True)
            try:
                self._send(500, error_page("Internal error.", self.mode, self.lang))
            except OSError:
                pass

    def _check_origin(self):
        """The login post only from our own page. Both headers are checked when present; a client without them (curl) is not a browser being
        steered by a foreign page."""
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.app.origins:  # PROTECT:origin
            raise Rejection("Origin not allowed.", 403)
        fetch_site = self.headers.get("Sec-Fetch-Site")
        if fetch_site is not None and fetch_site not in ("same-origin", "none"):  # PROTECT:fetch-site
            raise Rejection("Origin not allowed.", 403)

    def _login(self):
        app = self.server.app
        # before any try is counted -- else a foreign page can post wrong tokens and lock the login for everybody
        self._check_origin()  # PROTECT:origin-login
        ip = self.client_address[0]
        if not app.login_limit.free(ip):  # PROTECT:rate-login
            raise Rejection("Too many failed attempts. Try again later.", 429)
        form = self._read_form()
        if not app.auth.token_ok(form.get("token", "")):
            app.login_limit.count(ip)
            return self._send(401, login_page("Wrong token.", self.mode, self.lang))
        cookie = app.auth.new_session()
        return self._redirect("/", [("Set-Cookie", "%s=%s; %s; Max-Age=%d" % (COOKIE_NAME, cookie, self._cookie_attrs(), SESSION_SECONDS))])  # PROTECT:cookie-flags

    def _home(self):
        app = self.server.app
        snap = app.wall.get()
        return self._send(200, wall.home_page(snap, app.wall.error, self.mode, app.wall.stand(snap), self.lang))

    def _arms(self):
        app = self.server.app
        snap = app.wall.get()
        topic = (parse_qs(urlsplit(self.path).query).get("topic") or [""])[0].strip().lower()
        return self._send(200, wall.arms_page(snap, topic, app.wall.error, self.mode, app.wall.stand(snap), self.lang))

    def _countdown(self):
        app = self.server.app
        snap = app.wall.get()
        return self._send(200, wall.countdown_page(snap, app.wall.error, self.mode, app.wall.stand(snap), lang=self.lang))

    def _gehirn(self, path):
        """/gehirn (page, the only answer with csp(nonce)), /gehirn/data.json, /gehirn/pulse.json, /gehirn/work/<point id>.json,
        /gehirn/card/<point id>.json, /gehirn/file/<point id>, /gehirn/<static file>."""
        from . import boards, graph
        app = self.server.app
        rest = path[len("/gehirn"):].lstrip("/")
        if ASSET_RE.fullmatch(rest):  # before the snapshot: loading the script must not trigger a fetch
            asset = boards.static_asset(rest)
            if asset is None:
                raise Rejection("This file is not served (missing, or the checksum does not match).", 404)
            ctype = "text/javascript; charset=utf-8" if rest.endswith(".js") else "application/wasm" if rest.endswith(".wasm") else "text/css; charset=utf-8"
            return self._send(200, asset[0], ctype=ctype)
        m = POINT_ROUTE_RE.fullmatch(rest)
        w = WORK_ROUTE_RE.fullmatch(rest)
        c = CARD_ROUTE_RE.fullmatch(rest)
        if rest not in ("", "data.json", PULSE_ROUTE) and not m and not w and not c:
            raise Rejection("This page does not exist.", 404)
        snap = app.graph.get()
        stand = app.graph.stand(snap)
        if rest == PULSE_ROUTE or w:  # 3D view: filled by the strands S-B (pulse) and S-C (work); None = not built yet = 404
            if rest == PULSE_ROUTE:
                from . import pulse
                body = pulse.pulse_json(app.root, snap, redact_free, stand[0])
            else:
                from . import activity
                body = activity.work_json(app.root, snap, w.group(1), redact_free)
            if body is None:
                raise Rejection("This data is not available.", 404)
            return self._send(200, body, ctype="application/json; charset=utf-8")
        if c:  # the object card of a plan: an unknown id, a point of another sort and a withheld plan (it has no point) are ONE and the same 404
            from . import card
            body = card.card_json(snap, c.group(1), redact_free)
            if body is None:
                raise Rejection("This data is not available.", 404)
            return self._send(200, body, ctype="application/json; charset=utf-8")
        if rest == "":
            nonce = new_nonce()  # one per answer: the tags and the header below carry this one and no other
            return self._send(200, graph_page(snap, app.graph.error, nonce, self.mode, stand, app.clock(), self.lang), csp_value=csp(nonce))
        if rest == "data.json":
            try:
                body = graph.data_json(snap, redact_free, stand[0])
            except graph.GraphError as e:  # too much data: the "not readable right now" answer, not a download of any size
                raise DataError(str(e)) from None
            return self._send(200, body, ctype="application/json; charset=utf-8")
        content = boards.file_html(snap, m.group(1), display_text_free, self.lang)  # by id from the snapshot; never a path
        if content is None:
            raise Rejection("This point does not exist, or it has no file to read.", 404)
        return self._send(200, wall.page(t(self.lang, "title.file"), content, mode=self.mode, here="gehirn", lang=self.lang))


# ---------------------------------------------------------------- entry point
def serve(root, port=None):
    """Run the server for `root` on 127.0.0.1 in the foreground (port None or 0: a free one). Prints the address and the token ONCE.
    Returns the exit code: 0 after a clean stop, 1 when the folder or the port is not usable."""
    folder = Path(root)
    if not folder.is_dir():
        print("gehirn: root folder not found: %s" % folder, file=sys.stderr)
        return 1
    token = new_token()
    app = App(str(folder), token, set())
    try:
        server = LoopbackServer(("127.0.0.1", port or 0), Handler, app)
    except (OSError, ValueError, OverflowError) as e:  # OverflowError: a port outside 0..65535
        print("gehirn: binding failed: %s" % e, file=sys.stderr)
        return 1
    bound = server.server_address[1]
    app.origins |= allowed_origins(bound)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):  # BEFORE the start line: whoever reads the line may signal at once; a handler set after it
        signal.signal(sig, lambda *_: stop.set())  # leaves a window in which SIGTERM ends the process with -15 instead of the clean stop
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print("gehirn is running on http://127.0.0.1:%d/ (Ctrl-C stops it)\nroot: %s\ntoken (shown only now, enter it on the login page): %s"
          % (bound, folder, token), flush=True)
    stop.wait()
    server.shutdown()
    server.server_close()
    print("gehirn stopped.", flush=True)
    return 0

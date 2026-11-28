# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared fixtures of the server and wall tests.

WHAT: a fake collector (the answer the wall collector would give), an HTTP harness against a REAL LoopbackServer on 127.0.0.1:0, and stand-ins for
      the graph modules while those are not part of the test.
WHY SO: the server runs for real, so a path trick, a header trick or a socket trick is visible on the wire; only the data source is faked.
        Everything here is invented: names, ages, texts.
USAGE:  from tests.support_server import Environment, task
PITFALLS: the stand-ins for `boards` / `graph` patch with create=True: they work whether the module is still an empty skeleton or the real one.
"""
import contextlib
import copy
import http.client
import json
import os
import secrets
import shutil
import socket
import tempfile
import threading
from unittest import mock

from gehirn import server

STAND = "2026-10-03 15:00:00"  # the collector clock of the fixtures


def task(name, line, status_age=None, heartbeat=None, state="running", system="", paused=False):
    """One task entry as the wall collector delivers it, already shaped (no context pieces)."""
    return {"system": system, "zustand": state, "name": name, "titel": "T " + name, "alter_tage": 0.1, "pause": paused, "status": [line],
            "letzte_zeile": line, "status_alter_min": status_age, "lebt_alter_min": heartbeat}


def piece(lines, start_missing=False, end_missing=False):
    return {"zeilen": lines, "anfang_fehlt": start_missing, "ende_fehlt": end_missing}


def countdown_list(*rows, target="2026-10-25 12:00", duration=None):
    """The text of boards/countdown.md for the given (item, task) rows."""
    head = ("Target: %s\n" % target if target else "") + ("Duration: %s\n" % duration if duration else "")
    return head + "\n| Item | Task |\n|---|---|\n" + "".join("| %s | %s |\n" % r for r in rows)


def countdown_part(text):
    return {"pfad": "boards/countdown.md", "mtime": "2026-10-08 08:00", "text": text}


class Environment:
    """A running server with a fake collector. `raw` is what the wall collector answers; it is copied on every fetch."""

    def __init__(self, tasks=None, countdown=None, graph=None, secure_cookie=False, topics=None):
        self.tmp = tempfile.mkdtemp(prefix="gh-test-")
        if topics is not None:
            with open(os.path.join(self.tmp, "topics.txt"), "w", encoding="utf-8") as f:
                f.write(topics)
        self.token = "tok-" + secrets.token_urlsafe(24)
        self.now = [1_790_000_000.0]
        self.raw = {"stand": STAND, "auftraege": list(tasks or []), "countdown": countdown}
        self.graph = graph
        self.fetches = 0
        self.fail = None  # an exception the next fetch raises
        self.app = server.App(self.tmp, self.token, set(), wall_source=self._wall_source, graph_source=self._graph_source,
                              clock=lambda: self.now[0], secure_cookie=secure_cookie)
        self.server = server.LoopbackServer(("127.0.0.1", 0), server.Handler, self.app)
        self.port = self.server.server_address[1]
        self.app.origins |= server.allowed_origins(self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def _wall_source(self):
        self.fetches += 1
        if self.fail is not None:
            raise self.fail
        return copy.deepcopy(self.raw)

    def _graph_source(self):
        if self.fail is not None:
            raise self.fail
        return copy.deepcopy(self.graph)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- tiny HTTP client
    def req(self, method, path, body=None, cookie=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": "127.0.0.1:%d" % self.port}
        if cookie:
            h["Cookie"] = cookie
        if body is not None:
            data = body.encode("utf-8") if isinstance(body, str) else body
            h["Content-Type"] = "application/x-www-form-urlencoded"
            h["Content-Length"] = str(len(data))
        else:
            data = None
        h.update(headers or {})
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read().decode("utf-8", "replace")
        out = (r.status, text, {k.lower(): v for k, v in r.getheaders()})
        c.close()
        return out

    def raw_request(self, data):
        """Raw bytes over a socket (what http.client would never build); returns everything the server sent back."""
        parts = []
        with socket.create_connection(("127.0.0.1", self.port), timeout=60) as s:
            s.sendall(data)
            s.shutdown(socket.SHUT_WR)
            with contextlib.suppress(ConnectionResetError):
                while True:
                    b = s.recv(65536)
                    if not b:
                        break
                    parts.append(b)
        return b"".join(parts)

    def login(self):
        from urllib.parse import urlencode
        status, _t, h = self.req("POST", "/login", urlencode({"token": self.token}))
        assert status == 303, status
        return h["set-cookie"].split(";")[0]


@contextlib.contextmanager
def graph_stand_ins(page_html=None, files=None, file_html=None, data_json=None):
    """Stand-ins for the graph modules, so the server's own routing, headers and escaping are tested without them.
    `files`: {name: (bytes, sri)} served by boards.static_asset."""
    from gehirn import boards, graph
    files = files if files is not None else {"force-graph.min.js": (b"/* lib */", "sha384-AAAA"), "gehirn.js": (b"/* own */", "sha384-BBBB")}
    with contextlib.ExitStack() as stack:
        patch = lambda mod, name, value: stack.enter_context(mock.patch.object(mod, name, value, create=True))  # noqa: E731
        patch(boards, "page_html", page_html or (lambda *a, **k: "<p>graph body</p>"))
        patch(boards, "static_asset", lambda name: files.get(name))
        patch(boards, "file_html", file_html or (lambda snap, pid, display, lang="en": ("<pre>%s</pre>" % display("file of " + pid)) if pid.startswith("p") else None))
        patch(boards, "CSS", ".gh-test{color:red}")
        patch(graph, "data_json", data_json or (lambda snap, redact, minutes: json.dumps({"points": []})))
        patch(graph, "TTL", 600)
        yield

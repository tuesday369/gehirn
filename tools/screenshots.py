# SPDX-License-Identifier: AGPL-3.0-or-later
"""Take the screenshots of docs/img/ from the real demo, with headless Chrome.

WHAT: starts `python3 -m gehirn demo --seed N` as a subprocess (the same command a reader runs), reads the address and the
      token from its output, logs in with the token, opens each page in headless Chrome over the DevTools protocol and saves
      a PNG. Then rewrites every PNG without text chunks (tEXt, iTXt, zTXt, eXIf, tIME), so a picture carries pixels only.
WHY SO: the pictures must come from the demo data and nothing else, so the program drives the public command instead of
        importing internals. Standard library only (a tiny WebSocket client for the DevTools port), like the rest of the repo.
USAGE:  python3 tools/screenshots.py [--out docs/img] [--seed 7] [--width 1440] [--height 900] [--settle 7]
PITFALLS: needs Google Chrome or Chromium on PATH (`--chrome` names another binary). The graph needs a few seconds to settle,
          raise --settle on a slow machine. The pages show ages relative to "now", so rerunning gives the same picture only
          up to the clock. Look at every picture before you commit it: the program cannot know what a viewer should not see.
"""
import argparse
import base64
import http.client
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from urllib.parse import urlencode

REPO = Path(__file__).resolve().parent.parent
PAGES = (  # (file name, route, extra settle seconds)
    ("home.png", "/", 1),
    ("arms.png", "/arms", 1),
    ("countdown.png", "/countdown", 1),
    ("gehirn.png", "/gehirn", None),  # None = the --settle value (the graph moves for a while)
)
DROP_CHUNKS = {b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"}
MAX_HEIGHT = 1800  # a tall page is cut here


class Cdp:
    """A minimal DevTools client: one WebSocket, JSON messages, no extensions."""

    def __init__(self, port):
        deadline = time.time() + 30
        targets = None
        while time.time() < deadline:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                conn.request("GET", "/json")
                targets = json.loads(conn.getresponse().read())
                break
            except OSError:
                time.sleep(0.4)
        if not targets:
            raise RuntimeError("Chrome did not open its DevTools port")
        page = next(t for t in targets if t["type"] == "page")
        path = page["webSocketDebuggerUrl"].split(str(port), 1)[1]
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, port, key)).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.seq = 0

    def _send(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        n = len(data)
        if n < 126:
            head = bytes([0x81, 0x80 | n])
        elif n < 65536:
            head = b"\x81\xfe" + struct.pack(">H", n)
        else:
            head = b"\x81\xff" + struct.pack(">Q", n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("DevTools connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _recv(self):
        parts = b""
        while True:
            b0, b1 = self._exact(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._exact(8))[0]
            parts += self._exact(n)
            if b0 & 0x80:
                return json.loads(parts)

    def call(self, method, **params):
        self.seq += 1
        self._send({"id": self.seq, "method": method, "params": params})
        while True:
            message = self._recv()
            if message.get("id") == self.seq:
                if "error" in message:
                    raise RuntimeError("%s: %s" % (method, message["error"]))
                return message.get("result", {})

    def wait(self, seconds):
        """Let the page run; incoming events are read and dropped."""
        self.sock.settimeout(0.5)
        end = time.time() + seconds
        while time.time() < end:
            try:
                self._recv()
            except (socket.timeout, TimeoutError):
                pass
        self.sock.settimeout(30)


def strip_png(data):
    """The same image without text, EXIF and time chunks. Refuses anything that is not a well-formed PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    out, pos = [data[:8]], 8
    seen_end = False
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos:pos + 12 + length]
        if zlib.crc32(chunk[4:-4]) != struct.unpack(">I", chunk[-4:])[0]:
            raise ValueError("bad chunk checksum")
        if kind not in DROP_CHUNKS:
            out.append(chunk)
        pos += 12 + length
        seen_end = seen_end or kind == b"IEND"
    if not seen_end:
        raise ValueError("no IEND chunk")
    return b"".join(out)


def png_chunks(data):
    """Names of the chunks of a PNG, in order (used by the self test and by the report)."""
    pos, names = 8, []
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        names.append(kind.decode("ascii"))
        pos += 12 + length
    return names


def start_demo(seed):
    proc = subprocess.Popen([sys.executable, "-m", "gehirn", "demo", "--seed", str(seed)], cwd=str(REPO), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    url = token = None
    deadline = time.time() + 30
    while time.time() < deadline and not (url and token):
        line = proc.stdout.readline()
        if not line:
            break
        found = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
        if found:
            url = found.group(0)
            port = int(found.group(1))
        found = re.search(r"enter it on the login page\): (\S+)", line)
        if found:
            token = found.group(1)
    if not (url and token):
        proc.terminate()
        raise RuntimeError("the demo did not print its address and token")
    return proc, port, token


def login(port, token):
    body = urlencode({"token": token}).encode()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request("POST", "/login", body=body, headers={
        "Host": "127.0.0.1:%d" % port, "Content-Type": "application/x-www-form-urlencoded",
        "Content-Length": str(len(body)), "Origin": "http://127.0.0.1:%d" % port})
    response = conn.getresponse()
    response.read()
    cookie = response.getheader("set-cookie")
    if response.status != 303 or not cookie:
        raise RuntimeError("login failed with status %d" % response.status)
    return cookie.split(";")[0].split("=", 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(REPO / "docs" / "img"))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    ap.add_argument("--settle", type=float, default=7.0)
    ap.add_argument("--chrome", default=shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome")
    ap.add_argument("--debug-port", type=int, default=9341)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    profile = tempfile.mkdtemp(prefix="gehirn-shot-")
    demo, port, token = start_demo(args.seed)
    chrome = None
    try:
        name, value = login(port, token)
        chrome = subprocess.Popen([args.chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                                   "--user-data-dir=" + profile, "--remote-debugging-port=%d" % args.debug_port,
                                   "--window-size=%d,%d" % (args.width, args.height), "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp = Cdp(args.debug_port)
        cdp.call("Page.enable")
        cdp.call("Network.enable")
        cdp.call("Emulation.setDeviceMetricsOverride", width=args.width, height=args.height, deviceScaleFactor=1, mobile=False)
        cdp.call("Network.setCookie", name=name, value=value, url="http://127.0.0.1:%d/" % port)
        for file_name, route, settle in PAGES:
            cdp.call("Page.navigate", url="http://127.0.0.1:%d%s" % (port, route))
            cdp.wait(args.settle if settle is None else settle + 1)
            size = cdp.call("Page.getLayoutMetrics")["cssContentSize"]
            height = int(min(max(size["height"], args.height), MAX_HEIGHT))
            shot = cdp.call("Page.captureScreenshot", format="png",
                            clip={"x": 0, "y": 0, "width": args.width, "height": height, "scale": 1}, captureBeyondViewport=True)
            data = strip_png(base64.b64decode(shot["data"]))
            (out / file_name).write_bytes(data)
            print("%s  %dx%d  %d bytes  chunks=%s" % (file_name, args.width, height, len(data), ",".join(sorted(set(png_chunks(data))))))
    finally:
        if chrome is not None:
            chrome.terminate()
        demo.terminate()
        try:
            demo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            demo.kill()
        shutil.rmtree(profile, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

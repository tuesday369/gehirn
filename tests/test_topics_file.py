# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings M-2 and N3 of the T2 review: a hostile or careless `topics.txt` must not take the graph page down or hang a request.

WHAT: (1) a repeated slug, or the reserved slug `other`, in topics.txt gives the first line its topic and is ignored after that; the graph still
  builds and `/gehirn` answers 200; (2) topics.txt is read as a REGULAR file of at most MAX_TOPICS_BYTES: a FIFO does not hang the request, a link
  is not followed, an oversized file is no topics.
WHY SO: the graph makes one point per slug and refuses a second point with the same id; `other` is the catch-all topic the graph adds itself. Before,
  `other: ^x` made `/gehirn` and `/gehirn/data.json` answer 503 until the file was fixed. topics.txt is documented user input.
USAGE: python3 -m unittest tests.test_topics_file
PITFALLS: the FIFO tests run in a thread with a timeout: the failure they look for is a hang.
"""
import http.client
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from gehirn import collect, graph, server, wall
from tests.test_collect_confined import put, release
from tests.test_graph_core import make_root


class TestTopicSlugs(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-topics-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = make_root(self.tmp / "root")

    def topics(self, text):
        path = self.tmp / "topics.txt"
        path.write_text(text, encoding="utf-8")
        return wall.load_topics(str(path))

    def test_twin_distinct_slugs_are_all_kept(self):
        self.assertEqual([sl for sl, _lb, _rx in self.topics("data: ^a\nfarm: ^b\n")], ["data", "farm"])

    def test_a_repeated_slug_keeps_the_first_line(self):
        topics = self.topics("data: ^alder\nfarm: ^zzz\ndata: ^birch\n")
        self.assertEqual([sl for sl, _lb, _rx in topics], ["data", "farm"])
        self.assertEqual(wall.topic_of("alder-x", topics), "data")
        self.assertEqual(wall.topic_of("birch-x", topics), "other")  # the second `data` line is gone, not merged

    def test_the_catch_all_slug_is_reserved(self):
        topics = self.topics("other: ^misc-\ndata: ^a\n")
        self.assertEqual([sl for sl, _lb, _rx in topics], ["data"])
        self.assertEqual(wall.topic_of("misc-x", topics), "other")

    def test_the_graph_builds_with_such_a_file(self):
        for text in ("other: ^misc-\n", "data: ^alder\ndata: ^birch\n", "other: a\nother: b\ndata: c\ndata: d\n"):
            with self.subTest(text=text):
                snap = graph.build(collect.collect(self.root), self.topics(text), wall.topic_of)
                slugs = [p["bereich"] for p in snap["punkte"].values() if p["sorte"] == "t"]
                self.assertEqual(len(slugs), len(set(slugs)))
                self.assertIn("other", slugs)  # the catch-all topic is still there, once

    def test_the_server_answers_200_not_503(self):
        put(self.root / "topics.txt", "other: ^misc-\ndata: ^a\ndata: ^b\n")
        app = server.App(str(self.root), "token-0123456789abcdef", set())
        httpd = server.LoopbackServer(("127.0.0.1", 0), server.Handler, app)
        app.origins |= server.allowed_origins(httpd.server_address[1])
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.request("POST", "/login", "token=token-0123456789abcdef", {"Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        r.read()
        cookie = r.getheader("Set-Cookie").split(";")[0]
        statuses = []
        for path in ("/arms", "/gehirn", "/gehirn/data.json"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", path, headers={"Cookie": cookie})
            resp = c.getresponse()
            resp.read()
            statuses.append(resp.status)
        self.assertEqual(statuses, [200, 200, 200])


class TestTopicsFileKind(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gehirn-topics-kind-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _load(self, path):
        """(result, hung): wall.load_topics in a thread; a hang is the failure this looks for."""
        out = []
        done = threading.Event()

        def run():
            out.append(wall.load_topics(str(path)))
            done.set()

        threading.Thread(target=run, daemon=True).start()
        finished = done.wait(3)
        if not finished:
            release(path)
        return (out[0] if out else None), not finished

    def test_twin_a_regular_file_is_read(self):
        put(self.tmp / "topics.txt", "data: ^a\n")
        self.assertEqual(len(self._load(self.tmp / "topics.txt")[0]), 1)

    def test_a_fifo_does_not_hang_the_request(self):
        os.mkfifo(self.tmp / "topics.txt")
        topics, hung = self._load(self.tmp / "topics.txt")
        self.assertFalse(hung, "load_topics hangs on a FIFO")
        self.assertEqual(topics, [])

    def test_a_link_is_not_followed(self):
        put(self.tmp / "real.txt", "data: ^a\n")
        os.symlink(self.tmp / "real.txt", self.tmp / "topics.txt")
        self.assertEqual(wall.load_topics(str(self.tmp / "topics.txt")), [])

    def test_an_oversized_file_is_no_topics(self):
        line = "data: ^a\n"
        put(self.tmp / "topics.txt", line + "# " + "x" * wall.MAX_TOPICS_BYTES + "\n")
        self.assertEqual(wall.load_topics(str(self.tmp / "topics.txt")), [])
        put(self.tmp / "topics.txt", line + "# " + "x" * (wall.MAX_TOPICS_BYTES // 2) + "\n")  # twin: a big, but allowed, file
        self.assertEqual(len(wall.load_topics(str(self.tmp / "topics.txt"))), 1)


if __name__ == "__main__":
    unittest.main()

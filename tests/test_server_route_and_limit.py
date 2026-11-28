# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings H1 and H2 of the T2 review: the route of a file view is pinned, and the size limit of the browser data is enforced.

WHAT: (1) `/gehirn/file/<id>` accepts exactly the id format of the graph (one sort letter and 12 lower-case hex digits) and nothing else, whatever
  `boards.file_html` would do with it later; (2) `graph.data_json` refuses to produce data of JSON_MAX bytes or more, and the server turns that into
  the "data not readable" answer (503), not into a 500 or a huge download.
WHY SO: (1) a mutation that made the route accept any text stayed green: the second check (`file_html` looks the id up in a dict) hid it. The
  route is a door of its own and is tested as one. (2) `JSON_MAX` said "must stay below this" and only fixtures were compared to it.
USAGE: python3 -m unittest tests.test_server_route_and_limit
PITFALLS: (2) lowers JSON_MAX for the test instead of building a megabyte of data.
"""
import re
import unittest
from unittest import mock

from gehirn import graph, redact, server
from tests.test_graph_core import Fixtur


class TestFileRoute(unittest.TestCase):
    def test_twin_every_point_id_of_the_graph_is_accepted(self):
        for sort in graph.SORTS:
            pid = graph.point_id(sort, "some key")
            self.assertIsNotNone(server.POINT_ROUTE_RE.fullmatch("file/" + pid), pid)

    def test_only_the_id_format_is_accepted(self):
        good = "p0123456789ab"
        for rest in ("file/" + good + "\n", "file/" + good + "/", "file/" + good + "0", "file/" + good[:-1], "file/P0123456789ab",
                     "file/x0123456789ab", "file/p0123456789AB", "file/p0123456789a ", "file/../" + good, "file//" + good, "file/", "file",
                     "file/p0123456789a%2e", "file/" + good + ".md", "xfile/" + good, "files/" + good):
            with self.subTest(rest=rest):
                self.assertIsNone(server.POINT_ROUTE_RE.fullmatch(rest))

    def test_the_format_is_the_one_the_graph_makes(self):
        self.assertRegex(graph.point_id("p", "k"), re.compile(r"[mrtgpa][0-9a-f]{12}"))


class TestJsonLimit(Fixtur):
    def test_twin_the_data_is_below_the_limit(self):
        self.assertLess(len(graph.data_json(self.snap, redact.redact)), graph.JSON_MAX)

    def test_data_at_or_over_the_limit_is_refused(self):
        size = len(graph.data_json(self.snap, redact.redact))
        with mock.patch.object(graph, "JSON_MAX", size):  # exactly the size: "below this" is violated
            with self.assertRaises(graph.GraphError):
                graph.data_json(self.snap, redact.redact)
        with mock.patch.object(graph, "JSON_MAX", size + 1):  # one byte of room: fine
            self.assertEqual(len(graph.data_json(self.snap, redact.redact)), size)

    def test_the_server_answers_503_for_too_much_data(self):
        from tests.support_server import Environment
        env = Environment(graph=self.snap)
        self.addCleanup(env.close)
        cookie = env.login()
        status, _text, _h = env.req("GET", "/gehirn/data.json", cookie=cookie)
        self.assertEqual(status, 200)  # twin
        with mock.patch.object(graph, "JSON_MAX", 100):
            status, text, _h = env.req("GET", "/gehirn/data.json", cookie=cookie)
        self.assertEqual(status, 503)
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()

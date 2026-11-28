# SPDX-License-Identifier: AGPL-3.0-or-later
"""Escaping on every page, and the inline markup that is allowed only after the escape.

WHAT: foreign text -- a STATUS line, a task name, a countdown label -- never reaches a page as markup. The same text MUST be there as escaped text
      (otherwise "no script tag on the page" would also pass on an empty page).
WHY SO: `display_text` is the ONLY door from foreign text to HTML: redact, escape, then fixed inline tags (`**bold**`, `code`) over the escaped text.
USAGE:  python3 -m unittest tests.test_redact_page -v
PITFALLS: the markup in the fixtures is invented and harmless; nothing here is executed by a browser.
"""
import re
import unittest

from gehirn.redact import display_text, redact
from tests.support_server import Environment, countdown_list, countdown_part, task


class TestEscape(unittest.TestCase):
    def test_escape_ueberall(self):
        tasks = [task("xss-build", "- 03.10. 15:00: <script>alert('status')</script> green 22/22", 12, 4),
                 task("<b>bold</b>-build", "- <iframe src=//evil></iframe> end", 3, 3)]
        tasks[0]["titel"] = "<img src=x onerror=alert(1)>"
        env = Environment(tasks, countdown=countdown_part(countdown_list(("<script>alert('item')</script>", "xss-build"), duration="<b>bold</b> hours")))
        self.addCleanup(env.close)
        cookie = env.login()
        seen_status = seen_item = False
        for path in ("/", "/arms", "/countdown"):
            _s, text, _h = env.req("GET", path, cookie=cookie)
            low = text.lower()
            for tag in ("<script", "<img", "<iframe", "<b>bold"):
                self.assertNotIn(tag, low, (path, tag))
            seen_status |= "&lt;script&gt;alert(&#x27;status&#x27;)" in text
            seen_item |= "&lt;script&gt;alert(&#x27;item&#x27;)" in text
        # twin: the escaped text MUST be there (otherwise the loop above would also pass on an empty page)
        self.assertTrue(seen_status and seen_item, (seen_status, seen_item))

    def test_inline_format_nur_nach_escape(self):
        self.assertEqual(display_text("**<i>x</i>** and `a<b`"), "<b>&lt;i&gt;x&lt;/i&gt;</b> and <code>a&lt;b</code>")


class TestRedactionOnPages(unittest.TestCase):
    """Extra tests (not in the manifest): the deny list reaches the pages. `display_text` is the ONLY layer for the name of a task and for its system
    on the wall, so a mutant that drops the redaction there is invisible to every test that only looks at `redact` or at escaping."""

    def test_family_words_and_secrets_are_hidden(self):
        r = redact
        self.assertNotRegex(r("for the daughter"), r"(?i)daughter")
        self.assertNotRegex(r("location Main Street, coordinates 53.5511, 9.9937"), r"(?i)location|9\.9937|coordinates")
        self.assertNotIn("hunter2xyz", r("Password=hunter2xyz"))
        self.assertNotIn("abcdef1234567890", r("Token: abcdef1234567890"))
        self.assertNotIn("max@example.org", r("max@example.org"))
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz", r("key sk-abcdefghijklmnopqrstuvwxyz"))
        self.assertEqual(r("/ho" "me/somebody/x"), "~" "/x")
        self.assertNotIn("AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", r("AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"))
        # twin: harmless lines pass UNCHANGED (a filter that blanks everything would pass all of the above)
        for ok in ("Merge yes, 22/22, SHA e9f78b4, build/gamma-branch", "wall-sketch.md", "2026-10-03 15:09 started",
                   "SHA-256 77962a12deadbeef77962a12deadbeef77962a12deadbeef77962a12deadbeef"):
            self.assertEqual(r(ok), ok)

    def test_no_family_or_location_word_on_any_page(self):
        tasks = [task("daughter-location-build", "- 03.10. 15:00: wife at the location Main Street, Password: hunter2xyz", 5, 3, system="family-sys"),
                 task("plain-build", "- builds", 5, 3)]
        tasks[0]["titel"] = "Location of the daughter"
        text = countdown_list(("Daughter pickup", "plain-build"), duration="Daughter pickup, token: abcdef1234567890")
        env = Environment(tasks, countdown=countdown_part(text))
        self.addCleanup(env.close)
        cookie = env.login()
        forbidden = re.compile(r"(?i)daughter|location|wife|family|hunter2xyz|abcdef1234567890")  # no \b: compounds count
        seen = {}
        for path in ("/", "/arms", "/countdown"):
            page = re.sub(r"<style>.*?</style>", "", env.req("GET", path, cookie=cookie)[1], flags=re.S)  # the stylesheet says font-family
            hit = forbidden.search(page)
            self.assertIsNone(hit, (path, hit and page[max(0, hit.start() - 60):hit.end() + 60]))
            seen[path] = page
        # twin: the placeholder MUST stand where the words were (otherwise the loop above would also pass on pages that show nothing)
        self.assertIn("[private]", seen["/arms"])
        self.assertIn("[redacted]", seen["/arms"])
        self.assertIn("[private]", seen["/countdown"])


if __name__ == "__main__":
    unittest.main()

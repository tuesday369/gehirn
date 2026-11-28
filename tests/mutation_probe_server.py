# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mutation probe of redact.py, wall.py and server.py: break the code in a throw-away copy, one defect at a time; the tests must turn red.

WHAT: for each mutant it copies the package and the tests of these three modules into a temporary folder, applies ONE text replacement, and runs the
      tests there. A mutant is "red" when at least one test fails. The four REQUIRED mutants are the safety properties that must never regress:
      redaction off, binding to 0.0.0.0, a fixed nonce, cutting before redacting. The EXTRA mutants cover the other protections of the three modules.
WHY SO: a test that was never red proves nothing (an empty check would pass too). Each replacement is counted BEFORE (it must hit the source
        exactly as often as the mutant says) and AFTER (the old text must be gone): a mutant whose replacement hits 0 places changes nothing and is
        reported as "NO EFFECT", never as red. The unmutated copy is run first and must be green, or the table means nothing.
USAGE:  python3 tests/mutation_probe_server.py [--required-only] [--all-failures]
        (exit 0 only if the baseline is green and every mutant is red; --all-failures runs every mutant to the end instead of stopping at the
        first failure and reports how many of the tests turned red under at least one mutant, and which never did)
PITFALLS: the tests that measure time (linear patterns) can fail under heavy machine load; a red baseline then says so and the probe stops.
          The run takes a few minutes: every mutant runs the test files of the three modules until the first failure.
"""
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULES = ("redact.py", "wall.py", "server.py")
TEST_GLOBS = ("test_redact_*.py", "test_wall_*.py", "test_server_*.py")

# (name, required, file, old text, new text, number of places the old text must hit)
MUTANTS = [
    ("redaction off", True, "redact.py", "        text = rx.sub(replacement, text)\n    return text", "        pass\n    return text", 1),
    ("binding 0.0.0.0", True, "server.py", "    if ip.is_unspecified or not ip.is_loopback:  # PROTECT:bind-check", "    if False:  # PROTECT:bind-check", 1),
    ("binding 0.0.0.0 (socket)", True, "server.py", 'LoopbackServer(("127.0.0.1", port or 0), Handler, app)', 'LoopbackServer(("0.0.0.0", port or 0), Handler, app)', 1),
    ("fixed nonce", True, "server.py", "    return secrets.token_urlsafe(16)\n\n\ndef check_nonce", '    return "AAAAAAAAAAAAAAAAAAAAAA"\n\n\ndef check_nonce', 1),
    ("cut before redacting", True, "redact.py",
     "    red = redact(raw)\n    if len(red) <= n:\n        return red\n    return red[:max(0, n - len(mark))] + mark",
     "    if len(raw) > n:\n        return redact(raw[:max(0, n - len(mark))]) + mark\n    return redact(raw)", 1),
    # ---- extra: the other protections
    ("display_text without redaction", False, "redact.py", "    t = redact(str(text))  # PROTECT:redact", "    t = str(text)  # PROTECT:redact", 1),
    ("display_text without escaping", False, "redact.py", "    t = html.escape(t, quote=True)  # PROTECT:escape", "    pass  # PROTECT:escape", 1),
    ("wall line cuts before redacting", False, "wall.py", "    return redact_then_truncate(t, maxlen, \"…\")", "    return redact_then_truncate(t[:maxlen], maxlen, \"…\")", 1),
    ("quotes stay on the wall", False, "wall.py", "    t = cut_quotes(text)  # PROTECT:wall-quotes", "    t = text  # PROTECT:wall-quotes", 1),
    ("lamp never red", False, "wall.py", "    if age > LAMP_RED_MIN:  # PROTECT:lamp-red", "    if False:  # PROTECT:lamp-red", 1),
    ("lamp never yellow", False, "wall.py", "    if age > LAMP_YELLOW_MIN:  # PROTECT:lamp-yellow", "    if False:  # PROTECT:lamp-yellow", 1),
    ("snapshot age not added to the lamp", False, "wall.py", "[(a + offset_min, q) for a, q in", "[(a, q) for a, q in", 1),
    ("done task can be green", False, "wall.py", '    if p.get("state") == "done":', '    if False:', 1),
    ("future ALIVE counts", False, "wall.py", "    if heartbeat_age_min < 0:  # a stamp from the future must not light the item", "    if False:  # a stamp from the future must not light the item", 1),
    ("session signature not checked", False, "server.py", "        if not hmac.compare_digest(self._sig(\"%s.%s\" % (m.group(1), m.group(2))), m.group(3)):  # PROTECT:session-signature",
     "        if False:  # PROTECT:session-signature", 1),
    ("session never expires", False, "server.py", "        return int(m.group(1)) > self.clock()  # PROTECT:session-expiry", "        return True  # PROTECT:session-expiry", 1),
    ("origin not checked", False, "server.py", "        if origin is not None and origin not in self.server.app.origins:  # PROTECT:origin", "        if False:  # PROTECT:origin", 1),
    ("no login rate limit", False, "server.py", "        if not app.login_limit.free(ip):  # PROTECT:rate-login", "        if False:  # PROTECT:rate-login", 1),
    ("body size not limited", False, "server.py", "int(digits) > MAX_BODY:  # PROTECT:body-limit", "int(digits) > MAX_BODY * 10 ** 9:  # PROTECT:body-limit", 1),
    ("bare CR accepted", False, "server.py", "        if re.search(rb\"\\r(?!\\n)\", self.raw_headers):  # PROTECT:header-bare-cr", "        if False:  # PROTECT:header-bare-cr", 1),
    ("server name shown", False, "server.py", "    server_version = \"\"  # PROTECT:server-name", "    server_version = \"gehirn/0.1\"  # PROTECT:server-name", 1),
    ("login not required", False, "server.py", "            if not self._logged_in():  # PROTECT:login-required", "            if False:  # PROTECT:login-required", 1),
    ("any method accepted without the gate", False, "server.py", "        if name.startswith(\"do_\"):  # PROTECT:all-methods", "        if False:  # PROTECT:all-methods", 1),
    ("token compared with ==", False, "server.py", "        return hmac.compare_digest(given.encode(), self.token)  # PROTECT:token-compare", "        return given.encode() == self.token  # PROTECT:token-compare", 1),
    ("strict CSP dropped", False, "server.py", "CSP_STANDARD = \"default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'\"",
     "CSP_STANDARD = \"default-src *; style-src 'unsafe-inline'; form-action 'self'; base-uri 'self'; frame-ancestors 'none'\"", 1),
    ("session cookie without HttpOnly", False, "server.py", "        return \"HttpOnly%s; SameSite=Strict; Path=/\" % (", "        return \"X%s; SameSite=Strict; Path=/\" % (", 1),
    ("freshness threshold off by one", False, "wall.py", "    if age > COUNT_FRESH_MIN:", "    if age >= COUNT_FRESH_MIN:", 1),
    ("task state rank ignored", False, "wall.py", "        return (STATE_RANK.get(a.get(\"zustand\"), 3), 0 if valid else 1,", "        return (0, 0 if valid else 1,", 1),
    ("zone ignored in the countdown", False, "wall.py", "        if zone:\n            tz = ZoneInfo(zone)", "        if False:\n            tz = ZoneInfo(zone)", 1),
    ("plain time difference", False, "wall.py", "            delta = t.astimezone(timezone.utc) - now.astimezone(timezone.utc)  # a naive datetime is read in the zone of this machine",
     "            delta = t - now  # a naive datetime is read in the zone of this machine", 1),
    ("target year not checked", False, "wall.py", "            if not COUNT_YEARS[0] <= real.year <= COUNT_YEARS[1]:", "            if False:", 1),
    ("last target line wins", False, "wall.py", "            if target is None:\n                target = ", "            if True:\n                target = ", 1),
    ("cut countdown list accepted", False, "wall.py", "    if q.get(\"gekuerzt\"):", "    if False:", 1),
    ("cell count mismatch not hidden", False, "wall.py", "    if zg is None or len(zg) != len(zr):", "    if zg is None:", 1),
    ("blocked state never found", False, "wall.py", "    (\"blocked\", r\"blocked\"),", "    (\"blocked\", r\"zzzz\"),", 1),
    ("view mode taken from anywhere", False, "wall.py", "    return value if value in MODES else MODES[0]  # PROTECT:mode-list", "    return value if value else MODES[0]  # PROTECT:mode-list", 1),
    ("cache failure not caught", False, "server.py", "        except Exception as e:  # keep the last good snapshot, show the failure", "        except KeyError as e:  # keep the last good snapshot, show the failure", 1),
    ("stale snapshot not refetched in the request", False, "server.py", "        if age > 2 * self.ttl and self.clock() - self.tried > self.ttl:  # PROTECT:stale-now", "        if False:  # PROTECT:stale-now", 1),
    ("stale note never shown", False, "server.py", "        return int(age // 60), age > 2 * self.ttl  # PROTECT:stale-note", "        return int(age // 60), False  # PROTECT:stale-note", 1),
    ("fetch-site not checked", False, "server.py", "        if fetch_site is not None and fetch_site not in (\"same-origin\", \"none\"):  # PROTECT:fetch-site", "        if False:  # PROTECT:fetch-site", 1),
    ("session cookie SameSite dropped", False, "server.py", "SameSite=Strict; Path=/\" % (", "SameSite=Lax; Path=/\" % (", 1),
    ("graph routes accept writes", False, "server.py", "                if method != \"GET\":  # the graph only reads: no write path, whatever the method", "                if False:  # the graph only reads: no write path, whatever the method", 1),
    ("quadratic key rule", False, "redact.py", "(?<![A-Za-z0-9_\\-])(?=[A-Za-z0-9_\\-]*[A-Z])(?=[A-Za-z0-9_\\-]*[a-z])", "(?<![A-Za-z0-9])(?=[A-Za-z0-9_\\-]*[A-Z])(?=[A-Za-z0-9_\\-]*[a-z])", 1),
    ("marker chain not eaten", False, "redact.py", "(\\s*[:=][\\s:=|]*+)((?:(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])\\s*[:=][\\s:=|]*+)*)", "(\\s*[:=][\\s:=|]*+)((?:(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])\\s*[:=][\\s:=|]*+){0})", 1),
    ("free text keeps labelled tables", False, "redact.py", "        if open_label or before or (start_missing and first) or _LABEL.search(block):  # PROTECT:block",
     "        if False:  # PROTECT:block", 1),
    # ---- T5 fix round (findings A1, A2, A3 of the security review)
    ("control characters kept", False, "redact.py", "\\u000e-\\u001f", "", 1),
    ("tag characters kept", False, "redact.py", "\\U000e0020-\\U000e007f", "", 1),
    ("phone number with a no-break space kept", False, "redact.py", "\\d \\t\\u00a0\\u1680\\u2000", "\\d \\t\\u1680\\u2000", 1),
    ("phone number with a tab or ogham space kept", False, "redact.py", "\\d \\t\\u00a0\\u1680\\u2000", "\\d \\u00a0\\u2000", 1),
    ("phone number may swallow a line break", False, "redact.py", "[\\d \\t\\u00a0\\u1680\\u2000-\\u200a\\u202f\\u205f\\u3000()/\\-]{7,}", "[\\d\\s()/\\-]{7,}", 1),
    ("position rule quadratic again", False, "redact.py", "(?:[^\\S ]*[ ]|\\s*[,;/])\\s*[-+]?", "\\s*[,;/ ]\\s*[-+]?", 1),
    ("topic pattern check off", False, "wall.py", "    n = len(pattern)\n    if not 0 < n <= TOPIC_PATTERN_MAX:", "    return True\n    n = len(pattern)\n    if not 0 < n <= TOPIC_PATTERN_MAX:", 1),
    ("topic pattern: group and quantifier together", False, "wall.py", "            if groups > TOPIC_GROUPS_MAX or quantifiers:", "            if groups > TOPIC_GROUPS_MAX:", 1),
    ("topic pattern: quantifier after a group", False, "wall.py", "            if quantifiers > TOPIC_QUANTIFIERS_MAX or unbounded > 1 or groups:", "            if quantifiers > TOPIC_QUANTIFIERS_MAX or unbounded > 1:", 1),
    ("topic pattern: two quantifiers", False, "wall.py", "TOPIC_QUANTIFIERS_MAX = 1 ", "TOPIC_QUANTIFIERS_MAX = 2 ", 1),
    ("topic pattern: alternatives not limited", False, "wall.py", "            if bars > TOPIC_ALTERNATIVES_MAX:", "            if False:", 1),
    ("topic pattern: ten times longer", False, "wall.py", "TOPIC_PATTERN_MAX = 100 ", "TOPIC_PATTERN_MAX = 1000 ", 1),
    ("topic budget never used up", False, "wall.py", "            if topics.spent > topics.budget_s:", "            if False:", 1),
    ("topic budget checked once per name, not after each trial", False, "wall.py", "            if topics.spent > topics.budget_s:",
     "            if topics.spent > topics.budget_s and slug == topics[0][0]:", 1),
    ("topic budget counts the time outside the pattern calls", False, "wall.py", "            start = _clock()", "            start = 0.0", 1),
    ("topic answers not remembered", False, "wall.py", "    if metered and name in topics.answers:", "    if False:", 1),
    ("topic names not cut", False, "wall.py", "rx.search(name[:TOPIC_NAME_MAX])", "rx.search(name)", 1),
    ("quote rule quadratic again", False, "wall.py", "end = -1 if opener in lost else text.find(", "end = text.find(", 1),
]


def test_files(tree):
    names = []
    for pattern in TEST_GLOBS:
        names += sorted(p.stem for p in (tree / "tests").glob(pattern))
    return ["tests.%s" % n for n in names]


def make_copy(dest):
    shutil.copytree(ROOT / "gehirn", dest / "gehirn", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "tests", dest / "tests", ignore=shutil.ignore_patterns("__pycache__"))


def run_tests(tree, failfast=True, timeout=1800):
    args = ["-f"] if failfast else []
    r = subprocess.run([sys.executable, "-m", "unittest", *args, *test_files(tree)], cwd=tree, capture_output=True, text=True, timeout=timeout,
                       env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(tree)})
    return r.returncode, r.stderr


def failed_ids(stderr):
    """ids ("tests.module.Class.method") of the failed and errored tests in the output of a run."""
    ids = set()
    for line in stderr.splitlines():
        if line.startswith(("FAIL:", "ERROR:")) and "(" in line:
            ids.add(line.split("(", 1)[1].rstrip(")").strip())
    return ids


def all_test_ids(tree):
    code = ("import sys, unittest\n"
            "def flat(s):\n"
            "    for t in s:\n"
            "        yield from flat(t) if isinstance(t, unittest.TestSuite) else [t]\n"
            "for t in flat(unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:])):\n"
            "    print(t.id())\n")
    r = subprocess.run([sys.executable, "-c", code, *test_files(tree)], cwd=tree, capture_output=True, text=True, timeout=300,
                       env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(tree)})
    return set(r.stdout.split())


def first_failure(stderr):
    for line in stderr.splitlines():
        if line.startswith(("FAIL:", "ERROR:")):
            return line.split(" (", 1)[0]
    return ""


def main(argv):
    required_only = "--required-only" in argv
    everything = "--all-failures" in argv
    results, red_ids = [], set()
    with tempfile.TemporaryDirectory(prefix="gh-mut-") as tmp:
        base = Path(tmp) / "base"
        base.mkdir()
        make_copy(base)
        code, err = run_tests(base)
        print("unmutated copy: %s" % ("green" if code == 0 else "RED -- the table below means nothing"))
        if code != 0:
            print(err[-2000:])
            return 2
        for name, required, filename, old, new, expected in MUTANTS:
            if required_only and not required:
                continue
            tree = Path(tmp) / "m"
            shutil.rmtree(tree, ignore_errors=True)
            tree.mkdir()
            make_copy(tree)
            path = tree / "gehirn" / filename
            text = path.read_text(encoding="utf-8")
            before = text.count(old)
            mutated = text.replace(old, new)
            after = mutated.count(old) if old not in new else 0
            path.write_text(mutated, encoding="utf-8")
            t0 = time.time()
            if before != expected or mutated == text:
                status, detail = "NO EFFECT", ""
            else:
                code, err = run_tests(tree, failfast=not everything)
                ids = failed_ids(err)
                red_ids |= ids
                status, detail = ("red", ("%d tests red, first: %s" % (len(ids), first_failure(err))) if everything else first_failure(err)) if code != 0 else ("STILL GREEN", "")
            results.append((name, required, status))
            print("%-40s %-9s hits before %d / after %d  %5.1f s  %s" % (name + (" *" if required else ""), status, before, after, time.time() - t0, detail))
    red = sum(1 for _n, _r, s in results if s == "red")
    req = [(n, s) for n, r, s in results if r]
    print("required mutants red: %d of %d | all mutants red: %d of %d" % (sum(1 for _n, s in req if s == "red"), len(req), red, len(results)))
    if everything:
        every = all_test_ids(ROOT)
        print("tests that turned red under at least one mutant: %d of %d" % (len(every & red_ids), len(every)))
        for name in sorted(every - red_ids):
            print("  never red: %s" % name)
    return 0 if red == len(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

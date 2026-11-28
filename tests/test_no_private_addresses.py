# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding B1 of the T5 security review: no file of the repository names an address of the VPN range (a mesh VPN).

WHAT: every text file below the repository root is read; every IPv4 and IPv6 literal in it is parsed and compared with the two ranges a
  mesh VPN hands out (its IPv6 unique-local /48 and the carrier-grade NAT /10 block). None may occur. The failure message
  names file and line only, never the address: a failing run must not copy the leak into a log.
WHY SO: a test that lists "forbidden bind addresses" had a real address of a peer device in it (it came with the first copy of an older
  test). The range check also catches a made-up address that merely looks like a device of the network. The ranges are written in pieces so
  that this file does not trigger its own scan; the self-check below plants one address of each family and must see it.
USAGE: python3 -m unittest tests.test_no_private_addresses
PITFALLS: an address in a documentation range (RFC 5737 / RFC 3849: 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32) is fine and
  is what a test should use. Binary files (pictures) are skipped; a file that is not valid UTF-8 text is reported, never silently skipped.
"""
import ipaddress
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__"}
SKIP_SUFFIXES = {".png", ".pyc"}
# written in pieces: this file is scanned too
VPN_RANGES = (ipaddress.ip_network("fd7a:115c:" "a1e0::/48"), ipaddress.ip_network("100." "64.0.0/10"))
IPV4_RE = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.]*\d)")
IPV6_RUN_RE = re.compile(r"[0-9A-Fa-f:](?:[0-9A-Fa-f:.]*[0-9A-Fa-f:])?")  # a maximal run of address characters (an embedded IPv4 keeps its dots)
IPV6_MAX_TOKENS = 9  # `1:2:3:4:5:6:7::` is the longest form: seven groups and two empty tokens around `::`
IPV4_HEAD_RE = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")  # an embedded IPv4 literal at the start of the last token
HEXTET_RE = re.compile(r"[0-9A-Fa-f]{0,4}")  # one group of an IPv6 literal (empty beside a `::`)


def in_vpn_range(literal):
    try:
        ip = ipaddress.ip_address(literal)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in net for net in VPN_RANGES if net.version == ip.version)


def ipv4_in_vpn_range(literal):
    """Decimal reading of four groups, leading zeros allowed (`ipaddress` refuses them). The octal reading of a group with a leading zero is at
    most 63, so it can never put the second group into 64..127: it needs no second look."""
    parts = literal.split(".")
    if len(parts) != 4 or any(not 0 <= int(p) <= 255 for p in parts):
        return False
    return in_vpn_range(".".join(str(int(p)) for p in parts))


def ipv6_candidates(run):
    """Every stretch of a run of address characters that could be an address: whole colon-separated tokens, 3 to 9 of them. The run of the text
    around an address may carry more than the address (`<address>:` in a log line, `node:<address>` where `node` ends in hex letters), so the
    run as a whole does not parse; some stretch of it does. A dot is no part of a group, so a run may also hold the end of an ordinary word at
    either end of the stretch (`<address>.Done`, `see.<address>`; the dot is allowed inside a run only for an embedded IPv4): the first token is
    also tried from behind its last dot, the last token also up to its first dot and, if it starts with an IPv4 literal, as that literal alone.
    Only stretches that can be an address at all are yielded (middle tokens of 0 to 4 hex digits, the ends too, or an IPv4 literal at the end):
    the others cannot parse, and a long line of dotted words must stay cheap. (T5N finding N3; T5N-delta finding B2.)"""
    tokens = re.sub(":{4,}", ":::", run).split(":")  # an address holds at most two colons in a row: more are only separators
    firsts, lasts, bad = [], [], [0]  # forms of a token at the start / at the end of a stretch; bad[i] = tokens before i that are no group
    for t in tokens:
        starts, ends = [t], [t]
        if "." in t:
            starts.append(t.rpartition(".")[2])
            ends.append(t.partition(".")[0])
            m = IPV4_HEAD_RE.match(t)
            if m:
                ends.append(m.group())
        firsts.append([f for f in starts if HEXTET_RE.fullmatch(f)])
        lasts.append([f for f in ends if HEXTET_RE.fullmatch(f) or IPV4_HEAD_RE.fullmatch(f)])
        bad.append(bad[-1] + (not HEXTET_RE.fullmatch(t)))
    for start in range(len(tokens)):
        if not firsts[start]:
            continue
        for end in range(start + 3, min(len(tokens), start + IPV6_MAX_TOKENS) + 1):
            if bad[end - 1] - bad[start + 1]:  # a middle token that is no group: this stretch cannot be an address
                break  # nor can any longer one
            middle = tokens[start + 1:end - 1]
            for first in firsts[start]:
                for last in lasts[end - 1]:
                    yield ":".join([first, *middle, last])


def line_in_vpn_range(line):
    if any(ipv4_in_vpn_range(m.group()) for m in IPV4_RE.finditer(line)):
        return True
    return any(in_vpn_range(c) for m in IPV6_RUN_RE.finditer(line) if m.group().count(":") >= 2 for c in ipv6_candidates(m.group()))


def vpn_hits(text):
    """Line numbers (1-based) of `text` that hold a literal inside one of the VPN ranges."""
    return [nr for nr, line in enumerate(text.splitlines(), 1) if line_in_vpn_range(line)]


def repository_files():
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        if path.is_file() and not (set(rel.parts) & SKIP_DIRS) and path.suffix not in SKIP_SUFFIXES and rel.parts[0] != ".plan-aktiv":
            yield path


class TestNoVpnAddresses(unittest.TestCase):
    def test_self_check_the_scan_sees_a_planted_address_of_each_family(self):
        for planted in ("fd7a:115c:" "a1e0::1", "fd7a:115c:" "a1e0:ab12:cd34:ef56:7890:1234", "100." "64.0.1", "100." "127.255.254", "::ffff:100." "100.100.100"):
            with self.subTest(kind=len(planted)):
                self.assertEqual(vpn_hits("ok line\nbind to %s now\n" % planted), [2])

    def test_self_check_twins_documentation_and_loopback_addresses_are_fine(self):
        for fine in ("2001:db8::1", "192.0.2.50", "198.51.100.7", "203.0.113.9", "127.0.0.1", "::1", "::", "10:30:15", "1.2.3", "100." "63.255.255.255",
                     "100." "128.0.0.1", "fd7a:115c:" "a1e1::1", "version 3.14.4.1"):
            with self.subTest(text=fine):
                self.assertEqual(vpn_hits("x %s y" % fine), [], fine)

    def test_self_check_spellings_of_the_t5n_review_n3(self):
        """An address with a colon behind it (log form `<address>: refused`), a word that ends in a hex letter in front of it (`node:<address>`)
        and an IPv4 literal with leading zeros were not seen. Invented values inside the ranges; the failure message never shows one."""
        planted = (
            "peer fd7a:115c:" "a1e0::2: refused",
            "peer fd7a:115c:" "a1e0:0:0:0:0:7: refused",
            "connect [fd7a:115c:" "a1e0::9]: timeout",
            "node:fd7a:115c:" "a1e0::5",
            "bad:fd7a:115c:" "a1e0:0:0:0:0:5:",
            "fd7a:115c:" "a1e0::2:8080",
            "peer 100." "064.0.1: refused",
            "peer 100." "064.000.001",
            "100." "100.100.001",
            "bind 100." "127.255.254:80",
            "::ffff:100." "101.102.103:",
        )
        for text in planted:
            with self.subTest(length=len(text)):
                self.assertEqual(vpn_hits("ok line\n%s\n" % text), [2])

    def test_self_check_twins_of_the_t5n_spellings_outside_the_ranges(self):
        for fine in ("peer fd7a:115c:" "a1e1::2: refused", "node:2001:db8::1", "100." "063.0.1", "100." "128.000.001", "peer 192.000.002.050", "a:b: c", "1:2:3:4:5:6:7:8:9:10:11:12",
                     "bad:cafe: x", "08:30: standup", "::::::"):
            with self.subTest(text=fine):
                self.assertEqual(vpn_hits("x %s y" % fine), [], fine)

    def test_self_check_spellings_of_the_t5n_delta_b2(self):
        """An address directly followed by a dot and a hex letter (`<address>.Done`, `<address>.e`) or preceded by the end of a word and a dot
        (`see.<address>`) was not seen: the stretch ended in a token such as `2.D`. Invented values inside the ranges."""
        planted = (
            "peer fd7a:115c:" "a1e0::2.Done",
            "peer fd7a:115c:" "a1e0::2.e",
            "peer fd7a:115c:" "a1e0::2.Done.",
            "peer fd7a:115c:" "a1e0:0:0:0:0:7.Done",
            "see.fd7a:115c:" "a1e0::2",
            "e.fd7a:115c:" "a1e0::2: refused",
            "peer fd7a:115c:" "a1e0::.Done",
            "peer fd7a:115c:" "a1e0::2.5",
            "peer ::ffff:100." "101.102.103.Done",
            "peer ::ffff:100." "101.102.103.5",
        )
        for text in planted:
            with self.subTest(length=len(text)):
                self.assertEqual(vpn_hits("ok line\n%s\n" % text), [2])

    def test_self_check_twins_of_the_b2_spellings_outside_the_ranges(self):
        for fine in ("peer fd7a:115c:" "a1e1::2.Done", "see.2001:db8::1", "peer 2001:db8::1.Done", "peer ::ffff:100." "63.102.103.Done",
                     "peer ::ffff:192.0.2.1.Done", "e.cafe:babe: x", "b.a:d.c", "1.2.3.4.5:6"):
            with self.subTest(text=fine):
                self.assertEqual(vpn_hits("x %s y" % fine), [], fine)

    def test_an_address_of_seven_groups_and_a_double_colon_is_seen(self):
        """Mutant MG of the T5N-delta review (at most 8 tokens instead of 9) lived: `<7 groups>::` is 9 tokens, the longest stretch there is."""
        self.assertEqual(IPV6_MAX_TOKENS, 9)
        for text in ("fd7a:115c:" "a1e0:0:0:0:0::", "peer fd7a:115c:" "a1e0:1:2:3:4::.Done", "node:fd7a:115c:" "a1e0:0:0:0:0::: x"):
            with self.subTest(length=len(text)):
                self.assertEqual(vpn_hits(text), [1])
        self.assertEqual(vpn_hits("2001:db8:0:0:0:0:0::"), [])  # twin: seven groups outside the range
        self.assertEqual(vpn_hits("fd7a:115c:" "a1e1:0:0:0:0::"), [])

    def test_a_pathological_line_costs_little(self):
        import time
        t = time.perf_counter()
        for line in (":" * 100000, "a:" * 20000, "fd7a:" * 8000, "1." * 50000, "1:" * 5000 + "." * 5000, "::" + "1." * 50000 + "::", ("a." * 3000 + ":") * 8, "a.b:" * 9000):
            vpn_hits(line)
        self.assertLess(time.perf_counter() - t, 3.0)

    def test_no_file_names_an_address_of_the_vpn_ranges(self):
        found, unreadable, checked = [], [], 0
        for path in repository_files():
            try:
                # the one binary of the repository, the Rust core (gehirn/static/gehirn-core.wasm), is scanned byte for byte (latin-1 keeps every byte);
                # any other file that is not UTF-8 text is still reported as unreadable
                text = path.read_bytes().decode("latin-1") if path.suffix == ".wasm" else path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                unreadable.append(path.relative_to(ROOT).as_posix())
                continue
            checked += 1
            found += ["%s:%d" % (path.relative_to(ROOT).as_posix(), nr) for nr in vpn_hits(text)]
        self.assertGreater(checked, 50)  # the walk really found the repository
        self.assertEqual(unreadable, [])
        self.assertEqual(found, [], "address of a VPN range (value not shown)")


if __name__ == "__main__":
    unittest.main()

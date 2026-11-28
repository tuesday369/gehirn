#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gate G9: read what a text scanner cannot read -- base64 payloads inside text files and the WebAssembly module -- and say where it came from.

WHAT: walks a folder (a release snapshot) and covers two kinds of places that a generic pre-publication scanner reports as "not checked":
      (1) base64 inside text files: every run of 120+ base64 characters is decoded; decoded text and the printable strings of decoded
          binary go through gehirn.redact (keys, mail, phone, positions, home paths, marker words). A run that decodes to opaque binary (or does
          not decode) is accepted only if its sha256 is on KNOWN_OPAQUE (empty today);
          every other opaque run is "not checked". Shorter runs (32..119 characters) are decoded too, but only reported when they decode
          to readable text that redact would change.
      (2) every file that starts with the WebAssembly header: its sha256 must be listed in gehirn/static/SHA256SUMS of the same folder; the
          module is parsed (sections, no imports, exports == EXPECTED_EXPORTS, data segments, custom sections); all printable strings
          (4+ characters) and the data segments go through the same redaction plus a path check (home folders, build paths, source paths);
          and the module must be rebuilt byte for byte from core/ (cargo, offline, locked) -- the proof that the binary is the code in the repo.
      `--extract DIR` writes the decoded text and the wasm strings as plain .txt files, so that the generic scanner (with the private name
      and brand lists) can read them as a folder.
WHY SO: the generic scanner reads text, pictures and zip/tar, and says "not checked" for everything else (rule of its own: a format reader
        is a new way to a false "clean"). These places are few, known and ours, so a fixed gate with a closed list is cheaper than a reader:
        the detection is NOT written a second time (gehirn.redact is the one pattern list of the product), what is new is only the decoding,
        the closed list for opaque data and the provenance of the binary. A wasm module cannot be "read" like text, so the claim is made
        about its origin instead: same sources + same toolchain = same bytes (core/build.sh says the build is reproducible; this gate
        checks it on the machine that runs it). Not done on purpose: reading arbitrary binary formats, a second pattern list, OCR.
USAGE:  python3 tools/embedded_scan.py [--root DIR] [--extract DIR] [--skip-rebuild]
        Exit 0: everything covered and the wasm rebuilt identical | 1: a finding (file:line, class, never the value) |
        2: something not checked (opaque run not on the list, cargo missing, module not parseable, other binary file) |
        3: clean but the rebuild was skipped on request. Findings win over "not checked".
        Real use: `git archive HEAD | tar -x -C DIR`, then this tool on DIR, then the generic scanner on the --extract folder with the private lists.
PITFALLS: output carries path, line, class and the first 8 hex digits of the sha256 of a run, never a decoded value. The 120-character
          threshold is the generic scanner's own; below it only readable decoded text is reported. The rebuild needs `cargo` with the
          wasm32-unknown-unknown target; another rustc version can give other bytes (then the exit is 1: the pin must be renewed by
          core/vendor.sh on purpose, not waved through). A PNG is skipped (the picture gate reads it). Any other binary file: exit 2.
"""
import argparse
import base64
import binascii
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from gehirn.redact import redact  # noqa: E402

BASE64_MIN = 120  # same threshold as the generic scanner: from here on a run is "embedded data"
BASE64_SHORT = 32  # below BASE64_MIN a run is decoded as well, but only readable text that redact would change is reported
RUN_RE = re.compile(r"[A-Za-z0-9+/_\-]{32,}={0,2}")
HEX_RE = re.compile(r"[0-9A-Fa-f]+")
WASM_MAGIC = b"\x00asm\x01\x00\x00\x00"
PNG_SIG = b"\x89PNG\r\n\x1a\n"
STRINGS_RE = re.compile(rb"(?:[\x20-\x7e\t]|[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}){4,}")
WORDLIKE_RE = re.compile(r"[^\W\d_]{3,}")  # extract only: a string without three letters in a row holds no name (the lists ignore shorter words) but floods a text scanner
# Extract only: every string is written as `string: TEXT ;` so that neighbouring pooled identifiers (alphanumeric, both cases) are not taken for a block of base64 lines.
HEXDIGITS_RE = re.compile(r"0123456789(?:ABCDEF|abcdef)")  # extract only: the digit table of core::fmt is no content but trips the entropy rule of the text scanner
SKIP_DIRS = {".git", "__pycache__"}
MAX_FILE = 32 << 20
EXPECTED_EXPORTS = {"memory", "gc_version", "gc_in", "gc_op", "gc_out_len", "gc_out_ptr"}  # core/README.md: "The wasm module exports ..."
WASM_PINS = "gehirn/static/SHA256SUMS"
# Closed list of opaque runs of 120+ characters: sha256 of the whole run -> why it is accepted. EMPTY on purpose: the one place that needed it
# (the invented "long key" bait, 120 characters, valid base64 by accident) was shortened to 100 characters instead (tests/fixtures/w3d-baits.json),
# and tests/test_embedded_scan.py keeps it below BASE64_MIN. An entry is a conscious act with a reason, never a way to silence a finding.
KNOWN_OPAQUE = {}
# What a build must not leave in a module: a home folder, an unmapped cargo cache path, any other absolute path. Rust remaps the standard
# library to /rustc/<40 hex>/ and the vendored crates to /rust/deps/; both are public and allowed. Crate-relative "src/x.rs" is the repo's own file.
PATH_RULES = (
    (re.compile(r"/ho" r"me/|/Us" r"ers/|[A-Za-z]:\\[Uu]sers\\"), "home-path"),
    (re.compile(r"\.cargo[/\\]|\.rustup[/\\]|/registry/src/"), "cargo-cache-path"),
)
ABS_PATH_RE = re.compile(r"(?<![\w.:/])/(?:[\w.\-]+/)+[\w.\-]+")
ABS_PATH_OK_RE = re.compile(r"/rustc/[0-9a-f]{40}/|/rust/deps/")
PLACEHOLDERS = ("[key]", "[email]", "[phone]", "[position]", "[redacted]", "[private]", "~")


class Report:
    def __init__(self):
        self.findings, self.unchecked, self.covered = [], [], []

    def finding(self, where, klass):
        self.findings.append("%s %s" % (where, klass))

    def not_checked(self, where, why):
        self.unchecked.append("%s %s" % (where, why))

    def ok(self, where, what):
        self.covered.append("%s %s" % (where, what))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def printable_text(data):
    """Decoded bytes -> text if they are valid UTF-8 without control characters (tab and line breaks allowed), else None."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text if all(c in "\t\n\r" or c >= " " for c in text) and "\x7f" not in text else None


def redact_classes(text, binary=False):
    """Names of the classes that fire on `text`: which placeholder redact puts in, or a path rule. Never returns a value.
    binary=True is for strings cut out of compiled data: the family-word rule is left out there (an identifier like "unknown-kind" is
    not a person; real names are the job of the private-list scan over the --extract files) and strings with control or format
    characters are noise of the byte stream, not text."""
    if binary and any(unicodedata.category(c) in ("Cc", "Cf", "Co", "Cn") and c not in "\t" for c in text):
        return []
    found = []
    out = redact(text)
    if out != text:
        found += [p.strip("[]~") or "home" for p in PLACEHOLDERS if p in out and p not in text and not (binary and p == "[private]")]
    for rx, name in PATH_RULES:
        if rx.search(text):
            found.append(name)
    for m in ABS_PATH_RE.finditer(text):
        if not ABS_PATH_OK_RE.match(m.group()):
            found.append("absolute-path")
            break
    return sorted(set(found))


def decode_run(run):
    """-> bytes or None. Standard alphabet, or URL-safe if the run has - or _ ; padding is optional."""
    body = run.rstrip("=")
    if len(body) % 4 == 1:
        return None
    if "-" in body or "_" in body:
        if "+" in body or "/" in body or (body.count("-") + body.count("_")) > len(body) * 0.05:
            return None  # a mix of both alphabets or a slug: not base64
        body = body.replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(body + "=" * (-len(body) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None


def looks_like_base64(run):
    if HEX_RE.fullmatch(run) or len(set(run)) < 12:
        return False  # a hash or a run of few characters
    return any(c.isupper() for c in run) and any(c.islower() for c in run)


def chunks(text, sizes=(53, 61, 47), overlap=20):
    """Extract only: a string longer than 100 characters is cut into overlapping lines of changing width (a name of up to `overlap`
    characters stays whole in one of them), so that a pool of identifiers does not look like one long embedded base64 run."""
    if len(text) <= 100:
        return [text]
    out, pos, i = [], 0, 0
    while pos < len(text) - overlap:
        size = sizes[i % len(sizes)]
        out.append(text[pos:pos + size])
        pos += size - overlap
        i += 1
    return out


def strings_of(data):
    return [m.group().decode("utf-8", "replace") for m in STRINGS_RE.finditer(data)]


def scan_text(path, text, report, extract):
    for m in RUN_RE.finditer(text):
        run = m.group()
        if not looks_like_base64(run):
            continue
        decoded = decode_run(run)
        line = text.count("\n", 0, m.start()) + 1
        where = "%s:%d" % (path, line)
        tag = sha(run.encode("ascii"))[:8]
        long_run = len(run.rstrip("=")) >= BASE64_MIN
        if decoded is None:
            if long_run:
                if sha(run.encode("ascii")) in KNOWN_OPAQUE:
                    report.ok(where, "base64-like run %s: on the closed list (not decodable)" % tag)
                else:
                    report.not_checked(where, "base64-like run %s does not decode" % tag)
            continue
        plain = printable_text(decoded)
        if plain is not None and len(plain.strip()) >= 8:
            classes = redact_classes(plain)
            if classes:
                report.finding(where, "base64-text:" + "+".join(classes))
            elif long_run:
                report.ok(where, "base64 run %s: %d bytes of readable text, clean" % (tag, len(decoded)))
            if extract is not None and (long_run or classes):
                extract(path, tag, plain)
            continue
        if not long_run:
            continue  # a short run that is not text: an id, a hash, a key id -- nothing to read
        if decoded[:8] == PNG_SIG or decoded[:2] in (b"PK", b"\x1f\x8b") or decoded[:4] == WASM_MAGIC[:4]:
            report.not_checked(where, "base64 run %s holds a container (picture/archive/module)" % tag)
            continue
        classes = sorted({c for s in strings_of(decoded) for c in redact_classes(s, binary=True)})
        if classes:
            report.finding(where, "base64-binary-strings:" + "+".join(classes))
        elif sha(run.encode("ascii")) in KNOWN_OPAQUE:
            report.ok(where, "base64 run %s: %d opaque bytes, no readable string, run is on the closed list" % (tag, len(decoded)))
        else:
            report.not_checked(where, "base64 run %s decodes to %d opaque bytes and is not on the list" % (tag, len(decoded)))


class WasmError(ValueError):
    pass


class Reader:
    def __init__(self, data, pos=0):
        self.data, self.pos = data, pos

    def u(self):
        result = shift = 0
        while True:
            if self.pos >= len(self.data) or shift > 35:
                raise WasmError("bad LEB128")
            b = self.data[self.pos]
            self.pos += 1
            result |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                return result

    def s(self):
        result = shift = 0
        while True:
            if self.pos >= len(self.data) or shift > 70:
                raise WasmError("bad LEB128")
            b = self.data[self.pos]
            self.pos += 1
            result |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                return result

    def take(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise WasmError("section runs past the end")
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk

    def name(self):
        return self.take(self.u()).decode("utf-8", "replace")


def parse_wasm(data):
    """-> dict(imports=int, exports=[names], customs=[names], segments=[bytes]). Raises WasmError for anything it does not understand."""
    if not data.startswith(WASM_MAGIC):
        raise WasmError("no WebAssembly header")
    info = {"imports": 0, "exports": [], "customs": [], "segments": []}
    top = Reader(data, len(WASM_MAGIC))
    while top.pos < len(data):
        sid = top.take(1)[0]
        body = Reader(top.take(top.u()))
        if sid == 0:
            info["customs"].append(body.name())
        elif sid == 2:
            info["imports"] = body.u()
        elif sid == 7:
            for _ in range(body.u()):
                info["exports"].append(body.name())
                body.take(1)
                body.u()
        elif sid == 11:
            for _ in range(body.u()):
                flag = body.u()
                if flag in (0, 2):
                    if flag == 2:
                        body.u()
                    op = body.take(1)[0]
                    if op == 0x41:
                        body.s()
                    elif op == 0x23:
                        body.u()
                    else:
                        raise WasmError("unknown offset expression in a data segment")
                    if body.take(1)[0] != 0x0B:
                        raise WasmError("offset expression not closed")
                elif flag != 1:
                    raise WasmError("unknown data segment kind")
                info["segments"].append(body.take(body.u()))
    return info


def pins_of(root):
    pins = {}
    try:
        for line in (Path(root) / WASM_PINS).read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
                pins[parts[1]] = parts[0]
    except (OSError, UnicodeDecodeError):
        pass
    return pins


def rebuild_sha(root):
    """sha256 of gehirn_core.wasm built from root/core (copy in a temp folder, offline, locked) -> (hex | None, why not)."""
    cargo = shutil.which("cargo")
    if not cargo:
        return None, "cargo not found"
    manifest = Path(root) / "core" / "gehirn-core" / "Cargo.toml"
    if not manifest.is_file():
        return None, "core/gehirn-core/Cargo.toml not found"
    with tempfile.TemporaryDirectory(prefix="gehirn-g9-") as tmp:
        shutil.copytree(Path(root) / "core", Path(tmp) / "core", ignore=shutil.ignore_patterns("target", ".git"))
        env = dict(os.environ, CARGO_TARGET_DIR=str(Path(tmp) / "target"), CARGO_BUILD_JOBS=os.environ.get("CARGO_BUILD_JOBS", "4"),
                   MOLD_JOBS=os.environ.get("MOLD_JOBS", "1"))
        try:
            done = subprocess.run([cargo, "build", "--offline", "--locked", "--release", "--target", "wasm32-unknown-unknown", "--manifest-path",
                                   str(Path(tmp) / "core" / "gehirn-core" / "Cargo.toml")], env=env, capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired:
            return None, "cargo build took longer than 15 minutes"
        built = Path(tmp) / "target" / "wasm32-unknown-unknown" / "release" / "gehirn_core.wasm"
        if done.returncode != 0 or not built.is_file():
            return None, "cargo build failed (exit %d)" % done.returncode
        return sha(built.read_bytes()), None


def scan_wasm(path, data, root, report, extract, rebuild):
    where = path
    digest = sha(data)
    pinned = pins_of(root).get(Path(path).name)
    if pinned is None:
        report.finding(where, "wasm-unpinned (not in %s)" % WASM_PINS)
    elif pinned != digest:
        report.finding(where, "wasm-differs-from-pin")
    try:
        info = parse_wasm(data)
    except WasmError as exc:
        report.not_checked(where, "module not parseable (%s)" % exc)
        return
    if info["imports"]:
        report.finding(where, "wasm-has-imports (%d)" % info["imports"])
    if set(info["exports"]) != EXPECTED_EXPORTS:
        report.finding(where, "wasm-exports-differ-from-expected")
    if info["customs"]:
        report.finding(where, "wasm-custom-sections (%s)" % ",".join(sorted(set(info["customs"]))))
    strings = strings_of(data)
    for seg in info["segments"]:
        strings += strings_of(seg)
    classes = sorted({c for s in strings for c in redact_classes(s, binary=True)})
    for c in classes:
        report.finding(where, "wasm-strings:" + c)
    if extract is not None:
        extract(path, "wasm", "".join("string: %s ;\n" % t for t in sorted({c for t in strings if WORDLIKE_RE.search(t) for c in chunks(HEXDIGITS_RE.sub("<hexdigits>", t))})))
    if not classes:
        report.ok(where, "wasm sha %s: %d imports, exports as expected, %d data segments, %d strings, clean" % (digest[:8], info["imports"], len(info["segments"]), len(strings)))
    if rebuild:
        built, why = rebuild_sha(root)
        if built is None:
            report.not_checked(where, "rebuild not possible (%s)" % why)
        elif built != digest:
            report.finding(where, "wasm-not-reproduced-from-core (rebuild %s, file %s)" % (built[:8], digest[:8]))
        else:
            report.ok(where, "rebuilt from core/ with cargo: identical bytes (sha %s)" % digest[:8])


def walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        linked = [d for d in dirnames if (Path(dirpath) / d).is_symlink()]
        dirnames[:] = [d for d in dirnames if d not in linked]  # os.walk would not enter them; they are reported, not skipped silently
        for name in sorted(filenames + linked):
            full = Path(dirpath) / name
            yield full, full.relative_to(root).as_posix()


def run(root, extract_dir=None, rebuild=True):
    report = Report()
    counter = [0]

    def extract(path, tag, text):
        if extract_dir is None:
            return
        counter[0] += 1
        Path(extract_dir).mkdir(parents=True, exist_ok=True)
        (Path(extract_dir) / ("%03d-%s-%s.txt" % (counter[0], tag, hashlib.sha256(path.encode()).hexdigest()[:6]))).write_text(text, encoding="utf-8")

    wasm_seen = 0
    for full, rel in walk(root):
        if full.is_symlink() or not full.is_file():
            report.not_checked(rel, "not a regular file")
            continue
        if full.stat().st_size > MAX_FILE:
            report.not_checked(rel, "larger than %d MiB" % (MAX_FILE >> 20))
            continue
        data = full.read_bytes()
        if data.startswith(PNG_SIG):
            continue
        if data.startswith(WASM_MAGIC[:4]):
            wasm_seen += 1
            scan_wasm(rel, data, root, report, extract, rebuild)
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            report.not_checked(rel, "binary file that is neither a picture nor a module")
            continue
        if "\x00" in text:
            report.not_checked(rel, "text with NUL characters")
            continue
        scan_text(rel, text, report, extract)
    return report, wasm_seen


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=str(REPO), help="folder to read (default: this repository)")
    parser.add_argument("--extract", metavar="DIR", help="write decoded text and wasm strings as .txt files into DIR")
    parser.add_argument("--skip-rebuild", action="store_true", help="do not rebuild the wasm module from core/ (best result: exit 3)")
    parser.add_argument("-v", "--verbose", action="store_true", help="also list the covered places")
    args = parser.parse_args(argv)
    report, wasm_seen = run(args.root, args.extract, rebuild=not args.skip_rebuild)
    if args.verbose:
        for line in report.covered:
            print("covered: " + line)
    for line in report.findings:
        print("FINDING: " + line)
    for line in report.unchecked:
        print("NOT CHECKED: " + line)
    print("G9 covered=%d findings=%d not-checked=%d wasm-modules=%d rebuild=%s" % (
        len(report.covered), len(report.findings), len(report.unchecked), wasm_seen, "skipped" if args.skip_rebuild else "done"))
    if report.findings:
        return 1
    if report.unchecked:
        return 2
    return 3 if args.skip_rebuild and wasm_seen else 0


if __name__ == "__main__":
    sys.exit(main())

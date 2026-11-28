#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Red probe of gehirn-core: one source mutation at a time on a throw-away copy; the tests must turn red because of it.

WHAT: 24 mutants. N = native: `cargo test` must fail AND the named tests must be among the failures. W = wasm: a mutant wasm is built and the
      wasm differential (tools/wasm_diff.mjs) must fail. J = the JavaScript shell is mutated and the differential must fail against the
      unchanged wasm. After the last mutant the unchanged original is cleaned (`cargo clean -p`) and tested again.
WHY SO: a green test counts only when it has been seen red. Every pattern is a fixed string that must hit EXACTLY once (HITS before->after is
        in the log); a pattern that does not hit counts as NOT PASSED, never as red. The original is never touched: each copy gets its own tree
        (core/gehirn-core, tests/fixtures) because the tests read ../../tests/fixtures. The corpus of the differential test is generated once from
        the references (it does not depend on the Rust code) and shared through GC_CORPUS.
USAGE:  core/gehirn-core/rotprobe.sh [LOGDIR]
        env: GC_ROT_WORK (work dir, default mktemp, not deleted), CARGO_TARGET_DIR (default <work>/target), GC_PROGRESS (file that gets one
        line per mutant), GC_MAX_LOAD (default 20), GC_MIN_MEM_KB (default 3000000)
        Output: "Rotprobe: N of M red; original exit E". Exit 0 only if N = M and E = 0. Exit 99 = crash guard (load or memory).
PITFALLS: cargo and node must be in PATH. cargo runs with CARGO_BUILD_JOBS=4 MOLD_JOBS=1 (set if unset). Needs python3, node 22 and the wasm32-unknown-unknown target.
          Mutations that are equivalent after round9 (a one-unit change in the last place of a float) are NOT in the list on purpose: they cannot
          be seen by any test, which is the point of rounding to 9 decimals.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent  # core/gehirn-core
CORE = SRC.parent
ROOT = CORE.parent

# (name, kind, file relative to core/gehirn-core, pattern, replacement, expected failing tests (substrings))
FFI_OUT = ".output.len()\n}"
MUTANTS = [
    ("N1", "native", "src/sha256.rs", "0x6a09e667, 0xbb67ae85", "0x6a09e668, 0xbb67ae85", ["nist_vectors"]),
    ("N2", "native", "src/layout.rs", "pub const GOLDEN_FRACTION: f64 = 0.6180339887498949;", "pub const GOLDEN_FRACTION: f64 = 0.618034;",
     ["ten_test_points_of_the_contract", "native_equals_the_references"]),
    ("N3", "native", "src/layout.rs", "keyed.sort_by(|a, b| a.0.cmp(&b.0));", "keyed.sort_by(|a, b| b.0.cmp(&a.0));",
     ["rank_order_example_from_the_contract", "rank_order_of_the_golden_file"]),
    ("N4", "native", "src/layout.rs", "pub const FLAT_K: f64 = 0.6;", "pub const FLAT_K: f64 = 0.5;", ["native_equals_the_references"]),
    ("N5", "native", "src/firing.rs", "*t >= now_ms - WINDOW_MS", "*t > now_ms - WINDOW_MS",
     ["fifty_events_flash_at_most_three_per_second", "native_equals_the_references"]),
    ("N6", "native", "src/firing.rs", "pub const MAX_FLASHES_PER_SECOND: usize = 3;", "pub const MAX_FLASHES_PER_SECOND: usize = 300;",
     ["fifty_events_flash_at_most_three_per_second", "native_equals_the_references"]),
    ("N7", "native", "src/firing.rs", 'matches!(opts.get("reduced"), Some(Value::Bool(true))) || ', "false || ",
     ["reduced_motion_animates_nothing_but_lists_everything", "native_equals_the_references"]),
    ("N8", "native", "src/firing.rs", "    if !grew && !moved {", "    if false {", ["nothing_changed_gives_no_spike", "native_equals_the_references"]),
    ("N9", "native", "src/events.rs", "Some(Value::Float(f)) if *f == 1.0 => {}", "Some(Value::Float(f)) if *f == 7.0 => {}",
     ["reasons_in_the_order_of_the_reference", "native_equals_the_references"]),
    ("N10", "native", "src/events.rs", "n <= TEXT_MAX", "n < TEXT_MAX", ["limits", "native_equals_the_references"]),
    ("N11", "native", "src/layout.rs", 'format!("{:.9}", x).parse::<f64>().unwrap_or(x)', "(x * 1e9).round() / 1e9", ["round9_is_exact_decimal_rounding"]),
    ("N12", "native", "src/layout.rs", "unknown_rank.get(&p.id).copied().unwrap_or(0)", "0", ["native_equals_the_references"]),
    ("N13", "native", "src/layout.rs", 'return Err("dup-id");', "let _ = 0;", ["duplicate_ids_are_refused", "native_equals_the_references"]),
    ("N14", "native", "src/firing.rs", "names.sort_by(|a, b| a.0.encode_utf16().cmp(b.0.encode_utf16()));", "let _ = 0;", ["native_equals_the_references"]),
    ("N15", "native", "src/sha256.rs", "tail[rest.len()] = 0x80;", "tail[rest.len()] = 0x81;", ["nist_vectors"]),
    ("N16", "native", "src/json.rs", "Some(&at) => items[at].1 = v,", "Some(&_at) => {}", ["strings_surrogates_and_duplicates"]),
    ("N17", "native", "src/json.rs", "pub const MAX_DEPTH: usize = 2100;", "pub const MAX_DEPTH: usize = 100;", ["depth_limit", "native_equals_the_references"]),
    ("N18", "native", "src/firing.rs", "    k * k\n}", "    k\n}", ["decay_halo_and_frame_need", "native_equals_the_references"]),
    ("N19", "native", "src/events.rs", "if p > t {", "if *p > *t + 5 {", ["reasons_in_the_order_of_the_reference", "native_equals_the_references"]),
    ("N20", "native", "src/events.rs", """!s.split('/').any(|seg| seg == "..")""", "true", ["reasons_in_the_order_of_the_reference", "native_equals_the_references"]),
    ("N21", "native", "src/json.rs", "Some(b'N') if self.mode == Mode::Python", "Some(b'N') if false", ["python_constants_only_in_python_mode"]),
    ("N22", "native", "src/ffi.rs", FFI_OUT, ".output.len().saturating_sub(1)\n}", ["protocol_round_trip_and_errors"]),
    ("W1", "wasm", "src/ffi.rs", FFI_OUT, ".output.len().saturating_sub(1)\n}", []),
    ("J1", "js", "../gehirn-core.js", 'padStart(2, "0")', 'padStart(1, "0")', []),
]

base = Path(os.environ.get("GC_ROT_WORK") or tempfile.mkdtemp(prefix="gc-rotprobe-"))
base.mkdir(parents=True, exist_ok=True)
logs = Path(sys.argv[1]) if len(sys.argv) > 1 else base / "logs"
logs.mkdir(parents=True, exist_ok=True)
env = dict(os.environ)
env.setdefault("CARGO_BUILD_JOBS", "4")
env.setdefault("MOLD_JOBS", "1")
env.setdefault("CARGO_TARGET_DIR", str(base / "target"))
target = Path(env["CARGO_TARGET_DIR"])
status = os.environ.get("GC_PROGRESS")
max_load = float(os.environ.get("GC_MAX_LOAD", "20"))
min_mem = int(os.environ.get("GC_MIN_MEM_KB", "3000000"))


def note(line):
    if status:
        with open(status, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def check_capacity():
    load = float(Path("/proc/loadavg").read_text().split()[0])
    mem = int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1))
    if load > max_load or mem < min_mem:
        print("crash guard: load=%s MemAvailable=%s kB" % (load, mem), file=sys.stderr)
        sys.exit(99)


def run(cmd, cwd, log, extra_env=None):
    e = dict(env)
    e.update(extra_env or {})
    with open(log, "ab") as fh:
        fh.write(("\n$ %s\n" % " ".join(map(str, cmd))).encode())
        fh.flush()
        rc = subprocess.run(cmd, cwd=cwd, env=e, stdout=fh, stderr=subprocess.STDOUT).returncode
        fh.write(("\nEXITCODE: %d\n" % rc).encode())
    return rc


corpus = base / "corpus.jsonl"
subprocess.run([sys.executable, "-I", str(CORE / "tools" / "gen_corpus.py"), "--out", str(corpus)], check=True, stdout=open(logs / "corpus.log", "w"))
env["GC_CORPUS"] = str(corpus)

# the unchanged wasm for the J mutant
orig_log = logs / "wasm-original.log"
orig_log.write_bytes(b"")
if run(["cargo", "build", "--offline", "--locked", "--release", "--target", "wasm32-unknown-unknown"], SRC, orig_log) != 0:
    sys.exit("the original does not build for wasm, see %s" % orig_log)
orig_wasm = base / "original.wasm"
shutil.copy(target / "wasm32-unknown-unknown" / "release" / "gehirn_core.wasm", orig_wasm)

passed = 0
for name, kind, rel, pattern, replacement, expected in MUTANTS:
    check_capacity()
    note("progress %s rotprobe %s" % (time.strftime("%F %H:%M", time.localtime()), name))
    work = base / "rot" / ("run-" + name)
    if work.exists():
        shutil.rmtree(work)
    crate = work / "core" / "gehirn-core"
    (work / "core").mkdir(parents=True)
    shutil.copytree(SRC, crate, ignore=shutil.ignore_patterns("target", "rotprobe.*"))
    shutil.copytree(CORE / "tools", work / "core" / "tools")
    shutil.copy(CORE / "gehirn-core.js", work / "core" / "gehirn-core.js")
    shutil.copytree(ROOT / "tests" / "fixtures", work / "tests" / "fixtures")
    log = logs / ("rot-%s.log" % name)
    log.write_text("MUTANT: %s (%s)\nFILE: %s\nPATTERN: %r\nREPLACEMENT: %r\n" % (name, kind, rel, pattern, replacement), encoding="utf-8")
    path = (crate / rel).resolve()
    text = path.read_text(encoding="utf-8")
    before = text.count(pattern)
    path.write_text(text.replace(pattern, replacement), encoding="utf-8")
    after = path.read_text(encoding="utf-8").count(pattern)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write("HITS: pattern %d->%d\n" % (before, after))
    if before != 1 or after != 0 or path.read_text(encoding="utf-8") == text:
        print("%s: NOT PASSED (the pattern did not hit exactly once: %d->%d)" % (name, before, after))
        continue
    if kind == "native":
        rc = run(["cargo", "test", "--offline", "--locked", "--no-fail-fast"], crate, log)
        out = log.read_text(encoding="utf-8", errors="replace")
        failed = set(re.findall(r"test (\S+) \.\.\. FAILED", out))
        missing = [t for t in expected if not any(t in f for f in failed)]
        compiled = "could not compile" not in out and "error[E" not in out  # a mutant that does not compile is no proof of anything
        ok = rc != 0 and compiled and not missing
        verdict = ("RED (exit %d; failing: %s)" % (rc, ", ".join(sorted(failed)))) if ok else \
            "NOT PASSED (exit %d; compiled: %s; expected failures missing: %s)" % (rc, compiled, missing)
    else:
        if kind == "wasm":
            if run(["cargo", "build", "--offline", "--locked", "--release", "--target", "wasm32-unknown-unknown"], crate, log) != 0:
                print("%s: NOT PASSED (the mutant does not build)" % name)
                continue
            wasm = target / "wasm32-unknown-unknown" / "release" / "gehirn_core.wasm"
            # the mutant is built from another path, so the artifact name is the same: copy it away at once
            mutant_wasm = work / "mutant.wasm"
            shutil.copy(wasm, mutant_wasm)
        else:
            mutant_wasm = orig_wasm
        rc = run(["node", str(work / "core" / "tools" / "wasm_diff.mjs"), str(corpus), str(mutant_wasm)], work, log)
        ok = rc != 0
        verdict = "RED (wasm differential exit %d)" % rc if ok else "NOT PASSED (the wasm differential stayed green)"
    passed += 1 if ok else 0
    print("%s: %s" % (name, verdict))

# the unchanged original, from scratch (a cached run does not count)
check_capacity()
note("progress %s rotprobe original again" % time.strftime("%F %H:%M", time.localtime()))
final_log = logs / "tests-after-rotprobe.log"
final_log.write_bytes(b"")
run(["cargo", "clean", "--offline", "-p", "gehirn-core"], SRC, logs / "clean-original.log")
rc = run(["cargo", "test", "--offline", "--locked"], SRC, final_log)
print("Rotprobe: %d of %d red; original exit %d" % (passed, len(MUTANTS), rc))
sys.exit(0 if passed == len(MUTANTS) and rc == 0 else 1)

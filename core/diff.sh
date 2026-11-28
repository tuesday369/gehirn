#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# WHAT:     The whole acceptance run of gehirn-core in one go: cargo test (unit + golden + native differential), wasm build, wasm differential in
#           node on the SAME corpus, and the CSP measurement in headless Chrome. Prints one summary line per stage.
# WHY SO:   "native = wasm = reference" is only a statement if all three read the same corpus; this script generates it once and hands it to both.
# USAGE:    core/diff.sh [LOGDIR]       env: CARGO_TARGET_DIR (default ${TMPDIR:-/tmp}/gehirn-core-target), CSP=0 to skip the browser stage
#           Exit 0 only if every stage is green. The red probe is separate: core/gehirn-core/rotprobe.sh.
# PITFALLS: cargo and node must be in PATH. Each stage writes its own log into LOGDIR; read the log, not just the summary. Needs python3, node 22, google-chrome (unless CSP=0).
set -uo pipefail
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-4}
export MOLD_JOBS=${MOLD_JOBS:-1}
here=$(cd "$(dirname "$0")" && pwd)
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-${TMPDIR:-/tmp}/gehirn-core-target}
logs=${1:-$(mktemp -d "${TMPDIR:-/tmp}/gehirn-core-diff-XXXXXX")}
mkdir -p "$logs"
fail=0
echo "logs: $logs"

python3 -I "$here/tools/gen_corpus.py" --out "$logs/corpus.jsonl" > "$logs/corpus.log"; rc=$?
echo "corpus: exit $rc $(cat "$logs/corpus.log")"; [ $rc -eq 0 ] || exit 1

cargo clean --offline -p gehirn-core --manifest-path "$here/gehirn-core/Cargo.toml" > "$logs/clean.log" 2>&1
GC_CORPUS="$logs/corpus.jsonl" cargo test --offline --locked --no-fail-fast --manifest-path "$here/gehirn-core/Cargo.toml" -- --nocapture --test-threads=1 > "$logs/cargo-test.log" 2>&1; rc=$?
passed=$(grep -E '^test result:' "$logs/cargo-test.log" | sed -E 's/.* ([0-9]+) passed.*/\1/' | paste -sd+ | bc)
failed=$(grep -E '^test result:' "$logs/cargo-test.log" | sed -E 's/.* ([0-9]+) failed.*/\1/' | paste -sd+ | bc)
echo "cargo test: exit $rc, $passed passed, $failed failed (of $((passed + failed)))"; [ $rc -eq 0 ] || fail=1
grep -E '^(DIFFTEST native TOTAL|GOLDEN)' "$logs/cargo-test.log"

"$here/build.sh" > "$logs/build.log" 2>&1; rc=$?
echo "build: exit $rc"; tail -3 "$logs/build.log"; [ $rc -eq 0 ] || fail=1

node "$here/tools/wasm_diff.mjs" "$logs/corpus.jsonl" "$CARGO_TARGET_DIR/gehirn-core.wasm" > "$logs/wasm-diff.log" 2>&1; rc=$?
echo "wasm differential: exit $rc"; grep 'DIFFTEST wasm TOTAL' "$logs/wasm-diff.log"; [ $rc -eq 0 ] || fail=1

if [ "${CSP:-1}" != 0 ]; then
    python3 -I "$here/tools/csp_wasm_probe.py" --wasm "$CARGO_TARGET_DIR/gehirn-core.wasm" --json "$logs/csp-wasm.json" > "$logs/csp-wasm.log" 2>&1; rc=$?
    echo "csp probe: exit $rc: $(tail -1 "$logs/csp-wasm.log")"; [ $rc -eq 0 ] || fail=1
    python3 -I "$here/tools/csp_wasm_probe.py" --wasm "$CARGO_TARGET_DIR/gehirn-core.wasm" --rot > "$logs/csp-wasm-rot.log" 2>&1; rc=$?
    echo "csp probe red proof (must be exit 1): exit $rc: $(tail -1 "$logs/csp-wasm-rot.log" | cut -c1-120)"; [ $rc -eq 1 ] || fail=1
fi
[ $fail -eq 0 ] && echo "ALL STAGES GREEN" || echo "SOMETHING IS RED"
exit $fail

#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# WHAT:     Builds gehirn-core: native release library and the wasm module (wasm32-unknown-unknown, no wasm-bindgen), checks that the module has
#           no imports, prints size, gzip size and sha256, and copies it to $CARGO_TARGET_DIR/gehirn-core.wasm.
# WHY SO:   the wasm file is a build product; the repository holds the source and the numbers, not the binary. It is written OUTSIDE the source tree
#           (a binary inside the tree breaks the repository-wide text scans of the test suite, found the hard way). Offline and locked: the crate has no
#           dependencies, so there is nothing to fetch and the lock file must not change.
# USAGE:    core/build.sh            env: CARGO_TARGET_DIR (default ${TMPDIR:-/tmp}/gehirn-core-target), CARGO_BUILD_JOBS=4 and MOLD_JOBS=1 are set if unset
# PITFALLS: cargo and node must be in PATH. Needs `rustup target add wasm32-unknown-unknown`.
set -euo pipefail
export CARGO_BUILD_JOBS=${CARGO_BUILD_JOBS:-4}
export MOLD_JOBS=${MOLD_JOBS:-1}
here=$(cd "$(dirname "$0")" && pwd)
export CARGO_TARGET_DIR=${CARGO_TARGET_DIR:-${TMPDIR:-/tmp}/gehirn-core-target}
manifest="$here/gehirn-core/Cargo.toml"
cargo build --offline --locked --release --manifest-path "$manifest"
cargo build --offline --locked --release --target wasm32-unknown-unknown --manifest-path "$manifest"
wasm="$CARGO_TARGET_DIR/wasm32-unknown-unknown/release/gehirn_core.wasm"
out="$CARGO_TARGET_DIR/gehirn-core.wasm"
cp "$wasm" "$out"
node -e '
const fs = require("fs");
const m = new WebAssembly.Module(fs.readFileSync(process.argv[1]));
const imports = WebAssembly.Module.imports(m);
if (imports.length !== 0) { console.error("the module has imports: " + JSON.stringify(imports)); process.exit(1); }
console.log("exports: " + WebAssembly.Module.exports(m).map((e) => e.name).join(" "));
' "$out"
echo "wasm bytes: $(stat -c %s "$out")  gzip bytes: $(gzip -9 -c "$out" | wc -c)"
sha256sum "$out"

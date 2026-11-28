#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# WHAT:     Builds gehirn-core.wasm (core/build.sh) and vendors it, with its JavaScript shell, into gehirn/static/ where the server serves it under a pinned sha256.
# WHY SO:   the page loads the core from the same origin only, and refuses any file whose sha256 differs from the pin (gehirn/static/core-bridge.js, gehirn/boards.py,
#           gehirn/static/SHA256SUMS; tests/test_w3d_core_bridge.py checks that the four agree). A rebuild must give the same bytes (the build is reproducible: no
#           paths or time in the module), so a changed pin means changed code and is a conscious step.
# USAGE:    core/vendor.sh            env: CARGO_TARGET_DIR (see build.sh). Prints the new sha256; if it differs from the pins, update them in the same commit.
# PITFALLS: the binary is the one binary file of the static folder; it is NOT built by the test suite (no cargo needed there), so a changed Rust source without
#           running this script leaves the old file in place -- tests/test_w3d_core_bridge.py cannot see that, `core/diff.sh` and this script can.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
static="$here/../gehirn/static"
"$here/build.sh"
target=${CARGO_TARGET_DIR:-${TMPDIR:-/tmp}/gehirn-core-target}
cp "$target/gehirn-core.wasm" "$static/gehirn-core.wasm"
cp "$here/gehirn-core.js" "$static/gehirn-core.js"
sum=$(sha256sum "$static/gehirn-core.wasm" | cut -d' ' -f1)
echo "vendored gehirn-core.wasm sha256 $sum"
grep -q "$sum" "$static/core-bridge.js" && echo "pin in core-bridge.js: matches" || echo "pin in core-bridge.js: DIFFERENT -- update it"

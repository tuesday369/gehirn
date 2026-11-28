#!/bin/bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# WHAT: entry point of the red probe (the logic is in rotprobe.py, see there). USAGE: core/gehirn-core/rotprobe.sh [LOGDIR]
exec python3 -I "$(dirname "$0")/rotprobe.py" "$@"

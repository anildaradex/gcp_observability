#!/usr/bin/env bash
# Drive continuous traffic through the apps. Ctrl-C to stop.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
exec ./.venv/bin/python apps/loadgen.py "$@"

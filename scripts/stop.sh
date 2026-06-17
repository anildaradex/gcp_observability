#!/usr/bin/env bash
# Stop the background services started by run-apps.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [ -f .pids ]; then
  while read -r pid; do
    [ -n "$pid" ] && kill "$pid" 2>/dev/null && echo "stopped pid $pid" || true
  done < .pids
  rm -f .pids
else
  echo "no .pids file — nothing to stop"
fi

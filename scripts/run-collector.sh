#!/usr/bin/env bash
# Run the OTel Collector. Usage: run-collector.sh [debug|gcp]   (default: gcp)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
MODE="${1:-gcp}"
[ -f .env ] && set -a && . .env && set +a

if [ ! -x bin/otelcol-contrib ]; then
  echo "Collector not found. Run ./scripts/setup.sh first." >&2
  exit 1
fi

if [ "$MODE" = "gcp" ]; then
  export GOOGLE_CLOUD_PROJECT="${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
  echo "==> Collector (GCP) exporting to project: $GOOGLE_CLOUD_PROJECT"
  exec ./bin/otelcol-contrib --config otel/collector-gcp.yaml
else
  echo "==> Collector (DEBUG) — printing telemetry to stdout, no GCP needed"
  exec ./bin/otelcol-contrib --config otel/collector-debug.yaml
fi

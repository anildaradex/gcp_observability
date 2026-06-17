#!/usr/bin/env bash
# Enable the GCP APIs the pilot needs and set up Application Default Credentials.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$ROOT/.env" ] && set -a && . "$ROOT/.env" && set +a
PROJECT="${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
echo "==> Project: $PROJECT"

echo "==> Enabling APIs (Trace, Logging, Monitoring)"
gcloud services enable \
  cloudtrace.googleapis.com \
  logging.googleapis.com \
  monitoring.googleapis.com \
  --project "$PROJECT"

echo "==> Setting up Application Default Credentials (browser may open)"
gcloud auth application-default login

echo "==> Done. The collector will authenticate to project: $PROJECT"

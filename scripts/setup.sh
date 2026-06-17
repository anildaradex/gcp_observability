#!/usr/bin/env bash
# One-time setup: Python venv + deps + download the OTel Collector binary.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-python3.13}"
command -v "$PY" >/dev/null 2>&1 || PY="python3"
echo "==> Using $($PY --version)"

echo "==> Creating virtualenv at .venv"
"$PY" -m venv .venv
./.venv/bin/python -m pip install --upgrade pip >/dev/null
echo "==> Installing Python deps (this can take a minute)"
./.venv/bin/pip install -r requirements.txt
./.venv/bin/pip freeze > requirements.lock.txt
echo "==> Pinned versions written to requirements.lock.txt"

echo "==> Downloading OpenTelemetry Collector (contrib) for darwin/arm64"
mkdir -p bin
# NB: capture the API response first, then parse with sed (no early-exit consumer),
# otherwise `curl | grep -m1` raises SIGPIPE and trips `set -o pipefail`.
API_RESP="$(curl -fsSL https://api.github.com/repos/open-telemetry/opentelemetry-collector-releases/releases/latest)"
LATEST_TAG="$(printf '%s' "$API_RESP" | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | sed '1!d')"
VER="${LATEST_TAG#v}"
URL="https://github.com/open-telemetry/opentelemetry-collector-releases/releases/download/${LATEST_TAG}/otelcol-contrib_${VER}_darwin_arm64.tar.gz"
echo "    $URL"
curl -fsSL -o /tmp/otelcol-contrib.tgz "$URL"
tar -xzf /tmp/otelcol-contrib.tgz -C bin otelcol-contrib
chmod +x bin/otelcol-contrib
echo "==> Collector: $(./bin/otelcol-contrib --version)"

[ -f .env ] || { cp .env.example .env; echo "==> Created .env (edit GOOGLE_CLOUD_PROJECT if needed)"; }

cat <<'EOF'

Setup complete. Next:
  1) (GCP only) ./scripts/enable-apis.sh        # enable APIs + set up ADC
  2) Smoke test (no GCP needed):  ./scripts/smoke-test.sh
  3) Full run to GCP:
       Terminal A:  ./scripts/run-collector.sh gcp
       Terminal B:  ./scripts/run-apps.sh
       Terminal C:  ./scripts/run-loadgen.sh
EOF

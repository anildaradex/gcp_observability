#!/usr/bin/env bash
# Start all 4 services in the background. Logs -> logs/<service>.log, PIDs -> .pids
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
[ -f .env ] && set -a && . .env && set +a
export OTEL_EXPORTER_OTLP_ENDPOINT="${OTEL_EXPORTER_OTLP_ENDPOINT:-http://localhost:4318}"

PYBIN="./.venv/bin/python"
[ -x "$PYBIN" ] || { echo "venv missing — run ./scripts/setup.sh" >&2; exit 1; }

mkdir -p logs
: > .pids

start() { # name module port
  local name="$1" module="$2" port="$3"
  echo "==> starting $name on :$port"
  "$PYBIN" -m uvicorn "$module:app" --app-dir apps --host 127.0.0.1 --port "$port" \
    > "logs/$name.log" 2>&1 &
  echo "$!" >> .pids
}

# leaf -> edge -> on-prem -> hybrid front door
start pricing-service  cloud_pricing     8082
start trade-api        cloud_trade_api   8081
start account-monolith onprem_monolith   8083
start hybrid-gateway   hybrid_gateway    8080

sleep 2
echo "==> services up:"
echo "    hybrid-gateway   http://localhost:8080  (GET /statement/ACC-1234?symbol=SCHW)"
echo "    trade-api        http://localhost:8081  (GET /trade?symbol=SCHW&qty=10)"
echo "    pricing-service  http://localhost:8082  (GET /price?symbol=SCHW)"
echo "    account-monolith http://localhost:8083  (GET /account/ACC-1234/balance)"
echo "==> logs in ./logs/   |   stop with ./scripts/stop.sh"

#!/usr/bin/env bash
# End-to-end LOCAL smoke test — no GCP credentials required.
# Proves: apps -> OTLP -> collector -> (stdout), trace propagation, and SSN redaction.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export OTEL_EXPORTER_OTLP_ENDPOINT="http://localhost:4318"
# Fast flush so the test doesn't wait on default 5s/10s batch intervals.
export OTEL_BSP_SCHEDULE_DELAY=1000      # spans flush every 1s
export OTEL_BLRP_SCHEDULE_DELAY=1000     # logs  flush every 1s
export PILOT_METRIC_INTERVAL_MS=2000     # metrics push every 2s
mkdir -p logs

cleanup() {
  ./scripts/stop.sh >/dev/null 2>&1 || true
  [ -n "${COL_PID:-}" ] && kill "$COL_PID" 2>/dev/null || true
}
trap cleanup EXIT

echo "==> starting collector (debug)"
./bin/otelcol-contrib --config otel/collector-debug.yaml > logs/collector-debug.log 2>&1 &
COL_PID=$!
sleep 3

echo "==> starting apps"
./scripts/run-apps.sh >/dev/null

echo "==> waiting for apps to be ready"
ready=0
for _ in $(seq 1 30); do
  if curl -fsS http://localhost:8080/healthz >/dev/null 2>&1 \
     && curl -fsS http://localhost:8083/healthz >/dev/null 2>&1; then ready=1; break; fi
  sleep 0.5
done
[ "$ready" = 1 ] && echo "    apps ready" || echo "    WARN apps not confirmed ready"

echo "==> generating traffic (5 passes)"
for _ in 1 2 3 4 5; do ./.venv/bin/python apps/loadgen.py --once || true; done

echo "==> waiting for collector to flush (spans 1s / logs 1s / metrics 2s + batch)"
sleep 7

LOG=logs/collector-debug.log
pass=0; fail=0
check() { # description pattern
  if grep -Eq "$2" "$LOG"; then echo "  PASS  $1"; pass=$((pass+1)); else echo "  FAIL  $1"; fail=$((fail+1)); fi
}
echo "==> assertions"
check "traces exported"                 "Span #"
check "cloud service present"           "trade-api"
check "on-prem service present"         "account-monolith"
check "hybrid service present"          "hybrid-gateway"
check "logs exported"                   "LogRecord #|Body:"
check "metrics exported"                "pilot.requests|Metric #"
check "SSN was REDACTED"                "REDACTED-SSN"
if grep -q "123-45-6789" "$LOG"; then echo "  FAIL  raw SSN leaked to exporter"; fail=$((fail+1)); else echo "  PASS  no raw SSN reached exporter"; pass=$((pass+1)); fi

echo
echo "==> RESULT: $pass passed, $fail failed   (collector output: $LOG)"
[ "$fail" -eq 0 ]

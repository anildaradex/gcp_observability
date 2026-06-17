"""
hybrid-gateway  (topology: HYBRID, cloud front door + on-prem core)

THIS IS THE HEADLINE DEMO. A single /statement request fans out to:
  - trade-api      (CLOUD)    -> which itself calls pricing-service (CLOUD)
  - account-monolith (ON-PREM)

Because every hop is OTel-instrumented and httpx propagates the trace context, the
result is ONE distributed trace that spans cloud AND on-prem in a single waterfall.
This is the picture that sells the platform: follow a request across the DC<->cloud
boundary in one view — hard to do cleanly with agent-per-host, per-GB-licensed tools.
"""
import os
import time

import httpx
from fastapi import FastAPI, HTTPException

from common.telemetry import setup_telemetry, instrument_fastapi, make_instruments

SERVICE = "hybrid-gateway"
tracer, meter, log = setup_telemetry(SERVICE, environment="hybrid")
m = make_instruments(meter)

TRADE_API_URL = os.getenv("TRADE_API_URL", "http://localhost:8081")
MONOLITH_URL = os.getenv("MONOLITH_URL", "http://localhost:8083")

app = FastAPI(title=SERVICE)
instrument_fastapi(app)


@app.get("/statement/{account_id}")
def statement(account_id: str, symbol: str = "SCHW"):
    start = time.perf_counter()
    m["requests"].add(1, {"service": SERVICE})
    log.info("building hybrid statement account=%s symbol=%s", account_id, symbol)

    with tracer.start_as_current_span("assemble-statement") as span:
        span.set_attribute("account.id", account_id)

        with httpx.Client(timeout=8.0) as client:
            # 1) ON-PREM call: read the account balance from the legacy monolith.
            bal_resp = client.get(f"{MONOLITH_URL}/account/{account_id}/balance")
            bal_resp.raise_for_status()
            balance = bal_resp.json()

            # 2) CLOUD call: place an illustrative trade via the cloud trade-api
            #    (which in turn calls the cloud pricing-service).
            try:
                trade_resp = client.get(f"{TRADE_API_URL}/trade", params={"symbol": symbol, "qty": 5})
                trade_resp.raise_for_status()
                last_trade = trade_resp.json()
            except httpx.HTTPStatusError as exc:
                # A rejected trade shouldn't fail the whole statement — degrade gracefully.
                log.warning("trade leg failed (continuing): %s", exc)
                last_trade = {"status": "unavailable"}

    log.info("statement ready account=%s balance=%.2f", account_id, balance["balance"])
    m["latency_ms"].record((time.perf_counter() - start) * 1000, {"service": SERVICE})
    return {
        "account_id": account_id,
        "balance": balance,          # came from ON-PREM
        "last_trade": last_trade,    # came from CLOUD
        "source": "hybrid-gateway",
    }


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": SERVICE}

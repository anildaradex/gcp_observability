"""
trade-api  (topology: CLOUD, edge microservice)

Represents a cloud-native API service. Receives a trade request, calls the
pricing-service for a quote, "executes" the order, and returns it. Demonstrates
service-to-service tracing *within* the cloud (trade-api -> pricing-service).

It deliberately fails sometimes so you get error traces, error logs, and an error
metric to look at in GCP.
"""
import os
import random
import time

import httpx
from fastapi import FastAPI, HTTPException

from common.telemetry import setup_telemetry, instrument_fastapi, make_instruments

SERVICE = "trade-api"
tracer, meter, log = setup_telemetry(SERVICE, environment="cloud")
m = make_instruments(meter)

PRICING_URL = os.getenv("PRICING_URL", "http://localhost:8082")

app = FastAPI(title=SERVICE)
instrument_fastapi(app)


@app.get("/trade")
def trade(symbol: str, qty: int = 10):
    start = time.perf_counter()
    m["requests"].add(1, {"service": SERVICE, "symbol": symbol})
    log.info("trade request symbol=%s qty=%s", symbol, qty)

    # Call the pricing microservice. Because httpx is instrumented, the trace context
    # is injected into the outbound request and the pricing span joins THIS trace.
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"{PRICING_URL}/price", params={"symbol": symbol})
            resp.raise_for_status()
            price = resp.json()["price"]
    except Exception as exc:  # noqa: BLE001
        m["errors"].add(1, {"service": SERVICE, "reason": "pricing_unavailable"})
        log.error("pricing call failed for %s: %s", symbol, exc)
        raise HTTPException(status_code=502, detail="pricing unavailable") from exc

    # Inject a realistic, intermittent failure (~8%) so there are error traces to study.
    if random.random() < 0.08:
        m["errors"].add(1, {"service": SERVICE, "reason": "risk_check_failed"})
        log.warning("risk check REJECTED order symbol=%s qty=%s", symbol, qty)
        raise HTTPException(status_code=422, detail="risk check failed")

    with tracer.start_as_current_span("execute-order") as span:
        notional = round(price * qty, 2)
        order_id = f"ORD-{random.randint(100000, 999999)}"
        span.set_attribute("trade.symbol", symbol.upper())
        span.set_attribute("trade.qty", qty)
        span.set_attribute("trade.notional", notional)
        span.set_attribute("trade.order_id", order_id)
        time.sleep(random.uniform(0.01, 0.05))

    log.info("executed order=%s symbol=%s notional=%.2f", order_id, symbol, notional)
    m["latency_ms"].record((time.perf_counter() - start) * 1000, {"service": SERVICE})
    return {"order_id": order_id, "symbol": symbol.upper(), "qty": qty, "price": price, "notional": notional}


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": SERVICE}

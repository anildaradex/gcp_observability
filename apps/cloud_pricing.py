"""
pricing-service  (topology: CLOUD, leaf microservice)

Represents a small cloud-native microservice. Returns a quote for a symbol.
This is the deepest service in the call graph, so it's where a trace "bottoms out".
"""
import os
import random
import time

from fastapi import FastAPI

from common.telemetry import setup_telemetry, instrument_fastapi, make_instruments

SERVICE = "pricing-service"
tracer, meter, log = setup_telemetry(SERVICE, environment="cloud")
m = make_instruments(meter)

app = FastAPI(title=SERVICE)
instrument_fastapi(app)

# A toy price book; unknown symbols get a random price.
_BOOK = {"SCHW": 78.0, "AAPL": 212.0, "MSFT": 430.0, "GOOG": 175.0, "NVDA": 120.0}


@app.get("/price")
def price(symbol: str):
    start = time.perf_counter()
    m["requests"].add(1, {"service": SERVICE, "symbol": symbol})

    # A manual child span so you can see custom work inside the auto-created server span.
    with tracer.start_as_current_span("lookup-quote") as span:
        span.set_attribute("trade.symbol", symbol)
        # Simulate a pricing engine doing a little work.
        time.sleep(random.uniform(0.005, 0.04))
        base = _BOOK.get(symbol.upper(), random.uniform(20, 500))
        quote = round(base * random.uniform(0.99, 1.01), 2)
        span.set_attribute("trade.quote", quote)

    log.info("priced %s at %.2f", symbol, quote)
    m["latency_ms"].record((time.perf_counter() - start) * 1000, {"service": SERVICE})
    return {"symbol": symbol.upper(), "price": quote}


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": SERVICE}

"""
account-monolith  (topology: ON-PREM, legacy monolith)

Represents the kind of older, slower, stateful app that makes up most of a large legacy
on-prem estate: an account/statements system talking to a "legacy DB". It is a single
process (a monolith), it is deliberately slower than the cloud services, and it handles
sensitive data.

It also demonstrates the DLP / redaction story from the architecture: the app naively
puts a customer SSN onto a span attribute and into a log line, and the OTel Collector
*redacts* it before it ever reaches Google Cloud. Run the pilot, then look at the trace
attribute / log in Cloud console: the SSN shows as [REDACTED-SSN].
"""
import random
import time

from fastapi import FastAPI

from common.telemetry import setup_telemetry, instrument_fastapi, make_instruments

SERVICE = "account-monolith"
tracer, meter, log = setup_telemetry(SERVICE, environment="on-prem")
m = make_instruments(meter)

app = FastAPI(title=SERVICE)
instrument_fastapi(app)


def _legacy_db_read(account_id: str) -> float:
    """Simulate a slow legacy database/mainframe read."""
    with tracer.start_as_current_span("legacy-db-read") as span:
        span.set_attribute("db.system", "db2")
        span.set_attribute("account.id", account_id)
        time.sleep(random.uniform(0.08, 0.25))  # legacy = slow
        return round(random.uniform(1_000, 250_000), 2)


@app.get("/account/{account_id}/balance")
def balance(account_id: str):
    start = time.perf_counter()
    m["requests"].add(1, {"service": SERVICE})

    bal = _legacy_db_read(account_id)

    # --- Sensitive-data demo. In real life this is exactly the mistake that leaks PII.
    # The collector's redaction processor scrubs it on the way to GCP. ---
    fake_ssn = "123-45-6789"
    span = trace_current_span()
    if span is not None:
        span.set_attribute("customer.ssn", fake_ssn)  # collector will redact this
    log.info("statement balance read account=%s ssn=%s balance=%.2f", account_id, fake_ssn, bal)

    m["latency_ms"].record((time.perf_counter() - start) * 1000, {"service": SERVICE})
    return {"account_id": account_id, "balance": bal, "currency": "USD"}


def trace_current_span():
    from opentelemetry import trace as _t

    span = _t.get_current_span()
    return span if span and span.get_span_context().is_valid else None


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": SERVICE}

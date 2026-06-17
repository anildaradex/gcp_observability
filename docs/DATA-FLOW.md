# Data-Flow Walkthrough — step by step

This is the **learn-it** document. It traces exactly what happens to a single request and to
each telemetry signal (trace, log, metric) as it travels from an app, through OpenTelemetry,
to Google Cloud. Every step cites the real file you can open and read.

Read this with the architecture picture in mind:

```
APPS (OTel SDK)  ──OTLP/HTTP :4318──▶  OTel COLLECTOR  ──googlecloud exporter──▶  GOOGLE CLOUD
  trace/log/metric                      receiver→processors→exporter              Trace / Logging / Monitoring
```

There are **four** moving ideas. Learn them in this order:
1. How a service is wired up (instrumentation) — `apps/common/telemetry.py`
2. How a **trace** is born and crosses service/topology boundaries
3. How a **log** is captured and linked to its trace
4. How a **metric** is recorded and pushed
5. What the **collector** does in the middle (and where redaction happens)
6. How it lands in Google Cloud and how to watch it

---

## 0. The cast (4 services = 3 topologies)

| Service | File | Port | Topology | Role |
|---|---|---|---|---|
| `hybrid-gateway` | `apps/hybrid_gateway.py` | 8080 | hybrid | front door; calls cloud + on-prem |
| `trade-api` | `apps/cloud_trade_api.py` | 8081 | cloud | calls pricing |
| `pricing-service` | `apps/cloud_pricing.py` | 8082 | cloud | leaf (deepest) |
| `account-monolith` | `apps/onprem_monolith.py` | 8083 | on-prem | slow legacy; emits PII |
| `loadgen` | `apps/loadgen.py` | — | — | drives traffic |

The request we'll follow is **`GET /statement/ACC-1234`** on the gateway, because it touches all
three topologies in one shot.

---

## 1. Wiring: what `setup_telemetry()` does (run once per service)

Open **`apps/common/telemetry.py`**. Every service calls `setup_telemetry(name, environment)` at
import time. In ~40 lines it builds the entire pipeline for that process:

1. **Resource** — identity attached to *everything* this service emits:
   `service.name` (e.g. `trade-api`), `service.namespace` (`obs-pilot`), and
   `deployment.environment` (`cloud` / `on-prem` / `hybrid`). This is how you later slice
   "cloud vs on-prem" in GCP.
2. **TracerProvider** + `BatchSpanProcessor` + `OTLPSpanExporter(.../v1/traces)` → spans batch up
   and POST to the collector.
3. **MeterProvider** + `PeriodicExportingMetricReader` + `OTLPMetricExporter(.../v1/metrics)` →
   metrics are *pushed* on a timer (default 10s; `PILOT_METRIC_INTERVAL_MS` overrides).
4. **LoggerProvider** + `BatchLogRecordProcessor` + `OTLPLogExporter(.../v1/logs)`, attached to
   Python's root logger via `LoggingHandler`. Now `logging.info(...)` flows to the collector too.
5. **`HTTPXClientInstrumentor().instrument()`** — the single most important line for distributed
   tracing: it makes every outbound `httpx` call **inject the trace context** (a `traceparent`
   header) automatically.
6. `instrument_fastapi(app)` (called in each service) — makes every *inbound* request create a
   server span and **continue** any incoming `traceparent`.

> Key mental model: **instrument once, re-point the backend forever.** Nothing above mentions
> Google Cloud. The apps only know "OTLP → :4318". Where it ultimately goes is the *collector's*
> decision (§5). That decoupling is the whole point of OpenTelemetry.

---

## 2. The life of a TRACE (the headline: one trace across 3 topologies)

A *trace* = a tree of *spans*. Each span = one unit of work with a start/end, attributes, and a
parent. They all share one `trace_id`; parent/child is linked by `span_id`. Follow the request:

**Step 1 — request arrives at the gateway.**
`GET /statement/ACC-1234` hits `hybrid-gateway`. FastAPI instrumentation creates the **root server
span** (`GET /statement/{account_id}`). `trace_id = T` is minted here.
→ `apps/hybrid_gateway.py`, the `statement()` handler.

**Step 2 — a manual child span.**
The handler opens `with tracer.start_as_current_span("assemble-statement")`. This child span (parent
= the server span, same `trace_id = T`) becomes the "current" span for everything inside the block.

**Step 3 — ON-PREM hop (cross-boundary #1).**
Inside the block it calls `client.get(f"{MONOLITH_URL}/account/{id}/balance")`. Because httpx is
instrumented (§1.5), it:
  - creates a **client span** (child of `assemble-statement`, trace `T`), and
  - injects header `traceparent: 00-T-<client_span_id>-01` into the outbound request.

On the `account-monolith` side, FastAPI instrumentation reads that header and creates its **server
span as a child of the client span** — same `trace_id = T`. The monolith then opens its own
`legacy-db-read` child span. So four spans now share trace `T` across the hybrid→on-prem boundary.
→ `apps/onprem_monolith.py`, `balance()` + `_legacy_db_read()`.

**Step 4 — CLOUD hop (cross-boundary #2), which nests a third service.**
Back in the gateway, it calls `trade-api` the same way (new client span, trace `T`, `traceparent`
injected). `trade-api` continues trace `T`, and *itself* calls `pricing-service` over instrumented
httpx — so `pricing-service` also joins trace `T`.
→ `apps/cloud_trade_api.py` (`trade()`) → `apps/cloud_pricing.py` (`price()`).

**Result:** one `trace_id = T` now spans **hybrid-gateway → account-monolith (on-prem)** *and*
**hybrid-gateway → trade-api → pricing-service (cloud)** — 8-ish spans in one waterfall.

**Step 5 — export.** Each service's `BatchSpanProcessor` batches finished spans and POSTs them to
`http://localhost:4318/v1/traces` (protobuf over HTTP). Spans from *different* services arrive at the
collector independently but carry the same `trace_id`, so the backend stitches them into one trace.

> This is exactly what `scripts/smoke-test.sh` proves: it parses the collector output and confirms a
> single `trace_id` appears under all four service names. That's the "cross-boundary" headline.

---

## 3. The life of a LOG (and why it links to the trace)

**Step 1 — the app logs normally.** In the monolith: `log.info("statement balance read account=%s
ssn=%s ...", ...)`. Plain Python logging — no special API.

**Step 2 — the OTel handler grabs trace context.** `setup_telemetry` attached an OTel `LoggingHandler`
to the root logger. When the log fires *inside* a span, the handler stamps the record with the
**current `trace_id` and `span_id`**. That's the magic that links a log line to the exact span that
produced it.

**Step 3 — export.** `BatchLogRecordProcessor` batches and POSTs to `.../v1/logs`. (It also prints to
your console via a second `StreamHandler`, so you see logs locally too.)

**Step 4 — redaction in transit (see §5).** The log body contains a fake SSN. The collector scrubs it
to `[REDACTED-SSN]` *before* it leaves your machine.

**Step 5 — land in Cloud Logging** under log name `obs-pilot`, with the `trace`/`spanId` fields set →
in the console you can jump from a log line straight to its trace.

---

## 4. The life of a METRIC

**Step 1 — instruments are created once.** `make_instruments(meter)` builds a counter
(`pilot.requests`), a counter (`pilot.errors`), and a histogram (`pilot.request.latency`).
→ bottom of `apps/common/telemetry.py`.

**Step 2 — record in the handler.** Each endpoint calls `m["requests"].add(1, {"service": ...})` and
`m["latency_ms"].record(<ms>, ...)`. The `{...}` are **attributes** (dimensions) you can group by
later. Metrics are *aggregated in-process* (the counter just increments; the histogram buckets).

**Step 3 — push on a timer.** Unlike spans/logs (event-driven), the `PeriodicExportingMetricReader`
wakes every N ms, snapshots the aggregates, and POSTs to `.../v1/metrics`. This is why a brand-new
metric can take up to one interval to appear.

**Step 4 — land in Cloud Monitoring** as time series you can chart and alert on, grouped by `service`
or `deployment_environment`.

---

## 5. What the COLLECTOR does in the middle

Open **`otel/collector-gcp.yaml`**. A collector is always **receivers → processors → exporters**,
wired into per-signal **pipelines**:

- **Receivers** — `otlp` listens on `:4317` (gRPC) and `:4318` (HTTP). This is where all app traffic
  lands.
- **Processors** (run in order):
  - `transform/redact` — OTTL rules that `replace_pattern(...)` any SSN-shaped string in
    `span.attributes["customer.ssn"]` and in `log.body` → `[REDACTED-SSN]`. **This is the DLP/
    "Sensitive Data Protection" idea in miniature**, and it runs *before* export, so raw PII never
    leaves the box. (`scripts/smoke-test.sh` asserts the raw SSN count is 0.)
  - `batch` — groups telemetry for efficient export.
- **Exporters** — `googlecloud` sends **traces→Cloud Trace, metrics→Cloud Monitoring, logs→Cloud
  Logging**. `debug` also prints to stdout so you can watch. (`googlemanagedprometheus` is included,
  commented, as the PromQL/Grafana metrics alternative.)
- **Pipelines** — three of them (traces / metrics / logs), each naming which receivers, processors,
  and exporters apply. Note redaction is wired into the *traces* and *logs* pipelines.

**Two configs, same shape:**
- `collector-debug.yaml` → exporter is `debug` (stdout). **No credentials.** Used to learn + test.
- `collector-gcp.yaml` → exporter is `googlecloud`. Needs Application Default Credentials.

> The leap from this pilot to the production architecture is *only* this file plus the network in
> front of it: the local collector becomes regional **gateway clusters on GKE**, the redaction
> processor becomes full **DLP**, and `googlecloud` can fan out to **BigQuery / Managed Prometheus /
> GCS WORM**. The app code never changes.

---

## 6. Watch it happen

**Locally, no cloud (fastest):**
```bash
./scripts/smoke-test.sh          # starts debug collector + apps + traffic, asserts 8/8
less logs/collector-debug.log    # read raw spans/logs/metrics; search for trace IDs + [REDACTED-SSN]
```

**In Google Cloud (after `./scripts/enable-apis.sh`):** run the collector in `gcp` mode + apps +
loadgen, then:
- **Trace explorer** → open a `hybrid-gateway /statement` trace → see the cloud+on-prem waterfall.
- **Logs Explorer** → `logName="projects/<project>/logs/obs-pilot"` → a monolith line shows
  `[REDACTED-SSN]` and links to its trace.
- **Metrics explorer** → search `pilot` → chart `requests` / `errors` / `latency`, grouped by
  `deployment_environment`.

---

## 7. The one-paragraph summary

Each service is wired once (`telemetry.py`) to emit OTLP. **Traces** form because inbound requests
open server spans and instrumented httpx propagates `traceparent` across every hop — so one request
becomes one trace spanning cloud and on-prem. **Logs** ride along stamped with the current
`trace_id`, so they link to their span. **Metrics** aggregate in-process and push on a timer. The
**collector** receives all three, **redacts PII**, batches, and exports to the three Google Cloud
backends. To go from laptop to enterprise-scale you change the *collector config and the network* —
not the application code.

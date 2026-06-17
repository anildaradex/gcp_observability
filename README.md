# GCP Observability Pilot — hands-on

A small, runnable observability pilot to *understand* how a GCP-native, OpenTelemetry-based
observability platform actually works. Three app topologies (cloud, on-prem, hybrid) emit logs +
metrics + traces through **OpenTelemetry** into **Google Cloud** (Cloud Trace, Cloud Logging, Cloud
Monitoring). No Docker required — the apps are plain Python; a single OTel Collector binary does the
GCP export.

![Pilot architecture](docs/architecture.png)

> 📖 **New here? Read [docs/DATA-FLOW.md](docs/DATA-FLOW.md)** — a step-by-step walkthrough of how a
> request and each signal (trace/log/metric) travels from app → OpenTelemetry → Google Cloud.
> A crisp/zoomable SVG of the diagram is in [`docs/architecture.svg`](docs/architecture.svg).

```
                         ┌──────────────── your laptop ────────────────┐
  CLOUD topology         │                                              │
   ┌─ trade-api ─┐       │                                              │
   │   (8081)    │──┐    │                                              │
   │  pricing    │  │    │   OTLP/HTTP        ┌───────────────────┐     │
   │  (8082)     │  ├────┼──────────────────▶│   OTel Collector  │     │
   └─────────────┘  │    │   :4318           │  (otelcol-contrib)│     │
  ON-PREM topology  │    │                   │  • batch          │     │
   ┌─ account ───┐  │    │                   │  • SSN redaction  │     │
   │  monolith   │──┤    │                   └─────────┬─────────┘     │
   │  (8083)     │  │    │                             │ googlecloud   │
   └─────────────┘  │    └─────────────────────────────┼───────────────┘
  HYBRID topology   │                                  ▼
   ┌─ gateway ───┐  │                  ┌──────────────────────────────────┐
   │  (8080)     │──┘                  │  Cloud Trace · Logging · Monitoring│
   │  calls cloud + on-prem            │      (project: GOOGLE_CLOUD_PROJECT)│
   └─────────────┘                     └──────────────────────────────────┘
```

## The three apps (= the three topologies)

| Topology | Service(s) | Port | What it teaches |
|---|---|---|---|
| **Cloud** | `trade-api` → `pricing-service` | 8081, 8082 | service-to-service tracing within cloud; error traces/metrics (trade-api fails ~8% on purpose) |
| **On-prem** | `account-monolith` | 8083 | a slow legacy monolith; **PII redaction** (it leaks a fake SSN; the collector scrubs it before GCP) |
| **Hybrid** | `hybrid-gateway` | 8080 | **the headline**: one `/statement` request produces a single trace spanning **cloud + on-prem** |

`loadgen` drives continuous, varied traffic so there's always data to look at.

## Run it

### 0. One-time setup
```bash
cd gcp-observability-pilot
./scripts/setup.sh          # creates .venv, installs deps, downloads the collector
```

### 1. Smoke test first (no GCP needed — proves the pipeline locally)
```bash
./scripts/smoke-test.sh
```
This starts the collector in **debug** mode (prints telemetry to stdout), runs the apps + traffic, and asserts that traces/logs/metrics flow and that the **SSN is redacted**. Expect `RESULT: 8 passed, 0 failed`.

### 2. Send it to your real GCP project
```bash
# one-time: enable APIs + log in for Application Default Credentials
./scripts/enable-apis.sh

# then, in three terminals:
./scripts/run-collector.sh gcp     # A: collector -> Cloud Trace/Logging/Monitoring
./scripts/run-apps.sh              # B: the 4 services
./scripts/run-loadgen.sh          # C: traffic   (Ctrl-C to stop)
```
Stop the apps with `./scripts/stop.sh`.

> **Project note:** if `.env` is absent the scripts fall back to `gcloud config get-value project`. Set `GOOGLE_CLOUD_PROJECT` in `.env` to a **dedicated pilot project** rather than a prod one — recommended.

## Where to look in the GCP console (after ~1–2 min of traffic)

- **Trace** → *Trace explorer*: find a `hybrid-gateway` `/statement` trace. Expand the waterfall — you'll see `hybrid-gateway` → `account-monolith` (on-prem) **and** `hybrid-gateway` → `trade-api` → `pricing-service` (cloud) in one trace. **This is the cross-boundary demo.**
- **Logging** → *Logs Explorer*: filter `logName="projects/<project>/logs/obs-pilot"`. Click a log line from `account-monolith` → it shows `[REDACTED-SSN]` (not the raw SSN), and the entry links to its trace.
- **Monitoring** → *Metrics explorer*: search for `pilot/requests`, `pilot/errors`, `pilot/request/latency`. Group by `service` or `deployment_environment` to compare cloud vs on-prem vs hybrid.

## How this maps to the production architecture

| Pilot piece | Production equivalent |
|---|---|
| `telemetry.py` (OTel SDK, OTLP exporters) | Same code you ship — instrument once, re-point the backend |
| local OTel Collector | OTel **gateway** clusters on GKE (regional) |
| `transform/redact` processor | **Sensitive Data Protection / DLP** redaction in the pipeline |
| `googlecloud` exporter | Cloud Trace / Logging / Monitoring; swap to **`googlemanagedprometheus`** for PromQL/Grafana metrics (commented in `otel/collector-gcp.yaml`) |
| running on one laptop | on-prem agents → **Dedicated Interconnect** → gateway; the OTLP config is identical |
| viewing in GCP console | **Grafana** as the single pane (see `grafana/`) |

## Keep Grafana (optional)
`grafana/README.md` shows how to point Grafana at these GCP backends via the Google Cloud Monitoring data source — so you can preview the "keep Grafana, change the backend" story.

## Cost note
Trace/log/metric ingest for a trickle of pilot traffic is effectively free (well within Cloud Trace's free span allotment, Logging's 50 GB/project/mo free tier, and Monitoring's free custom-metric allowance). Turn off `run-loadgen.sh` when you're done.

## Troubleshooting
- **`collector not found`** → run `./scripts/setup.sh`.
- **Nothing in GCP** → did you run `./scripts/enable-apis.sh` (APIs + ADC)? Check the collector terminal for export errors; check `logs/*.log`.
- **Port already in use** → another process holds 8080-8083 or 4318; stop it or edit ports in `scripts/run-apps.sh`.
- **Python issues** → setup uses Python 3.13; `PYTHON=python3.13 ./scripts/setup.sh` to force it.

## Layout
```
apps/            # 4 FastAPI services + shared telemetry.py + loadgen
otel/            # collector configs: collector-debug.yaml, collector-gcp.yaml
scripts/         # setup, run-*, smoke-test, stop
grafana/         # optional: point Grafana at GCP
```

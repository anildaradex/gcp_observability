"""
Shared OpenTelemetry setup for the pilot.

Every service calls `setup_telemetry(name, environment)` once at startup. We export
all three signals (traces, metrics, logs) over OTLP/HTTP to a local OpenTelemetry
Collector (default http://localhost:4318). The collector then forwards everything to
Google Cloud (Cloud Trace / Cloud Monitoring / Cloud Logging).

Why OTLP/HTTP and not gRPC: the HTTP exporter uses `requests` and avoids pulling in
`grpcio`, which is painful to build on brand-new Python versions / Apple Silicon. The
collector speaks both, so this costs us nothing.

This is the SAME instrumentation you would ship to production. To move from this local
pilot to a real on-prem/cloud deployment you change *only* the collector's exporter
config and the OTLP endpoint env var — never the application code. That is the whole
point of OpenTelemetry: instrument once, re-point the backend forever.
"""
import logging
import os

from opentelemetry import metrics, trace
from opentelemetry.sdk.resources import Resource

# Traces
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

# Metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter

# Logs
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter

# Auto-instrumentation
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318").rstrip("/")


def setup_telemetry(service_name: str, environment: str):
    """Configure traces, metrics, and logs. Returns (tracer, meter, logger)."""
    resource = Resource.create(
        {
            "service.name": service_name,
            "service.namespace": "obs-pilot",
            # This is how each of the 3 topologies labels itself. In Cloud Trace /
            # Logging / Monitoring you can slice by deployment.environment to compare
            # cloud vs on-prem vs hybrid.
            "deployment.environment": environment,  # "cloud" | "on-prem" | "hybrid"
        }
    )

    # ---- Traces -> OTLP/HTTP -> collector -> Cloud Trace ----
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{OTLP_ENDPOINT}/v1/traces"))
    )
    trace.set_tracer_provider(tracer_provider)

    # ---- Metrics -> OTLP/HTTP -> collector -> Cloud Monitoring ----
    # Push interval is configurable so the smoke test can get fast feedback.
    metric_interval = int(os.getenv("PILOT_METRIC_INTERVAL_MS", "10000"))
    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{OTLP_ENDPOINT}/v1/metrics"),
        export_interval_millis=metric_interval,
    )
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[metric_reader]))

    # ---- Logs -> OTLP/HTTP -> collector -> Cloud Logging ----
    # The OTel LoggingHandler attaches the *current* trace_id/span_id to every log
    # record, so Cloud Logging entries link straight to the matching Cloud Trace span.
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(OTLPLogExporter(endpoint=f"{OTLP_ENDPOINT}/v1/logs"))
    )
    otel_handler = LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
    # Root logger -> both the OTel handler (to GCP) and the console (so you see it locally).
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        handlers=[otel_handler, logging.StreamHandler()],
    )

    # ---- Auto-instrument the outbound HTTP client so traces propagate across services
    # (this is what makes the hybrid cross-boundary trace stitch together). ----
    HTTPXClientInstrumentor().instrument()

    logger = logging.getLogger(service_name)
    logger.info("telemetry initialized: service=%s env=%s otlp=%s", service_name, environment, OTLP_ENDPOINT)
    return trace.get_tracer(service_name), metrics.get_meter(service_name), logger


def instrument_fastapi(app):
    """Create a server span for every incoming request and continue any inbound trace."""
    FastAPIInstrumentor.instrument_app(app)


def make_instruments(meter):
    """Standard request instruments every service records. Returns a dict."""
    return {
        "requests": meter.create_counter(
            "pilot.requests", unit="1", description="Total requests handled"
        ),
        "errors": meter.create_counter(
            "pilot.errors", unit="1", description="Total errored requests"
        ),
        "latency_ms": meter.create_histogram(
            "pilot.request.latency", unit="ms", description="Request latency"
        ),
    }

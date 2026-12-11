"""
OpenTelemetry tracing: one trace per request, with child spans for rate limit, budget,
and every provider attempt. Sent to Jaeger (UI at http://localhost:16686).

Turned OFF unless OTEL_ENABLED=true in .env, so the gateway runs fine without Jaeger.
Privacy: request/response BODIES are never recorded - only routes, timings, status codes.
"""
import logging

from fastapi import FastAPI
from opentelemetry import trace

from app.core.config import get_settings

logger = logging.getLogger("modelflow")

# Safe to use everywhere: if tracing is off this is a no-op tracer that costs ~nothing
tracer = trace.get_tracer("modelflow")


def setup_tracing(app: FastAPI, http_client) -> None:
    s = get_settings()
    if not s.otel_enabled:
        return

    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "modelflow-gateway"}))
    # Batch = spans are sent in the background; a slow/down Jaeger never slows requests
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=s.otel_endpoint)))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")
    HTTPXClientInstrumentor.instrument_client(http_client)  # spans for every provider HTTP call
    logger.info("OpenTelemetry tracing enabled -> %s", s.otel_endpoint)

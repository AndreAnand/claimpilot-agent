"""OpenTelemetry tracing (vendor-neutral). Exported over OTLP/HTTP when an endpoint is configured.

- Local: Phoenix (single container) at http://phoenix:6006 → set OTEL_EXPORTER_OTLP_ENDPOINT.
- Later: any OTLP backend (Langfuse, Grafana Tempo, Datadog...) with no code change.
No endpoint → no-op tracer, zero overhead. Span attributes follow OpenInference conventions
so Phoenix shows CHAIN / TOOL / LLM spans natively. No payloads with personal data are recorded:
inputs are IDs, outputs are sizes and decisions.
"""
from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace

KIND = "openinference.span.kind"
_configured = False


def setup() -> None:
    global _configured
    if _configured:
        return
    _configured = True
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").rstrip("/")
    if not endpoint:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.name": "claimpilot-agent",
                                "openinference.project.name": os.getenv("TRACE_PROJECT", "claimpilot")})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")))
    trace.set_tracer_provider(provider)


def tracer() -> trace.Tracer:
    setup()
    return trace.get_tracer("claimpilot.agent")


@contextmanager
def span(name: str, kind: str = "CHAIN", **attrs) -> Iterator[trace.Span]:
    with tracer().start_as_current_span(name) as s:
        s.set_attribute(KIND, kind)
        for k, v in attrs.items():
            if v is not None:
                s.set_attribute(k, v if isinstance(v, (str, bool, int, float)) else str(v))
        yield s


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None

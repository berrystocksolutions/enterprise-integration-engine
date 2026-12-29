from __future__ import annotations

import json
import sys
from typing import Any


def configure_local_tracing(service_name: str) -> tuple[Any, Any]:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    current_provider = trace.get_tracer_provider()
    if type(current_provider).__name__ != "ProxyTracerProvider":
        raise RuntimeError("an OpenTelemetry provider is already configured in this process")
    exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource({"service.name": service_name}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return provider, exporter


def write_span_summary(exporter: Any) -> None:
    spans = [
        {
            "name": span.name,
            "trace_id": format(span.context.trace_id, "032x"),
            "attributes": dict(span.attributes),
            "status": span.status.status_code.name,
        }
        for span in exporter.get_finished_spans()
    ]
    sys.stderr.write(json.dumps({"local_spans": spans}, sort_keys=True) + "\n")

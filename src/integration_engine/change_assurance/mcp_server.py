from __future__ import annotations

import os
from typing import Any

from mcp.server.fastmcp import FastMCP

from integration_engine.change_assurance.runtime import build_service
from integration_engine.change_assurance.tracing import configure_local_tracing, write_span_summary


def create_server(*, agent_token: str, service: Any | None = None) -> FastMCP:
    if not agent_token:
        raise ValueError("CHANGE_ASSURANCE_AGENT_TOKEN is required")
    assurance = service or build_service(agent_token=agent_token, operator_token=None)
    server = FastMCP("Berrystock Synthetic Change Assurance")

    @server.tool()
    def inspect_infrastructure(correlation_id: str) -> dict[str, Any]:
        """Discover synthetic Cloudflare, AWS, and Azure state and report drift."""
        return assurance.inspect_infrastructure(
            agent_token=agent_token,
            correlation_id=correlation_id,
        )

    @server.tool()
    def propose_remediation(
        correlation_id: str,
        idempotency_key: str,
        operations: list[dict[str, Any]],
        rationale: str,
    ) -> dict[str, Any]:
        """Submit a proposed change; this tool cannot approve or execute it."""
        plan, replayed = assurance.propose_change(
            agent_token=agent_token,
            correlation_id=correlation_id,
            idempotency_key=idempotency_key,
            operations=operations,
            rationale=rationale,
        )
        return {"plan": plan.model_dump(mode="json"), "replayed": replayed}

    return server


def main() -> None:
    agent_token = os.environ.get("CHANGE_ASSURANCE_AGENT_TOKEN", "")
    tracing = None
    if os.environ.get("CHANGE_ASSURANCE_TRACE_ENABLED", "").lower() in {"1", "true", "yes"}:
        tracing = configure_local_tracing("berrystock-change-assurance-mcp")
    try:
        create_server(agent_token=agent_token).run()
    finally:
        if tracing:
            provider, exporter = tracing
            write_span_summary(exporter)
            provider.shutdown()


if __name__ == "__main__":
    main()

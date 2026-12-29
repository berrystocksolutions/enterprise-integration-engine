from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from integration_engine.change_assurance.identity import TokenAuthenticator
from integration_engine.change_assurance.runtime import DEMO_ROOT, REPOSITORY_ROOT
from integration_engine.change_assurance.service import ChangeAssuranceService
from integration_engine.change_assurance.tracing import configure_local_tracing, write_span_summary


def _structured(result: Any) -> dict[str, Any]:
    content = getattr(result, "structuredContent", None)
    if isinstance(content, dict):
        return content
    for item in getattr(result, "content", []):
        if getattr(item, "type", None) == "text":
            value = json.loads(item.text)
            if isinstance(value, dict):
                return value
    raise RuntimeError("MCP tool returned no structured object")


async def run_demo(*, approve_synthetic: bool, rollback_synthetic: bool) -> dict[str, Any]:
    tracing_provider, tracing_exporter = configure_local_tracing(
        "berrystock-change-assurance-demo"
    )
    try:
        return await _run_demo(
            approve_synthetic=approve_synthetic,
            rollback_synthetic=rollback_synthetic,
            tracing_exporter=tracing_exporter,
        )
    finally:
        write_span_summary(tracing_exporter)
        tracing_provider.shutdown()


async def _run_demo(
    *,
    approve_synthetic: bool,
    rollback_synthetic: bool,
    tracing_exporter: Any,
) -> dict[str, Any]:
    agent_token = secrets.token_urlsafe(32)
    operator_token = secrets.token_urlsafe(32)
    correlation_id = "demo-" + secrets.token_hex(8)
    idempotency_key = "change-" + secrets.token_hex(8)
    with tempfile.TemporaryDirectory(prefix="change-assurance-") as directory:
        database_path = Path(directory) / "assurance.sqlite3"
        environment = os.environ.copy()
        environment.update(
            {
                "CHANGE_ASSURANCE_AGENT_TOKEN": agent_token,
                "CHANGE_ASSURANCE_DB": str(database_path),
                "CHANGE_ASSURANCE_CONFIG": str(DEMO_ROOT / "fixtures" / "offline.yaml"),
                "CHANGE_ASSURANCE_DESIRED": str(DEMO_ROOT / "desired.yaml"),
                "CHANGE_ASSURANCE_POLICY": str(DEMO_ROOT / "policy.rego"),
                "CHANGE_ASSURANCE_TRACE_ENABLED": "true",
            }
        )
        server = StdioServerParameters(
            command=sys.executable,
            args=["-m", "integration_engine.change_assurance.mcp_server"],
            env=environment,
            cwd=str(REPOSITORY_ROOT),
        )
        async with stdio_client(server) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = await session.list_tools()
                tool_names = [tool.name for tool in tools.tools]
                if set(tool_names) != {"inspect_infrastructure", "propose_remediation"}:
                    raise RuntimeError("unexpected change-assurance MCP tool surface")
                discovery_result = await session.call_tool(
                    "inspect_infrastructure",
                    {"correlation_id": correlation_id},
                )
                discovery = _structured(discovery_result)
                drift_items = discovery["drift"]["items"]
                operations = [
                    {
                        "provider": item["actual"]["provider"],
                        "kind": item["actual"]["kind"],
                        "resource_id": item["actual"]["id"],
                        "before_attributes": item["actual"]["attributes"],
                        "after_attributes": item["desired"]["attributes"],
                    }
                    for item in drift_items
                    if item["status"] == "changed"
                ]
                proposal_result = await session.call_tool(
                    "propose_remediation",
                    {
                        "correlation_id": correlation_id,
                        "idempotency_key": idempotency_key,
                        "operations": operations,
                        "rationale": "Deterministic synthetic demo client proposes approved guardrail changes.",
                    },
                )
                proposal = _structured(proposal_result)["plan"]

        service = ChangeAssuranceService(
            config_path=DEMO_ROOT / "fixtures" / "offline.yaml",
            desired_path=DEMO_ROOT / "desired.yaml",
            database_path=database_path,
            policy_path=DEMO_ROOT / "policy.rego",
            authenticator=TokenAuthenticator(
                agent_token=None,
                operator_token=operator_token,
            ),
        )
        output: dict[str, Any] = {
            "tool_names": tool_names,
            "agent_type": "deterministic synthetic MCP client; no model inference",
            "discovered_resource_count": len(discovery["actual"]["resources"]),
            "drift_count": len(drift_items),
            "proposal_id": proposal["plan_id"],
            "proposal_digest": proposal["digest"],
            "policy_revision": proposal["policy_revision"],
            "approval": "not performed",
            "dry_run": None,
            "execution": None,
            "rollback": None,
        }
        if approve_synthetic:
            service.decide(
                operator_token=operator_token,
                plan_id=proposal["plan_id"],
                approved=True,
                reason="Explicit approval for the isolated synthetic demonstration.",
            )
            output["approval"] = "synthetic operator approved"
            output["dry_run"] = service.dry_run(
                operator_token=operator_token,
                plan_id=proposal["plan_id"],
            )
            executed = service.execute(
                operator_token=operator_token,
                plan_id=proposal["plan_id"],
            )
            output["execution"] = executed.model_dump(mode="json")
            if rollback_synthetic:
                rolled_back = service.rollback(
                    operator_token=operator_token,
                    plan_id=proposal["plan_id"],
                    confirmation_digest=proposal["digest"],
                )
                output["rollback"] = rolled_back.model_dump(mode="json")
            output["audit_event_count"] = len(service.audit_events(proposal["plan_id"]))
        output["local_trace_span_count"] = len(tracing_exporter.get_finished_spans())
        return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--approve-synthetic",
        action="store_true",
        help="approve and execute only the isolated synthetic fixture plan",
    )
    parser.add_argument(
        "--rollback-synthetic",
        action="store_true",
        help="also restore the captured synthetic baseline after execution",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(
                run_demo(
                    approve_synthetic=args.approve_synthetic,
                    rollback_synthetic=args.rollback_synthetic,
                )
            ),
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

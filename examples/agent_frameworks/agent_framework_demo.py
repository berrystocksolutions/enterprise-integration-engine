"""Local LangGraph and PydanticAI demonstration using a deterministic test model."""

import asyncio
import os
from typing import Literal

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from pydantic import TypeAdapter
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from typing_extensions import TypedDict

from integration_engine.mcp_server.server import _DemoCloudProvider


class DemoState(TypedDict, total=False):
    enable_draft: bool
    diagnostics: dict[str, str]
    outcome: str
    draft: str


def collect_diagnostics(state: DemoState) -> DemoState:
    provider = _DemoCloudProvider()
    resources = provider.discover_resources(["example-service"])
    return {"diagnostics": provider.get_diagnostics(resources)}


def choose_next(state: DemoState) -> Literal["draft", "skip"]:
    return "draft" if state.get("enable_draft", False) else "skip"


async def draft_summary(state: DemoState) -> DemoState:
    agent = Agent(
        TestModel(custom_output_text="Synthetic diagnostics require human review."),
        instructions="Draft a short summary of synthetic diagnostics.",
    )
    result = await agent.run(f"Synthetic diagnostics: {state['diagnostics']}")
    return {"outcome": "drafted", "draft": result.output}


def skip_summary(state: DemoState) -> DemoState:
    return {"outcome": "skipped", "draft": ""}


async def run_demo(*, enable_draft: bool) -> DemoState:
    if "PYDANTIC_AI_NO_VERSION_CHECK" not in os.environ:
        raise RuntimeError("Set PYDANTIC_AI_NO_VERSION_CHECK=1 for this offline demo")
    graph = StateGraph(DemoState)
    graph.add_node("collect", collect_diagnostics)
    graph.add_node("draft", draft_summary)
    graph.add_node("skip", skip_summary)
    graph.add_edge(START, "collect")
    graph.add_conditional_edges("collect", choose_next)
    graph.add_edge("draft", END)
    graph.add_edge("skip", END)
    with tracing_context(enabled=False):
        result = await graph.compile().ainvoke({"enable_draft": enable_draft})
    return TypeAdapter(DemoState).validate_python(result)


if __name__ == "__main__":
    print(asyncio.run(run_demo(enable_draft=True)))

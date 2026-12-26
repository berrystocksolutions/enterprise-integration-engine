# LangGraph and PydanticAI: local simulated workflow

This example routes synthetic infrastructure diagnostics through
[LangGraph](https://docs.langchain.com/oss/python/langgraph/quickstart)'s
conditional graph. When drafting is enabled, a PydanticAI agent uses its
deterministic [TestModel](https://pydantic.dev/docs/ai/guides/testing/) to
produce a fixed response. No AI model, external service, infrastructure write
or ticket creation is involved.

An enterprise use case is validating orchestration and a data-processing gate
before connecting a reviewed model and an authenticated approval system.
The demonstration's boolean is **not** an identity or authorization control.

## Run and test

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[agent-frameworks-demo,dev]'
PYDANTIC_AI_NO_VERSION_CHECK=1 .venv/bin/python -m pytest -o addopts= examples/agent_frameworks/test_agent_framework_demo.py
PYDANTIC_AI_NO_VERSION_CHECK=1 .venv/bin/python examples/agent_frameworks/agent_framework_demo.py
```

Tests cover both graph branches while blocking network connections. LangSmith
tracing is disabled for this demo even if enabled in the environment. The
explicit environment variable disables PydanticAI's version-check request.

## Security and governance

All data and the model response are synthetic. TestModel does not evaluate
model quality. A production design needs authenticated approvals, bounded tools,
data protection, output validation, audit, cost controls and an independently
reviewed trust boundary. This example does not implement those controls or
represent a live agent deployment.

# Enterprise Integration Engine

<!-- mcp-name: io.github.berrystocksolutions/enterprise-integration-engine -->

A production-oriented, vendor-neutral integration and workflow orchestration platform for connecting engineering knowledge systems, multi-cloud infrastructure, and enterprise IT service management workflows.

Model Context Protocol (MCP) is supported as one of the integration protocols for AI-driven operational workflows.

This project is not a chatbot. It provides governed enterprise integration capabilities with policy enforcement, explicit approvals for writes, and evidence-backed workflow execution.

## Release status

- Release candidate: `v0.2.1`
- Support level: engineering reference implementation
- Production claim: not production-certified
- Repository status: `v0.2.1` release candidate

## Verified vs simulated behavior

- Live-verified integrations in this repository:
  - MCP server runtime using the official Python MCP SDK
  - Local Markdown knowledge provider
  - Workflow state machine, approval gate, and audit events
- Conditionally live when environment credentials are provided:
  - AWS read-only discovery via Boto3
  - Azure read-only discovery via Azure Identity and Resource SDK
  - ServiceNow or Freshservice search/create operations
  - GitHub Markdown journal retrieval and update
- Adapter implementations present but not live-validated in CI:
  - Confluence REST, SharePoint/Graph, generic knowledge REST
  - Cloudflare discovery adapter
- Simulated behavior in default demo path:
  - Cloud discovery responses and ITSM ticket IDs from demo providers in the MCP server bootstrap

## Runtime configuration model

The MCP tool surface includes `get_runtime_capabilities`, which reports whether each integration path is running in live, local, or simulated mode.

Key environment controls:

- `KNOWLEDGE_BACKEND=local|github`
- `AWS_LIVE_DISCOVERY_ENABLED=true`
- `AZURE_LIVE_DISCOVERY_ENABLED=true` and `AZURE_SUBSCRIPTION_ID`
- `SERVICENOW_LIVE_ENABLED=true` or `FRESHSERVICE_LIVE_ENABLED=true`
- `APPROVAL_TOKEN` and `APPROVAL_SCOPE`
- `EIE_ALLOWED_HOSTS` for explicit endpoint allowlisting

## CI policy

GitHub Actions enforces:

- Ruff
- mypy
- pytest
- pip-audit
- Gitleaks (working tree and git history)
- MCP stdio end-to-end demonstration (`scripts/mcp_e2e_demo.py`)

## Key capabilities

- Knowledge integrations:
  - Local Markdown journals
  - Confluence REST adapter
  - SharePoint and Microsoft Graph adapter
  - Generic REST adapter
- Infrastructure integrations:
  - Azure (SDK-first, constrained read-only discovery)
  - AWS (Boto3, read-only discovery)
  - Cloudflare REST API (read-only)
- ITSM integrations:
  - ServiceNow REST adapter
  - Freshservice REST adapter
  - Incident search and duplicate detection
  - Draft and approved create flows
  - Change request drafting
- Workflow controls:
  - Explicit workflow states
  - Correlation IDs and idempotency keys
  - Approval gate before external writes
  - Evidence model and full audit events
- Synthetic change assurance:
  - Offline MVIA discovery and drift for Cloudflare, AWS, and Azure fixtures
  - Agent-only MCP discovery/proposal tools; no model-facing approval or execution tool
  - Distinct operator credential, plan-digest-bound approval, and fail-closed OPA policy
  - SQLite-backed synthetic state, proposal, approval, execution, rollback, and audit records
  - Dry-run, idempotent execution, transaction rollback, and post-change drift verification
  - Optional local OpenTelemetry spans correlated with audit records

## Synthetic change-assurance demonstration

This capability runs only against the packaged offline synthetic fixtures.
Its provider mode is checked at startup;
the MCP surface cannot select live providers. The MCP client can inspect and
propose, while a separately authenticated operator uses the local CLI to decide,
dry-run, execute, or roll back. The demonstration client is deterministic and
does not claim to perform model inference. Connect an approved MCP-capable model
host when AI-assisted analysis is needed; its proposal remains untrusted input.

The demo requires the free Open Policy Agent CLI (`opa`). Install the repository
dependencies and optional local tracing SDK:

```bash
brew install opa
python3 -m venv .venv
.venv/bin/pip install -e '.[dev,observability-demo]'
```

Run the end-to-end synthetic demonstration:

```bash
.venv/bin/python scripts/change_assurance_demo.py --approve-synthetic --rollback-synthetic
```

The explicit flags approve and roll back only the temporary synthetic fixture
plan. The demo uses a temporary SQLite database and random in-process
credentials; it does not contact cloud APIs, write customer infrastructure,
export telemetry, or retain state after exit. For a persistent local run, set
`CHANGE_ASSURANCE_DB`, `CHANGE_ASSURANCE_CONFIG`,
`CHANGE_ASSURANCE_DESIRED`, and `CHANGE_ASSURANCE_POLICY`; use separate
`CHANGE_ASSURANCE_AGENT_TOKEN` and `CHANGE_ASSURANCE_OPERATOR_TOKEN` values.
Never pass operator credentials to the MCP host.

The agent-side server exposes only `inspect_infrastructure` and
`propose_remediation`. Configure a fresh 32+ character token in the MCP host's
server environment; the tool calls do not carry credentials:

```bash
export CHANGE_ASSURANCE_AGENT_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
.venv/bin/change-assurance-mcp
```

Operator actions are out-of-band from the model-facing MCP tool surface:

```bash
export CHANGE_ASSURANCE_OPERATOR_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
PLAN_ID="copy-the-plan-id-from-the-MCP-proposal"
PLAN_DIGEST="copy-the-digest-from-the-MCP-proposal"
.venv/bin/change-assurance decide "$PLAN_ID" --decision approve --reason "Reviewed synthetic plan"
.venv/bin/change-assurance dry-run "$PLAN_ID"
.venv/bin/change-assurance execute "$PLAN_ID"
.venv/bin/change-assurance rollback "$PLAN_ID" --confirm-digest "$PLAN_DIGEST"
```

Keep the operator token in a separate trusted process environment and do not
put it in MCP client configuration.

The initial paid-pilot concept is a fixed-scope validation in one customer-owned
non-production environment: normalize agreed resources across up to three
providers, detect drift, generate policy-checked proposals, capture human
approval, dry-run, validate one synthetic or customer-approved test change,
exercise rollback, and deliver correlated audit/tracing evidence. Acceptance
measures include complete inventory of the agreed scope, fail-closed
unauthorized and stale-plan tests, exactly-once duplicate handling, verified
post-change state, and exact baseline restoration after rollback. Pricing,
schedule, production access, and contractual terms are not approved.

This is an experimental reference capability, not production-ready or a
certified control. Production blockers include enterprise identity and
revocation, tenant isolation, independent policy administration, durable
concurrent execution locks, tamper-evident audit retention, provider-specific
change validation, deployment controls, production-grade rollback semantics,
security review, and customer acceptance. Synthetic SQLite transactions do not
provide atomicity or rollback guarantees for real multi-cloud APIs.

## Security model

- Read-only cloud operations by default.
- Strict parameter validation through Pydantic models.
- No arbitrary command execution surfaces.
- SSRF prevention on remote endpoints.
- Prompt-injection-resistant handling of untrusted journal or ticket text.
- Structured logs with sensitive value redaction.
- Approval enforcement is server-side, not prompt-based.

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/mypy src
```

Run the integration server over stdio:

```bash
.venv/bin/enterprise-integration-engine
```

The optional streamable HTTP transport requires a bearer token on every request
and binds to loopback only. Keep it private; see [SECURITY.md](SECURITY.md).

## Validation gate

```bash
gitleaks detect --source . --no-git --report-format sarif --report-path gitleaks-working-tree.sarif
gitleaks git . --report-format sarif --report-path gitleaks-history.sarif
.venv/bin/python -m pip_audit
.venv/bin/python -m ruff check .
.venv/bin/python -m mypy src tests
.venv/bin/python -m pytest
```

## Reproducible MCP demonstration

1. Prepare a synthetic journal entry in `examples/journals/sample_incident.md`.
2. Run the server over stdio:

```bash
.venv/bin/enterprise-integration-engine
```

3. Execute the reproducible client/server demo:

```bash
.venv/bin/python scripts/mcp_e2e_demo.py
```

4. The demo client session:
  - lists tools
  - calls `get_runtime_capabilities`
  - invokes `run_reference_workflow`

5. The workflow invocation uses:
  - a synthetic correlation context
  - `journal_id=sample_incident`
  - `cloud_target` from `DEMO_CLOUD_TARGET` (`aws` or `azure`)
  - `ticket_system` from `DEMO_TICKET_SYSTEM` (`servicenow` or `freshservice`)
  - `ticket_kind=incident`
  - a runtime approval token injected into both server environment and request payload

Expected outcome:

- Tool discovery returns `run_reference_workflow` and `get_runtime_capabilities`.
- Runtime capabilities output explicitly identifies live vs simulated integrations.
- Invocation returns workflow states, evidence, and a simulated ticket reference.
- The journal file is updated with correlation and ticket reference audit details.
- JSON evidence is written to `artifacts/mcp_e2e_demo_result.json`.

For a separate local policy-as-code example, see
[OPA ITSM authorization](examples/authorization/README.md). It evaluates synthetic
inputs only; it is not connected to the workflow engine or a production identity system.
For a loopback-only A2A demonstration using the simulated cloud provider, see
[A2A simulated diagnostics](examples/a2a/README.md).
For local, privacy-conscious workflow tracing, see
[OpenTelemetry demonstration](examples/observability/README.md).
For synthetic diagnostics using a local Ollama model, see
[local inference demonstration](examples/local_inference/README.md).
For a synthetic LangGraph and PydanticAI orchestration example, see
[agent frameworks demonstration](examples/agent_frameworks/README.md).

## Live interoperability demonstration

To execute live operations within explicit boundaries:

```bash
export AWS_LIVE_DISCOVERY_ENABLED=true
export AWS_REGION=eu-west-2
export AZURE_LIVE_DISCOVERY_ENABLED=true
export AZURE_SUBSCRIPTION_ID=<your-subscription-id>
export SERVICENOW_LIVE_ENABLED=true
export SERVICENOW_BASE_URL=https://<instance>.service-now.com
export SERVICENOW_TOKEN=<token>
export EIE_ALLOWED_HOSTS=<instance>.service-now.com
export APPROVAL_TOKEN=<approved-token>
export APPROVAL_SCOPE=servicenow
export DEMO_CLOUD_TARGET=aws
export DEMO_TICKET_SYSTEM=servicenow
.venv/bin/python scripts/mcp_e2e_demo.py
```

The demonstration remains read-only for cloud providers. External write operation scope is limited to ITSM ticket creation and requires explicit approval.

## Reference workflow

1. Retrieve engineering journal entry.
2. Extract apps and infrastructure identifiers.
3. Discover Azure or AWS resources.
4. Map dependencies.
5. Retrieve config and telemetry.
6. Search existing incidents.
7. Build evidence-backed assessment.
8. Draft incident or change request.
9. Require explicit approval for external write.
10. Submit approved ticket or prevent duplicate creation when an existing incident is found.
11. Update journal with ticket reference.
12. Persist full audit trail.

## Current limitations

- Default runtime uses in-process demo cloud and ITSM providers for reproducible behavior.
- No background worker, distributed lock, or persistent audit database in this version.
- No live credentialed integration tests run in public CI.
- AWS live-mode execution depends on valid local AWS authentication; the recorded live attempt in this release failed because the local SSO refresh token was expired.
- Gitleaks history scan depends on local commit history being present.

## Additional documentation

- `docs/ARCHITECTURE.md`
- `docs/COPILOT_MCP.md`
- `docs/INTEGRATION_RESULTS.md`

## Consultancy enquiries

For a governed enterprise AI, cloud, knowledge or ITSM integration pilot, [Berrystock Solutions](https://berrystocksolutions.co.uk/mcp-integration/) offers independent enterprise engineering consultancy. Each implementation requires an agreed scope, access boundaries and environment-specific validation. This reference implementation is not a production-certified product.

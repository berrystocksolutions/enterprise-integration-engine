# Changelog

All notable changes to this project are documented in this file.

## [0.2.5] - 2027-01-01

### Distribution
- Targeted MCP Registry publication to the authenticated `io.github.berkeleyo` personal namespace.

## [0.2.4] - 2027-01-01

### Distribution
- Added MCP Registry package ownership metadata to the public package README.

## [0.2.3] - 2027-01-01

### Fixed
- Replaced the unavailable MVIA application wrapper import with the public 0.1.0 discovery service API.
- Added a verified public-index clean-install compatibility check.

## [0.2.2] - 2027-01-01

### Changed
- Replaced the direct Git dependency with the public PyPI MVIA package dependency so the wheel and source distribution meet PyPI metadata rules.
- Preserved the approved synthetic change-assurance and MCP boundaries.

## [0.2.1] - 2026-12-29

### Added
- Synthetic cross-cloud change-assurance capability for offline AWS, Azure and Cloudflare drift.
- MCP discovery and proposal tools with a separate operator approval and execution CLI.
- Plan-digest approvals, OPA policy evaluation, SQLite audit state, dry-run, rollback and local tracing.
- Packaged policy and offline fixtures for wheel and clean-install execution.

### Changed
- Policy evaluation now evaluates an immutable temporary snapshot of the exact policy bytes used for the revision digest.
- Synthetic test fixtures and HTTP provider cleanup no longer leave SQLite or test resources open.

### Security
- Working-tree and Git-history Gitleaks scans are clean.
- The 135M Ollama model is not tool-calling capable and remains unsuitable for MCP interoperability validation.
- The implementation remains synthetic-only; no live provider write or customer infrastructure change is included.

## [0.2.0] - 2026-12-02

### Added
- Environment-driven live integration routing for knowledge, cloud, and ITSM providers.
- GitHub Markdown knowledge provider for credentialed journal retrieval and optional controlled updates.
- MCP tool `get_runtime_capabilities` for explicit live/local/simulated runtime reporting.
- Copilot MCP setup guide and sample configuration.
- Integration results log template with recorded branch demonstration outcomes.
- Expanded adapter and runtime tests to validate live integration paths under mocked boundaries.

### Changed
- Workflow engine now routes cloud and ITSM operations based on request target (`cloud_target`, `ticket_system`).
- Ticket draft descriptions now include resource identifiers and diagnostic evidence keys.
- Demonstration script now classifies workflow outcomes and integration modes in output artifacts.
- Project version finalized at `0.2.0`.

### Security
- Approval gating remains mandatory for external write operations.
- Runtime endpoint boundaries remain host-allowlist constrained via policy controls.

## [0.1.0] - 2026-12-02

### Added
- Independent repository layout under `enterprise-integration-engine`.
- Reproducible MCP client/server demonstration script at `scripts/mcp_e2e_demo.py`.
- Expanded automated tests for approval enforcement, duplicate prevention, integration failures, and MCP auth guardrails.

### Changed
- Internal Python package renamed from `orchestrator` to `integration_engine`.
- Project script entrypoint updated to `enterprise-integration-engine`.
- README updated with release status, validated scope, and mock-versus-live integration boundaries.
- Workflow engine now prevents duplicate ticket creation when existing incidents are found.

### Security
- Dependency audit baseline updated; pytest range raised to include vulnerability fix (`>=9.0.3,<10`).
- Gitleaks reports generated for working tree and available git history.

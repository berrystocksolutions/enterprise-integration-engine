from __future__ import annotations

import json
import secrets
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from mvia.models import Inventory

from integration_engine.change_assurance.errors import (
    AuthenticationError,
    InjectedPartialFailure,
    PolicyDenied,
    StateConflict,
)
from integration_engine.change_assurance.identity import TokenAuthenticator
from integration_engine.change_assurance.runtime import DEMO_ROOT
from integration_engine.change_assurance.service import ChangeAssuranceService
from integration_engine.change_assurance.store import inventory_hash

OPA = shutil.which("opa")
pytestmark = pytest.mark.skipif(OPA is None, reason="OPA CLI is required for policy integration tests")


def test_actor_credentials_must_be_strong_and_distinct() -> None:
    weak_credential = "short"
    with pytest.raises(ValueError, match="32-512"):
        TokenAuthenticator(agent_token=weak_credential, operator_token=None)
    token = secrets.token_urlsafe(32)
    with pytest.raises(ValueError, match="distinct"):
        TokenAuthenticator(agent_token=token, operator_token=token)


def _service(
    tmp_path: Path,
    *,
    fail_after_updates: int | None = None,
    policy_path: Path | None = None,
) -> tuple[ChangeAssuranceService, str, str, Path]:
    agent_token = "agent-" + "a" * 40
    operator_token = "operator-" + "b" * 40
    database_path = tmp_path / "assurance.sqlite3"
    service = ChangeAssuranceService(
        config_path=DEMO_ROOT / "fixtures" / "offline.yaml",
        desired_path=DEMO_ROOT / "desired.yaml",
        database_path=database_path,
        policy_path=policy_path or DEMO_ROOT / "policy.rego",
        authenticator=TokenAuthenticator(
            agent_token=agent_token,
            operator_token=operator_token,
        ),
        fail_after_updates=fail_after_updates,
    )
    return service, agent_token, operator_token, database_path


def _proposal(
    service: ChangeAssuranceService,
    agent_token: str,
    *,
    idempotency_key: str = "test-change-001",
) -> tuple[dict[str, Any], dict[str, Any]]:
    correlation_id = "test-correlation-001"
    discovery = service.inspect_infrastructure(
        agent_token=agent_token,
        correlation_id=correlation_id,
    )
    operations = [
        {
            "provider": item["actual"]["provider"],
            "kind": item["actual"]["kind"],
            "resource_id": item["actual"]["id"],
            "before_attributes": item["actual"]["attributes"],
            "after_attributes": item["desired"]["attributes"],
        }
        for item in discovery["drift"]["items"]
        if item["status"] == "changed"
    ]
    plan, replayed = service.propose_change(
        agent_token=agent_token,
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
        operations=operations,
        rationale="Enable the synthetic, policy-approved guardrails.",
    )
    return plan.model_dump(mode="json"), discovery


def test_synthetic_lifecycle_is_verified_idempotent_and_reversible(tmp_path: Path) -> None:
    service, agent_token, operator_token, _ = _service(tmp_path)
    plan, discovery = _proposal(service, agent_token)
    initial_hash = inventory_hash(Inventory.model_validate(discovery["actual"]))

    approved = service.decide(
        operator_token=operator_token,
        plan_id=plan["plan_id"],
        approved=True,
        reason="Reviewed the synthetic plan.",
    )
    assert approved.status == "approved"

    dry_run = service.dry_run(operator_token=operator_token, plan_id=plan["plan_id"])
    assert dry_run["post_change_in_sync"] is True
    assert dry_run["persisted"] is False
    after_dry_run = service.inspect_infrastructure(
        agent_token=agent_token,
        correlation_id="test-after-dry-run",
    )
    assert inventory_hash(Inventory.model_validate(after_dry_run["actual"])) == initial_hash

    first = service.execute(operator_token=operator_token, plan_id=plan["plan_id"])
    second = service.execute(operator_token=operator_token, plan_id=plan["plan_id"])
    assert first.verified is True
    assert first.replayed is False
    assert second.replayed is True
    assert second.state_hash == first.state_hash
    after_execute = service.inspect_infrastructure(
        agent_token=agent_token,
        correlation_id="test-after-execute",
    )
    assert after_execute["drift"]["in_sync"] is True

    rolled_back = service.rollback(
        operator_token=operator_token,
        plan_id=plan["plan_id"],
        confirmation_digest=plan["digest"],
    )
    rollback_replay = service.rollback(
        operator_token=operator_token,
        plan_id=plan["plan_id"],
        confirmation_digest=plan["digest"],
    )
    assert rolled_back.status == "rolled_back"
    assert rolled_back.verified is True
    assert rolled_back.state_hash == initial_hash
    assert rollback_replay.replayed is True

    events = service.audit_events(plan["plan_id"])
    assert {event["action"] for event in events} >= {
        "propose",
        "approve",
        "dry_run",
        "execute",
        "rollback",
    }
    assert sum(event["action"] == "execute" for event in events) == 1
    serialized_events = json.dumps(events)
    assert agent_token not in serialized_events
    assert operator_token not in serialized_events


def test_unauthorized_requests_and_rejected_approval_fail_closed(tmp_path: Path) -> None:
    service, agent_token, operator_token, _ = _service(tmp_path)
    initial = service.inspect_infrastructure(
        agent_token=agent_token,
        correlation_id="test-auth-before",
    )
    initial_hash = inventory_hash(Inventory.model_validate(initial["actual"]))

    with pytest.raises(AuthenticationError):
        service.inspect_infrastructure(
            agent_token=secrets.token_urlsafe(32),
            correlation_id="test-unauthorized",
        )
    with pytest.raises(AuthenticationError):
        service.propose_change(
            agent_token=operator_token,
            correlation_id="test-wrong-role",
            idempotency_key="test-wrong-role-001",
            operations=[],
            rationale="must fail before accepting the payload",
        )

    plan, _ = _proposal(service, agent_token)
    rejected = service.decide(
        operator_token=operator_token,
        plan_id=plan["plan_id"],
        approved=False,
        reason="Rejected for the negative-path test.",
    )
    assert rejected.status == "rejected"
    with pytest.raises(StateConflict):
        service.dry_run(operator_token=operator_token, plan_id=plan["plan_id"])
    with pytest.raises(StateConflict):
        service.execute(operator_token=operator_token, plan_id=plan["plan_id"])
    after = service.inspect_infrastructure(
        agent_token=agent_token,
        correlation_id="test-auth-after",
    )
    assert inventory_hash(Inventory.model_validate(after["actual"])) == initial_hash
    assert any(event["action"] == "authentication_denied" for event in service.audit_events())


def test_partial_apply_failure_rolls_back_and_consumes_idempotency_key(tmp_path: Path) -> None:
    service, agent_token, operator_token, _ = _service(
        tmp_path,
        fail_after_updates=1,
    )
    plan, discovery = _proposal(service, agent_token)
    initial_hash = inventory_hash(Inventory.model_validate(discovery["actual"]))
    service.decide(
        operator_token=operator_token,
        plan_id=plan["plan_id"],
        approved=True,
        reason="Approved only for the partial-failure test.",
    )

    with pytest.raises(InjectedPartialFailure):
        service.execute(operator_token=operator_token, plan_id=plan["plan_id"])
    after = service.inspect_infrastructure(
        agent_token=agent_token,
        correlation_id="test-after-partial-failure",
    )
    assert inventory_hash(Inventory.model_validate(after["actual"])) == initial_hash
    with pytest.raises(StateConflict, match="consumed"):
        service.execute(operator_token=operator_token, plan_id=plan["plan_id"])
    assert any(
        event["outcome"] == "rolled_back_after_partial_failure"
        for event in service.audit_events(plan["plan_id"])
    )


def test_stale_baseline_and_changed_policy_revision_are_denied(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.rego"
    shutil.copyfile(DEMO_ROOT / "policy.rego", policy_path)
    service, agent_token, operator_token, database_path = _service(
        tmp_path,
        policy_path=policy_path,
    )
    plan, _ = _proposal(service, agent_token)
    with closing(sqlite3.connect(database_path)) as connection:
        row = connection.execute(
            "SELECT resource_key, payload FROM resources ORDER BY resource_key LIMIT 1"
        ).fetchone()
        assert row is not None
        resource = json.loads(row[1])
        resource["attributes"]["out_of_band_change"] = True
        connection.execute(
            "UPDATE resources SET payload = ? WHERE resource_key = ?",
            (json.dumps(resource), row[0]),
        )
        connection.commit()
    with pytest.raises(StateConflict, match="drifted"):
        service.decide(
            operator_token=operator_token,
            plan_id=plan["plan_id"],
            approved=True,
            reason="Must reject a stale snapshot.",
        )

    service, agent_token, operator_token, _ = _service(
        tmp_path / "policy-changed",
        policy_path=policy_path,
    )
    plan, _ = _proposal(service, agent_token)
    policy_path.write_text(
        policy_path.read_text(encoding="utf-8") + "\n# policy revision changed\n",
        encoding="utf-8",
    )
    with pytest.raises(PolicyDenied):
        service.decide(
            operator_token=operator_token,
            plan_id=plan["plan_id"],
            approved=True,
            reason="Must reject a plan approved under a stale policy revision.",
        )

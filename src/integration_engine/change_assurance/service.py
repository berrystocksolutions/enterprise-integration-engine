from __future__ import annotations

import hashlib
import json
import re
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Literal

from mvia.application import ApplicationService as MviaApplicationService
from mvia.drift import compare
from mvia.models import Inventory, load_config, load_inventory
from pydantic import ValidationError

from integration_engine.change_assurance.errors import (
    AuthenticationError,
    ChangeAssuranceError,
    InjectedPartialFailure,
    PolicyDenied,
    StateConflict,
)
from integration_engine.change_assurance.identity import TokenAuthenticator
from integration_engine.change_assurance.models import (
    ApprovalRecord,
    ChangeOperation,
    ChangeOutcome,
    ChangePlan,
    Principal,
)
from integration_engine.change_assurance.policy import OpaPolicyEvaluator
from integration_engine.change_assurance.store import (
    SQLiteChangeStore,
    inventory_hash,
    resource_key,
)

_CORRELATION_PATTERN = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z")
_IDEMPOTENCY_PATTERN = re.compile(r"[A-Za-z0-9._:-]{8,128}\Z")
_MAX_APPROVAL_AGE_SECONDS = 15 * 60


def _digest(value: dict[str, Any]) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _span(name: str, *, correlation_id: str, plan_id: str = "") -> Any:
    try:
        from opentelemetry import trace
    except ImportError:
        return nullcontext()
    return trace.get_tracer(__name__).start_as_current_span(
        name,
        record_exception=False,
        attributes={
            "change_assurance.correlation_id": correlation_id,
            "change_assurance.plan_id": plan_id,
            "change_assurance.environment": "synthetic",
        },
    )


class ChangeAssuranceService:
    """Runs discovery, review, and changes only against synthetic SQLite state."""

    def __init__(
        self,
        *,
        config_path: Path,
        desired_path: Path,
        database_path: Path,
        policy_path: Path,
        authenticator: TokenAuthenticator,
        opa_executable: str | None = None,
        fail_after_updates: int | None = None,
    ) -> None:
        config = load_config(config_path)
        if config.mode != "offline":
            raise ValueError("change assurance refuses non-offline MVIA configurations")
        self._desired = load_inventory(desired_path)
        seed = MviaApplicationService().discover(config_path)
        self._store = SQLiteChangeStore(database_path)
        self._store.initialize_inventory(seed)
        self._policy = OpaPolicyEvaluator(policy_path, executable=opa_executable)
        self._authenticator = authenticator
        self._fail_after_updates = fail_after_updates
        if not compare(self._desired, self._store.inventory()).items:
            raise ValueError("synthetic inventory must contain a change for the demonstration")
        seed_keys = {resource_key(item) for item in seed.resources}
        desired_keys = {resource_key(item) for item in self._desired.resources}
        if seed_keys != desired_keys:
            raise ValueError("synthetic actual and desired inventories must have identical resource sets")

    @property
    def policy_revision(self) -> str:
        return self._policy.policy_revision

    def inspect_infrastructure(self, *, agent_token: str, correlation_id: str) -> dict[str, Any]:
        self._validate_correlation(correlation_id)
        principal = self._authenticate(agent_token, "agent", correlation_id=correlation_id)
        with _span("change_assurance.discover", correlation_id=correlation_id) as span:
            actual = self._store.inventory()
            drift = compare(self._desired, actual)
            if span is not None and hasattr(span, "set_attribute"):
                span.set_attribute("change_assurance.resource_count", len(actual.resources))
                span.set_attribute("change_assurance.drift_count", len(drift.items))
            self._store.record_event(
                action="discover",
                actor_id=principal.id,
                correlation_id=correlation_id,
                policy_revision=self.policy_revision,
                outcome="completed",
                details={"resource_count": len(actual.resources), "drift_count": len(drift.items)},
            )
            return {
                "environment": "synthetic",
                "provider_modes": {"aws": "offline_fixture", "azure": "offline_fixture", "cloudflare": "offline_fixture"},
                "policy_revision": self.policy_revision,
                "actual": actual.model_dump(mode="json"),
                "desired": self._desired.model_dump(mode="json"),
                "drift": drift.model_dump(mode="json"),
            }

    def propose_change(
        self,
        *,
        agent_token: str,
        correlation_id: str,
        idempotency_key: str,
        operations: list[dict[str, Any]],
        rationale: str,
    ) -> tuple[ChangePlan, bool]:
        self._validate_correlation(correlation_id)
        if not _IDEMPOTENCY_PATTERN.fullmatch(idempotency_key):
            raise ValueError("idempotency key must be 8-128 safe characters")
        if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 1000:
            raise ValueError("rationale must contain 1-1000 characters")
        if any(ord(character) < 32 for character in rationale):
            raise ValueError("rationale must not contain control characters")
        principal = self._authenticate(agent_token, "agent", correlation_id=correlation_id)
        try:
            parsed_operations = [ChangeOperation.model_validate(item) for item in operations]
        except ValidationError as exc:
            raise ValueError("operations do not match the change plan schema") from exc
        with _span("change_assurance.propose", correlation_id=correlation_id) as span:
            actual = self._store.inventory()
            self._validate_operations(parsed_operations, actual)
            plan_id = hashlib.sha256(
                f"{principal.tenant}:{idempotency_key}".encode()
            ).hexdigest()[:32]
            plan = ChangePlan(
                plan_id=plan_id,
                tenant=principal.tenant,
                created_by=principal.id,
                correlation_id=correlation_id,
                idempotency_key=idempotency_key,
                policy_revision=self.policy_revision,
                baseline_hash=inventory_hash(actual),
                operations=parsed_operations,
                rationale=rationale.strip(),
                digest="pending",
            )
            plan = plan.model_copy(update={"digest": _digest(plan.digest_payload())})
            if not self._policy.allows(
                action="propose",
                principal=principal,
                plan=plan,
            ):
                self._record_denial(plan, principal, "propose")
                raise PolicyDenied("policy denied the proposed change")
            stored_plan, replayed = self._store.create_plan(plan, actor_id=principal.id)
            if span is not None and hasattr(span, "set_attribute"):
                span.set_attribute("change_assurance.operation_count", len(parsed_operations))
                span.set_attribute("change_assurance.policy_revision", self.policy_revision)
            return stored_plan, replayed

    def decide(
        self,
        *,
        operator_token: str,
        plan_id: str,
        approved: bool,
        reason: str,
    ) -> ChangePlan:
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 300:
            raise ValueError("decision reason must contain 1-300 characters")
        if any(ord(character) < 32 for character in reason):
            raise ValueError("decision reason must not contain control characters")
        principal = self._authenticate(operator_token, "operator")
        plan = self._store.get_plan(plan_id)
        self._validate_baseline(plan, self._store.inventory())
        with _span(
            "change_assurance.approval",
            correlation_id=plan.correlation_id,
            plan_id=plan.plan_id,
        ):
            allowed = self._policy.allows(
                action="approve",
                principal=principal,
                plan=plan,
            )
            if not allowed:
                self._record_denial(plan, principal, "approve")
                raise PolicyDenied("policy denied the human decision")
            approval = ApprovalRecord(
                plan_id=plan.plan_id,
                proposal_digest=plan.digest,
                operator_id=principal.id,
                approved=approved,
                reason=reason.strip(),
                expires_at_unix=time.time() + _MAX_APPROVAL_AGE_SECONDS,
            )
            return self._store.record_approval(plan, approval, actor_id=principal.id)

    def dry_run(self, *, operator_token: str, plan_id: str) -> dict[str, Any]:
        plan, principal, approval = self._approved_plan(operator_token, plan_id)
        with _span(
            "change_assurance.dry_run",
            correlation_id=plan.correlation_id,
            plan_id=plan.plan_id,
        ):
            if not self._policy.allows(
                action="dry_run",
                principal=principal,
                plan=plan,
                approval=approval,
            ):
                self._record_denial(plan, principal, "dry_run")
                raise PolicyDenied("policy denied the dry run")
            actual = self._store.inventory()
            self._validate_baseline(plan, actual)
            preview = self._apply_in_memory(plan.operations, actual)
            drift = compare(self._desired, preview)
            if not drift.in_sync:
                raise StateConflict("dry-run verification does not produce the desired state")
            self._store.record_event(
                action="dry_run",
                actor_id=principal.id,
                correlation_id=plan.correlation_id,
                plan_id=plan.plan_id,
                policy_revision=plan.policy_revision,
                outcome="verified",
                details={
                    "resource_count": len(plan.operations),
                    "before_hash": plan.baseline_hash,
                    "after_hash": inventory_hash(preview),
                },
            )
            return {
                "plan_id": plan.plan_id,
                "plan_digest": plan.digest,
                "policy_revision": plan.policy_revision,
                "environment": "synthetic",
                "would_change": [operation.resource_key for operation in plan.operations],
                "post_change_in_sync": drift.in_sync,
                "state_hash_before": inventory_hash(actual),
                "state_hash_after": inventory_hash(preview),
                "persisted": False,
            }

    def execute(self, *, operator_token: str, plan_id: str) -> ChangeOutcome:
        principal = self._authenticate(operator_token, "operator")
        plan = self._store.get_plan(plan_id)
        existing = self._store.get_execution(plan_id)
        if existing and existing["status"] == "executed":
            outcome = ChangeOutcome.model_validate_json(existing["result_payload"])
            return outcome.model_copy(update={"replayed": True})
        if existing:
            raise StateConflict("the idempotency key has already been consumed")
        plan, principal, approval = self._approved_plan(
            operator_token, plan_id, authenticated=principal
        )
        with _span(
            "change_assurance.execute",
            correlation_id=plan.correlation_id,
            plan_id=plan.plan_id,
        ) as span:
            if not self._policy.allows(
                action="execute",
                principal=principal,
                plan=plan,
                approval=approval,
            ):
                self._record_denial(plan, principal, "execute")
                raise PolicyDenied("policy denied execution")
            try:
                outcome = self._store.apply_plan(
                    plan,
                    self._desired,
                    fail_after_updates=self._fail_after_updates,
                )
            except InjectedPartialFailure as exc:
                self._store.record_failure(
                    plan,
                    actor_id=principal.id,
                    outcome="rolled_back_after_partial_failure",
                    error_type=type(exc).__name__,
                )
                if span is not None and hasattr(span, "set_status"):
                    self._mark_span_error(span, exc)
                raise
            except StateConflict as exc:
                self._store.record_failure(
                    plan,
                    actor_id=principal.id,
                    outcome="failed_closed",
                    error_type=type(exc).__name__,
                )
                if span is not None and hasattr(span, "set_status"):
                    self._mark_span_error(span, exc)
                raise
            if span is not None and hasattr(span, "set_attribute"):
                span.set_attribute("change_assurance.verified", outcome.verified)
                span.set_attribute("change_assurance.state_hash", outcome.state_hash)
            return outcome

    def rollback(
        self,
        *,
        operator_token: str,
        plan_id: str,
        confirmation_digest: str,
    ) -> ChangeOutcome:
        principal = self._authenticate(operator_token, "operator")
        plan = self._store.get_plan(plan_id)
        execution = self._store.get_execution(plan_id)
        if execution and execution["status"] == "rolled_back":
            outcome = ChangeOutcome.model_validate_json(execution["result_payload"])
            return outcome.model_copy(update={"replayed": True})
        if not execution or execution["status"] != "executed":
            raise StateConflict("only a successfully executed plan can be rolled back")
        current_hash = inventory_hash(self._store.inventory())
        if not self._policy.allows(
            action="rollback",
            principal=principal,
            plan=plan,
            current_state_hash=current_hash,
            applied_state_hash=execution["applied_state_hash"],
            confirmation_digest=confirmation_digest,
        ):
            self._record_denial(plan, principal, "rollback")
            raise PolicyDenied("policy denied rollback")
        with _span(
            "change_assurance.rollback",
            correlation_id=plan.correlation_id,
            plan_id=plan.plan_id,
        ):
            return self._store.rollback_plan(
                plan,
                operator_id=principal.id,
                confirmation_digest=confirmation_digest,
            )

    def audit_events(self, plan_id: str | None = None) -> list[dict[str, Any]]:
        return self._store.audit_events(plan_id)

    def _approved_plan(
        self,
        operator_token: str,
        plan_id: str,
        *,
        authenticated: Principal | None = None,
    ) -> tuple[ChangePlan, Principal, ApprovalRecord]:
        principal = authenticated or self._authenticate(
            operator_token, "operator"
        )
        plan = self._store.get_plan(plan_id)
        approval = self._store.get_approval(plan_id)
        if not approval or not approval.approved:
            raise StateConflict("an approved human decision is required")
        if approval.proposal_digest != plan.digest or approval.operator_id != principal.id:
            raise StateConflict("the stored human decision does not match the proposal")
        if approval.expires_at_unix <= time.time():
            raise StateConflict("human approval has expired")
        return plan, principal, approval

    def _authenticate(
        self,
        token: str,
        role: Literal["agent", "operator"],
        *,
        correlation_id: str | None = None,
    ) -> Principal:
        try:
            return self._authenticator.authenticate(token, required_role=role)
        except AuthenticationError:
            self._store.record_event(
                action="authentication_denied",
                actor_id="unverified",
                correlation_id=(
                    correlation_id
                    if correlation_id and _CORRELATION_PATTERN.fullmatch(correlation_id)
                    else "unavailable"
                ),
                policy_revision=self.policy_revision,
                outcome="denied",
                details={"required_role": role},
            )
            raise

    def _validate_operations(
        self,
        operations: list[ChangeOperation],
        actual: Inventory,
    ) -> None:
        drift = compare(self._desired, actual)
        changed = [item for item in drift.items if item.status == "changed"]
        if len(changed) != len(operations) or any(
            item.status != "changed" for item in drift.items
        ):
            raise StateConflict("plan must cover only the current changed synthetic resources")
        if any(item.differences != ["attributes"] for item in changed):
            raise StateConflict("only synthetic resource attributes may be changed")
        expected = {item.key: item for item in changed}
        proposed = {operation.resource_key: operation for operation in operations}
        if len(proposed) != len(operations) or set(proposed) != set(expected):
            raise StateConflict("plan must contain each changed resource exactly once")
        for key, operation in proposed.items():
            item = expected[key]
            if (
                item.actual is None
                or item.desired is None
                or operation.before_attributes != item.actual.attributes
                or operation.after_attributes != item.desired.attributes
            ):
                raise StateConflict("operation does not match observed and desired synthetic state")

    @staticmethod
    def _apply_in_memory(
        operations: list[ChangeOperation],
        actual: Inventory,
    ) -> Inventory:
        by_key = {
            f"{item.provider}/{item.kind}/{item.id}": item
            for item in actual.resources
        }
        for operation in operations:
            resource = by_key.get(operation.resource_key)
            if resource is None or resource.attributes != operation.before_attributes:
                raise StateConflict("dry-run baseline no longer matches the proposal")
            by_key[operation.resource_key] = resource.model_copy(
                update={"attributes": operation.after_attributes}
            )
        return Inventory(resources=list(by_key.values())).sorted()

    @staticmethod
    def _validate_baseline(plan: ChangePlan, actual: Inventory) -> None:
        if inventory_hash(actual) != plan.baseline_hash:
            raise StateConflict("synthetic state drifted after proposal")

    @staticmethod
    def _validate_correlation(correlation_id: str) -> None:
        if not isinstance(correlation_id, str) or not _CORRELATION_PATTERN.fullmatch(
            correlation_id
        ):
            raise ValueError("correlation ID must contain 1-128 safe characters")

    def _record_denial(
        self,
        plan: ChangePlan,
        principal: Principal,
        action: str,
    ) -> None:
        self._store.record_event(
            action=f"{action}_denied",
            actor_id=principal.id,
            correlation_id=plan.correlation_id,
            plan_id=plan.plan_id,
            policy_revision=plan.policy_revision,
            outcome="denied",
            details={"policy_revision_current": self.policy_revision},
        )

    @staticmethod
    def _mark_span_error(span: Any, exc: ChangeAssuranceError) -> None:
        from opentelemetry.trace import Status, StatusCode

        span.set_status(Status(StatusCode.ERROR, type(exc).__name__))

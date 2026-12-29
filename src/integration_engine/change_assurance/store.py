from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from mvia.models import Inventory, Resource

from integration_engine.change_assurance.errors import (
    IdempotencyConflict,
    InjectedPartialFailure,
    StateConflict,
)
from integration_engine.change_assurance.models import (
    ApprovalRecord,
    ChangeOperation,
    ChangeOutcome,
    ChangePlan,
)


def inventory_hash(inventory: Inventory) -> str:
    canonical = json.dumps(
        inventory.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def resource_key(resource: Resource) -> str:
    return f"{resource.provider}/{resource.kind}/{resource.id}"


class SQLiteChangeStore:
    def __init__(self, path: Path) -> None:
        self.path = path.expanduser().resolve()
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS resources (
                    resource_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS plans (
                    plan_id TEXT PRIMARY KEY,
                    tenant TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    UNIQUE (tenant, idempotency_key)
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    plan_id TEXT PRIMARY KEY REFERENCES plans(plan_id),
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS executions (
                    plan_id TEXT PRIMARY KEY REFERENCES plans(plan_id),
                    status TEXT NOT NULL,
                    before_payload TEXT NOT NULL,
                    applied_state_hash TEXT NOT NULL,
                    result_payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    action TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    tenant TEXT NOT NULL,
                    correlation_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    policy_revision TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    details_json TEXT NOT NULL
                );
                """
            )
        os.chmod(self.path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize_inventory(self, seed: Inventory) -> None:
        seed_by_key = {resource_key(item): item for item in seed.resources}
        with self.transaction() as connection:
            current_keys = {
                row["resource_key"]
                for row in connection.execute("SELECT resource_key FROM resources")
            }
            if not current_keys:
                for key, resource in seed_by_key.items():
                    connection.execute(
                        "INSERT INTO resources(resource_key, payload) VALUES (?, ?)",
                        (key, resource.model_dump_json()),
                    )
                return
            if current_keys != set(seed_by_key):
                raise StateConflict("synthetic fixture resource identities changed; use a new database")

    def inventory(self, connection: sqlite3.Connection | None = None) -> Inventory:
        if connection is not None:
            return self._inventory_from_connection(connection)
        with closing(self._connect()) as read_connection:
            return self._inventory_from_connection(read_connection)

    @staticmethod
    def _inventory_from_connection(connection: sqlite3.Connection) -> Inventory:
        resources = [
            Resource.model_validate_json(row["payload"])
            for row in connection.execute("SELECT payload FROM resources ORDER BY resource_key")
        ]
        return Inventory(resources=resources).sorted()

    def get_plan(self, plan_id: str) -> ChangePlan:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT payload FROM plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
        if row is None:
            raise StateConflict("change plan does not exist")
        return ChangePlan.model_validate_json(row["payload"])

    @staticmethod
    def get_plan_in_transaction(connection: sqlite3.Connection, plan_id: str) -> ChangePlan:
        row = connection.execute(
            "SELECT payload FROM plans WHERE plan_id = ?", (plan_id,)
        ).fetchone()
        if row is None:
            raise StateConflict("change plan does not exist")
        return ChangePlan.model_validate_json(row["payload"])

    def get_approval(self, plan_id: str) -> ApprovalRecord | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT payload FROM approvals WHERE plan_id = ?", (plan_id,)
            ).fetchone()
        return ApprovalRecord.model_validate_json(row["payload"]) if row else None

    def get_execution(self, plan_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT status, before_payload, applied_state_hash, result_payload "
                "FROM executions WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()
        return dict(row) if row else None

    def create_plan(
        self,
        plan: ChangePlan,
        *,
        actor_id: str,
    ) -> tuple[ChangePlan, bool]:
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT payload FROM plans WHERE tenant = ? AND idempotency_key = ?",
                (plan.tenant, plan.idempotency_key),
            ).fetchone()
            if row:
                existing = ChangePlan.model_validate_json(row["payload"])
                if existing.digest != plan.digest:
                    raise IdempotencyConflict("idempotency key already belongs to a different plan")
                return existing, True
            connection.execute(
                "INSERT INTO plans(plan_id, tenant, idempotency_key, digest, status, payload) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    plan.plan_id,
                    plan.tenant,
                    plan.idempotency_key,
                    plan.digest,
                    plan.status,
                    plan.model_dump_json(),
                ),
            )
            self._insert_audit(
                connection,
                action="propose",
                actor_id=actor_id,
                tenant=plan.tenant,
                correlation_id=plan.correlation_id,
                plan_id=plan.plan_id,
                policy_revision=plan.policy_revision,
                outcome="allowed",
                details={"resource_keys": [op.resource_key for op in plan.operations]},
            )
            return plan, False

    def record_approval(
        self,
        plan: ChangePlan,
        approval: ApprovalRecord,
        *,
        actor_id: str,
    ) -> ChangePlan:
        next_status = "approved" if approval.approved else "rejected"
        updated = plan.model_copy(update={"status": next_status})
        with self.transaction() as connection:
            current = self.get_plan_in_transaction(connection, plan.plan_id)
            existing = connection.execute(
                "SELECT payload FROM approvals WHERE plan_id = ?", (plan.plan_id,)
            ).fetchone()
            if existing:
                existing_record = ApprovalRecord.model_validate_json(existing["payload"])
                if existing_record == approval:
                    return current
                raise StateConflict("a human decision has already been recorded")
            if current.status != "proposed" or current.digest != plan.digest:
                raise StateConflict("proposal changed or is no longer awaiting a decision")
            connection.execute(
                "INSERT INTO approvals(plan_id, payload) VALUES (?, ?)",
                (plan.plan_id, approval.model_dump_json()),
            )
            connection.execute(
                "UPDATE plans SET status = ?, payload = ? WHERE plan_id = ?",
                (updated.status, updated.model_dump_json(), plan.plan_id),
            )
            self._insert_audit(
                connection,
                action="approve" if approval.approved else "reject",
                actor_id=actor_id,
                tenant=plan.tenant,
                correlation_id=plan.correlation_id,
                plan_id=plan.plan_id,
                policy_revision=plan.policy_revision,
                outcome=next_status,
                details={"proposal_digest": plan.digest},
            )
        return updated

    def apply_plan(
        self,
        plan: ChangePlan,
        desired: Inventory,
        *,
        fail_after_updates: int | None = None,
    ) -> ChangeOutcome:
        with self.transaction() as connection:
            current_plan = self.get_plan_in_transaction(connection, plan.plan_id)
            existing = connection.execute(
                "SELECT status, result_payload FROM executions WHERE plan_id = ?",
                (plan.plan_id,),
            ).fetchone()
            if existing:
                if existing["status"] == "executed":
                    outcome = ChangeOutcome.model_validate_json(existing["result_payload"])
                    return outcome.model_copy(update={"replayed": True})
                raise StateConflict("the idempotency key has already been consumed")
            if current_plan.status != "approved" or current_plan.digest != plan.digest:
                raise StateConflict("plan is not approved in the current store")
            approval_row = connection.execute(
                "SELECT payload FROM approvals WHERE plan_id = ?", (plan.plan_id,)
            ).fetchone()
            if not approval_row:
                raise StateConflict("approved decision is missing from the current store")
            approval = ApprovalRecord.model_validate_json(approval_row["payload"])
            if not approval.approved or approval.proposal_digest != plan.digest:
                raise StateConflict("approval no longer matches the plan")
            if approval.expires_at_unix <= time.time():
                raise StateConflict("human approval has expired")

            before = self._inventory_from_connection(connection)
            if inventory_hash(before) != plan.baseline_hash:
                raise StateConflict("synthetic state drifted after proposal")
            before_payload = before.model_dump_json()
            for index, operation in enumerate(plan.operations, start=1):
                self._apply_operation(connection, operation)
                if fail_after_updates == index:
                    raise InjectedPartialFailure("test failpoint after synthetic update")

            after = self._inventory_from_connection(connection)
            from mvia.drift import compare

            if not compare(desired, after).in_sync:
                raise StateConflict("post-change verification did not match desired state")
            state_hash = inventory_hash(after)
            outcome = ChangeOutcome(
                plan_id=plan.plan_id,
                status="executed",
                correlation_id=plan.correlation_id,
                verified=True,
                state_hash=state_hash,
                changed_resources=[item.resource_key for item in plan.operations],
            )
            executed_plan = current_plan.model_copy(update={"status": "executed"})
            connection.execute(
                "INSERT INTO executions(plan_id, status, before_payload, applied_state_hash, result_payload) "
                "VALUES (?, 'executed', ?, ?, ?)",
                (plan.plan_id, before_payload, state_hash, outcome.model_dump_json()),
            )
            connection.execute(
                "UPDATE plans SET status = 'executed', payload = ? WHERE plan_id = ?",
                (executed_plan.model_dump_json(), plan.plan_id),
            )
            self._insert_audit(
                connection,
                action="execute",
                actor_id=approval.operator_id,
                tenant=plan.tenant,
                correlation_id=plan.correlation_id,
                plan_id=plan.plan_id,
                policy_revision=plan.policy_revision,
                outcome="verified",
                details={"changed_resources": outcome.changed_resources, "state_hash": state_hash},
            )
            return outcome

    def rollback_plan(
        self,
        plan: ChangePlan,
        *,
        operator_id: str,
        confirmation_digest: str,
    ) -> ChangeOutcome:
        with self.transaction() as connection:
            current_plan = self.get_plan_in_transaction(connection, plan.plan_id)
            row = connection.execute(
                "SELECT status, before_payload, applied_state_hash, result_payload "
                "FROM executions WHERE plan_id = ?",
                (plan.plan_id,),
            ).fetchone()
            if row is None:
                raise StateConflict("there is no completed execution to roll back")
            if row["status"] == "rolled_back":
                previous = ChangeOutcome.model_validate_json(row["result_payload"])
                return previous.model_copy(update={"replayed": True})
            if current_plan.status != "executed" or row["status"] != "executed":
                raise StateConflict("only a completed execution can be rolled back")
            current = self._inventory_from_connection(connection)
            if inventory_hash(current) != row["applied_state_hash"]:
                raise StateConflict("state changed after execution; rollback refused")
            if confirmation_digest != plan.digest:
                raise StateConflict("rollback confirmation does not match the proposal")
            before = Inventory.model_validate_json(row["before_payload"])
            connection.execute("DELETE FROM resources")
            for resource in before.resources:
                connection.execute(
                    "INSERT INTO resources(resource_key, payload) VALUES (?, ?)",
                    (resource_key(resource), resource.model_dump_json()),
                )
            restored = self._inventory_from_connection(connection)
            restored_hash = inventory_hash(restored)
            if restored_hash != plan.baseline_hash:
                raise StateConflict("rollback verification did not restore the captured baseline")
            outcome = ChangeOutcome(
                plan_id=plan.plan_id,
                status="rolled_back",
                correlation_id=plan.correlation_id,
                verified=True,
                state_hash=restored_hash,
                changed_resources=[item.resource_key for item in plan.operations],
            )
            rolled_back_plan = current_plan.model_copy(update={"status": "rolled_back"})
            connection.execute(
                "UPDATE executions SET status = 'rolled_back', result_payload = ? WHERE plan_id = ?",
                (outcome.model_dump_json(), plan.plan_id),
            )
            connection.execute(
                "UPDATE plans SET status = 'rolled_back', payload = ? WHERE plan_id = ?",
                (rolled_back_plan.model_dump_json(), plan.plan_id),
            )
            self._insert_audit(
                connection,
                action="rollback",
                actor_id=operator_id,
                tenant=plan.tenant,
                correlation_id=plan.correlation_id,
                plan_id=plan.plan_id,
                policy_revision=plan.policy_revision,
                outcome="verified",
                details={"restored_state_hash": restored_hash},
            )
            return outcome

    def record_failure(
        self,
        plan: ChangePlan,
        *,
        actor_id: str,
        outcome: str,
        error_type: str,
    ) -> None:
        failed_plan = plan.model_copy(update={"status": "failed"})
        result = {"error_type": error_type, "rolled_back": True}
        with self.transaction() as connection:
            current = self.get_plan_in_transaction(connection, plan.plan_id)
            if current.status == "approved":
                connection.execute(
                    "UPDATE plans SET status = 'failed', payload = ? WHERE plan_id = ?",
                    (failed_plan.model_dump_json(), plan.plan_id),
                )
                connection.execute(
                    "INSERT OR IGNORE INTO executions"
                    "(plan_id, status, before_payload, applied_state_hash, result_payload) "
                    "VALUES (?, 'failed', '{}', '', ?)",
                    (plan.plan_id, json.dumps(result, sort_keys=True)),
                )
                self._insert_audit(
                    connection,
                    action="execute",
                    actor_id=actor_id,
                    tenant=plan.tenant,
                    correlation_id=plan.correlation_id,
                    plan_id=plan.plan_id,
                    policy_revision=plan.policy_revision,
                    outcome=outcome,
                    details={"error_type": error_type, "transaction_rolled_back": True},
                )

    def audit_events(self, plan_id: str | None = None) -> list[dict[str, Any]]:
        with closing(self._connect()) as connection:
            if plan_id:
                rows = connection.execute(
                    "SELECT * FROM audit_events WHERE plan_id = ? ORDER BY timestamp, event_id",
                    (plan_id,),
                )
            else:
                rows = connection.execute(
                    "SELECT * FROM audit_events ORDER BY timestamp, event_id"
                )
            events = []
            for row in rows:
                event = dict(row)
                event["details"] = json.loads(event.pop("details_json"))
                events.append(event)
            return events

    def record_event(
        self,
        *,
        action: str,
        actor_id: str,
        correlation_id: str,
        policy_revision: str,
        outcome: str,
        details: dict[str, Any],
        plan_id: str = "none",
        tenant: str = "demo",
    ) -> None:
        with self.transaction() as connection:
            self._insert_audit(
                connection,
                action=action,
                actor_id=actor_id,
                tenant=tenant,
                correlation_id=correlation_id,
                plan_id=plan_id,
                policy_revision=policy_revision,
                outcome=outcome,
                details=details,
            )

    @staticmethod
    def _apply_operation(connection: sqlite3.Connection, operation: ChangeOperation) -> None:
        row = connection.execute(
            "SELECT payload FROM resources WHERE resource_key = ?",
            (operation.resource_key,),
        ).fetchone()
        if row is None:
            raise StateConflict("planned synthetic resource no longer exists")
        resource = Resource.model_validate_json(row["payload"])
        if resource.attributes != operation.before_attributes:
            raise StateConflict("synthetic resource changed after approval")
        updated = resource.model_copy(update={"attributes": operation.after_attributes})
        connection.execute(
            "UPDATE resources SET payload = ? WHERE resource_key = ?",
            (updated.model_dump_json(), operation.resource_key),
        )

    @staticmethod
    def _insert_audit(
        connection: sqlite3.Connection,
        *,
        action: str,
        actor_id: str,
        tenant: str,
        correlation_id: str,
        plan_id: str,
        policy_revision: str,
        outcome: str,
        details: dict[str, Any],
    ) -> None:
        from datetime import UTC, datetime

        connection.execute(
            "INSERT INTO audit_events"
            "(event_id, timestamp, action, actor_id, tenant, correlation_id, plan_id, "
            "policy_revision, outcome, details_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                datetime.now(UTC).isoformat(),
                action,
                actor_id,
                tenant,
                correlation_id,
                plan_id,
                policy_revision,
                outcome,
                json.dumps(details, sort_keys=True, separators=(",", ":")),
            ),
        )

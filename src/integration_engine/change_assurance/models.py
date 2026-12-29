from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["agent", "operator"]
PlanStatus = Literal["proposed", "approved", "rejected", "executed", "failed", "rolled_back"]


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=100)
    role: Role
    tenant: str = Field(min_length=1, max_length=100)
    authenticated: Literal[True] = True


class ChangeOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["aws", "azure", "cloudflare"]
    kind: str = Field(min_length=1, max_length=80)
    resource_id: str = Field(min_length=1, max_length=300)
    before_attributes: dict[str, Any]
    after_attributes: dict[str, Any]

    @property
    def resource_key(self) -> str:
        return f"{self.provider}/{self.kind}/{self.resource_id}"


class ChangePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1, max_length=64)
    tenant: str = Field(min_length=1, max_length=100)
    created_by: str = Field(min_length=1, max_length=100)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    correlation_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=128)
    policy_revision: str = Field(min_length=1, max_length=80)
    baseline_hash: str = Field(min_length=1, max_length=80)
    operations: list[ChangeOperation] = Field(min_length=1, max_length=3)
    rationale: str = Field(min_length=1, max_length=1000)
    digest: str = Field(min_length=1, max_length=80)
    status: PlanStatus = "proposed"

    def digest_payload(self) -> dict[str, Any]:
        return self.model_dump(
            mode="json",
            exclude={"created_at", "digest", "status"},
        )


class ApprovalRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    proposal_digest: str
    operator_id: str
    approved: bool
    reason: str = Field(min_length=1, max_length=300)
    expires_at_unix: float
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ChangeOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    status: Literal["executed", "rolled_back"]
    correlation_id: str
    verified: bool
    state_hash: str
    changed_resources: list[str]
    replayed: bool = False

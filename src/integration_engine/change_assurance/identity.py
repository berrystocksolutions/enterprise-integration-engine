from __future__ import annotations

import hmac
import re

from integration_engine.change_assurance.errors import AuthenticationError
from integration_engine.change_assurance.models import Principal, Role

_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9._~+/\-]+=*\Z")


class TokenAuthenticator:
    """Maps out-of-band demo credentials to fixed synthetic principals."""

    def __init__(
        self,
        *,
        agent_token: str | None,
        operator_token: str | None,
        tenant: str = "demo",
    ) -> None:
        if not agent_token and not operator_token:
            raise ValueError("at least one change-assurance credential is required")
        for label, token in (
            ("agent", agent_token),
            ("operator", operator_token),
        ):
            if token is not None and (
                not 32 <= len(token) <= 512 or _TOKEN_PATTERN.fullmatch(token) is None
            ):
                raise ValueError(f"{label} credential must be 32-512 ASCII bearer-token characters")
        if agent_token and operator_token and hmac.compare_digest(agent_token, operator_token):
            raise ValueError("agent and operator credentials must be distinct")
        self._agent_token = agent_token
        self._operator_token = operator_token
        self._tenant = tenant

    def authenticate(self, token: str, *, required_role: Role) -> Principal:
        if not isinstance(token, str) or not token:
            raise AuthenticationError("valid actor credential required")
        role: Role
        if self._agent_token and hmac.compare_digest(token, self._agent_token):
            role = "agent"
        elif self._operator_token and hmac.compare_digest(token, self._operator_token):
            role = "operator"
        else:
            raise AuthenticationError("valid actor credential required")
        if role != required_role:
            raise AuthenticationError(f"{required_role} credential required")
        principal_id = "synthetic-agent" if role == "agent" else "synthetic-operator"
        return Principal(id=principal_id, role=role, tenant=self._tenant)

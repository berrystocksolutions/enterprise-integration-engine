from __future__ import annotations

import os
from pathlib import Path

from integration_engine.change_assurance.identity import TokenAuthenticator
from integration_engine.change_assurance.service import ChangeAssuranceService

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEMO_ROOT = Path(__file__).resolve().parent / "assets"


def build_service(*, agent_token: str | None, operator_token: str | None) -> ChangeAssuranceService:
    config_path = Path(
        os.environ.get(
            "CHANGE_ASSURANCE_CONFIG",
            str(DEMO_ROOT / "fixtures" / "offline.yaml"),
        )
    ).expanduser()
    desired_path = Path(
        os.environ.get("CHANGE_ASSURANCE_DESIRED", str(DEMO_ROOT / "desired.yaml"))
    ).expanduser()
    policy_path = Path(
        os.environ.get("CHANGE_ASSURANCE_POLICY", str(DEMO_ROOT / "policy.rego"))
    ).expanduser()
    database_path = Path(
        os.environ.get(
            "CHANGE_ASSURANCE_DB",
            str(Path.home() / ".local" / "state" / "berrystock" / "change-assurance.sqlite3"),
        )
    ).expanduser()
    return ChangeAssuranceService(
        config_path=config_path,
        desired_path=desired_path,
        database_path=database_path,
        policy_path=policy_path,
        authenticator=TokenAuthenticator(
            agent_token=agent_token,
            operator_token=operator_token,
        ),
    )

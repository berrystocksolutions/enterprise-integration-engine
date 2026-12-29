from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from integration_engine.change_assurance.errors import PolicyUnavailable
from integration_engine.change_assurance.models import ApprovalRecord, ChangePlan, Principal


class OpaPolicyEvaluator:
    def __init__(self, policy_path: Path, *, executable: str | None = None) -> None:
        self.policy_path = policy_path.resolve()
        resolved_executable = executable or shutil.which("opa")
        if not self.policy_path.is_file():
            raise PolicyUnavailable(f"policy file does not exist: {self.policy_path}")
        if not resolved_executable:
            raise PolicyUnavailable("OPA CLI is required; install the free Open Policy Agent binary")
        self.executable = resolved_executable

    @property
    def policy_revision(self) -> str:
        try:
            policy_bytes = self.policy_path.read_bytes()
        except OSError as exc:
            raise PolicyUnavailable("OPA policy file became unavailable") from exc
        return "sha256:" + hashlib.sha256(policy_bytes).hexdigest()

    def allows(
        self,
        *,
        action: str,
        principal: Principal,
        plan: ChangePlan,
        approval: ApprovalRecord | None = None,
        current_state_hash: str | None = None,
        applied_state_hash: str | None = None,
        confirmation_digest: str | None = None,
    ) -> bool:
        try:
            policy_bytes = self.policy_path.read_bytes()
        except OSError as exc:
            raise PolicyUnavailable("OPA policy file became unavailable") from exc
        policy_revision = "sha256:" + hashlib.sha256(policy_bytes).hexdigest()
        request: dict[str, Any] = {
            "action": action,
            "principal": principal.model_dump(mode="json"),
            "plan": plan.model_dump(mode="json"),
            "policy_revision": policy_revision,
            "approval": approval.model_dump(mode="json") if approval else {},
            "now_unix": time.time(),
            "current_state_hash": current_state_hash or "",
            "applied_state_hash": applied_state_hash or "",
            "confirmation_digest": confirmation_digest or "",
        }
        snapshot_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                suffix=".rego",
                prefix="eie-policy-",
                delete=False,
            ) as snapshot:
                snapshot.write(policy_bytes)
                snapshot.flush()
                snapshot_path = Path(snapshot.name)

            # Invoke the resolved policy binary directly; no shell is used.
            completed = subprocess.run(  # noqa: S603
                [
                    self.executable,
                    "eval",
                    "--format=json",
                    "--data",
                    str(snapshot_path),
                    "--stdin-input",
                    "data.change_assurance.allow",
                ],
                input=json.dumps(request, separators=(",", ":"), sort_keys=True),
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise PolicyUnavailable("OPA policy evaluation failed") from exc
        finally:
            if snapshot_path is not None:
                try:
                    snapshot_path.unlink()
                except FileNotFoundError:
                    pass
        if completed.returncode != 0:
            raise PolicyUnavailable(f"OPA rejected the policy or input (exit {completed.returncode})")
        try:
            result = json.loads(completed.stdout)
            return result["result"][0]["expressions"][0]["value"] is True
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            raise PolicyUnavailable("OPA returned an invalid decision document") from exc

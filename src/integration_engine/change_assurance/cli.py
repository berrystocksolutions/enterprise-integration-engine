from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence

from integration_engine.change_assurance.runtime import build_service


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="change-assurance",
        description="Operator actions for the synthetic change-assurance environment.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    decide = subparsers.add_parser("decide", help="approve or reject a proposed plan")
    decide.add_argument("plan_id")
    decide.add_argument("--decision", choices=("approve", "reject"), required=True)
    decide.add_argument("--reason", required=True)

    for action in ("dry-run", "execute"):
        command = subparsers.add_parser(action, help=f"run the operator {action} action")
        command.add_argument("plan_id")

    rollback = subparsers.add_parser("rollback", help="restore the captured synthetic baseline")
    rollback.add_argument("plan_id")
    rollback.add_argument("--confirm-digest", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    operator_token = os.environ.get("CHANGE_ASSURANCE_OPERATOR_TOKEN", "")
    if not operator_token:
        raise SystemExit("CHANGE_ASSURANCE_OPERATOR_TOKEN is required")
    service = build_service(agent_token=None, operator_token=operator_token)
    if args.command == "decide":
        result = service.decide(
            operator_token=operator_token,
            plan_id=args.plan_id,
            approved=args.decision == "approve",
            reason=args.reason,
        )
        output = result.model_dump(mode="json")
    elif args.command == "dry-run":
        output = service.dry_run(operator_token=operator_token, plan_id=args.plan_id)
    elif args.command == "execute":
        output = service.execute(
            operator_token=operator_token,
            plan_id=args.plan_id,
        ).model_dump(mode="json")
    else:
        output = service.rollback(
            operator_token=operator_token,
            plan_id=args.plan_id,
            confirmation_digest=args.confirm_digest,
        ).model_dump(mode="json")
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

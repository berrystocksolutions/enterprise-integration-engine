package change_assurance_test

import data.change_assurance
import rego.v1

base_plan := {
	"plan_id": "plan-1",
	"tenant": "demo",
	"created_by": "synthetic-agent",
	"idempotency_key": "change-demo-001",
	"policy_revision": "revision-1",
	"status": "proposed",
	"digest": "digest-1",
	"operations": [{
		"provider": "aws",
		"kind": "vpc",
		"resource_id": "vpc-demo",
		"before_attributes": {"cidr": "192.0.2.0/24", "flow_logs_enabled": false},
		"after_attributes": {"cidr": "192.0.2.0/24", "flow_logs_enabled": true},
	}],
}

base_input := {
	"action": "propose",
	"policy_revision": "revision-1",
	"principal": {
		"id": "synthetic-agent",
		"role": "agent",
		"tenant": "demo",
		"authenticated": true,
	},
	"plan": base_plan,
	"approval": {},
	"now_unix": 1000,
	"current_state_hash": "",
	"applied_state_hash": "",
	"confirmation_digest": "",
}

test_synthetic_approved_shape_is_allowed if {
	change_assurance.allow with input as base_input
}

test_unauthorized_and_wrong_role_are_denied if {
	unauthenticated := object.union(base_input, {
		"principal": object.union(base_input.principal, {"authenticated": false}),
	})
	not change_assurance.allow with input as unauthenticated

	operator_as_agent := object.union(base_input, {
		"principal": object.union(base_input.principal, {"role": "operator"}),
	})
	not change_assurance.allow with input as operator_as_agent
}

test_unapproved_provider_and_unapproved_field_are_denied if {
	bad_provider_op := object.union(base_plan.operations[0], {"provider": "palo_alto"})
	bad_provider_plan := object.union(base_plan, {"operations": [bad_provider_op]})
	not change_assurance.allow with input as object.union(base_input, {"plan": bad_provider_plan})

	bad_field_op := object.union(base_plan.operations[0], {
		"after_attributes": {
			"cidr": "192.0.2.0/24",
			"flow_logs_enabled": true,
			"public_access": true,
		},
	})
	bad_field_plan := object.union(base_plan, {"operations": [bad_field_op]})
	not change_assurance.allow with input as object.union(base_input, {"plan": bad_field_plan})
}

test_expired_or_digest_mismatched_approval_is_denied if {
	operator := {"id": "synthetic-operator", "role": "operator", "tenant": "demo", "authenticated": true}
	approved_plan := object.union(base_plan, {"status": "approved"})
	expired := {
		"plan_id": "plan-1",
		"proposal_digest": "digest-1",
		"operator_id": "synthetic-operator",
		"approved": true,
		"expires_at_unix": 999,
	}
	request := object.union(base_input, {
		"action": "execute",
		"principal": operator,
		"plan": approved_plan,
		"approval": expired,
	})
	not change_assurance.allow with input as request

	wrong_digest := object.union(expired, {
		"proposal_digest": "different",
		"expires_at_unix": 2000,
	})
	not change_assurance.allow with input as object.union(request, {"approval": wrong_digest})
}

test_same_operator_cannot_author_or_approve if {
	plan := object.union(base_plan, {"created_by": "synthetic-operator"})
	request := object.union(base_input, {
		"action": "approve",
		"principal": {"id": "synthetic-operator", "role": "operator", "tenant": "demo", "authenticated": true},
		"plan": plan,
	})
	not change_assurance.allow with input as request
}

test_rollback_requires_exact_current_state_and_confirmation if {
	operator := {"id": "synthetic-operator", "role": "operator", "tenant": "demo", "authenticated": true}
	executed_plan := object.union(base_plan, {"status": "executed"})
	request := object.union(base_input, {
		"action": "rollback",
		"principal": operator,
		"plan": executed_plan,
		"current_state_hash": "state-2",
		"applied_state_hash": "state-2",
		"confirmation_digest": "digest-1",
	})
	change_assurance.allow with input as request
	not change_assurance.allow with input as object.union(request, {"current_state_hash": "out-of-band-change"})
	not change_assurance.allow with input as object.union(request, {"confirmation_digest": "wrong"})
}

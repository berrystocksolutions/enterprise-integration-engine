package change_assurance

import rego.v1

default allow := false

valid_plan if {
	input.plan.tenant == "demo"
	input.plan.policy_revision == input.policy_revision
	is_string(input.plan.idempotency_key)
	input.plan.idempotency_key != ""
	count(input.plan.operations) > 0
	count(input.plan.operations) <= 3
}

valid_agent if {
	input.principal.authenticated == true
	input.principal.role == "agent"
	input.principal.tenant == input.plan.tenant
	input.plan.created_by == input.principal.id
}

valid_operator if {
	input.principal.authenticated == true
	input.principal.role == "operator"
	input.principal.tenant == input.plan.tenant
	input.principal.id != input.plan.created_by
}

valid_operation(op) if {
	op.provider == "aws"
	op.resource_id != ""
	op.before_attributes.flow_logs_enabled == false
	op.after_attributes.flow_logs_enabled == true
	valid_single_attribute_change(op, "flow_logs_enabled")
}

valid_operation(op) if {
	op.provider == "azure"
	op.resource_id != ""
	op.before_attributes.diagnostic_logs_enabled == false
	op.after_attributes.diagnostic_logs_enabled == true
	valid_single_attribute_change(op, "diagnostic_logs_enabled")
}

valid_operation(op) if {
	op.provider == "cloudflare"
	op.resource_id != ""
	op.before_attributes.waf_mode == "log"
	op.after_attributes.waf_mode == "block"
	valid_single_attribute_change(op, "waf_mode")
}

valid_single_attribute_change(op, allowed_key) if {
	count(object.keys(op.before_attributes)) == count(object.keys(op.after_attributes))
	every key in object.keys(op.before_attributes) {
		key in object.keys(op.after_attributes)
	}
	changed := {key |
		some key in object.keys(op.before_attributes)
		op.before_attributes[key] != op.after_attributes[key]
	}
	changed == {allowed_key}
}

allow if {
	input.action == "propose"
	valid_plan
	valid_agent
	input.plan.status == "proposed"
	every op in input.plan.operations {
		valid_operation(op)
	}
}

allow if {
	input.action == "approve"
	valid_plan
	valid_operator
	input.plan.status == "proposed"
}

valid_approval if {
	input.approval.approved == true
	input.approval.plan_id == input.plan.plan_id
	input.approval.proposal_digest == input.plan.digest
	input.approval.operator_id == input.principal.id
	input.approval.expires_at_unix > input.now_unix
}

allow if {
	input.action in {"dry_run", "execute"}
	valid_plan
	valid_operator
	input.plan.status == "approved"
	valid_approval
}

allow if {
	input.action == "rollback"
	valid_plan
	valid_operator
	input.plan.status == "executed"
	input.current_state_hash != ""
	input.current_state_hash == input.applied_state_hash
	input.confirmation_digest == input.plan.digest
}

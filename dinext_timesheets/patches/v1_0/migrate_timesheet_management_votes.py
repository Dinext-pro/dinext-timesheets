"""Move archived Timesheet operation scope into existing Workflow transitions."""

from collections import defaultdict

import frappe

from dinext_timesheets.patches.v1_0.seed_timesheet_management_rules import (
	POSITION,
	archived_rules,
	closed_condition,
	report_migration_issues,
)

WORKER = "Timesheet Worker"
TEAM_LEAD = {
	"Period Start": "Timesheet Worker and Team Lead at Period Start",
	"Period End": "Timesheet Worker and Team Lead at Period End",
}
REPORT_TITLE = "Review Timesheet Workflow Vote Migration"


def _candidate_condition(transition, source):
	from dinext_common.workflow_approval.candidates import validate_approver_source

	validate_approver_source(POSITION, transition)
	actor = "frappe.session.user"
	if source == "User Field":
		return f"doc.get({transition.custom_approver_field!a}) == {actor}"
	if source == "Child Table":
		table, field = transition.custom_approver_field.split(".", 1)
		return f"{actor} in [row.get({field!a}) for row in (doc.get({table!a}) or [])]"
	group = transition.custom_approver_group
	return (
		f"frappe.db.get_value('User Group Member', {{'parent': {group!a}, 'parenttype': 'User Group', "
		f"'parentfield': 'user_group_members', 'user': {actor}}}, 'name')"
	)


def _vote_fields(rule, transition):
	if rule.scope not in {"Worker", "Worker and Team Lead"} or rule.authority_date not in TEAM_LEAD:
		raise ValueError("The archived scope or team lead date is invalid.")
	if rule.operation not in {"Submit", "Return to Editing"}:
		raise ValueError("The archived operation is invalid.")
	provider = WORKER if rule.scope == "Worker" else TEAM_LEAD[rule.authority_date]
	source = transition.get("custom_approver_source") or "Role"
	if source == "Registered Source" and transition.get("custom_approver_provider") in {WORKER, provider}:
		return {}
	values = {"custom_approver_source": "Registered Source", "custom_approver_provider": provider}
	if source == "Role":
		return values
	if source not in {"User Field", "Child Table", "User Group"}:
		raise ValueError("The existing approval source cannot be combined automatically.")
	restriction = _candidate_condition(transition, source)
	if source == "User Field" and transition.get("custom_approver_field") == "user":
		values["custom_approver_provider"] = WORKER
	else:
		condition = transition.get("condition")
		values["condition"] = f"({restriction}) and (\n{condition}\n)" if condition else restriction
	return values


def _write_fields(transition, values):
	changed = {field: value for field, value in values.items() if transition.get(field) != value}
	if changed:
		frappe.db.set_value("Workflow Transition", transition.name, changed, update_modified=False)
	return bool(changed)


def _migrate_workflow(workflow, rules):
	"""Return the states that need personal tasks, plus any diagnostics."""
	by_uuid = defaultdict(list)
	for transition in workflow.transitions:
		by_uuid[transition.get("custom_transition_uuid")].append(transition)
	by_rule_uuid = defaultdict(list)
	for rule in rules:
		by_rule_uuid[rule.transition_uuid].append(rule)
	states = set()
	issues = []
	changed = False
	for uuid, matches in by_rule_uuid.items():
		label = f"{workflow.name} / {uuid or '(no UUID)'}"
		transitions = by_uuid.get(uuid, []) if uuid else []
		if not transitions:
			issues.append(f"{label}: The archived transition could not be found.")
			continue
		try:
			if len(transitions) != 1 or len(matches) != 1:
				raise ValueError("Several transitions or archived rules use this UUID.")
			values = _vote_fields(matches[0], transitions[0])
		except ValueError as error:
			issues.append(f"{label}: {error} The transition is disabled by its condition until review.")
			for transition in transitions:
				changed |= _write_fields(transition, {"condition": closed_condition(transition.get("condition"))})
			continue
		if _write_fields(transitions[0], values):
			states.add(transitions[0].state)
			changed = True
	if changed:
		frappe.clear_document_cache("Workflow", workflow.name)
	return states, issues


def _position_names(field, states):
	last_name = ""
	while names := frappe.get_all(POSITION, filters={
		"name": (">", last_name), "docstatus": ("<", 2), field: ("in", sorted(states)),
	}, pluck="name", order_by="name asc", limit_page_length=250):
		yield from names
		last_name = names[-1]


def _prepare_votes(affected):
	from dinext_common.workflow_approval.engine import NoEligibleApproversError, reconcile_source
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled
	from dinext_common.workflow_approval.scenarios import service

	if not is_engine_enabled():
		return
	fields = defaultdict(set)
	for field, states in affected.values():
		if field and frappe.db.has_column(POSITION, field):
			fields[field].update(states)
	previous = frappe.flags.suppress_workflow_mail
	frappe.flags.suppress_workflow_mail = True
	try:
		for field, states in fields.items():
			for name in _position_names(field, states):
				source = frappe.get_doc(POSITION, name)
				with service.migration_source_scope(source):
					if not service.is_ready():
						frappe.throw("The Workflow schema must be installed before migrating timesheet position votes")
					context = service.workflow_context(source)
					if context and (target := affected.get(context[0])) and context[2] == field and context[3] in target[1]:
						try:
							reconcile_source(source, apply_automatic=False, preserve_stored_state=True)
						except NoEligibleApproversError:
							continue
	finally:
		frappe.flags.suppress_workflow_mail = previous


def execute():
	from dinext_common.workflow_approval.metadata import ensure_workflow_candidate_fields

	rules = defaultdict(list)
	for rule in archived_rules():
		rules[rule.workflow].append(rule)
	if not rules:
		return
	if not frappe.db.has_column("Workflow Transition", "custom_approver_provider"):
		ensure_workflow_candidate_fields()
	affected = {}
	issues = []
	for name, archived in rules.items():
		workflow = frappe.get_doc("Workflow", name) if name and frappe.db.exists("Workflow", name) else None
		if not workflow or workflow.document_type != POSITION:
			issues.extend(f"{name} / {rule.transition_uuid}: The Position Workflow could not be found." for rule in archived)
			continue
		states, warnings = _migrate_workflow(workflow, archived)
		if states:
			affected[workflow.name] = (workflow.workflow_state_field, states)
		issues.extend(warnings)
	if affected:
		_prepare_votes(affected)
	report_migration_issues(REPORT_TITLE, issues)

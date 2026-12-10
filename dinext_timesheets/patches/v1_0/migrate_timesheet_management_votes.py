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
RECONCILE_PATCH = f"{__name__}.reconcile_after_migrate"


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


def _rules_by_workflow():
	rules = defaultdict(list)
	for rule in archived_rules():
		rules[rule.workflow].append(rule)
	return rules


def _position_workflow(name):
	if name and frappe.db.exists("Workflow", name):
		workflow = frappe.get_doc("Workflow", name)
		if workflow.document_type == POSITION:
			return workflow
	return None


def _archived_transitions(workflow, rules):
	by_uuid = defaultdict(list)
	for transition in workflow.transitions:
		by_uuid[transition.get("custom_transition_uuid")].append(transition)
	by_rule_uuid = defaultdict(list)
	for rule in rules:
		by_rule_uuid[rule.transition_uuid].append(rule)
	for uuid, matches in by_rule_uuid.items():
		yield uuid, matches, by_uuid.get(uuid, []) if uuid else []


def _migrate_workflow(workflow, rules):
	issues = []
	changed = False
	for uuid, matches, transitions in _archived_transitions(workflow, rules):
		label = f"{workflow.name} / {uuid or '(no UUID)'}"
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
		changed |= _write_fields(transitions[0], values)
	if changed:
		frappe.clear_document_cache("Workflow", workflow.name)
	return issues


def _migrated_options_by_state(workflow, rules):
	options = defaultdict(set)
	for uuid, matches, transitions in _archived_transitions(workflow, rules):
		if len(matches) != 1 or len(transitions) != 1:
			continue
		transition = transitions[0]
		if transition.get("custom_approver_source") != "Registered Source" or not transition.state:
			continue
		condition = transition.get("condition")
		if condition and closed_condition(condition) == condition:
			continue
		try:
			if not _vote_fields(matches[0], transition):
				options[transition.state].add(uuid)
		except ValueError:
			continue
	return options


def _position_names(field, states):
	last_name = ""
	while names := frappe.get_all(POSITION, filters={
		"name": (">", last_name), "docstatus": ("<", 2), field: ("in", sorted(states)),
	}, pluck="name", order_by="name asc", limit_page_length=250):
		yield from names
		last_name = names[-1]


def _withdrawn_approvers(round_id, uuids, withdrawn_before):
	from dinext_common.workflow_approval.projections import delivery_snapshot

	rows = frappe.get_all("Workflow Task", filters={
		"approval_round_id": round_id,
		"round_status": "Open",
		"status": "Cancelled",
		"cancelled_at": ("<=", withdrawn_before),
	}, fields=["name", "approver", "notification_delivery_snapshot"])
	approvers = {
		row.name: row.approver for row in rows
		if row.approver and delivery_snapshot(row).get("configuration_withdrawn")
	}
	if not approvers:
		return {}
	options = frappe.get_all("Available Workflow Transitions", filters={
		"parent": ("in", sorted(approvers)),
		"parenttype": "Workflow Task",
		"parentfield": "available_workflow_transitions",
		"transition_uuid": ("in", sorted(uuids)),
	}, fields=["parent", "transition_uuid"])
	withdrawn = defaultdict(set)
	for option in options:
		withdrawn[option.transition_uuid].add(approvers[option.parent])
	return withdrawn


def _refresh_withdrawn_options(source, workflow, state, uuids, anchor_name, withdrawn_before):
	"""Repair a partial old cohort while its source is still locked by reconciliation."""
	from dinext_common.workflow_approval import engine
	from dinext_common.workflow_approval.scenarios import service

	active = frappe.get_doc("Workflow Task", anchor_name, for_update=True)
	if active.round_status != "Open" or active.workflow != workflow.name or active.workflow_state != state:
		return
	round_id = active.approval_round_id
	withdrawn = _withdrawn_approvers(round_id, uuids, withdrawn_before)
	if not withdrawn:
		return
	source = frappe.get_doc(POSITION, source.name, for_update=True)
	if not service.task_is_current(source, active):
		return

	classification = engine._classify_round(engine._parse_manifest(active), workflow, state, round_id)
	if classification["void"] or classification["dropped"] or classification["add"]:
		return
	voted = {row.get("transition_uuid") or "" for row in engine._completed_vote_rows(round_id)}
	if "" in voted:
		return
	kept = {
		row["transition_uuid"]: row for row in classification["keep"]
		if row["transition_uuid"] in withdrawn and row["transition_uuid"] not in voted
	}
	if not kept:
		return

	# The engine preserves the snapshot of every other option, the votes, and the round deadlines.
	refresh = {}
	for row in engine._current_transitions(source, workflow, state):
		uuid = row["transition_uuid"]
		prior = kept.get(uuid)
		if not prior or row["transition_semantic_hash"] != prior["transition_semantic_hash"]:
			continue
		missing = withdrawn[uuid] - set(prior["eligible_approvers"])
		if missing.intersection(row["eligible_approvers"]):
			refresh[uuid] = row
	if refresh:
		classification["keep"] = [row for row in classification["keep"] if row["transition_uuid"] not in refresh]
		classification["add"] = list(refresh.values())
		engine._amend_open_round(source, active, workflow, state, classification, apply_automatic=False)


def _prepare_votes(affected, withdrawn_before):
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
					if not context:
						continue
					workflow_name, workflow, state_field, state = context
					target = affected.get(workflow_name)
					if not target or target[0] != field or state_field != field or state not in target[1]:
						continue
					try:
						tasks = reconcile_source(source, apply_automatic=False, preserve_stored_state=True)
						if tasks and withdrawn_before:
							_refresh_withdrawn_options(source, workflow, state, target[1][state], tasks[0], withdrawn_before)
					except NoEligibleApproversError:
						continue
	finally:
		frappe.flags.suppress_workflow_mail = previous


def execute():
	from dinext_common.workflow_approval.metadata import ensure_workflow_candidate_fields

	rules = _rules_by_workflow()
	if not rules:
		return
	if not frappe.db.has_column("Workflow Transition", "custom_approver_provider"):
		ensure_workflow_candidate_fields()
	issues = []
	for name, archived in rules.items():
		workflow = _position_workflow(name)
		if not workflow:
			issues.extend(f"{name} / {rule.transition_uuid}: The Position Workflow could not be found." for rule in archived)
			continue
		issues.extend(_migrate_workflow(workflow, archived))
	report_migration_issues(REPORT_TITLE, issues)


def reconcile_after_migrate():
	"""Prepare tasks once Frappe loads the site's custom permissions."""
	from frappe.modules.patch_handler import executed, update_patch_log

	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	if not frappe.flags.in_migrate or frappe.flags.in_patch or frappe.flags.in_install or not is_engine_enabled():
		return
	if executed(RECONCILE_PATCH) or not (metadata_patch := executed(__name__)):
		return

	affected = {}
	for name, archived in _rules_by_workflow().items():
		workflow = _position_workflow(name)
		if workflow and workflow.workflow_state_field:
			options = _migrated_options_by_state(workflow, archived)
			if options:
				affected[name] = (workflow.workflow_state_field, options)
	if affected:
		frappe.clear_cache(doctype="User Timesheet")
		frappe.clear_cache(doctype=POSITION)
		# The old patch withdrew tasks before recording its completion in Patch Log.
		withdrawn_before = frappe.db.get_value("Patch Log", metadata_patch, "creation")
		_prepare_votes(affected, withdrawn_before)

	# Frappe commits the marker and the task updates together in post_schema_updates.
	update_patch_log(RECONCILE_PATCH)

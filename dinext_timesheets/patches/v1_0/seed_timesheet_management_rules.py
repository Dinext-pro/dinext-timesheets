"""Preserve legacy operations when upgrading across the former settings release."""

from collections import Counter

import frappe
from frappe.utils import cint

from dinext_timesheets.timesheet_status import (
	POSITION_APPROVED,
	POSITION_EDITING,
	POSITION_PENDING,
	POSITION_REJECTED,
	UTP_STATUS_FROM_RUSSIAN,
)

POSITION = "User Timesheet Position"
SETTINGS = "Timesheet Settings"
ARCHIVE = "Timesheet Workflow Management Rule"
ARCHIVE_PARENT = {"parent": SETTINGS, "parenttype": SETTINGS, "parentfield": "management_rules"}


def archived_rules():
	return frappe.get_all(
		ARCHIVE, filters=ARCHIVE_PARENT,
		fields=["name", "workflow", "transition_uuid", "operation", "scope", "authority_date"],
		order_by="idx asc, name asc",
	)


def closed_condition(condition):
	"""Hold a transition while retaining its former condition for review."""
	if not condition:
		return "False"
	first, *rest = condition.splitlines()
	if first == "False" and all(line.startswith("#") for line in rest):
		return condition
	# Comment out even malformed expressions so they don't break other native actions.
	return "False\n" + "\n".join(f"# {line}" for line in condition.replace("\x00", "\\x00").splitlines())


def report_migration_issues(title, issues):
	if issues:
		message = "\n".join(sorted(set(issues)))
		if not frappe.db.exists("Error Log", {"method": title, "error": message}):
			frappe.log_error(title=title, message=message)


def state_pair(transition):
	source, target = transition.get("state"), transition.get("next_state")
	return tuple(UTP_STATUS_FROM_RUSSIAN.get(state, state) for state in (source, target))


STOCK_OPERATIONS = {
	(POSITION_EDITING, POSITION_PENDING): "Submit",
	(POSITION_PENDING, POSITION_EDITING): "Return to Editing",
	(POSITION_REJECTED, POSITION_EDITING): "Return to Editing",
	(POSITION_APPROVED, POSITION_EDITING): "Return to Editing",
}


def legacy_operation(transition):
	if transition.get("allowed") == "Dinext_Worker" and cint(transition.get("allow_self_approval")):
		return STOCK_OPERATIONS.get(state_pair(transition))
	return None


def migration_rows(workflow, former_field=False) -> tuple[list[dict], list[str]]:
	operations = [(transition, legacy_operation(transition)) for transition in workflow.transitions]
	counts = Counter(state_pair(row) for row, operation in operations if operation)
	uuids = Counter(row.get("custom_transition_uuid") for row in workflow.transitions)
	found = set()
	rules = []
	conflicts = []
	for row, operation in operations:
		pair = state_pair(row)
		was_direct = cint(row.get("custom_timesheet_management_action")) if former_field else None
		if not operation and not was_direct:
			continue
		found.add(pair)
		uuid = row.get("custom_transition_uuid")
		reason = None
		if former_field and bool(was_direct) != bool(operation):
			reason = "The previous management flag disagrees with the transition configuration."
		elif not uuid or uuids[uuid] != 1:
			reason = "The transition UUID is missing or duplicated."
		elif counts[pair] != 1:
			reason = "Several former management transitions use the same source and target states."
		if reason:
			conflicts.append(f"{workflow.name} / {uuid or '(no UUID)'} / {row.state} / {row.action} / {row.next_state}: {reason}")
		else:
			rules.append({
				"workflow": workflow.name,
				"transition_uuid": uuid,
				"operation": operation,
				"scope": "Worker and Team Lead",
				"authority_date": "Period End",
			})
	if workflow.name == "UTP Workflow":
		for source, target in STOCK_OPERATIONS.keys() - found:
			conflicts.append(f"{workflow.name} / {source} → {target}: The former transition was not identified.")
	return rules, conflicts


def execute():
	from dinext_common.workflow_approval.metadata import (
		ensure_transition_identity,
		ensure_workflow_approval_custom_fields,
	)

	if archived_rules():
		return
	if not frappe.db.has_column("Workflow Transition", "custom_transition_uuid"):
		ensure_workflow_approval_custom_fields()
	ensure_transition_identity()
	obsolete = "Workflow Transition-custom_timesheet_management_action"
	former_field = bool(frappe.db.exists("Custom Field", obsolete))
	conflicts = []
	idx = 0
	for name in frappe.get_all("Workflow", filters={"document_type": POSITION}, pluck="name", order_by="name"):
		workflow = frappe.get_doc("Workflow", name)
		rules, issues = migration_rows(workflow, former_field=former_field)
		by_uuid = {row.get("custom_transition_uuid"): row for row in workflow.transitions}
		for rule in rules:
			idx += 1
			row = by_uuid[rule["transition_uuid"]]
			frappe.get_doc({
				"doctype": ARCHIVE, **ARCHIVE_PARENT, **rule, "idx": idx,
				"action": row.action, "from_state": row.state, "to_state": row.next_state,
				"allowed_role": row.allowed,
			}).db_insert()
		if issues:
			converted = {rule["transition_uuid"] for rule in rules}
			held = False
			for row in workflow.transitions:
				possible_direct = legacy_operation(row) or (former_field and cint(row.get("custom_timesheet_management_action")))
				if possible_direct and row.get("custom_transition_uuid") not in converted:
					condition = closed_condition(row.get("condition"))
					if condition != row.get("condition"):
						frappe.db.set_value("Workflow Transition", row.name, "condition", condition, update_modified=False)
						held = True
			if held:
				frappe.clear_document_cache("Workflow", name)
		conflicts.extend(issues)
	if conflicts:
		report_migration_issues("Review Timesheet Workflow Operations", conflicts)
	elif former_field:
		frappe.delete_doc("Custom Field", obsolete, ignore_permissions=True)

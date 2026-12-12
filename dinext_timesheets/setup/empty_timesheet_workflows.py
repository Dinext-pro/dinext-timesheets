"""Editable Workflow defaults for empty Timesheets."""

from __future__ import annotations

import frappe

from dinext_timesheets.empty_timesheet_workflow import APPROVAL_GUARD, APPROVE, RETURN_TO_EDITING, STATE_FIELD
from dinext_timesheets.timesheet_status import (
	APPROVED_TIMESHEET_STATUSES,
	PARENT_APPROVED,
	PARENT_DRAFT,
	PARENT_REWORK,
)

DOCTYPE = "User Timesheet"
DEFAULTS = (
	("Empty Timesheet Approval", (PARENT_DRAFT, PARENT_REWORK), PARENT_DRAFT, APPROVE, PARENT_APPROVED,
	 "2c469962-95d7-4d4d-bc79-683023071989"),
	("Empty Timesheet Return to Editing", APPROVED_TIMESHEET_STATUSES, PARENT_APPROVED, RETURN_TO_EDITING, PARENT_REWORK,
	 "153acf24-4482-465e-b8c7-6bdd34533a16"),
)


def definitions():
	for name, statuses, initial, action, result, transition_uuid in DEFAULTS:
		scope = f"doc.ut_status in {statuses!r}"
		if result == PARENT_APPROVED:
			condition = f"{APPROVAL_GUARD} and {scope}"
		else:
			condition = (
				f"{scope} and not frappe.db.get_value("
				"'User Timesheet Position', {'user_timesheet': doc.name}, 'name')"
			)
		yield {
			"doctype": "Workflow", "workflow_name": name, "document_type": DOCTYPE,
			"workflow_state_field": STATE_FIELD, "send_email_alert": 0,
			"custom_activation_condition": condition,
			"custom_recheck_approver_eligibility": 1,
			"states": [
				{"state": initial, "doc_status": "0", "allow_edit": "All"},
				{"state": result, "doc_status": "0", "allow_edit": "All",
				 "update_field": "ut_status", "update_value": result},
			],
			"transitions": [{
				"state": initial, "action": action, "next_state": result,
				"allowed": "Dinext_Worker", "allow_self_approval": 1,
				"custom_transition_uuid": transition_uuid, "custom_parallel_approval_policy": "Any",
				"custom_approver_source": "Registered Source", "custom_approver_provider": "Timesheet Participants",
			}],
		}


def seed() -> None:
	site_workflows = set(frappe.get_all("Workflow", filters={"document_type": DOCTYPE}, pluck="name"))
	site_workflows -= {name for name, *_fields in DEFAULTS}
	installed = False
	for workflow in definitions():
		if frappe.db.exists("Workflow", workflow["workflow_name"]):
			continue
		for doctype, field, values in (
			("Workflow State", "workflow_state_name", [row["state"] for row in workflow["states"]]),
			("Workflow Action Master", "workflow_action_name", [row["action"] for row in workflow["transitions"]]),
		):
			for value in values:
				if not frappe.db.exists(doctype, value):
					frappe.get_doc({"doctype": doctype, field: value}).insert(ignore_permissions=True)
		frappe.get_doc({**workflow, "is_active": int(not site_workflows)}).insert(ignore_permissions=True)
		installed = True

	if installed and site_workflows:
		frappe.log_error(
			title="Review Empty Timesheet Workflows",
			message="The empty timesheet templates were added inactive. Review selection order and activation "
			"conditions before enabling them alongside: " + ", ".join(sorted(site_workflows)),
		)

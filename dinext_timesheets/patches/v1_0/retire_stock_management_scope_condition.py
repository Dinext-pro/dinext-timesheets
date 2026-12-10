"""Remove the shipped duplicate scope where Timesheet Settings now governs it."""

import frappe

from dinext_timesheets.patches.v1_0.seed_timesheet_management_rules import archived_rules

# Exact previously shipped expression. A site's other Workflow conditions remain in effect.
LEGACY_SCOPE_CONDITION = (
	'doc.user_timesheet and (frappe.db.get_value("User Timesheet", doc.user_timesheet, '
	'"timesheet_from") == frappe.session.user or frappe.db.get_value("Teamleads Table", '
	'{"parenttype": "User Group", "parent": frappe.db.get_value("Worker", {"wuser": '
	'frappe.db.get_value("User Timesheet", doc.user_timesheet, "timesheet_from")}, "wuser_group"), '
	'"date": ("<=", frappe.db.get_value("User Timesheet", doc.user_timesheet, "ts_valid_for"))}, '
	'"teamlead", order_by="date desc, idx desc") == frappe.session.user)'
)


def execute():
	for rule in archived_rules():
		rows = frappe.get_all("Workflow Transition", filters={
			"parenttype": "Workflow", "parent": rule.workflow, "custom_transition_uuid": rule.transition_uuid,
		}, fields=["name", "condition", "custom_parallel_approval_policy"])
		if len(rows) != 1:
			continue
		transition = rows[0]
		if transition.condition == LEGACY_SCOPE_CONDITION and transition.custom_parallel_approval_policy == "Any":
			frappe.db.set_value("Workflow Transition", transition.name, "condition", None, update_modified=False)
			frappe.clear_document_cache("Workflow", rule.workflow)

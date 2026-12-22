"""Add the eligibility guard to saved empty approval scenarios."""

import frappe

from dinext_timesheets.empty_timesheet_refresh import reconcile_empty_timesheets
from dinext_timesheets.empty_timesheet_workflow import STATE_FIELD, approval_activation_condition


def execute():
	from dinext_common.workflow_approval.scenarios import service

	workflows = []
	for name in frappe.get_all("Workflow", filters={
		"document_type": "User Timesheet", "workflow_state_field": STATE_FIELD,
	}, pluck="name"):
		workflow = frappe.get_doc("Workflow", name)
		condition = approval_activation_condition(workflow)
		if condition is None:
			continue
		if condition != workflow.custom_activation_condition:
			frappe.db.set_value("Workflow", name, "custom_activation_condition", condition)
		workflows.append(name)

	if workflows and frappe.db.table_exists(service.PROCESS):
		names = frappe.get_all(service.PROCESS, filters={
			"reference_doctype": "User Timesheet", "status": "Prepared", "workflow": ("in", workflows),
		}, pluck="reference_name", distinct=True)
		previous = frappe.flags.suppress_workflow_mail
		frappe.flags.suppress_workflow_mail = True
		try:
			reconcile_empty_timesheets(names)
		finally:
			frappe.flags.suppress_workflow_mail = previous

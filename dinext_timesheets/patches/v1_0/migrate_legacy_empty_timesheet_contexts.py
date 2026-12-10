"""Open the current empty Timesheet workflow without replaying historical approvals."""

import frappe
from pypika.terms import ExistsCriterion

from dinext_timesheets.empty_timesheet_workflow import EDITABLE_STATUSES, STATE_FIELD, selected_workflow
from dinext_timesheets.timesheet_status import APPROVED_TIMESHEET_STATUSES


def _legacy_names() -> list[str]:
	parent = frappe.qb.DocType("User Timesheet")
	position = frappe.qb.DocType("User Timesheet Position")
	subquery = frappe.qb.from_(position).select(position.name).where(position.user_timesheet == parent.name)
	return (
		frappe.qb.from_(parent).select(parent.name)
		.where(parent.ut_status.isin(sorted(EDITABLE_STATUSES | set(APPROVED_TIMESHEET_STATUSES))))
		.where(parent.docstatus == 0)
		.where(~ExistsCriterion(subquery))
		.orderby(parent.name)
		.run(pluck=True)
	)

def execute():
	from dinext_common.workflow_approval.engine import NoEligibleApproversError, reconcile_source
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled
	from dinext_common.workflow_approval.scenarios import service

	if not is_engine_enabled() or not frappe.db.exists("Workflow", {
		"document_type": "User Timesheet", "workflow_state_field": STATE_FIELD, "is_active": 1,
	}):
		return
	previous = frappe.flags.suppress_workflow_mail
	frappe.flags.suppress_workflow_mail = True
	try:
		for name in _legacy_names():
			doc = frappe.get_doc("User Timesheet", name)
			with service.migration_source_scope(doc):
				if not service.is_ready():
					frappe.throw("The Workflow schema must be installed before migrating empty timesheets")
				if selected_workflow(doc):
					try:
						reconcile_source(doc, apply_automatic=False)
					except NoEligibleApproversError:
						# Runtime reconciliation resumes when the Workflow has eligible candidates.
						continue
	finally:
		frappe.flags.suppress_workflow_mail = previous

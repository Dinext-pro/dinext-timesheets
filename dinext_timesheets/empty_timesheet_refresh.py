"""Reconcile empty-timesheet scenarios when their scheduling inputs change."""

from contextlib import nullcontext

import frappe

from dinext_timesheets.empty_timesheet_workflow import EDITABLE_STATUSES, STATE_FIELD, has_positions
from dinext_timesheets.timesheet_status import POSITION_APPROVED

TIMESHEET = "User Timesheet"
LEAVE_FIELDS = ("lauser", "alfrom_date", "alto_date", "alfrom_hours", "alto_hours", "al_total_hours", "altype_of_leave")
WORKER_LINKS = {"Holiday List": "wholiday_list", "Timesheet Template": "wtimesheet_template"}


def timesheets_affected_by_leave(doc):
	previous = doc.get_doc_before_save()
	approved = [row for row in (previous, doc) if row and row.status == POSITION_APPROVED and row.docstatus != 2]
	if len(approved) == 2 and all(previous.get(field) == doc.get(field) for field in LEAVE_FIELDS):
		return set()
	timesheets = set()
	for row in approved:
		if row.lauser and row.alfrom_date and row.alto_date:
			timesheets.update(frappe.get_all(
				TIMESHEET,
				filters={
					"timesheet_from": row.lauser,
					"ts_valid_from": ("<=", row.alto_date),
					"ts_valid_for": (">=", row.alfrom_date),
				},
				pluck="name",
			))
	return timesheets


def on_leave_changed(doc, method=None):
	queue_refresh(timesheets_affected_by_leave(doc))


def on_calendar_changed(doc, method=None):
	if doc.doctype == "Worker":
		previous = doc.get_doc_before_save()
		fields = ("wuser", *WORKER_LINKS.values())
		if previous and all(previous.get(field) == doc.get(field) for field in fields):
			return
		users = {row.wuser for row in (previous, doc) if row and row.wuser}
	else:
		if doc.doctype == "Working Hours On Date":
			templates = frappe.get_all("Timesheet Template", filters={"tt_working_hours_on_date": doc.name}, pluck="name")
			if not templates:
				return
			filters = {"wtimesheet_template": ("in", templates)}
		else:
			filters = {WORKER_LINKS[doc.doctype]: doc.name}
		users = frappe.get_all("Worker", filters=filters, pluck="wuser")
	if users:
		queue_refresh(frappe.get_all(TIMESHEET, filters={
			"timesheet_from": ("in", sorted(users)),
			"ut_status": ("in", sorted(EDITABLE_STATUSES)),
			"docstatus": 0,
		}, pluck="name"))


def queue_refresh(names):
	if names:
		frappe.enqueue(reconcile_empty_timesheets, names=sorted(set(names)), enqueue_after_commit=True)


def reconcile_empty_timesheets(names):
	from dinext_common.workflow_approval import engine
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled
	from dinext_common.workflow_approval.permissions import workflow_source_user
	from dinext_common.workflow_approval.scenarios import service

	if not names:
		return
	parallel = is_engine_enabled()
	# Resolve scenario conditions as the system. The engine checks each candidate's permissions.
	with workflow_source_user("Administrator"):
		for name in names:
			try:
				doc = frappe.get_doc(TIMESHEET, name)
			except frappe.DoesNotExistError:
				continue
			if doc.docstatus != 0 or doc.ut_status not in EDITABLE_STATUSES or has_positions(name):
				continue
			scope = service.migration_source_scope(doc) if frappe.flags.in_migrate else nullcontext()
			with scope:
				if not service.is_ready():
					return
				process = service.active_process(doc)
				if process and process.status == "Running":
					continue
				try:
					workflow = service.select_workflow(doc)
				except service.WorkflowScenarioError:
					workflow = None
				was_empty = process and (
					frappe.get_cached_doc("Workflow", process.workflow).workflow_state_field == STATE_FIELD
				)
				if not (was_empty or (workflow and workflow.workflow_state_field == STATE_FIELD)):
					continue
				if parallel:
					try:
						engine.reconcile_source(doc, apply_automatic=False)
					except engine.NoEligibleApproversError:
						continue
				else:
					service.ensure_context(doc, persist_state=True, strict=False)

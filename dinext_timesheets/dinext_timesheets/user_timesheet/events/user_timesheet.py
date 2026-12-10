"""User Timesheet doc_events (ISS-2026-00926 phase 2)."""

from __future__ import annotations

import frappe
from frappe import _

from dinext_timesheets.deadlines import prepare_dispatch_date
from dinext_timesheets.empty_timesheet_workflow import guard_status_write, selected_workflow

from ..api import prepare_timesheet_insert, validate_timesheet_write
from .hours import calculate_ut_hours
from .journal import maybe_create_or_cancel_journal_entries
from .ownership import set_ut_user_group


def before_insert(doc, method=None):
	prepare_timesheet_insert(doc)


def before_save(doc, method=None):
	workflow_result = guard_status_write(doc)
	validate_timesheet_write(doc, workflow_result=workflow_result)
	prepare_dispatch_date(doc)
	set_ut_user_group(doc)
	calculate_ut_hours(doc)


def on_update(doc, method=None):
	from dinext_common.workflow_approval.engine import WorkflowDomainRollbackError
	from dinext_common.workflow_approval.scenarios.compat import is_authorized_finalization

	try:
		maybe_create_or_cancel_journal_entries(doc, method)
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError, WorkflowDomainRollbackError):
		raise
	except Exception as exc:
		if not is_authorized_finalization(doc) or not selected_workflow(doc):
			raise
		raise WorkflowDomainRollbackError(_("The timesheet accounting update failed. Retry the Workflow action.")) from exc

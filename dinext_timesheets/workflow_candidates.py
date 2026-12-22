"""Candidate sources backed by the existing Timesheets and Project records."""

from __future__ import annotations

import frappe

from dinext_timesheets.dinext_timesheets.user_timesheet.permissions import worker_team_lead

POSITION_PARTICIPANT_SOURCES = {
	"Timesheet Worker": None,
	"Timesheet Worker and Team Lead at Period Start": "ts_valid_from",
	"Timesheet Worker and Team Lead at Period End": "ts_valid_for",
}


def _position_participants(position, date_field: str | None, *, for_update: bool = False) -> list[str]:
	from dinext_common.workflow_approval.permissions import workflow_source_user

	if not position.user_timesheet:
		return []
	try:
		parent = frappe.get_doc("User Timesheet", position.user_timesheet, for_update=for_update)
	except frappe.DoesNotExistError:
		return []
	worker = parent.timesheet_from
	if not worker or position.user != worker:
		return []
	options = {"for_update": True} if for_update else {}
	lead = worker_team_lead(worker, parent.get(date_field), **options) if date_field else None
	eligible = []
	for user in sorted({worker, lead} - {None, ""}):
		with workflow_source_user(user):
			if (
				frappe.has_permission(parent, "read", user=user)
				and frappe.has_permission(position, "read", user=user)
				and frappe.has_permission(position, "write", user=user, ignore_share_permissions=True)
			):
				eligible.append(user)
	return eligible


def recheck_position_candidates(transition) -> bool:
	return (
		transition.get("custom_approver_source") == "Registered Source"
		and transition.get("custom_approver_provider") in POSITION_PARTICIPANT_SOURCES
	)


def filter_native_position_transitions(doc, transitions, *, for_update: bool = False):
	"""Apply effective worker and lead permissions to their native Workflow transitions."""
	actor = frappe.session.user
	return [
		row for row in transitions if not recheck_position_candidates(row)
		or actor in _position_participants(
			doc, POSITION_PARTICIPANT_SOURCES[row.get("custom_approver_provider")], for_update=for_update,
		)
	]


def filter_native_position_transitions_for_update(doc, transitions):
	return filter_native_position_transitions(doc, transitions, for_update=True)


def _project_team(projects: list[str], valid_from, valid_until) -> list[str]:
	if not projects or not valid_from or not valid_until:
		return []
	rows = frappe.get_all(
		"Project Team Details",
		filters={
			"parent": ("in", projects),
			"parenttype": "Project",
			"allow_approval": 1,
			"pt_valid_from": ("<=", valid_from),
			"pt_valid_for": (">=", valid_until),
		},
		fields=["pt_worker", "pt_participant_type", "pt_participant"],
	)
	workers = sorted({row.pt_worker for row in rows if row.pt_worker})
	users = {
		row.name: row.wuser
		for row in frappe.get_all("Worker", filters={"name": ("in", workers)}, fields=["name", "wuser"])
	} if workers else {}
	resolved = (
		users.get(row.pt_worker) if row.pt_worker else row.pt_participant
		for row in rows if row.pt_participant_type in (None, "", "User")
	)
	return sorted({user for user in resolved if user})


def resolve_approvers(doc, _transition, source_type: str, *, for_update: bool = False) -> list[str] | None:
	if doc.doctype == "User Timesheet Position" and source_type in POSITION_PARTICIPANT_SOURCES:
		return _position_participants(doc, POSITION_PARTICIPANT_SOURCES[source_type], for_update=for_update)
	if source_type == "Timesheet Participants" and doc.doctype == "User Timesheet":
		users = (doc.timesheet_from, worker_team_lead(doc.timesheet_from, doc.ts_valid_from))
		return sorted({user for user in users if user})
	if source_type != "Project Team":
		return None
	if doc.doctype == "User Timesheet Position":
		if not doc.project or not doc.user_timesheet:
			return []
		period = frappe.db.get_value(
			"User Timesheet", doc.user_timesheet, ("ts_valid_from", "ts_valid_for"), as_dict=True,
		)
		return _project_team([doc.project], period.ts_valid_for, period.ts_valid_from) if period else []
	if doc.doctype == "Application For Leave":
		projects = sorted({row.project for row in doc.get("user_projects", []) if row.project})
		return _project_team(projects, doc.alfrom_date, doc.alto_date)
	return None

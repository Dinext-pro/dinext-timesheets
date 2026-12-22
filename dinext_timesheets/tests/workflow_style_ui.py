"""Disposable Timesheet and Position fixtures for destination styles."""

import frappe
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests

from dinext_common.workflow_approval import engine
from dinext_common.workflow_approval.scenarios import service
from dinext_common.tests.ui_test_helpers import PASSWORD, _delete_tasks_for, _ensure_user
from dinext_common.tests.workflow_style_ui import _guard, _master
from dinext_timesheets.tests.settings_fixture import (
	discard_snapshot_after_commit, read_snapshot, restore_timesheet_settings_rows, save_snapshot,
)

PREFIX = "Cypress Timesheet Style "
ACTIONS = ((PREFIX + "Approve", PREFIX + "Approved"), (PREFIX + "Reject", PREFIX + "Rejected"))
VISIBILITY_SNAPSHOT = "timesheet_workflow_style_visibility"
CONDITIONS_SNAPSHOT = "timesheet_workflow_style_conditions"
WORKER_USER = "cy.workflow.timesheet.style@example.invalid"
APPROVER_USER = "cy.workflow.timesheet.style.approver@example.invalid"
WORKER = PREFIX + "Worker"
TEMPLATE = PREFIX + "Template"
CALENDAR = PREFIX + "Calendar"
APPROVERS = PREFIX + "Approvers"


def _guard_admin():
	_guard()
	if frappe.session.user != "Administrator":
		raise frappe.PermissionError("Timesheet style fixtures require Administrator")


def _exclude_fixture(condition):
	return f"doc.name != {PREFIX + 'Position'!r} and ({condition or 'True'})"


@whitelist_for_tests(methods=["POST"])
def cleanup_workflow_styles():
	_guard_admin()
	visibility = read_snapshot(VISIBILITY_SNAPSHOT)
	if visibility is not None:
		restore_timesheet_settings_rows(visible_list_statuses=visibility)
		discard_snapshot_after_commit(VISIBILITY_SNAPSHOT)
	conditions = read_snapshot(CONDITIONS_SNAPSHOT)
	if conditions is not None:
		for name, condition in conditions.items():
			if frappe.db.get_value("Workflow", name, "custom_activation_condition") == _exclude_fixture(condition):
				frappe.db.set_value("Workflow", name, "custom_activation_condition", condition, update_modified=False)
		discard_snapshot_after_commit(CONDITIONS_SNAPSHOT)
	previous = frappe.flags.in_workflow_task_retention
	try:
		_delete_tasks_for("User Timesheet Position", [PREFIX + "Position"])
	finally:
		frappe.flags.in_workflow_task_retention = previous
	for user in (WORKER_USER, APPROVER_USER):
		if frappe.db.exists("User", user):
			clear_sessions(user, force=True)
	for doctype, name in (
		("User Timesheet Position", PREFIX + "Position"),
		("User Timesheet", PREFIX + "Timesheet"),
		("Workflow", PREFIX + "Positions"),
		("Worker", WORKER),
		("Timesheet Template", TEMPLATE),
		("Holiday List", CALENDAR),
		("User Group", APPROVERS),
		("User", WORKER_USER),
		("User", APPROVER_USER),
	):
		source = doctype in ("User Timesheet", "User Timesheet Position")
		if source:
			for table in (service.CONTEXT, service.PROCESS):
				frappe.db.delete(table, {"reference_doctype": doctype, "reference_name": name})
		frappe.delete_doc(doctype, name, force=True, ignore_missing=True, ignore_on_trash=source)
	for action, state in ACTIONS:
		frappe.delete_doc_if_exists("Workflow Action Master", action, force=True)
		frappe.delete_doc_if_exists("Workflow State", state, force=True)
	frappe.clear_cache()


@whitelist_for_tests(methods=["POST"])
def seed_workflow_styles():
	_guard_admin()
	cleanup_workflow_styles()
	for (action, state), icon, style in zip(ACTIONS, ("check", "close"), ("Success", "Danger"), strict=True):
		_master("Workflow Action Master", action, workflow_action_name=action, custom_icon=icon)
		_master("Workflow State", state, workflow_state_name=state, style=style)
	_ensure_user(WORKER_USER, "Workflow style test", ["Desk User"])
	_ensure_user(APPROVER_USER, "Workflow style reviewer", [
		"Desk User", "System Manager", "Dinext_UT_Full_Access", "Dinext_UTP_Appoval",
	])
	frappe.get_doc({
		"doctype": "User Group", "user_group_members": [{"user": APPROVER_USER}],
	}).insert(ignore_permissions=True, set_name=APPROVERS)
	for doctype, name, fields in (
		("Holiday List", CALENDAR, {
			"holiday_list_name": CALENDAR, "from_date": "2039-01-03", "to_date": "2039-01-09",
		}),
		("Timesheet Template", TEMPLATE, {
			"ttsubject": TEMPLATE, "ttreporting_period": "Недельный", "enabled": 1,
			"hours_on_date": 8, "minimum_hours": 0, "maximum_hours": 24,
		}),
		("Worker", WORKER, {
			"wuser": WORKER_USER, "wfullname": "Workflow style test", "wvalid_from": "2039-01-01",
			"wholiday_list": CALENDAR, "wtimesheet_template": TEMPLATE,
		}),
	):
		frappe.get_doc({"doctype": doctype, "name": name, **fields}).db_insert()
	parent = frappe.get_doc(
		{
			"doctype": "User Timesheet",
			"name": PREFIX + "Timesheet",
			"timesheet_from": WORKER_USER,
			"timesheet_from_name": "Workflow style test",
			"ts_from_template": TEMPLATE,
			"ts_valid_from": "2039-01-03",
			"ts_valid_for": "2039-01-09",
			"ut_status": "Pending Approval",
		}
	)
	parent.db_insert()
	position = frappe.get_doc(
		{
			"doctype": "User Timesheet Position",
			"name": PREFIX + "Position",
			"user_timesheet": parent.name,
			"user": WORKER_USER,
			"status": "Pending Approval",
			"all_hours": 8.0,
			"period": "2039-01",
		}
	)
	position.db_insert()
	position.append(
		"table", {"date": "2039-01-03", "hours": 8.0, "description": "Style test", "utilized_hours": 8.0}
	).db_insert()
	conditions = {
		row.name: row.custom_activation_condition for row in frappe.get_all(
			"Workflow", filters={"document_type": position.doctype, "is_active": 1},
			fields=["name", "custom_activation_condition"],
		)
	}
	for name, condition in conditions.items():
		frappe.db.set_value("Workflow", name, "custom_activation_condition", _exclude_fixture(condition),
			update_modified=False)
	utp_workflow = frappe.get_doc(
		{
			"doctype": "Workflow",
			"workflow_name": PREFIX + "Positions",
			"document_type": position.doctype,
			"workflow_state_field": "status",
			"custom_activation_condition": f"doc.name == {position.name!r}",
			"is_active": 1,
			"send_email_alert": 0,
			"states": [
				{"state": state, "doc_status": "0", "allow_edit": "System Manager"}
				for state in ("Pending Approval", *(state for _, state in ACTIONS))
			],
			"transitions": [
				{
					"state": "Pending Approval",
					"action": action,
					"next_state": target,
					"allowed": "System Manager",
					"allow_self_approval": 1,
					"custom_approver_source": "User Group",
					"custom_approver_group": APPROVERS,
				}
				for action, target in ACTIONS
			],
		}
	).insert(ignore_permissions=True)
	frappe.clear_cache(doctype=position.doctype)
	engine.reconcile_source(position, apply_automatic=False)
	task = frappe.db.exists("Workflow Task", {
		"reference_doctype": position.doctype, "reference_name": position.name,
		"workflow": utp_workflow.name, "approver": APPROVER_USER, "status": "Working",
	})
	if not task:
		frappe.throw("Timesheet style fixture did not open an approval task")
	# The renderer for historical tasks still reads Frappe's stored assignment list.
	frappe.db.set_value("Workflow Task", task, "_assign", frappe.as_json([APPROVER_USER]), update_modified=False)
	save_snapshot(CONDITIONS_SNAPSHOT, conditions)
	settings = frappe.get_single("Timesheet Settings")
	if not any(row.position_status == position.status for row in (settings.visible_list_statuses or [])):
		save_snapshot(VISIBILITY_SNAPSHOT, [row.as_dict() for row in (settings.visible_list_statuses or [])])
		settings.append("visible_list_statuses", {"position_status": position.status, "open_wf_task": 1})
		settings.update_child_table("visible_list_statuses")
	return {"timesheet": parent.name, "position": position.name, "user": APPROVER_USER, "password": PASSWORD}

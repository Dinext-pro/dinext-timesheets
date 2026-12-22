"""Guarded, disposable Timesheets records for mixed-scenario browser acceptance."""

from __future__ import annotations

import frappe
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils.password import update_password

from dinext_timesheets.tests.settings_fixture import (
	discard_snapshot, read_snapshot, restore_timesheet_settings_rows, save_snapshot,
)

CACHE = "workflow_scenario_timesheet_ui_fixture"
POSITION = "User Timesheet Position"
READ_DOCTYPES = ("User Timesheet", POSITION, "Worker", "Timesheet Template", "Working Hours On Date",
	"Holiday List", "Timesheet Settings", "User Group", "Report", "Kanban Board", "Application For Leave", "Comment", "User")


def _guard():
	if not (
		frappe.session.user == "Administrator"
		and getattr(frappe.local, "dev_server", False)
		and frappe.conf.get("workflow_scenarios_test_site")
	):
		raise frappe.PermissionError("Timesheet scenario fixtures require an Administrator on an isolated development test site")


@whitelist_for_tests(methods=["POST"])
def cleanup():
	return _cleanup(CACHE)


def _cleanup(cache):
	_guard()
	data = read_snapshot(cache)
	if not data:
		return {"cleaned": True}
	from dinext_common.tests.ui_test_helpers import _delete_tasks_for

	previous_mute = frappe.flags.get("mute_emails")
	previous_retention = frappe.flags.get("in_workflow_task_retention")
	frappe.flags.mute_emails = True
	try:
		names = data["positions"]
		if data.get("synthetic_rules"):
			for action in frappe.get_all("Workflow Action", filters={
				"reference_doctype": POSITION, "reference_name": ("in", names),
			}, pluck="name"):
				frappe.delete_doc("Workflow Action", action, force=True, ignore_permissions=True)
			rule_doctype = frappe.get_meta("Timesheet Settings").get_field("position_rules").options
			frappe.db.delete(rule_doctype, {"name": ("in", data["synthetic_rules"])})
			frappe.db.delete("Workflow Request Receipt", {"initiator": ("in", data["users"])})
		_delete_tasks_for(POSITION, names)
		_delete_tasks_for("User Timesheet", [data["parent"]])
		for name in names:
			if frappe.db.exists(POSITION, name):
				frappe.delete_doc(POSITION, name, force=True, ignore_permissions=True, ignore_on_trash=True)
		for doctype in ("Workflow Document Context", "Workflow Process"):
			frappe.db.delete(doctype, {"reference_doctype": POSITION, "reference_name": ("in", names)})
			frappe.db.delete(doctype, {"reference_doctype": "User Timesheet", "reference_name": data["parent"]})
		if frappe.db.table_exists("Timesheet Submission Event"):
			frappe.db.delete("Timesheet Submission Event", {"timesheet": data["parent"]})
		if frappe.db.exists("User Timesheet", data["parent"]):
			frappe.delete_doc("User Timesheet", data["parent"], force=True, ignore_permissions=True)
		for name in data["workflows"]:
			if frappe.db.exists("Workflow", name):
				frappe.delete_doc("Workflow", name, force=True, ignore_permissions=True)
		for name, condition in data["previous_conditions"].items():
			if not frappe.db.exists("Workflow", name):
				continue
			if data.get("synthetic_rules"):
				current = frappe.db.get_value("Workflow", name, "custom_activation_condition")
				excluded = f"not (doc.custom_data or '').startswith('{data['parent']}') and ({condition or 'True'})"
				if current != excluded:
					continue
			frappe.db.set_value("Workflow", name, "custom_activation_condition", condition, update_modified=False)
			frappe.clear_document_cache("Workflow", name)
		restore_timesheet_settings_rows(
			position_rules=data["previous_rules"], visible_list_statuses=data.get("previous_visible_rules"),
		)
		for doctype, name in data["dependencies"]:
			if name and frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		for user in data["users"]:
			if frappe.db.exists("User", user):
				clear_sessions(user=user, force=True)
				frappe.delete_doc("User", user, force=True, ignore_permissions=True)
		for role in data["roles"]:
			for doctype in ("DocPerm", "Custom DocPerm"):
				frappe.db.delete(doctype, {"role": role})
			if frappe.db.exists("Role", role):
				frappe.delete_doc("Role", role, force=True, ignore_permissions=True)
		for action in data["actions"]:
			if frappe.db.exists("Workflow Action Master", action):
				frappe.delete_doc("Workflow Action Master", action, force=True, ignore_permissions=True)
		frappe.db.commit()
		discard_snapshot(cache)
		for doctype in (*READ_DOCTYPES, "Workflow Task", "Project", "Project Role", "Task"):
			frappe.clear_cache(doctype=doctype)
		return {"cleaned": True}
	finally:
		frappe.flags.mute_emails = previous_mute
		frappe.flags.in_workflow_task_retention = previous_retention


@whitelist_for_tests(methods=["POST"])
def set_check_status(status: str | None = None):
	_guard()
	if status not in {None, "Pending Approval", "Rejected"}:
		raise frappe.ValidationError("Unknown status for the Timesheet Check fixture")
	if not read_snapshot(CACHE):
		raise frappe.ValidationError("Create the Timesheet fixture before changing its rules")
	settings = frappe.get_single("Timesheet Settings")
	for row in settings.position_rules:
		row.check_timesheet = int(row.timesheet_status == status)
	settings.update_child_table("position_rules")
	return {"check_status": status}


@whitelist_for_tests(methods=["POST"])
def seed():
	return _seed()


@whitelist_for_tests(methods=["POST"])
def seed_compact_history():
	return _seed(compact_history=True)


def _compact_position_history(fixture):
	from dinext_common.workflow_approval import api

	first = fixture.positions[0]
	second = frappe.get_doc({
		"doctype": POSITION, "user_timesheet": fixture.parent.name, "user": fixture.reviewer,
		"status": "Pending Approval", "custom_data": first.custom_data,
	}).insert(ignore_permissions=True, set_name=fixture.marker + "-A2")
	fixture.positions.append(second)
	comment = "Review the current Timesheet position"
	past_comment = "Review from the previous Timesheet round"
	previous_user = frappe.session.user

	def vote(user, transition, *, transitioned, comment=None):
		frappe.set_user(user)
		task = fixture._task_for(first, user)
		if not task:
			raise frappe.ValidationError("The synthetic Timesheet approver has no open task")
		result = api.vote(task, transition_uuid=fixture.marker + transition, comment=comment)
		if result["transitioned"] != transitioned:
			raise frappe.ValidationError("The synthetic Timesheet vote produced an unexpected round outcome")

	try:
		vote(fixture.reviewer, "-A", transitioned=False, comment=past_comment)
		vote(fixture.other, "-A", transitioned=True)
		vote(fixture.reviewer, "-reopen-A", transitioned=True)
		vote(fixture.reviewer, "-A", transitioned=False, comment=comment)
	finally:
		frappe.set_user(previous_user)
	return {"positions": [first.name, second.name], "comment": comment, "past_comment": past_comment}


def _seed(*, compact_history=False):
	_guard()
	cleanup()
	from dinext_timesheets.tests.test_workflow_scenario_timesheet_integration import (
		TestWorkflowScenarioTimesheetIntegration,
	)
	from dinext_common.tests.ui_test_helpers import PASSWORD, _ensure_read_perm, _ensure_role, _ensure_user

	previous_conditions = {
		row.name: row.custom_activation_condition
		for row in frappe.get_all("Workflow", filters={"document_type": POSITION, "is_active": 1},
			fields=["name", "custom_activation_condition"])
	}
	settings = frappe.get_single("Timesheet Settings")
	previous_rules = [row.as_dict() for row in settings.position_rules or []]
	previous_visible_rules = [row.as_dict() for row in settings.visible_list_statuses or []]
	TestWorkflowScenarioTimesheetIntegration.setUpClass()
	fixture = TestWorkflowScenarioTimesheetIntegration()
	try:
		fixture.setUp()
		settings = frappe.get_single("Timesheet Settings")
		settings.set("visible_list_statuses", [
			{"position_status": "Pending Approval", "open_wf_task": 0},
			{"position_status": "Rejected", "open_wf_task": 0},
		])
		settings.update_child_table("visible_list_statuses")
		monitor_role = f"{fixture.marker} Diagram Monitor"
		monitor = f"cy.workflow.diagram.{frappe.generate_hash(length=8)}@example.invalid"
		_ensure_role(monitor_role)
		_ensure_user(monitor, "Timesheet Diagram Monitor", [monitor_role, "Desk User", "Dinext_UT_Full_Access"])
		fixture.workflows[0].append("custom_approval_monitor_roles", {"role": monitor_role})
		fixture.workflows[0].update_child_table("custom_approval_monitor_roles")
		for doctype in READ_DOCTYPES:
			_ensure_read_perm(doctype, fixture.roles[0])
			_ensure_read_perm(doctype, monitor_role)
		for user in (fixture.reviewer, fixture.other, monitor):
			update_password(user, PASSWORD)
			frappe.db.set_value("User", user, "language", "en")
			frappe.clear_cache(user=user)
		history = _compact_position_history(fixture) if compact_history else None
		worker = frappe.get_doc("Worker", {"wuser": fixture.reviewer})
		data = {
			"parent": fixture.parent.name, "positions": [row.name for row in fixture.positions],
			"workflows": [row.name for row in fixture.workflows], "users": [fixture.reviewer, fixture.other, monitor],
			"roles": [*fixture.roles, monitor_role], "actions": [fixture.action, fixture.reopen],
			"previous_conditions": previous_conditions, "previous_rules": previous_rules,
			"previous_visible_rules": previous_visible_rules,
			"dependencies": [("Worker", worker.name), ("Timesheet Template", fixture.template.name),
				("Working Hours On Date", fixture.template.tt_working_hours_on_date),
				("Holiday List", worker.wholiday_list), ("User Group", worker.wuser_group)],
		}
		# A browser fixture commits its source records; unrelated limit-notification jobs
		# are deliberately excluded while the real approval/task projections remain.
		frappe.db.after_commit.reset()
		for callback in fixture.previous_after_commit:
			frappe.db.after_commit.add(callback)
		save_snapshot(CACHE, data)
		frappe.db.commit()
		fixture._cleanups.clear()
		result = {
			"parent": fixture.parent.name, "positions": data["positions"], "workflows": data["workflows"],
			"uuids": [fixture.marker + "-A", fixture.marker + "-B"],
			"actor": fixture.reviewer, "user": fixture.reviewer, "password": PASSWORD,
			"diagram_monitor": monitor,
			"actor_name": fixture.reviewer_name, "other": fixture.other, "other_name": fixture.other_name,
			"action": fixture.action, "reopen_action": fixture.reopen,
			"initial_state": "Pending Approval", "target_state": "Rejected", "comment_is_required": True,
		}
		if history:
			result["history"] = history
		return result
	except Exception:
		frappe.db.rollback()
		discard_snapshot(CACHE)
		raise
	finally:
		if hasattr(fixture, "previous_engine"):
			frappe.conf.enable_parallel_workflow_approval = fixture.previous_engine
			frappe.flags.mute_emails = fixture.previous_mute

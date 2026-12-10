"""Synthetic position-vote fixtures shared by Common and native Cypress runs."""

from __future__ import annotations

import frappe
from dinext_common.tests.ui_test_helpers import PASSWORD, _ensure_user
from dinext_common.workflow_approval.lifecycle import is_engine_enabled
from dinext_common.workflow_approval.scenarios.metadata import next_selection_order
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils import cint
from frappe.utils.password import update_password

from dinext_timesheets.tests.settings_fixture import (
	discard_snapshot,
	restore_timesheet_settings_rows,
	save_snapshot,
)
from dinext_timesheets.tests.test_workflow_scenario_timesheet_integration import (
	TestWorkflowScenarioTimesheetIntegration as ScenarioTimesheetFixture,
)
from dinext_timesheets.tests.timesheet_team_lead_ui import _insert
from dinext_timesheets.tests.workflow_scenario_timesheet_ui import (
	POSITION,
	READ_DOCTYPES,
	_cleanup,
	_guard,
)

CACHE = "timesheet_position_votes_ui_fixture"


class _PositionVotesFixture(ScenarioTimesheetFixture):
	def _workflow(self, index, suffix):
		if not index:
			if self.native:
				# The shared integration fixture enables Common for its own tests.
				frappe.conf.enable_parallel_workflow_approval = self.previous_engine
			self.initial_state = f"{self.marker} In review"
			self.target_state = f"{self.marker} Reviewed"
			for state in (self.initial_state, self.target_state):
				self._master("Workflow State", state, {"workflow_state_name": state})
			self.voter_group = frappe.get_doc({
				"doctype": "User Group",
				"user_group_members": [{"user": user} for user in (self.reviewer, self.other)],
			}).insert(ignore_permissions=True, set_name=f"{self.marker} Voters").name
			_grant_fixture_access(self.roles[0], native=self.native)
		position_key = f"{self.marker}-{suffix}"
		return frappe.get_doc({
			"doctype": "Workflow", "workflow_name": f"{self.marker} {suffix}",
			"document_type": POSITION, "workflow_state_field": "status", "is_active": 1,
			"send_email_alert": 0, "custom_selection_order": next_selection_order(POSITION),
			"custom_activation_condition": (
				f"doc.custom_data == {position_key!r} and doc.status != {self.target_state!r}"
			),
			"states": [
				{"state": state, "doc_status": "0", "allow_edit": self.roles[0]}
				for state in (self.initial_state, self.target_state)
			],
			"transitions": [{
				"state": self.initial_state, "action": self.action, "next_state": self.target_state,
				"allowed": self.roles[0], "allow_self_approval": 1,
				"custom_transition_uuid": position_key, "custom_parallel_approval_policy": "Minimum",
				"custom_minimum_policy": "Strict", "custom_minimum_approvals": 2,
				"custom_approver_source": "User Group", "custom_approver_group": self.voter_group,
				"custom_comment_is_required": 1,
			}],
		}).insert(ignore_permissions=True)


def _grant_fixture_access(role, *, native):
	for doctype in (*READ_DOCTYPES, "Workflow Task", "Project", "Project Role", "Task"):
		layer = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": doctype}) else "DocPerm"
		frappe.get_doc({
			"doctype": layer, "parent": doctype, "parenttype": "DocType",
			"parentfield": "permissions", "role": role, "permlevel": 0, "read": 1,
			"write": int(native and doctype == POSITION),
		}).db_insert()
		frappe.clear_cache(doctype=doctype)


def _add_position_rules(fixture, previous_rules):
	# The integration fixture's temporary rules never leave its transaction.
	restore_timesheet_settings_rows(position_rules=previous_rules)
	settings = frappe.get_single("Timesheet Settings")
	rules = [
		settings.append("position_rules", {
			"position_status": fixture.target_state, "timesheet_status": "Rejected", "threshold": "All",
		}),
		settings.append("position_rules", {
			"position_status": fixture.initial_state, "timesheet_status": "Pending Approval", "threshold": "Any",
		}),
	]
	settings.update_child_table("position_rules")
	return [row.name for row in rules]


def _add_project(fixture):
	project = f"{fixture.marker} Project"
	project_role = f"{fixture.marker} Project Role"
	_insert("Project", project, project_name=project, status="Open", is_active="Yes")
	_insert("Project Role", project_role)
	tasks = []
	for index, position in enumerate(fixture.positions, start=1):
		task = f"{fixture.marker} Task {index}"
		tasks.append(task)
		_insert("Task", task, subject=task, project=project, status="Open", custom_include=1)
		frappe.db.set_value(POSITION, position.name, {
			"project": project, "project_role": project_role, "document_type": "Task", "document_name": task,
		}, update_modified=False)
		_insert("User Timesheet Position Details", f"{fixture.marker} Hours {index}", parent=position.name,
			parenttype=POSITION, parentfield="table", idx=1, date=fixture.parent.ts_valid_from,
			hours=1, description="Synthetic work reviewed in Workflow")
	return [*[("Task", task) for task in tasks], ("Project", project), ("Project Role", project_role)]


@whitelist_for_tests(methods=["POST"])
def cleanup():
	return _cleanup(CACHE)


@whitelist_for_tests(methods=["POST"])
def seed(native=False):
	_guard()
	native = bool(cint(native))
	if is_engine_enabled() == native:
		frappe.throw("The synthetic fixture requires the requested Workflow mode on this site")
	cleanup()
	previous_conditions = {
		row.name: row.custom_activation_condition
		for row in frappe.get_all("Workflow", filters={"document_type": POSITION, "is_active": 1},
			fields=["name", "custom_activation_condition"])
	}
	previous_rules = [row.as_dict() for row in frappe.get_single("Timesheet Settings").position_rules or []]
	_PositionVotesFixture.setUpClass()
	fixture = _PositionVotesFixture()
	fixture.native = native
	try:
		fixture.setUp()
		rules = _add_position_rules(fixture, previous_rules)
		project_dependencies = _add_project(fixture)
		users = [fixture.reviewer, fixture.other]
		observer = f"{fixture.marker.lower()}-outside@example.invalid"
		if not native:
			users.append(observer)
			_ensure_user(observer, "Timesheet reviewer outside the group", [
				fixture.roles[0], "System Manager", "Dinext_UT_Full_Access", "Desk User",
			])
		for user in users:
			update_password(user, PASSWORD)
			frappe.db.set_value("User", user, "language", "en", update_modified=False)
			frappe.clear_cache(user=user)
		actor_tasks = [fixture._task_for(position, fixture.reviewer) for position in fixture.positions]
		other_tasks = [fixture._task_for(position, fixture.other) for position in fixture.positions]
		if (native and any((*actor_tasks, *other_tasks))) or (
			not native and not all((*actor_tasks, *other_tasks))
		):
			frappe.throw("Unexpected personal Workflow Task assignments in the synthetic fixture")
		worker = frappe.get_doc("Worker", {"wuser": fixture.reviewer})
		data = {
			"parent": fixture.parent.name, "positions": [row.name for row in fixture.positions],
			"workflows": [row.name for row in fixture.workflows], "users": users,
			"roles": fixture.roles, "actions": [fixture.action, fixture.reopen],
			"previous_conditions": previous_conditions, "previous_rules": None, "synthetic_rules": rules,
			"dependencies": [
				*project_dependencies,
				("Worker", worker.name),
				("Timesheet Template", fixture.template.name),
				("Working Hours On Date", fixture.template.tt_working_hours_on_date),
				("Holiday List", worker.wholiday_list),
				("User Group", worker.wuser_group),
				("User Group", fixture.voter_group),
				("Workflow State", fixture.initial_state),
				("Workflow State", fixture.target_state),
			],
		}
		frappe.db.after_commit.reset()
		for callback in fixture.previous_after_commit:
			frappe.db.after_commit.add(callback)
		save_snapshot(CACHE, data)
		frappe.db.commit()
		fixture._cleanups.clear()
		return {
			"parent": data["parent"], "positions": data["positions"], "workflows": data["workflows"],
			"uuids": [f"{fixture.marker}-{suffix}" for suffix in ("A", "B")],
			"actor": fixture.reviewer, "other": fixture.other, "observer": observer, "password": PASSWORD,
			"actor_name": fixture.reviewer_name, "role": fixture.roles[0], "action": fixture.action,
			"actor_tasks": actor_tasks, "other_tasks": other_tasks,
			"initial_state": fixture.initial_state, "target_state": fixture.target_state,
		}
	except Exception:
		frappe.db.rollback()
		discard_snapshot(CACHE)
		raise
	finally:
		if hasattr(fixture, "previous_engine"):
			frappe.conf.enable_parallel_workflow_approval = fixture.previous_engine
			frappe.flags.mute_emails = fixture.previous_mute
			frappe.flags.workflow_finalization_errors = fixture.previous_finalization_errors

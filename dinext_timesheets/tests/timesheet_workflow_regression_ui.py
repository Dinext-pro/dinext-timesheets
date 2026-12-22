"""CLI-only fixtures for the two Timesheet Workflow browser regressions."""

import os
from secrets import token_urlsafe

import frappe
from dinext_common.tests.ui_test_helpers import _ensure_user
from dinext_common.workflow_approval import api
from frappe.utils import add_days, today
from frappe.utils.password import update_password

from dinext_timesheets.timesheet_status import first_matching_rule
from dinext_timesheets.tests import position_votes_ui, settings_fixture
from dinext_timesheets.tests.timesheet_resubmission_fixture import ResubmissionFixture
from dinext_timesheets.tests.timesheet_team_lead_ui import _insert
from dinext_timesheets.tests.workflow_scenario_timesheet_ui import POSITION, _cleanup, _guard


RESUBMISSION_FIXTURE = "timesheet_workflow_resubmission_ui"
DEPUTY_FIXTURE = "test_existing_deputy_session"


def _cli():
	if frappe.local.site == "localhost" and os.getenv("DEV_SERVER") == "1" and not getattr(frappe.local, "request", None):
		frappe.local.dev_server = True
		frappe.conf.workflow_scenarios_test_site = True
	_guard()
	frappe.db.sql("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
	frappe.db.rollback()


def _password(user):
	password = f"{token_urlsafe(24)}!7aA"
	update_password(user, password)
	frappe.db.set_value("User", user, "language", "en", update_modified=False)
	frappe.clear_cache(user=user)
	return password


def _clean_resubmission():
	data = settings_fixture.read_snapshot(RESUBMISSION_FIXTURE)
	if data:
		frappe.db.delete("Workflow Request Receipt", {"initiator": ("in", data["users"])})
		data["previous_conditions"] = {
			name: condition for name, condition in data["previous_conditions"].items()
			if frappe.db.get_value("Workflow", name, "custom_activation_condition")
			== f"not (doc.custom_data or '').startswith('{data['parent']}') and ({condition or 'True'})"
		}
		settings_fixture.save_snapshot(RESUBMISSION_FIXTURE, data)
	return _cleanup(RESUBMISSION_FIXTURE)


def cli_seed_resubmission():
	_cli()
	_clean_resubmission()
	conditions = {row.name: row.custom_activation_condition for row in frappe.get_all("Workflow",
		filters={"document_type": POSITION, "is_active": 1}, fields=["name", "custom_activation_condition"])}
	rules = [row.as_dict() for row in frappe.get_single("Timesheet Settings").position_rules or []]
	for counts, status, move_all in (
		({"Approved": 1, "Rejected": 1}, "Rejected", 0),
		({"Editing": 2}, "Rework", 1),
		({"Approved": 1, "Pending Approval": 1}, "Pending Approval", 1),
	):
		rule = first_matching_rule(rules, counts)
		if not rule or (rule["timesheet_status"], int(rule["move_all_positions"])) != (status, move_all):
			frappe.throw(f"The local Position Sets Timesheet rules do not reproduce {status} for {counts}")
	ResubmissionFixture.setUpClass()
	fixture = ResubmissionFixture()
	try:
		fixture.setUp()
		settings_fixture.restore_timesheet_settings_rows(position_rules=rules)
		dependencies = [("User Group", name) for name in fixture.reviewer_groups]
		for role in fixture.roles:
			position_votes_ui._grant_fixture_access(role, native=False)
		for index, position in enumerate(fixture.positions, start=1):
			project = f"{fixture.marker} Project {index}"
			task = f"{fixture.marker} Work {index}"
			role = f"{fixture.marker} Project Role {index}"
			start, end = fixture.parent.ts_valid_from, fixture.parent.ts_valid_for
			_insert("Project", project, project_name=project, status="Open", is_active="Yes",
				expected_start_date=start, expected_end_date=end)
			_insert("Task", task, subject=task, project=project, status="Open", custom_include=1,
				exp_start_date=start, exp_end_date=end)
			_insert("Project Role", role)
			manager = fixture.other if index == 1 else fixture.second_manager
			for participant in (fixture.reviewer, manager):
				_insert("Project Team Details", f"{project} {participant}", parent=project, parenttype="Project",
					parentfield="custom_project_team", pt_participant_type="User", pt_participant=participant,
					pt_role=role, pt_valid_from=start, pt_valid_for=end, allow_approval=int(participant == manager))
			share = f"{task} share"
			_insert("DocShare", share, user=fixture.reviewer, share_doctype="Task", share_name=task, read=1)
			dependencies.extend([("DocShare", share), ("Task", task), ("Project", project), ("Project Role", role)])
			frappe.db.set_value(POSITION, position.name, {
				"project": project, "project_role": role, "document_type": "Task", "document_name": task,
			}, update_modified=False)
			for offset in range(5):
				_insert("User Timesheet Position Details", f"{fixture.marker} Hours {index}-{offset}",
					parent=position.name, parenttype=POSITION, parentfield="table", idx=offset + 1,
					date=add_days(start, offset), hours=4, description="Synthetic work reviewed in Workflow")
		worker = frappe.get_doc("Worker", {"wuser": fixture.reviewer})
		dependencies.extend([("Worker", worker.name), ("Timesheet Template", fixture.template.name),
			("Working Hours On Date", fixture.template.tt_working_hours_on_date),
			("Holiday List", worker.wholiday_list), ("User Group", worker.wuser_group)])
		accounts = {"owner": fixture.reviewer, "lead": fixture.lead, "manager_a": fixture.other,
			"manager_b": fixture.second_manager}
		first, second = fixture.positions
		for position, user, transition in (
			(first, fixture.lead, "approve-A"), (second, fixture.lead, "approve-B"),
			(first, fixture.other, "approve-A"), (second, fixture.second_manager, "B"),
		):
			frappe.set_user(user)
			api.vote(fixture._task_for(position, user), transition_uuid=f"{fixture.marker}-{transition}",
				comment="Synthetic decision for the position")
		frappe.set_user("Administrator")
		if (first.reload().status, second.reload().status, fixture.parent.reload().ut_status) != (
			"Approved", "Rejected", "Rejected",
		):
			frappe.throw("The synthetic approvals did not reach the expected partially rejected state")
		credentials = {"user": fixture.reviewer, "password": _password(fixture.reviewer)}
		data = {"parent": fixture.parent.name, "positions": [row.name for row in fixture.positions],
			"workflows": [row.name for row in fixture.workflows], "users": list(accounts.values()),
			"roles": fixture.roles, "actions": [fixture.action, fixture.reopen, fixture.approve, fixture.edit],
			"previous_conditions": conditions, "previous_rules": None, "dependencies": dependencies}
		frappe.db.after_commit.reset()
		for callback in fixture.previous_after_commit:
			frappe.db.after_commit.add(callback)
		settings_fixture.save_snapshot(RESUBMISSION_FIXTURE, data)
		frappe.db.commit()
		fixture._cleanups.clear()
		return {"parent": data["parent"], "positions": data["positions"], "owner": credentials,
			"edit": fixture.edit, "submit": fixture.reopen}
	except Exception:
		frappe.db.rollback()
		frappe.set_user("Administrator")
		settings_fixture.discard_snapshot(RESUBMISSION_FIXTURE)
		raise


def cli_cleanup_resubmission():
	_cli()
	return _clean_resubmission()


def _deputy_snapshot():
	data = settings_fixture.read_snapshot(position_votes_ui.CACHE)
	if data and not data.get(DEPUTY_FIXTURE):
		frappe.throw("Another synthetic position-vote test is active")
	return data


def cli_seed_deputy():
	_cli()
	_deputy_snapshot()
	fixture = position_votes_ui.seed()
	data = settings_fixture.read_snapshot(position_votes_ui.CACHE)
	try:
		frappe.set_user(fixture["actor"])
		for task_name, transition_uuid in zip(fixture["actor_tasks"], fixture["uuids"], strict=True):
			result = api.vote(task_name, transition_uuid=transition_uuid, comment="First decision for the position")
			if result["transitioned"]:
				frappe.throw("The synthetic position requires a second vote")
		frappe.set_user("Administrator")
		marker = fixture["parent"].lower()
		deputy = f"{marker}-deputy@example.invalid"
		_ensure_user(deputy, "Synthetic ordinary deputy", ["Projects User"])
		password = _password(deputy)
		grant = frappe.get_doc({"doctype": "User Delegate", "delegator": fixture["other"], "delegate": deputy,
			"from_date": today(), "to_date": today()}).insert(ignore_permissions=True)
		data[DEPUTY_FIXTURE] = grant.name
		data["users"].append(deputy)
		data["dependencies"].append(["User Delegate", grant.name])
		settings_fixture.save_snapshot(position_votes_ui.CACHE, data)
		frappe.db.commit()
		return {**fixture, "deputy": {"user": deputy, "password": password}, "grant": grant.name}
	except Exception:
		frappe.db.rollback()
		frappe.set_user("Administrator")
		position_votes_ui.cleanup()
		raise


def cli_revoke_deputy(grant):
	_cli()
	data = _deputy_snapshot()
	if not data or grant != data.get(DEPUTY_FIXTURE):
		frappe.throw("Only the current synthetic delegation can be removed")
	frappe.delete_doc("User Delegate", grant, ignore_permissions=True)
	frappe.db.commit()
	return {"removed": not frappe.db.exists("User Delegate", grant)}


def cli_cleanup_deputy():
	_cli()
	_deputy_snapshot()
	return position_votes_ui.cleanup()

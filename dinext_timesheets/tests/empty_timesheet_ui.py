"""Local Cypress fixture for exercising the empty timesheet card."""

import frappe
from frappe.sessions import clear_sessions
from frappe.tests.ui_test_helpers import whitelist_for_tests
from frappe.utils import cint
from frappe.utils.password import update_password

PREFIX = "cypress-empty-ut-"
TIMESHEET = "User Timesheet"


def _require_admin():
	if frappe.session.user != "Administrator" or not getattr(frappe.local, "dev_server", False):
		raise frappe.PermissionError


def _insert(doctype, fields, **kwargs):
	return frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True, **kwargs)


def ensure_fixture_workflows(marker, user, *, isolated=False):
	from dinext_timesheets.setup.empty_timesheet_workflows import definitions

	names = []
	for index, row in enumerate(definitions(), start=1):
		if not isolated and frappe.db.get_value("Workflow", row["workflow_name"], "is_active"):
			names.append(row["workflow_name"])
			continue
		condition = row["custom_activation_condition"]
		if isolated:
			condition = f"doc.name == {marker!r} and ({condition})"
		row["custom_activation_condition"] = f"doc.timesheet_from == {user!r} and ({condition})"
		row["workflow_name"] = f"{marker}-workflow-{index}"
		row["is_active"] = 1
		row["transitions"][0]["custom_transition_uuid"] = frappe.generate_hash(length=32)
		names.append(frappe.get_doc(row).insert(ignore_permissions=True).name)
	return names


def _native_role(marker):
	return f"{marker}-native-role"


def _grant_native_write(marker, user):
	from doctype_permission.doctype_permission.utils import get_doctype_permission_map

	role = _insert("Role", {"role_name": _native_role(marker)}).name
	if not frappe.db.exists("Custom DocPerm", {"parent": TIMESHEET}):
		# Frappe replaces the standard permissions once a Custom DocPerm exists.
		standard = frappe.get_all("DocPerm", filters={"parent": TIMESHEET}, fields="*", order_by="idx asc")
		for index, row in enumerate(standard, start=1):
			_insert("Custom DocPerm", row, set_name=f"{marker}-base-permission-{index}")
	_insert("Custom DocPerm", {
		"parent": TIMESHEET, "parenttype": "DocType", "parentfield": "permissions",
		"role": role, "permlevel": 0, "if_owner": 1, "read": 1, "write": 1,
	})
	if names := get_doctype_permission_map().get(TIMESHEET):
		parent = names[0]
		condition = f"`tab{TIMESHEET}`.`name` = {frappe.db.escape(marker)}"
		_insert("DocType Permission Condition", {
			"parent": parent, "parenttype": "DocType Permission", "parentfield": "conditions",
			"role": role, "perm_level": "Custom Query",
			"script": f"conditions = {condition!r} if user == {user!r} else 'false'",
			"idx": frappe.db.count("DocType Permission Condition", {"parent": parent}) + 1,
		})
	frappe.clear_cache(doctype=TIMESHEET)
	return role


def _remove_fixture_history(sheet):
	filters = {
		"reference_doctype": sheet.doctype, "reference_name": sheet.name,
		"source_created_at": sheet.creation,
	}
	previous = frappe.flags.in_workflow_task_retention
	frappe.flags.in_workflow_task_retention = True
	try:
		frappe.delete_doc(
			"Workflow Task", frappe.get_all("Workflow Task", filters=filters, pluck="name"),
			ignore_permissions=True, force=True, delete_permanently=True,
		)
	finally:
		frappe.flags.in_workflow_task_retention = previous
	for doctype in ("Workflow Document Context", "Workflow Process"):
		frappe.delete_doc(
			doctype, frappe.get_all(doctype, filters=filters, pluck="name"),
			ignore_permissions=True, force=True, delete_permanently=True,
			flags={"in_workflow_scenario_service": True},
		)


def cli_seed_native():
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled

	from dinext_timesheets.tests.workflow_scenario_timesheet_ui import _guard

	_guard()
	if is_engine_enabled():
		frappe.throw("The synthetic empty timesheet requires the native Workflow mode on this site")
	return seed(native_write=1)


def cli_cleanup(name):
	from dinext_timesheets.tests.workflow_scenario_timesheet_ui import _guard

	_guard()
	return cleanup(name)


@whitelist_for_tests(methods=["POST"])
def seed(native_write=0, schedule=None):
	_require_admin()
	marker = PREFIX + frappe.generate_hash(length=10)
	email = marker + "@example.com"
	roles = ["Dinext_User", "Dinext_Worker"]
	is_native = bool(cint(native_write))
	if is_native:
		roles.append(_grant_native_write(marker, email))
	user = _insert("User", {
		"email": email, "first_name": marker, "send_welcome_email": 0,
		"roles": [{"role": role} for role in roles],
	}).name
	password = frappe.generate_hash(length=25) + "!7aZ"
	update_password(user, password)
	group = _insert("User Group", {"user_group_members": [{"user": user}]}, set_name=marker)
	calendar = _insert("Holiday List", {
		"holiday_list_name": marker, "from_date": "2026-11-01", "to_date": "2026-11-30",
		"holidays": [
			{"holiday_date": "2026-11-07", "description": "Weekend"},
			*([{"holiday_date": "2026-11-08", "description": "Weekend"}] if schedule is None else []),
		],
	})
	hours = _insert("Working Hours On Date", {
		"hod_subject": marker, "hod_from_date": "2026-11-01", "hod_to_date": "2026-11-30",
		"hod_working_hours_table": [{"wht_date": "2026-11-08", "wht_hours": 0}] if schedule == "zero" else [],
	})
	template = _insert("Timesheet Template", {
		"ttsubject": marker, "enabled": 1, "ttreporting_period": "Недельный",
		"hours_on_date": 8, "working_days": 0, "minimum_hours": 0, "maximum_hours": 0,
		"tt_working_hours_on_date": hours.name,
		"doctype_for_timesheet": [{"dtdoctype": "Task"}],
	})
	worker = _insert("Worker", {
		"wuser": user, "wuser_group": group.name, "wtimesheet_template": template.name,
		"wholiday_list": calendar.name, "wvalid_from": "2026-11-01",
	})
	workflows = ensure_fixture_workflows(marker, user, isolated=is_native)
	sheet = _insert(TIMESHEET, {
		"timesheet_from": user, "timesheet_from_name": marker, "ts_valid_from": "2026-11-07",
		"ts_valid_for": "2026-11-08", "ts_from_template": template.name, "ut_status": "Draft",
	}, set_name=marker)
	if is_native:
		frappe.db.set_value(TIMESHEET, sheet.name, "owner", user, update_modified=False)
	return {
		"name": sheet.name, "user": user, "password": password, "worker": worker.name,
		"calendar": calendar.name, "template": template.name, "group": group.name,
		"workflow": workflows[0], "return_workflow": workflows[1],
	}


@whitelist_for_tests(methods=["POST"])
def cleanup(name):
	_require_admin()
	if not name.startswith(PREFIX):
		raise frappe.ValidationError
	sheet = frappe.get_doc(TIMESHEET, name)
	user = sheet.timesheet_from
	if user != name + "@example.com":
		raise frappe.ValidationError
	clear_sessions(user, force=True)
	worker = frappe.get_doc("Worker", {"wuser": user})
	frappe.db.delete("Timesheet Submission Event", {"timesheet": name})
	frappe.delete_doc(TIMESHEET, name, ignore_permissions=True, force=True)
	_remove_fixture_history(sheet)
	for index in (1, 2):
		frappe.delete_doc("Workflow", f"{name}-workflow-{index}", ignore_permissions=True,
			force=True, ignore_missing=True)
	frappe.delete_doc("Worker", worker.name, ignore_permissions=True, force=True)
	hours = frappe.db.get_value("Timesheet Template", worker.wtimesheet_template, "tt_working_hours_on_date")
	for doctype, value in (
		("Timesheet Template", worker.wtimesheet_template),
		("Working Hours On Date", hours),
		("Holiday List", worker.wholiday_list),
		("User Group", worker.wuser_group),
		("User", user),
	):
		frappe.delete_doc(doctype, value, ignore_permissions=True, force=True)
	role = _native_role(name)
	if frappe.db.exists("Role", role):
		frappe.db.delete("DocType Permission Condition", {"role": role})
		frappe.db.delete("Custom DocPerm", {"parent": TIMESHEET, "role": role})
		frappe.db.delete("Custom DocPerm", {"parent": TIMESHEET, "name": ("like", f"{name}-base-permission-%")})
		frappe.delete_doc("Role", role, ignore_permissions=True, force=True)
		frappe.clear_cache(doctype=TIMESHEET)
	return True

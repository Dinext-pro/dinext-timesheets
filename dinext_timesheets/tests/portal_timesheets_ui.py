"""Synthetic Desk fixtures, restricted to the same local and CI sites as the cabinets."""

import re

import frappe
from dinext_common.tests import portal_cabinet_ui
from frappe.utils import add_days, get_first_day, getdate

from dinext_timesheets.portal_timesheets import PLAN, SHEET
from dinext_timesheets.timesheet_status import PARENT_APPROVED, PARENT_PENDING


def _permissions(key, prefix):
	role = f"Cabinet access {key}"
	for doctype in ("Worker", SHEET):
		table = "Custom DocPerm" if frappe.db.exists("Custom DocPerm", {"parent": doctype}) else "DocPerm"
		frappe.get_doc(
			doctype=table,
			parent=doctype,
			parenttype="DocType",
			parentfield="permissions",
			role=role,
			permlevel=0,
			read=1,
		).db_insert()
		# Constrain this temporary role to the Worker and timesheet names of this test run.
		condition = (
			frappe.qb.DocType(doctype).name.like(prefix + "%").get_sql(quote_char="`", with_namespace=True)
		)
		for parent in frappe.get_all("DocType Permission", filters={"ref_doctype": doctype}, pluck="name"):
			frappe.get_doc(
				doctype="DocType Permission Condition",
				parent=parent,
				parenttype="DocType Permission",
				parentfield="conditions",
				role=role,
				perm_level="Custom Query",
				script=f"conditions = {condition!r}",
				idx=frappe.db.count("DocType Permission Condition", {"parent": parent}) + 1,
			).db_insert()


def _clear_permission_cache():
	for doctype in ("Worker", SHEET):
		frappe.clear_cache(doctype=doctype)
	frappe.cache.delete_value("doctype_permission_map")


def seed():
	portal_cabinet_ui.guard()
	if not frappe.db.exists("DocType", PLAN):
		raise frappe.DoesNotExistError(PLAN)
	fixture = portal_cabinet_ui.seed()
	key = fixture["key"]
	prefix = f"CabinetTS-{key}-"
	try:
		_permissions(key, prefix)
		own = frappe.db.get_value("Employee", {"user_id": fixture["employee"]}, "name")
		peer = f"cabinet-{key}-peer@example.invalid"
		frappe.db.set_value("Employee", {"user_id": peer}, "reports_to", own)
		first = get_first_day(getdate())
		prev = get_first_day(first, d_months=-1)
		earliest = get_first_day(first, d_months=-3)
		history = get_first_day(first, d_months=-2)

		def insert(doctype, suffix, **fields):
			# Use saved snapshots to test approval and arithmetic without posting journal entries,
			# scheduling timesheets or recalculating the supplied historical totals.
			name = prefix + suffix
			frappe.get_doc({"doctype": doctype, "name": name, **fields}).db_insert()
			return name

		for user, suffix, rate in ((fixture["employee"], "A", 75), (peer, "B", 50)):
			worker = insert("Worker", suffix, wuser=user, wfullname=prefix + suffix, wvalid_from=earliest)
			for index, (day, pct) in enumerate(((earliest, 60), (prev, 0), (first, rate)), 1):
				insert(
					PLAN,
					f"{suffix}-{index}",
					parent=worker,
					parenttype="Worker",
					parentfield="utilization",
					idx=index,
					util_valid_from=day,
					utilization=pct,
				)

		def timesheet(user, suffix, start, norm, planned, actual, status=PARENT_APPROVED):
			return insert(
				SHEET,
				suffix,
				timesheet_from=user,
				timesheet_from_name=prefix + suffix,
				ts_valid_from=start,
				ts_valid_for=add_days(start, 4),
				ut_status=status,
				total_hours_to_work=norm,
				total_hours_worked=norm,
				utilization_hours_plan=planned,
				total_hours_utilized=actual,
			)

		fixture["sheet"] = timesheet(fixture["employee"], "own", first, 40, 30, 35)
		timesheet(fixture["employee"], "pending", add_days(first, 7), 20, 15, 10, PARENT_PENDING)
		timesheet(fixture["employee"], "previous", prev, 20, 0, 5, PARENT_PENDING)
		timesheet(fixture["employee"], "zero", earliest, 20, 12, 0)
		timesheet(fixture["employee"], "history", history, 40, 24, 27.3)
		timesheet(peer, "indirect", first, 10, 5, 3)
		timesheet(fixture["lead"], "manager", first, 200, 180, 190)
		frappe.db.commit()
		_clear_permission_cache()
		for user in (fixture["employee"], fixture["lead"]):
			frappe.clear_cache(user=user)
		return fixture
	except Exception:
		frappe.db.rollback()
		cleanup(key)
		raise


def cleanup(key):
	portal_cabinet_ui.guard()
	if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9]{9}", key):
		raise ValueError("Invalid fixture key")
	for doctype in (SHEET, PLAN, "Worker"):
		frappe.db.delete(doctype, {"name": ["like", f"CabinetTS-{key}-%"]})
	frappe.db.delete("DocType Permission Condition", {"role": f"Cabinet access {key}"})
	result = portal_cabinet_ui.cleanup(key)
	_clear_permission_cache()
	return result

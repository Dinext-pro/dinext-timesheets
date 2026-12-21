"""Read monthly cabinet metrics from visible Workers and User Timesheets."""

from collections import Counter, defaultdict
from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, get_first_day, get_last_day, getdate
from frappe.utils.caching import request_cache

from dinext_timesheets.timesheet_status import (
	APPROVED_TIMESHEET_STATUSES,
	PARENT_STATUSES,
	UT_STATUS_FROM_RUSSIAN,
)

try:
	from dinext_common.portal.cabinets import data, widgets
except ModuleNotFoundError as error:
	if error.name not in {"dinext_common.portal", "dinext_common.portal.cabinets"}:
		raise
	# The dashboard provider omits cabinet widgets on these versions.
	data = widgets = None

SHEET = "User Timesheet"
PLAN = "Worker Utilization Table"
SHEET_FIELDS = [
	"name",
	"timesheet_from",
	"ts_valid_from",
	"ts_valid_for",
	"ut_status",
	"total_hours_worked",
	"total_hours_to_work",
	"utilization_hours_plan",
	"total_hours_utilized",
]


def personal_utilization(workspace, options):
	return _load(workspace, options, team=False, utilization=True)


def team_utilization(workspace, options):
	return _load(workspace, options, team=True, utilization=True)


def personal_time(workspace, options):
	return _load(workspace, options, team=False, utilization=False)


def team_time(workspace, options):
	return _load(workspace, options, team=True, utilization=False)


def _readable(doctype, names):
	"""Apply document hooks in addition to the list query, including on older sites."""
	try:
		from doctype_permission.doctype_permission.batch_read import readable_document_names
	except ModuleNotFoundError as error:
		if error.name != "doctype_permission.doctype_permission.batch_read":
			raise
		return {name for name in names if frappe.has_permission(doctype, "read", doc=name)}
	return readable_document_names(doctype, names)


@request_cache
def _members(viewer, team):
	employee = widgets.actor()
	if not employee:
		return {}
	if not team:
		return {employee.name: employee}
	members = widgets.team(employee)
	allowed = _readable("Employee", members)
	return {key: row for key, row in members.items() if key in allowed and row.user_id != viewer}


@request_cache
def _worker_plans(viewer, users):
	if not frappe.db.exists("DocType", PLAN) or not frappe.has_permission("Worker", "read"):
		return {}
	meta = frappe.get_meta("Worker")
	table = meta.get_field("utilization")
	fields = ["wuser", "wvalid_from", "wvalid_for"]
	if (
		not table
		or table.options != PLAN
		or (cint(table.permlevel) and cint(table.permlevel) not in meta.get_permlevel_access("read"))
		or not set(fields).issubset(meta.get_permitted_fieldnames())
		or not {"util_valid_from", "utilization"}.issubset(
			frappe.get_meta(PLAN).get_permitted_fieldnames(parenttype="Worker")
		)
	):
		return {}
	workers = data.read("Worker", ["name", *fields], {"wuser": ["in", users], "docstatus": ["<", 2]})
	allowed = _readable("Worker", [worker.name for worker in workers])
	parents = {w.name: w for w in workers if w.name in allowed and w.wuser in users and w.wvalid_from}
	if not parents:
		return {}

	# Child rows have no independent read permission. Both the parent and its fields were checked above.
	plans = {worker.wuser: [] for worker in parents.values()}
	for row in frappe.get_list(
		PLAN,
		parent_doctype="Worker",
		limit_page_length=0,
		fields=["parent", "util_valid_from", "utilization"],
		filters={"parenttype": "Worker", "parentfield": "utilization", "parent": ["in", list(parents)]},
		order_by="util_valid_from desc, idx asc",
	):
		worker = parents[row.parent]
		if row.util_valid_from:
			plans[worker.wuser].append(
				(
					max(getdate(worker.wvalid_from), getdate(row.util_valid_from)),
					getdate(worker.wvalid_for) if worker.wvalid_for else None,
					row.utilization,
				)
			)
	return plans


def effective_plan(intervals, day):
	"""Use the most recent effective row within Worker validity. Zero is an explicit plan."""
	active = (row for row in intervals if row[0] <= day and (not row[1] or day <= row[1]))
	latest = max(active, key=lambda row: row[0], default=None)
	return float(latest[2]) if latest and latest[2] is not None else None


@request_cache
def _sheets(viewer, users, first, last):
	rows = data.read(
		SHEET,
		SHEET_FIELDS.copy(),
		{"timesheet_from": ["in", users], "ts_valid_from": ["between", [first, last]], "docstatus": ["<", 2]},
		order_by="ts_valid_from desc, name asc",
	)
	allowed = _readable(SHEET, [row.name for row in rows])
	return [
		row
		for row in rows
		if row.name in allowed
		and row.timesheet_from in users
		and row.ts_valid_from
		and first <= getdate(row.ts_valid_from) <= last
	]


def _month(value, today):
	if isinstance(value, str):
		try:
			day = date.fromisoformat(value + "-01" if len(value) == 7 else value)
			if 1900 <= day.year <= 2100:
				return get_first_day(day)
		except ValueError:
			pass
	return get_first_day(today)


def _status(row):
	return UT_STATUS_FROM_RUSSIAN.get(row.ut_status, row.ut_status)


def _label(status):
	return _(status, context="Dinext.Timesheet") if status else _("Unspecified timesheet status")


def _percentage(amount, base):
	return round(100 * amount / base, 2) if base else None


def _utilization_shortfall(value):
	try:
		shortfall = float(value)
	except (TypeError, ValueError):
		return 5
	return shortfall if 0 <= shortfall <= 100 else 5


def utilization_totals(rows, plans):
	"""Keep the same approved records in all three sums, including a genuine zero plan."""
	comparable = [
		row
		for row in rows
		if row.ut_status in APPROVED_TIMESHEET_STATUSES
		and row.total_hours_to_work is not None
		and row.utilization_hours_plan is not None
		and row.total_hours_utilized is not None
		and effective_plan(plans.get(row.timesheet_from, ()), getdate(row.ts_valid_from)) is not None
	]
	norm = sum(float(row.total_hours_to_work) for row in comparable)
	planned = sum(float(row.utilization_hours_plan) for row in comparable)
	actual = sum(float(row.total_hours_utilized) for row in comparable)
	return {
		"compared": len({row.timesheet_from for row in comparable}),
		"norm": round(norm, 2) if comparable else None,
		"plan_hours": round(planned, 2) if comparable else None,
		"actual_hours": round(actual, 2) if comparable else None,
		"plan": _percentage(planned, norm),
		"actual": _percentage(actual, norm),
		"variance": _percentage(actual - planned, norm),
		"fulfillment": _percentage(actual, planned),
	}


def _working_hours(rows):
	complete = [
		row for row in rows if row.total_hours_to_work is not None and row.total_hours_worked is not None
	]
	norm = sum(float(row.total_hours_to_work) for row in complete)
	worked = sum(float(row.total_hours_worked) for row in complete)
	return {
		"norm": round(norm, 2) if complete else None,
		"worked": round(worked, 2) if complete else None,
		"progress": _percentage(worked, norm),
	}


def _trend(viewer, users, first, months, current, plans):
	# The time widget and utilization widget share the same request-local current month read.
	periods = [get_first_day(first, d_months=offset) for offset in range(1 - months, 1)]
	by_month = defaultdict(list)
	if months > 1:
		for row in _sheets(viewer, users, periods[0], get_last_day(periods[-2])):
			by_month[get_first_day(row.ts_valid_from)].append(row)
	by_month[first] = current
	series = []
	for start in periods:
		totals = utilization_totals(by_month[start], plans)
		series.append({"month": start.isoformat(), "plan": totals["plan"], "actual": totals["actual"]})
	return series


def _details(rows, members, plans, as_of, team, links):
	by_user = defaultdict(list)
	for row in rows:
		by_user[row.timesheet_from].append(row)
	photos = data.employee_photos(tuple(sorted(members))) if team else {}
	result = []
	for member in sorted(members.values(), key=lambda item: item.employee_name or ""):
		user = member.user_id if team else frappe.session.user
		sheets = by_user[user]
		values = (
			_working_hours(sheets)
			if plans is None
			else {
				**utilization_totals(sheets, plans),
				"effective": effective_plan(plans.get(user, ()), as_of),
			}
		)
		result.append(
			{
				**values,
				"employee": member.employee_name if team else None,
				"photo": photos.get(member.name),
				"sheets": [
					{
						"name": row.name if links else None,
						"start": getdate(row.ts_valid_from).isoformat(),
						"end": getdate(row.ts_valid_for).isoformat() if row.ts_valid_for else None,
						"status": _label(_status(row)),
					}
					for row in sheets
				],
			}
		)
	return result


def _load(workspace, options, *, team, utilization):
	viewer = frappe.session.user
	if not frappe.has_permission(SHEET, "read") or not (members := _members(viewer, team)):
		return None
	users = tuple(sorted({m.user_id for m in members.values() if m.user_id})) if team else (viewer,)
	if not users:
		return None
	plans = _worker_plans(viewer, users) if utilization else None
	if utilization and not any(plans.values()):
		return None
	today = getdate()
	first = _month(options.get("month"), today)
	last = get_last_day(first)
	as_of = today if first <= today <= last else last
	rows = _sheets(viewer, users, first, last)
	status = options.get("status") if not utilization else None
	if status in PARENT_STATUSES:
		rows = [row for row in rows if _status(row) == status]

	chart = bool(cint(options.get("show_chart", 1)))
	links = bool(cint(options.get("show_links", 1)))
	statuses = Counter(_status(row) for row in rows)
	result = {
		"workspace": workspace,
		"month": first.isoformat(),
		"previous": get_first_day(first, d_months=-1).isoformat() if first > date(1900, 1, 1) else None,
		"next": get_first_day(first, d_months=1).isoformat() if first < date(2100, 12, 1) else None,
		"team": team,
		"status_filter": _label(status) if status in PARENT_STATUSES else None,
		"members": len(members),
		"approved": len({r.timesheet_from for r in rows if r.ut_status in APPROVED_TIMESHEET_STATUSES}),
		"statuses": [{"label": _label(key), "count": count} for key, count in statuses.items()],
		"chart": chart,
		"limit": data.item_limit(options, 3),
		"list": widgets.list_link("Open timesheets", SHEET, {"name": ["in", [r.name for r in rows]]})
		if links and rows
		else None,
	}
	if utilization:
		result.update(utilization_totals(rows, plans))
		result["as_of"] = as_of.isoformat()
		effective = [effective_plan(plans.get(user, ()), as_of) for user in users]
		result["effective"] = sorted({pct for pct in effective if pct is not None})
		# Leave navigation available when browsing a month outside the worker's contract.
		if not options.get("month") and not result["effective"] and not result["compared"]:
			return None
		if chart:
			months = min(12, max(1, cint(options.get("months")) or 6))
			result["trend"] = _trend(viewer, users, first, months, rows, plans)
			result["utilization_shortfall"] = _utilization_shortfall(options.get("utilization_shortfall"))
	else:
		result.update(_working_hours(rows))
	if cint(options.get("show_details", 1)):
		result["details"] = _details(rows, members, plans, as_of, team, links)
	return result

"""Navigation and Portal widgets contributed to Dinext Dashboard."""

CARDS = (
	{
		"section": "My Work",
		"element_type": "Workspace",
		"target": "My Timesheets",
		"label": "My Timesheets",
		"description": "Personal time-tracking hub: your timesheets, leave and expense requests, pending approvals, utilization reports, and related settings.",
		"icon": "hr",
	},
)


def provide():
	result = {
		"priority": 40,
		"sources": {"Dinext": {"items": CARDS}},
	}
	try:
		from dinext_common.portal.cabinets import registry
	except ModuleNotFoundError as error:
		if error.name not in {"dinext_common.portal", "dinext_common.portal.cabinets"}:
			raise
		return result
	if getattr(registry, "INSIGHTS_VERSION", 0) >= 1:
		result.update(cabinet_widgets(registry))
	return result


def cabinet_widgets(registry):
	from frappe import _

	from dinext_timesheets.timesheet_status import PARENT_STATUSES

	month = registry.field("month", "Month (leave blank for current month)", "Date")
	trend = [
		registry.field("months", "Trend length in months (1-12)", "Int", default=6),
		registry.field("utilization_shortfall", "Allowed utilization shortfall (pp)", "Float", default=5),
	]
	status = registry.field(
		"status",
		"Timesheet Status",
		"Select",
		options=[
			{"value": "", "label": _("All timesheet statuses")},
			*[{"value": key, "label": _(key, context="Dinext.Timesheet")} for key in PARENT_STATUSES],
		],
	)
	common = [
		registry.field("show_chart", "Show chart", "Check", default=1),
		registry.field("show_details", "Show details", "Check", default=1),
		registry.field("items", "Rows before expanding (1-50)", "Int", default=3),
		registry.field("show_links", "Show timesheet links", "Check", default=1),
	]
	types = {}
	patches = []
	for page, key, loader, label, options, x, y, w, h in (
		(
			registry.CABINET,
			"cabinet-utilization",
			"personal_utilization",
			_("My utilization"),
			trend,
			8,
			4,
			4,
			8,
		),
		(registry.CABINET, "cabinet-time", "personal_time", _("My working hours"), [status], 8, 20, 4, 8),
		(registry.TEAM, "team-utilization", "team_utilization", _("Team utilization"), trend, 0, 14, 8, 10),
		(registry.TEAM, "team-time", "team_time", _("Team working hours"), [status], 8, 24, 4, 12),
	):
		kind = "timesheets_" + loader
		types[kind] = {
			"app": "dinext_timesheets",
			"category": _("My Timesheets"),
			"label": label,
			"load": "dinext_timesheets.portal_timesheets." + loader,
			"asset": [
				"dinext-portal-timesheets.bundle.js",
				"dinext-portal-timesheets.bundle.css",
			],
			"fields": [month, *options, *common],
		}
		patches.append(
			{
				"page": page,
				"action": "add",
				"id": key,
				"values": {"kind": kind, "title": label, "x": x, "y": y, "w": w, "h": h},
			}
		)
	return {"types": types, "patches": patches}

"""Default navigation and personal lists contributed to Dinext."""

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
	return {
		"priority": 40,
		"sources": {"Dinext": {"items": CARDS}},
	}

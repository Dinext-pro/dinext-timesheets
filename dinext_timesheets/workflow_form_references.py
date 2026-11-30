"""Workflow approval references for a Timesheet form."""

import frappe


def timesheet_positions(source) -> tuple[str, list[str]]:
	from dinext_common.workflow_approval.permissions import prepare_source_permissions

	doctype = "User Timesheet Position"
	names = frappe.get_all(doctype, filters={"user_timesheet": source.name}, pluck="name")
	permissions = {}
	prepare_source_permissions(
		[{"reference_doctype": doctype, "reference_name": name} for name in names],
		frappe.session.user,
		permissions,
	)
	return doctype, [
		name for name in names
		if (permissions[(doctype, name)] if (doctype, name) in permissions
			else frappe.has_permission(doctype, "read", doc=name))
	]


def diagram_position_labels(source, positions) -> dict[str, str]:
	"""Name the authorized positions passed by the Common workflow diagram."""
	projects = sorted({project for position in positions if (project := position.get("project"))})
	project_names = {}
	if projects:
		try:
			rows = frappe.get_list(
				"Project", filters={"name": ("in", projects)}, fields=["name", "project_name"], limit_page_length=0,
			)
			project_names = {row.name: row.get("project_name") for row in rows}
		except frappe.PermissionError:
			pass
	return {
		position.name: " · ".join(filter(None, (
			project_names.get(position.get("project")) or position.get("project"),
			position.get("project_role"),
			position.name,
		)))
		for position in positions
	}

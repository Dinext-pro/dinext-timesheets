# Copyright (c) 2026, Dinext and contributors
# For license information, please see license.txt

"""Install / migrate hooks for Dinext Timesheets."""

from __future__ import annotations

import json
from pathlib import Path

import frappe

from dinext_timesheets.setup.dinext_hub import register_dinext_hub_items

OWNED_PROJECT_TEAM_FIELDS = (
	"pt_worker",
	"allow_approval",
)


def detach_owned_project_team_fields() -> None:
	"""Detach DocFields re-owned as Custom Fields before fixture sync.

	CI still pins dinext_projects releases that define these as DocFields.
	`after_install` runs before sync_fixtures, so delete_fields makes install idempotent.
	"""
	from frappe.model import delete_fields

	delete_fields({"Project Team Details": list(OWNED_PROJECT_TEAM_FIELDS)}, delete=0)
	frappe.clear_cache(doctype="Project Team Details")


def before_install() -> None:
	frappe.flags.seed_timesheets_workflow_configuration = "dinext_timesheets" not in frappe.get_installed_apps()


def seed_initial_workflow_configuration() -> None:
	from frappe.modules.import_file import import_doc

	for filename in ("role.json", "custom_docperm.json", "doctype_permission.json", "workflow.json"):
		path = Path(frappe.get_app_path("dinext_timesheets", "setup", "defaults", filename))
		for record in json.loads(path.read_text(encoding="utf-8")):
			doctype = record["doctype"]
			identity = {
				"Custom DocPerm": ("parent", "role", "permlevel", "if_owner"),
				"DocType Permission": ("ref_doctype",),
				"Workflow": ("document_type",),
			}.get(doctype, ("name",))
			if not frappe.db.exists(doctype, {key: record[key] for key in identity}):
				import_doc(record, path=str(path))


def seed_workflow_configuration_on_install() -> None:
	"""Apply editable defaults after the first fixture sync, once per app installation."""
	if frappe.flags.seed_timesheets_workflow_configuration:
		from dinext_timesheets.patches.v1_0.install_empty_timesheet_workflows import (
			execute as seed_empty_timesheets,
		)
		from dinext_timesheets.timesheet_settings import seed_default_rules

		seed_initial_workflow_configuration()
		seed_default_rules()
		seed_empty_timesheets()
		frappe.flags.seed_timesheets_workflow_configuration = False


def after_install() -> None:
	from dinext_timesheets.submission_discipline import ensure_submission_tracking
	ensure_submission_tracking()
	detach_owned_project_team_fields()
	register_dinext_hub_items()


def after_migrate() -> None:
	from dinext_timesheets.submission_discipline import ensure_submission_tracking
	from dinext_timesheets.timesheet_settings import seed_default_rules

	ensure_submission_tracking()
	seed_default_rules()
	from dinext_timesheets.dinext_timesheets.user_timesheet._disable_cutover_scripts import (
		run as disable_cutover_scripts,
	)

	register_dinext_hub_items()
	# Fixtures still ship enabled=1 CS/SS; without this, migrate re-enables
	# V10 / UT_Accept_WF / Set Timesheet Status and form RPC goes bare again.
	disable_cutover_scripts()
	from dinext_timesheets.setup.deadlines import configure_deadline_metadata

	configure_deadline_metadata()

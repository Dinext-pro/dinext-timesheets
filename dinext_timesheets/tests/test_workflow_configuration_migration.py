import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from dinext_timesheets import hooks, install


class TestWorkflowConfigurationMigration(TestCase):
	def test_customer_owned_configuration_is_not_reimported(self):
		fixture_doctypes = {row["doctype"] for row in hooks.fixtures if isinstance(row, dict)}
		for doctype in ("Workflow", "Role", "Custom DocPerm", "DocType Permission"):
			self.assertNotIn(doctype, fixture_doctypes)
		app = Path(install.__file__).parent
		for filename in ("workflow.json", "role.json", "custom_docperm.json", "doctype_permission.json"):
			self.assertFalse((app / "fixtures" / filename).exists(), filename)
			self.assertTrue((app / "setup" / "defaults" / filename).exists(), filename)

	def test_skipped_historical_patches_do_not_restore_revoked_rights(self):
		patches = (Path(install.__file__).parent / "patches.txt").read_text().splitlines()
		for patch_name in (
			"configure_parallel_workflows",
			"configure_parallel_workflows_v2",
			"grant_timesheet_approver_report_permission",
		):
			self.assertNotIn(f"dinext_timesheets.patches.v1_0.{patch_name}", patches)
		self.assertNotIn("dinext_timesheets.workflow_permissions.restore_workflow_task_base_read", hooks.after_migrate)

	def test_first_install_seeds_defaults_but_upgrade_and_reinstall_do_not(self):
		flags = Mock()
		with (
			patch.object(install.frappe, "flags", flags),
			patch.object(install.frappe, "get_installed_apps", return_value=["dinext_timesheets"]) as apps,
			patch.object(install, "seed_initial_workflow_configuration") as seed,
			patch("dinext_timesheets.patches.v1_0.seed_timesheet_management_rules.execute") as seed_management,
			patch("dinext_timesheets.patches.v1_0.install_empty_timesheet_workflows.execute") as seed_empty,
			patch("dinext_timesheets.timesheet_settings.seed_default_rules") as seed_rollup,
		):
			install.before_install()
			install.seed_workflow_configuration_on_install()
			seed.assert_not_called()
			apps.return_value = ["frappe", "dinext_common"]
			install.before_install()
			install.seed_workflow_configuration_on_install()
			install.seed_workflow_configuration_on_install()
			seed.assert_called_once_with()
			seed_management.assert_not_called()
			seed_empty.assert_called_once_with()
			seed_rollup.assert_called_once_with()

	def test_stock_position_submission_and_return_use_timesheet_candidates(self):
		app = Path(install.__file__).parent
		workflows = json.loads((app / "setup/defaults/workflow.json").read_text())
		workflow = next(row for row in workflows if row["document_type"] == "User Timesheet Position")
		self.assertEqual(
			{
				(row["action"], row["state"]): (
					row.get("custom_approver_source"), row.get("custom_approver_provider"),
					row["custom_parallel_approval_policy"],
				)
				for row in workflow["transitions"] if row["action"] in {"Submit for Approval", "Edit"}
			},
			{
				("Submit for Approval", "Editing"): (
					"Registered Source", "Timesheet Worker and Team Lead at Period End", "Any",
				),
				("Edit", "Pending Approval"): (
					"Registered Source", "Timesheet Worker and Team Lead at Period End", "Any",
				),
				("Edit", "Rejected"): (
					"Registered Source", "Timesheet Worker and Team Lead at Period End", "Any",
				),
				("Edit", "Approved"): (
					"Registered Source", "Timesheet Worker and Team Lead at Period End", "Any",
				),
			},
		)
		for row in workflow["transitions"]:
			if row["action"] in {"Approve", "Reject"}:
				self.assertIsNone(row.get("custom_approver_provider"))

	def test_settings_exposes_position_rules_and_keeps_management_archive_off_form(self):
		doctypes = Path(install.__file__).parent / "dinext_timesheets/doctype"
		settings = json.loads((doctypes / "timesheet_settings/timesheet_settings.json").read_text())
		fields = {row["fieldname"] for row in settings["fields"]}
		self.assertIn("position_rules", fields)
		self.assertTrue(fields.isdisjoint({"management_section", "management_rules"}))
		archive = json.loads((doctypes / "timesheet_workflow_management_rule/timesheet_workflow_management_rule.json").read_text())
		self.assertTrue({"workflow", "transition_uuid", "scope", "authority_date"} <= {
			row["fieldname"] for row in archive["fields"] if row.get("read_only")
		})

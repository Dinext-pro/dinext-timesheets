from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import frappe
from dinext_common.workflow_approval.scenarios.metadata import validate_condition

from dinext_timesheets import empty_timesheet_workflow as empty
from dinext_timesheets.setup import empty_timesheet_workflows as defaults


class TestEmptyTimesheetScenarios(TestCase):
	def test_configured_native_workflow_disables_the_legacy_command(self):
		from dinext_timesheets import workflow_scenario_actions

		parent = frappe._dict(name="UT", ut_status="Approved", check_permission=Mock())
		meta = frappe._dict(has_field=lambda fieldname: fieldname == empty.STATE_FIELD)
		with (
			patch.object(workflow_scenario_actions, "is_active", return_value=False),
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(frappe, "get_meta", return_value=meta),
			patch.object(empty, "_can_manage", return_value=True) as manage,
			patch.object(empty, "_apply_legacy_action") as legacy,
			patch.object(empty, "_", str),
		):
			self.assertEqual(empty.get_actions(parent.name), [])
			with self.assertRaises(frappe.PermissionError):
				empty.apply_action(parent.name, "Return to Editing")
		manage.assert_not_called()
		legacy.assert_not_called()

	def test_legacy_command_still_applies_before_the_empty_workflow_schema_is_installed(self):
		from dinext_timesheets import workflow_scenario_actions

		with (
			patch.object(workflow_scenario_actions, "is_active", return_value=False),
			patch.object(frappe, "get_meta", return_value=frappe._dict(has_field=lambda _field: False)),
			patch.object(empty, "_apply_legacy_action", return_value={"timesheet": "UT"}) as legacy,
		):
			self.assertEqual(empty.apply_action("UT", "Approve", "request"), {"timesheet": "UT"})
		legacy.assert_called_once_with("UT", "Approve", "request")

	def test_native_choices_respect_configured_candidates_and_source_write(self):
		from dinext_common.workflow_approval import candidates
		from frappe.model import workflow

		parent = frappe._dict(doctype="User Timesheet", name="UT")
		approve = frappe._dict(action="Approve", next_state="Approved")
		return_to_editing = frappe._dict(action="Return to Editing", next_state="Rework")
		transitions = [approve, return_to_editing]
		definition = frappe._dict(states=[
			frappe._dict(state="Approved", update_field="ut_status", update_value="Approved"),
			frappe._dict(state="Rework", update_field="ut_status", update_value="Rework"),
		])
		with (
			patch.object(empty, "selected_workflow", return_value=("Empty", definition, empty.STATE_FIELD, "Draft")) as selection,
			patch.object(empty, "has_positions", return_value=False),
			patch.object(empty, "is_approval_eligible", return_value=True) as eligible,
			patch.object(frappe, "session", frappe._dict(user="worker@example.test")),
			patch.object(frappe, "has_permission", return_value=True) as write,
			patch.object(workflow, "has_approval_access", return_value=True),
			patch.object(candidates, "filter_approval_candidates",
				side_effect=lambda _doc, row, _users: {"worker@example.test"} if row is approve else set()),
		):
			self.assertEqual(empty.filter_native_transitions(parent, transitions), [approve])
			write.assert_called_once_with(parent, "write", ignore_share_permissions=True)
			eligible.return_value = False
			self.assertEqual(empty.filter_native_transitions(parent, transitions), [])
			write.return_value = False
			self.assertEqual(empty.filter_native_transitions(parent, transitions), [])
			selection.return_value = None
			self.assertEqual(empty.filter_native_transitions(parent, transitions), transitions)

	def test_defaults_use_standard_workflow_states_and_one_personal_decision(self):
		rows = list(defaults.definitions())
		self.assertEqual([row["states"][-1]["update_value"] for row in rows], ["Approved", "Rework"])
		self.assertIn(empty.APPROVAL_GUARD, rows[0]["custom_activation_condition"])
		self.assertNotIn(empty.APPROVAL_GUARD, rows[1]["custom_activation_condition"])
		for row in rows:
			validate_condition(row["custom_activation_condition"])
			self.assertEqual(row["workflow_state_field"], empty.STATE_FIELD)
			self.assertEqual(row["transitions"][0]["custom_parallel_approval_policy"], "Any")
			self.assertEqual(row["transitions"][0]["custom_approver_provider"], "Timesheet Participants")
			self.assertNotIn("update_field", row["states"][0])

	def test_templates_append_inactive_when_the_site_has_own_workflows(self):
		created = []

		def document(values):
			created.append(values)
			return frappe._dict(insert=lambda **_kwargs: None)

		with (
			patch.object(frappe, "db", frappe._dict(exists=lambda *_args: False)),
			patch.object(frappe, "get_all", return_value=["Customer workflow"]),
			patch.object(frappe, "get_doc", side_effect=document),
			patch.object(frappe, "log_error") as log,
		):
			defaults.seed()
		workflows = [row for row in created if row["doctype"] == "Workflow"]
		self.assertEqual([row["is_active"] for row in workflows], [0, 0])
		self.assertIn("Customer workflow", log.call_args.kwargs["message"])

	def test_exact_selected_workflow_sets_the_date_and_runs_calendar_validation(self):
		from dinext_common.workflow_approval.scenarios import compat, service

		before = frappe._dict(ut_status="Draft", **{empty.STATE_FIELD: "Draft"})
		doc = frappe._dict(name="UT", ut_status="Approved", flags=frappe._dict(),
			get_doc_before_save=lambda: before, **{empty.STATE_FIELD: "Finished"})
		workflow = frappe._dict(states=[frappe._dict(state="Finished", update_field="ut_status", update_value="Approved")],
			transitions=[frappe._dict(state="Draft", next_state="Finished", custom_transition_uuid="selected")])
		with (
			patch.object(compat, "is_authorized_finalization", return_value=True),
			patch.object(compat, "transition_execution", return_value=frappe._dict(
				workflow="Custom empty workflow", uuid="selected", state="Draft")),
			patch.object(service, "workflow_context", return_value=("Custom empty workflow", workflow, empty.STATE_FIELD, "Finished")),
			patch.object(empty, "has_positions", return_value=False),
			patch.object(empty, "_validate_approval") as validate,
			patch.object(empty, "nowdate", return_value="2026-12-08"),
		):
			self.assertTrue(empty.guard_status_write(doc))
		self.assertEqual(doc.ut_approval_date, "2026-12-08")
		validate.assert_called_once_with(doc)

	def test_first_position_closes_only_the_empty_workflow_process(self):
		from dinext_common.workflow_approval.scenarios import service

		position = frappe._dict(user_timesheet="UT")
		parent = frappe._dict(name="UT")
		process = frappe._dict(name="Process A", source_key="key", workflow="A")
		workflow = frappe._dict(workflow_state_field=empty.STATE_FIELD)
		with (
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(frappe, "get_cached_doc", return_value=workflow),
			patch.object(frappe, "db", frappe._dict(set_value=lambda *_args, **_kwargs: None)),
			patch.object(empty, "_", side_effect=lambda message: message),
			patch.object(service, "is_ready", return_value=True),
			patch.object(service, "active_process", return_value=process),
			patch.object(service, "_retire_process") as retire,
		):
			empty.on_position_inserted(position)
			workflow.workflow_state_field = "custom_customer_workflow_state"
			empty.on_position_inserted(position)
		retire.assert_called_once()
		self.assertIs(retire.call_args.args[0], process)

	def test_migration_prepares_only_the_current_source_while_normal_migrate_gate_stays_closed(self):
		from dinext_common.workflow_approval import engine
		from dinext_common.workflow_approval.scenarios import service

		from dinext_timesheets.patches.v1_0 import migrate_legacy_empty_timesheet_contexts as migrate

		parent = frappe._dict(doctype="User Timesheet", name="UT-old", ut_status="Approved",
			ut_approval_date="2026-10-01", creation="2026-09-25")
		another = frappe._dict(parent, name="UT-other")
		db = frappe._dict(
			exists=lambda *_args: True, table_exists=lambda *_args: True, has_column=lambda *_args: True,
		)
		flags = frappe._dict(in_migrate=True)

		def reconcile(doc, apply_automatic):
			self.assertTrue(service.is_ready())
			self.assertTrue(flags.in_migrate)
			self.assertTrue(flags.suppress_workflow_mail)
			self.assertFalse(apply_automatic)
			self.assertIsNone(service.get_context(another)["workflow"])
			self.assertEqual(doc.ut_approval_date, "2026-10-01")

		with (
			patch.object(frappe, "local", SimpleNamespace(site="migration.test", db=db)),
			patch.object(frappe, "db", db),
			patch.object(frappe, "flags", flags),
			patch.object(frappe, "get_installed_apps", return_value=["dinext_common"]),
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(migrate, "_legacy_names", return_value=[parent.name]),
			patch.object(migrate, "selected_workflow", return_value=("Empty Return",)),
			patch.object(engine, "reconcile_source", side_effect=reconcile) as handler,
			patch("dinext_common.workflow_approval.lifecycle.is_engine_enabled", return_value=True),
		):
			self.assertFalse(service.is_ready())
			migrate.execute()
			self.assertFalse(service.is_ready())
			self.assertFalse(flags.suppress_workflow_mail)
		handler.assert_called_once_with(parent, apply_automatic=False)

	def test_enabling_an_empty_workflow_surfaces_existing_routes_for_review(self):
		doc = frappe._dict(name="Empty Route", workflow_state_field=empty.STATE_FIELD,
			document_type="User Timesheet", is_active=1, states=[], get_doc_before_save=lambda: None)
		peers = [
			frappe._dict(name="Existing Timesheet Route", workflow_state_field="custom_customer_state"),
			frappe._dict(name="Return", workflow_state_field=empty.STATE_FIELD),
		]
		with (
			patch.object(frappe, "get_all", return_value=peers),
			patch.object(frappe, "msgprint") as notify,
			patch.object(empty, "_", side_effect=lambda message: message),
		):
			empty.validate_workflow(doc)
		self.assertIn("Existing Timesheet Route", notify.call_args.args[0])
		self.assertNotIn("Return", notify.call_args.args[0])

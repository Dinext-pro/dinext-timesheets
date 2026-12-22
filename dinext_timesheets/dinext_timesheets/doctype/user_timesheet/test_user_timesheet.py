# Copyright (c) 2026, Dinext and Contributors
# See license.txt

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_timesheets import workflow_approval


class TestUserTimesheet(FrappeTestCase):
	def test_app_owned_clients_do_not_call_bare_timesheet_status_api(self):
		public_js = Path(frappe.get_app_path("dinext_timesheets", "public", "js"))
		ut = public_js / "user_timesheet"
		submit_source = (ut / "submit.js").read_text()
		workflow_source = (ut / "workflow.js").read_text()
		dashboard_source = (ut / "dashboard.js").read_text()
		columns_source = (ut / "columns.js").read_text()
		limits_source = (ut / "limits.js").read_text()
		list_source = (public_js / "user_timesheet_position_list.js").read_text()
		combined = submit_source + workflow_source + dashboard_source + list_source
		self.assertIn(
			"dinext_timesheets.workflow_approval.orchestrate_timesheet",
			submit_source,
		)
		self.assertIn(
			"dinext_timesheets.workflow_approval.apply_timesheet_position_action",
			workflow_source,
		)
		self.assertIn("row.transitioned", workflow_source)
		self.assertIn("guardEditableTimesheet", workflow_source)
		self.assertIn("runs_timesheet_checks", submit_source)
		self.assertIn("confirm_return_to_editing", workflow_source)
		self.assertIn("function timesheetNeedsSave(frm)", workflow_source)
		self.assertIn("frm?.is_dirty?.()", workflow_source)
		self.assertIn("dirty.utWorkflow", workflow_source)
		self.assertIn("if (timesheetNeedsSave(frm))", workflow_source)
		self.assertNotIn("add_custom_button(__(BTN_STOP)", submit_source)
		self.assertIn("frm._ut_wf_button_labels", submit_source)
		chrome_source = (ut / "form_chrome.js").read_text()
		self.assertIn("await processUTWorkflow(frm)", chrome_source)
		self.assertNotIn("setupSubmitButtons(frm)", chrome_source)
		self.assertIn(
			"dinext_common.workflow_approval.api.get_pending_approvers",
			dashboard_source,
		)
		self.assertIn(
			"dinext_timesheets.workflow_approval.get_timesheet_rebuild_rounds",
			dashboard_source,
		)
		self.assertIn("paintRebuildRounds", dashboard_source)
		self.assertNotIn("get_form_approval_banner", dashboard_source)
		self.assertIn("frappe.dinext.paintPendingApprovers(frm, approvers)", dashboard_source)
		self.assertIn("reference_name", dashboard_source)
		self.assertIn("approver_tooltip", dashboard_source)
		self.assertIn(
			"frappe.dinext.getPendingApproverNames(",
			dashboard_source,
		)
		self.assertNotIn("get_pending_approver_names", dashboard_source)
		self.assertNotIn("position(s)", dashboard_source)
		self.assertNotIn("get_form_link", dashboard_source)
		self.assertIn("approver_tooltip", columns_source)
		self.assertIn("tooltipValueGetter: invalidTooltip", columns_source)
		self.assertNotIn("get_common_transition_actions", workflow_source)
		self.assertIn(
			"dinext_common.workflow_approval.api.bulk_vote",
			list_source,
		)
		self.assertNotIn('method: "set_timesheet_status"', combined)
		self.assertNotIn("method: 'set_timesheet_status'", combined)
		self.assertNotIn("window[name]", list_source)
		self.assertIn("export async function checkLimits", limits_source)
		self.assertIn("export async function showTaskPlanFact", limits_source)

	def test_rejected_rows_read_the_saved_reason_and_highlight_without_it(self):
		public = Path(frappe.get_app_path("dinext_timesheets", "public"))
		data_source = (public / "js" / "user_timesheet" / "data.js").read_text()
		table_source = (public / "js" / "user_timesheet" / "table.js").read_text()
		rows_source = (public / "js" / "user_timesheet" / "rows.js").read_text()
		css_source = (public / "css" / "user-timesheet.css").read_text()
		row_class = table_source.split("function getTimesheetRowClass", 1)[1].split(
			"function buildTableOptions", 1
		)[0]
		self.assertIn("doc.reject_reason", data_source)
		self.assertNotIn('["comment_by", "!=", ""]', data_source)
		self.assertIn('row.status === "Rejected"', row_class)
		self.assertNotIn("row.reject_reason", row_class)
		self.assertIn("row.reject_reason", rows_source)
		self.assertIn(".ag-row.ut-rejected-row .ag-cell", css_source)

	def test_replaced_client_scripts_are_not_retained_as_async_loaders(self):
		app_path = Path(frappe.get_app_path("dinext_timesheets"))
		fixtures = json.loads(
			(app_path / "fixtures" / "client_script.json").read_text()
		)
		names = {row["name"] for row in fixtures}
		self.assertNotIn("Custom_ListView_6", names)
		self.assertNotIn(
			"User_Timesheet_Position_to_User_Timesheet_form_integration_V10",
			names,
		)
		for removed in (
			"Множественное_Согласование_AFL_V3",
			"WT_To_UTP_Route",
			"UT_Accept_WF",
			"UTP_History_Data",
			"UTP_Route",
			"UTP_ListView_Style_2",
		):
			self.assertNotIn(removed, names)
		hooks = (app_path / "hooks.py").read_text()
		self.assertNotIn("public/js/user_timesheet_position_form.js", hooks)
		self.assertNotIn("public/js/user_timesheet_position/form/route.js", hooks)
		server_scripts = {
			row["name"]
			for row in json.loads((app_path / "fixtures" / "server_script.json").read_text())
		}
		for removed in (
			"AFL WT After Save",
			"AFL WT Before Save",
			"AFL_Deleted_WTs_Deleted",
			"UTP Check WT Before Save V2",
			"UTP Proccess WT After Save",
			"UTP_Deleted_WTs_Deleted",
			"Set Timesheet Status",
			"UTP_UT_Status_V3",
			"Task Limit Exceeded_V4",
		):
			self.assertNotIn(removed, server_scripts)
		self.assertIn('"public/js/user_timesheet/entry.js"', hooks)
		self.assertNotIn("user_timesheet_form.js", hooks)
		self.assertNotIn("user_timesheet_approvals.js", hooks)

	def test_zero_positions_do_not_require_daily_hours(self):
		parent = SimpleNamespace(
			name="UT-1",
			timesheet_from="owner@example.com",
			ts_valid_from="2026-09-01",
			ts_valid_for="2026-09-07",
		)
		with (
			patch.object(workflow_approval, "_validate_parent_period", return_value=[]),
			patch.object(
				workflow_approval,
				"_calendar_context",
				side_effect=AssertionError("calendar validation must be skipped"),
			),
		):
			workflow_approval._validate_positions(parent, [])

	def test_position_shape_validation_rejects_integration_v10_errors(self):
		parent = SimpleNamespace(
			name="UT-1",
			timesheet_from="owner@example.com",
			ts_valid_from="2026-09-01",
			ts_valid_for="2026-09-07",
		)
		invalid = SimpleNamespace(
			name="UTP-1",
			user_timesheet="UT-1",
			user="owner@example.com",
			project=None,
			document_type=None,
			document_name=None,
			project_role=None,
			all_hours=0,
			table=[
				SimpleNamespace(
					date="2026-09-07",
					hours=0,
					description="",
				),
				SimpleNamespace(
					date="2026-09-08",
					hours=1,
					description="",
				)
			],
		)
		errors = workflow_approval._validate_position_shape(
			parent,
			invalid,
			description_required=True,
		)
		self.assertTrue(any("project" in error.lower() for error in errors))
		self.assertTrue(any("task" in error.lower() for error in errors))
		self.assertTrue(any("role" in error.lower() for error in errors))
		self.assertTrue(any("positive" in error.lower() for error in errors))
		self.assertTrue(any("description" in error.lower() for error in errors))
		self.assertTrue(any("outside" in error.lower() for error in errors))

	def test_daily_validation_combines_leave_and_reduced_hours(self):
		parent = SimpleNamespace(ts_valid_from="2026-09-01", ts_valid_for="2026-09-02")
		template = SimpleNamespace(hours_on_date=8, minimum_hours=0, maximum_hours=0)
		positions = [
			SimpleNamespace(
				table=[
					SimpleNamespace(date="2026-09-01", hours=4),
					SimpleNamespace(date="2026-09-02", hours=99),
				]
			)
		]
		errors = workflow_approval._validate_daily_totals(
			parent,
			positions,
			template,
			holidays={frappe.utils.getdate("2026-09-02")},
			reduced={frappe.utils.getdate("2026-09-01"): 6},
			leave_hours={frappe.utils.getdate("2026-09-01"): 2},
		)
		self.assertEqual(errors, [])

	def test_required_planned_hours_fail_closed(self):
		parent = SimpleNamespace(name="UT-1")
		position = SimpleNamespace(
			project="PROJ-1",
			document_type="Task",
			document_name="TASK-1",
			project_role="Developer",
			table=[],
		)

		def get_value(_doctype, _name, fieldname=None, **_kwargs):
			if fieldname == "custom_обязательность_плановых_трудозатрат":
				return "Обязательно для всех Задач"
			return None

		with (
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch.object(workflow_approval, "_find_plan", return_value=None),
			patch.object(workflow_approval, "_root_task_with_issue", return_value=None),
		):
			errors = workflow_approval._validate_planned_limits(parent, [position])
		self.assertEqual(len(errors), 1)
		self.assertIn("planned hours", errors[0].lower())

	def test_positions_are_locked_in_stable_name_order(self):
		parent = SimpleNamespace(
			name="UT-1",
			timesheet_from="owner@example.com",
			user_group="Team",
		)
		lock_order = []

		class FakePosition:
			def __init__(self, name):
				self.name = name
				self.table = []

			def update(self, values):
				for key, value in values.items():
					setattr(self, key, value)

			def set(self, fieldname, rows):
				setattr(
					self,
					fieldname,
					[SimpleNamespace(**row) for row in rows],
				)

		def get_doc(_doctype, name, *, for_update=False):
			self.assertTrue(for_update)
			lock_order.append(name)
			return FakePosition(name)

		payloads = [
			{"name": "UTP-2", "table": []},
			{"name": "UTP-1", "table": []},
		]
		with (
			patch.object(frappe, "get_all", return_value=["UTP-2", "UTP-1"]),
			patch.object(frappe, "get_doc", side_effect=get_doc),
		):
			workflow_approval._prepare_positions(parent, payloads, [])
		self.assertEqual(lock_order, ["UTP-1", "UTP-2"])

	def test_every_retained_position_must_be_in_payload(self):
		parent = SimpleNamespace(name="UT-1")
		with (
			patch.object(frappe, "get_all", return_value=["UTP-1"]),
			patch.object(
				frappe,
				"get_doc",
				return_value=SimpleNamespace(name="UTP-1"),
			),
			self.assertRaises(frappe.ValidationError),
		):
			workflow_approval._prepare_positions(parent, [], [])

	def test_parent_status_stays_when_sibling_transition_fails(self):
		parent = SimpleNamespace(
			name="UT-1",
			ut_status=workflow_approval.PENDING,
			save=Mock(),
		)
		changed = SimpleNamespace(name="UTP-1", status=workflow_approval.EDITING)
		messages = []

		def fail_sibling(*_args, **_kwargs):
			raise frappe.ValidationError("sibling failed")

		with (
			patch("dinext_timesheets.workflow_scenario_actions.is_active", return_value=False),
			patch.dict(frappe.flags, timesheet_transition_messages=messages),
			patch.object(
				workflow_approval,
				"load_position_statuses",
				return_value=[workflow_approval.EDITING],
			),
			patch(
				"dinext_timesheets.timesheet_settings._settings_doc",
				return_value=None,
			),
			patch(
				"dinext_timesheets.timesheet_settings.position_workflow_states",
				return_value=["Editing", "Pending Approval", "Approved", "Rejected"],
			),
			patch.object(frappe, "get_all", return_value=["UTP-2"]),
			patch.object(frappe, "log_error"),
			patch.object(workflow_approval, "_validate_positions") as validate,
			patch(
				"dinext_common.workflow_approval.engine.apply_domain_transition",
				side_effect=fail_sibling,
			) as transition,
		):
			workflow_approval._recalculate_parent(
				parent,
				changed,
				workflow_approval.PENDING,
			)

		self.assertEqual(parent.ut_status, workflow_approval.REWORK)
		parent.save.assert_called_once()
		validate.assert_not_called()
		transition.assert_called_once()
		self.assertEqual(transition.call_args.args[:3], (
			"User Timesheet Position", "UTP-2", workflow_approval.EDITING,
		))
		self.assertEqual(len(messages), 1)
		self.assertIn("UTP-2", messages[0])

	def test_open_round_does_not_change_the_parent(self):
		doc = SimpleNamespace(
			status=workflow_approval.EDITING,
			document_type="Task",
			document_name="TASK-1",
			user_timesheet="UT-1",
			get_doc_before_save=lambda: SimpleNamespace(status=workflow_approval.EDITING),
		)
		with (
			patch("dinext_timesheets.workflow_scenario_actions.uses_local_scenarios", return_value=True),
			patch.object(workflow_approval, "_enabled", return_value=True),
			patch.object(frappe, "get_doc") as get_doc,
			patch(
				"dinext_common.workflow_approval.scenarios.service.get_context",
				return_value={"state_field": "status"},
			),
		):
			workflow_approval.on_utp_update(doc)
		get_doc.assert_not_called()

	def test_all_pending_positions_set_parent(self):
		parent = SimpleNamespace(
			name="UT-1",
			ut_status=workflow_approval.REWORK,
			ut_approval_date="2026-10-01",
			save=Mock(),
		)
		changed = SimpleNamespace(name="UTP-1", status=workflow_approval.PENDING)
		sibling = SimpleNamespace(name="UTP-2", status=workflow_approval.PENDING)
		with (
			patch("dinext_timesheets.workflow_scenario_actions.is_active", return_value=False),
			patch.object(
				workflow_approval,
				"load_position_statuses",
				return_value=[changed.status, sibling.status],
			),
			patch(
				"dinext_timesheets.timesheet_settings._settings_doc",
				return_value=None,
			),
			patch(
				"dinext_timesheets.timesheet_settings.position_workflow_states",
				return_value=[workflow_approval.PENDING],
			),
			patch.object(frappe, "get_all", side_effect=[[changed.name, sibling.name], []]),
			patch.object(frappe, "get_doc", side_effect=[changed, sibling]),
			patch.object(workflow_approval, "_validate_positions") as validate,
			patch(
				"dinext_common.workflow_approval.engine.apply_domain_transition"
			) as transition,
		):
			workflow_approval._recalculate_parent(
				parent,
				changed,
				workflow_approval.EDITING,
			)
		self.assertEqual(parent.ut_status, workflow_approval.PENDING)
		self.assertIsNone(parent.ut_approval_date)
		validate.assert_called_once_with(parent, [changed, sibling])
		parent.save.assert_called_once()
		transition.assert_not_called()

	def test_filling_check_failure_does_not_save_the_timesheet(self):
		parent = SimpleNamespace(
			name="UT-1",
			ut_status=workflow_approval.DRAFT,
			ut_approval_date=None,
			save=Mock(),
		)
		changed = SimpleNamespace(name="UTP-1", status=workflow_approval.PENDING)
		with (
			patch("dinext_timesheets.workflow_scenario_actions.is_active", return_value=False),
			patch.object(
				workflow_approval,
				"load_position_statuses",
				return_value=[workflow_approval.PENDING],
			),
			patch(
				"dinext_timesheets.timesheet_settings._settings_doc",
				return_value=None,
			),
			patch(
				"dinext_timesheets.timesheet_settings.position_workflow_states",
				return_value=[workflow_approval.PENDING],
			),
			patch.object(frappe, "get_all", return_value=[changed.name]),
			patch.object(frappe, "get_doc", return_value=changed),
			patch.object(
				workflow_approval,
				"_validate_positions",
				side_effect=frappe.ValidationError("missing hours"),
			) as validate,
			self.assertRaisesRegex(frappe.ValidationError, "missing hours"),
		):
			workflow_approval._recalculate_parent(
				parent,
				changed,
				workflow_approval.EDITING,
			)
		self.assertEqual(parent.ut_status, workflow_approval.DRAFT)
		parent.save.assert_not_called()
		validate.assert_called_once_with(parent, [changed])

	def test_pending_parent_waits_while_a_position_is_still_editing(self):
		parent = SimpleNamespace(
			name="UT-1",
			ut_status=workflow_approval.REWORK,
			ut_approval_date=None,
			save=Mock(),
		)
		changed = SimpleNamespace(name="UTP-1", status=workflow_approval.PENDING)
		with (
			patch("dinext_timesheets.workflow_scenario_actions.is_active", return_value=False),
			patch.object(
				workflow_approval,
				"load_position_statuses",
				return_value=[workflow_approval.PENDING, workflow_approval.EDITING],
			),
			patch(
				"dinext_timesheets.timesheet_settings._settings_doc",
				return_value=None,
			),
			patch(
				"dinext_timesheets.timesheet_settings.position_workflow_states",
				return_value=["Editing", "Pending Approval", "Approved", "Rejected"],
			),
			patch(
				"dinext_common.workflow_approval.engine.apply_domain_transition"
			) as transition,
		):
			workflow_approval._recalculate_parent(
				parent,
				changed,
				workflow_approval.EDITING,
			)
		self.assertEqual(parent.ut_status, workflow_approval.REWORK)
		parent.save.assert_not_called()
		transition.assert_not_called()

	def test_position_submission_validates_before_any_transition(self):
		parent = SimpleNamespace(name="UT-1", check_permission=Mock())
		action = {
			"action": "Submit", "runs_timesheet_checks": True,
			"positions": [{"name": "UTP-1", "mode": "vote", "task": "submit-task", "next_state": "Pending Approval"}],
		}
		with (
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(workflow_approval, "get_timesheet_position_actions", return_value={"actions": [action]}),
			patch("dinext_timesheets.workflow_scenario_actions.is_active", return_value=False),
			patch.object(workflow_approval, "_enabled", return_value=True),
			patch.object(frappe, "get_all", return_value=["UTP-1"]),
			patch.object(workflow_approval, "_validate_positions", side_effect=frappe.ValidationError),
			patch("dinext_common.workflow_approval.engine.cast_vote") as apply,
			self.assertRaises(frappe.ValidationError),
		):
			workflow_approval.apply_timesheet_position_action("UT-1", "Submit")
		apply.assert_not_called()

	def test_timesheet_progress_counts_handled_positions_before_one_rollup(self):
		from dinext_common.workflow_approval.engine import WorkflowApprovalConflictError

		parent = SimpleNamespace(name="UT-1", check_permission=Mock(), reload=Mock())
		positions = [
			{"name": "UTP-1", "mode": "vote", "task": "applied-task", "transition_uuid": "a"},
			{"name": "UTP-2", "mode": "vote", "task": "changed-task", "transition_uuid": "b"},
			{"name": "UTP-3", "mode": "vote", "task": "stale-task", "transition_uuid": "c"},
		]
		steps = Mock()
		first_vote = {"task": "applied-task", "transitioned": True}

		for track_progress in ("true", "false"):
			steps.vote.side_effect = [first_vote, WorkflowApprovalConflictError("The source workflow state has changed")]
			with (
				self.subTest(track_progress=track_progress),
				patch.object(frappe, "get_doc", return_value=parent),
				patch.object(frappe, "db", Mock()) as db,
				patch.object(workflow_approval, "get_timesheet_position_actions", return_value={
					"actions": [{"action": "Stop", "runs_timesheet_checks": False, "positions": positions}],
				}),
				patch("dinext_timesheets.workflow_scenario_actions.is_active", return_value=False),
				patch.object(workflow_approval, "_enabled", return_value=True),
				patch.object(workflow_approval, "_task_no_longer_matches_source", side_effect=[False, False, True]),
				patch.object(workflow_approval, "_recalculate_parent", steps.rollup),
				patch("dinext_common.workflow_approval.engine.cast_vote", steps.vote),
				patch("dinext_common.workflow_approval.api.publish_workflow_progress", steps.progress),
			):
				steps.reset_mock()
				result = workflow_approval.apply_timesheet_position_action(
					"UT-1", "Stop", request_id="timesheet-test", track_progress=track_progress
				)

				self.assertEqual(result["processed"], 3)
				self.assertEqual(result["total"], 3)
				self.assertEqual(result["results"], [first_vote])
				self.assertEqual(result["messages"], ["The source workflow state has changed"])
				if track_progress == "true":
					self.assertEqual(
						[entry.args for entry in steps.progress.call_args_list],
						[("timesheet-test", 1, 3), ("timesheet-test", 2, 3), ("timesheet-test", 3, 3)],
					)
					self.assertEqual(
						[entry[0] for entry in steps.mock_calls],
						["vote", "progress", "vote", "progress", "progress", "rollup"],
					)
				else:
					steps.progress.assert_not_called()
				db.commit.assert_not_called()
				db.rollback.assert_not_called()

	def test_self_approval_does_not_replace_a_personal_workflow_task(self):
		transitions = [
			frappe._dict(action="Approve", state="Waiting", next_state="Approved",
				allowed="Review team", allow_self_approval=1, custom_transition_uuid="approval"),
			frappe._dict(action="Return after review", state="Waiting", next_state="Editing",
				allowed="Review team", allow_self_approval=1, custom_transition_uuid="review-return"),
			frappe._dict(action="Withdraw", state="Waiting", next_state="Editing",
				allowed="Custom worker", allow_self_approval=1, custom_transition_uuid="management"),
		]
		doc = frappe._dict(name="UTP-1", doctype="User Timesheet Position", owner=frappe.session.user)
		parent = frappe._dict(ut_status="Pending Approval")
		with (
			patch.object(frappe, "get_all", return_value=[]),
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(workflow_approval, "_enabled", return_value=True),
			patch("frappe.model.workflow.get_workflow_name", return_value="Customer Workflow"),
			patch("frappe.model.workflow.get_transitions", return_value=transitions),
		):
			self.assertEqual(
				[row["action"] for row in workflow_approval._position_action_items(doc, parent)],
				[],
			)

	def test_position_vote_does_not_allow_changing_the_parent(self):
		from dinext_common.workflow_approval.scenarios import compat, service
		from dinext_timesheets.workflow_scenario_positions import before_position_save

		before = frappe._dict(doctype="User Timesheet Position", status="Waiting", user_timesheet="UT-1")
		doc = frappe._dict(before, status="Editing", user_timesheet="UT-2", flags=frappe._dict(),
			get_doc_before_save=lambda: before)
		workflow = frappe._dict(name="UTP Scenario", workflow_state_field="status", transitions=[frappe._dict(
			state="Waiting", next_state="Editing", custom_transition_uuid="withdraw",
		)])
		with (
			patch.object(compat, "is_authorized_finalization", return_value=True),
			patch.object(service, "workflow_context", return_value=("UTP Scenario", workflow, "status", "Editing")),
		):
			with self.assertRaises(frappe.PermissionError):
				before_position_save(Mock(), doc)

	def test_reviewer_return_uses_its_own_transition_for_both_status_fields(self):
		from dinext_common.workflow_approval import engine
		from dinext_common.workflow_approval.scenarios import compat, service
		from dinext_timesheets import workflow_candidates, workflow_scenario_actions
		from dinext_timesheets.dinext_timesheets.user_timesheet.events import user_timesheet_position as events

		withdraw = frappe._dict(
			state="Pending Approval", next_state="Editing", action="Withdraw",
			allowed="Dinext_Worker", allow_self_approval=1, custom_transition_uuid="worker-withdraw",
			custom_approver_source="Registered Source",
			custom_approver_provider="Timesheet Worker and Team Lead at Period End",
		)
		reviewer_return = frappe._dict(
			state="Pending Approval", next_state="Editing", action="Return after review",
			allowed="Review team", allow_self_approval=1, custom_transition_uuid="reviewer-return",
		)
		workflow = frappe._dict(name="UTP Scenario", transitions=[withdraw, reviewer_return])
		for field in ("status", "workflow_state"):
			with self.subTest(field=field):
				workflow.workflow_state_field = field
				before = frappe._dict(doctype="User Timesheet Position", name="UTP-1", user_timesheet="UT-1")
				before[field] = "Pending Approval"
				doc = frappe._dict(before, flags=frappe._dict(), get_doc_before_save=lambda: before)
				doc[field] = "Editing"
				with (
					patch.object(frappe, "session", frappe._dict(user="reviewer@example.test")),
					patch.object(workflow_candidates, "_position_participants", return_value=["worker@example.test"]) as scope,
					patch.object(workflow_scenario_actions, "uses_local_scenarios", return_value=True),
					patch.object(service, "workflow_context", return_value=(workflow.name, workflow, field, "Editing")),
					patch.object(events, "has_legacy_position_status", return_value=field == "workflow_state"),
					patch.object(events, "sync_status_from_workflow_state"),
					patch.object(events, "set_utp_user_group"),
					patch.object(events, "apply_utilization_hours"),
					patch.object(events, "calculate_utp_all_hours") as calculate_hours,
				):
					allowed = workflow_candidates.filter_native_position_transitions_for_update(before, workflow.transitions)
					self.assertEqual(allowed, [reviewer_return])
					scope.assert_called_once_with(before, "ts_valid_for", for_update=True)
					scope.reset_mock()
					with (
						compat.exact_transition(doc, workflow.name, engine._transition_dict(reviewer_return)) as execution,
						compat.authorized_finalization(doc),
					):
						self.assertEqual(compat._scoped_workflow(workflow, execution).transitions, [reviewer_return])
						events.before_save(doc)
					scope.assert_not_called()
					calculate_hours.assert_called_once_with(doc)
					self.assertFalse(doc.flags.ignore_permissions)

	def test_later_vote_conflict_keeps_the_applied_transition(self):
		from dinext_common.workflow_approval.engine import WorkflowApprovalConflictError

		parent = SimpleNamespace(name="UT-1", check_permission=Mock())

		def task_row(position):
			return frappe._dict(
				status="Working",
				round_status="Open",
				reference_doctype="User Timesheet Position",
				reference_name=position,
				workflow="UTP Workflow",
				workflow_state=workflow_approval.PENDING,
			)

		def get_value(doctype, name, fieldname=None, **_kwargs):
			if doctype == "Workflow Task":
				return task_row("UTP-1" if name == "T1" else "UTP-2")
			if doctype == "User Timesheet Position":
				return workflow_approval.PENDING
			return None

		def vote(task_name, **_kwargs):
			if task_name == "T2":
				raise WorkflowApprovalConflictError(
					"The source workflow state has changed"
				)
			return {
				"task": task_name,
				"transitioned": True,
				"round_status": "Transitioned",
			}

		with (
			patch("dinext_timesheets.workflow_scenario_actions.uses_local_scenarios", return_value=True),
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(
				workflow_approval,
				"get_timesheet_approval_actions",
				return_value={
					"tasks": ["T1", "T2"],
					"actions": [{"action": "Stop"}],
				},
			),
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch(
				"dinext_common.workflow_approval.scenarios.service.get_context",
				return_value={"workflow": "UTP Workflow", "state": workflow_approval.PENDING},
			),
			patch(
				"dinext_common.workflow_approval.engine.cast_vote",
				side_effect=vote,
			),
		):
			result = workflow_approval.vote_timesheet_positions("UT-1", "Stop")

		self.assertEqual(result["results"], [vote("T1")])
		self.assertTrue(result["messages"])

	def test_first_vote_conflict_still_reaches_the_caller(self):
		from dinext_common.workflow_approval.engine import WorkflowApprovalConflictError

		parent = SimpleNamespace(name="UT-1", check_permission=Mock())

		def get_value(doctype, name, fieldname=None, **_kwargs):
			if doctype == "Workflow Task":
				return frappe._dict(
					status="Working",
					round_status="Open",
					reference_doctype="User Timesheet Position",
					reference_name="UTP-1",
					workflow="UTP Workflow",
					workflow_state=workflow_approval.PENDING,
				)
			return workflow_approval.PENDING

		def vote(*_args, **_kwargs):
			raise WorkflowApprovalConflictError("The source workflow state has changed")

		with (
			patch("dinext_timesheets.workflow_scenario_actions.uses_local_scenarios", return_value=True),
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(
				workflow_approval,
				"get_timesheet_approval_actions",
				return_value={"tasks": ["T1"], "actions": [{"action": "Stop"}]},
			),
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch(
				"dinext_common.workflow_approval.scenarios.service.get_context",
				return_value={"workflow": "UTP Workflow", "state": workflow_approval.PENDING},
			),
			patch(
				"dinext_common.workflow_approval.engine.cast_vote",
				side_effect=vote,
			),
			self.assertRaises(WorkflowApprovalConflictError),
		):
			workflow_approval.vote_timesheet_positions("UT-1", "Stop")

	def test_moved_position_is_not_voted_again(self):
		parent = SimpleNamespace(name="UT-1", check_permission=Mock())

		def get_value(doctype, name, fieldname=None, **_kwargs):
			if doctype == "Workflow Task":
				return frappe._dict(
					status="Working",
					round_status="Open",
					reference_doctype="User Timesheet Position",
					reference_name="UTP-1",
					workflow="UTP Workflow",
					workflow_state=workflow_approval.PENDING,
				)
			return workflow_approval.EDITING

		with (
			patch("dinext_timesheets.workflow_scenario_actions.uses_local_scenarios", return_value=True),
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(
				workflow_approval,
				"get_timesheet_approval_actions",
				return_value={"tasks": ["T1"], "actions": [{"action": "Stop"}]},
			),
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch(
				"dinext_common.workflow_approval.scenarios.service.get_context",
				return_value={"workflow": "UTP Workflow", "state": workflow_approval.EDITING},
			),
			patch("dinext_common.workflow_approval.engine.cast_vote") as vote,
		):
			result = workflow_approval.vote_timesheet_positions("UT-1", "Stop")

		vote.assert_not_called()
		self.assertEqual(result["results"], [])

	def test_legacy_grid_endpoint_cannot_change_parent_status(self):
		parent = SimpleNamespace(name="UT-1", ut_status=workflow_approval.DRAFT, reload=Mock(), save=Mock())
		with (
			patch.object(frappe, "get_doc", return_value=parent),
			patch("dinext_timesheets.dinext_timesheets.user_timesheet.permissions.assert_can_edit_timesheet"),
			patch.object(workflow_approval, "_prepare_positions", return_value=([], [])) as prepare,
		):
			for operation in ("Stop", "Edit"):
				with self.assertRaises(frappe.PermissionError):
					workflow_approval.orchestrate_timesheet("UT-1", operation)
			prepare.assert_not_called()
			result = workflow_approval.orchestrate_timesheet("UT-1", "Start")
		parent.save.assert_not_called()
		self.assertEqual(result["status"], workflow_approval.DRAFT)

	def test_issue_hours_count_toward_blocking_plan_limit(self):
		parent = SimpleNamespace(name="UT-1")
		position = SimpleNamespace(
			document_type="Issue",
			document_name="ISSUE-1",
			project="PROJ-1",
			project_role="Developer",
			table=[SimpleNamespace(hours=6)],
		)

		def get_value(doctype, name_or_filters, fieldname=None, **_kwargs):
			if doctype == "Task" and isinstance(name_or_filters, dict):
				return "TASK-1"
			if doctype == "Project":
				return "Опционально"
			if doctype == "Limit Control":
				return 100
			return None

		def get_all(doctype, **_kwargs):
			if doctype == "Task":
				return ["ISSUE-1"]
			return []

		with (
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch.object(frappe, "get_all", side_effect=get_all),
			patch.object(
				workflow_approval,
				"_find_plan",
				return_value=("TASK-1", 5),
			),
			patch.object(workflow_approval, "_task_children", return_value=[]),
		):
			errors = workflow_approval._validate_planned_limits(parent, [position])
		self.assertEqual(len(errors), 1)
		self.assertIn("blocking", errors[0].lower())

	def test_excluded_task_is_rejected_server_side(self):
		parent = SimpleNamespace(
			timesheet_from="owner@example.com",
			ts_valid_from="2026-09-01",
			ts_valid_for="2026-09-07",
		)
		position = SimpleNamespace(
			name="UTP-1",
			project="PROJ-1",
			document_type="Task",
			document_name="TASK-1",
			project_role="Developer",
		)
		template = SimpleNamespace(
			doctype_for_timesheet=[SimpleNamespace(dtdoctype="Task")]
		)

		def get_value(doctype, name, _fields=None, **_kwargs):
			if doctype == "Project":
				return frappe._dict(
					name=name,
					status="Open",
					is_active="Yes",
					expected_start_date="2026-01-01",
					expected_end_date="2026-12-31",
				)
			if doctype == "Task":
				return frappe._dict(
					project="PROJ-1",
					custom_include=0,
					status="Open",
					is_milestone=0,
					exp_start_date="2026-01-01",
					exp_end_date="2026-12-31",
					completed_on=None,
				)
			return None

		with (
			patch.object(frappe.db, "get_value", side_effect=get_value),
			patch.object(frappe.db, "exists", return_value=True),
			patch.object(
				workflow_approval,
				"_participant_values",
				return_value={"owner@example.com"},
			),
			patch.object(
				frappe,
				"get_all",
				return_value=[
					SimpleNamespace(
						pt_valid_from="2026-01-01",
						pt_valid_for="2026-12-31",
					)
				],
			),
		):
			errors = workflow_approval._validate_position_links(
				parent,
				position,
				template,
			)
		self.assertTrue(any("excluded" in error.lower() for error in errors))

	def test_calendar_requires_holiday_list(self):
		parent = SimpleNamespace(
			timesheet_from="owner@example.com",
			ts_valid_from="2026-09-01",
			ts_valid_for="2026-09-07",
		)
		worker = SimpleNamespace(
			wtimesheet_template="TEMPLATE-1",
			wholiday_list=None,
		)
		template = SimpleNamespace(tt_working_hours_on_date=None)
		with (
			patch.object(frappe.db, "get_value", return_value="WORKER-1"),
			patch.object(
				frappe,
				"get_doc",
				side_effect=[worker, template],
			),
			self.assertRaises(frappe.ValidationError),
		):
			workflow_approval._calendar_context(parent)

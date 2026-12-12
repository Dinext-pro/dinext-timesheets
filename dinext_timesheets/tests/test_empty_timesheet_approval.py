"""Direct approval uses the saved timesheet, worker calendar and document hooks."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import getdate, nowdate

from dinext_timesheets import workflow_approval
from dinext_timesheets.dinext_timesheets.user_timesheet.events import journal, user_timesheet_position
from dinext_timesheets.empty_timesheet_refresh import reconcile_empty_timesheets
from dinext_timesheets.empty_timesheet_workflow import STATE_FIELD, selected_workflow

APPROVE = "Approve"
RETURN = "Return to Editing"
DAY = "2026-11-07"
NEXT_DAY = "2026-11-08"


class TestEmptyTimesheetApproval(FrappeTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.marker = "empty-ut-" + frappe.generate_hash(length=10)
		self.worker = self.make_user("worker", "Dinext_Worker")
		self.lead = self.make_user("lead", "Dinext_Worker", "Dinext_Team_Lead")
		self.other = self.make_user("other", "Dinext_Worker", "Dinext_Team_Lead")
		self.calendar = self.insert("Holiday List", {
			"holiday_list_name": self.marker, "from_date": "2026-11-01", "to_date": "2026-11-30",
			"holidays": [{"holiday_date": DAY, "description": "Holiday"}],
		})
		self.hours = self.insert("Working Hours On Date", {
			"hod_subject": self.marker, "hod_from_date": "2026-11-01", "hod_to_date": "2026-11-30",
			"hod_working_hours_table": [{"wht_date": NEXT_DAY, "wht_hours": 6}],
		})
		self.template = self.insert("Timesheet Template", {
			"ttsubject": self.marker, "enabled": 1, "ttreporting_period": "Недельный",
			"hours_on_date": 8, "minimum_hours": 2, "maximum_hours": 2,
			"tt_working_hours_on_date": self.hours.name, "working_days": 0,
			"doctype_for_timesheet": [{"dtdoctype": "Task"}],
		})
		group = self.insert("User Group", {
			"user_group_members": [{"user": self.worker}, {"user": self.lead}],
		}, set_name=self.marker)
		# Only the lead at the start of the period can manage the empty sheet.
		for lead, start in [(self.lead, "2026-11-01"), (self.other, NEXT_DAY)]:
			frappe.get_doc({
				"doctype": "Teamleads Table", "parent": group.name, "parenttype": "User Group",
				"parentfield": "custom_table", "teamlead": lead, "date": start,
			}).db_insert()
		self.insert("Worker", {
			"wuser": self.worker, "wuser_group": group.name, "wtimesheet_template": self.template.name,
			"wholiday_list": self.calendar.name, "wvalid_from": "2026-11-01",
		})
		from dinext_timesheets.tests.empty_timesheet_ui import ensure_fixture_workflows

		self.workflows = ensure_fixture_workflows(self.marker, self.worker)
		self.sheet = self.make_timesheet()

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def insert(self, doctype, fields, **kwargs):
		return frappe.get_doc({"doctype": doctype, **fields}).insert(ignore_permissions=True, **kwargs)

	def make_user(self, key, *roles):
		email = f"{self.marker}-{key}@example.com"
		return self.insert("User", {
			"email": email, "first_name": f"{self.marker}-{key}", "send_welcome_email": 0,
			"roles": [{"role": role} for role in roles],
		}).name

	def make_timesheet(self, start=DAY, end=NEXT_DAY):
		return self.insert("User Timesheet", {
			"timesheet_from": self.worker, "timesheet_from_name": self.marker,
			"ts_valid_from": start, "ts_valid_for": end, "ts_from_template": self.template.name,
			"ut_status": "Draft",
		}, set_name=self.marker + "-" + frappe.generate_hash(length=8))

	def add_holiday(self):
		self.calendar.append("holidays", {"holiday_date": NEXT_DAY, "description": "Weekend"})
		self.calendar.save(ignore_permissions=True)
		reconcile_empty_timesheets([self.sheet.name])

	def leave(self, hours, status="Approved", start=NEXT_DAY):
		leave = frappe.get_doc({
			"doctype": "Application For Leave", "name": f"{self.marker}-{status}",
			"lauser": self.worker, "status": status,
			"alfrom_date": start, "alto_date": NEXT_DAY, "alfrom_hours": hours,
		})
		leave.db_insert()
		reconcile_empty_timesheets([self.sheet.name])
		return leave

	def actions(self, actor):
		frappe.set_user(actor)
		return [
			row["action"] for row in workflow_approval.get_timesheet_position_actions(self.sheet.name)["actions"]
			if row.get("scope") == "timesheet"
		]

	def apply(self, actor, action=APPROVE, request_id=None):
		frappe.set_user(actor)
		return workflow_approval.apply_timesheet_position_action(
			self.sheet.name, action, scope="timesheet", request_id=request_id,
		)

	def assert_status(self, status):
		self.sheet.reload()
		self.assertEqual(self.sheet.ut_status, status)

	def require_full_quorum(self, workflow):
		original_policy = workflow.transitions[0].custom_parallel_approval_policy

		def restore_policy():
			workflow.reload()
			workflow.transitions[0].custom_parallel_approval_policy = original_policy
			workflow.save(ignore_permissions=True)

		self.addCleanup(restore_policy)
		workflow.transitions[0].custom_parallel_approval_policy = "All"
		workflow.save(ignore_permissions=True)

	def test_owner_and_period_start_lead_can_approve_and_reopen(self):
		self.add_holiday()
		self.assertEqual(self.actions(self.worker), [APPROVE])
		self.assertEqual(self.actions(self.lead), [APPROVE])
		with patch.object(journal, "call_whitelisted_function", wraps=journal.call_whitelisted_function) as post:
			request_id = self.marker + "-approve"
			result = self.apply(self.worker, request_id=request_id)
			self.assertEqual(result, self.apply(self.worker, request_id=request_id))
			self.assert_status("Approved")
			self.assertEqual(getdate(self.sheet.ut_approval_date), getdate(nowdate()))
			self.assertEqual(self.sheet.utilization, 0)
			self.assertEqual(self.sheet.total_hours_worked, 0)
			self.assertEqual(self.actions(self.lead), [RETURN])
			self.apply(self.lead, RETURN, request_id=self.marker + "-reopen")
			self.assert_status("Rework")
			self.assertFalse(self.sheet.ut_approval_date)
			self.assertEqual([call.args[0] for call in post.call_args_list], [
				"create_journal_entries_for_approved_timesheet",
				"cancelled_journal_entries_for_rejected_timesheet.process_rejected_timesheet",
			])
		self.apply(self.lead)
		self.apply(self.worker, RETURN)
		self.assert_status("Rework")

	def test_approved_absence_covers_reduced_hours_on_a_workday(self):
		self.leave(6)
		self.assertEqual(self.actions(self.worker), [APPROVE])
		self.apply(self.worker)
		self.assert_status("Approved")
		self.assertEqual(self.sheet.total_hours_schedule, 6)
		self.assertEqual(self.sheet.total_hours_leave, 6)
		self.assertEqual(self.sheet.total_hours_to_work, 0)

	def test_eligible_insert_prepares_the_native_workflow_state(self):
		from dinext_common.workflow_approval import lifecycle

		holiday = "2026-11-06"
		self.calendar.append("holidays", {"holiday_date": holiday, "description": "Holiday"})
		self.calendar.save(ignore_permissions=True)
		with patch.object(lifecycle, "is_engine_enabled", return_value=False):
			sheet = self.make_timesheet(holiday, holiday)
		self.assertEqual(sheet.reload().get(STATE_FIELD), "Draft")

	def test_zero_schedule_activates_workflow(self):
		self.assertIsNone(selected_workflow(self.sheet))
		with patch("dinext_timesheets.empty_timesheet_refresh.queue_refresh") as queue:
			self.hours.hod_working_hours_table[0].wht_hours = 0
			self.hours.save(ignore_permissions=True)
		queue.assert_called_once_with([self.sheet.name])
		reconcile_empty_timesheets([self.sheet.name])
		self.sheet.reload()
		self.assertIsNotNone(selected_workflow(self.sheet))
		self.apply(self.worker)
		self.assert_status("Approved")
		self.assertEqual(self.sheet.total_hours_schedule, 0)

	def test_zero_template_schedule_applies_without_a_dated_override(self):
		self.hours.set("hod_working_hours_table", [])
		self.hours.save(ignore_permissions=True)
		self.template.hours_on_date = 0
		self.template.save(ignore_permissions=True)
		reconcile_empty_timesheets([self.sheet.name])
		self.apply(self.worker)
		self.assert_status("Approved")

	def test_revoked_leave_blocks_a_vote_in_a_running_round(self):
		from dinext_common.workflow_approval import engine

		leave = self.leave(6)
		self.sheet.reload()
		workflow = selected_workflow(self.sheet)[1]
		self.require_full_quorum(workflow)
		outcome = self.apply(self.worker)["results"][0]
		self.assertFalse(outcome["transitioned"])
		self.assert_status("Draft")

		frappe.set_user("Administrator")
		frappe.db.set_value("Application For Leave", leave.name, "status", "Rejected")
		tasks = frappe.get_all("Workflow Task", filters={
			"reference_name": self.sheet.name, "approver": self.lead, "status": "Working",
		}, pluck="name")
		self.assertEqual(len(tasks), 1)
		frappe.set_user(self.lead)
		with self.assertRaises(engine.WorkflowDomainRollbackError):
			engine.cast_vote(tasks[0], action=APPROVE)
		self.assert_status("Draft")
		self.assertEqual(frappe.db.get_value("Workflow Task", tasks[0], "status"), "Working")

	def test_workflow_guard_preserves_a_customer_condition_on_upgrade(self):
		from dinext_common.workflow_approval.scenarios import service

		from dinext_timesheets.empty_timesheet_workflow import approval_activation_condition
		from dinext_timesheets.setup.empty_timesheet_workflows import definitions

		values = next(definitions())
		values["workflow_name"] = self.marker + "-customer"
		values["transitions"][0]["custom_transition_uuid"] = frappe.generate_hash(length=32)
		customer_condition = f"doc.timesheet_from == {self.worker!r} and doc.name != {self.sheet.name!r}"
		values["custom_activation_condition"] = customer_condition
		workflow = frappe.get_doc(values)
		merged = approval_activation_condition(workflow)
		self.assertIn(customer_condition, merged)
		workflow.custom_activation_condition = merged
		workflow.insert(ignore_permissions=True)
		self.assertEqual(workflow.custom_activation_condition, merged)
		self.assertIsNone(service._match_workflow(self.sheet, [workflow]))
		self.add_holiday()
		self.sheet.reload()
		self.assertTrue(self.sheet.empty_timesheet_approval_eligible)
		self.assertIsNone(service._match_workflow(self.sheet, [workflow]))

	def test_migration_retires_a_prepared_ineligible_process(self):
		from dinext_common.workflow_approval.scenarios import service

		self.add_holiday()
		process = service.active_process(self.sheet)
		self.assertEqual(process.status, "Prepared")
		frappe.db.delete("Holiday", {"parent": self.calendar.name, "holiday_date": NEXT_DAY})
		with patch.dict(frappe.flags, in_migrate=True):
			reconcile_empty_timesheets([self.sheet.name])
		self.assertIsNone(service.active_process(self.sheet))
		self.assert_status("Draft")

	def test_leave_start_before_period_does_not_reduce_a_full_day_inside_it(self):
		self.sheet.ts_valid_from = NEXT_DAY
		self.sheet.save(ignore_permissions=True)
		self.leave(4, start=DAY)
		self.apply(self.worker)
		self.assert_status("Approved")
		self.assertEqual(self.sheet.total_hours_leave, 6)
		self.assertEqual(self.sheet.total_hours_to_work, 0)

	def test_uncovered_or_unapproved_hours_are_ineligible(self):
		for leave in [None, (6, "Pending Approval"), (5, "Approved")]:
			with self.subTest(leave=leave):
				if leave:
					self.leave(*leave)
				self.assertEqual(self.actions(self.worker), [])
				with self.assertRaises(frappe.ValidationError):
					self.apply(self.worker)
				self.assert_status("Draft")

	def test_return_after_calendar_change(self):
		self.add_holiday()
		self.apply(self.worker)
		self.assert_status("Approved")
		frappe.set_user("Administrator")
		self.calendar.remove(self.calendar.holidays[-1])
		self.calendar.save(ignore_permissions=True)
		self.assertEqual(self.actions(self.lead), [RETURN])
		self.apply(self.lead, RETURN)
		self.assert_status("Rework")
		self.assertEqual(self.actions(self.worker), [])
		with self.assertRaises(frappe.ValidationError):
			self.apply(self.worker)

	def test_calendar_no_longer_covers_the_period(self):
		self.add_holiday()
		frappe.db.set_value("Holiday List", self.calendar.name, "to_date", DAY)
		self.assertEqual(self.actions(self.worker), [])
		with self.assertRaises((frappe.PermissionError, frappe.ValidationError)):
			self.apply(self.worker)
		self.assert_status("Draft")

	def test_period_overlap_blocks_approval(self):
		self.add_holiday()
		self.make_timesheet()
		with self.assertRaises(frappe.PermissionError):
			self.apply(self.worker)
		self.assert_status("Draft")

	def test_unauthorized_user_cannot_apply_or_bypass_workflow(self):
		self.add_holiday()
		with self.assertRaises(frappe.PermissionError):
			self.apply(self.other)
		self.assert_status("Draft")
		frappe.set_user(self.worker)
		self.sheet.ut_status = "Approved"
		with self.assertRaises(frappe.PermissionError):
			self.sheet.save(ignore_permissions=False)
		self.assert_status("Draft")

	def test_existing_position_and_late_insert_cannot_use_empty_approval(self):
		self.add_holiday()
		position = frappe.get_doc({
			"doctype": "User Timesheet Position", "user_timesheet": self.sheet.name, "user": self.worker,
		})
		position.db_insert()
		self.assertEqual(self.actions(self.worker), [])
		with self.assertRaises(frappe.ValidationError):
			self.apply(self.worker)
		frappe.db.delete("User Timesheet Position", {"name": position.name})
		self.apply(self.worker)
		frappe.set_user("Administrator")
		late_position = frappe.new_doc("User Timesheet Position")
		late_position.user_timesheet = self.sheet.name
		late_position.flags.ignore_permissions = True
		with self.assertRaises(frappe.ValidationError):
			user_timesheet_position.before_insert(late_position)

	def test_partial_quorum_is_kept_in_history_when_the_first_position_is_added(self):
		from dinext_common.workflow_approval.scenarios import service

		from dinext_timesheets.empty_timesheet_workflow import on_position_inserted

		self.add_holiday()
		context = service.get_context(self.sheet)
		workflow = frappe.get_doc("Workflow", context["workflow"])
		self.require_full_quorum(workflow)

		outcome = self.apply(self.worker)["results"][0]
		self.assertFalse(outcome["transitioned"])
		self.assert_status("Draft")
		task = frappe.get_doc("Workflow Task", outcome["task"])
		self.assertEqual(task.status, "Completed")

		position = frappe.get_doc({
			"doctype": "User Timesheet Position", "name": self.marker + "-first",
			"user_timesheet": self.sheet.name, "user": self.worker,
		})
		frappe.set_user("Administrator")
		position.db_insert()
		on_position_inserted(position)
		task.reload()
		self.assertEqual((task.status, task.round_status), ("Completed", "Cancelled"))
		self.assertFalse(service.active_process(self.sheet))
		self.assert_status("Draft")
		with self.assertRaises(frappe.ValidationError):
			self.apply(self.worker)

	def test_migrates_existing_approval_into_the_return_scenario_without_redating(self):
		from dinext_common.workflow_approval.scenarios import service

		from dinext_timesheets.patches.v1_0 import migrate_legacy_empty_timesheet_contexts

		frappe.db.set_value("User Timesheet", self.sheet.name, {
			"ut_status": "Approved", "ut_approval_date": DAY,
		})
		with (
			patch.dict(frappe.flags, in_migrate=True),
			patch.object(migrate_legacy_empty_timesheet_contexts, "_legacy_names", return_value=[self.sheet.name]),
		):
			migrate_legacy_empty_timesheet_contexts.execute()
		self.assert_status("Approved")
		self.assertEqual(getdate(self.sheet.ut_approval_date), getdate(DAY))
		self.assertEqual(service.get_context(self.sheet)["workflow"], self.workflows[1])
		self.assertEqual(self.actions(self.worker), [RETURN])

	def test_handler_failure_rolls_back_status_and_the_request_can_be_retried(self):
		from dinext_common.workflow_approval.engine import WorkflowDomainRollbackError

		self.add_holiday()
		request_id = self.marker + "-retry"
		with patch.object(journal, "call_whitelisted_function", side_effect=RuntimeError("posting failed")):
			with self.assertRaises(WorkflowDomainRollbackError) as failed:
				self.apply(self.worker, request_id=request_id)
			self.assertIsInstance(failed.exception.__cause__, RuntimeError)
			self.assertEqual(str(failed.exception.__cause__), "posting failed")
		self.assert_status("Draft")
		self.assertFalse(self.sheet.ut_approval_date)
		self.apply(self.worker, request_id=request_id)
		self.assert_status("Approved")

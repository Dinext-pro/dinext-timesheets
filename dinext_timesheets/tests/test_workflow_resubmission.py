"""A resubmission keeps approvals already restored by Workflow."""

from __future__ import annotations

import unittest

import frappe

from dinext_common.workflow_approval import api
from dinext_timesheets import timesheet_status, workflow_approval
from dinext_timesheets.tests import timesheet_resubmission_fixture


class TestTimesheetResubmission(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		timesheet_resubmission_fixture.ResubmissionFixture.setUpClass()

	def setUp(self):
		self.fixture = timesheet_resubmission_fixture.ResubmissionFixture()
		self.addCleanup(self.fixture.doCleanups)
		self.fixture.setUp()
		self.fixture._set_rules(*(
			(row["position_status"], row["timesheet_status"], row["threshold"], 0, row["move_all_positions"])
			for row in timesheet_status.DEFAULT_POSITION_RULES
		))

	def _vote(self, position, user, transition_uuid):
		frappe.set_user(user)
		return api.vote(self.fixture._task_for(position, user), transition_uuid=transition_uuid,
			comment="Synthetic decision for the position")

	def _owner_action(self, action, request_id):
		fixture = self.fixture
		frappe.set_user(fixture.reviewer)
		available = workflow_approval.get_timesheet_position_actions(fixture.parent.name)
		choice = next(row for row in available["actions"] if row["action"] == action)
		self.assertEqual(len(choice["targets"]), 2)
		args = {"timesheet_name": fixture.parent.name, "action": action,
			"targets": choice["targets"], "request_id": request_id}
		return workflow_approval.apply_timesheet_position_action(**args), args

	def _return_partially_rejected_timesheet_to_editing(self):
		fixture = self.fixture
		first, second = fixture.positions
		self.assertFalse(self._vote(first, fixture.lead, f"{fixture.marker}-approve-A")["transitioned"])
		self.assertFalse(self._vote(second, fixture.lead, f"{fixture.marker}-approve-B")["transitioned"])
		self.assertTrue(self._vote(first, fixture.other, f"{fixture.marker}-approve-A")["transitioned"])
		self.assertTrue(self._vote(second, fixture.second_manager, f"{fixture.marker}-B")["transitioned"])
		self.assertEqual((first.reload().status, second.reload().status), ("Approved", "Rejected"))
		self.assertEqual(fixture.parent.reload().ut_status, "Rejected")
		result, _ = self._owner_action(fixture.edit, fixture.marker + "-edit")
		self.assertEqual(result["failed"], [])
		self.assertEqual((first.reload().status, second.reload().status), ("Editing", "Editing"))
		self.assertEqual(fixture.parent.reload().ut_status, "Rework")

	def test_resubmission_keeps_approved_position_after_automatic_votes(self):
		self._return_partially_rejected_timesheet_to_editing()
		fixture = self.fixture
		first, second = fixture.positions
		second.append("table", {"date": fixture.parent.ts_valid_from, "hours": 1, "description": "Corrected work"})
		second.save()
		result, args = self._owner_action(fixture.reopen, fixture.marker + "-submit")

		self.assertEqual(result["failed"], [])
		self.assertEqual([row["transitioned"] for row in result["results"]], [True, True])
		self.assertEqual((first.reload().status, second.reload().status), ("Approved", "Pending Approval"))
		self.assertEqual(fixture.parent.reload().ut_status, "Pending Approval")
		reused = frappe.get_all("Workflow Task", filters={"reference_doctype": first.doctype,
			"reference_name": first.name, "completion_source": "Automatic Unchanged"}, pluck="approver")
		self.assertCountEqual(reused, [fixture.lead, fixture.other])
		self.assertEqual(workflow_approval.apply_timesheet_position_action(**args), result)
		self.assertTrue(fixture._task_for(second, fixture.lead))
		self.assertTrue(fixture._task_for(second, fixture.second_manager))

	def test_modified_position_gets_new_approvals(self):
		self._return_partially_rejected_timesheet_to_editing()
		fixture = self.fixture
		first, second = fixture.positions
		first.append("table", {"date": fixture.parent.ts_valid_from, "hours": 1, "description": "New work"})
		first.save()
		result, _ = self._owner_action(fixture.reopen, fixture.marker + "-modified")

		self.assertEqual(result["failed"], [])
		self.assertEqual((first.reload().status, second.reload().status), ("Pending Approval", "Pending Approval"))
		self.assertEqual(fixture.parent.reload().ut_status, "Pending Approval")
		self.assertTrue(fixture._task_for(first, fixture.lead))
		self.assertTrue(fixture._task_for(first, fixture.other))

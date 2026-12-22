from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import patch

import frappe

from dinext_timesheets import workflow_candidates as candidates


class TestTimesheetWorkflowCandidates(TestCase):
	def test_position_candidates_use_the_linked_timesheet_and_overlapping_project_membership(self):
		position = frappe._dict(doctype="User Timesheet Position", project="P-1", user_timesheet="UT-1")
		period = frappe._dict(ts_valid_from="2040-01-01", ts_valid_for="2040-01-07")
		fake_db = frappe._dict(get_value=lambda *_args, **_kwargs: period)
		rows = [
			frappe._dict(pt_worker="worker", pt_participant="former@example.test", pt_participant_type="User"),
			frappe._dict(pt_worker=None, pt_participant="member@example.test", pt_participant_type="User"),
			frappe._dict(pt_worker=None, pt_participant="wrong-type", pt_participant_type="User Group"),
		]

		def list_rows(doctype, **kwargs):
			if doctype == "Project Team Details":
				filters = kwargs["filters"]
				self.assertEqual(filters["parent"], ("in", ["P-1"]))
				self.assertEqual(filters["parenttype"], "Project")
				self.assertEqual(filters["allow_approval"], 1)
				self.assertEqual(filters["pt_valid_from"], ("<=", "2040-01-07"))
				self.assertEqual(filters["pt_valid_for"], (">=", "2040-01-01"))
				return rows
			self.assertEqual(doctype, "Worker")
			return [frappe._dict(name="worker", wuser="current@example.test")]

		with patch.object(frappe, "db", fake_db), patch.object(frappe, "get_all", side_effect=list_rows):
			self.assertEqual(candidates.resolve_approvers(position, None, "Project Team"),
				["current@example.test", "member@example.test"])

	def test_leave_candidate_membership_covers_the_entire_period_and_selected_projects(self):
		leave = frappe._dict(doctype="Application For Leave", alfrom_date="2040-01-01", alto_date="2040-01-07",
			user_projects=[frappe._dict(project="P-1"), frappe._dict(project="P-2"), frappe._dict(project="P-1")])
		with patch.object(frappe, "get_all", return_value=[]) as list_rows:
			self.assertEqual(candidates.resolve_approvers(leave, None, "Project Team"), [])
		filters = list_rows.call_args.kwargs["filters"]
		self.assertEqual(filters["parent"], ("in", ["P-1", "P-2"]))
		self.assertEqual(filters["pt_valid_from"], ("<=", "2040-01-01"))
		self.assertEqual(filters["pt_valid_for"], (">=", "2040-01-07"))

	def test_timesheet_participants_include_only_author_and_effective_lead_on_start_date(self):
		parent = frappe._dict(doctype="User Timesheet", timesheet_from="worker@example.test",
			ts_valid_from="2040-01-01", ts_valid_for="2040-01-07")
		with patch.object(candidates, "worker_team_lead", return_value="lead@example.test") as lead:
			self.assertEqual(candidates.resolve_approvers(parent, None, "Timesheet Participants"),
				["lead@example.test", "worker@example.test"])
		lead.assert_called_once_with("worker@example.test", "2040-01-01")
		self.assertIsNone(candidates.resolve_approvers(parent, None, "unregistered server method"))

	def test_position_voter_scope_preserves_parent_read_and_non_share_write(self):
		from dinext_common.workflow_approval import permissions

		doc = frappe._dict(doctype="User Timesheet Position", user_timesheet="UT-1", user="worker")
		parent = frappe._dict(timesheet_from="worker", ts_valid_from="2040-01-01", ts_valid_for="2040-01-07")
		permission_checks = []

		def has_permission(document, kind, *, user, ignore_share_permissions=False):
			permission_checks.append((document is parent, kind, user, ignore_share_permissions))
			return user != "lead" or kind != "write"

		with (
			patch.object(frappe, "get_doc", return_value=parent),
			patch.object(candidates, "worker_team_lead", return_value="lead") as lead,
			patch.object(frappe, "has_permission", side_effect=has_permission),
			patch.object(permissions, "workflow_source_user", side_effect=nullcontext),
		):
			self.assertEqual(candidates.resolve_approvers(doc, None, "Timesheet Worker and Team Lead at Period End"), ["worker"])
			lead.assert_called_once_with("worker", "2040-01-07")

		self.assertIn((True, "read", "lead", False), permission_checks)
		self.assertIn((False, "write", "lead", True), permission_checks)

	def test_native_filters_the_same_registered_scope_without_changing_other_transitions(self):
		doc = frappe._dict(doctype="User Timesheet Position", user_timesheet="UT-1", user="worker")
		review = frappe._dict(action="Approve", custom_approver_source="Role")
		send = frappe._dict(action="Send", custom_approver_source="Registered Source",
			custom_approver_provider="Timesheet Worker")
		with (
			patch.object(frappe, "session", frappe._dict(user="unrelated")),
			patch.object(candidates, "_position_participants", return_value=["worker"]),
		):
			self.assertEqual(candidates.filter_native_position_transitions(doc, [send, review]), [review])

	def test_vote_reads_the_current_timesheet_and_lead_assignment_under_lock(self):
		from dinext_common.workflow_approval import permissions

		doc = frappe._dict(doctype="User Timesheet Position", user_timesheet="UT-1", user="worker")
		parent = frappe._dict(timesheet_from="worker", ts_valid_for="2040-01-07")
		with (
			patch.object(frappe, "get_doc", return_value=parent) as get_parent,
			patch.object(candidates, "worker_team_lead", return_value="new-lead") as get_lead,
			patch.object(frappe, "has_permission", return_value=True),
			patch.object(permissions, "workflow_source_user", side_effect=nullcontext),
		):
			self.assertEqual(candidates.resolve_approvers(
				doc, None, "Timesheet Worker and Team Lead at Period End", for_update=True,
			), ["new-lead", "worker"])
		get_parent.assert_called_once_with("User Timesheet", "UT-1", for_update=True)
		get_lead.assert_called_once_with("worker", "2040-01-07", for_update=True)

import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from dinext_timesheets import workflow_approval, workflow_form_references
from dinext_timesheets import workflow_scenario_actions as adapter


class TestWorkflowScenarioTimesheets(unittest.TestCase):
	def test_diagram_position_labels_identify_positions_with_the_same_assignment(self):
		rows = [
			frappe._dict(name="UTP-1", project="PROJ-1", project_role="Reviewer"),
			frappe._dict(name="UTP-2", project="PROJ-1", project_role="Reviewer"),
			frappe.get_doc({"doctype": "User Timesheet Position", "name": "UTP-3"})
			if getattr(frappe.local, "site", None) else frappe._dict(name="UTP-3"),
		]
		with patch.object(frappe, "get_list", return_value=[frappe._dict(name="PROJ-1", project_name="Demo Project")]):
			labels = workflow_form_references.diagram_position_labels(None, rows)
		self.assertEqual(labels, {
			"UTP-1": "Demo Project · Reviewer · UTP-1",
			"UTP-2": "Demo Project · Reviewer · UTP-2",
			"UTP-3": "UTP-3",
		})

	def option(self, name, workflow, process, uuid, required=False):
		return {"action": "Approve", "next_state": "Approved", "mode": "vote", "task": f"TASK-{name}",
			"workflow": workflow, "process_id": process, "transition_uuid": uuid, "comment_is_required": required}

	def test_mixed_positions_keep_each_transition_identity_and_require_one_comment(self):
		result = adapter.group_position_actions({
			"A": [self.option("A", "Alpha", "P-A", "UUID-A")],
			"B": [self.option("B", "Beta", "P-B", "UUID-B", True)],
		})
		self.assertEqual(len(result), 1)
		self.assertTrue(result[0]["comment_is_required"])
		self.assertEqual(result[0]["targets"], [
			{"name": "A", "workflow": "Alpha", "process_id": "P-A", "task_name": "TASK-A", "transition_uuid": "UUID-A", "next_state": "Approved"},
			{"name": "B", "workflow": "Beta", "process_id": "P-B", "task_name": "TASK-B", "transition_uuid": "UUID-B", "next_state": "Approved"},
		])

	def test_ambiguous_action_on_one_position_is_not_offered_on_the_parent(self):
		result = adapter.group_position_actions({
			"A": [self.option("A", "Alpha", "P-A", "UUID-A"), self.option("A", "Alpha", "P-A", "UUID-A2")],
			"B": [self.option("B", "Beta", "P-B", "UUID-B")],
		})
		self.assertEqual(result, [])

	def test_a_completed_voter_cannot_use_domain_fallback_to_bypass_remaining_quorum(self):
		doc = SimpleNamespace(name="A", creation="2026-12-08 03:00:00")
		with (
			patch.object(adapter.service, "get_context", return_value={"workflow": "Alpha", "process_id": "P-A"}),
			patch.object(frappe, "get_all", return_value=[]),
			patch.object(frappe, "session", frappe._dict(user="approver@example.com")),
			patch("frappe.model.workflow.get_transitions", return_value=[frappe._dict(
				action="Approve", next_state="Approved", allow_self_approval=1, custom_transition_uuid="UUID-A")]),
		):
			self.assertEqual(adapter._position_action_items(doc), [])

	def test_a_former_management_transition_requires_a_personal_task(self):
		from dinext_timesheets import hooks

		handlers = hooks.workflow_approval_domain_handlers[adapter.POSITION]
		self.assertNotIn("get_management_transitions", handlers)
		self.assertNotIn("is_management_transition", handlers)

		source = frappe._dict(name="A", user_timesheet="UT-A", check_permission=lambda permission: None)
		context = {"workflow": "Alpha", "process_id": "P-A"}
		command = {"name": "A", "workflow": "Alpha", "process_id": "P-A", "task": None,
			"mode": "domain", "next_state": "Review", "transition_uuid": "UUID-A"}
		former_management = SimpleNamespace(available_transitions=lambda *args: [(
			frappe._dict(action="Submit", next_state="Review", custom_transition_uuid="UUID-A"), None,
		)])
		with (
			patch.object(frappe, "get_doc", return_value=source),
			patch.object(adapter.service, "get_context", return_value=context),
			patch.object(adapter, "timesheet_management", former_management, create=True),
			patch.object(adapter, "_move_position") as move,
			patch.object(adapter.engine, "cast_vote") as vote,
			self.assertRaises(frappe.ValidationError),
		):
			adapter._apply_position_action(frappe._dict(name="UT-A"), command, "Submit", "", "req")
		move.assert_not_called()
		vote.assert_not_called()

	def test_return_confirmation_follows_the_position_rule_after_quorum(self):
		option = self.option("A", "Alpha", "P-A", "UUID-A") | {
			"action": "Correction", "next_state": "Needs Changes", "round_id": "ROUND-A", "threshold": 2,
		}
		options = {"A": [option]}
		actions = adapter.group_position_actions(options)

		def matching_rule(counts):
			return {"timesheet_status": "Rework", "position_status": "Needs Changes"} if counts["Needs Changes"] else None

		with (
			patch.object(adapter, "_rollup_settings", return_value=(matching_rule, lambda: None)),
			patch.object(frappe, "get_all", side_effect=[[], [frappe._dict(
				approval_round_id="ROUND-A", transition_uuid="UUID-A",
			)]]),
		):
			adapter._mark_checks(actions, {"A": "Signed Off"}, options, "Approved")
			self.assertFalse(actions[0]["confirm_return_to_editing"])
			adapter._mark_checks(actions, {"A": "Signed Off"}, options, "Approved")
			self.assertTrue(actions[0]["confirm_return_to_editing"])

	def test_position_menus_follow_common_live_vote_availability(self):
		doc = frappe._dict(doctype=adapter.POSITION, name="A")
		parent = frappe._dict(name="UT-A")
		context = {"workflow": "Alpha", "process_id": "P-A"}
		task = frappe._dict(
			name="TASK-A", approval_round_id="ROUND-A", check_permission=lambda permission: None,
			available_workflow_transitions=[
				frappe._dict(action=action, next_state=action, transition_uuid=uuid, threshold=1)
				for action, uuid in (
					("Approve", "UUID-approve"), ("Reject", "UUID-reject"), ("Return", "UUID-return"),
				)
			],
		)
		menus = (
			("scenario", lambda: adapter._position_action_items(doc, context)),
			("legacy", lambda: workflow_approval._position_action_items(doc, parent)),
		)
		for mode, menu in menus:
			for eligible, expected in (
				({"UUID-approve"}, ["Approve"]),
				(set(), []),
				(None, ["Approve", "Reject", "Return"]),
			):
				with (
					self.subTest(mode=mode, eligible=eligible),
					patch.object(frappe, "session", frappe._dict(user="approver@example.com")),
					patch.object(frappe, "get_all", return_value=[task.name]),
					patch.object(frappe, "get_doc", return_value=task),
					patch.object(frappe, "has_permission", return_value=False),
					patch.object(workflow_approval, "_enabled", return_value=True),
					patch("frappe.model.workflow.get_workflow_name", return_value=context["workflow"]),
					patch.object(adapter.engine, "eligible_task_transition_uuids", return_value=eligible) as options,
				):
					self.assertEqual([row["action"] for row in menu()], expected)
					options.assert_called_once_with(task, source=doc)

	def test_stale_process_cannot_be_replaced_by_new_parent_discovery(self):
		expected = [{"name": "A", "workflow": "Alpha", "process_id": "P-A2", "task_name": "TASK-A2", "transition_uuid": "UUID-A"}]
		supplied = [{"name": "A", "workflow": "Alpha", "process_id": "P-A", "task_name": "TASK-A", "transition_uuid": "UUID-A"}]
		with self.assertRaises(frappe.ValidationError):
			adapter.validate_targets(expected, supplied)

	def test_parent_targets_reject_changed_destination_or_transition_semantics(self):
		target = {"name": "A", "workflow": "Alpha", "process_id": "P-A", "task_name": "TASK-A",
			"transition_uuid": "UUID-A", "next_state": "Approved", "transition_semantic_hash": "hash-new"}
		for stale in ({"next_state": "Returned"}, {"transition_semantic_hash": "hash-old"}):
			with self.subTest(stale=stale), patch.object(adapter, "_", str), self.assertRaises(frappe.ValidationError):
				adapter.validate_targets([target], [target | stale])

	def test_parent_request_replay_uses_completed_task_before_discovering_a_repeated_process(self):
		self.assertTrue(callable(getattr(adapter, "_replay_legacy_parent_action", None)), "Parent replay guard is missing")
		parent = SimpleNamespace(doctype="User Timesheet", name="UT-1", creation="2026-11-01", check_permission=lambda permission: None)
		source = SimpleNamespace(name="A", creation="2026-11-02", check_permission=lambda permission: None)
		task = frappe._dict(name="TASK-A", reference_name="A", workflow="Alpha", workflow_process="P-A",
			transition_uuid="UUID-A", correlation_id="request-1:0", action="Approve", source_created_at="2026-11-02")
		with (
			patch.object(adapter.request_receipts, "get", return_value=None),
			patch.object(adapter, "_producer", return_value=SimpleNamespace()),
			patch.object(frappe, "cache", SimpleNamespace(get_value=lambda key: None)),
			patch.object(frappe, "get_hooks", return_value=[]),
			patch.object(frappe, "get_doc", side_effect=lambda doctype, *args, **kwargs: parent if doctype == "User Timesheet" else source),
			patch.object(frappe, "get_all", side_effect=lambda doctype, **kwargs: ["A"] if doctype == adapter.POSITION else [task]),
			patch.object(frappe, "session", frappe._dict(user="approver@example.com")),
			patch.object(frappe, "flags", frappe._dict(in_test=True)),
			patch("dinext_common.workflow_approval.api._require_post"),
			patch.object(adapter, "get_timesheet_position_actions", side_effect=AssertionError("Must not discover a new process")),
			patch.object(adapter.engine, "cast_vote", return_value={"task": "TASK-A", "transitioned": True}),
		):
			response = adapter.apply_timesheet_position_action("UT-1", "Approve", request_id="request-1")
		self.assertEqual(response["results"], [{"task": "TASK-A", "transitioned": True}])
		self.assertEqual(response["processed"], 1)

	def test_parent_cascade_uses_selected_state_even_when_legacy_mirror_already_matches(self):
		self.assertTrue(callable(getattr(adapter, "recalculate_parent", None)), "Context-aware rollup is missing")
		parent = SimpleNamespace(name="UT-1", ut_status="Approved", ut_approval_date="old", save=lambda **kw: None)
		sibling = frappe._dict(name="B", doctype=adapter.POSITION, custom_state="Waiting", workflow_state="Editing")
		changed = frappe._dict(name="A", doctype=adapter.POSITION, custom_state="Editing")
		producer = SimpleNamespace(_note_timesheet_transition_message=lambda message: None)

		def apply(doctype, name, state, **kwargs):
			sibling.custom_state = state
			return sibling

		with (
			patch.object(adapter, "_producer", return_value=producer),
			patch.object(adapter, "atomic_timesheet_transition", side_effect=nullcontext),
			patch.object(adapter, "_rollup_settings", return_value=(lambda counts: {
				"timesheet_status": "Rework", "position_status": "Editing", "move_all_positions": 1}, lambda: None)),
			patch.object(frappe, "db", SimpleNamespace(get_values=lambda *args, **kwargs: ["A", "B"])),
			patch.object(
				frappe.local, "message_log", [], create=not hasattr(frappe.local, "message_log")
			),
			patch.object(frappe, "get_doc", return_value=sibling),
			patch.object(frappe, "flags", frappe._dict(in_timesheet_approval_cascade=False)),
			patch.object(frappe, "session", frappe._dict(user="approver@example.com")),
			patch.object(adapter.service, "get_context", side_effect=lambda doc: {
				"workflow": "Beta", "state": doc.custom_state, "state_field": "custom_state",
			}),
			patch.object(adapter.engine, "apply_domain_transition", side_effect=apply),
		):
			adapter.recalculate_parent(parent, changed, "Approved")
		self.assertEqual(sibling.custom_state, "Editing")
		self.assertEqual(parent.ut_status, "Rework")
		self.assertIsNone(parent.ut_approval_date)

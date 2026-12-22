"""Shared synthetic fixture for partial rejection and resubmission."""

from __future__ import annotations

import frappe

from dinext_common.tests.ui_test_helpers import _ensure_user
from dinext_common.workflow_approval.exclusions import EXCLUSIONS_FIELD
from dinext_timesheets.patches.v1_0.migrate_fingerprint_exclusions import DEFAULT_EXCLUSIONS
from dinext_timesheets.tests import test_workflow_scenario_timesheet_integration as mixed_scenarios


class ResubmissionFixture(mixed_scenarios.TestWorkflowScenarioTimesheetIntegration):
	def _workflow(self, index, suffix):
		if index == 0:
			self.lead = f"{self.marker.lower()}-lead@example.invalid"
			self.second_manager = f"{self.marker.lower()}-manager-b@example.invalid"
			for user, label, roles in (
				(self.lead, "Synthetic team lead", self.roles),
				(self.second_manager, "Synthetic project manager B", self.roles[1:]),
			):
				_ensure_user(user, label, [*roles, "Dinext_UTP_Appoval", "Dinext_UT_Full_Access"])
			self.approve = f"{self.marker} Approve"
			self.edit = f"{self.marker} Edit"
			for state in ("Editing", "Approved"):
				self._master("Workflow State", state, {"workflow_state_name": state})
			for action in (self.approve, self.edit):
				self._master("Workflow Action Master", action, {"workflow_action_name": action})
			self.reviewer_groups = []

		manager = self.other if index == 0 else self.second_manager
		group = frappe.get_doc({"doctype": "User Group", "user_group_members": [
			{"user": self.lead}, {"user": manager},
		]}).insert(ignore_permissions=True, set_name=f"{self.marker} Reviewers {suffix}")
		self.reviewer_groups.append(group.name)
		workflow = super()._workflow(index, suffix)
		for field in DEFAULT_EXCLUSIONS:
			workflow.append(EXCLUSIONS_FIELD, {"field_path": field})
		role = self.roles[index]
		for state in ("Editing", "Approved"):
			workflow.append("states", {"state": state, "doc_status": "0", "allow_edit": role})
		candidates = {"custom_approver_source": "User Group", "custom_approver_group": group.name}
		workflow.transitions[0].update(candidates)
		workflow.append("transitions", {
			"state": "Pending Approval", "action": self.approve, "next_state": "Approved",
			"allowed": role, "allow_self_approval": 1, "custom_parallel_approval_policy": "All",
			"custom_transition_uuid": f"{self.marker}-approve-{suffix}", "custom_auto_complete_unchanged": 1,
			**candidates,
		})
		for state in ("Rejected", "Approved"):
			workflow.append("transitions", {
				"state": state, "action": self.edit, "next_state": "Editing", "allowed": role,
				"allow_self_approval": 1, "custom_transition_uuid": f"{self.marker}-edit-{suffix}-{state}",
			})
		workflow.append("transitions", {
			"state": "Editing", "action": self.reopen, "next_state": "Pending Approval",
			"allowed": role, "allow_self_approval": 1, "custom_transition_uuid": f"{self.marker}-submit-{suffix}",
		})
		return workflow.save(ignore_permissions=True)

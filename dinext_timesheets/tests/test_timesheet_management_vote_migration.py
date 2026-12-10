from contextlib import contextmanager
from unittest import TestCase
from unittest.mock import Mock, call, patch

import frappe
from dinext_common.workflow_approval import candidates, engine, lifecycle, metadata
from dinext_common.workflow_approval.scenarios import service

from dinext_timesheets.patches.v1_0 import migrate_timesheet_management_votes as migration
from dinext_timesheets.patches.v1_0 import seed_timesheet_management_rules as legacy

POSITION = "User Timesheet Position"
ARCHIVE = "Timesheet Workflow Management Rule"
WORKFLOW = "Customer Position Workflow"
WORKER = "worker@example.com"
ORIGINAL_CONDITION = "doc.duration <= 8"


def transition(name, uuid, **fields):
	return frappe._dict({
		"name": name, "custom_transition_uuid": uuid, "action": "Send", "state": "Entry",
		"next_state": "Review", "condition": ORIGINAL_CONDITION, "allowed": "Customer Reviewer",
		"allow_self_approval": 1, "custom_parallel_approval_policy": "Minimum",
		"custom_minimum_approvals": 2, "custom_minimum_policy": "Strict", **fields,
	})


def rule(uuid, **fields):
	return frappe._dict({
		"workflow": WORKFLOW, "transition_uuid": uuid, "operation": "Submit",
		"scope": "Worker and Team Lead", "authority_date": "Period Start", **fields,
	})


class TestTimesheetManagementVoteMigration(TestCase):
	def migrate(self, rules, transitions, *, passes=1):
		workflow = frappe._dict(name=WORKFLOW, document_type=POSITION, transitions=transitions, workflow_state_field="utp_status")
		stored = {row.name: row for row in transitions}
		write = Mock(side_effect=lambda doctype, name, values, **_: stored[name].update(values))
		db = Mock(set_value=write)
		logged = set()

		def exists(doctype, value):
			if doctype == "Workflow":
				return value == WORKFLOW
			return doctype == "Error Log" and (value["method"], value["error"]) in logged

		db.exists.side_effect = exists
		metadata = {
			POSITION: frappe._dict(fields=[
				frappe._dict(fieldname="user", fieldtype="Link", options="User"),
				frappe._dict(fieldname="custom_reviewer", fieldtype="Link", options="User"),
				frappe._dict(fieldname="reviewers", fieldtype="Table", options="Position Reviewer"),
			]),
			"Position Reviewer": frappe._dict(fields=[
				frappe._dict(fieldname="reviewer", fieldtype="Link", options="User"),
			]),
		}
		with (
			patch.object(frappe, "db", db),
			patch.object(frappe, "get_all", return_value=rules) as get_all,
			patch.object(frappe, "get_doc", return_value=workflow),
			patch.object(frappe, "get_meta", side_effect=metadata.__getitem__),
			patch.object(frappe, "clear_document_cache"),
			patch.object(frappe, "log_error", side_effect=lambda title, message: logged.add((title, message))) as report,
			patch.object(candidates, "_", side_effect=lambda message: message),
			patch.object(lifecycle, "is_engine_enabled", return_value=False),
		):
			for _ in range(passes):
				migration.execute()
		for item in get_all.call_args_list:
			self.assertEqual(item.args[0], ARCHIVE)
			self.assertEqual(item.kwargs["filters"], {
				"parent": "Timesheet Settings", "parenttype": "Timesheet Settings", "parentfield": "management_rules",
			})
		return write, report

	def condition_allows(self, row, *, user=WORKER, duration=6, member=True):
		def get_value(doctype, filters, field):
			self.assertEqual(doctype, "User Group Member")
			self.assertEqual(filters, {
				"parent": "Reviewers' Group", "parenttype": "User Group",
				"parentfield": "user_group_members", "user": user,
			})
			self.assertEqual(field, "name")
			return "membership" if member else None

		return bool(frappe.safe_eval(
			row.condition,
			{"frappe": frappe._dict(session=frappe._dict(user=user), db=frappe._dict(get_value=get_value))},
			{"doc": frappe._dict(duration=duration, custom_reviewer=WORKER, reviewers=[frappe._dict(reviewer=WORKER)])},
		))

	def test_moves_only_the_saved_uuid_and_preserves_role_condition_and_quorum(self):
		target = transition("row-1", "selected")
		other = transition("row-2", "same-action")
		original = dict(target)
		archive = rule("selected")
		with patch.object(migration, "_prepare_votes") as prepare:
			write, report = self.migrate([archive], [target, other], passes=2)
		provider = {
			"custom_approver_source": "Registered Source",
			"custom_approver_provider": "Timesheet Worker and Team Lead at Period Start",
		}
		self.assertEqual(dict(target), original | provider)
		self.assertEqual(dict(other), dict(transition("row-2", "same-action")))
		self.assertEqual(archive, rule("selected"))
		write.assert_called_once_with("Workflow Transition", "row-1", provider, update_modified=False)
		prepare.assert_called_once_with({WORKFLOW: ("utp_status", {"Entry"})})
		report.assert_not_called()

	def test_preserves_the_existing_candidate_intersection(self):
		for source, field, value in (
			("User Field", "custom_approver_field", "custom_reviewer"),
			("Child Table", "custom_approver_field", "reviewers.reviewer"),
			("User Group", "custom_approver_group", "Reviewers' Group"),
		):
			with self.subTest(source=source):
				target = transition("row", "uuid", custom_approver_source=source, **{field: value})
				write, report = self.migrate([rule("uuid", authority_date="Period End")], [target], passes=2)
				self.assertEqual(target.custom_approver_provider, "Timesheet Worker and Team Lead at Period End")
				self.assertEqual(target[field], value)
				self.assertTrue(self.condition_allows(target))
				self.assertFalse(self.condition_allows(target, duration=9))
				self.assertFalse(self.condition_allows(target, user="outsider@example.com", member=False))
				self.assertEqual(write.call_count, 1)
				report.assert_not_called()

	def test_owner_only_candidate_keeps_transition_condition(self):
		target = transition("row", "uuid", custom_approver_source="User Field", custom_approver_field="user")
		write, _ = self.migrate([rule("uuid")], [target], passes=2)
		self.assertEqual(target.custom_approver_provider, "Timesheet Worker")
		self.assertEqual(target.condition, ORIGINAL_CONDITION)
		self.assertEqual(write.call_count, 1)

	def test_existing_unrepresentable_rows_are_held_and_missing_rows_are_reported(self):
		custom = transition("provider", "custom", custom_approver_source="Registered Source",
			custom_approver_provider="Project Team")
		duplicate = [transition(name, "duplicate") for name in ("duplicate-a", "duplicate-b")]
		other = transition("ordinary", "ordinary")
		write, report = self.migrate(
			[rule(uuid) for uuid in ("custom", "duplicate", "deleted")], [custom, *duplicate, other], passes=2,
		)
		self.assertEqual(custom.custom_approver_provider, "Project Team")
		for held in (custom, *duplicate):
			self.assertIn(ORIGINAL_CONDITION, held.condition)
			self.assertFalse(self.condition_allows(held))
		self.assertEqual(other.condition, ORIGINAL_CONDITION)
		self.assertEqual(write.call_args_list, [
			call("Workflow Transition", row.name, {"condition": row.condition}, update_modified=False)
			for row in (custom, *duplicate)
		])
		for uuid in ("custom", "duplicate", "deleted"):
			self.assertIn(f"{WORKFLOW} / {uuid}", report.call_args.kwargs["message"])
		self.assertEqual(report.call_count, 1)

	def test_held_transition_preserves_malformed_condition_without_breaking_the_actions_menu(self):
		original = "doc."
		target = transition("row", "uuid", condition=original, custom_approver_source="Registered Source",
			custom_approver_provider="Project Team")
		write, _ = self.migrate([rule("uuid")], [target], passes=2)
		self.assertIn(original, target.condition)
		self.assertFalse(self.condition_allows(target))
		self.assertEqual(write.call_count, 1)

	def test_legacy_upgrade_archives_existing_scope_without_loading_the_removed_grid(self):
		stock = transition("stock", "stock-uuid", state="Editing", next_state="Pending Approval", allowed="Dinext_Worker")
		workflow = frappe._dict(name=WORKFLOW, document_type=POSITION, transitions=[stock])
		archive = []

		def get_doc(doctype, name=None):
			if doctype == "Workflow":
				self.assertEqual(name, WORKFLOW)
				return workflow
			self.assertEqual(doctype["doctype"], ARCHIVE)
			return frappe._dict(db_insert=lambda: archive.append(doctype))

		with (
			patch.object(frappe, "get_all", side_effect=lambda doctype, **_: archive if doctype == ARCHIVE else [WORKFLOW]),
			patch.object(frappe, "get_doc", side_effect=get_doc),
			patch.object(frappe, "db", Mock(exists=Mock(return_value=False))),
			patch.object(metadata, "ensure_transition_identity") as prepare_uuid,
		):
			legacy.execute()
			legacy.execute()
		self.assertEqual(archive, [{
			"doctype": ARCHIVE, "parent": "Timesheet Settings", "parenttype": "Timesheet Settings",
			"parentfield": "management_rules", "idx": 1, "workflow": WORKFLOW, "transition_uuid": "stock-uuid",
			"operation": "Submit", "scope": "Worker and Team Lead", "authority_date": "Period End",
			"action": "Send", "allowed_role": "Dinext_Worker", "from_state": "Editing", "to_state": "Pending Approval",
		}])
		self.assertEqual(stock.condition, ORIGINAL_CONDITION)
		prepare_uuid.assert_called_once_with()

	def test_early_workflow_classification_reports_ambiguous_stock_operations(self):
		stock = dict(state="Editing", next_state="Pending Approval", allowed="Dinext_Worker")
		rows = [
			transition("send", "send-uuid", **stock),
			transition("second", "second-uuid", action="Another Send", **stock),
			transition("return", "return-uuid", state="Rejected", next_state="Editing", allowed="Dinext_Worker"),
		]
		converted, issues = legacy.migration_rows(frappe._dict(name="UTP Workflow", transitions=rows))
		self.assertEqual([row["transition_uuid"] for row in converted], ["return-uuid"])
		self.assertTrue(any("second-uuid" in issue and "Several" in issue for issue in issues))

	def test_reconcile_touches_only_the_selected_workflow_and_never_automates(self):
		flags = frappe._dict(in_migrate=True, suppress_workflow_mail=False)
		sources = {name: frappe._dict(name=name) for name in ("matching", "another-workflow", "another-state")}
		contexts = {
			"matching": (WORKFLOW, None, "utp_status", "Entry"),
			"another-workflow": ("Another Workflow", None, "utp_status", "Entry"),
			"another-state": (WORKFLOW, None, "utp_status", "Other"),
		}
		scoped = set()

		@contextmanager
		def document_scope(source):
			self.assertTrue(flags.in_migrate)
			scoped.add(source.name)
			try:
				yield
			finally:
				scoped.remove(source.name)

		def reconcile(source, **_):
			self.assertEqual(scoped, {source.name})
			self.assertTrue(flags.suppress_workflow_mail)

		with (
			patch.object(frappe, "flags", flags),
			patch.object(frappe, "db", Mock()),
			patch.object(frappe, "get_all", side_effect=[list(sources), []]) as scan,
			patch.object(frappe, "get_doc", side_effect=lambda doctype, name: sources[name]),
			patch.object(lifecycle, "is_engine_enabled", return_value=True),
			patch.object(service, "migration_source_scope", side_effect=document_scope),
			patch.object(service, "is_ready", return_value=True),
			patch.object(service, "workflow_context", side_effect=lambda source: contexts[source.name]),
			patch.object(engine, "reconcile_source", side_effect=reconcile) as prepare,
		):
			migration._prepare_votes({WORKFLOW: ("utp_status", {"Entry"})})
		prepare.assert_called_once_with(sources["matching"], apply_automatic=False, preserve_stored_state=True)
		self.assertEqual(scan.call_args_list[0].kwargs["filters"]["utp_status"], ("in", ["Entry"]))
		self.assertFalse(flags.suppress_workflow_mail)

	def test_native_mode_leaves_position_and_personal_tasks_untouched(self):
		with (
			patch.object(lifecycle, "is_engine_enabled", return_value=False),
			patch.object(migration, "_position_names") as scan,
			patch.object(engine, "reconcile_source") as prepare,
		):
			migration._prepare_votes({WORKFLOW: ("utp_status", {"Entry"})})
		scan.assert_not_called()
		prepare.assert_not_called()

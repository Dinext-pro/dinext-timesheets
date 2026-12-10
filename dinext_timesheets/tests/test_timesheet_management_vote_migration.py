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
PATCH_CREATED = "2026-12-10 12:00:00"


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
		prepare.assert_not_called()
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
			return ["task"]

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
			patch.object(migration, "_refresh_withdrawn_options") as refresh,
		):
			migration._prepare_votes({WORKFLOW: ("utp_status", {"Entry": {"uuid"}})}, PATCH_CREATED)
		prepare.assert_called_once_with(sources["matching"], apply_automatic=False, preserve_stored_state=True)
		refresh.assert_called_once_with(sources["matching"], None, "Entry", {"uuid"}, "task", PATCH_CREATED)
		self.assertEqual(scan.call_args_list[0].kwargs["filters"]["utp_status"], ("in", ["Entry"]))
		self.assertFalse(flags.suppress_workflow_mail)

	def test_after_migrate_reconciles_an_already_applied_patch_once(self):
		from frappe.modules import patch_handler

		from dinext_timesheets import hooks

		marker = f"{migration.__name__}.reconcile_after_migrate"
		applied = {migration.__name__}
		provider = {
			"custom_approver_source": "Registered Source",
			"custom_approver_provider": "Timesheet Worker and Team Lead at Period Start",
		}
		rows = [
			transition("migrated", "migrated", **provider),
			transition("unarchived", "unarchived", state="Custom State", **provider),
			transition("unchanged", "unchanged", state="Unchanged State"),
			transition("ambiguous-a", "ambiguous", state="Ambiguous State", **provider),
			transition("ambiguous-b", "ambiguous", state="Ambiguous State", **provider),
			transition("held", "held", state="Held State", condition="False", **provider),
			transition("other-scope", "other-scope", state="Other Scope", **provider),
		]
		archive = [rule(uuid) for uuid in ("migrated", "unchanged", "ambiguous", "held")]
		archive.append(rule("other-scope", authority_date="Period End"))
		workflow = frappe._dict(name=WORKFLOW, document_type=POSITION, transitions=rows, workflow_state_field="utp_status")
		flags = frappe._dict(in_migrate=True, in_patch=False)
		order = Mock()

		def prepare_tasks(affected, cutoff):
			self.assertEqual(affected, {WORKFLOW: ("utp_status", {"Entry": {"migrated"}})})
			self.assertEqual(cutoff, PATCH_CREATED)
			self.assertTrue(flags.in_migrate)
			self.assertFalse(flags.in_patch)
			self.assertNotIn(marker, applied)

		order.prepare.side_effect = prepare_tasks
		order.complete.side_effect = applied.add
		with (
			patch.object(frappe, "flags", flags),
			patch.object(frappe, "db", Mock(exists=Mock(return_value=True), get_value=Mock(return_value=PATCH_CREATED))) as db,
			patch.object(frappe, "get_doc", return_value=workflow),
			patch.object(frappe, "clear_cache", order.clear_cache),
			patch.object(migration, "archived_rules", return_value=archive),
			patch.object(migration, "_prepare_votes", order.prepare),
			patch.object(lifecycle, "is_engine_enabled", return_value=True),
			patch.object(patch_handler, "executed", side_effect=lambda name: name if name in applied else None),
			patch.object(patch_handler, "update_patch_log", order.complete),
		):
			migration.reconcile_after_migrate()
			migration.reconcile_after_migrate()

		self.assertIn(marker, hooks.after_migrate)
		self.assertEqual(order.mock_calls, [
			call.clear_cache(doctype="User Timesheet"),
			call.clear_cache(doctype=POSITION),
			call.prepare({WORKFLOW: ("utp_status", {"Entry": {"migrated"}})}, PATCH_CREATED),
			call.complete(marker),
		])
		db.get_value.assert_called_once_with("Patch Log", migration.__name__, "creation")
		db.set_value.assert_not_called()
		db.commit.assert_not_called()

	def test_after_migrate_leaves_patch_incomplete_when_disabled_or_in_patch_mode(self):
		from frappe.modules import patch_handler

		for flag_values, setting in (
			({"in_migrate": True, "in_patch": True}, 1),
			({"in_migrate": True}, 0),
		):
			with self.subTest(flags=flag_values, setting=setting):
				with (
					patch.object(frappe, "flags", frappe._dict(flag_values)),
					patch.object(frappe, "conf", frappe._dict(enable_parallel_workflow_approval=setting)),
					patch.object(frappe, "clear_cache") as clear_cache,
					patch.object(migration, "archived_rules") as load_archive,
					patch.object(migration, "_prepare_votes") as prepare,
					patch.object(patch_handler, "executed", side_effect=lambda name: name == migration.__name__) as executed,
					patch.object(patch_handler, "update_patch_log") as complete,
				):
					migration.reconcile_after_migrate()
				clear_cache.assert_not_called()
				load_archive.assert_not_called()
				prepare.assert_not_called()
				executed.assert_not_called()
				complete.assert_not_called()

	def test_refreshes_only_stale_archived_options_without_a_recorded_vote(self):
		workflow = frappe._dict(name=WORKFLOW)
		source = frappe._dict(doctype=POSITION, name="position")
		active = frappe._dict(approval_round_id="round", round_status="Open", workflow=WORKFLOW, workflow_state="Entry")
		kept = [
			dict(transition_uuid=uuid, transition_semantic_hash=f"hash-{uuid}", eligible_approvers=["lead@example.com"])
			for uuid in ("migrated", "voted", "no-longer-eligible", "other")
		]
		live = [
			{**row, "eligible_approvers": [*row["eligible_approvers"], WORKER]}
			if row["transition_uuid"] != "no-longer-eligible" else row
			for row in kept
		]
		withdrawn = frappe._dict(
			name="withdrawn", approver=WORKER, notification_delivery_snapshot='{"configuration_withdrawn": true}',
		)
		unrelated = frappe._dict(name="unrelated", approver="other@example.com", cancellation_reason="Document changed")
		uuids = {"migrated", "voted", "no-longer-eligible"}
		options = [frappe._dict(parent=withdrawn.name, transition_uuid=uuid) for uuid in uuids]
		classification = {"keep": kept, "add": [], "dropped": [], "void": []}
		manifest = {"transitions": kept, "deadline_assignments": {"task": "deadline"}}

		with (
			patch.object(frappe, "get_doc", side_effect=[active, source]),
			patch.object(frappe, "get_all", side_effect=[[withdrawn, unrelated], options]) as query,
			patch.object(service, "task_is_current", return_value=True),
			patch.object(engine, "_parse_manifest", return_value=manifest),
			patch.object(engine, "_classify_round", return_value=classification.copy()),
			patch.object(engine, "_current_transitions", return_value=live),
			patch.object(engine, "_completed_vote_rows", return_value=[{"transition_uuid": "voted"}]),
			patch.object(engine, "_amend_open_round") as amend,
		):
			migration._refresh_withdrawn_options(source, workflow, "Entry", uuids, "anchor", PATCH_CREATED)

		self.assertEqual(query.call_args_list[0].kwargs["filters"]["cancelled_at"], ("<=", PATCH_CREATED))
		self.assertEqual(query.call_args_list[1].kwargs["filters"]["parent"], ("in", ["withdrawn"]))
		self.assertEqual(query.call_args_list[1].kwargs["filters"]["transition_uuid"], ("in", sorted(uuids)))
		amend.assert_called_once_with(
			source, active, workflow, "Entry",
			{**classification, "keep": kept[1:], "add": [live[0]]},
			apply_automatic=False,
		)

	def test_native_mode_leaves_position_and_personal_tasks_untouched(self):
		with (
			patch.object(lifecycle, "is_engine_enabled", return_value=False),
			patch.object(migration, "_position_names") as scan,
			patch.object(engine, "reconcile_source") as prepare,
		):
			migration._prepare_votes({WORKFLOW: ("utp_status", {"Entry": {"uuid"}})}, PATCH_CREATED)
		scan.assert_not_called()
		prepare.assert_not_called()

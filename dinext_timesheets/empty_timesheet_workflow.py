"""Workflow actions for a saved timesheet with no positions."""

import ast
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from dinext_timesheets import workflow_approval
from dinext_timesheets.dinext_timesheets.user_timesheet.permissions import has_worker_scope
from dinext_timesheets.timesheet_status import (
	APPROVED_TIMESHEET_STATUSES,
	PARENT_APPROVED,
	PARENT_DRAFT,
	PARENT_REWORK,
)

SCOPE = "timesheet"
STATE_FIELD = "custom_empty_timesheet_workflow_state"
APPROVE = "Approve"
RETURN_TO_EDITING = "Return to Editing"
EDITABLE_STATUSES = {PARENT_DRAFT, PARENT_REWORK}
ELIGIBILITY_FIELD = "empty_timesheet_approval_eligible"
APPROVAL_GUARD = f"doc.{ELIGIBILITY_FIELD}"
APPROVAL_OR_RETURN_GUARD = (
	f"{APPROVAL_GUARD} or (doc.ut_status in {tuple(sorted(APPROVED_TIMESHEET_STATUSES))!r} "
	"and not frappe.db.get_value('User Timesheet Position', {'user_timesheet': doc.name}, 'name'))"
)


def has_positions(timesheet_name, *, for_update=False):
	return bool(frappe.db.get_value(
		"User Timesheet Position", {"user_timesheet": timesheet_name}, "name",
		for_update=for_update,
	))


def selected_workflow(doc):
	from dinext_common.workflow_approval.scenarios import service

	context = service.workflow_context(doc)
	return context if context and context[2] == STATE_FIELD else None


def approval_activation_condition(workflow):
	"""Keep the eligibility guard alongside the administrator's condition."""
	if workflow.document_type != "User Timesheet" or workflow.workflow_state_field != STATE_FIELD:
		return None
	targets = {row.next_state for row in (workflow.get("transitions") or ())}
	results = {
		row.update_value for row in (workflow.get("states") or ())
		if row.state in targets and row.update_field == "ut_status"
	}
	if PARENT_APPROVED not in results:
		return None

	guard = APPROVAL_OR_RETURN_GUARD if PARENT_REWORK in results else APPROVAL_GUARD
	other_guard = APPROVAL_GUARD if PARENT_REWORK in results else APPROVAL_OR_RETURN_GUARD
	condition = (workflow.get("custom_activation_condition") or "").strip()
	if not condition or condition == other_guard:
		return guard

	# Recognize a mandatory conjunct even when the expression is reformatted in Desk.
	try:
		expression = ast.parse(condition, mode="eval").body
	except SyntaxError:
		return f"({guard}) and (\n{condition}\n)"
	conjuncts = [expression]
	if isinstance(expression, ast.BoolOp) and isinstance(expression.op, ast.And):
		conjuncts = expression.values
	guard_tree = ast.dump(ast.parse(guard, mode="eval").body)
	if any(ast.dump(part) == guard_tree for part in conjuncts):
		return condition
	# Replace the generated guard if a client adds or removes the return path.
	old_prefix = f"({other_guard}) and (\n"
	if (
		len(conjuncts) == 2 and condition.startswith(old_prefix) and condition.endswith("\n)")
		and ast.dump(conjuncts[0]) == ast.dump(ast.parse(other_guard, mode="eval").body)
	):
		condition = condition[len(old_prefix):-2]
	return f"({guard}) and (\n{condition}\n)"


def validate_workflow(doc, method=None):
	if doc.get("workflow_state_field") != STATE_FIELD or doc.document_type != "User Timesheet":
		return
	for index, state in enumerate(doc.get("states") or []):
		if state.update_field and (
			not index or state.update_field != "ut_status" or state.update_value not in {PARENT_APPROVED, PARENT_REWORK}
		):
			frappe.throw(_("Empty timesheet Workflow states can only set the final approval status"))
	if (condition := approval_activation_condition(doc)) is not None:
		doc.custom_activation_condition = condition

	before = doc.get_doc_before_save()
	if cint(doc.is_active) and not (before and cint(before.is_active)):
		peers = frappe.get_all(
			"Workflow", filters={"document_type": doc.document_type, "is_active": 1, "name": ("!=", doc.name)},
			fields=["name", "workflow_state_field"], order_by="custom_selection_order asc, name asc",
		)
		existing = [row.name for row in peers if row.workflow_state_field != STATE_FIELD]
		if existing:
			frappe.msgprint(
				_("Review how the activation condition and selection order interact with {0}.").format(
					", ".join(frappe.utils.escape_html(name) for name in existing)
				),
				indicator="orange",
			)


def _apply_workflow_result(doc, before) -> bool:
	from dinext_common.workflow_approval.engine import WorkflowDomainRollbackError
	from dinext_common.workflow_approval.lifecycle import is_engine_enabled
	from dinext_common.workflow_approval.scenarios import compat

	execution = compat.transition_execution(doc)
	if not execution or (not compat.is_authorized_finalization(doc) and is_engine_enabled()):
		return False
	context = selected_workflow(doc)
	if not context:
		return False
	name, workflow, field, state = context
	if name != execution.workflow or execution.state != before.get(field) or not any(
		row.get("custom_transition_uuid") == execution.uuid
		and row.state == execution.state and row.next_state == state
		for row in workflow.transitions
	):
		raise WorkflowDomainRollbackError(_("The empty timesheet Workflow transition has changed"))
	if has_positions(doc.name, for_update=True):
		raise WorkflowDomainRollbackError(_("This action is only available for a timesheet without positions"))
	result = _target_state(workflow, state)
	if not result:
		raise WorkflowDomainRollbackError(_("The empty timesheet Workflow transition has changed"))
	if not result.update_field and doc.ut_status == before.ut_status:
		return True
	if result.update_field != "ut_status" or result.update_value != doc.ut_status:
		raise WorkflowDomainRollbackError(_("The empty timesheet Workflow result is invalid"))
	if doc.ut_status == PARENT_APPROVED and before.ut_status in EDITABLE_STATUSES:
		_validate_workflow_calendar(doc)
		doc.ut_approval_date = nowdate()
	elif doc.ut_status == PARENT_REWORK and before.ut_status in APPROVED_TIMESHEET_STATUSES:
		doc.ut_approval_date = None
	else:
		raise WorkflowDomainRollbackError(_("The action is not available for the current timesheet status"))
	return True


def guard_status_write(doc) -> bool:
	"""Set accounting fields only for the exact authorized empty-timesheet transition."""
	if doc.flags.ignore_permissions:
		return False
	before = doc.get_doc_before_save()
	if before and _apply_workflow_result(doc, before):
		return True
	was_approved = bool(before and before.ut_status in APPROVED_TIMESHEET_STATUSES)
	is_approved = doc.ut_status in APPROVED_TIMESHEET_STATUSES
	if was_approved != is_approved and not has_positions(doc.name, for_update=True):
		raise frappe.PermissionError(_("Use Workflow to change the approval status of an empty timesheet"))
	return False


def on_position_inserted(position, method=None):
	"""Close the parent empty scenario while the insertion still holds the parent lock."""
	from dinext_common.workflow_approval.scenarios import service

	if not position.user_timesheet or not service.is_ready():
		return
	parent = frappe.get_doc("User Timesheet", position.user_timesheet, for_update=True)
	process = service.active_process(parent)
	if process and frappe.get_cached_doc("Workflow", process.workflow).workflow_state_field == STATE_FIELD:
		service._retire_process(process, _("The first timesheet position was added"))
		frappe.db.set_value(service.CONTEXT, process.source_key, "active_process", None, update_modified=False)


def _can_manage(parent):
	return has_worker_scope(parent.timesheet_from, parent.ts_valid_from)


def _has_configured_workflow():
	return frappe.get_meta("User Timesheet").has_field(STATE_FIELD)


def filter_native_transitions(doc, transitions):
	"""Apply empty-timesheet candidate and write rules to Frappe's native choices."""
	from frappe.model.workflow import has_approval_access

	from dinext_common.workflow_approval.candidates import filter_approval_candidates

	context = selected_workflow(doc)
	if not context:
		return transitions
	if has_positions(doc.name) or not frappe.has_permission(doc, "write", ignore_share_permissions=True):
		return []
	actor = frappe.session.user
	return [
		row for row in transitions
		if has_approval_access(actor, doc, row) and actor in filter_approval_candidates(doc, row, [actor])
		and (not _is_approval_target(context[1], row.next_state) or is_approval_eligible(doc))
	]


def _approval_errors(parent):
	errors = workflow_approval._validate_parent_period(parent)
	if not errors:
		template, holidays, reduced, leave_hours = workflow_approval._calendar_context(parent)
		standard = flt(template.hours_on_date)
		day = getdate(parent.ts_valid_from)
		end = getdate(parent.ts_valid_for)
		while day <= end:
			if day not in holidays and leave_hours.get(day, 0) < reduced.get(day, standard):
				errors.append(_("{0}: Approved absence does not cover the full workday").format(day))
			day += timedelta(days=1)
		errors.extend(workflow_approval._validate_daily_totals(
			parent, [], template, holidays, reduced, leave_hours,
		))
	return errors


def is_approval_eligible(parent) -> bool:
	if parent.docstatus != 0 or parent.ut_status not in EDITABLE_STATUSES:
		return False
	# Frappe prepares Workflow state before inserting a named document.
	if parent.is_new() and not parent.flags.in_insert:
		return False
	if has_positions(parent.name):
		return False
	try:
		return not _approval_errors(parent)
	except (frappe.ValidationError, frappe.DoesNotExistError):
		return False


def _validate_approval(parent):
	if errors := _approval_errors(parent):
		raise frappe.ValidationError(_("Timesheet filling errors") + ": " + " ".join(errors))


def _validate_workflow_calendar(parent):
	from dinext_common.workflow_approval.engine import WorkflowDomainRollbackError

	try:
		_validate_approval(parent)
	except frappe.ValidationError as exc:
		raise WorkflowDomainRollbackError(str(exc)) from exc


def _target_state(workflow, name):
	return next((state for state in workflow.states if state.state == name), None)


def _is_approval_target(workflow, next_state):
	target = _target_state(workflow, next_state)
	return bool(target and target.update_field == "ut_status" and target.update_value == PARENT_APPROVED)


def validate_vote(parent, next_state: str):
	from dinext_common.workflow_approval.engine import WorkflowDomainRollbackError

	context = selected_workflow(parent)
	if context:
		if has_positions(parent.name, for_update=True):
			raise WorkflowDomainRollbackError(_("This action is only available for a timesheet without positions"))
		if _is_approval_target(context[1], next_state):
			_validate_workflow_calendar(parent)


def _workflow_target(parent, option) -> dict:
	return {
		"name": parent.name, "workflow": option["workflow"], "process_id": option["process_id"],
		"task_name": option["task_name"], "transition_uuid": option["custom_transition_uuid"],
		"next_state": option["next_state"],
	}


def _scenario_actions(parent, context) -> list[dict]:
	from dinext_common.workflow_approval.api import get_transitions

	actions = []
	for option in get_transitions(parent):
		target = _target_state(context[1], option["next_state"])
		status = target.update_value if target and target.update_field == "ut_status" else None
		if status == PARENT_APPROVED:
			try:
				_validate_approval(parent)
			except frappe.ValidationError:
				continue
		actions.append({
			"scope": SCOPE, "action": option["action"], "positions": [],
			"comment_is_required": bool(option.get("custom_comment_is_required")),
			"confirm_return_to_editing": status == PARENT_REWORK and parent.ut_status in APPROVED_TIMESHEET_STATUSES,
			"runs_timesheet_checks": status == PARENT_APPROVED,
			"targets": [_workflow_target(parent, option)],
		})
	return actions


def get_actions(timesheet_name):
	parent = frappe.get_doc("User Timesheet", timesheet_name)
	parent.check_permission("read")
	from dinext_timesheets.workflow_scenario_actions import is_active

	if is_active():
		context = selected_workflow(parent)
		return _scenario_actions(parent, context) if context and not has_positions(parent.name) else []
	if _has_configured_workflow() or not _can_manage(parent):
		return []
	if parent.ut_status in APPROVED_TIMESHEET_STATUSES:
		action = RETURN_TO_EDITING
	elif parent.ut_status in EDITABLE_STATUSES:
		try:
			_validate_approval(parent)
		except frappe.ValidationError:
			return []
		action = APPROVE
	else:
		return []
	return [{
		"scope": SCOPE,
		"action": action,
		"positions": [],
		"comment_is_required": False,
		"confirm_return_to_editing": action == RETURN_TO_EDITING,
		"runs_timesheet_checks": action == APPROVE,
	}]


def _scenario_response(parent, result):
	return {
		"timesheet": parent.name, "results": [result],
		"messages": list(frappe.flags.workflow_finalization_errors or []), "processed": 1, "total": 1,
	}


def _apply_scenario(timesheet_name, action, request_id, comment, targets):
	from dinext_common.workflow_approval import engine, request_receipts
	from dinext_common.workflow_approval.api import get_transitions

	from dinext_timesheets.workflow_scenario_actions import atomic_timesheet_transition

	engine._lock_domain_dependencies("User Timesheet", timesheet_name)
	parent = frappe.get_doc("User Timesheet", timesheet_name, for_update=True)
	parent.check_permission("read")
	with atomic_timesheet_transition(also_rollback=(Exception,)):
		receipt = None
		if request_id:
			pointer = request_receipts.target(parent)
			parameters = [pointer, action]
			if comment or targets is not None:
				parameters.extend([engine.normalize_comment(comment, required=False), frappe.parse_json(targets)])
			receipt = request_receipts.reserve("Empty Timesheet", request_id, parameters, [pointer])
			if receipt.response is not None:
				return request_receipts.replay(receipt, parameters)
		if has_positions(parent.name, for_update=True):
			raise frappe.ValidationError(_("This action is only available for a timesheet without positions"))
		if not selected_workflow(parent):
			raise frappe.ValidationError(_("There is no active Workflow for this empty timesheet"))
		engine.reconcile_source(parent, apply_automatic=False)
		options = [option for option in get_transitions(parent) if option["action"] == action]
		if targets is not None:
			targets = frappe.parse_json(targets)
			options = [option for option in options if [_workflow_target(parent, option)] == targets]
		if len(options) != 1:
			raise frappe.PermissionError(_("The timesheet Workflow action is no longer available"))
		option = options[0]
		frappe.flags.workflow_finalization_errors = []
		result = engine.cast_vote(
			option["task_name"], transition_uuid=option["custom_transition_uuid"], action=action, comment=comment,
			request_id=request_id, receipt_managed=bool(receipt), expected_transition_hash=option["transition_semantic_hash"],
		)
		response = _scenario_response(parent, result)
		if receipt:
			request_receipts.finish(receipt.name, response)
		return response


def apply_action(timesheet_name, action, request_id=None, *, comment=None, targets=None):
	from dinext_timesheets.workflow_scenario_actions import is_active

	if is_active():
		return _apply_scenario(timesheet_name, action, request_id, comment, targets)
	if _has_configured_workflow():
		raise frappe.PermissionError(_("Use Workflow to change the approval status of an empty timesheet"))
	return _apply_legacy_action(timesheet_name, action, request_id)


def _apply_legacy_action(timesheet_name, action, request_id):
	from dinext_common.workflow_approval import engine, request_receipts

	from dinext_timesheets.workflow_scenario_actions import atomic_timesheet_transition

	engine._lock_domain_dependencies("User Timesheet", timesheet_name)
	parent = frappe.get_doc("User Timesheet", timesheet_name, for_update=True)
	parent.check_permission("read")
	if not _can_manage(parent):
		raise frappe.PermissionError(_("You are not allowed to manage this timesheet"))

	parameters = [request_receipts.target(parent), action]
	with atomic_timesheet_transition(also_rollback=(Exception,)):
		receipt = None
		if request_id:
			receipt = request_receipts.reserve("Empty Timesheet", request_id, parameters, [parameters[0]])
			if receipt.response is not None:
				return request_receipts.replay(receipt, parameters)

		if has_positions(parent.name, for_update=True):
			raise frappe.ValidationError(_("This action is only available for a timesheet without positions"))
		if action == APPROVE and parent.ut_status in EDITABLE_STATUSES:
			_validate_approval(parent)
			parent.ut_status = PARENT_APPROVED
			parent.ut_approval_date = nowdate()
		elif action == RETURN_TO_EDITING and parent.ut_status in APPROVED_TIMESHEET_STATUSES:
			parent.ut_status = PARENT_REWORK
			parent.ut_approval_date = None
		else:
			raise frappe.ValidationError(_("The action is not available for the current timesheet status"))

		parent.save(ignore_permissions=True)
		response = {
			"timesheet": parent.name,
			"results": [{"name": parent.name, "transitioned": True}],
			"messages": [],
			"processed": 1,
			"total": 1,
		}
		if receipt:
			request_receipts.finish(receipt.name, response)
		return response

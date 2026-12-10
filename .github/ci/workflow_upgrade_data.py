"""Create and compare customer-owned Workflow settings on a disposable CI site."""

import json
import sys
from pathlib import Path

import frappe


POSITION_WORKFLOW = "UTP Workflow"
SYNTHETIC_DOCTYPE = "Workflow Upgrade Fixture"
SYNTHETIC_WORKFLOW = "Workflow Upgrade Open Round"
SYNTHETIC_ACTION = "Workflow Upgrade Accept"
ROLE = "Workflow Upgrade Reviewer"
READ_GRANT = "fcf3egigdk"
REPORT_GRANT = "3h3carp19h"
PERMISSION = "UTP_Permissions-1"
DO_NOT_RUN = (
    "configure_parallel_workflows", "configure_parallel_workflows_v2",
    "grant_timesheet_approver_report_permission",
)


def prepare_settings():
    assert frappe.db.exists("Custom DocPerm", READ_GRANT)
    assert frappe.db.exists("Custom DocPerm", REPORT_GRANT)
    frappe.delete_doc("Custom DocPerm", READ_GRANT, ignore_permissions=True)
    frappe.db.set_value("Custom DocPerm", REPORT_GRANT, "report", 0, update_modified=False)
    workflow = frappe.get_doc("Workflow", POSITION_WORKFLOW)
    workflow.custom_activation_condition = "doc.name != 'Customer excluded this position'"
    workflow.set("custom_approval_monitor_roles", [])
    transition = next(row for row in workflow.transitions if row.action == "Approve")
    transition.allowed = "System Manager"
    transition.condition = "doc.docstatus == 0"
    transition.custom_auto_complete_unchanged = 0
    transition.custom_parallel_approval_policy = "Minimum"
    transition.custom_minimum_approvals = 2
    workflow.save(ignore_permissions=True)
    condition = frappe.get_doc("DocType Permission", PERMISSION).conditions[0]
    frappe.db.set_value(condition.doctype, condition.name, "script", "result = False", update_modified=False)


def create_open_round():
    from dinext_common.workflow_approval import engine

    frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert(ignore_permissions=True)
    reviewers = [f"upgrade-reviewer-{number}@example.invalid" for number in (1, 2)]
    for reviewer in reviewers:
        frappe.get_doc({
            "doctype": "User",
            "email": reviewer,
            "first_name": "Workflow migration reviewer",
            "enabled": 1,
            "user_type": "System User",
            "language": "en",
            "send_welcome_email": 0,
            "roles": [{"role": ROLE}],
        }).insert(ignore_permissions=True)
    frappe.get_doc({
        "doctype": "DocType", "name": SYNTHETIC_DOCTYPE, "module": "Custom", "custom": 1,
        "autoname": "hash", "fields": [{"fieldname": "state", "label": "State", "fieldtype": "Data"}],
        "permissions": [{"role": ROLE, "read": 1, "write": 1, "create": 1}],
    }).insert(ignore_permissions=True)
    frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": SYNTHETIC_ACTION}).insert(
        ignore_permissions=True
    )
    frappe.get_doc({
        "doctype": "Workflow", "workflow_name": SYNTHETIC_WORKFLOW, "document_type": SYNTHETIC_DOCTYPE,
        "workflow_state_field": "state", "is_active": 1, "send_email_alert": 0,
        "custom_activation_condition": "doc.docstatus == 0",
        "states": [{"state": state, "allow_edit": ROLE, "doc_status": "0"} for state in ("Editing", "Approved")],
        "transitions": [{"state": "Editing", "action": SYNTHETIC_ACTION, "next_state": "Approved", "allowed": ROLE,
            "allow_self_approval": 1, "custom_parallel_approval_policy": "Minimum", "custom_minimum_approvals": 2}],
    }).insert(ignore_permissions=True)
    source = frappe.get_doc({"doctype": SYNTHETIC_DOCTYPE, "state": "Editing"}).insert(ignore_permissions=True)
    engine.reconcile_source(source, apply_automatic=False)
    personal_task = frappe.db.get_value("Workflow Task", {
        "reference_doctype": SYNTHETIC_DOCTYPE, "reference_name": source.name,
        "approver": reviewers[0], "status": "Working",
    })
    assert personal_task, "The baseline must open a personal Workflow Task"
    frappe.set_user(reviewers[0])
    result = engine.cast_vote(personal_task, action=SYNTHETIC_ACTION, comment="Synthetic vote before migration")
    assert not result["transitioned"]
    frappe.set_user("Administrator")


def snapshot():
    workflow = frappe.get_doc("Workflow", POSITION_WORKFLOW)
    transition = next(row for row in workflow.transitions if row.action == "Approve")
    custom_check = frappe.get_doc("DocType Permission", PERMISSION).conditions[0]
    route = frappe.get_doc("Workflow", SYNTHETIC_WORKFLOW)
    round_rows = frappe.get_all("Workflow Task", filters={"reference_doctype": SYNTHETIC_DOCTYPE},
        fields=["name", "approval_round_id", "approver", "status", "round_status", "action", "transition_uuid"],
        order_by="name")
    assert len(round_rows) == 2
    assert sorted(row.status for row in round_rows) == ["Completed", "Working"]
    assert all(row.round_status == "Open" for row in round_rows)
    return {
        "activation": workflow.custom_activation_condition,
        "monitors": [row.name for row in workflow.custom_approval_monitor_roles],
        "transition": [transition.get(field) for field in ("allowed", "condition", "custom_transition_uuid",
            "custom_auto_complete_unchanged", "custom_parallel_approval_policy", "custom_minimum_approvals")],
        "permission": custom_check.script,
        "read_grant": frappe.db.exists("Custom DocPerm", READ_GRANT),
        "report_grant": frappe.db.get_value("Custom DocPerm", REPORT_GRANT, "report"),
        "route": [route.custom_activation_condition, route.transitions[0].custom_transition_uuid],
        "round": round_rows,
        "unapplied": [name for name in DO_NOT_RUN if not frappe.db.exists("Patch Log", {
            "patch": "dinext_timesheets.patches.v1_0." + name,
        })],
    }


def main():
    stage, site, path = sys.argv[1:]
    assert site.startswith("workflow-upgrade-") and site.endswith(".test"), site
    frappe.init(site=site, sites_path=".")
    frappe.connect()
    frappe.set_user("Administrator")
    frappe.flags.mute_emails = True
    try:
        target = Path(path)
        if stage == "seed":
            prepare_settings()
            create_open_round()
            current = snapshot()
            assert current["read_grant"] is None and current["report_grant"] == 0 and not current["monitors"]
            frappe.db.commit()
            target.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n")
        elif stage == "verify":
            current = snapshot()
            before = json.loads(target.read_text())
            assert all(current[key] == before[key] for key in current), [
                key for key in current if current[key] != before[key]
            ]
            assert frappe.conf.enable_parallel_workflow_approval == 0
        else:
            raise ValueError(stage)
        print(f"{site} {stage}: Workflow settings, role permissions, open round and vote verified", flush=True)
    finally:
        frappe.db.rollback()
        frappe.destroy()


if __name__ == "__main__":
    main()

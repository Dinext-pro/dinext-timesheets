"""Refresh shipped Notification fields while retaining site configuration."""

import json
from pathlib import Path

import frappe

LEGACY_SUBJECTS = {
	"Лимит по Задаче": '" Внимание! Превышен лимит по Задаче Проекта"',
	"Таймшит не отправлен": "🟡 Заполните и отправьте ТШ",
}


def reconcile_email_defaults():
	for name, old_subject in LEGACY_SUBJECTS.items():
		rule = frappe.db.get_value(
			"Notification",
			{"name": name, "module": "Dinext Timesheets", "is_standard": 1, "channel": "Email"},
			["subject", "sender", "sender_email", "document_type"],
			as_dict=True,
		)
		if not rule:
			continue
		changes = {}
		if rule.subject == old_subject:
			slug = frappe.scrub(name)
			path = Path(frappe.get_app_path("dinext_timesheets", "dinext_timesheets", "notification", slug, slug + ".json"))
			changes["subject"] = json.loads(path.read_text(encoding="utf-8"))["subject"]
		if (rule.sender, rule.sender_email) == ("Dinext", "administrator@dinext.invalid"):
			changes.update(sender=None, sender_email=None)
		if changes:
			frappe.db.set_value("Notification", name, changes, update_modified=False)
			frappe.cache.hdel("notifications", rule.document_type)


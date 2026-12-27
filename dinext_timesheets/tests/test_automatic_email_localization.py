import json
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from dinext_timesheets.setup.email_notifications import LEGACY_SUBJECTS, reconcile_email_defaults


class TestTimesheetsEmailLocalization(FrappeTestCase):
	def setUp(self):
		frappe.db.savepoint("timesheets_email_localization")
		self.addCleanup(lambda: frappe.db.rollback(save_point="timesheets_email_localization"))
		self.addCleanup(setattr, frappe.local, "lang", frappe.local.lang)
		frappe.db.set_single_value("System Settings", "language", "ru")

	def get_rule(self, name):
		slug = frappe.scrub(name)
		path = Path(frappe.get_app_path("dinext_timesheets", "dinext_timesheets", "notification", slug, slug + ".json"))
		rule = frappe.get_doc(json.loads(path.read_text(encoding="utf-8")))
		self.assertFalse(rule.enabled)
		return rule

	def test_standard_notification_uses_the_recipient_language(self):
		for language, limit, reminder in [
			("en", "Task limit exceeded!", "Please complete and submit"),
			("ru", "Превышение лимита по задаче!", "Пожалуйста, заполните и отправьте"),
		]:
			user = frappe.get_doc(
				doctype="User", email=f"timesheet-mail-{frappe.generate_hash(length=10)}@example.invalid",
				first_name="Timesheet Mail", language=language, send_welcome_email=0,
			).insert(ignore_permissions=True)
			frappe.local.lang = "ru" if language == "en" else "en"
			for name, doctype, recipient_field, heading, subject in [
				("Лимит по Задаче", "ToDo", "allocated_to", limit, "exceeded" if language == "en" else "Превышен"),
				("Таймшит не отправлен", "User Timesheet", "timesheet_from", reminder,
					"Complete and submit" if language == "en" else "Заполните"),
			]:
				with self.subTest(language=language, name=name):
					rule = self.get_rule(name)
					doc = frappe.get_doc({
						"doctype": doctype, "name": "synthetic-mail-document",
						recipient_field: user.name, "ut_status": "Draft",
					})
					doc.flags.context = frappe._dict(
						task_name="Task <mark>", project="Project", project_role="Member",
						completion_percentage=120, actual_hours=6, planned_hours=5, timesheet_position="synthetic-position",
					)
					context = {"doc": doc, "alert": rule, "comments": []}
					rule.load_standard_properties(context)
					footer = []

					def capture(**kwargs):
						footer.append(frappe.local.lang)

					with (
						patch("frappe.core.doctype.communication.email._make", return_value={"name": "synthetic"}),
						patch.object(frappe, "sendmail", side_effect=capture) as send,
					):
						rule.send_an_email(doc, context)
					self.assertEqual(footer, [language])
					self.assertEqual(send.call_args.kwargs["recipients"], [user.name])
					self.assertIn(subject, send.call_args.kwargs["subject"])
					self.assertIn(heading, send.call_args.kwargs["message"])
					if doctype == "ToDo":
						self.assertIn("Task &lt;mark&gt;", send.call_args.kwargs["message"])

	def test_migration_changes_only_unchanged_subject_and_sender(self):
		names = list(LEGACY_SUBJECTS)
		rules = {
			names[0]: frappe._dict(
				subject=LEGACY_SUBJECTS[names[0]], sender="Dinext",
				sender_email="administrator@dinext.invalid", document_type="ToDo",
			),
			names[1]: frappe._dict(
				subject="Customer copy", sender="Customer",
				sender_email="customer@example.invalid", document_type="User Timesheet",
			),
		}
		with (
			patch.object(frappe.db, "get_value", side_effect=lambda dt, filters, *a, **kw: rules[filters["name"]]),
			patch.object(frappe.db, "set_value") as update,
		):
			reconcile_email_defaults()
		changes = update.call_args.args[2]
		self.assertEqual(update.call_count, 1)
		self.assertEqual(update.call_args.args[:2], ("Notification", names[0]))
		self.assertEqual(changes["subject"], self.get_rule(names[0]).subject)
		self.assertIsNone(changes["sender_email"])

